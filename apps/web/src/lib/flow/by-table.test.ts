import {describe, expect, it} from "vitest";
import {placesOf} from "../workspace/experiment-reading";
import {divided, dividedAnew, dividedBy, knownBefore, saidOf} from "./by-table";
import {cellsOf} from "./cells";
import {EMPTY, gridOf, rename, type Experiment} from "./experiment";
import {fromReading} from "./from-reading";
import {readNames} from "./image-names";
import {readTable, type Table} from "./table";
import {columnsSaid} from "./table-said";

const images = (paths: readonly string[]) => paths.map(path => ({id: path, paths: [path]}));
const lines = (...rows: ReadonlyArray<readonly (string | number)[]>) => rows.map(row => row.join("\t")).join("\n");
const table = (text: string, paths: readonly string[]): Table => readTable({...cellsOf(text)!, merged: null}, images(paths))!;
const reading = (paths: readonly string[]) => readNames(images(paths));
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
    const anew = dividedAnew(later, made, {uses: made.uses.map(use => use === "run" ? "none" : use)});
    expect(shown(anew)).toMatchObject({groups: ["DMSO *", "Paclitaxel 1 nM", "Paclitaxel 10 nM"], units: `${before.unit} ${before.units?.length ?? 0}`});
    expect(anew.measure).toBe("cell_count");
    // Without groups the images stand as they stood before the table.
    expect(shown(dividedAnew(later, made, {uses: made.uses.map(() => "none")})).places).toEqual(shown(before).places);
  });
  it("keeps the pairs that were chosen on the figure as long as their groups are there", () => {
    const paths = ["DMSO", "ActD", "EtBr"].flatMap(group => [1, 2].map(at => `${group}/${group}_${at}.tif`)), named = fromReading(reading(paths)), [a, b] = [named.groups[1], named.groups[2]].map(({id}) => ({group_id: id, level_id: null})), before: Experiment = {...named, contrasts: [[a, b]]};
    const text = (group: string) => lines(["Image", "Treatment", "Batch no."], ...paths.map(path => [path, path.startsWith("ActD") ? group : path.split("/")[0], path.includes("_1") ? "x" : "y"]));
    expect(divided(before, table(text("ActD"), paths)).contrasts).toEqual([[a, b]]);
    // The group is gone, and its pair with it; the uses of the columns begin from the experiment before the table.
    const own = divided(before, table(text("Triptolide"), paths));
    expect(own.contrasts ?? null).toBeNull();expect(dividedAnew(own, dividedBy(own)!, {uses: dividedBy(own)!.uses.map(() => "none")}).contrasts).toEqual([[a, b]]);
  });
  it("is known as long as nothing else is changed, and again when that is taken back", () => {
    const own = divided(EMPTY, table(DOSES, NAMES)), renamed = rename(own, "groups", own.groups[1].id, "Taxol");
    expect([dividedBy(own) !== null, dividedBy(renamed), dividedBy(EMPTY)]).toEqual([true, null, null]);
  });
});

/** An experiment as the names give it, and as the table divides it then. */
const pasted = (text: string, paths: readonly string[], before = fromReading(reading(paths))) => divided(before, table(text, paths), knownBefore(before, reading(paths)));
/** What the screen says of it. */
const said = (own: Experiment, paths: readonly string[]) => {const made = dividedBy(own)!, {mixed, joined, lines, divides, text, ...rest} = saidOf(own, made, paths), [counts] = lines.filter(({kind}) => kind === "count");return {...rest, text: `${text}。${columnsSaid(own, made, paths)}`, mixed: mixed.map(({text}) => text), joined: joined.map(({text}) => text), counts: counts ? `${counts.text}: ${counts.count!.as}` : null, divides: divides.map(({text}) => text)};};
/** The number of images with nothing but their numbers beside each other. */
const some = (count: number) => Array.from({length: count}, (_, at) => `scan_${String(at + 1).padStart(3, "0")}.nd2`);

describe("the line about the table", () => {
  it("says what was found, and what found no partner", () => {
    expect(said(divided(EMPTY, table(DOSES, NAMES)), NAMES)).toEqual({text: "表から分けた。群：Treatment・Dose (nM)（DMSO、Paclitaxel 1 nM、Paclitaxel 10 nM）、n：Experiment（2 回）", grouped: true, origin: null, lost: [], torn: [], blank: [], mixed: [], joined: [], kind: "run", several: [], counts: null, divides: ["Treatment", "Dose (nM)"]});
    expect(said(divided(EMPTY, table(DOSES.split("\n").slice(0, 5).join("\n"), NAMES)), NAMES)).toMatchObject({text: "表から分けた（6 枚のうち 4 枚）。群：Treatment・Dose (nM)（DMSO、Paclitaxel 1 nM、Paclitaxel 10 nM）、n：Experiment（各群 1〜2 回、計 2 回）", lost: NAMES.slice(4)});
    expect(said(divided(EMPTY, table(lines(["Image", "Comment"], ...NAMES.map((name, at) => [name, at === 2 ? "blurry" : ""])), NAMES)), NAMES)).toMatchObject({text: "表を読んだ。群：なし、n：分からない", grouped: false, mixed: ["blurry・なし"]});
  });
  it("says where n comes from when the table does not", () => {
    const paths = ["20240304", "20240311"].flatMap(day => [1, 2, 3, 4].map(at => `${day}/s${day.at(-1)}${at}.tif`)), rows = paths.map((path, at) => [path.slice(9, -4), at % 2 ? "Drug" : "Control"]);
    const before = {...EMPTY, unit: "run" as const, units: ["20240304", "20240311"].map(day => ({id: day, label: day, read_from: {place: "folder" as const, text: day}})), fields: Object.fromEntries(paths.map(path => [path, {group_id: null, level_id: null, unit_id: path.slice(0, 8)}]))};
    expect(said(pasted(lines(["Image", "Treatment"], ...rows), paths, before), paths)).toMatchObject({text: "表から分けた。群：Treatment（Control、Drug）、n：フォルダの日付（2 回）", origin: "フォルダの日付"});
  });
  it("tells what one image has several times", () => {
    const all = ["B6-11", "BT-12", "BT-13"], text = lines(["ID", "Placenta layer", "Strain"], ...all.flatMap(name => ["decidua", "yolk sac"].map(layer => [name, layer, name.startsWith("B6") ? "B6" : "BTBR"]))), paths = all.flatMap(name => [`${name}_Dec.nd2`, `${name}_YS.nd2`]);
    // Which layer an image shows, the table cannot say; the names can.
    expect(said(pasted(text, paths), paths)).toMatchObject({text: "表から分けた。群：Strain（B6、BTBR）、n：ID（各群 1〜2 個体）", mixed: expect.arrayContaining(["Dec・YS"]), several: ["decidua・yolk sac"]});
  });
  it("tells a column in which the images of one group differ, and counts samples with several images each", () => {
    const paths = some(16), text = lines(["Image", "Group", "Sample", "Antibody"], ...paths.map((name, at) => [name, at < 8 ? "WT" : "KO", `S${Math.floor(at / 4)}`, at % 2 ? "p53" : "p21"])), own = divided(EMPTY, table(text, paths));
    expect(said(own, paths)).toMatchObject({text: "表から分けた。群：Group（WT、KO）、n：Sample（各群 2 個体）", mixed: ["p21・p53"], counts: null});
    // One press divides by it.
    expect(shown(saidOf(own, dividedBy(own)!, paths).mixed[0].take!())).toMatchObject({groups: ["WT *", "KO"], levels: ["p21", "p53"]});
  });
  it("tells what one number of an animal unites when only the number says that it is one, and parts it with one press", () => {
    // The fish are counted from 1 under each set of probes: 3 or 6, nobody knows. Named (m101), they are 3.
    const paths = some(12), rows = (fish: (at: number) => string | number) => lines(["Image", "Stage", "Probes", "Fish"], ...paths.map((name, at) => [name, "24 h", at < 6 ? "cdx4" : "tbx6", fish(at % 3)])), own = divided(EMPTY, table(rows(at => at + 1), paths)), tell = said(own, paths);
    expect(tell).toMatchObject({text: "表から分けた。群：なし、n：魚（3 匹）", joined: ["cdx4・tbx6"]});
    const [{take}] = saidOf(own, dividedBy(own)!, paths).joined, parted = take();
    expect(parted.units?.map(({label}) => label)).toEqual(["cdx4 Fish 1", "cdx4 Fish 2", "cdx4 Fish 3", "tbx6 Fish 1", "tbx6 Fish 2", "tbx6 Fish 3"]);expect(said(parted, paths)).toMatchObject({joined: [], text: "表から分けた。群：なし、n：魚（6 匹）"});
    expect(said(divided(EMPTY, table(rows(at => `m10${at + 1}`), paths)), paths)).toMatchObject({joined: []});
  });
});

describe("what the names tell beside a table", () => {
  const paths = ["m1", "m2", "m3", "m4"].flatMap(mouse => ["CA1", "DG"].flatMap(region => [1, 2].map(at => `${mouse}_${region}_${at}.tif`))), text = lines(["Mouse", "Genotype"], ["m1", "WT"], ["m2", "WT"], ["m3", "KO"], ["m4", "KO"]);
  it("is told, and is the further difference when it is taken", () => {
    const own = pasted(text, paths);
    expect(said(own, paths).mixed).toEqual(["CA1・DG"]);expect(own.second).toBeNull();
    const taken = saidOf(own, dividedBy(own)!, paths).mixed[0].take!();
    expect(shown(taken)).toMatchObject({levels: ["CA1", "DG"], groups: ["WT *", "KO"]});expect(shown(taken).places["m3_DG_2.tif"]).toMatch(/^KO DG /);
    // Taken once, it is not told again.
    expect(said(taken, paths).mixed).toEqual([]);
  });
  it("is told of sides, of what only some groups have, and of numbers that do more than count", () => {
    const named = (own: readonly string[]) => said(pasted(text, own), own).mixed;
    expect(named(paths.map(path => path.replace("CA1", "L").replace("DG", "R")))).toEqual(["L・R"]);
    expect(named(paths.map(path => path.replace(/(m[34])_DG/, "$1_CA1")))).toEqual(["CA1・DG"]);
    // C1 and P1 may be the control and the patient, 5, 10 and 50 doses; 1 and 2 count the pictures.
    expect(named(paths.map(path => path.replace("CA1", "C1").replace("DG", "P1")))).toEqual(["C1・P1"]);
    expect(named(["m1", "m2", "m3", "m4"].flatMap(mouse => [5, 10, 50].flatMap(dose => [1, 2].map(at => `${mouse}_${dose}_${at}.tif`))))).toEqual(["5・10・50"]);
  });
  it("is told of conditions that most images have in words of their own", () => {
    // The figure, the antibody and the treatment make more ways together than can divide the images.
    const markers = Array.from({length: 11}, (_, at) => `Mark${String.fromCharCode(65 + at)}`), given = ["SPF", "ABX", "GF", "PBS", "Butyrate"], own = markers.flatMap((marker, at) => given.map(food => `Figure ${at % 5 + 1}/${marker} DAPI/${food}.tif`));
    const tell = said(pasted(lines(["Files", "Genotype"], ...own.map((path, at) => [path, at % 2 ? "WT" : "KO"])), own), own).mixed;
    expect(placesOf(images(own)).map(({of}) => new Set(of.values()).size)).toEqual([5, 11, 5]);
    expect(tell).toContainEqual(expect.stringMatching(/^(?:SPF|ABX|GF|PBS|Butyrate)(?:・(?:SPF|ABX|GF|PBS|Butyrate)){4}$/));
  });
});
