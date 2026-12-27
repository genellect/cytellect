import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";
import {planOf} from "../workspace/import-plan";
import {cellsOf as groupsOf, divided, dividedBy, knownBefore, saidOf} from "./by-table";
import type {Cells} from "./cells";
import {EMPTY, moveTo, type Experiment} from "./experiment";
import {fromReading} from "./from-reading";
import {readNames} from "./image-names";
import {readTable} from "./table";
import {takeAnswer, type Taken} from "./table-answer";
import {askedOf, type Asked} from "./table-asked";
import type {NamedImage} from "./table-key";

const imagesOf = (paths: readonly string[]): NamedImage[] => {const {fields = []} = planOf(paths), taken = new Set(fields.flatMap(({files}) => files.map(({path}) => path)));return [...fields.map(({files}) => files.map(({path}) => path)), ...paths.filter(path => !taken.has(path)).map(path => [path])].map(own => ({id: own[0], paths: own}));};
interface Set_ {images: NamedImage[]; now: Experiment; asked: Asked}
function pasted(cells: Cells, images: NamedImage[], by: (experiment: Experiment) => Experiment = own => own): Set_ {
  const reading = readNames(images), before = by(fromReading(reading, EMPTY)), now = divided(before, readTable(cells, images)!, knownBefore(before, reading));
  return {images, now, asked: askedOf({made: dividedBy(now)!, images, cells})};
}
const ANSWER = {image_by: ["c0"], condition: ["c1"], second: [] as string[], unit: {state: "not_in_table", counts: null as string | null, by: null as string | null, renewed_in: [] as string[]}, others: [] as string[], nothing: [] as string[]};
const take = ({now, asked}: Set_, answer: unknown): Taken => takeAnswer(now, dividedBy(now)!, asked, answer);
const taken = (set: Set_, answer: unknown) => {const own = take(set, answer);if (own.refused !== null) throw new Error(own.refused);return own;};
const refused = (set: Set_, answer: unknown) => take(set, answer).refused;
const token = ({asked}: Set_, header: string) => asked.context.columns.find(own => own.header === header)!.token;
const valueOf = ({asked}: Set_, header: string, text: string) => asked.context.columns.find(own => own.header === header)!.values.find(own => own.text === text)!.token;
const placeOf = ({asked}: Set_, text: string) => asked.context.places.find(({column, values}) => column === null && values.some(own => own.text === text))!.token;
const names = ({groups}: Experiment) => groups.map(({label}) => label).sort();
const unitsIn = ({fields}: Experiment) => new Set(Object.values(fields ?? {}).map(({unit_id}) => unit_id).filter(Boolean)).size;

/** 24 images whose names say a run and a time: two genotypes, two drugs, mice that are numbered anew in both cages, an area, who did it. */
const HEAD = ["file", "Genotype", "Rig", "Mouse", "Cage", "Area", "Operator", "Dose", "Slide"];
const ROWS = Array.from({length: 24}, (_, at) => [`img_${at + 1}`, at < 12 ? "WT" : "KO", at % 2 ? "NA" : "ActD", `${at % 3 + 1}`, `C${Math.floor(at / 6) % 2 + 1}`, (at * 7.31 + 0.51).toFixed(3), ["Hanako Sato", "J. Smith"][at % 2], ["0", "1", "10"][Math.floor(at / 2) % 3], `s${at + 1}`]);
const IMAGES = Array.from({length: 24}, (_, at): NamedImage => ({id: `i${at + 1}`, paths: [`rep${at % 4 + 1}/${["4h", "8h"][Math.floor(at / 4) % 2]}_img_${at + 1}.tif`]}));
const plain = Array.from({length: 24}, (_, at): NamedImage => ({id: `i${at + 1}`, paths: [`img_${at + 1}.tif`]}));
const mice = (by?: (experiment: Experiment) => Experiment, rows = ROWS, head = HEAD) => pasted({rows: [head, ...rows], merged: null}, IMAGES, by);

describe("an answer that the table bears out", () => {
  it("divides by the column that it names, and leaves n open where it says that the table has none", () => {
    const set = mice(), own = taken(set, {...ANSWER, condition: [token(set, "Rig")]});
    expect(names(own.experiment)).toEqual(["ActD", "NA"]);
    expect([own.n, unitsIn(own.experiment), own.experiment.units]).toEqual(["not_in_table", 0, []]);
    // What it is made of is known to the screen, and the rules' own reading is as it was.
    expect(dividedBy(own.experiment)!.uses[2]).toBe("group");
    expect(unitsIn(set.now)).toBeGreaterThan(0);
  });
  it("counts what it names, anew under the columns that it names, and leaves no unit of before", () => {
    const set = mice(), unit = {state: "given", counts: "animal", by: token(set, "Mouse"), renewed_in: [token(set, "Cage")]}, own = taken(set, {...ANSWER, unit});
    // Three mice in each of two cages, of two genotypes.
    expect([own.n, own.experiment.unit, unitsIn(own.experiment)]).toEqual(["given", "animal", 12]);
    const read = dividedBy(own.experiment)!;
    expect(read.told).toBe(dividedBy(set.now)!.told);
    expect(own.experiment.units!.some(({label}) => /rep/i.test(label))).toBe(false);
  });
  it("takes several columns for one condition, a further difference, and places in the names", () => {
    const set = mice(), both = taken(set, {...ANSWER, condition: [token(set, "Rig"), token(set, "Dose")]});
    expect(both.experiment.groups).toHaveLength(6);
    const line = mice(undefined, ROWS.map(own => own.with(4, "HeLa")));
    expect(names(taken(line, {...ANSWER, condition: [token(line, "Cage"), token(line, "Rig")]}).experiment)).toEqual(["ActD", "NA"]);
    const further = taken(set, {...ANSWER, second: [placeOf(set, "4h")]});
    expect([names(further.experiment), further.experiment.second!.levels.map(({label}) => label)]).toEqual([["KO", "WT"], ["4h", "8h"]]);
    const crossed = taken(set, {...ANSWER, second: [token(set, "Rig")]});
    expect(crossed.experiment.second!.levels.map(({label}) => label).sort()).toEqual(["ActD", "NA"]);
    const byName = taken(set, {...ANSWER, condition: [placeOf(set, "4h")]});
    expect(names(byName.experiment)).toEqual(["4h", "8h"]);
    expect(unitsIn(byName.experiment)).toBe(0);
  });
  it("makes the group in which nothing was done the control, where no name says which it is", () => {
    const set = mice(undefined, ROWS.map(own => own.with(2, own[2] === "NA" ? "xyz" : "abc"))), condition = [token(set, "Rig")], control = ({experiment}: {experiment: Experiment}) => experiment.groups.find(({id}) => id === experiment.control_group_id)?.label ?? null;
    expect(control(taken(set, {...ANSWER, condition}))).toBeNull();
    const own = taken(set, {...ANSWER, condition, nothing: [valueOf(set, "Rig", "xyz")]});
    expect(control(own)).toBe("xyz");expect(dividedBy(own.experiment)).not.toBeNull();
    // Both groups, a value of another column, or none that was sent: nobody is the control.
    for (const nothing of [[valueOf(set, "Rig", "xyz"), valueOf(set, "Rig", "abc")], [valueOf(set, "Genotype", "KO")], ["-", "c2v99", "c2"]]) expect(control(taken(set, {...ANSWER, condition, nothing}))).toBeNull();
    const named = mice();
    expect(control(taken(named, {...ANSWER, condition: [token(named, "Rig")], nothing: [valueOf(named, "Rig", "NA")]}))).toBe("NA");
    expect(control(taken(named, {...ANSWER, nothing: [valueOf(named, "Genotype", "KO")]}))).toBe("WT");
  });
  it("tells the other differences in its order", () => {
    const set = mice(), of = (others: string[]) => {const {experiment} = taken(set, {...ANSWER, others});return saidOf(experiment, dividedBy(experiment)!, IMAGES.map(({id}) => id)).mixed.map(({name}) => name);}, first = of([]);
    expect(first).toEqual(expect.arrayContaining(["Rig", "Dose"]));
    expect(of([token(set, "Dose"), token(set, "Rig")]).slice(0, 2)).toEqual(["Dose", "Rig"]);
    expect(of([token(set, "Rig"), token(set, "Dose")]).slice(0, 2)).toEqual(["Rig", "Dose"]);
    expect(of(["-", "c99", token(set, "Dose")])[0]).toBe("Dose");
    expect([...of([token(set, "Dose")])].sort()).toEqual([...first].sort());
  });
  it("takes one image of every group in a small experiment, and not in a large one", () => {
    const of = (count: number, each = 1) => {const images = Array.from({length: count}, (_, at): NamedImage => ({id: `i${at + 1}`, paths: [`img_${at + 1}.tif`]}));return pasted({rows: [["file", "Drug"], ...images.map((_, at) => [`img_${at + 1}`, `drug ${String.fromCharCode(97 + Math.floor(at / each))}`])], merged: null}, images);};
    for (const count of [4, 9, 12]) expect(taken(of(count), ANSWER).experiment.groups).toHaveLength(count);
    for (const count of [13, 24]) expect(refused(of(count), ANSWER)).toBe("groups");
    expect(refused(of(24, 2), ANSWER)).toBeNull();
    // The names of the images are no condition, however few they are.
    expect(refused(of(6), {...ANSWER, condition: ["c0"]})).toBe("groups");
  });
  it("does not refuse the right column because some of its cells are empty", () => {
    const set = mice(undefined, ROWS.map((own, at) => at % 5 ? own : own.with(1, ""))), {experiment} = taken(set, ANSWER);
    expect(names(experiment)).toEqual(["KO", "WT"]);
    expect(Object.values(experiment.fields!).filter(({group_id}) => !group_id)).toHaveLength(5);
  });
  it("finds the images by another column where it says so", () => {
    const rows = ROWS.map((own, at) => [...own, `img_${24 - at}`]), set = mice(undefined, rows, [...HEAD, "Mirror"]), key = dividedBy(set.now)!.table.columns.findIndex(own => own.key), other = key === 0 ? "Mirror" : "file";
    const own = taken(set, {...ANSWER, image_by: [token(set, other)]}), placeAt = (experiment: Experiment) => experiment.groups.find(({id}) => id === experiment.fields!.i1.group_id)!.label;
    expect(placeAt(own.experiment)).not.toBe(placeAt(taken(set, {...ANSWER, image_by: [`c${key}`]}).experiment));
  });
});

describe("a reading by names and rules is not mixed with the answer", () => {
  it("does not count the animals of the names where the answer names none", () => {
    // The names call the animals so (`mouse3`), and the rules count them.
    const images = Array.from({length: 24}, (_, at): NamedImage => ({id: `i${at + 1}`, paths: [`img_${at + 1}_mouse${at % 4 + 1}.tif`]})), set = pasted({rows: [["file", "Genotype", "Rig"], ...ROWS.map(([file, a, b]) => [file, a, b])], merged: null}, images);
    expect(unitsIn(set.now)).toBeGreaterThan(0);
    for (const state of ["unknown", "not_in_table"]) expect(unitsIn(taken(set, {...ANSWER, condition: ["c2"], unit: {...ANSWER.unit, state}}).experiment)).toBe(0);
    // Or words in the cells do.
    const inCells = pasted({merged: null, rows: [["file", "Genotype", "Rig", "Piece"], ...ROWS.map((own, at) => [own[0], own[1], own[2], `${["liver", "lung", "skin"][at % 3]} mouse${Math.floor(at / 3) % 4 + 1}`])]}, plain);
    expect(dividedBy(inCells.now)!.unit).not.toBeNull();
    expect(unitsIn(taken(inCells, {...ANSWER, condition: ["c2"]}).experiment)).toBe(0);
  });
  it("does not take a column that finds fewer images", () => {
    const set = mice(undefined, ROWS.map((own, at) => [...own, at < 10 ? `img_${24 - at}` : "x"]), [...HEAD, "Pair"]);
    expect(refused(set, {...ANSWER, image_by: [token(set, "Pair")]})).toBe("images");
  });
});

describe("a fault in what divides throws the whole answer away", () => {
  const set = mice(), of = (header: string) => token(set, header);
  it.each<[string, unknown, Taken["refused"]]>([
    ["no answer", null, "form"], ["a text", "c1", "form"], ["a field that is missing", {condition: ["c1"]}, "form"], ["a field that is no list", {...ANSWER, condition: "c1"}, "form"], ["a list of numbers", {...ANSWER, second: [1]}, "form"],
    ["a column that is not there", {...ANSWER, condition: ["c77"]}, "unknown"], ["one that is, and one that is not", {...ANSWER, condition: ["c1", "-"]}, "unknown"], ["a second one that is not there", {...ANSWER, second: ["n77"]}, "unknown"], ["a value for a column", {...ANSWER, condition: ["c1v0"]}, "unknown"], ["a name of a prototype", {...ANSWER, condition: ["constructor"]}, "unknown"],
    ["images by no column", {...ANSWER, image_by: []}, "images"], ["images by a column that is not there", {...ANSWER, image_by: ["c77"]}, "unknown"], ["images by the genotype", {...ANSWER, image_by: ["c1"]}, "images"], ["images by a place in the names", {...ANSWER, image_by: [placeOf(set, "4h")]}, "images"], ["images by two others", {...ANSWER, image_by: [of("Genotype"), of("Rig")]}, "images"],
    ["no condition", {...ANSWER, condition: []}, "groups"],
    ["the condition and the second are one", {...ANSWER, second: ["c1"]}, "conflict"], ["the condition is what n counts", {...ANSWER, unit: {state: "given", counts: "animal", by: "c1", renewed_in: []}}, "conflict"],
    ["a measured value for a condition", {...ANSWER, condition: [of("Area")]}, "kind"], ["a person for a condition", {...ANSWER, condition: [of("Operator")]}, "kind"], ["a measured value for the second", {...ANSWER, second: [of("Area")]}, "kind"],
    ["every image a group of its own", {...ANSWER, condition: [of("Slide")]}, "groups"], ["the name of the file for a condition", {...ANSWER, condition: ["c0"]}, "groups"], ["groups of one image by many columns", {...ANSWER, condition: [of("Genotype"), of("Rig"), of("Mouse"), of("Cage"), of("Dose")]}, "groups"],
  ])("%s", (_, answer, why) => {
    const before = JSON.stringify(set.now);
    expect(take(set, answer)).toEqual({refused: why});
    expect(JSON.stringify(set.now)).toBe(before);
  });
  it("one group, more than a hundred, and more than fifty further differences", () => {
    const one = mice(undefined, ROWS.map(own => own.with(1, "WT")));
    expect(refused(one, ANSWER)).toBe("groups");
    expect(refused(mice(), {...ANSWER, second: []})).toBeNull();
    const many = Array.from({length: 408}, (_, at): NamedImage => ({id: `i${at + 1}`, paths: [`img_${at + 1}.tif`]})), of_ = (groups: number, levels: number) => pasted({rows: [["file", "Genotype", "Drug", "Time"], ...many.map((_, at) => [`img_${at + 1}`, at % 2 ? "WT" : "KO", `d${at % groups}x`, `t${at % levels}y`])], merged: null}, many);
    expect(refused(of_(100, 2), {...ANSWER, condition: ["c2"]})).toBeNull();
    expect(refused(of_(102, 2), {...ANSWER, condition: ["c2"]})).toBe("groups");
    expect(refused(of_(2, 51), {...ANSWER, second: ["c3"]})).toBe("second");
    expect(refused(of_(2, 49), {...ANSWER, second: ["c3"]})).toBeNull();
    expect(refused(mice(undefined, ROWS.map(own => own.with(2, "x"))), {...ANSWER, second: ["c2"]})).toBe("second");
  });
  it("rows of one image that say two things, once or always", () => {
    const again = (count: number) => mice(undefined, [...ROWS, ...ROWS.slice(0, count).map(own => own.with(1, "HET"))]);
    for (const count of [1, 24]) expect(refused(again(count), ANSWER)).toBe("several");
    expect(refused(again(1), {...ANSWER, condition: ["c2"]})).toBeNull();
    expect(refused(again(1), {...ANSWER, condition: ["c2"], second: ["c1"]})).toBe("several");
  });
  it("names alone against groups that the researcher made", () => {
    const hand = mice(own => moveTo(own, ["i1", "i2", "i3"], "groups", "mine"));
    expect(refused(hand, {...ANSWER, condition: [placeOf(hand, "4h")]})).toBe("own");
    expect(refused(hand, ANSWER)).toBeNull();
  });
});

describe("a fault in what n counts leaves n open under the new groups", () => {
  const set = mice(), of = (header: string) => token(set, header), given = {state: "given", counts: "animal", by: of("Mouse"), renewed_in: [] as string[]};
  it.each<[string, unknown, string]>([
    ["not in the table", {...given, state: "not_in_table"}, "not_in_table"], ["unknown", {...given, state: "unknown"}, "unknown"],
    ["a column that is not there", {...given, by: "c77"}, "unusable"], ["a dash", {...given, by: "-"}, "unusable"], ["none", {...given, by: null}, "unusable"], ["nobody says what it is", {...given, counts: null}, "unusable"], ["something else", {...given, counts: "cell"}, "unusable"], ["another state", {...given, state: "yes"}, "unusable"],
    ["a column with a value of its own for every image", {...given, by: of("Slide")}, "unusable"], ["the names of the files", {...given, by: "c0"}, "unusable"], ["a measured value", {...given, by: of("Area")}, "unusable"],
    ["begins anew under a column that is not there", {...given, renewed_in: ["c77"]}, "unusable"], ["begins anew under itself", {...given, renewed_in: [of("Mouse")]}, "unusable"], ["no list", {...given, renewed_in: null}, "unusable"], ["no unit at all", undefined, "unusable"],
  ])("%s", (_, unit, n) => {
    const own = taken(set, {...ANSWER, condition: [of("Rig")], unit});
    expect([names(own.experiment), own.n, unitsIn(own.experiment), own.experiment.units]).toEqual([["ActD", "NA"], n, 0, []]);
    // And it stays open with the next press.
    const made = dividedBy(own.experiment)!, said = saidOf(own.experiment, made, IMAGES.map(({id}) => id));
    expect(unitsIn(said.divides[0].take())).toBe(0);
  });
  it("rows of one image that say two animals", () => {
    const two = mice(undefined, [...ROWS, ROWS[0].with(3, "9")]);
    expect(taken(two, {...ANSWER, unit: {...given, by: token(two, "Mouse")}})).toMatchObject({n: "unusable"});
  });
  it("people may be counted, by the numbers that stand for them", () => {
    expect(taken(set, {...ANSWER, unit: {...given, by: of("Operator")}})).toMatchObject({n: "given"});
  });
  it("a fault in the last two fields harms nothing", () => {
    for (const more of [{others: null, nothing: 3}, {others: ["-", "c1"], nothing: ["-"]}, {others: [{}], nothing: undefined}, {others: undefined, more: "text"}]) expect(names(taken(set, {...ANSWER, ...more}).experiment)).toEqual(["KO", "WT"]);
  });
});

describe("whatever is answered about the tables that laboratories have published", () => {
  const {studies} = JSON.parse(readFileSync(new URL("../../../../../fixtures/public/flow/tables.json", import.meta.url), "utf8")) as {studies: Array<{id: string; names: string[]; rows: string[][]}>};
  it.each(studies.map(study => [study.id, study] as const))("%s", (_, {names: paths, rows}) => {
    const set = pasted({rows, merged: null}, imagesOf(paths)), {context, sources} = set.asked, all = [...sources.keys(), "-", "c399"], key = context.columns.find(({finds}) => finds)!.token, ids = set.images.map(({id}) => id);
    // Numbers in a fixed order that looks like none.
    let seed = 7;const next = (below: number) => (seed = seed * 48271 % 2147483647) % below, some = (most: number) => Array.from({length: next(most + 1)}, () => all[next(all.length)]);
    for (let at = 0; at < 40; at++) {
      const answer = {image_by: at % 9 ? [key] : some(1), condition: at < sources.size ? [all[at]] : some(3), second: at % 2 ? some(2) : [], unit: {state: ["given", "not_in_table", "unknown"][at % 3], counts: at % 2 ? "animal" : "run", by: all[next(all.length)], renewed_in: some(2)}, others: some(9), nothing: some(3)};
      const own = take(set, answer);
      if (own.refused !== null) continue;
      const {experiment, n} = own, cells = groupsOf(experiment, [...dividedBy(experiment)!.table.found.keys()]);
      expect(experiment.groups.length).toBeGreaterThan(1);expect(experiment.groups.length).toBeLessThanOrEqual(100);expect(experiment.second?.levels.length ?? 2).toBeLessThanOrEqual(50);
      expect(new Set(cells.filter(Boolean)).size).toBeGreaterThan(1);
      if (n !== "given") expect(unitsIn(experiment)).toBe(0);
      expect(() => saidOf(experiment, dividedBy(experiment)!, ids)).not.toThrow();
    }
  });
});
