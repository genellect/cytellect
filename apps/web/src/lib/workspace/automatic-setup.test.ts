import {describe, expect, it} from "vitest";
import {addRun, emptyDesign, type ExperimentDesign} from "./experiment-design";
import {automaticSetup, controlGroup, groupedDesign, groupingItem, nuclearItems, nuclearStain, placedByFolders, undecidedNuclei, type SetupChannel, type SetupField} from "./automatic-setup";

// The Issue's input (#317): Hoechst, NPM1 and 5-EU named from the OME metadata, no role recorded, two groups and three
// runs in folders (Rep1/未処理/…).
const channels = (role: SetupChannel["role"] = null): SetupChannel[] => [
  {id: "c1", label: "Hoechst", stain: "Hoechst", role, stainSource: "ome_metadata"},
  {id: "c2", label: "NPM1", stain: "NPM1", role: role ? "measure" : null, stainSource: "ome_metadata"},
  {id: "c3", label: "5-EU", stain: "5-EU", role: role ? "measure" : null, stainSource: "ome_metadata"},
];
const fields = (role: SetupChannel["role"] = null): SetupField[] => ["Rep1", "Rep2", "Rep3"].flatMap(run => ["未処理", "ActD"].map(group =>
  ({id: `${run}-${group}`, label: `${run} ${group}`, channels: channels(role), paths: [`${run}/${group}/${run}_${group}.ome.tif`]})));

describe("the nuclear stain a name settles (#337, plan GD-03)", () => {
  it("proposes a recorded stain known as a nuclear stain, once per channel configuration", () => {
    const items = nuclearItems(fields());
    expect(items).toEqual([{fieldId: "Rep1-未処理", fields: 6, proposed: "c1", basis: "OME の名前",
      channels: [{id: "c1", label: "Hoechst"}, {id: "c2", label: "NPM1"}, {id: "c3", label: "5-EU"}]}]);
  });
  it("knows DAPI, Hoechst and DRAQ with a dye number, and nothing from numbers, colours or unresolved names", () => {
    for (const stain of ["DAPI", "Hoechst 33342", "Hoechst33258", "DRAQ5", "draq7"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(true);
    for (const stain of ["c1", "Blue", "NPM1", "GFP", "DNA"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(false);
    expect(nuclearStain({id: "c", label: "DAPI", stain: "DAPI", role: null, stainSource: "unresolved"})).toBe(false);
    expect(nuclearStain({id: "c1", label: "c1", stain: null, role: null})).toBe(false);
  });
  it("proposes nothing when no name or two names say nuclear stain: the researcher chooses", () => {
    const unnamed = fields().map(field => ({...field, channels: field.channels.map(channel => ({...channel, stain: null, stainSource: "unresolved"}))}));
    expect(nuclearItems(unnamed)[0]).toMatchObject({proposed: "", basis: ""});
    const two = fields().map(field => ({...field, channels: [...field.channels, {id: "c4", label: "DAPI", stain: "DAPI", role: null, stainSource: "ome_metadata"}]}));
    expect(nuclearItems(two)[0].proposed).toBe("");
  });
  it("proposes nothing once a nuclear stain is recorded, or for excluded and reference fields", () => {
    expect(nuclearItems(fields("nuclear"))).toEqual([]);
    expect(nuclearItems(fields().map(field => ({...field, nuclearChannelId: "c1"})))).toEqual([]);
    expect(nuclearItems(fields().map(field => ({...field, excluded: true})))).toEqual([]);
    expect(nuclearItems(fields().map(field => ({...field, reference: true})))).toEqual([]);
  });
  it("gives images that came later the stain of those before them, also one that no name settles", () => {
    const unnamed = (own: SetupField[]) => own.map(field => ({...field, channels: field.channels.map(channel => ({...channel, stain: null, stainSource: "unresolved"}))}));
    const [one, two, ...later] = unnamed(fields()), chosen = [one, two].map(field => ({...field, channels: field.channels.map(channel => ({...channel, role: channel.id === "c3" ? "nuclear" as const : "measure" as const}))}));
    expect(nuclearItems([...chosen, ...later])).toMatchObject([{fieldId: later[0].id, fields: 4, proposed: "c3", basis: "前の画像"}]);
    expect(undecidedNuclei([...chosen, ...later])).toEqual([]);
    // Without a nuclear stain (「核の画像はない」) the later ones ask nothing either; other channels are another matter.
    expect(nuclearItems([...chosen.map(field => ({...field, channels: field.channels.map(channel => ({...channel, role: "measure" as const}))})), ...later])).toEqual([]);
    expect(nuclearItems([...chosen, {...later[0], channels: later[0].channels.slice(0, 2)}])).toMatchObject([{fields: 1, proposed: ""}]);
  });
});

const controlOf = (design: ExperimentDesign | null) => design?.groups.find(group => group.id === design.control_group_id)?.label ?? null;
const renamed = (from: string, to: string) => fields().map(field => ({...field, paths: field.paths.map(path => path.replaceAll(from, to))}));

describe("the runs and groups of the folders (#337, plan GD-01, GD-02)", () => {
  it("places 2 groups × 3 runs, with the group named as a control and no invented date or statement", () => {
    const design = groupedDesign(null, groupingItem(null, fields())!)!;
    expect(design.layout).toBe("pair");
    expect(controlOf(design)).toBe("未処理");
    expect(design.groups.map(group => group.label).sort()).toEqual(["ActD", "未処理"]);
    expect((design.runs ?? []).map(run => [run.label, run.performed_on])).toEqual([["Rep1", null], ["Rep2", null], ["Rep3", null]]);
    expect(Object.keys(design.fields ?? {})).toHaveLength(6);
    // Folders never say how the cells were prepared (E-05).
    expect(design.independence_confirmed).toBe(false);
    expect("run_preparation" in design).toBe(false);
  });
  it("calls no group the control when no name means one", () => {
    const design = groupedDesign(null, groupingItem(null, renamed("未処理", "siA"))!)!;
    expect(design.control_group_id).toBeNull();
    expect(design.groups).toHaveLength(2);
    expect(Object.keys(design.fields ?? {})).toHaveLength(6);
  });
  it("uses the saved design, and leaves it as it is without a name that means a control", () => {
    const pair = addRun(emptyDesign("pair"), {label: "2026-12-18", performed_on: "2026-12-18"});
    expect(controlOf(groupedDesign(pair, groupingItem(pair, fields())!))).toBe("未処理");
    const unnamed = renamed("未処理", "siA");
    expect(groupedDesign(pair, groupingItem(pair, unnamed)!)).toBeNull();
  });
  it("offers nothing when nothing would be placed, when every field is assigned, or for three groups", () => {
    const assigned = groupedDesign(null, groupingItem(null, fields())!)!;
    expect(groupingItem(assigned, fields())).toBeNull();
    expect(groupingItem(null, fields().map(field => ({...field, paths: [field.paths[0].split("/").at(-1)!]})))).toBeNull();
    expect(groupingItem(null, [...fields(), {id: "x", label: "x", channels: channels(), paths: ["Rep1/CX/x.tif"]}])).toBeNull();
  });
});

describe("names that mean a control", () => {
  it("knows the usual ones as a whole label or a word of it", () => {
    for (const label of ["Untreated", "DMSO", "WT", "Control", "siControl", "未処理", "対照", "DMSO 0.1%", "wild type"]) expect(controlGroup([label, "ActD"])).toBe(label);
  });
  it("guesses nothing from two such names, none, or a positive control", () => {
    expect(controlGroup(["DMSO", "Untreated"])).toBeNull();
    expect(controlGroup(["siA", "siB"])).toBeNull();
    expect(controlGroup(["positive control", "ActD"])).toBeNull();
  });
});

describe("what is saved without asking", () => {
  it("is the named stain and the design, once: nothing is left afterwards", () => {
    const setup = automaticSetup(fields(), null)!;
    expect(setup.nuclear).toEqual([{fieldId: "Rep1-未処理", channel: "c1"}]);
    expect(controlOf(setup.design)).toBe("未処理");
    expect(automaticSetup(fields("nuclear"), setup.design)).toBeNull();
  });
  it("places only the fields added in this session in a design that exists: one taken out stays out", () => {
    const design = automaticSetup(fields(), null)!.design!;
    const {["Rep1-ActD"]: removed, ...rest} = design.fields!;
    const opened = {...design, fields: rest} as ExperimentDesign;
    expect(removed).toBeDefined();
    expect(automaticSetup(fields("nuclear"), opened)).toBeNull();
    const added = fields("nuclear").map(field => ({...field, added: field.id === "Rep1-ActD"}));
    expect(Object.keys(automaticSetup(added, opened)!.design!.fields ?? {})).toHaveLength(6);
  });
  it("never overrides roles the researcher saved, also without a nuclear stain (「核の画像はない」)", () => {
    const measured = fields().map(field => ({...field, channels: field.channels.map(channel => ({...channel, role: "measure" as const}))}));
    expect(nuclearItems(measured)).toEqual([]);
    expect(undecidedNuclei(measured)).toEqual([]);
  });
  it("leaves an unnamed stain to the researcher and still places the groups", () => {
    const unnamed = fields().map(field => ({...field, channels: field.channels.map(channel => ({...channel, label: channel.id, stain: null, stainSource: "unresolved"}))}));
    expect(automaticSetup(unnamed, null)).toMatchObject({nuclear: [], design: {layout: "pair"}});
    expect(undecidedNuclei(unnamed)).toEqual([expect.objectContaining({fieldId: "Rep1-未処理", fields: 6, proposed: ""})]);
    expect(undecidedNuclei(fields())).toEqual([]);
  });
  it("says the folders placed the images only while they did", () => {
    const design = automaticSetup(fields(), null)!.design!;
    expect(placedByFolders(design, fields())).toBe(true);
    const renamedGroup = {...design, groups: design.groups.map(group => group.label === "ActD" ? {...group, label: "ActD 1 µM"} : group)} as ExperimentDesign;
    expect(placedByFolders(renamedGroup, fields())).toBe(false);
    expect(placedByFolders(design, fields().map(field => ({...field, paths: []})))).toBe(false);
    expect(placedByFolders(null, fields())).toBe(false);
  });
});

describe("a workspace analysed before (genellect/cytellect#337 review)", () => {
  const analysed = fields("nuclear").map(field => ({...field, nuclearChannelId: "c1"}));
  it("is not given a design by opening it, and is once images are added", () => {
    expect(automaticSetup(analysed, null)).toBeNull();
    expect(automaticSetup(analysed.map((field, index) => ({...field, added: index === 0})), null)?.design?.layout).toBe("pair");
  });
});
