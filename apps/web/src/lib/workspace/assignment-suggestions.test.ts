import {describe, expect, it} from "vitest";
import {addRun, emptyDesign, fieldsIn} from "./experiment-design";
import {applySuggestions, mergeSuggestions, planSuggestions, runChanges, suggestAssignments, suggestedGroups, marksText, sharedName, unusedMarks, unusedText} from "./assignment-suggestions";

/** DS6a's layout (Issue input 4): one run folder, two group folders, one field each (names only; no pixels). */
const ds6a = [
  {id: "f-untreated", label: "視野01", paths: ["Rep1/未処理/視野01-Hoechst.tif", "Rep1/未処理/視野01-C02.tif", "Rep1/未処理/視野01-C03.tif"]},
  {id: "f-actd", label: "視野01", paths: ["Rep1/ActD 1 µM/視野01-Hoechst.tif", "Rep1/ActD 1 µM/視野01-C02.tif", "Rep1/ActD 1 µM/視野01-C03.tif"]},
];

describe("run and group suggestions for unassigned fields (#284 W6)", () => {
  it("proposes the same run and two groups from DS6a's folders, and applying gives one run with one field per group", () => {
    const suggestions = suggestAssignments(null, ds6a);
    expect(suggestions).toEqual([{fieldId: "f-untreated", runLabel: "Rep1", groupLabel: "未処理"}, {fieldId: "f-actd", runLabel: "Rep1", groupLabel: "ActD 1 µM"}]);
    expect(suggestedGroups(suggestions)).toEqual(["未処理", "ActD 1 µM"]);
    // Neither group has a name the folders use: which one is the control is the researcher's choice, never the
    // order of the folder names. Until it is made, applying places nothing and renames nothing.
    const fresh = emptyDesign("pair");
    expect(planSuggestions(fresh, suggestions)).toEqual({renames: [], controlChoice: ["未処理", "ActD 1 µM"], unplaced: ["未処理", "ActD 1 µM"]});
    expect(applySuggestions(fresh, suggestions)).toEqual({design: fresh, left: ["f-untreated", "f-actd"]});
    const {design, left} = applySuggestions(fresh, suggestions, "未処理");
    expect(left).toEqual([]);
    expect(design.runs?.map(run => run.label)).toEqual(["Rep1"]);
    expect(design.groups.map(group => group.label)).toEqual(["未処理", "ActD 1 µM"]);
    expect(design.control_group_id).toBe("group-1");
    const run = design.runs![0].id;
    expect(fieldsIn(design, "group-1", run).map(([id]) => id)).toEqual(["f-untreated"]);
    expect(fieldsIn(design, "group-2", run).map(([id]) => id)).toEqual(["f-actd"]);
  });
  it("uses the only run and group of a one-screen design, and gives no suggestion from file names alone otherwise", () => {
    const single = addRun(emptyDesign("single"), {label: "2026-11-26"});
    const plain = [{id: "a9", label: "BBBC007-a9", paths: ["BBBC007-a9-C01.tif", "BBBC007-a9-C02.tif"]}];
    expect(suggestAssignments(single, plain)).toEqual([{fieldId: "a9", runLabel: "2026-11-26", groupLabel: "群 1"}]);
    expect(suggestAssignments(addRun(emptyDesign("pair"), {label: "Rep1"}), plain)).toEqual([]);
    // A group folder alone uses the design's only run.
    expect(suggestAssignments(addRun(emptyDesign("pair"), {label: "Rep1"}), [{id: "x", label: "x", paths: ["処理/x-C01.tif"]}])).toEqual([{fieldId: "x", runLabel: "Rep1", groupLabel: "処理"}]);
    // A folder name the design cannot hold as a label is not shortened into a suggestion.
    expect(suggestAssignments(null, [{id: "y", label: "y", paths: ["Rep1/" + "長".repeat(30) + "/y.tif"]}])).toEqual([]);
  });
  it("takes the groups from the one reading of the names: a colour, a run, an animal or a place is none, wherever it stands", () => {
    const of = (design: ReturnType<typeof emptyDesign> | null, ...paths: string[]) => suggestAssignments(design, paths.map(path => ({id: path, label: path, paths: [path]}))).map(({runLabel, groupLabel}) => `${runLabel}: ${groupLabel}`), pair = addRun(emptyDesign("pair"), {label: "R"});
    // The folder of a stain, of a run and of a position used to be a group, and that of a group a run.
    expect(of(pair, "DAPI/WT_1.tif", "DAPI/KO_1.tif")).toEqual(["R: WT", "R: KO"]);
    expect(of(null, "WT/Rep1/1.tif", "KO/Rep1/1.tif", "WT/Rep2/1.tif", "KO/Rep2/1.tif")).toEqual(["Rep1: WT", "Rep1: KO", "Rep2: WT", "Rep2: KO"]);
    expect(of(null, ...["N=1", "N=2"].flatMap(run => ["対照", "薬"].map(group => `${run}/${group}/XY01/1.tif`)))).toEqual(["N=1: 対照", "N=1: 薬", "N=2: 対照", "N=2: 薬"]);
    expect(of(pair, "control_1.tif", "NCL_1.tif")).toEqual(["R: control", "R: NCL"]);
    // Two animals of one name in two groups are two.
    expect(of(null, ...["WT", "KO"].flatMap(group => [1, 2].map(at => `${group}/mouse${at}/1.tif`)))).toEqual(["mouse1 WT: WT", "mouse2 WT: WT", "mouse1 KO: KO", "mouse2 KO: KO"]);
    // What can mean several things is left to the researcher.
    expect(of(pair, "P1/1.tif", "P2/1.tif")).toEqual([]);
    const named = (...paths: string[]) => unusedMarks(paths.map(path => ({id: path, paths: [path]}))).flatMap(({marks}) => marks.map(({mark}) => mark));
    expect(named("WT_P1_1.tif", "WT_P2_1.tif", "KO_P1_1.tif", "KO_P2_1.tif")).toEqual(["P1", "P2"]);expect(named("WT_1.tif", "WT_2.tif", "KO_1.tif")).toEqual([]);expect(named("P1/1.tif", "P2/1.tif")).toEqual([]);
    expect(unusedMarks(["WT_P1_1.tif", "WT_P2_1.tif", "KO_P1_1.tif"].map(path => ({id: path, paths: [path]})))).toEqual([{where: "KO_□_1", marks: [{mark: "P1", ids: ["WT_P1_1.tif", "KO_P1_1.tif"]}, {mark: "P2", ids: ["WT_P2_1.tif"]}]}]);
    // Where the names tell no group and one takes all images, what differs is named as well.
    const all = ["P1/1.tif", "P1/2.tif", "P2/1.tif", "P2/2.tif"], one = {...pair, fields: Object.fromEntries(all.map(id => [id, {group_id: "group-1", run_id: pair.runs![0].id, sample: null, acquired_on: null}]))};
    expect(unusedMarks(all.map(path => ({id: path, paths: [path]})), one).flatMap(({marks}) => marks.map(({mark, ids}) => `${mark} ${ids.length}`))).toEqual(["P1 2", "P2 2"]);
    // The same number at two places is two marks; the ones that count come last.
    const many = ["WT", "KO"].flatMap(group => [1, 2].flatMap(mouse => ["x3", "x8"].flatMap(dose => [1, 2].flatMap(slice => [1, 2].map(at => `Rep1/${group}/${mouse}/${dose}_s${slice}_${at}.tif`))))), places = unusedMarks(many.map(path => ({id: path, paths: [path]})));
    expect(places.map(({where, marks}) => `${where} ${marks.map(({mark, ids}) => `${mark}:${ids.length}`).join(" ")}`)).toEqual(["□_s1_1 x3:16 x8:16", "x3_□_1 s1:16 s2:16", "□/ 1:16 2:16"]);
    expect(unusedText(places)).toBe("名前にあり、群に使っていない印：x3、x8 / s1、s2 / 1、2");expect(marksText({where: "", marks: Array.from({length: 24}, (_, at) => ({mark: `${at + 1}`, ids: []}))})).toBe("1〜24");
    // Marks are named as they are written, and so are two days of which each has one group.
    const said = (...paths: string[]) => {const all = paths.map(path => ({id: path, paths: [path]})), made = suggestAssignments(pair, all.map(own => ({...own, label: own.id}))), design = applySuggestions({...pair, runs: [{...pair.runs![0]}]}, made, made[0].groupLabel).design;return unusedText(unusedMarks(all, design));};
    expect(said("20250310/WT/stack/1.tif", "20250310/WT/stack/2.tif", "20250317/KO/stack/1.tif", "20250317/KO/stack/2.tif")).toContain("20250310、20250317");
    // A day that was not used gives a new run its name, and what is not the same for all gives none.
    const days = ["240512/WT_1.tif", "240512/WT_2.tif", "240512/KO_1.tif", "240519/WT_1.tif", "240519/WT_2.tif"].map(path => ({id: path, paths: [path]}));
    expect(sharedName(days, ["240519/WT_1.tif", "240519/WT_2.tif"])).toEqual({run: "240519", group: "WT"});expect(sharedName(days, ["240512/WT_1.tif", "240519/WT_1.tif"]).run).toBeNull();
    // Images added later are read beside those that are there.
    const names = ["WT_1.tif", "KO_1.tif", "WT_2.tif"].map(path => ({id: path, label: path, paths: [path]}));
    expect(suggestAssignments(pair, names.slice(2), names)).toEqual([{fieldId: "WT_2.tif", runLabel: "R", groupLabel: "WT"}]);
  });
  it("names the design's only, still empty run after the folders instead of adding another", () => {
    const {design} = applySuggestions(addRun(emptyDesign("pair"), {label: "2026-11-26"}), suggestAssignments(null, ds6a), "未処理");
    expect(design.runs?.map(run => run.label)).toEqual(["Rep1"]);
    expect(Object.keys(design.fields ?? {})).toEqual(["f-untreated", "f-actd"]);
  });
  it("leaves fields whose group the design cannot place unassigned", () => {
    // 処理 already holds a field, so it keeps its name; 別の群 has no group to go to.
    let design = addRun(emptyDesign("pair"), {label: "Rep1"});
    design = {...design, fields: {p: {group_id: "group-2", run_id: design.runs![0].id, sample: null, acquired_on: null}}};
    const {left, design: applied} = applySuggestions(design,
      [{fieldId: "a", runLabel: "Rep1", groupLabel: "対照"}, {fieldId: "b", runLabel: "Rep1", groupLabel: "別の群"}]);
    expect(left).toEqual(["b"]);
    expect(applied.groups.map(group => group.label)).toEqual(["対照", "処理"]);
  });
});

describe("applying never changes what the researcher set (#284 W6, independent review)", () => {
  const actdFirst = [{fieldId: "x", runLabel: "Rep1", groupLabel: "ActD"}, {fieldId: "y", runLabel: "Rep1", groupLabel: "untreated"}];
  it("the control is the group the researcher names, whatever the order of the folder names", () => {
    // ActD sorts before untreated; the control group still takes the name the researcher chose.
    const {design} = applySuggestions(addRun(emptyDesign("pair"), {label: "2026-11-26"}), actdFirst, "untreated");
    const control = design.groups.find(group => group.id === design.control_group_id)!;
    expect(control.label).toBe("untreated");
    expect(fieldsIn(design, control.id, design.runs![0].id).map(([id]) => id)).toEqual(["y"]);
    expect(design.runs?.map(run => run.label)).toEqual(["Rep1"]);
  });
  it("a group that has fields keeps its name and its fields; suggestions it cannot hold stay unassigned", () => {
    let design = addRun({...emptyDesign("pair"), groups: [{id: "group-1", label: "WT"}, {id: "group-2", label: "KO"}]}, {label: "2026-11-01"});
    design = {...design, fields: {a01: {group_id: "group-1", run_id: design.runs![0].id, sample: null, acquired_on: null}}};
    expect(planSuggestions(design, actdFirst)).toEqual({renames: [], controlChoice: null, unplaced: ["ActD", "untreated"]});
    const applied = applySuggestions(design, actdFirst, "untreated");
    expect(applied.left).toEqual(["x", "y"]);
    expect(applied.design).toEqual(design);
  });
  it("one empty group takes the one name the design lacks, and the control stays where it was", () => {
    const design = addRun({...emptyDesign("pair"), groups: [{id: "group-1", label: "対照"}, {id: "group-2", label: "処理"}]}, {label: "Rep1"});
    const suggestions = [{fieldId: "a", runLabel: "Rep1", groupLabel: "対照"}, {fieldId: "b", runLabel: "Rep1", groupLabel: "ActD"}];
    expect(planSuggestions(design, suggestions)).toEqual({renames: [{groupId: "group-2", from: "処理", to: "ActD"}], controlChoice: null, unplaced: []});
    const applied = applySuggestions(design, suggestions);
    expect(applied.left).toEqual([]);
    expect(applied.design.groups.map(group => group.label)).toEqual(["対照", "ActD"]);
    expect(applied.design.control_group_id).toBe("group-1");
  });
  it("naming the control group, the only one left to name, waits for the researcher to say it is the control", () => {
    // 処理 holds a field; 対照 (the control group) is empty. A folder named drugY would name the control group.
    let design = addRun(emptyDesign("pair"), {label: "Rep1"});
    design = {...design, fields: {p: {group_id: "group-2", run_id: design.runs![0].id, sample: null, acquired_on: null}}};
    const suggestions = [{fieldId: "a", runLabel: "Rep1", groupLabel: "drugY"}];
    expect(planSuggestions(design, suggestions)).toEqual({renames: [], controlChoice: ["drugY"], unplaced: ["drugY"]});
    expect(applySuggestions(design, suggestions)).toEqual({design, left: ["a"]});
    const confirmed = applySuggestions(design, suggestions, "drugY");
    expect(confirmed.left).toEqual([]);
    expect(confirmed.design.groups.find(group => group.id === confirmed.design.control_group_id)?.label).toBe("drugY");
  });
  it("states the runs an application names or adds before it is applied", () => {
    const dated = addRun(emptyDesign("pair"), {label: "2026-11-26"});
    const two = [{fieldId: "a", runLabel: "Rep1", groupLabel: "対照"}, {fieldId: "b", runLabel: "Rep2", groupLabel: "処理"}];
    expect(runChanges(dated, two)).toEqual({renamed: {from: "2026-11-26", to: "Rep1"}, added: ["Rep2"]});
    expect(runChanges(addRun(emptyDesign("pair"), {label: "Rep1"}), two.slice(0, 1))).toEqual({renamed: null, added: []});
  });
  it("adds no run for a suggestion it cannot place, and leaves no unused dated run when the folders name several", () => {
    const design = addRun(emptyDesign("pair"), {label: "2026-11-26"});
    const two = [{fieldId: "a", runLabel: "Rep1", groupLabel: "対照"}, {fieldId: "b", runLabel: "Rep2", groupLabel: "処理"}, {fieldId: "c", runLabel: "Rep3", groupLabel: "別の群"}];
    const applied = applySuggestions(design, two);
    expect(applied.design.runs?.map(run => run.label)).toEqual(["Rep1", "Rep2"]);
    expect(applied.left).toEqual(["c"]);
  });
});

describe("suggestions from an AI answer (#284 W7)", () => {
  it("files picked one by one: the AI's suggestions split them, marked as the AI's, and applying places one field per group", () => {
    // Names that only count the images: the rules suggest nothing for a two-screen design, the answer to 「未処理と ActD に分けて」 does.
    const picked = [{id: "a", label: "視野01", paths: ["視野01-Hoechst.tif"]}, {id: "b", label: "視野02", paths: ["視野02-Hoechst.tif"]}];
    const design = addRun(emptyDesign("pair"), {label: "2026-11-26"});
    const rules = suggestAssignments(design, picked);
    expect(rules).toEqual([]);
    const ai = [{fieldId: "a", runLabel: "Rep1", groupLabel: "未処理", source: "ai" as const}, {fieldId: "b", runLabel: "Rep1", groupLabel: "ActD", source: "ai" as const}];
    const merged = mergeSuggestions(rules, ai, picked.map(field => field.id));
    expect(merged.map(value => value.source)).toEqual(["ai", "ai"]);
    const {design: applied, left} = applySuggestions(design, merged, "未処理");
    expect(left).toEqual([]);
    expect(applied.groups.map(group => group.label)).toEqual(["未処理", "ActD"]);
    expect(applied.runs?.map(run => run.label)).toEqual(["Rep1"]);
    expect(applied.groups.map(group => fieldsIn(applied, group.id, applied.runs![0].id).map(([id]) => id))).toEqual([["a"], ["b"]]);
  });
  it("replaces the rule's suggestion for the same field, and never suggests for a field the table does not list", () => {
    const rules = suggestAssignments(null, ds6a);
    const ai = [{fieldId: "f-actd", runLabel: "Rep2", groupLabel: "ActD", source: "ai" as const},
      {fieldId: "assigned", runLabel: "Rep1", groupLabel: "未処理", source: "ai" as const},
      {fieldId: "f-untreated", runLabel: "Rep · 1", groupLabel: "未処理", source: "ai" as const}];
    expect(mergeSuggestions(rules, ai, ds6a.map(field => field.id))).toEqual([
      {fieldId: "f-untreated", runLabel: "Rep1", groupLabel: "未処理", source: "rules"},
      {fieldId: "f-actd", runLabel: "Rep2", groupLabel: "ActD", source: "ai"}]);
  });
});
