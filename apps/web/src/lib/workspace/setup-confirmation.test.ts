import {describe, expect, it} from "vitest";
import {addRun, emptyDesign, type ExperimentDesign} from "./experiment-design";
import {calibrationItem, confirmedDesign, groupingItem, pixelSizeText, groupingText, nuclearItems, proposedStains, nuclearStain, setupChoice, type SetupChannel, type SetupField} from "./setup-confirmation";

// The Issue's input (#317): Hoechst, NPM1 and 5-EU named from the OME metadata, no role recorded, two groups and three
// runs in folders (Rep1/未処理/…).
const channels = (role: SetupChannel["role"] = null): SetupChannel[] => [
  {id: "c1", label: "Hoechst", stain: "Hoechst", role, stainSource: "ome_metadata"},
  {id: "c2", label: "NPM1", stain: "NPM1", role: role ? "measure" : null, stainSource: "ome_metadata"},
  {id: "c3", label: "5-EU", stain: "5-EU", role: role ? "measure" : null, stainSource: "ome_metadata"},
];
const fields = (role: SetupChannel["role"] = null): SetupField[] => ["Rep1", "Rep2", "Rep3"].flatMap(run => ["未処理", "ActD"].map(group =>
  ({id: `${run}-${group}`, label: `${run} ${group}`, channels: channels(role), paths: [`${run}/${group}/${run}_${group}.ome.tif`]})));

describe("the nuclear stain of the confirmation (#317 B2, plan GD-03)", () => {
  it("proposes a recorded stain known as a nuclear stain, once per channel configuration", () => {
    const items = nuclearItems(fields());
    expect(items).toEqual([{fieldId: "Rep1-未処理", fieldIds: ["Rep1-未処理", "Rep1-ActD", "Rep2-未処理", "Rep2-ActD", "Rep3-未処理", "Rep3-ActD"], fields: 6, proposed: "c1", basis: "OME の名前", fixed: false,
      channels: [{id: "c1", label: "Hoechst"}, {id: "c2", label: "NPM1"}, {id: "c3", label: "5-EU"}]}]);
    // The nuclei are detected on it meanwhile, in every field of the configuration; without a proposal, in none (IN-05).
    expect(proposedStains(items)).toEqual(Object.fromEntries(items[0].fieldIds.map(id => [id, "c1"])));
    expect(proposedStains([{...items[0], proposed: ""}])).toEqual({});
    // A stain set aside is not detected on.
    expect(nuclearItems([{id: "f", label: "f", paths: [], channels: [{id: "c1", label: "Hoechst", stain: "Hoechst", role: "unused", stainSource: "ome_metadata"}, {id: "c2", label: "GFP", stain: "GFP", role: "measure"}]} as SetupField])[0].proposed).toBe("");
  });
  it("knows DAPI, Hoechst and DRAQ with a dye number, and nothing from numbers, colours or unresolved names", () => {
    for (const stain of ["DAPI", "Hoechst 33342", "Hoechst33258", "DRAQ5", "draq7"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(true);
    for (const stain of ["c1", "Blue", "NPM1", "GFP", "DNA"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(false);
    expect(nuclearStain({id: "c", label: "DAPI", stain: "DAPI", role: null, stainSource: "unresolved"})).toBe(false);
    expect(nuclearStain({id: "c1", label: "c1", stain: null, role: null})).toBe(false);
  });
  it("proposes nothing when no name or two names say nuclear stain: the researcher chooses", () => {
    const unnamed = fields().map(field => ({...field, channels: field.channels.map(channel => ({...channel, stain: null, stainSource: "unresolved"}))}));
    expect(nuclearItems(unnamed)[0]).toMatchObject({proposed: "", basis: "", fixed: false});
    const two = fields().map(field => ({...field, channels: [...field.channels, {id: "c4", label: "DAPI", stain: "DAPI", role: null, stainSource: "ome_metadata"}]}));
    expect(nuclearItems(two)[0].proposed).toBe("");
  });
  it("asks nothing once a nuclear stain is recorded, or for excluded and reference fields", () => {
    expect(nuclearItems(fields("nuclear"))).toEqual([]);
    expect(nuclearItems(fields().map(field => ({...field, nuclearChannelId: "c1"})))).toEqual([]);
    expect(nuclearItems(fields().map(field => ({...field, excluded: true})))).toEqual([]);
    expect(nuclearItems(fields().map(field => ({...field, reference: true})))).toEqual([]);
  });
  it("under an answer, its proposed channel is fixed for that answer's configuration only", () => {
    const other: SetupField = {id: "g", label: "G", paths: [], channels: [{id: "d1", label: "DAPI", stain: "DAPI", role: null, stainSource: "filename"}]};
    const items = nuclearItems([...fields(), other], {fieldId: "Rep2-ActD", channels: ["c1"]});
    expect(items.map(item => [item.fieldId, item.proposed, item.basis, item.fixed])).toEqual([["Rep2-ActD", "c1", "AI の案", true], ["g", "d1", "ファイル名", false]]);
    // Two proposed channels cannot both be the nuclear stain: nothing is fixed, the researcher chooses.
    expect(nuclearItems(fields(), {fieldId: "Rep1-未処理", channels: ["c1", "c2"]})[0]).toMatchObject({proposed: "", fixed: false});
  });
});

describe("the runs, groups and control group of the confirmation (#317 B1, plan GD-01, GD-02)", () => {
  it("suggests 2 groups × 3 runs from the folders before a design exists, and waits for the control", () => {
    const item = groupingItem(null, fields())!;
    expect(groupingText(item)).toBe("2 群 × 実験回 3 · 6 視野");
    expect(item.basis).toBe("フォルダー名");
    // The control is never guessed from the order of folder names.
    expect(item.controlChoice).toEqual(["未処理", "ActD"]);
    expect(confirmedDesign(null, item, "")).toBeNull();
    expect(setupChoice([], {}, null, item, "")).toBeNull();
  });
  it("saves a two-group design with the chosen control, runs named by the folders and no invented date", () => {
    const item = groupingItem(null, fields())!;
    const design = confirmedDesign(null, item, "ActD")!;
    expect(design.layout).toBe("pair");
    expect(design.groups.find(group => group.id === design.control_group_id)?.label).toBe("ActD");
    expect(design.groups.map(group => group.label).sort()).toEqual(["ActD", "未処理"]);
    expect((design.runs ?? []).map(run => [run.label, run.performed_on])).toEqual([["Rep1", null], ["Rep2", null], ["Rep3", null]]);
    expect(Object.keys(design.fields ?? {})).toHaveLength(6);
    expect(design.independence_confirmed).toBe(false);
  });
  it("uses the saved design: the empty pair created by 2 画面 still waits for the control", () => {
    const pair = addRun(emptyDesign("pair"), {label: "2026-12-18", performed_on: "2026-12-18"});
    const item = groupingItem(pair, fields())!;
    expect(item.controlChoice).toEqual(["未処理", "ActD"]);
    const design = confirmedDesign(pair, item, "未処理")!;
    expect(design.groups.find(group => group.id === design.control_group_id)?.label).toBe("未処理");
    expect((design.runs ?? []).map(run => run.label)).toEqual(["Rep1", "Rep2", "Rep3"]);
  });
  it("needs no control when the design's groups already have the suggested names", () => {
    const named: ExperimentDesign = {...emptyDesign("pair"), groups: [{id: "group-1", label: "未処理"}, {id: "group-2", label: "ActD"}]};
    const item = groupingItem(named, fields())!;
    expect(item.controlChoice).toBeNull();
    expect(confirmedDesign(named, item, "")?.control_group_id).toBe("group-1");
  });
  it("is not offered when nothing would be placed, when every field is assigned, or for three groups", () => {
    const assigned = confirmedDesign(null, groupingItem(null, fields())!, "未処理")!;
    expect(groupingItem(assigned, fields())).toBeNull();
    expect(groupingItem(null, fields().map(field => ({...field, paths: [field.paths[0].split("/").at(-1)!]})))).toBeNull();
    const three = [...fields(), {id: "x", label: "x", channels: channels(), paths: ["Rep1/CX/x.tif"]}];
    expect(groupingItem(null, three)).toBeNull();
    const other: ExperimentDesign = {...emptyDesign("pair"), groups: [{id: "group-1", label: "A"}, {id: "group-2", label: "B"}], fields: {y: {group_id: "group-1", run_id: "r", sample: null, acquired_on: null}}};
    expect(groupingItem(other, fields())).toBeNull();
  });
  it("names an AI answer as the source when its suggestions are used", () => {
    const ai = fields().map(field => ({fieldId: field.id, runLabel: field.id.split("-")[0], groupLabel: field.id.split("-")[1], source: "ai" as const}));
    expect(groupingItem(null, fields().map(field => ({...field, paths: []})), ai)?.basis).toBe("AI の案");
  });
});

describe("the choice the confirmation saves", () => {
  it("holds each configuration's nuclear channel and the design, and waits for every choice", () => {
    const nuclear = nuclearItems(fields()), grouping = groupingItem(null, fields());
    expect(setupChoice(nuclear, {}, null, grouping, "")).toBeNull();
    const choice = setupChoice(nuclear, {}, null, grouping, "未処理")!;
    expect(choice.nuclear).toEqual([{fieldId: "Rep1-未処理", channel: "c1"}]);
    expect(choice.design?.layout).toBe("pair");
    // The researcher's own choice replaces the proposal; an unchosen channel waits.
    expect(setupChoice(nuclear, {"Rep1-未処理": "c2"}, null, null, "")?.nuclear).toEqual([{fieldId: "Rep1-未処理", channel: "c2"}]);
    expect(setupChoice(nuclear, {"Rep1-未処理": ""}, null, null, "")).toBeNull();
    // Nothing to group: only the nuclear stain is saved.
    expect(setupChoice(nuclear, {}, null, null, "")?.design).toBeNull();
  });
  it("states independence and the acquisition only when the researcher ticks them", () => {
    const nuclear = nuclearItems(fields()), grouping = groupingItem(null, fields());
    const plain = setupChoice(nuclear, {}, null, grouping, "未処理")!.design!;
    expect(plain.independence_confirmed).toBe(false);
    expect("acquisition_confirmed" in plain).toBe(false);
    const stated = setupChoice(nuclear, {}, null, grouping, "未処理", {independence: true, acquisition: true})!.design!;
    expect(stated.independence_confirmed).toBe(true);
    expect(stated.acquisition_confirmed).toBe(true);
    expect({...stated, independence_confirmed: false, acquisition_confirmed: undefined}).toEqual({...plain, acquisition_confirmed: undefined});
  });
});

describe("the pixel size a file records (plan §13.14, M-02)", () => {
  const sized = (x: number, extra: Partial<SetupField> = {}): SetupField => ({id: `f${x}`, label: "f", channels: channels(), paths: [], pixelSizeProposal: {x, y: x}, ...extra});
  it("offers one size for the fields that record it and have none confirmed", () => {
    expect(calibrationItem([sized(0.1625), {...sized(0.1625), id: "g"}])).toEqual({fieldIds: ["f0.1625", "g"], x: 0.1625, y: 0.1625});
    expect(pixelSizeText({x: 0.1625, y: 0.1625})).toBe("0.1625 µm");
  });
  it("offers none when every size is confirmed, a field records none, or the recorded sizes differ", () => {
    expect(calibrationItem([sized(0.1625, {pixelSizeUm: {x: 0.1625, y: 0.1625}})])).toBeNull();
    expect(calibrationItem([{...sized(0.1625), pixelSizeProposal: null}])).toBeNull();
    expect(calibrationItem([sized(0.1625), {...sized(0.2), id: "g"}])).toBeNull();
  });
  it("leaves out a field already analysed or answered on the card (the API keeps a calibration once analysed)", () => {
    expect(calibrationItem([sized(0.1625, {calibrationClosed: true}), {...sized(0.1625), id: "g"}])).toEqual({fieldIds: ["g"], x: 0.1625, y: 0.1625});
    expect(calibrationItem([sized(0.1625, {calibrationClosed: true})])).toBeNull();
  });
});
