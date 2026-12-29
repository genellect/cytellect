import {describe, expect, it} from "vitest";
import {addRun, emptyDesign, type ExperimentDesign} from "./experiment-design";
import {automaticSetup, controlGroup, groupedDesign, groupingItem, nuclearItems, nuclearStain, placedByFolders, rolesOf, takenAs, undecidedNuclei, type SetupChannel, type SetupField} from "./automatic-setup";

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
    expect(items).toEqual([{fieldId: "Rep1-未処理", fieldIds: fields().map(({id}) => id), fields: 6, proposed: "c1", basis: "OME の名前",
      channels: ["Hoechst", "NPM1", "5-EU"].map((stain, at) => ({id: `c${at + 1}`, label: stain, stain, unused: false}))}]);
  });
  it("knows DAPI, Hoechst and DRAQ with a dye number, and nothing from numbers, colours or unresolved names", () => {
    for (const stain of ["DAPI", "Hoechst 33342", "Hoechst33258", "DRAQ5", "draq7"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(true);
    for (const stain of ["c1", "Blue", "NPM1", "GFP", "DNA"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(false);
    expect(nuclearStain({id: "c", label: "DAPI", stain: "DAPI", role: null, stainSource: "unresolved"})).toBe(false);
    expect(nuclearStain({id: "c1", label: "c1", stain: null, role: null})).toBe(false);
  });
  it("proposes nothing when nothing says which colour it is, and the first of two nuclear stains", () => {
    const unnamed = fields().map(field => ({...field, channels: field.channels.map(channel => ({...channel, stain: null, stainSource: "unresolved"}))}));
    expect(nuclearItems(unnamed)[0]).toMatchObject({proposed: "", basis: ""});
    const two = fields().map(field => ({...field, channels: [...field.channels, {id: "c4", label: "DAPI", stain: "DAPI", role: null, stainSource: "ome_metadata"}]}));
    expect(nuclearItems(two)[0]).toMatchObject({proposed: "c1", basis: "OME の名前"});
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
  /** Channels c1, c2… called so by the file of an image; null: without a name. */
  const named = (id: string, names: Array<string | null>, roles?: Array<SetupChannel["role"]>): SetupField => ({id, label: id, paths: [], channels: names.map((stain, at) => ({id: `c${at + 1}`, label: stain ?? `c${at + 1}`, stain, role: roles?.[at] ?? null, stainSource: roles ? "assignment" : stain ? "ome_metadata" : "unresolved"}))});
  const saved = (fields: SetupField[]) => automaticSetup(fields, null)?.stains.map(({fieldIds, assignments}) => [fieldIds, ...assignments.map(({channel_id, stain, role}) => `${channel_id} ${stain} ${role}`)]) ?? [];
  it("lets the names in the file of a later image come first, and never takes a protein for nuclei", () => {
    // Day 1 had no names, and its first colour was chosen; day 2 records NPM1 and DAPI in this order.
    const day1 = named("day1", [null, null], ["nuclear", "measure"]);
    expect(saved([day1, named("day2", ["NPM1", "DAPI"])])).toEqual([[["day2"], "c1 NPM1 measure", "c2 DAPI nuclear"]]);
    // A colour that is named, and not as a nuclear stain, is not nuclear because the one before it was.
    expect(saved([day1, named("day2", ["NPM1", null])])).toEqual([]);expect(undecidedNuclei([day1, named("day2", ["NPM1", null])])).toMatchObject([{fieldId: "day2", proposed: ""}]);
    // Where the file and the earlier choice say different things, its own file is the better guess.
    expect(saved([day1, named("day2", [null, "DAPI"])])).toEqual([[["day2"], "c1 null measure", "c2 DAPI nuclear"]]);
  });
  it("lends the names that were given before to colours without one, and keeps the roles", () => {
    const before = named("before", ["DAPI", "NPM1", "old dye"], ["nuclear", "measure", "unused"]);
    expect(saved([before, named("a", [null, null, null]), named("b", ["Hoechst", "FBL", null]), named("c", ["DAPI", null, "GFP"])])).toEqual([
      [["a"], "c1 DAPI nuclear", "c2 NPM1 measure", "c3 old dye unused"], [["b"], "c1 Hoechst nuclear", "c2 FBL measure", "c3 old dye unused"], [["c"], "c1 DAPI nuclear", "c2 NPM1 measure", "c3 GFP measure"]]);
    // The name of the nuclear stain is lent to no other colour.
    const item = nuclearItems([named("before", ["Hoechst", null], ["nuclear", "measure"]), named("later", [null, "DAPI"])])[0];
    expect(rolesOf(item, "c2")).toEqual([{channel_id: "c1", stain: null, role: "measure"}, {channel_id: "c2", stain: "DAPI", role: "nuclear"}]);
  });
  it("saves the names that every image has in its own file", () => {
    const before = named("before", ["DAPI", "NPM1"], ["nuclear", "measure"]), later = named("a", ["Hoechst 33342", "npm1"]);
    later.channels[0].matched = "name";
    expect(saved([before, later, named("b", ["dapi", "NPM1"])])).toEqual([[["a"], "c1 Hoechst 33342 nuclear", "c2 npm1 measure"], [["b"], "c1 dapi nuclear", "c2 NPM1 measure"]]);
    // A colour that the file calls EdU, and no list knows, is given no other name, and stays without a stain.
    const called = {...named("c", ["DAPI", null]), channels: [named("c", ["DAPI"]).channels[0], {id: "c2", label: "EdU", stain: null, role: null, stainSource: "filename"}]};
    expect(saved([before, called])).toEqual([[["c"], "c1 DAPI nuclear", "c2 null measure"]]);
  });
  it("knows the nuclei in a file that is called so", () => {
    const image = (id: string, ...labels: string[]): SetupField => ({id, label: id, paths: [], channels: labels.map((label, at) => ({id: `c${at + 1}`, label, stain: null, role: null, stainSource: "filename"}))});
    expect(nuclearItems([image("a", "抗体", "核"), image("b", "ab", "nuc")]).map(({proposed, basis}) => [proposed, basis])).toEqual([["c2", "ファイル名"], ["c2", "ファイル名"]]);
    expect(undecidedNuclei([image("a", "抗体", "c2"), image("b", "nuclei drug", "c2")])).toHaveLength(2);
  });
  it("asks for pictures of one colour by what their names say, so that no antibody becomes nuclei with them", () => {
    const image = (path: string, role: SetupChannel["role"] = null): SetupField => ({id: path, label: path, paths: [], taken: "x", channels: [{id: "c1", label: "c1", stain: null, role, stainSource: "unresolved", matched: "position"}],
      ...takenAs({read: undefined, width: 1, height: 1, channels: [{id: "c1"}] as never, paths: [path]}), });
    const kinds = (...paths: string[]) => undecidedNuclei(paths.map(path => image(path))).map(({fieldIds}) => fieldIds);
    expect(kinds("z/Cc1DAPI.tif", "z/Cc1EdU.tif", "z/Cc2DAPI.tif")).toEqual([["z/Cc1DAPI.tif", "z/Cc2DAPI.tif"], ["z/Cc1EdU.tif"]]);
    expect(kinds("WT_c1.tif", "WT_c2.tif", "KO_c01.tif", "KO_c02.tif")).toEqual([["WT_c1.tif", "KO_c01.tif"], ["WT_c2.tif", "KO_c02.tif"]]);
    // Words that nobody knows part the images where they come in sets: they can be stains, and can be treatments. Beside a name that is
    // known they are stains; alone they are no reason to ask.
    expect(kinds("1_Ki67.tif", "1_DAPI.tif", "2_Ki67.tif", "2_DAPI.tif")).toEqual([["1_Ki67.tif", "2_Ki67.tif"], ["1_DAPI.tif", "2_DAPI.tif"]]);
    expect(nuclearItems(["1_Ki67.tif", "1_X.tif", "2_Ki67.tif", "2_X.tif"].map(path => image(path))).map(({fieldIds}) => fieldIds)).toEqual([["1_Ki67.tif", "2_Ki67.tif"], ["1_X.tif", "2_X.tif"]]);
    // Images that are called as it came, or after their groups, show one colour alone: nothing is asked.
    expect(kinds("a.czi", "b.czi", "mouse 3 left.czi", "WT_1.czi", "WT_12.czi")).toEqual([]);
    expect(kinds("1_WT.tif", "1_KO.tif", "2_WT.tif", "2_KO.tif")).toEqual([]);expect(kinds("WT_c1.tif", "KO_c1.tif", "other.tif")).toEqual([]);
    // The files of an image can stand in any order.
    const two = (...paths: string[]): SetupField => ({...image(paths[0]), channels: ["ch1", "ch2"].map(id => ({id, label: id.toUpperCase(), stain: null, role: null, stainSource: "unresolved"})), ...takenAs({read: undefined, width: 1, height: 1, channels: [{}, {}] as never, paths})});
    expect(undecidedNuclei([two("03_CH1.tif", "03_CH2.tif"), two("09_CH2.tif", "09_CH1.tif")])).toHaveLength(1);
    // So for pictures of red, green and blue. Among them, and in files of several colours, other words say nothing.
    const three = (path: string): SetupField => ({...image(path), channels: ["red", "green", "blue"].map(id => ({id, label: id, stain: null, role: null, stainSource: "ome_metadata"})),
      ...takenAs({read: undefined, width: 1, height: 1, channels: [{}, {}, {}] as never, paths: [path]})});
    expect(undecidedNuclei(["Cc1DAPI.tif", "Cc1EdU.tif", "WT.tif", "KO.tif", "DMSO 3.tif"].map(three)).map(({fieldIds}) => fieldIds)).toEqual([["Cc1DAPI.tif"], ["Cc1EdU.tif"], ["WT.tif", "KO.tif", "DMSO 3.tif"]]);
    // The answer for one kind says nothing of images of another one that come later; for its own it does.
    expect(nuclearItems([image("WT_c1.tif", "nuclear"), image("KO_c1.tif"), image("KO_c2.tif")]).map(({fieldIds, proposed}) => [fieldIds, proposed])).toEqual([[["KO_c1.tif"], "c1"], [["KO_c2.tif"], ""]]);
  });
  /** The same, taken in another way: with another microscope, in another kind of file, or in other pixels. */
  const taken = (how: string, field: SetupField, matched: SetupChannel["matched"] = "position"): SetupField => ({...field, taken: how, channels: field.channels.map(channel => ({...channel, matched}))});
  it("never lets the number of a colour say which one shows the nuclei: only images that were taken alike follow it", () => {
    const day1 = taken("A", named("day1", [null, null], ["nuclear", "measure"])), plain = named("later", [null, null]);
    expect(saved([day1, taken("A", plain)])).toEqual([[["later"], "c1 null nuclear", "c2 null measure"]]);
    for (const matched of ["position", "number"] as const) {
      expect(saved([day1, taken("B", plain, matched)])).toEqual([]);
      expect(undecidedNuclei([day1, taken("B", plain, matched)])).toMatchObject([{fieldId: "later", proposed: ""}]);
    }
    // Wavelengths that the files record, and the colour in which they show it, are more than a number.
    for (const matched of ["wavelength", "shade"] as const) expect(saved([day1, taken("B", plain, matched)])).toHaveLength(1);
    // Names that the researcher gave to numbers are not lent either.
    expect(undecidedNuclei([taken("A", named("day1", ["DAPI", "NPM1"], ["nuclear", "measure"])), taken("B", plain)])[0].channels.map(({stain}) => stain)).toEqual([null, null]);
    // Once it is said for one of them, the others of that microscope follow it, and those of the first one theirs.
    const day2 = taken("B", named("day2", [null, null], ["measure", "nuclear"]));
    expect(saved([day1, day2, taken("B", plain), taken("A", named("more", [null, null]))])).toEqual([[["later"], "c1 null measure", "c2 null nuclear"], [["more"], "c1 null nuclear", "c2 null measure"]]);
  });
  it("lets the pixels say which colour shows the nuclei where no name and no image before does, all images of a kind together", () => {
    const seen = (id: string, nuclei?: string, names: Array<string | null> = [null, null]): SetupField => ({...named(id, names), ...(nuclei ? {nuclei} : {})});
    const many = ["a", "b", "c", "d", "e", "f"];
    expect(saved([...many.map(id => seen(id, id === "b" ? undefined : "c2")), seen("wrong", "c1"), seen("g", "c2")])).toEqual([[[...many, "wrong", "g"], "c1 null measure", "c2 null nuclear"]]);
    expect(undecidedNuclei([seen("a"), seen("b")])).toMatchObject([{fields: 2, proposed: ""}]);
    // One among many that say nothing is a guess, and gives way to what most of them are like.
    expect(nuclearItems([seen("a", "c1"), ...many.slice(1).map(id => seen(id))])).toMatchObject([{fields: 6, proposed: "c1"}]);
    expect(nuclearItems([seen("a", "c1"), ...many.slice(1).map(id => ({...seen(id), likely: "c2"}))])).toMatchObject([{fields: 6, proposed: "c2"}]);
    expect(saved([seen("a", "c1"), seen("b")])).toEqual([[["a", "b"], "c1 null nuclear", "c2 null measure"]]);
    // Where they do not agree, each is what it says itself, and only those that say nothing are asked for.
    const apart = [seen("a", "c1"), seen("b", "c2"), seen("c"), seen("d", "c2"), seen("e", "c2")];
    expect(saved(apart)).toEqual([[["a"], "c1 null nuclear", "c2 null measure"], [["b", "d", "e"], "c1 null measure", "c2 null nuclear"]]);
    expect(undecidedNuclei(apart).map(({fieldIds}) => fieldIds)).toEqual([["c"]]);
    // The colours of one day are swapped: its folder says so together, however few they are beside the others.
    const on = (day: string, id: string, nuclei?: string) => ({...seen(id, nuclei), paths: [`${day}/${id}.tif`]});
    const days = [...many.map(id => on("day 1", id, "c1")), ...many.map(id => on("day 2", `${id}2`, "c1")), on("day 3", "x", "c2"), on("day 3", "y", "c2"), on("day 3", "z")];
    expect(saved(days)).toEqual([[[...many, ...many.map(id => `${id}2`)], "c1 null nuclear", "c2 null measure"], [["x", "y", "z"], "c1 null measure", "c2 null nuclear"]]);
    // What was said of images that were taken alike counts more; and a file whose name says another stain of the nuclei.
    expect(saved([named("before", [null, null], ["nuclear", "measure"]), seen("a", "c2")])).toEqual([[["a"], "c1 null nuclear", "c2 null measure"]]);
    expect(saved([seen("a", "c2", ["DAPI", null])])).toEqual([[["a"], "c1 DAPI nuclear", "c2 null measure"]]);
    // Of images of another microscope it is asked anew.
    expect(saved([taken("A", named("before", [null, null], ["nuclear", "measure"])), taken("B", seen("a", "c2"))])).toEqual([[["a"], "c1 null measure", "c2 null nuclear"]]);
  });
  it("never asks where there is one colour: it is the one", () => {
    expect(nuclearItems([named("a", [null])])).toMatchObject([{proposed: "c1", basis: "1 色"}]);
    expect(saved([named("a", ["GFP"])])).toEqual([[["a"], "c1 GFP nuclear"]]);
    // It is recorded under its own name, and never becomes DAPI by it.
    expect(saved([named("a", ["Ki67"])])).toEqual([[["a"], "c1 Ki67 nuclear"]]);
    expect(nuclearItems([{...named("a", [null]), channels: [{id: "c1", label: "Ki67", stain: null, role: null, stainSource: "filename"}]}])).toMatchObject([{proposed: "c1", channels: [{label: "Ki67", stain: null}]}]);
    // Light through the sample shows no stain: beside a colour it is none to choose, and alone it is a picture to look at.
    expect(saved([{...named("a", [null, "TRITC"]), through: ["c1"]}])).toEqual([[["a"], "c1 null measure", "c2 TRITC nuclear"]]);
    expect(nuclearItems([{...named("a", [null]), through: ["c1"]}])).toEqual([]);
    // What is measured already, such as cells drawn by hand, keeps the stains it was measured under; a stain that a name tells is as before.
    expect(saved([{...named("a", [null]), measured: true}, named("b", [null])])).toEqual([[["b"], "c1 null nuclear"]]);
    expect(saved([{...named("a", ["DAPI"]), measured: true}, named("b", ["DAPI"])])).toEqual([[["a", "b"], "c1 DAPI nuclear"]]);
    // Where the researcher said that such images show no nuclei, it stays so.
    expect(nuclearItems([named("before", [null], ["measure"]), named("later", [null])])).toEqual([]);
  });
  it("takes the best guess of the pixels where they do not tell, and never over what is told", () => {
    const like = (id: string, likely?: string, names: Array<string | null> = [null, null]): SetupField => ({...named(id, names), ...(likely ? {likely} : {})});
    expect(nuclearItems([like("a", "c2")])).toMatchObject([{proposed: "c2", basis: "画像"}]);
    // Of many images of a kind, what most of them show; of two that count the same, the first.
    expect(saved([like("a", "c1"), like("b", "c2"), like("c", "c2"), like("d")])).toEqual([[["a", "b", "c", "d"], "c1 null measure", "c2 null nuclear"]]);
    expect(nuclearItems([like("a", "c2"), like("b", "c1")])).toMatchObject([{fields: 2, proposed: "c2"}]);
    // One image that tells, or a choice made before, is not overruled by many guesses.
    expect(saved([{...named("a", [null, null]), nuclei: "c1"}, like("b", "c2"), like("c", "c2")].slice(0, 2))).toEqual([[["a", "b"], "c1 null nuclear", "c2 null measure"]]);
    expect(nuclearItems([named("before", [null, null], ["nuclear", "measure"]), like("a", "c2")])).toMatchObject([{proposed: "c1", basis: "前の画像"}]);
    // A structure or an antibody that its name tells is not taken for the nuclei.
    expect(undecidedNuclei([like("a", "c1", ["Lamin", null]), like("b", "c1", ["抗体", null])])).toHaveLength(2);
  });
  it("asks nothing of a photograph: its nuclei are dark, and nothing is detected in it", () => {
    expect(undecidedNuclei([{...named("a", [null, null, null]), bright: true}, named("b", [null, null])])).toMatchObject([{fieldIds: ["b"]}]);
  });
  it("follows most of the images before, not one that was corrected alone", () => {
    const some = (count: number, ...roles: Array<SetupChannel["role"]>) => Array.from({length: count}, (_, at) => named(`${roles[0]}${at}`, [null, null], roles)), later = named("later", [null, null]);
    expect(saved([...some(1, "measure", "nuclear"), ...some(3, "nuclear", "measure"), later])).toEqual([[["later"], "c1 null nuclear", "c2 null measure"]]);
    expect(undecidedNuclei([...some(1, "measure", "nuclear"), ...some(1, "nuclear", "measure"), later])).toHaveLength(1);
  });
  it("decides for each image: one that says something else holds none of the others back", () => {
    const day1 = named("day1", [null, null], ["nuclear", "measure"]);
    expect(saved([day1, named("a", [null, null]), named("turned", ["GFP", "DAPI"]), named("b", [null, null])])).toEqual([[["a", "b"], "c1 null nuclear", "c2 null measure"], [["turned"], "c1 GFP measure", "c2 DAPI nuclear"]]);
  });
  it("asks nothing where the researcher said that no image shows nuclei, unless a later file names a nuclear stain that was not there", () => {
    const none = named("before", ["DAPI", null], ["measure", "measure"]);
    expect(nuclearItems([none, named("same", ["DAPI", null]), named("unnamed", [null, null])])).toEqual([]);
    expect(saved([named("before", [null, null], ["measure", "measure"]), named("later", [null, "DAPI"])])).toEqual([[["later"], "c1 null measure", "c2 DAPI nuclear"]]);
  });
  it("asks for each kind of images by itself, and saves the answer for that kind alone", () => {
    const items = undecidedNuclei([named("a", [null, null]), named("b", ["NPM1", "FBL"]), named("c", [null, null])]);
    expect(items.map(({fieldIds}) => fieldIds)).toEqual([["a", "c"], ["b"]]);
    expect(rolesOf(items[1], "")).toEqual([{channel_id: "c1", stain: "NPM1", role: "measure"}, {channel_id: "c2", stain: "FBL", role: "measure"}]);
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
    expect(setup.stains).toEqual([{fieldIds: fields().map(({id}) => id), assignments: [{channel_id: "c1", stain: "Hoechst", role: "nuclear"}, {channel_id: "c2", stain: "NPM1", role: "measure"}, {channel_id: "c3", stain: "5-EU", role: "measure"}]}]);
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
    expect(automaticSetup(unnamed, null)).toMatchObject({stains: [], design: {layout: "pair"}});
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

describe("how an image was taken", () => {
  const read = (form: string) => ({read: {lines: [], note: null, how: {form, colours: []} as never}, width: 512, height: 512});
  it("says what the service has seen: the colour of the nuclei, and a bright ground", () => {
    expect(takenAs({read: {lines: [], note: null, how: {form: "x", nuclei: "c2", bright_ground: true, colours: [{channel_id: "c1", transmitted: true}, {channel_id: "c2"}]} as never}, width: 1, height: 1})).toMatchObject({nuclei: "c2", bright: true, through: ["c1"]});
    expect(takenAs({read: {lines: [], note: null, how: {form: "x", nuclei_likely: "c2", colours: []} as never}, width: 1, height: 1})).toMatchObject({likely: "c2"});
    expect(takenAs(read("CZI C2"))).not.toHaveProperty("nuclei");
  });
  it("is its form with the size of its pixels, and that of the picture only where the file does not say theirs", () => {
    expect(takenAs({...read("CZI C2"), pixelSizeUm: {x: .1032, y: .1032}, width: 10})).toEqual(takenAs({...read("CZI C2"), pixelSizeUm: {x: .10321, y: .10321}}));
    expect(takenAs({...read("CZI C2"), pixelSizeUm: {x: .2, y: .2}})).not.toEqual(takenAs({...read("CZI C2"), pixelSizeUm: {x: .1, y: .1}}));
    expect(takenAs({...read("TIFF C2"), pixelSizeUm: null})).not.toEqual(takenAs({...read("TIFF C2"), pixelSizeUm: null, width: 1024}));
  });
});
