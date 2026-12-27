import {describe, expect, it} from "vitest";
import {divided, dividedAnew, dividedBy, knownBefore, withUse} from "./by-table";
import {EMPTY, type Experiment} from "./experiment";
import {fromReading} from "./from-reading";
import {readNames} from "./image-names";
import {readTable} from "./table";
import {takeAnswer} from "./table-answer";
import {askedOf} from "./table-asked";
import {alike, dividedLike, divisionOf} from "./table-division";
import {columnsSaid} from "./table-said";

/** 24 images whose names say a run and a time; two genotypes, two rigs, mice that are numbered anew in both genotypes. */
const IMAGES = Array.from({length: 24}, (_, at) => ({id: `i${at + 1}`, paths: [`rep${at % 4 + 1}/${["4h", "8h"][Math.floor(at / 4) % 2]}_img_${at + 1}.tif`]})), IDS = IMAGES.map(({id}) => id);
const ROWS = [["file", "Genotype", "Rig", "Mouse", "Second name"], ...IMAGES.map((_, at) => [`img_${at + 1}`, at < 12 ? "WT" : "KO", `rig ${at % 2 + 1}`, `${at % 3 + 1}`, `img_${24 - at}`])];
function paste(rows = ROWS) {
  const cells = {rows, merged: null}, reading = readNames(IMAGES), before = fromReading(reading, EMPTY), now = divided(before, readTable(cells, IMAGES)!, knownBefore(before, reading)), made = dividedBy(now)!;
  return {now, made, asked: askedOf({made, images: IMAGES, cells})};
}
const {now, made, asked} = paste(), place = asked.context.places.find(({column, values}) => column === null && values.some(({text}) => text === "4h"))!.token;
const answer = {image_by: ["c0"], condition: ["c1"], second: [], unit: {state: "given", counts: "animal", by: "c3", renewed_in: ["c1"]}, others: [], nothing: []};
const byModel = (more = {}) => {const own = takeAnswer(now, made, asked, {...answer, ...more});if (own.refused !== null) throw new Error(own.refused);return own.experiment;};
/** What the next analysis, or the next day, makes of what was kept. */
const again = (kept: Experiment) => {const division = divisionOf(dividedBy(kept)!, asked)!, next = paste();return {division, experiment: dividedLike(next.now, next.made, next.asked, JSON.parse(JSON.stringify(division)), "researcher")!};};

describe("what the columns were used for, as it is kept", () => {
  const cases: Array<[string, () => Experiment]> = [
    ["by the rules", () => now], ["another group", () => dividedAnew(now, made, {uses: withUse(made, 2, "group")})], ["no n", () => dividedAnew(now, made, {uses: withUse(made, 3, "none")})],
    ["a place in the names", () => dividedAnew(now, made, {also: [asked.all.get(place)!]})], ["runs by the names", () => dividedAnew(now, made, {uses: withUse(made, 3, "none"), unit: {from: asked.all.get(place)!, as: "run"}})],
    ["others under a column", () => dividedAnew(now, made, {apart: [{column: 2}]})], ["by a model", () => byModel()], ["by a model, without n", () => byModel({unit: {state: "unknown", counts: null, by: null, renewed_in: []}})],
    ["by a model, by the names alone", () => byModel({condition: [place]})], ["changed after a model", () => {const own = byModel();return dividedAnew(own, dividedBy(own)!, {uses: withUse(dividedBy(own)!, 2, "second")});}],
  ];
  it.each(cases)("divides the images in the same way again: %s", (_, make) => {
    const own = make(), {experiment} = again(own);
    expect(alike(experiment, own, IDS)).toBe(true);
    expect(experiment.groups.map(({label}) => label)).toEqual(own.groups.map(({label}) => label));expect(experiment.unit).toBe(own.unit);
    expect(dividedBy(experiment)!.by).toBe("researcher");
  });
  it("holds tokens and no word of the table", () => {
    const {division} = again(byModel());
    expect(division).toEqual({uses: ["image", "group", "none", "animal", "none"], also: [], unit: null, apart: [], open: true});
    expect(JSON.stringify(again(dividedAnew(now, made, {also: [asked.all.get(place)!]})).division)).not.toMatch(/4h|WT|rig/);
  });
  it("finds the images by the other column that the researcher chose", () => {
    const other = made.table.columns[0].key ? 4 : 0, uses = made.uses.map((use, at) => at === other ? "image" as const : use === "image" ? "none" as const : use), own = dividedLike(now, made, asked, {uses, also: [], unit: null, apart: [], open: false}, "researcher")!;
    expect(dividedBy(own)!.table.columns[other].key).toBe(true);expect(alike(own, now, IDS)).toBe(false);
  });
  it("is not used where it does not fit the table", () => {
    const {division} = again(now);
    for (const wrong of [{...division, uses: division.uses.slice(1)}, {...division, also: ["n99"]}, {...division, apart: ["c99"]}, {...division, unit: {by: "c99", counts: "run" as const}}]) expect(dividedLike(now, made, asked, wrong, "researcher")).toBeNull();
  });
});

describe("animals with the same numbers in several groups", () => {
  // Three mice, looked at with two drugs and at two times. Nobody is born with a drug.
  const set = paste([["file", "Drug", "Mouse"], ...IMAGES.map((_, at) => [`img_${at + 1}`, at < 12 ? "saline" : "ketamine", `${at % 3 + 1}`])]);
  const read = (more: object) => {const own = takeAnswer(set.now, set.made, set.asked, {image_by: ["c0"], condition: ["c1"], second: [], unit: {state: "given", counts: "animal", by: "c2", renewed_in: []}, others: [], nothing: [], ...more});if (own.refused !== null) throw new Error(own.refused);return new Set(IDS.map(id => own.experiment.fields![id].unit_id)).size;};
  const time = set.asked.context.places.find(({column, values}) => column === null && values.some(({text}) => text === "4h"))!.token, run = set.asked.context.places.find(({column, values}) => column === null && values.some(({text}) => /^(rep)?1$/.test(text)) && values.length === 4)!.token;
  it.each([
    ["by a column", {}, 3], ["by the names", {condition: [time]}, 3], ["by a column and the names", {second: [time]}, 3],
    ["counted in the names", {unit: {state: "given", counts: "animal", by: run, renewed_in: []}}, 4],
  ])("are the same ones unless the answer says otherwise: %s", (_, more, count) => expect(read(more)).toBe(count));
  it("are others where the answer says so", () => expect(read({unit: {state: "given", counts: "animal", by: "c2", renewed_in: ["c1"]}})).toBe(6));
});

describe("whether two divisions are one", () => {
  it("looks at what stands together, and not at names", () => {
    const named = {...now, groups: now.groups.map(own => ({...own, label: `${own.label}!`}))};
    expect(alike(now, named, IDS)).toBe(true);
    expect(alike(now, byModel({unit: {state: "unknown"}}), IDS)).toBe(false);
    expect(alike(now, {...now, fields: {...now.fields, i1: {...now.fields!.i1, group_id: null}}}, IDS)).toBe(false);
    expect(alike(now, {...now, fields: {...now.fields, i1: {...now.fields!.i1, group_id: now.fields!.i24.group_id}}}, IDS)).toBe(false);
  });
});

describe("the columns in one line", () => {
  const said = (own: Experiment) => columnsSaid(own, dividedBy(own)!, IDS);
  it("names the column and its groups, and how many are counted", () => {
    expect(said(byModel())).toBe("群：Genotype（WT、KO）、n：マウス（各群 3 匹）");
    expect(said(byModel({second: ["c2"]}))).toBe("群：Genotype（WT、KO）、もう 1 つの違い：Rig、n：マウス（各群 3 匹、計 6 匹）");
    // The table repeats the numbers in both rigs; only the answer knows that these are other mice.
    expect(said(byModel({second: ["c2"], unit: {...answer.unit, renewed_in: ["c1", "c2"]}}))).toContain("マウス（各群 3 匹）");
    expect(said(byModel({unit: {state: "not_in_table"}}))).toBe("群：Genotype（WT、KO）、n：分からない");
    expect(said(byModel({condition: [place], unit: {state: "unknown"}}))).toMatch(/^群：名前（4h、8h）、n：分からない$/);
  });
  it("counts groups that have no room", () => {
    const {now: many} = paste([["file", "Genotype"], ...IMAGES.map((_, at) => [`img_${at + 1}`, `g${"abcdef"[at % 6]}`])]);
    expect(said(many)).toContain("群：Genotype（ga、gb、gc ほか 3）");
  });
});
