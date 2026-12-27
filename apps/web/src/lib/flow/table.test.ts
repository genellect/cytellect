import {describe, expect, it} from "vitest";
import {divided, dividedBy, saidOf} from "./by-table";
import {cellsOf} from "./cells";
import {EMPTY} from "./experiment";
import {divide, readBy, readOtherwise, readTable, type Table, type Use} from "./table";
import {listOfPlates} from "./table-plate";

/** Names of images as microscopes and researchers write them. The table is what lies on the clipboard. */
const imagesOf = (paths: readonly string[]) => paths.map(path => ({id: path, paths: [path]}));
const lines = (...rows: ReadonlyArray<readonly (string | number)[]>) => rows.map(row => row.join("\t")).join("\n");
const cells = (table: string) => ({...cellsOf(table)!, merged: null});
/** What a table says of the images: 「群 · もう 1 つの違い · n で数えるもの」 for each, and what each column is. `mixed`: what the screen says
 * was put together in one group, by its values. */
function told(table: Table | null, uses?: readonly Use[]) {
  if (!table) return null;
  const own = divide(table, uses), after = divided(EMPTY, table, uses && {uses}), said = saidOf(after, dividedBy(after)!, [...table.found.keys()]), place = new Map([...own.places].map(([id, {group, level, unit}]) => [id, [group === null ? null : own.groups[group], level === null ? null : own.levels[level], unit === null ? null : own.units?.labels.get(unit)].filter(part => part !== null).join(" · ")]));
  return {by: table.by, uses: table.uses.join(" "), groups: own.groups, control: own.control === null ? null : own.groups[own.control], kind: own.units?.kind ?? null, units: own.units?.labels.size ?? 0, place, torn: own.torn, mixed: said.mixed.map(({text}) => text), joined: said.joined.map(({text}) => text), counts: said.lines.find(({kind}) => kind === "count")?.text ?? null, without: table.without, choice: table.other !== null};
}
const read = (table: string, paths: readonly string[]) => told(readTable(cells(table), imagesOf(paths)));
const placed = (own: ReturnType<typeof told>, paths: readonly string[]) => paths.map(path => own?.place.get(path) ?? null);
/** Every combination, the last list the fastest. */
const all = (...lists: ReadonlyArray<readonly (string | number)[]>) => lists.reduce<Array<Array<string | number>>>((rows, list) => rows.flatMap(row => list.map(own => [...row, own])), [[]]);

describe("the words above the columns", () => {
  const body = Array.from({length: 8}, (_, at) => [`img_${at + 1}`, at < 4 ? "WT" : "KO", at % 2 ? "ActD" : "DMSO", `m${at % 4 + 1}`, "DAPI"]), names = imagesOf(body.map(([name]) => `${name}.tif`));
  const heads = ["file", "Genotype", "Drug", "Mouse", "Stain"], above: Array<[string, string[][]]> = [["who did it", [["Experimenter", "Hanako Sato"]]], ["the day", [["Date", "2024-03-12"]]], ["a title and a day", [["Kidney of ABC", "2024-03-12"]]], ["several lines", [["Experimenter", "Hanako Sato"], ["Date", "2024-03-12"], ["Microscope", "LSM 880"]]], ["a line, an empty one", [["Project", "Kidney"], []]], ["a title alone", [["Knockout of ABC"]]], ["three in a line", [["Treatment", "Drug", "Hanako Sato"]]]];
  it.each(above)("are not taken from a line above the table: %s", (_, lines_) => {
    for (const wide of [2, 3, 5]) for (const heading of [heads, ["file", "Genotype", "Rig", "Xyz", "Q"]]) {
      const rows = [...lines_, heading.slice(0, wide), ...body.map(own => own.slice(0, wide))].map(own => Array.from({length: Math.max(wide, ...lines_.map(({length}) => length))}, (__, at) => own[at] ?? "")), table = readTable({rows, merged: null}, names)!;
      expect([wide, table.columns.slice(0, wide).map(({header}) => header), table.found.size]).toEqual([wide, heading.slice(0, wide), 8]);
    }
  });
  it("are the lower ones where two lines name the columns, and the upper one where the lower leaves a column empty", () => {
    const table = readTable({rows: [["Image", "Biology", "", "", "Stain"], ["file", "Genotype", "Drug", "Mouse", ""], ...body], merged: null}, names)!;
    expect(table.columns.map(({header}) => header)).toEqual(heads);
  });
  it("are those of the first line where the first image has words for its values", () => {
    const table = readTable({rows: [["", "Info", "Animal"], ["img_1", "control", "mouse 1"], ["img_2", "drug", "mouse 2"], ["img_3", "sham", "mouse 3"]], merged: null}, imagesOf(["img_1.tif", "img_2.tif", "img_3.tif"]))!;
    expect([table.columns.map(({header}) => header), table.found.size]).toEqual([["", "Info", "Animal"], 3]);
  });
});

describe("which row speaks of which image", () => {
  it("is known from the whole name of the file, whatever else the table has counted", () => {
    // zenodo.org/records/7950222: numbers for names, and rows of images that were not chosen.
    const names = ["20230407_1", "20230407_2", "20230413_1", "20230413_11", "20230407_13", "20230413_22"], own = read(lines(["hiPSC line", "Experiment", "Image_ID", "Ecad_positive_cells", "Total_cells", "%"], ["CRISPR", "IF6", "20230407_1", 63, 272, "23.2"], ["CRISPR", "IF7", "20230407_2", 34, 246, "13.8"],
      ["DMD", "IF6", "20230413_1", 16, 312, "5.1"], ["DMD", "IF7", "20230413_11", 21, 280, "7.5"], ["Healthy", "IF6", "20230407_13", 81, 230, "35.2"], ["Healthy", "IF7", "20230413_22", 90, 241, "37.3"], ["Healthy", "IF9", "20230502_1", 70, 233, "30.0"]), names.map(name => `ECad/${name}.nd2`));
    expect(own).toMatchObject({by: "name", uses: "group run image none none none", groups: ["CRISPR", "DMD", "Healthy"], control: null, kind: "run", units: 2, torn: [], mixed: [], without: 1, choice: false});
    expect(placed(own, names.map(name => `ECad/${name}.nd2`))).toEqual(["CRISPR · IF6", "CRISPR · IF7", "DMD · IF6", "DMD · IF7", "Healthy · IF6", "Healthy · IF7"]);
  });
  it("is known from an animal's number, which stands in the names of several images", () => {
    // Two differences that are crossed: one on the axis, one beside it.
    const mice: ReadonlyArray<readonly [number, string, string]> = [[101, "WT", "vehicle"], [102, "Tg", "vehicle"], [103, "WT", "compound"], [104, "Tg", "compound"], [105, "WT", "vehicle"], [106, "Tg", "vehicle"], [107, "WT", "compound"], [108, "Tg", "compound"]];
    const paths = mice.flatMap(([mouse]) => ["s2_L", "s2_R", "s3_L"].map(section => `m${mouse}_${section}.czi`)), own = read(lines(["マウス番号", "遺伝子型", "投与"], ...mice), paths);
    expect(own).toMatchObject({by: "number", uses: "animal second group", groups: ["vehicle", "compound"], control: "vehicle", kind: "animal", units: 8});
    expect(placed(own, paths.slice(0, 4))).toEqual(["vehicle · WT · マウス 101", "vehicle · WT · マウス 101", "vehicle · WT · マウス 101", "vehicle · Tg · マウス 102"]);
  });
  it("is not known from a number that only ends like one of the names", () => {
    // 24-0317 is the number of the case, in the folder and in every name: a sample is not looked for over the border of the folder.
    const samples = Array.from({length: 24}, (_, at) => at + 1), paths = samples.map(sample => `24-0317/24-0317-${sample}_SR.ndpi`), group = (sample: number) => ["BDL", "BDL+low", "BDL+high", "sham"][Math.floor((sample - 1) / 2) % 4];
    const own = read(lines(["標本番号", "マウス", "群"], ...samples.map(sample => [`24-0317-${sample}`, Math.ceil(sample / 2), group(sample)])), paths);
    expect(own).toMatchObject({by: "part", uses: "image animal group", kind: "animal", units: 12, control: "sham"});
    expect(placed(own, paths)).toEqual(samples.map(sample => `${group(sample)} · マウス ${Math.ceil(sample / 2)}`));
  });
  it("is known from a well in any spelling, in one column or in two", () => {
    const paths = all(["B", "C"], [2, 3, 4]).map(([row, column]) => `230622/${row} - 0${column}(fld 1).tif`), doses = ["0 nM", "1 nM", "10 nM"];
    for (const [headers, well] of [[["Well"], (row: string, column: number) => [`${row}${column}`]], [["Well"], (row: string, column: number) => [`${row}0${column}`]], [["row", "column"], (row: string, column: number) => [row, column]], [["Well"], (row: string, column: number) => [`r0${row === "B" ? 2 : 3}c0${column}`]]] as const) {
      const own = read(lines([...headers, "Paclitaxel"], ...all(["B", "C"], [2, 3, 4]).map(([row, column]) => [...well(`${row}`, Number(column)), doses[Number(column) - 2]])), paths);
      expect(own).toMatchObject({by: "well", groups: doses, kind: null, units: 0});expect(placed(own, paths)).toEqual([...doses, ...doses]);
    }
  });
  it("is known from two columns together, a day and a number", () => {
    const paths = all(["20230407", "20230413"], [1, 2, 3, 4]).map(([day, number]) => `${day}_${number}.nd2`), group = (day: string, number: number) => (day === "20230407") === number < 3 ? "WT" : "KO";
    const own = read(lines(["Date", "No.", "Genotype"], ...all(["2023/4/7", "2023/4/13"], [1, 2, 3, 4]).map(([day, number]) => [day, number, group(day === "2023/4/7" ? "20230407" : "20230413", Number(number))])), paths);
    expect(placed(own, paths).map(place => place?.split(" · ")[0])).toEqual(all(["20230407", "20230413"], [1, 2, 3, 4]).map(([day, number]) => group(`${day}`, Number(number))));
    expect(own).toMatchObject({control: "WT", kind: "run", units: 2});
  });
  it("is never known from a result that has the number of an image by accident", () => {
    // Two cells of every field: the first of them has as many spots as the field has for a number.
    const fields = all(["WT", "KO"], [1, 2, 3, 4]), own = read(lines(["Genotype", "Field", "Spot count"], ...fields.flatMap(([group, field]) => [[group, field, field], [group, field, Number(field) + 4]])), fields.map(([group, field]) => `${group}_${field}.tif`));
    expect(own).toMatchObject({uses: "group image none", groups: ["WT", "KO"]});
  });
  it("is asked where two numbers of the names fit the table as well", () => {
    const paths = all([1, 2, 3, 4], [1, 2, 3, 4]).map(([a, b]) => `${a}_${b}.tif`), table = readTable(cells(lines(["No.", "Group"], [1, "WT"], [2, "KO"], [3, "WT"], [4, "KO"])), imagesOf(paths))!;
    expect(told(table)).toMatchObject({choice: true});
    // The first and the second number: both are offered, and they give other groups.
    expect([told(table)!.place.get("1_2.tif"), told(readOtherwise(table))!.place.get("1_2.tif")].sort()).toEqual(["KO · 2", "WT · 1"]);
    expect(readOtherwise(readOtherwise(table)).found).toEqual(table.found);
  });
  it("is not known when the table is that of other images", () => {
    const paths = ["20230407_1.nd2", "20230407_2.nd2", "20230413_1.nd2"];
    expect(read(lines(["Mouse", "Group"], [901, "WT"], [902, "KO"]), paths)).toBeNull();
    expect(read(lines(["Drug", "Dose"], ["DMSO", 0], ["Paclitaxel", 10]), paths)).toBeNull();
    // A few of 1 to 12 are among the last numbers of any names: a table that finds less than most of the images is none.
    expect(read(lines(["Mouse", "Group"], ...Array.from({length: 4}, (_, at) => [at + 1, at % 2 ? "WT" : "KO"])), Array.from({length: 24}, (_, at) => `slide_${at + 1}.tif`))).toBeNull();
  });
});

describe("tables as they lie in Excel", () => {
  const paths = ["m1_a.tif", "m1_b.tif", "m2_a.tif", "m3_a.tif", "m4_a.tif"], groups = ["WT", "WT", "WT", "KO", "KO"];
  const same = (table: string) => placed(read(table, paths), paths).map(place => place?.split(" · ")[0]);
  it("may have titles above them, no header, full-width characters, and lie on their side", () => {
    expect(same(lines(["2023 年の実験", "", ""], ["", "", ""], ["マウス", "群", "備考"], ["m1", "WT", ""], ["m2", "WT", "撮り直し"], ["m3", "KO", ""], ["m4", "KO", ""]))).toEqual(groups);
    expect(same(lines(["m1", "WT"], ["m2", "WT"], ["m3", "KO"], ["m4", "KO"]))).toEqual(groups);
    expect(same(lines(["m3", "KO"], ["m1", "WT"], ["m2", "WT"], ["m4", "KO"]))).toEqual(groups);
    // KO is also a word above columns. A row below others of its form is one of them.
    expect(same(lines(["m1", "WT"], ["m2", "KO"], ["m3", "WT"], ["m4", "WT"]))).toEqual(["WT", "WT", "KO", "WT", "WT"]);
    expect(same(lines(["マウス", "群"], ["ｍ１", "ＷＴ"], ["ｍ２", "ＷＴ"], ["ｍ３", "ＫＯ"], ["ｍ４", "ＫＯ"]))).toEqual(["ＷＴ", "ＷＴ", "ＷＴ", "ＫＯ", "ＫＯ"]);
    expect(same(lines(["Mouse", "m1", "m2", "m3", "m4"], ["Genotype", "WT", "WT", "KO", "KO"], ["Sex", "f", "f", "m", "m"]))).toEqual(groups);
  });
  it("is read by another column when the researcher says so, however the table lies", () => {
    const files = paths.slice(1).map((path, at) => [`m${at + 1}`, path]), list = [["Mouse", "File", "Genotype"], ...files.map(([mouse, file], at) => [mouse, file, at < 2 ? "WT" : "KO"])], turned = list[0].map((_, column) => list.map(row => row[column]));
    for (const own of [list, turned]) {
      const table = readTable(cells(lines(...own)), imagesOf(paths))!;
      expect(told(table)!.uses).toBe("animal image group");expect(told(readBy(table, 0))).toMatchObject({uses: "animal none group", groups: ["WT", "KO"], units: 4});
      // The genotype stands in no name.
      expect(readBy(table, 2)).toBeNull();
    }
  });
  it("may have a column for every group, with the images below it", () => {
    expect(same(lines(["WT", "KO"], ["m1", "m3"], ["m2", "m4"]))).toEqual(groups);
    // Two of three images stand in the first column: read as a list, the table would lack the others.
    expect(same(lines(["WT", "KO", "Het"], ["m1", "m3", "m4"], ["m2", "", ""]))).toEqual(["WT", "WT", "WT", "KO", "Het"]);
    // The names of one image in two colours, or animals above the columns, are no groups.
    const colours = all([1, 2, 3], ["dapi", "gfp"]).map(([at, colour]) => `s${at}_${colour}_x.tif`);
    expect(read(lines(["DAPI", "GFP"], ...[1, 2, 3].map(at => [`s${at}_dapi_x`, `s${at}_gfp_x`])), colours)?.groups).toEqual([]);
    expect(read(lines(["Mouse 1", "Mouse 2"], ["m1", "m3"], ["m2", "m4"]), paths)).toMatchObject({groups: [], kind: "animal", units: 2});
  });
  it("may leave the cells below a merged one empty", () => {
    expect(same(lines(["Genotype", "Mouse"], ["WT", "m1"], ["", "m2"], ["KO", "m3"], ["", "m4"]))).toEqual(groups);
    // Where the clipboard says what was merged, nothing else is filled.
    const own = {rows: [["Genotype", "Mouse"], ["WT", "m1"], ["", "m2"], ["KO", "m3"], ["", "m4"]], merged: [{row: 1, column: 0, rows: 2, columns: 1}]};
    expect(placed(told(readTable(own, imagesOf(paths))), paths).map(place => place?.split(" · ")[0])).toEqual(["WT", "WT", "WT", "KO", "Mouse m4"].map((place, at) => at === 4 ? expect.not.stringMatching(/^(?:WT|KO)$/) : place));
  });
  it("keep an empty cell empty where only some rows have a treatment", () => {
    const names = Array.from({length: 6}, (_, at) => `s${at + 1}.tif`), own = read(lines(["Sample", "Treatment"], ["s1", "ActD"], ["s2", ""], ["s3", "ActD"], ["s4", ""], ["s5", "ActD"], ["s6", ""]), names);
    expect([...own!.place.values()].filter(place => place.includes("ActD"))).toHaveLength(3);
  });
});

describe("a plate drawn as a table", () => {
  const wells = all(["A", "B", "C"], [1, 2, 3, 4]), paths = wells.map(([row, column]) => `plate/${row}0${column}.tif`);
  const drug = [["DMSO", "DMSO", "Taxol", "Taxol"], ["DMSO", "DMSO", "Taxol", "Taxol"], ["DMSO", "DMSO", "Taxol", "Taxol"]], dose = [["", "", "1 nM", "10 nM"], ["", "", "1 nM", "10 nM"], ["", "", "1 nM", "10 nM"]];
  const block = (title: string, own: readonly string[][]) => [[title, 1, 2, 3, 4], ...own.map((row, at) => ["ABC"[at], ...row])], expected = wells.map(([, column]) => column === 3 ? "Taxol 1 nM" : column === 4 ? "Taxol 10 nM" : "DMSO");
  it("has its conditions in the cells, also with a drug and a dose in blocks of their own", () => {
    expect(placed(read(lines(...block("Drug", drug), ["", "", "", "", ""], ...block("Dose", dose)), paths), paths)).toEqual(expected);
    // Beside each other, and with the letters above and the numbers at the side.
    expect(placed(read(lines(...block("Drug", drug).map((row, at) => [...row, "", ...block("Dose", dose)[at]])), paths), paths)).toEqual(expected);
    expect(placed(read(lines(["Drug", "A", "B", "C"], ...[0, 1, 2, 3].map(at => [at + 1, ...drug.map(row => row[at])])), paths), paths)).toEqual(expected.map(place => place.split(" ")[0]));
  });
  it("is called by what stands above it or in its corner, and never by the last line of the plate above", () => {
    const heads = (...own: ReadonlyArray<readonly (string | number)[]>) => listOfPlates(cells(lines(...own)).rows, null, null)![0];
    expect(heads(["Drug", "", "", "", ""], ...block("", drug), ["", "", "", "", ""], ...block("Dose (nM)", dose))).toEqual(["Well", "Drug", "Dose (nM)"]);
    expect(heads(...block("", drug), ...block("", dose))).toEqual(["Well", "Condition", "Condition"]);
  });
  it("is known without its letters and numbers where it has as many cells as the plate", () => {
    expect(placed(read(lines(...drug), paths), paths)).toEqual(expected.map(place => place.split(" ")[0]));
    // Other names, or another size: nobody knows which cell is which well.
    expect(read(lines(...drug), ["1.tif", "2.tif", "3.tif"])).toBeNull();
    expect(read(lines(["DMSO", "Taxol"], ["DMSO", "Taxol"]), paths)).toBeNull();
  });
  it("is none where drugs called A, B, C stand beside the values 1, 2, 3", () => {
    const list = lines(["Well", "Drug", "Mean", "SD", "CV"], ...wells.map(([row, column], at) => [`${row}${column}`, "ABC"[at % 3], at % 3 + 1, at % 3 + 2, at % 3 + 3]));
    expect(read(list, paths)).toMatchObject({groups: ["A", "B", "C"], uses: "image group none none none"});expect(read(list, paths)!.place.size).toBe(12);
  });
  it("may come once for every plate that the names tell apart", () => {
    const two = ["Plate 1", "Plate 2"].flatMap(name => paths.map(path => path.replace("plate/", `${name}/`))), turned = drug.map(row => [...row].reverse());
    const own = read(lines(...block("Plate 1", drug), ["", "", "", "", ""], ...block("Plate 2", turned)), two), flip = expected.map(place => place.split(" ")[0]);
    expect(placed(own, two).map(place => place?.split(" · ")[0])).toEqual([...flip, ...flip.map(place => place === "DMSO" ? "Taxol" : "DMSO")]);
  });
  it("makes no run of a replicate that is another well of the same plate", () => {
    const own = read(lines(["Well", "Drug", "Replicate"], ...wells.map(([row, column]) => [`${row}${column}`, Number(column) < 3 ? "DMSO" : "Taxol", "ABC".indexOf(`${row}`) + 1])), paths);
    expect(own).toMatchObject({kind: null, groups: ["DMSO", "Taxol"]});
  });
});

describe("the names of the groups", () => {
  it("are without the well that stands before them, also where most wells of the plate are empty", () => {
    // zenodo.org/records/17526657: `A1-JEDI2P` beside A1, and a line for every empty well.
    const wells = all([1, 2], ["A", "B", "C"]).map(([column, row]) => ({well: `${row}${column}`, sensor: column === 1 ? "JEDI2P" : "ASAP5"})), empty = all([3, 4, 5], ["A", "B", "C"]).map(([column, row]) => [`${row}${column}`, ""]);
    expect(read(lines(...wells.map(({well, sensor}) => [well, `${well}-${sensor}`]), ...empty), wells.map(({well, sensor}) => `${sensor}_P1${well}.nd2`))).toMatchObject({by: "well", groups: ["JEDI2P", "ASAP5"]});
  });
  it("are the drug and then its dose with the unit of the header, whatever stands first in the table", () => {
    const paths = [1, 2, 3, 4, 5, 6].map(at => `s${at}.tif`), own = read(lines(["Image", "Dose (nM)", "Drug"], ["s1", 0, "DMSO"], ["s2", 1, "Taxol"], ["s3", 10, "Taxol"], ["s4", 0, "DMSO"], ["s5", 1, "Taxol"], ["s6", 10, "Taxol"]), paths);
    expect(own!.groups).toEqual(["DMSO 0 nM", "Taxol 1 nM", "Taxol 10 nM"]);
  });
  it("are those that most rows write, however a few are written", () => {
    const paths = [1, 2, 3, 4, 5, 6].map(at => `s${at}.tif`);
    expect(read(lines(["Image", "Drug"], ["s1", "wild type"], ["s2", "Wild-type"], ["s3", "Wild-type"], ["s4", "KO"], ["s5", "ko"], ["s6", "KO "]), paths)).toMatchObject({groups: ["Wild-type", "KO"]});
  });
});

describe("what the columns are", () => {
  const ten = Array.from({length: 10}, (_, at) => at + 1), paths = ten.map(at => `img_${String(at).padStart(3, "0")}.tif`), name = (at: number) => `img_${String(at).padStart(3, "0")}`;
  it("comments, sizes and what is the same everywhere are no groups, and a difference within the groups is said", () => {
    const own = read(lines(["Image", "Condition", "Medium", "Comments", "Size (kb)", "Antibody"], ...ten.map(at => [name(at), at % 2 ? "Control" : "Drug", "DMEM", at === 3 ? "blurry" : "", 1000 + at * 7, at < 6 ? "p53" : "p21"])), paths);
    expect(own).toMatchObject({uses: "image group none none none none", groups: ["Control", "Drug"], control: "Control", mixed: ["p21・p53", "blurry・なし"]});
  });
  it("a difference is told whatever stands above it, and what everybody has is not", () => {
    const with_ = (header: string, cell: (at: number) => string | number, more: readonly string[] = []) => read(lines(["Image", "Time", header, ...more], ...ten.map(at => [name(at), at < 6 ? "4 h" : "21 h", cell(at), ...more.map(() => Math.ceil(at / 2))])), paths)!.mixed;
    // A place in the tube has words, fields have numbers.
    expect(with_("position_in_tube", at => at % 2 ? "top" : "middle")).toEqual(["top・middle"]);expect(with_("Position", at => (at - 1) % 5 + 1)).toEqual([]);
    // Nobody knows what an unknown word means: it may be what the animals were given. Their sex is told as well.
    expect(with_("Vehicle type", at => Math.ceil(at / 2) % 2 ? "saline" : "oil", ["Mouse"])).toEqual(["saline・oil"]);expect(with_("Sex", at => Math.ceil(at / 2) % 2 ? "f" : "m", ["Mouse"])).toEqual(["f・m"]);
    // How the pictures were made is told, also where it was another way for a single one.
    expect(with_("Objective", at => at % 2 ? "10x" : "20x")).toEqual(["10x・20x"]);expect(with_("Objective", at => at === 3 ? "20x" : "10x")).toEqual(["10x・20x"]);
    // Ages that were chosen are told, those that every animal just has are not; and words are no measurement.
    expect(with_("Age", at => Math.ceil(at / 2) % 2 ? "Child" : "Adult", ["Mouse"])).toEqual(["Child・Adult"]);expect(with_("Age", at => 50 + Math.ceil(at / 2), ["Mouse"])).toEqual([]);
    expect(with_("Measurement", at => at % 2 ? "uPAINT" : "bright light")).toEqual(["uPAINT・bright light"]);
    // Numbers under an unknown word are told while images have them in common; what every image has for itself was measured.
    expect(with_("Rmax", at => at % 3 ? 40 : 60 + at)).toEqual(["Rmax 40・63・66・69"]);expect(with_("Rmax", at => 40 + at * at)).toEqual([]);
  });
  it("a column of the same groups in other words is no further difference", () => {
    expect(read(lines(["Image", "Genotype", "Group no."], ...ten.map(at => [name(at), at % 2 ? "WT" : "KO", at % 2 ? 1 : 2])), paths)).toMatchObject({groups: ["WT", "KO"], mixed: []});
  });
  it("numbers that begin anew in every group are other animals, and an animal of several days, tissues or treatments is one", () => {
    const five = (header: string, [a, b]: readonly [string, string], animal: string, number = (at: number) => at) => read(lines(["Image", header, animal], ...ten.map(at => [name(at), at < 6 ? a : b, number((at - 1) % 5 + 1)])), paths);
    expect(five("Group", ["WT", "KO"], "Mouse")).toMatchObject({uses: "image group animal", kind: "animal", units: 10});
    expect(five("Group", ["Benign", "Metastatic"], "Patient")).toMatchObject({units: 10});
    // Mouse 1 of day 1 and of day 7 are two in most notebooks; called m1 it is one.
    expect(five("Day", ["1", "7"], "Mouse")).toMatchObject({units: 10});expect(five("Day", ["1", "7"], "Mouse", at => 100 + at)).toMatchObject({units: 5});
    // Of one animal: two tissues, the numbers of a longer list, and the cells of one donor. Where only the number says so, it is told.
    expect(five("Group", ["Control", "Drug"], "Mouse", at => 11 + 7 * at)!.joined).toEqual([]);expect(five("Treatment", ["DMSO", "Drug"], "Donor")!.joined).toEqual(["DMSO・Drug"]);expect(five("Tissue", ["visceral fat", "subcutaneous fat"], "Mouse")!.joined).toEqual(["visceral fat・subcutaneous fat"]);
    expect(five("Tissue", ["visceral fat", "subcutaneous fat"], "Mouse")).toMatchObject({units: 5});
    expect(five("Group", ["Control", "Drug"], "Mouse", at => 11 + 7 * at)).toMatchObject({units: 5});expect(five("Treatment", ["DMSO", "Drug"], "Donor")).toMatchObject({units: 5});
    // Long numbers belong to one animal, also where it stands in two groups (before and after).
    expect(five("Time", ["before", "after"], "Mouse", at => 7000 + at)).toMatchObject({kind: "animal", units: 5});
    // zenodo.org/records/11073042: one case has its core and its edge in the rows below each other.
    expect(read(lines(["ROI", "Case", "Class"], ...ten.map(at => [name(at), Math.ceil(at / 2), at % 2 ? "Core" : "Edge"])), paths)).toMatchObject({groups: ["Core", "Edge"], units: 5});
  });
  it("words and counts under the name of an animal are no animals", () => {
    expect(read(lines(["Image", "Cells", "Specimen"], ...ten.map(at => [name(at), at < 6 ? "HeLa" : "A549", at % 2 ? "infected cells" : "beads"])), paths)).toMatchObject({kind: null});
    expect(read(lines(["Image", "Genotype", "embryos"], ...ten.map(at => [name(at), at < 6 ? "WT" : "hkb-", [11, 16, 27][at % 3]])), paths)).toMatchObject({kind: null, mixed: []});
  });
  it("samples that are finer than the experiments leave open what n counts", () => {
    // Two embryos of each genotype on every day of staining, against dishes that are numbered anew in every group.
    const rows = [1, 2].flatMap(day => ["WT", "KO"].flatMap(group => [1, 2].map(at => [day, group, at] as const))).flatMap(row => [row, row]), paths = rows.map((_, at) => `s${at + 1}.tif`), table = (sample: (day: number, group: string, at: number) => string) => read(lines(["Image", "Genotype", "Experiment", "Sample"], ...rows.map(([day, group, at], index) => [`s${index + 1}`, group, `E${day}`, sample(day, group, at)])), paths);
    expect(table((day, group, at) => `MM${day}${group === "WT" ? 1 : 2}-${at}`)).toMatchObject({kind: null, mixed: [], counts: "Sample"});
    expect(table((_, __, at) => `dish ${at}`)).toMatchObject({kind: "run", units: 2});
  });
  it("a day on which several groups were done is a run, the day of the picture is none", () => {
    const day = (header: string) => read(lines(["Image", "Treatment", header], ...ten.map(at => [name(at), at % 2 ? "DMSO" : "Drug", at < 6 ? "2023-04-07" : "2023-04-13"])), paths);
    expect([day("Date")!.kind, day("Scan date")!.kind]).toEqual(["run", null]);
    // Every group has a day of its own.
    expect(read(lines(["Image", "Treatment", "Date"], ...ten.map(at => [name(at), at < 6 ? "DMSO" : "Drug", at < 6 ? "2023-04-07" : "2023-04-13"])), paths)).toMatchObject({kind: null});
  });
  it("numbers of groups that begin anew in every experiment are no groups where words say them", () => {
    // zenodo.org/records/14392311: group 1 has PBS in one experiment and the infection in the next.
    const rows = [["MH62", 1, 2, "PBS"], ["MH62", 2, 2, "S. Tm"], ["MH62", 3, 2, "C. rodentium"], ["MH63", 1, 3, "S. Tm"], ["MH63", 2, 3, "C. rodentium"], ["MH64", 1, 2, "PBS"], ["MH64", 2, 2, "S. Tm"], ["MH65", 1, 5, "C. rodentium"]] as const, own = rows.map(([experiment, group]) => `${experiment}_G${group}_20X_DAPI_15_11_22.czi`);
    const table = read(lines(["Experiment name", "Group number", "Group size", "Pathogen"], ...rows), own);
    expect(table).toMatchObject({groups: ["PBS", "S. Tm", "C. rodentium"], kind: "run", units: 4});expect(placed(table, own).map(place => place?.split(" · ")[0])).toEqual(rows.map(([, , , pathogen]) => pathogen));
  });
  it("the cells that were measured are no groups", () => {
    const own = read(lines(["Image", "Induction", "Cell"], ...ten.map(at => [name(at), at < 6 ? "Dox" : "NI", `'0${Math.ceil(at / 2)}-0${at % 2 + 1}`])), paths);
    expect(own).toMatchObject({uses: "image group none", groups: ["Dox", "NI"], mixed: []});
    expect(read(lines(["Image", "Cell"], ...ten.map(at => [name(at), at < 6 ? "A549" : "H1299"])), paths)).toMatchObject({groups: ["A549", "H1299"]});
  });
  it("images whose rows contradict each other are told, and stand nowhere", () => {
    const own = read(lines(["Image", "Group"], ...ten.map(at => [name(at), at < 6 ? "WT" : "KO"]), [name(1), "KO"]), paths);
    expect(own).toMatchObject({torn: [paths[0]], groups: ["WT", "KO"]});expect(placed(own, paths.slice(0, 2))).toEqual(["", "WT"]);
  });
  it("a slide with an animal of every group divides nothing, and counts nothing", () => {
    // One slide holds four animals, the first of each group on the first slide: the table says four things of every image, and
    // the number that they have in common is no animal.
    const slides = Array.from({length: 8}, (_, at) => `Slide0${at + 1}`), groups = ["vehicle", "anti-PD-1", "drug", "both"];
    const own = read(lines(["スライド", "切片", "群", "マウス"], ...all(slides, [1, 2, 3, 4]).map(([slide, section]) => [slide, section, groups[Number(section) - 1], slides.indexOf(`${slide}`) + 1])), slides.map(slide => `${slide}.qptiff`));
    expect(own).toMatchObject({groups: [], kind: null, torn: slides.map(slide => `${slide}.qptiff`)});
  });
  it("images for which the further difference is empty stand together, so that they stay in the figure", () => {
    const table = readTable(cells(lines(["Image", "Drug", "Region"], ...ten.map(at => [name(at), at % 2 ? "Control" : "Drug", at < 5 ? "CA1" : at < 9 ? "DG" : ""]))), imagesOf(paths))!, own = divide(table);
    expect(own.levels).toEqual(["CA1", "DG", "Region なし"]);expect([...own.places.values()].every(({level}) => level !== null)).toBe(true);
  });
});
