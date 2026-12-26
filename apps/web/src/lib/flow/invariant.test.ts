import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";
import {planOf} from "../workspace/import-plan";
import {cellsOf, divided, dividedBy, knownBefore, saidOf} from "./by-table";
import {EMPTY, type Experiment} from "./experiment";
import {fromReading} from "./from-reading";
import {readNames, type NamedImage} from "./image-names";
import {readTable} from "./table";

/**
 * Whatever was put together in one group, and is known to differ, is said on the screen by its values; or it is on the list below. The
 * test looks at the cells and the names themselves, and never asks the code why it was silent (`silentOf`).
 */
interface End {
  /** For every image the group in which it stands. */
  cells: number[];
  /** For every image what the screen says of it, and the run or animal that it was taken for. */
  told: string[]; texts: string[]; unit: Array<string | null>;
}
/** The end of the way: the names are read, the table is pasted, and the screen says what it made of them. */
function end(images: readonly NamedImage[], rows: string[][]): End & {found: ReadonlyMap<string, readonly number[]>; headers: string[]; rows: string[][]; divides: boolean[]; said: ReturnType<typeof saidOf>; after: Experiment} {
  const reading = readNames(images), before = fromReading(reading, EMPTY), table = readTable({rows, merged: null}, images)!, after = divided(before, table, knownBefore(before, reading)), made = dividedBy(after)!, ids = images.map(({id}) => id), said = saidOf(after, made, ids), {mixed, several} = said;
  return {said, after, cells: cellsOf(after, ids), told: ids.map(id => mixed.map(({of}) => of.get(id) ?? "").join("|")), texts: [...mixed.map(({text}) => text), ...several], unit: ids.map(id => after.fields?.[id]?.unit_id ?? null),
    found: table.found, headers: table.columns.map(({header}) => header), rows: table.rows, divides: made.uses.map(use => use !== "none" && use !== "image")};
}
const plain = (cell: string) => cell.normalize("NFKC").toLowerCase().replace(/^(\d+)\.0+$/, "$1").replace(/[\s_.-]+(?=[\p{L}\p{N}])/gu, "").trim(), nothing = (cell: string) => /^(?:|n\/?a|nan)$/.test(plain(cell));
/** Whether two images of one group differ in what `value` says, and the screen says the same of both. */
function hidden({cells, told}: End, value: (image: number) => string | null): boolean {
  const seen = new Map<string, string>();
  return cells.some((cell, image) => {
    const own = value(image), key = `${cell} ${told[image]}`;
    if (!cell || own === null) return false;
    if (!seen.has(key)) seen.set(key, own);
    return seen.get(key) !== own;
  });
}

describe("what was put together is said", () => {
  interface Study {id: string; names: string[]; rows: string[][]; silent: Record<string, string>; end?: {text: string; lines: string[]}}
  const {studies} = JSON.parse(readFileSync(new URL("../../../../../fixtures/public/flow/tables.json", import.meta.url), "utf8")) as {studies: Study[]};
  const imagesOf = (paths: readonly string[]): NamedImage[] => {const {fields = []} = planOf(paths), taken = new Set(fields.flatMap(({files}) => files.map(({path}) => path)));return [...fields.map(({files}) => files.map(({path}) => path)), ...paths.filter(path => !taken.has(path)).map(path => [path])].map(own => ({id: own[0], paths: own}));};
  it.each(studies.map(study => [study.id, study] as const))("of the table of %s, but for the columns that were looked at and may be silent", (_, {names, rows, silent}) => {
    const images = imagesOf(names), own = end(images, rows);
    const quiet = own.headers.flatMap((header, column) => {
      // The cells of an image that contradict each other are told in another place.
      const value = (image: number) => {const cells = new Set((own.found.get(images[image].id) ?? []).map(row => own.rows[row][column]).filter(cell => !nothing(cell)).map(plain));return cells.size > 1 || !own.found.has(images[image].id) ? null : [...cells][0] ?? "";};
      return !own.divides[column] && hidden(own, value) ? [header] : [];
    });
    expect(quiet.toSorted()).toEqual(Object.keys(silent ?? {}).toSorted());
  });
  it.each(studies.map(study => [study.id, study] as const))("of the names of %s: words that several images have and others have not", (_, {names, rows}) => {
    const images = imagesOf(names), own = end(images, rows), words = images.map(({paths}) => new Set((paths[0].replace(/\.\w+$/, "").match(/\p{L}{2,}/gu) ?? []).map(word => word.toLowerCase()))), all = new Set(words.flatMap(held => [...held]));
    const quiet = [...all].filter(word => words.filter(held => held.has(word)).length > 1 && hidden(own, image => `${words[image].has(word)}`));
    expect(quiet.toSorted()).toEqual([]);
  });
  it.each(studies.filter(study => study.end).map(study => [study.id, study] as const))("of %s, whose names know a condition that the table lacks", (_, {names, rows, end: before}) => {
    const {text, lines} = end(imagesOf(names), rows).said;
    expect({text, lines: lines.map(own => own.text)}).toEqual(before);
  });
  // Two groups with 12 images each, in which something else differs as well: two values, each in both groups.
  const KINDS: Record<string, readonly string[]> = {words: ["top", "middle"], drugs: ["DMSO", "Wortmannin", "BrefeldinA"], codes: ["AB12x", "CD34y"], doses: ["5", "10", "50"], amounts: ["4 h", "24 h"], "0 and 1": ["0", "1"], "yes and no": ["yes", "no"], signs: ["-", "+"], genotypes: ["-/-", "+/+"], dates: ["2024-03-04", "2024-03-11"], counts: ["1", "2", "3"], japanese: ["薬あり", "薬なし"], many: ["Aa", "Bb", "Cc", "Dd", "Ee", "Ff", "Gg", "Hh"].map(word => `${word}cid`)};
  const TOLD = ["", "Foo", "Vehicle", "Treatment", "Genotype", "Cell line", "Time (h)", "Dose (nM)", "Region", "Sex", "Age", "Antibody", "Channel 1", "Comments", "Objective", "Status", "Buffer", "Score", "群", "備考", "部位", "染色"];
  /** Headings that say one of the reasons, with the values to which it applies. Nothing else may be silent. */
  const SILENT: Record<string, readonly string[]> = {Mouse: ["codes", "doses", "counts", "0 and 1"], "個体": ["codes", "doses", "counts", "0 and 1"], Experiment: ["codes", "doses", "counts", "0 and 1"], Replicate: ["codes", "doses", "counts", "0 and 1"], "実験回": ["codes", "doses", "counts", "0 and 1"],
    Well: ["codes", "doses", "counts", "0 and 1"], Section: ["codes", "doses", "counts", "0 and 1"], "視野": ["codes", "doses", "counts", "0 and 1"], Area: ["doses", "counts"], "Mean intensity": ["doses", "counts"], "細胞数": ["doses", "counts"]};
  const at = (values: readonly string[], image: number) => values[Math.floor(image / 2) % values.length], group = (image: number) => image % 2 ? "Ctrl" : "Drug", number = (image: number) => String(image + 1).padStart(3, "0"), size = (values: readonly string[]) => Math.max(24, 4 * values.length);
  it.each([...TOLD, ...Object.keys(SILENT)].map(header => [header || "(none)", header] as const))("under the heading %s", (_, header) => {
    const quiet = Object.entries(KINDS).flatMap(([kind, values]) => {
      const all = Array.from({length: size(values)}, (_, image) => image), images = all.map(image => ({id: `${image}`, paths: [`scan_${number(image)}.tif`]})), own = end(images, [["Image", "Group", header], ...all.map(image => [`scan_${number(image)}`, group(image), at(values, image)])]);
      return hidden(own, image => at(values, image)) ? [kind] : [];
    });
    // Days are those of the experiment, whatever stands above them.
    const may = ["dates", ...SILENT[header] ?? []];
    expect(quiet.filter(kind => !may.includes(kind))).toEqual([]);
  });
  it.each([["a folder", (value: string, image: number) => `${value}/scan_${number(image)}.tif`], ["the name", (value: string, image: number) => `scan_${value}_${number(image)}.tif`], ["the end of the name", (value: string, image: number) => `${number(image)}_${value}.tif`]] as const)("in %s", (_, nameOf) => {
    const quiet = Object.entries(KINDS).flatMap(([kind, values]) => {
      if (values.some(value => value.includes("/"))) return [];
      const all = Array.from({length: size(values)}, (_, image) => image), images = all.map(image => ({id: `${image}`, paths: [nameOf(at(values, image).replace(" ", ""), image)]})), own = end(images, [["Image", "Group"], ...images.map(({paths: [path]}, image) => [path, group(image)])]);
      return hidden(own, image => at(values, image)) ? [kind] : [];
    });
    // 1, 2, 3 in a name count the pictures. A sign alone (`+/scan_001.tif`) is not read from names: only a table says it.
    expect(quiet.filter(kind => !["dates", "counts", "0 and 1", "signs"].includes(kind))).toEqual([]);
  });

  // The kinds of errors that the measurements of unseen tables found (docs/web.md, "How well it reads"), each with words of its own.
  const all = (...lists: ReadonlyArray<readonly string[]>) => lists.reduce<string[][]>((rows, list) => rows.flatMap(row => list.map(own => [...row, own])), [[]]);
  const listed = (paths: readonly string[], headers: readonly string[], row: (path: string, at: number) => readonly string[]) => end(paths.map(path => ({id: path, paths: [path]})), [["Image", ...headers], ...paths.map((path, at) => [path, ...row(path, at)])]);
  const linesOf = ({said}: ReturnType<typeof end>) => said.lines.map(({text}) => text);
  it("although two others together tell it", () => {
    const rows = all(["A", "B"], ["low", "high"], ["Abc", "Def"], ["1", "2", "3"]), paths = rows.map((_, at) => `scan_${number(at)}.tif`);
    // What the third says follows from both others, and from none of them alone.
    const own = listed(paths, ["Group", "Buffer", "Vendor", "Shade"], (_, at) => {const [group, buffer, vendor] = rows[at];return [group, buffer, vendor, (buffer === "low") === (vendor === "Abc") ? "pale" : "dark"];});
    expect(linesOf(own).toSorted()).toEqual(["Abc・Def", "low・high", "pale・dark"]);
    // Another word for the same is told once.
    expect(listed(paths, ["Group", "Buffer", "Buffer no."], (_, at) => [rows[at][0], rows[at][1], rows[at][1] === "low" ? "x7" : "x9"]).said.mixed.map(({text}) => text)).toEqual(["low・high"]);
  });
  it("factor by factor, where names or cells say several at once", () => {
    const rows = all(["Aurora", "Plk"], ["5A", "6A", "dN"], ["prophase", "anaphase", "telophase"], ["1", "2"]), paths = rows.map(row => `${row.join("_")}.tif`), factors = ["Aurora・Plk", "5A・6A・dN", "prophase・anaphase・telophase"].map(text => text.split("・").toSorted().join("・"));
    const plainly = (lines: readonly string[]) => lines.map(text => text.split("・").toSorted().join("・"));
    expect(plainly(linesOf(listed(paths, ["Group"], (_, at) => [at % 2 ? "Ctrl" : "Drug"])))).toEqual(expect.arrayContaining(factors));
    const scans = rows.map((_, at) => `scan_${number(at)}.tif`);
    expect(plainly(linesOf(listed(scans, ["Group", "Legend"], (_, at) => [at % 2 ? "Ctrl" : "Drug", `${rows[at][0]} ${rows[at][1]} in ${rows[at][2]}`])))).toEqual(expect.arrayContaining(factors));
    // A number says what it counts by the word before it.
    expect(linesOf(listed(all(["mel"], ["conc"], ["2", "3", "5"], ["a", "b", "c", "d"]).map(row => `${row.join("_")}.tif`), ["Group"], (_, at) => [at % 2 ? "Ctrl" : "Drug"]))).toContainEqual("conc 2・3・5");
  });
  it("and the kind of the file is never the only group, when the names know a condition", () => {
    const paths = all(["WT", "KO"], ["1", "2", "3", "4"]).map(row => `${row.join("_")}.tif`), own = listed(paths, ["Info"], (_, at) => [at % 2 ? "Z-stack, tif" : "Max projection, tif"]);
    expect(own.after.groups.map(({label}) => label)).toEqual(["WT", "KO"]);expect(linesOf(own)).toEqual(["Max projection, tif・Z-stack, tif"]);
  });
  it("but what the names surely know divides beside the table, unless they only repeat it", () => {
    const rows = all(["WT", "KO"], ["c1", "c2"], ["1", "2", "3", "4"]), paths = rows.map(row => `${row.join("_")}.tif`), own = listed(paths, ["Clone"], (_, at) => [`clone ${rows[at][1]}`]);
    expect(new Set(own.cells).size).toBe(4);expect(linesOf(own)).toEqual([]);
    // Taken back with one press, it is told like any other difference.
    expect(own.said.divides.map(({text}) => text)).toEqual(["Clone", "WT・KO"]);
    const back = own.said.divides[1].take();expect(back.second).toBeNull();expect(saidOf(back, dividedBy(back)!, paths).lines.map(({text}) => text)).toEqual(["WT・KO"]);
    // One name that contradicts the table is a slip of one of them.
    const slip = paths.map((path, at) => at ? path : path.replace("WT", "KO").replace("1.tif", "9.tif"));
    expect(listed(slip, ["Genotype"], (_, at) => [rows[at][0]]).after.second).toBeNull();
  });
  it("and n is counted from the numbers of samples, anew in every group, and never from the pictures", () => {
    const rows = all(["Sham", "Px"], ["1", "2", "3"], ["a", "b"]), paths = rows.map((_, at) => `scan_${number(at)}.tif`), own = listed(paths, ["Group", "Sample ID"], (_, at) => rows[at].slice(0, 2));
    expect(own.after.unit).toBe("animal");expect(new Set(own.unit).size).toBe(6);
    const pictures = listed(paths, ["Group", "Sample ID"], (_, at) => [rows[at][0], `S-${number(at)}`]);
    expect(pictures.unit.every(unit => unit === null)).toBe(true);expect(pictures.said.lines).toEqual([]);
    // The names call them so, where the table does not count them.
    const named = rows.map(([group, mouse, at]) => `${group}_mouse10${mouse}${group === "Px" ? 7 : 8}_${at}.tif`), mice = listed(named, ["Group"], (_, at) => [rows[at][0]]);
    expect(new Set(mice.unit).size).toBe(6);expect(mice.said.origin).toMatch(/^名前の/);
  });
  it("and every difference is one press from being a group, and one from being what n counts", () => {
    const rows = all(["A", "B"], ["low", "high"], ["d1", "d2", "d3"], ["1", "2"]), paths = rows.map(row => `${row.slice(2).join("_")}_${row[1]}_${row[0]}.tif`), own = listed(paths, ["Group", "Buffer"], (_, at) => rows[at].slice(0, 2));
    expect(linesOf(own)).toEqual(expect.arrayContaining(["low・high", "d1・d2・d3"]));
    for (const {text, take, count} of own.said.lines) {
      const divided = take!(), counted = count!.take(), size = text.split("・").length;
      expect(new Set(cellsOf(divided, paths)).size).toBe(2 * size);expect(counted.unit).toBe(count!.as);expect(new Set(paths.map(path => counted.fields![path].unit_id)).size).toBe(count!.as === "run" ? size : 2 * size);
      expect(saidOf(divided, dividedBy(divided)!, paths).lines.map(({text: own}) => own)).not.toContain(text);
    }
  });
});
