import {describe, expect, it} from "vitest";
import {readExperiment} from "../workspace/experiment-reading";
import {besideNames, divided, dividedAnew, dividedBy, wordsOfTable} from "./by-table";
import {cellsOf} from "./cells";
import {EMPTY, gridOf, moveTo, rename, type Experiment} from "./experiment";
import {fromReading} from "./from-reading";
import {readTable, type Table} from "./table";

const images = (paths: readonly string[]) => paths.map(path => ({id: path, paths: [path]}));
const lines = (...rows: ReadonlyArray<readonly (string | number)[]>) => rows.map(row => row.join("\t")).join("\n");
const table = (text: string, paths: readonly string[]): Table => readTable({...cellsOf(text)!, merged: null}, images(paths))!;
const reading = (paths: readonly string[]) => readExperiment(paths.map(path => ({id: path, key: path.replace(/\.\w+$/, ""), paths: [path]})));
/** What stands on the screen: the groups with the control, the further difference, and for each image where it stands. */
const shown = (own: Experiment) => ({groups: own.groups.map(({id, label}) => `${label}${id === own.control_group_id ? " *" : ""}`), levels: own.second?.levels.map(({label}) => label) ?? null, units: `${own.unit} ${own.units?.length ?? 0}`,
  places: Object.fromEntries(Object.entries(own.fields ?? {}).map(([id, {group_id, level_id, unit_id}]) => [id, [own.groups.find(group => group.id === group_id)?.label, own.second?.levels.find(level => level.id === level_id)?.label, own.units?.find(unit => unit.id === unit_id)?.label].map(label => label ?? "-").join(" ")]))});

const NAMES = ["1", "2", "3", "4", "5", "6"].map(at => `scan_00${at}.nd2`), DOSES = lines(["Image", "Treatment", "Dose (nM)", "Experiment"], ["scan_001", "Paclitaxel", 10, "Exp1"], ["scan_002", "Paclitaxel", 1, "Exp1"], ["scan_003", "DMSO", "", "Exp1"], ["scan_004", "Paclitaxel", 10, "Exp2"], ["scan_005", "Paclitaxel", 1, "Exp2"], ["scan_006", "DMSO", "", "Exp2"]);

describe("the experiment that a table tells", () => {
  it("has its groups in the order of their doses behind the control, and says where they were read", () => {
    const own = divided(fromReading(reading(NAMES)), table(DOSES, NAMES));
    expect(shown(own)).toEqual({groups: ["DMSO *", "Paclitaxel 1 nM", "Paclitaxel 10 nM"], levels: null, units: "run 2",
      places: Object.fromEntries(NAMES.map((name, at) => [name, `${["Paclitaxel 10 nM", "Paclitaxel 1 nM", "DMSO"][at % 3]} - ${at < 3 ? "Exp1" : "Exp2"}`]))});
    expect(own.groups.map(({read_from}) => read_from)).toEqual(["DMSO", "Paclitaxel 1 nM", "Paclitaxel 10 nM"].map(text => ({place: "table", text})));
    // As the program saves it (experiment design 2.0.0), and as the screen draws it.
    expect(own.version).toBe("2.0.0");expect(gridOf(own, NAMES).loose).toEqual([]);
  });
  it("goes before what the names said, and leaves the images that it does not name where they are", () => {
    const paths = ["Exp1/WT_1.tif", "Exp1/WT_2.tif", "Exp1/KO_1.tif", "Exp1/KO_2.tif"], before = fromReading(reading(paths));
    expect(shown(before).groups).toEqual(["WT *", "KO"]);
    const own = divided(before, table(lines(["Image", "Genotype"], ["Exp1/WT_1.tif", "Het"], ["Exp1/WT_2.tif", "WT"], ["Exp1/KO_1.tif", "KO"]), paths));
    expect(shown(own).places).toMatchObject({"Exp1/WT_1.tif": expect.stringMatching(/^Het /), "Exp1/WT_2.tif": expect.stringMatching(/^WT /), "Exp1/KO_1.tif": expect.stringMatching(/^KO /), "Exp1/KO_2.tif": expect.stringMatching(/^KO /)});
    // A group that has the same name stays the same one, and is not there twice.
    expect(shown(own).groups.toSorted()).toEqual(["Het", "KO", "WT *"]);
    expect(own.groups.find(({label}) => label === "KO")!.id).toBe(before.groups.find(({label}) => label === "KO")!.id);
  });
  it("makes other animals of the same number in every group, and the same runs", () => {
    const text = lines(["Image", "Group", "Mouse"], ...NAMES.map((name, at) => [name, at < 3 ? "WT" : "KO", at % 3 + 1])), own = divided(EMPTY, table(text, NAMES));
    expect(own).toMatchObject({unit: "animal"});expect(own.units).toHaveLength(6);
    // Run 1 is the same run in both groups.
    expect(divided(EMPTY, table(text.replace("Mouse", "Experiment"), NAMES))).toMatchObject({unit: "run", units: [{}, {}, {}]});
  });
  it("divides anew from the places before the table came, with everything else as it is now", () => {
    const before = fromReading(reading(NAMES)), own = divided(before, table(DOSES, NAMES)), made = dividedBy(own)!, later = {...own, measure: "cell_count"};
    const anew = dividedAnew(later, made, made.table, made.uses.map(use => use === "run" ? "none" : use));
    expect(shown(anew)).toMatchObject({groups: ["DMSO *", "Paclitaxel 1 nM", "Paclitaxel 10 nM"], units: `${before.unit} ${before.units?.length ?? 0}`});
    expect(anew.measure).toBe("cell_count");
    // Without groups the images stand as they stood before the table.
    expect(shown(dividedAnew(later, made, made.table, made.uses.map(() => "none"))).places).toEqual(shown(before).places);
  });
  it("keeps the pairs that were chosen on the figure as long as their groups are there", () => {
    const paths = ["DMSO", "ActD", "EtBr"].flatMap(group => [1, 2].map(at => `${group}/${group}_${at}.tif`)), named = fromReading(reading(paths)), [a, b] = [named.groups[1], named.groups[2]].map(({id}) => ({group_id: id, level_id: null})), before: Experiment = {...named, contrasts: [[a, b]]};
    const text = (group: string) => lines(["Image", "Treatment", "Batch no."], ...paths.map(path => [path, path.startsWith("ActD") ? group : path.split("/")[0], path.includes("_1") ? "x" : "y"]));
    expect(divided(before, table(text("ActD"), paths)).contrasts).toEqual([[a, b]]);
    // The group is gone, and its pair with it; the uses of the columns begin from the experiment before the table.
    const own = divided(before, table(text("Triptolide"), paths));
    expect(own.contrasts ?? null).toBeNull();expect(dividedAnew(own, dividedBy(own)!, dividedBy(own)!.table, dividedBy(own)!.uses.map(() => "none")).contrasts).toEqual([[a, b]]);
  });
  it("is known as long as nothing else is changed, and again when that is taken back", () => {
    const own = divided(EMPTY, table(DOSES, NAMES)), renamed = rename(own, "groups", own.groups[1].id, "Taxol");
    expect([dividedBy(own) !== null, dividedBy(renamed), dividedBy(EMPTY)]).toEqual([true, null, null]);
  });
});

describe("the line about the table", () => {
  const line = (text: string, paths: readonly string[], own = divided(EMPTY, table(text, paths))) => {const made = dividedBy(own)!, {within, several, counts, ...words} = wordsOfTable(made, paths), heads = (columns: readonly number[]) => columns.map(at => made.table.columns[at].header);return {...words, within: heads(within), several: heads(several), counts: counts === null ? null : made.table.columns[counts].header};};
  it("says what was found, and what found no partner", () => {
    expect(line(DOSES, NAMES)).toEqual({text: "6 枚すべて。群 3、実験回 2", lost: [], torn: [], within: [], several: [], counts: null});
    expect(line(DOSES.split("\n").slice(0, 5).join("\n"), NAMES)).toMatchObject({text: "6 枚のうち 4 枚。群 3、実験回 2", lost: NAMES.slice(4)});
    expect(line(lines(["Image", "Comment"], ...NAMES.map((name, at) => [name, at === 2 ? "blurry" : ""])), NAMES).text).toBe("6 枚すべて。群の列がない");
  });
  it("names a column that says several things of one image", () => {
    const all = ["B6-11", "BT-12", "BT-13"], text = lines(["ID", "Placenta layer", "Strain"], ...all.flatMap(name => ["decidua", "yolk sac"].map(layer => [name, layer, name.startsWith("B6") ? "B6" : "BTBR"]))), paths = all.flatMap(name => [`${name}_Dec.nd2`, `${name}_YS.nd2`]);
    expect(line(text, paths)).toMatchObject({text: "6 枚すべて。群 2、個体 3", within: [], several: ["Placenta layer"]});
  });
  it("names a column in which the images of one group differ, and the samples that n could count", () => {
    const text = lines(["Image", "Group", "Sample", "Antibody"], ...NAMES.map((name, at) => [name, at < 3 ? "WT" : "KO", `S${at < 3 ? at % 2 : 2 + at % 2}`, at % 2 ? "p53" : "p21"]));
    expect(line(text, NAMES)).toMatchObject({text: "6 枚すべて。群 2", within: ["Sample", "Antibody"], counts: "Sample"});
  });
});

describe("what the names tell beside a table", () => {
  const paths = ["m1", "m2", "m3", "m4"].flatMap(mouse => ["CA1", "DG"].flatMap(region => [1, 2].map(at => `${mouse}_${region}_${at}.tif`))), text = lines(["Mouse", "Genotype"], ["m1", "WT"], ["m2", "WT"], ["m3", "KO"], ["m4", "KO"]);
  it("is offered, and is the further difference when it is taken", () => {
    const own = divided(EMPTY, table(text, paths)), offer = besideNames(own, dividedBy(own)!, reading(paths), paths)!;
    expect(offer.values).toEqual(["CA1", "DG"]);expect(own.second).toBeNull();
    const taken = offer.take();
    expect(shown(taken)).toMatchObject({levels: ["CA1", "DG"], groups: ["WT *", "KO"]});expect(shown(taken).places["m3_DG_2.tif"]).toMatch(/^KO DG /);
    // Taken once, it is not offered again.
    expect(besideNames(taken, dividedBy(own)!, reading(paths), paths)).toBeNull();
  });
  it("is not offered for sides, for what only some groups have, or when the images were moved by hand", () => {
    const sides = paths.map(path => path.replace("CA1", "L").replace("DG", "R")), left = divided(EMPTY, table(text, sides));
    expect(besideNames(left, dividedBy(left)!, reading(sides), sides)).toBeNull();
    const own = divided(EMPTY, table(text, paths)), moved = moveTo(own, paths.filter(path => /m[12]_DG/.test(path)), "groups", "KO");
    expect(besideNames(moved, dividedBy(own)!, reading(paths), paths)).toBeNull();
  });
});
