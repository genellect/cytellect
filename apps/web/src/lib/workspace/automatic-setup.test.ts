import {describe, expect, it} from "vitest";
import {unusedMarks, unusedText} from "./assignment-suggestions";
import {addRun, assignEach, emptyDesign, type ExperimentDesign} from "./experiment-design";
import {automaticSetup, groupedDesign, groupingItem, nuclearItems, rearranged, nuclearStain, placedBy, rolesOf, rolesSaved, takenAs, undecidedNuclei, type SetupChannel, type SetupField} from "./automatic-setup";
import {controlGroup} from "./channel-words";
import RELEASED from "./released-designs.json";
import type {Decided} from "./api-adapter";
import ADDED from "./added-image-roles.json";
import {reviewField} from "./review-preview";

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
    expect(items).toEqual([{fieldId: "Rep1-未処理", fieldIds: fields().map(({id}) => id), fields: 6, proposed: "c1", basis: "OME の名前", decided: "name",
      channels: ["Hoechst", "NPM1", "5-EU"].map((stain, at) => ({id: `c${at + 1}`, label: stain, stain, unused: false}))}]);
  });
  it("knows DAPI, Hoechst and DRAQ with a dye number, and nothing from numbers, colours or unresolved names", () => {
    for (const stain of ["DAPI", "Hoechst 33342", "Hoechst33258", "DRAQ5", "draq7"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(true);
    for (const stain of ["c1", "Blue", "NPM1", "GFP", "DNA"]) expect(nuclearStain({id: "c", label: stain, stain, role: null, stainSource: "filename"})).toBe(false);
    expect(nuclearStain({id: "c", label: "DAPI", stain: "DAPI", role: null, stainSource: "unresolved"})).toBe(false);
    expect(nuclearStain({id: "c1", label: "c1", stain: null, role: null})).toBe(false);
  });
  /** An image as the workspace hands it over: `before` with the roles that are saved of it. */
  const image = (id: string, field: unknown, roles: unknown[]): SetupField => {
    const read = reviewField({id, metadata: {}, ...field as object} as never, 0, {version: 1, assignments: roles as never, global_field_ids: ["before"], groups: []});
    return {id, label: read.label, channels: read.channels, ...(read.fileChannels ? {file: read.fileChannels} : {}), paths: [...read.paths ?? []], ...takenAs(read), added: true};
  };
  it.each(ADDED)("an image added to an analysis read earlier takes the roles, and not the names that came from the name of a file: $name", ({before, added, roles, saved}) => {
    expect(automaticSetup([image("before", before, roles), image("added", added, roles)], null)?.stains).toMatchObject([{fieldIds: ["added"], assignments: saved}]);
  });
  it("a stain that a person entered, or that the file records, goes with the role", () => {
    const [{before, added, roles}] = ADDED, entered = roles.map((role, at) => ({...role, stain: at ? "Lamin" : null}));
    expect(automaticSetup([image("before", before, entered), image("added", added, entered)], null)?.stains[0].assignments).toEqual(entered);
    const recorded = {...before, image_info: {...before.image_info, channels: before.image_info.channels.map((channel, at) => ({...channel, stain: at ? "NPM1" : null, label: at ? "NPM1" : "c1", identity_source: at ? "ome_metadata" : "unresolved"}))}};
    expect(automaticSetup([image("before", recorded, roles.map((role, at) => ({...role, stain: at ? "NPM1" : null}))), image("added", added, roles)], null)?.stains[0].assignments.map(({stain}) => stain)).toEqual([null, "NPM1"]);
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
  it("takes images that were taken alike for the same colours, and lets those of another microscope follow them as a guess alone", () => {
    const day1 = taken("A", named("day1", [null, null], ["nuclear", "measure"])), plain = named("later", [null, null]);
    expect(saved([day1, taken("A", plain)])).toEqual([[["later"], "c1 null nuclear", "c2 null measure"]]);
    for (const matched of ["position", "number"] as const) {
      expect(nuclearItems([day1, taken("B", plain, matched)])).toMatchObject([{fieldId: "later", proposed: "c1", basis: "画像", decided: "image"}]);
      // What its own pixels are sure of comes first.
      expect(nuclearItems([day1, {...taken("B", plain, matched), nuclei: "c2"}])).toMatchObject([{proposed: "c2"}]);
    }
    // Wavelengths that the files record, and the colour in which they show it, are more than a number.
    for (const matched of ["wavelength", "shade"] as const) expect(saved([day1, taken("B", plain, matched)])).toHaveLength(1);
    // Names that the researcher gave to numbers are not lent either.
    expect(nuclearItems([taken("A", named("day1", ["DAPI", "NPM1"], ["nuclear", "measure"])), taken("B", plain)])[0].channels.map(({stain}) => stain)).toEqual([null, null]);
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
    // Where they do not agree, each is what it says itself, and those that say nothing are what most of the others are.
    const apart = [seen("a", "c1"), seen("b", "c2"), seen("c"), seen("d", "c2"), seen("e", "c2")];
    expect(saved(apart)).toEqual([[["a"], "c1 null nuclear", "c2 null measure"], [["b", "d", "e"], "c1 null measure", "c2 null nuclear"], [["c"], "c1 null measure", "c2 null nuclear"]]);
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
    // Of many images of a kind, what most of them show; of two that count the same, the first colour, whichever image came first.
    expect(saved([like("a", "c1"), like("b", "c2"), like("c", "c2"), like("d")])).toEqual([[["a", "b", "c", "d"], "c1 null measure", "c2 null nuclear"]]);
    for (const two of [[like("a", "c2"), like("b", "c1")], [like("b", "c1"), like("a", "c2")]]) expect(nuclearItems(two)).toMatchObject([{fields: 2, proposed: "c1"}]);
    // One image that tells, or a choice made before, is not overruled by many guesses.
    expect(saved([{...named("a", [null, null]), nuclei: "c1"}, like("b", "c2"), like("c", "c2")].slice(0, 2))).toEqual([[["a", "b"], "c1 null nuclear", "c2 null measure"]]);
    expect(nuclearItems([named("before", [null, null], ["nuclear", "measure"]), like("a", "c2")])).toMatchObject([{proposed: "c1", basis: "前の画像"}]);
    // A structure or an antibody that its name tells is not taken for the nuclei.
    expect(undecidedNuclei([like("a", "c1", ["Lamin", null]), like("b", "c1", ["抗体", null])])).toHaveLength(2);
  });
  /** What stands in the end when images come in these steps, each with what the screen saves of all that are there. */
  const inSteps = (steps: readonly (readonly SetupField[])[], person: Record<string, Partial<SetupField>> = {}) => {
    const roles = new Map<string, {assignments: readonly {channel_id: string; stain: string | null; role: "nuclear" | "measure" | "unused"}[]; decided?: Decided}>(), there: SetupField[] = [];
    let saves = 0;
    for (const step of steps) {
      there.push(...step);
      for (;;) {
        const now = there.map(field => {const own = roles.get(field.id);if (!own) return field;
          return {...field, ...rolesSaved({decided: own.decided, fileChannels: field.channels as never, channels: field.channels.map(channel => ({...channel, ...own.assignments.find(({channel_id}) => channel_id === channel.id), stainSource: "assignment"})) as never}, !!person[field.id]?.measured), ...person[field.id]};});
        const stains = automaticSetup(now, null)?.stains ?? [];
        if (!stains.length) break;
        expect(++saves).toBeLessThan(20);
        for (const {fieldIds, assignments, decided} of stains) for (const id of fieldIds) roles.set(id, {assignments, decided});
      }
    }
    return Object.fromEntries(there.map(({id}) => [id, roles.get(id)?.assignments.find(({role}) => role === "nuclear")?.channel_id ?? ""]).sort());
  };
  const both = (one: SetupField[], other: SetupField[], person?: Record<string, Partial<SetupField>>) => [[[...one, ...other]], [one, other], [other, one], [...one, ...other].map(field => [field]), [...other, ...one].map(field => [field])].map(steps => inSteps(steps, person));
  it("gives the same colours in one addition and in several, in any order: a guess is no evidence for the images after it", () => {
    const told = ["b", "c", "d", "e"].map(id => ({...named(id, [null, null]), nuclei: "c2"})), like = {...named("a", [null, null]), likely: "c1"};
    for (const end of both([like], told)) expect(end).toEqual({a: "c2", b: "c2", c: "c2", d: "c2", e: "c2"});
    // Pixels that are sure are none either: with the others, these are not agreed any more, and each image has its own.
    for (const end of both([{...like, likely: undefined, nuclei: "c1"}], told)) expect(end).toEqual({a: "c1", b: "c2", c: "c2", d: "c2", e: "c2"});
    // A name in one file counts for the others that were taken alike, also when it comes last.
    for (const end of both([like], [named("n", ["GFP", "DAPI"])])) expect(end).toEqual({a: "c2", n: "c2"});
    // Images that are measured keep the colour that they were measured with; the later ones have what their own pixels say.
    expect(inSteps([[like], told], {a: {measured: true}})).toEqual({a: "c1", b: "c2", c: "c2", d: "c2", e: "c2"});
  });
  it("has behind a role that is taken from other images what stands behind theirs, and never more", () => {
    const two = (id: string): SetupField => named(id, [null, null]), of = (id: string, decided?: Decided, measured = false): SetupField => ({...two(id), measured, ...rolesSaved({decided, fileChannels: two(id).channels as never,
      channels: two(id).channels.map(channel => ({...channel, role: channel.id === "c2" ? "nuclear" : "measure", stainSource: "assignment"})) as never}, measured)});
    const later = (...before: SetupField[]) => nuclearItems([...before, two("later")]).filter(({fieldIds}) => fieldIds.includes("later")).map(({proposed, decided}) => [proposed, decided]);
    expect(later(of("a"))).toEqual([["c2", "as_person"]]);expect(later(of("a", "name"))).toEqual([["c2", "as_name"]]);
    expect(later(of("a"), of("b", "name"))).toEqual([["c2", "as_name"]]);
    // A guess is none for the next one, whether it was measured or not; what was taken and is measured keeps what it had.
    expect(later(of("a", "image", true))).toEqual([["", "image"]]);
    expect(later(of("a", "as_person", true))).toEqual([["c2", "as_person"]]);expect(later(of("a", "as_name", true))).toEqual([["c2", "as_name"]]);
    // A guess is saved anew when somebody says the same. What was taken over is not decided again.
    const saved = (...fields: SetupField[]) => automaticSetup(fields, null)?.stains.map(({fieldIds, decided}) => [fieldIds, decided]);
    expect(saved(of("a"), of("b", "image"))).toEqual([[["b"], "as_person"]]);expect(saved(of("a"), of("b", "as_person"))).toBeUndefined();expect(saved(of("a", "name"), of("b", "as_person"))).toBeUndefined();
  });
  it("leaves a role that was taken over as it is, whatever becomes of the image that it was taken from", () => {
    const two = (id: string): SetupField => ({...named(id, [null, null]), likely: "c1"}), of = (id: string, nuclei: string, decided?: Decided): SetupField => ({...two(id), ...rolesSaved({decided, fileChannels: two(id).channels as never,
      channels: two(id).channels.map(channel => ({...channel, role: channel.id === nuclei ? "nuclear" : "measure", stainSource: "assignment"})) as never}, false)});
    const later = [of("b", "c2", "as_person"), of("d", "c2", "as_name")], a = of("a", "c2");
    for (const now of [{...a, excluded: true}, {...a, reference: true}, of("a", "c1"), of("a", "")]) expect(automaticSetup([now, ...later], null)).toBeNull();
    // What was said of an image that is left out, or only looked at, is said of the colours all the same.
    for (const now of [{...a, excluded: true}, {...a, reference: true}]) expect(automaticSetup([now, two("e")], null)?.stains).toMatchObject([{fieldIds: ["e"], assignments: [{role: "measure"}, {role: "nuclear"}], decided: "as_person"}]);
    // A guess there says nothing.
    expect(automaticSetup([{...of("a", "c2", "image"), excluded: true}, two("e")], null)?.stains).toMatchObject([{fieldIds: ["e"], assignments: [{role: "nuclear"}, {role: "measure"}], decided: "image"}]);
  });
  it("follows a person who set a wrong name right, for the later images whose files say the same", () => {
    const wrong = (id: string): SetupField => named(id, ["DAPI", "GFP", null]);
    const said = (id: string, nuclei: string, decided?: "name", stains: Array<string | null> = ["DAPI", "GFP", null]): SetupField => {const file = wrong(id).channels as never;
      return {...wrong(id), ...rolesSaved({decided, fileChannels: file, channels: wrong(id).channels.map((channel, at) => ({...channel, stain: stains[at], label: stains[at] ?? channel.label, role: channel.id === nuclei ? "nuclear" : "measure", stainSource: "assignment"})) as never}, false)};};
    const nuclei = (...before: SetupField[]) => nuclearItems([...before, wrong("later")]).map(({fieldIds, proposed, decided, channels}) => [fieldIds, proposed, decided, channels.map(({stain}) => stain)]);
    // Nobody has said anything against it: the name.
    expect(nuclei(said("a", "c1", "name"), said("b", "c1", "name"))).toEqual([[["later"], "c1", "name", ["DAPI", "GFP", null]]]);
    expect(nuclei(said("a", "c2"), said("b", "c2"))).toEqual([[["later"], "c2", "as_person", ["DAPI", "GFP", null]]]);
    // Also when the person called them otherwise: the same names mean the same.
    expect(nuclei(said("a", "c2", undefined, ["GFP", "DAPI", null]))).toEqual([[["later"], "c2", "as_person", ["GFP", "DAPI", null]]]);
    // None of the colours shows nuclei, whatever they are called.
    expect(nuclei(said("a", ""))).toEqual([]);
    // One image of several was set right for itself; the others stand as they are called.
    expect(nuclei(said("a", "c2"), said("b", "c1", "name"), said("c", "c1", "name"))).toEqual([[["later"], "c1", "name", ["DAPI", "GFP", null]]]);
    // Other names: nothing was said of them.
    expect(nuclearItems([said("a", "c2"), named("later", ["Hoechst", "NPM1", null])])).toMatchObject([{proposed: "c1", decided: "name"}]);
  });
  it("hears a guess that was measured with its own pixels, and not with what it was guessed to be", () => {
    const two = (id: string, likely: string): SetupField => ({...named(id, [null, null]), likely});
    const measured = (id: string, nuclei: string, likely: string): SetupField => ({...two(id, likely), measured: true, ...rolesSaved({decided: "image", fileChannels: two(id, likely).channels as never,
      channels: two(id, likely).channels.map(channel => ({...channel, role: channel.id === nuclei ? "nuclear" : "measure", stainSource: "assignment"})) as never}, true)});
    const later = ["b", "c", "d"].map(id => two(id, "c2")), found = (...before: SetupField[]) => nuclearItems([...before, ...later]).map(({fieldIds, proposed}) => [fieldIds, proposed]);
    expect(found(measured("a", "c1", "c1"))).toEqual([[["b", "c", "d"], "c2"]]);
    // Its pixels count as those of any other: with three more that are like the first colour, that one has most.
    expect(found(...["w", "x", "y", "z"].map(id => measured(id, "c1", "c1")))).toEqual([[["b", "c", "d"], "c1"]]);
    expect(found(...["w", "x", "y", "z"].map(id => measured(id, "c1", "c2")))).toEqual([[["b", "c", "d"], "c2"]]);
    // What a person chose is evidence.
    expect(found({...measured("a", "c1", "c1"), decided: undefined})).toEqual([[["b", "c", "d"], "c1"]]);
  });
  it("says nothing of a measured image whose results could not be read", () => {
    const image = {...named("a", ["DAPI", null]), measured: true};
    expect(nuclearItems([image])).toHaveLength(1);
    expect(nuclearItems([{...image, unread: true}])).toEqual([]);
  });
  it("takes back the only colour when images of another one come, in any order", () => {
    const image = (path: string, stain: string | null = null): SetupField => ({id: path, label: path, paths: [path], taken: "x", channels: [{id: stain ? "dapi" : "c1", label: stain ?? "c1", stain, role: null, stainSource: stain ? "filename" : "unresolved"}],
      ...takenAs({read: undefined, width: 1, height: 1, channels: [{id: "c1"}] as never, paths: [path]})});
    expect(inSteps([[image("1_Ki67.tif")]])).toEqual({"1_Ki67.tif": "c1"});
    for (const end of both([image("1_Ki67.tif")], [image("1_DAPI.tif", "DAPI")])) expect(end).toEqual({"1_DAPI.tif": "dapi", "1_Ki67.tif": ""});
    for (const end of both([image("WT_c2.tif")], [image("WT_c1.tif")])) expect(end).toEqual({"WT_c1.tif": "", "WT_c2.tif": ""});
    expect(undecidedNuclei([{...image("WT_c2.tif"), standing: [{channel_id: "c1", stain: null, role: "measure"}], decided: "image"}, image("WT_c1.tif")])).toHaveLength(2);
  });
  it("guesses images with the same colours together, whatever their pixel size", () => {
    const at = (id: string, size: string, more: Partial<SetupField>) => ({...taken(size, named(id, [null, null])), ...more});
    const near = ["a", "b", "c"].map(id => at(id, "0.1", {likely: "c1"})), far = [at("d", "0.2", {likely: "c2"})];
    for (const end of both(near, far)) expect(end).toEqual({a: "c1", b: "c1", c: "c1", d: "c1"});
    // What a set is sure of counts for it, and is the best guess for the others.
    for (const end of both(near, [{...far[0], nuclei: "c2"}])) expect(end).toEqual({a: "c2", b: "c2", c: "c2", d: "c2"});
    for (const end of both(near.map(field => ({...field, nuclei: "c1"})), [{...far[0], nuclei: "c2"}])) expect(end).toEqual({a: "c1", b: "c1", c: "c1", d: "c2"});
  });
  it("asks nothing of a photograph: its nuclei are dark, and nothing is detected in it", () => {
    expect(undecidedNuclei([{...named("a", [null, null, null]), bright: true}, named("b", [null, null])])).toMatchObject([{fieldIds: ["b"]}]);
  });
  it("follows most of the images before, not one that was corrected alone", () => {
    const some = (count: number, ...roles: Array<SetupChannel["role"]>) => Array.from({length: count}, (_, at) => named(`${roles[0]}${at}`, [null, null], roles)), later = named("later", [null, null]);
    expect(saved([...some(1, "measure", "nuclear"), ...some(3, "nuclear", "measure"), later])).toEqual([[["later"], "c1 null nuclear", "c2 null measure"]]);
    // Half and half is no evidence, and still the best guess: the first colour.
    expect(nuclearItems([...some(1, "measure", "nuclear"), ...some(1, "nuclear", "measure"), later])).toMatchObject([{proposed: "c1", basis: "画像"}]);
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
    // The names alone tell the same as the folders; names that only count tell nothing.
    expect(groupingItem(null, fields().map(field => ({...field, paths: [field.paths[0].split("/").at(-1)!]})))).toMatchObject({groups: ["未処理", "ActD"], runs: 3, fields: 6});
    expect(groupingItem(null, fields().map((field, at) => ({...field, paths: [`image_${at + 1}.tif`]})))).toBeNull();
    expect(groupingItem(null, [...fields(), {id: "x", label: "x", channels: channels(), paths: ["Rep1/CX/x.tif"]}])).toBeNull();
  });
});

describe("names that mean a control", () => {
  it("knows the usual ones as a whole label or a word of it", () => {
    for (const label of ["Untreated", "DMSO", "WT", "Control", "siControl", "未処理", "対照", "DMSO 0.1%", "wild type"]) expect(controlGroup([label, "ActD"])).toBe(label);
  });
  it("knows what is healthy, and what was not done to a sample", () => {
    for (const label of ["Healthy", "Normal", "normal chow", "Normal glucose", "Normoxia", "unaffected", "non-diseased", "Nondiabetic", "non-tumor", "untransfected", "non-targeting siRNA", "Non targeting", "siNT", "not infected", "uninjected", "non-irradiated",
      "naive", "Na\u00efve", "PBS", "健常", "健常者", "正常", "正常組織", "無刺激", "未刺激", "未感染", "未感染細胞"]) expect(controlGroup([label, "ActD"]), label).toBe(label);
    expect(controlGroup(["CRISPR", "DMD", "Healthy"])).toBe("Healthy");
    // Short forms count only alone: SPT5-CTR is a piece of a protein.
    expect(controlGroup(["Con", "Pal"])).toBe("Con");
    expect(controlGroup(["ctr", "HB1"])).toBe("ctr");
    expect(controlGroup(["SPT5-CTR", "SPT5"])).toBeNull();
  });
  it("takes none of them from another word, nor what often means something else", () => {
    for (const label of ["normalized", "abnormal", "unhealthy", "not normal", "hypoxia", "HC", "basal", "blank", "conA", "infected", "nonpermissive"]) expect(controlGroup([label, "ActD"]), label).toBeNull();
    // Stem cells and T cells are naive or not: none of them is the control.
    expect(controlGroup(["naive", "primed"])).toBeNull();
    expect(controlGroup(["Naive T", "Memory T", "Effector T"])).toBeNull();
  });
  it("a wild type is the control of the same protein or line, and of no other", () => {
    expect(controlGroup(["NPM1 WT", "NPM1 K239A", "NPM1 dN"])).toBe("NPM1 WT");expect(controlGroup(["Cond02_WT", "Cond01_mNG", "Cond03_E250Q"])).toBe("Cond02_WT");
    expect(controlGroup(["A549 WT RAW", "t0", "RSV MOI 0 RSV RAW"])).toBeNull();expect(controlGroup(["NPM1 WT", "NCL dC", "NPM1 dN", "FBL K102A", "NCL dN"])).toBeNull();
  });
  it("guesses nothing from two such names, none, or a positive control", () => {
    expect(controlGroup(["DMSO", "Untreated"])).toBeNull();
    expect(controlGroup(["Healthy", "Untreated", "Drug"])).toBeNull();
    // The control of one other group is not that of all.
    expect(controlGroup(["naive lymph node", "immunized lymph node", "liver", "lung", "spleen"])).toBeNull();
    expect(controlGroup(["naive lymph node", "immunized lymph node"])).toBe("naive lymph node");
    expect(controlGroup(["HR siNC", "HR siMYC", "HR", "sorted"])).toBe("HR siNC");
    // A name that is nothing but a control goes before one that has the word in it.
    expect(controlGroup(["Healthy control", "Untreated", "Drug"])).toBe("Untreated");
    expect(controlGroup(["siA", "siB"])).toBeNull();
    expect(controlGroup(["positive control", "ActD"])).toBeNull();
  });
});

describe("what is saved without asking", () => {
  it("is the named stain and the design, once: nothing is left afterwards", () => {
    const setup = automaticSetup(fields(), null)!;
    expect(setup.stains).toEqual([{fieldIds: fields().map(({id}) => id), assignments: [{channel_id: "c1", stain: "Hoechst", role: "nuclear"}, {channel_id: "c2", stain: "NPM1", role: "measure"}, {channel_id: "c3", stain: "5-EU", role: "measure"}], decided: "name"}]);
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
  it("says where the runs and groups were read only while the images stand there", () => {
    const design = automaticSetup(fields(), null)!.design!;
    expect(placedBy(design, fields())).toBe("folder");
    const flat = fields().map(field => ({...field, paths: field.paths.map(path => path.split("/").at(-1)!)}));
    expect(placedBy(automaticSetup(flat, null)!.design, flat)).toBe("name");
    const renamedGroup = {...design, groups: design.groups.map(group => group.label === "ActD" ? {...group, label: "ActD 1 µM"} : group)} as ExperimentDesign;
    expect(placedBy(renamedGroup, fields())).toBeNull();
    expect(placedBy(design, fields().map(field => ({...field, paths: []})))).toBeNull();
    expect(placedBy(null, fields())).toBeNull();
  });
});

describe("images that come after the workspace was opened again", () => {
  const field = (path: string, added: boolean): SetupField => ({id: path, label: path, paths: [`${path}.tif`], channels: channels("nuclear"), added}), names = (day: string, ...groups: string[]) => groups.flatMap(group => [1, 2].map(at => `${day}_${group}_${at}`));
  const first = names("240512", "WT", "KO"), saved = automaticSetup(first.map(path => ({...field(path, true), paths: [`d/${path}.tif`]})), addRun(emptyDesign("pair"), {label: "2026-12-28"}))!.design!;
  const after = (design: ExperimentDesign, ...paths: string[]) => {
    const next = automaticSetup([...first.map(path => field(path, false)), ...paths.map(path => field(path, true))], design)?.design ?? design;
    return Object.fromEntries(Object.entries(next.fields ?? {}).map(([id, place]) => [id, `${next.runs!.find(run => run.id === place.run_id)!.label} ${next.groups.find(group => group.id === place.group_id)!.label}`]));
  };
  it("are read together with all others: another day is another run", () => {
    const own = after(saved, ...names("240519", "WT", "KO"));
    expect(own["240519_WT_1"]).toBe("240519 WT");expect(own["240519_KO_2"]).toBe("240519 KO");expect(own["240512_KO_1"]).toBe("2026-12-28 KO");
    // One image alone says nothing by itself.
    expect(after(saved, "240512_KO_3")["240512_KO_3"]).toBe("2026-12-28 KO");
  });
  it("of a day with one group nobody knows whether it is another run: they wait, and are not put into the run that is there", () => {
    const own = after(saved, ...names("240519", "KO"));
    expect(own["240519_KO_1"]).toBeUndefined();expect(Object.keys(own)).toHaveLength(4);
  });
  it("a third condition goes into none of the two groups", () => {
    const own = after(saved, ...names("240512", "LPS"));
    expect(own["240512_LPS_1"]).toBeUndefined();expect(Object.keys(own)).toHaveLength(4);
  });
  it("go where the researcher has put those of the same name, and move none of these", () => {
    const renamed = {...saved, groups: saved.groups.map(group => group.label === "KO" ? {...group, label: "欠損"} : group)} as ExperimentDesign, own = after(renamed, ...names("240519", "WT", "KO"), "240512_KO_3");
    expect(own["240512_KO_3"]).toBe("2026-12-28 欠損");expect(own["240519_KO_1"]).toBe("240519 欠損");expect(own["240512_KO_1"]).toBe("2026-12-28 欠損");
    const {["240512_KO_1"]: moved, ...rest} = saved.fields!, out = {...saved, fields: rest} as ExperimentDesign;
    expect(moved).toBeDefined();expect(after(out, "240512_WT_3")).not.toHaveProperty("240512_KO_1");
  });
});

describe("images that are added in steps", () => {
  const field = (path: string, added: boolean): SetupField => ({id: path, label: path, paths: [path], channels: channels("nuclear"), added});
  /** `open`: the images that wait stay new until they have a place, as on the screen; else only the last ones are new. */
  const steps = (parts: ReadonlyArray<readonly string[]>, open: boolean, change = (design: ExperimentDesign) => design) => {
    let design: ExperimentDesign | null = null, all: string[] = [];
    parts.forEach((part, at) => {all = [...all, ...part];const made: ExperimentDesign | null = automaticSetup(all.map(path => field(path, part.includes(path) || open && !design?.fields?.[path])), design)?.design ?? design;design = made && at === 0 ? change(made) : made;});
    return design as ExperimentDesign | null;
  };
  const RUNS = [["Rep1", "Rep2"], ["Exp1", "Exp2"], ["exp 1", "exp 2"], ["20240512", "20240519"], ["240512", "240519"], ["2024-05-12", "2024-05-19"], ["2024年5月12日", "2024年5月19日"], ["N=1", "N=2"], ["n=1", "n=2"], ["n1", "n2"], ["N1", "N2"], ["N 1", "N 2"], ["1回目", "2回目"], ["第1回", "第2回"],
    ["実験1", "実験2"], ["\u4e00回目", "\u4e8c回目"], ["#1", "#2"], ["0512", "0519"], ["R1", "R2"], ["batch1", "batch2"], ["Trial1", "Trial2"], ["1", "2"], ["Set1", "Set2"], ["mouse1", "mouse2"], ["1st", "2nd"], ["Replicate 1", "Replicate 2"], ["biorep1", "biorep2"], ["Plate1", "Plate2"], ["May12", "May19"]];
  const NAMES: Array<(run: string, group: string, image: number) => string> = [(r, g, i) => `${r}/${g}/${i}.tif`, (r, g, i) => `${r}_${g}_${i}.tif`, (r, g, i) => `${g}/${r}_${i}.tif`, (r, g, i) => `data/${g}_${r}_${i}.tif`];
  // The runs, the groups, every folder or every image as one step, forwards and backwards, for all ways to write a run.
  it.each(RUNS)("two runs (%s, %s) are never one, and no group holds another one", (first, second) => {
    for (const name of NAMES) for (const groups of [["WT", "KO"], ["WT"]]) {
      const all = [first, second].flatMap(run => groups.flatMap(group => [1, 2].map(image => ({run, group, path: name(run, group, image)})))), by = (key: (own: (typeof all)[number]) => string) => [...new Set(all.map(key))].map(own => all.filter(one => key(one) === own).map(({path}) => path));
      for (const parts of [by(({run}) => run), by(({run, group}) => `${run} ${group}`), [...by(({run, group}) => run === first ? run : `${run} ${group}`)], by(({path}) => path)]) for (const order of [parts, [...parts].reverse()]) for (const [open, change] of [[true, undefined], [false, (design: ExperimentDesign) => ({...design, groups: design.groups.map((group, at) => at ? group : {...group, label: "by hand"})})]] as const) {
        const design = steps(order, open, change), said = `${order.map(part => part.join(" ")).join(" >> ")}`;
        for (const [key, of] of [["run_id", "run"], ["group_id", "group"]] as const) {
          const held = new Map<string, Set<string>>();
          for (const own of all) {const at = design?.fields?.[own.path]?.[key];if (at) held.set(at, (held.get(at) ?? new Set()).add(own[of]));}
          for (const own of held.values()) expect([...own], said).toHaveLength(1);
        }
      }
    }
  });
  it("come where all of them come at once, also those that had to wait, and the control is found", () => {
    const labels = (design: ExperimentDesign | null) => design && Object.fromEntries(Object.entries(design.fields ?? {}).sort(([a], [b]) => a < b ? -1 : 1).map(([id, place]) => [id, `${design.runs!.find(run => run.id === place.run_id)!.label} ${design.groups.find(group => group.id === place.group_id)!.label}`]));
    for (const [run1, run2] of [["N=1", "N=2"], ["batch1", "batch2"], ["1", "2"], ["Rep1", "Rep2"]]) {
      const cell = (run: string, group: string) => [1, 2].map(image => `${run}/${group}/${image}.tif`), all = [[...cell(run1, "WT"), ...cell(run1, "KO")], cell(run2, "WT"), cell(run2, "KO")], own = steps(all, true);
      expect(labels(own)).toEqual(labels(steps([all.flat()], true)));expect(own!.runs!.map(({label}) => label)).toEqual([run1, run2]);
    }
    // The wild type first, then the knockout: the one group becomes two, and keeps its id.
    const one = steps([["Rep1/WT/1.tif", "Rep1/WT/2.tif"]], true)!, two = steps([["Rep1/WT/1.tif", "Rep1/WT/2.tif"], ["Rep1/KO/1.tif", "Rep1/KO/2.tif"]], true)!;
    expect(two.layout).toBe("pair");expect(two.groups.map(({label}) => label).sort()).toEqual(["KO", "WT"]);expect(two.groups.find(({label}) => label === "WT")!.id).toBe(one.groups[0].id);expect(two.control_group_id).toBe(one.groups[0].id);
  });
  // Parts of the first day (transfections, stainings, samples) are its runs only until a second day tells what the runs are: never two runs of one day beside another day.
  it.each([["20250310", "20250317"], ["Rep1", "Rep2"], ["n1", "n2"]])("%s, then %s: two runs, whatever each of them is divided into", (first, second) => {
    for (const part of ["Tx", "IF", "Stain", "Bio", "\u57f9\u990a", "Set", ""]) for (const name of [(run: string, at: number, group: string, image: number) => `${run}/${part}${at}/${group}_${image}.tif`, (run: string, at: number, group: string, image: number) => `Fig1/${run}/${part}${at}/${group}/${image}.tif`]) for (const open of [true, false]) {
      const day = (run: string) => [1, 2].flatMap(at => ["DMSO", "ActD"].flatMap(group => [1, 2].map(image => name(run, at, group, image)))), design = steps([day(first), day(second)], open)!, paths = Object.keys(design.fields!);
      expect(design.runs!.map(({label}) => label), name(first, 1, "DMSO", 1)).toEqual([first, second]);expect(paths).toHaveLength(16);
      expect(unusedText(unusedMarks(paths.map(id => ({id, paths: [id]})), design))).toMatch(/1\u3001(?:Set)?2$/);
    }
  });
  // Once the researcher has changed a name nothing is made anew: the next run does not come beside the parts of the first, which would be three runs of two.
  it.each([["Rep", "BR"], ["", "n"], ["Set", "n"], ["2025031", ""], ["2025031", "Set"], ["2025031", "Test"], ["2025031", "Pt"], ["2025031", "\u57f9\u990a"]])("the first %s with two %s in it, a name changed by hand, then the second: it waits", (run, part) => {
    const day = (at: number) => [1, 2].flatMap(inner => ["DMSO", "ActD"].flatMap(group => [1, 2].map(image => `${run}${at}/${part}${inner}/${group}_${image}.tif`)));
    const renamed: Array<(design: ExperimentDesign) => ExperimentDesign> = [design => ({...design, groups: design.groups.map((own, at) => at ? own : {...own, label: "by hand"})}), design => ({...design, runs: design.runs!.map((own, at) => at ? own : {...own, label: "last week"})})];
    for (const change of renamed) {
      const design = steps([day(1), day(2)], true, change)!;
      expect(design.runs).toHaveLength(2);expect(day(1).every(id => design.fields![id])).toBe(true);
    }
  });
  it("a run that was divided by hand holds the next one not back", () => {
    for (const [first, second] of [["Rep1", "Rep2"], ["20250310", "20250317"], ["n1", "n2"], ["BR1", "BR2"]]) for (const names of [[first, "dish B"], ["dish A", "dish B"], ["last week", "dish B"], [first, "P2"]]) {
      const day = (run: string) => [1, 2].flatMap(at => ["DMSO", "ActD"].flatMap(group => [1, 2].map(image => `${run}/${group}_P${at}_${image}.tif`)));
      const design = steps([day(first), day(second)], true, own => ({...own, runs: [{...own.runs![0], label: names[0]}, {...own.runs![0], id: "part", label: names[1]}], fields: Object.fromEntries(Object.entries(own.fields!).map(([id, place]) => [id, id.includes("_P2_") ? {...place, run_id: "part"} : place]))}))!;
      expect(design.runs!.map(({label}) => label), names.join()).toEqual([...names, second]);expect(day(second).every(id => design.fields![id])).toBe(true);
    }
  });
  // A folder around all images says nothing about the runs: the names are read as if it were not there.
  it.each(["Lot", "Assay", "WB", "Transfection", "\u30ed\u30c3\u30c8", "TR", "KO"])("%s with a number, each with the same groups, waits, also in a folder Fig1, and is not one run", word => {
    const images = (around: string, inner = (at: number, group: string, image: number) => `${word}${at}/${group}/${image}.tif`) => [1, 2, 3].flatMap(at => ["DMSO", "ActD"].flatMap(group => [1, 2].map(image => around + inner(at, group, image))));
    for (const around of ["", "Fig1/", "Paper/Fig1/"]) expect(steps([images(around)], true), around).toBeNull();
    // Within a day and a run they are not put together either, but for technical repeats. In the folder of a group a word that is not known may count images: one run, and the numbers are said.
    for (const around of ["20250310/", "Rep1/"]) expect(steps([images(around)], true) === null, around).toBe(word !== "TR");
    if (word !== "KO") for (const [around, inner] of [["Fig1/", (at: number, group: string, image: number) => `${group}/${word}${at}/${image}.tif`]] as const) {
      const paths = images(around, inner), design = steps([paths], true)!;
      expect(design.runs!.map(({label}) => label)).toEqual([around.slice(0, -1)]);expect(unusedText(unusedMarks(paths.map(id => ({id, paths: [id]})), design))).toContain("1\u30012\u30013");
    }
  });
  // Two lines, guides or clones of one number each, all at once and line by line: never one group.
  it.each(["KO1", "KO_1", "KO 1", "KO#1", "sg1", "si1", "sh#1", "MKL1"])("%s and the same with 2 are never put together in runs that are told", one => {
    const names: Array<(run: number, line: string, drug: string, image: number) => string> = [(r, l, d, i) => `Rep${r}/${l}_${d}/${i}.tif`, (r, l, d, i) => `Rep${r}/${l}/${d}_${i}.tif`, (r, l, d, i) => `Rep${r}/${d}_${l}_0${i}.tif`, (r, l, d, i) => `2025031${r}/${l}_${d}_0${i}.tif`];
    for (const name of names) {
      const all = [one, one.replace("1", "2")].map(line => [1, 2, 3].flatMap(run => ["DMSO", "ActD"].flatMap(drug => [1, 2].map(image => name(run, line, drug, image)))));
      for (const parts of [[all.flat()], all]) {const design = steps(parts, true), held = Object.keys(design?.fields ?? {});expect(held.every(id => all[0].includes(id)), parts[0][0]).toBe(true);}
    }
    if (!/[ _]/.test(one) && one !== "MKL1") expect(steps([[1, 2, 3].flatMap(run => ["DMSO", "ActD"].flatMap(drug => [one, one.replace("1", "2")].map(line => `Rep${run}/${drug}_${line}.tif`)))], true)).toBeNull();
    // Behind the name of the group itself the numbers are repeats.
    expect(steps([[1, 2, 3].flatMap(run => ["WT", "KO"].flatMap(group => [1, 2].map(at => `Rep${run}/${group}${at}/1.tif`)))], true)!.groups).toHaveLength(2);
  });
  // Two factors (a line or an age, and a treatment) in three runs, a part at a time: whatever a group holds that the names tell apart is said, and
  // with several runs nothing is put together.
  it.each([["KO1", "KO2", "WT"], ["P7", "P28"], ["HeLa", "U2OS"], ["2h", "4h"], ["#1", "#2"]])("%s, %s: two factors that come in parts are never put together", (...lines) => {
    const names: Array<(run: number, line: string, drug: string, image: number) => string> = [(r, l, d, i) => `Rep${r}/${l}_${d}/${i}.tif`, (r, l, d, i) => `${l}/Rep${r}/${d}/${i}.tif`, (r, l, d, i) => `Rep${r}/${d}_${l}_${i}.tif`];
    for (const name of names) {
      const all = lines.filter(Boolean).flatMap(line => ["DMSO", "ActD"].flatMap(drug => [1, 2, 3].flatMap(run => [1, 2].map(image => ({line, drug, run, path: name(run, line, drug, image)}))))), by = (key: (own: (typeof all)[number]) => string) => [...new Set(all.map(key))].map(own => all.filter(one => key(one) === own).map(({path}) => path));
      const orders = [by(({line}) => line), by(({drug}) => drug), by(({line, drug}) => `${line} ${drug}`), by(({line, run}) => `${line} ${run}`), by(({line, drug, run}) => `${line} ${drug} ${run}`)];
      for (const [at, parts] of [...orders, ...orders.map(own => [...own].reverse())].entries()) for (const count of parts.length > 6 ? [Math.ceil(parts.length * 0.6), parts.length - 1, parts.length] : parts.map((_, index) => index + 1)) {
        const design = steps(parts.slice(0, count), at % 2 === 0), there = parts.slice(0, count).flat(), held = new Map<string, Set<string>>(), said = `${count} of ${parts.map(own => own[0]).join(" >> ")}`;
        for (const own of all) {const place = design?.fields?.[own.path];if (place) held.set(place.group_id, (held.get(place.group_id) ?? new Set()).add(own.line));}
        const together = [...held.values()].some(({size}) => size > 1);
        if (together) expect(unusedMarks(there.map(path => ({id: path, paths: [path]})), design), said).not.toEqual([]);
      }
    }
  }, 30_000);
  it("a group that the researcher put together of two that are read is said, with those that come to it, and never undone", () => {
    const first = ["Rep1", "Rep2"].flatMap(run => ["KOa", "KOb"].map(line => `${run}/${line}/1.tif`)), joined = (design: ExperimentDesign) => ({...design, fields: Object.fromEntries(Object.entries(design.fields!).map(([id, place]) => [id, {...place, group_id: design.groups[0].id}]))}) as ExperimentDesign;
    const own = steps([first, ["Rep3/KOb/1.tif", "Rep3/WT/1.tif"]], true, joined)!, all = [...first, "Rep3/KOb/1.tif", "Rep3/WT/1.tif"];
    for (const path of first) expect(own.fields![path].group_id).toBe(own.groups[0].id);
    expect(own.fields!["Rep3/WT/1.tif"]?.group_id).not.toBe(own.groups[0].id);
    expect(unusedMarks(all.map(path => ({id: path, paths: [path]})), own).some(({marks}) => marks.some(({mark}) => mark.includes("KOb")))).toBe(true);
  });
  it("numbers of samples are no groups, and what is treated does not go to the control", () => {
    const own = steps([["d/WT_3 neuron.tif", "d/WT_7 neuron.tif", "d/WT_12 neuron.tif", "d/KO_5 neuron.tif", "d/KO_9 neuron.tif", "d/KO_14 neuron.tif"]], true)!;
    expect(own.groups.map(({label}) => label)).toEqual(["WT", "KO"]);expect(Object.keys(own.fields!)).toHaveLength(6);
    expect(Object.keys(steps([["Rep1/Ctrl/1.tif", "Rep1/Ctrl/2.tif"], ["Rep1/5 U/1.tif", "Rep1/5 U/2.tif"]], true, design => ({...design, runs: design.runs!.map(run => ({...run, label: "May"}))}))!.fields!)).toHaveLength(2);
  });
  it("it is known when images that stood come elsewhere", () => {
    const first = ["d/WT_1.tif", "d/KO_1.tif"], before = steps([first], true)!, more = steps([first, ["d/WT_2.tif"]], true)!;
    expect(rearranged(before, more)).toBe(false);expect(rearranged(null, more)).toBe(false);
    expect(rearranged(before, {...more, fields: {...more.fields, "d/WT_1.tif": more.fields!["d/KO_1.tif"]}})).toBe(true);
  });
  it("a run keeps its name while the images of the next one wait, also with a folder above both", () => {
    const at = (run: string, group: string, ...images: number[]) => images.map(image => `slices/${run}/${group}/XY0${image}.tif`), runs = (design: ExperimentDesign | null) => design!.runs!.map(({label}) => label), first = [...at("N=1", "WT", 1, 2), ...at("N=1", "KO", 1, 2)];
    for (const second of [at("N=2", "WT", 1), [...at("N=2", "WT", 1), ...at("N=1", "WT", 3)]]) {
      expect(runs(steps([first, second], true))).toEqual(["N=1"]);
      const all = steps([first, second, at("N=2", "KO", 1)], true)!;
      expect(runs(all)).toEqual(["N=1", "N=2"]);expect(Object.keys(all.fields!)).toHaveLength(second.length + 5);
    }
  });
  it("a well or a position is the place of an image and says no other run: it goes to the one that is there", () => {
    expect(Object.keys(steps([["Rep1/WT/A01.czi", "Rep1/WT/A02.czi"], ["Rep1/WT/B03.czi"]], true)!.fields!)).toHaveLength(3);
    const manual = assignEach(addRun(emptyDesign("single"), {label: "2026-12-28"}), [["A01.czi", {run_id: "2026-12-28", group_id: "group-1", sample: null}]]);
    expect(Object.keys(automaticSetup(["A01.czi", "A03.czi"].map(path => field(path, path === "A03.czi")), manual)!.design!.fields!)).toEqual(["A01.czi", "A03.czi"]);
  });
  it("leave a design alone that the researcher changed, and wait where their names say something that is not there", () => {
    const first = ["N=1/WT/1.tif", "N=1/WT/2.tif", "N=1/KO/1.tif", "N=1/KO/2.tif"], own = steps([first, ["N=2/WT/1.tif"]], true, design => ({...design, runs: design.runs!.map(run => ({...run, label: "1 回目"}))}))!;
    expect(own.runs!.map(({label}) => label)).toEqual(["1 回目"]);expect(Object.keys(own.fields!)).toEqual(first);
  });
});

describe("images that come to a design of the version before, which took the folder above a file for its group", () => {
  const X = (text: string): string[] => {const found = /\{([^{}]*)\}/.exec(text);return found ? found[1].split("|").flatMap(own => X(text.slice(0, found.index) + own + text.slice(found.index + found[0].length))) : [text];};
  const field = (path: string, added: boolean): SetupField => ({id: path, label: path, paths: [path], channels: channels("nuclear"), added}), placed = (design: ExperimentDesign) => Object.fromEntries(Object.entries(design.fields ?? {}).map(([id, place]) => [id, `${design.groups.find(group => group.id === place.group_id)!.label} @ ${design.runs!.find(run => run.id === place.run_id)!.label}`]));
  /** `design`: as the released code made it of the names in `before` (released-designs.json); then more images come. */
  const after = (before: string, more: string, change = (design: ExperimentDesign) => design) => {
    const design = change((RELEASED as unknown as Record<string, ExperimentDesign>)[before]);
    return placed(automaticSetup([...X(before).map(path => field(path, false)), ...X(more).map(path => field(path, true))], design)?.design ?? design);
  };
  it("two groups are never put into one group and run", () => {
    for (const [before, ...more] of [["{WT|KO}/Rep1/{1|2}.tif", "{WT|KO}/Rep2/{1|2}.tif", "WT/Rep2/{1|2}.tif"], ["{WT|KO}/{Rep1|Rep2}/{1|2}.tif", "{WT|KO}/Rep3/{1|2}.tif", "KO/Rep3/1.tif"], ["{WT|KO}/20240512/{1|2}.tif", "{WT|KO}/20240519/{1|2}.tif"], ["{WT|KO}/{20240512|20240519}/{1|2}.tif", "{WT|KO}/20240526/{1|2}.tif"]]) for (const names of more) {
      const own = after(before, names);
      expect(Object.keys(own), `${before} and ${names}`).toHaveLength(X(before).length);
    }
  });
  it("an image goes to those of the same group and run, wherever the design has them", () => {
    expect(after("{WT|KO}/Rep1/{1|2}.tif", "{WT|KO}/Rep1/3.tif")).toMatchObject({"WT/Rep1/3.tif": "Rep1 @ WT", "KO/Rep1/3.tif": "Rep1 @ KO"});
    expect(after("Rep1/{WT|KO}/{1|2}.tif", "Rep2/{WT|KO}/{1|2}.tif")).toMatchObject({"Rep2/WT/1.tif": "WT @ Rep2", "Rep2/KO/1.tif": "KO @ Rep2"});
    expect(after("20240512/{WT|KO}/{1|2}.tif", "20240519/{WT|KO}/{1|2}.tif")).toMatchObject({"20240519/KO/1.tif": "KO @ 20240519"});
  });
  it("groups that the researcher put together stay together", () => {
    const joined = (design: ExperimentDesign) => ({...design, fields: Object.fromEntries(Object.entries(design.fields!).map(([id, place]) => [id, {...place, group_id: design.groups[0].id}]))}) as ExperimentDesign;
    const own = after("Rep1/{WT|KO}/{1|2}.tif", "Rep2/{WT|KO}/{1|2}.tif", joined);
    expect(new Set(Object.values(own))).toEqual(new Set(["WT @ Rep1", "WT @ Rep2"]));expect(Object.keys(own)).toHaveLength(8);
  });
  it("images of a mark that was moved go where all with it stand now", () => {
    const before = X("Rep1/{WT|KO}_P{1|2}_{1|2}.tif"), design = automaticSetup(before.map(path => field(path, true)), null)!.design!, other = design.groups.find(({label}) => label === "KO")!.id;
    const moved = {...design, fields: Object.fromEntries(Object.entries(design.fields!).map(([id, place]) => [id, id.includes("WT_P2") ? {...place, group_id: other} : place]))} as ExperimentDesign;
    const own = placed(automaticSetup([...before.map(path => field(path, false)), ...X("{Rep1|Rep2}/WT_P{1|2}_3.tif").map(path => field(path, true))], moved)!.design!);
    expect(own).toMatchObject({"Rep1/WT_P2_3.tif": "KO @ Rep1", "Rep1/WT_P1_3.tif": "WT @ Rep1", "Rep2/WT_P2_3.tif": "KO @ Rep2", "Rep2/WT_P1_3.tif": "WT @ Rep2"});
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
