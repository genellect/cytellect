/**
 * Reads the researcher's own table: which row speaks of which image (table-key.ts), what every column is, and the groups, the
 * further difference and the runs or animals that follow.
 *
 * What is certain is used. A column that could be taken in several ways is left out and said, with the images that it tells apart:
 * a wrong division is seen by nobody, a missing one by everybody.
 */
import {counting, crossed, follows, holders, joint, numbered, varies} from "../workspace/experiment-columns";
import {wordKind} from "../workspace/channel-words";
import {controlOf, oppositeOf} from "../workspace/experiment-reading";
import type {Cells} from "./cells";
import {dayIn, findImages, Images, type Found, type NamedImage} from "./table-key";
import {listOfPlates} from "./table-plate";
import {isCount, isEmpty, isHowMany, isImage, isIndependent, isName, isPictureDay, meaningOf, needsHeader, withHeader, type Meaning} from "./table-words";

/** What a column is taken for. */
export type Use = "image" | "group" | "second" | "run" | "animal" | "none";
export interface TableColumn {
  /** The words above the column; empty where the table has none. */
  header: string; meaning: Meaning | null;
  /** Its cells found the images. Such a column can be the animal or the group as well. */
  key: boolean;
}
export interface Table {
  columns: TableColumn[];
  /** The rows that speak of images, with every merged cell filled. */
  rows: string[][];
  /** The rows that speak of every image that was found. */
  found: ReadonlyMap<string, readonly number[]>;
  by: Found["by"];
  /** What the columns most certainly are. */
  uses: Use[];
  /** Columns that say what was done and say several things of one image (four animals on one slide), where no other column says it:
   * then nothing is divided, and nothing is counted. */
  split: number[];
  /** Rows that name an image which is not there. */
  without: number;
  /** The same table read from another place in the names: nobody but the researcher knows which number is meant. */
  other: Found | null;
  images: Images;
}

/* ---- The table as a list ---- */

const text = (cell: string) => /^\d*\.?\d*$/.test(cell) ? cell.replace(/^(\d+)\.0+$/, "$1") : cell.normalize("NFKC").toLowerCase().replace(/(?<=[\p{L}\p{N}])[\s_.-]+(?=\p{L})|(?<=\p{L})[\s_.-]+(?=\p{N})/gu, "").replace(/^(\d+)\.0+$/, "$1").trim();
const ids = (cells: readonly string[]) => numbered(cells.map(cell => isEmpty(cell) ? null : text(cell)));
/** The form of a cell: digits and letters without their number and kind (`20230407_1` is 9_9). */
const form = (cell: string) => cell.normalize("NFKC").replace(/\p{L}+/gu, "a").replace(/\d+(?:[.,]\d+)?/g, "9");

/** Empty cells below a merged one get its text. Where the clipboard does not say which cells were merged, a column is taken for
 * one with merged cells when its first cell is given, and no text comes again right behind the empty cells below it: a treatment
 * that only some rows have (ActD, –, ActD, –) stays as it is. */
function filled(rows: string[][], merged: Cells["merged"], from: number): string[][] {
  const own = rows.map(row => [...row]);
  if (merged) {
    for (const {row, column, rows: down, columns: across} of merged) for (let r = 0; r < down; r++) for (let c = 0; c < across; c++) if (own[row + r]?.[column + c] === "") own[row + r][column + c] = rows[row][column];
    return own;
  }
  const lines = own.map((_, index) => index).filter(index => index >= from && own[index].some(Boolean)), width = own[0]?.length ?? 0;
  let outer: number[] | null = null;
  for (let column = 0; column < width; column++) {
    const cells = lines.map(line => own[line][column]), starts = cells.flatMap((cell, at) => cell ? [at] : []);
    if (!starts.length || starts[0] || starts.length === cells.length || starts.length > 0.7 * cells.length) continue;
    // Every text stands above empty cells of its own; one that comes again does so in another block of the column before it.
    const again = starts.slice(1).some((at, index) => text(cells[at]) === text(cells[starts[index]]) && !outer?.some(line => line > starts[index] && line <= at)), alone = starts.filter((at, index) => (starts[index + 1] ?? cells.length) - at < 2).length;
    if (again || alone > 0.34 * starts.length) continue;
    cells.forEach((cell, at) => {if (!cell) own[lines[at]][column] = own[lines[at - 1]][column];});
    outer = starts;
  }
  return own;
}

/** The row with the words above the columns: cells that say what a column is, and that do not come again below. */
function headerOf(rows: ReadonlyArray<readonly string[]>): number {
  /** Whether a row above reads like the rows of the table: then what stands below it is one of them, whatever its words are (m3, KO). */
  const listed = (at: number, given: ReadonlyArray<{cell: string; column: number}>) => rows.slice(0, at).some(row => given.filter(({cell, column}) => row[column] && (/9/.test(form(cell)) && form(row[column]) === form(cell) || rows.slice(at).some(below => below[column] && text(below[column]) === text(row[column])))).length > 0.5 * given.length);
  const width = Math.max(...rows.slice(0, 200).map(row => row.filter(Boolean).length));
  let best = -1, score = 0;
  for (let at = 0; at < Math.min(rows.length - 1, 25); at++) {
    const given = rows[at].flatMap((cell, column) => cell ? [{cell, column}] : []);
    if (given.length < 2 || given.length < 0.4 * width || listed(at, given)) continue;
    let points = 0;
    for (const {cell, column} of given) {
      const below = rows.slice(at + 1, at + 200).map(row => row[column]).filter(Boolean), again = below.filter(other => text(other) === text(cell)).length;
      if (again > 0.1 * below.length || /^[\d.,%-]+$/.test(cell)) {points -= 1;continue;}
      const another = below.length > 0 && below.filter(other => form(other) === form(cell)).length < 0.2 * below.length;
      points += (meaningOf(cell) ? 1 : 0) + (another ? 0.6 : 0);
    }
    const own = points / given.length;
    if (own > score + 0.15) {best = at;score = own;}
    // What stands below the first good one are rows of the table.
    if (score > 0.5 && at > best) break;
  }
  return score > 0.45 ? best : -1;
}

/* ---- What the columns are ---- */

/** What the images have in one column: a number for every image (0 where it is empty), and whether the rows of one image differ. */
interface Said {ids: number[]; texts: string[]; torn: number; distinct: number; empty: number; numeric: boolean; measured: boolean}
function saidIn(rows: ReadonlyArray<readonly string[]>, column: number, found: ReadonlyArray<readonly number[]>): Said {
  const cells = rows.map(row => row[column]), own = ids(cells);
  let torn = 0;
  const at = found.map(held => {const given = held.filter(row => own[row]), [first] = given;if (first === undefined) return -1;if (given.some(row => own[row] !== own[first])) {torn++;return -2;}return first;});
  const values = at.map(row => row < 0 ? 0 : own[row]), known = new Set(values.filter(Boolean)), texts = at.map(row => row < 0 ? "" : cells[row]), given = texts.filter(Boolean), lines = new Set(at.filter(row => row >= 0 && own[row])).size;
  const numeric = given.filter(cell => /^[<>~\u2264\u2265]?\s*-?\d[\d.,]*(?:e[-+]?\d+)?\s*%?$/i.test(cell)).length > 0.8 * given.length;
  return {ids: values, texts, torn, distinct: known.size, empty: at.filter(row => row === -1).length, numeric,
    measured: numeric && known.size > 8 && known.size > (given.some(cell => /[.,]\d/.test(cell)) ? 0.25 : 0.4) * lines};
}

/** How well a column reads as the name of a group: its words, not a code, a number or a whole sentence. The least is the best. */
function plainness(column: number, said: readonly Said[], headers: readonly TableColumn[]): number {
  const {texts, numeric, empty} = said[column], given = [...new Set(texts.filter(Boolean))], {header, meaning} = headers[column], long = given.reduce((sum, cell) => sum + cell.length, 0) / Math.max(1, given.length);
  return (numeric ? 4 : 0) + (long > 40 ? 3 : 0) + (empty ? 2 : 0) + (given.filter(cell => /^[A-Z]{2,}[:_]|\d{4,}/.test(cell)).length > given.length / 2 ? 2 : 0)
    + (/(?:^|[^a-z])(?:ids?|no|number|identifier)[^a-z]*$/i.test(header) ? 1.5 : 0) + (meaning !== "group" ? 1 : /group|condition|treat|\u7fa4|\u6761\u4ef6/i.test(header) ? 0 : 0.5);
}
const isAmount = (column: number, said: readonly Said[], headers: readonly TableColumn[]) => said[column].numeric || headers[column].meaning === "dose" || headers[column].meaning === "time";
/** The columns that together tell all conditions apart: those first from which the most others follow (`Treatment` before the dose of
 * every single drug). A dose or a time says nothing without the drug that it belongs to. */
function telling(columns: readonly number[], said: readonly Said[], headers: readonly TableColumn[], size: number): number[] {
  const all = joint(size, ...columns.map(column => said[column].ids)), plain = new Map(columns.map(column => [column, plainness(column, said, headers)]));
  let chosen: number[] = [], known = joint(size);
  while (!follows(all, known)) {
    const open = columns.filter(column => !follows(said[column].ids, known)), told = open.map(column => {const own = joint(size, known, said[column].ids);return {column, count: open.filter(other => follows(said[other].ids, own)).length};});
    const [{column}] = told.sort((a, b) => b.count - a.count || plain.get(a.column)! - plain.get(b.column)! || said[a.column].distinct - said[b.column].distinct || a.column - b.column);
    chosen.push(column);known = joint(size, known, said[column].ids);
  }
  for (const column of [...chosen]) {const others = chosen.filter(other => other !== column);if (others.length && follows(said[column].ids, joint(size, ...others.map(other => said[other].ids)))) chosen = others;}
  for (const amount of chosen.filter(column => isAmount(column, said, headers))) {
    const [words] = columns.filter(column => !chosen.includes(column) && !isAmount(column, said, headers) && follows(said[column].ids, said[amount].ids)).sort((a, b) => said[b].distinct - said[a].distinct || plain.get(a)! - plain.get(b)!);
    if (words !== undefined && !chosen.some(column => column !== amount && follows(said[words].ids, said[column].ids))) chosen.push(words);
  }
  return chosen.sort((a, b) => a - b);
}
/** Whether two differences are two: every value of each comes with at least two of the other. A dose that the control does not have
 * belongs to its drug. */
function apart(a: readonly number[], b: readonly number[]): boolean {
  const whole = (x: readonly number[], y: readonly number[]) => [...holders(x)].every(([value, fields]) => value > 0 && new Set(fields.map(field => y[field])).size > 1);
  return whole(a, b) && whole(b, a);
}

/** Words of one factor: how likely it is the one that is compared. A treatment with its control comes first, then a genotype
 * with a wild type, words, doses; times last. */
const BORN = /^(?:wt|wildtype|wild type|ko|knockout|het|hets|hom|homo|mut|mutant|tg|transgenic|null|\+\/\+|-\/-|\+\/-|\u91ce\u751f\u578b)\b/i;
function rankOf(columns: readonly number[], said: readonly Said[], headers: readonly TableColumn[]): number {
  const values = [...new Set(columns.flatMap(column => said[column].texts.filter(Boolean)))], control = controlOf(values), kinds = new Set(columns.map(column => headers[column].meaning));
  if (kinds.size === 1 && kinds.has("time")) return 5;
  if (values.some(value => BORN.test(value)) || columns.some(column => /genotype|strain|line|cell ?type|\u907a\u4f1d\u5b50\u578b|\u7cfb\u7d71|\u682a/i.test(headers[column].header))) return 1;
  return control !== null ? 0 : kinds.has("group") ? 2 : kinds.has("dose") ? 3 : 4;
}

/** Whether the cells only count, in one form: 01-01, 01-02, 02-01. A549 and H1299 do not. */
function running(texts: readonly string[]): boolean {
  const given = [...new Set(texts.filter(Boolean))], [first] = given.map(form), numbers = given.map(cell => (cell.normalize("NFKC").match(/\d+/g) ?? []).map(Number));
  return given.length > 1 && given.every(cell => form(cell) === first) && numbers[0].length > 0 && numbers[0].every((_, at) => counting(numbers.map(own => own[at])));
}
/** Numbers under a word that names no groups by numbers: they were counted, or they number the cells that were measured. */
const onlyCounts = ({header, meaning}: TableColumn, {numeric, texts}: Said) => meaning === "group" && !NUMBERED.test(header) && (numeric || /^\W*cells?\W*$/i.test(header) && running(texts));
/** As many groups and levels as an experiment can have (experiment design 2.0.0, docs/methods.md). */
const GROUPS = 100, LEVELS = 50;
const NUMBERED = /group|condition|treat|genotype|strain|line|clone|cohort|arm|class|stage|type|generation|\u7fa4|\u6761\u4ef6|\u51e6/i;
/** As many places in the body as are shown side by side; more are those of single patients. */
const PLACES = 6;
/** One image in twenty, or a single one, may have rows that contradict each other: it is told, and the column is used all the same. */
const few = (torn: number, size: number) => torn <= Math.max(0.05 * size, size > 5 ? 1 : 0);
const splitIn = (headers: readonly TableColumn[], said: readonly Said[], size: number) => said.flatMap(({torn}, column) => !few(torn, size) && ["group", "time", "dose"].includes(headers[column].meaning ?? "") ? [column] : []);
interface Beside {by: Found["by"]; /** Every value of the key has several images. */ covers: boolean; /** For every image its plate; null where the names hold no wells. */ plates: readonly number[] | null}
/** What every column is, as far as that is certain. */
function usesOf(headers: readonly TableColumn[], said: readonly Said[], size: number, {by, covers, plates}: Beside): Use[] {
  const uses: Use[] = headers.map(({key}) => key ? "image" : "none"), columns = headers.map((_, column) => column), dated = (column: number) => said[column].texts.some(cell => cell && dayIn(cell) !== null);
  // A column says something when the rows of one image agree in it and the images differ.
  const speaks = (column: number) => {const own = said[column];return few(own.torn, size) && own.distinct + (own.empty ? 1 : 0) > 1 && own.distinct > 0;};
  const unique = (column: number) => size > 4 && said[column].distinct > 0.9 * size;
  const named = (...meanings: Meaning[]) => columns.filter(column => speaks(column) && meanings.includes(headers[column].meaning!));
  const words = (column: number) => !said[column].numeric && !unique(column) && said[column].distinct <= Math.max(12, size / 3) && !said[column].texts.some(cell => cell.length > 120);
  const idsOf = (factor: readonly number[]) => joint(size, ...factor.map(column => said[column].ids)), one = (factor: readonly number[]) => factor.length === 1 ? said[factor[0]].ids : idsOf(factor);
  // Names of dyes among the cells: what the picture shows, not what was done to the cells. One alone (`dapi` among the doses) is a
  // control, unless the column changes with those that name the stains.
  const stains = joint(size, ...columns.filter(column => headers[column].meaning === "stain" && speaks(column)).map(column => said[column].ids));
  const stained = (column: number) => {
    const given = [...new Set(said[column].texts.filter(Boolean))], dyes = given.filter(cell => wordKind(cell) === "dye" || wordKind(cell) === "light").length;
    return dyes > 0.3 * given.length || dyes > 0 && follows(said[column].ids, joint(size, stains, ...named("group").filter(other => other !== column).map(other => said[other].ids)));
  };

  // Numbers are the names of groups only under a word that says so (`Group` 1, `Clone` 7); below `infiltrating cells` they were counted.
  // The cells that were measured, 01-01 to 12-04, are none either.
  const numbered = (column: number) => onlyCounts(headers[column], said[column]);
  let conditions = named("group", "time", "dose").filter(column => !unique(column) && !said[column].measured && !stained(column) && !numbered(column));
  // Without a header that says it: a column of words, and only then one that names a place or a trait.
  if (!conditions.length) conditions = columns.filter(column => speaks(column) && !headers[column].key && words(column) && !stained(column) && [null, "sample"].includes(headers[column].meaning) && !dated(column));
  if (!conditions.length) conditions = named("region", "trait").filter(words).slice(0, 1);
  // A number alone, in a table that has nothing else (No., group 1 to 3).
  if (!conditions.length) {const left = columns.filter(column => speaks(column) && !headers[column].key && headers[column].meaning === null && !unique(column) && !said[column].measured);if (left.length === 1) conditions = left;}
  // A number that begins anew in every experiment (group 1 has PBS in one and an infection in the next) is no group where words say it.
  const plain = joint(size, ...conditions.filter(column => !said[column].numeric).map(column => said[column].ids));
  conditions = conditions.filter(column => !(said[column].numeric && varies(plain) && !follows(plain, said[column].ids) && columns.some(other => !conditions.includes(other) && speaks(other) && !unique(other) && !follows(plain, said[other].ids) && follows(plain, joint(size, said[other].ids, said[column].ids)))));
  // Columns that belong together are one difference; those that stay apart are two or more.
  let factors: number[][] = [];
  for (; conditions.length; conditions = conditions.toSorted((a, b) => said[a].distinct - said[b].distinct).slice(0, -1)) {
    factors = telling(conditions, said, headers, size).map(column => [column]);
    for (let again = true; again;) {
      again = false;
      for (let a = 0; a < factors.length && !again; a++) for (let b = a + 1; b < factors.length && !again; b++) {
        const [x, y] = [factors[a], factors[b]];
        if (!apart(one(x), one(y))) {factors = [...factors.filter(own => own !== x && own !== y), [...x, ...y].sort((p, q) => p - q)];again = true;}
      }
    }
    factors = factors.map(factor => ({factor, rank: rankOf(factor, said, headers)})).sort((a, b) => a.rank - b.rank || a.factor[0] - b.factor[0]).map(({factor}) => factor);
    // More of them than an experiment can have are none: without the column that has the most.
    if (new Set(one(factors[0])).size <= GROUPS && new Set(idsOf(factors.slice(1).flat())).size <= LEVELS) break;
    factors = [];
  }
  // A few places in the body that several groups have are never put together. The two sides are.
  if (factors.length) for (const column of named("region").filter(own => words(own) && !stained(own) && !factors.flat().includes(own) && said[own].distinct <= PLACES)) {
    if (!oppositeOf([...new Set(said[column].texts.filter(Boolean))]) && crossed(said[column].ids, one(factors[0])) && new Set(idsOf([...factors.slice(1).flat(), column])).size <= LEVELS && !follows(said[column].ids, idsOf(factors.flat()))) factors.push([column]);
  }
  const [first, ...others] = factors;
  if (!first && splitIn(headers, said, size).length) return uses;
  for (const column of first ?? []) uses[column] = "group";
  for (const column of others.flat()) uses[column] = "second";

  // What n counts: animals before runs. A run is what an experiment is called, before a replicate and a day.
  const free = (column: number) => uses[column] === "none" || uses[column] === "image";
  const single = (column: number) => {const given = [...new Set(said[column].texts.filter(Boolean))];return given.filter(isName).length > 0.5 * given.length && !(said[column].numeric && isHowMany(headers[column].header));};
  const [animal] = named("animal").filter(column => free(column) && single(column) && !said[column].texts.some(cell => cell.length > 60)).sort((a, b) => said[b].distinct - said[a].distinct);
  if (animal !== undefined) {uses[animal] = "animal";return uses;}
  const counted = (column: number) => {const given = [...new Set(said[column].texts.filter(Boolean))];return given.filter(isCount).length > 0.8 * given.length;};
  const runs = named("run").filter(column => free(column) && !unique(column) && counted(column) && !isPictureDay(headers[column].header)), group = first ? one(first) : joint(size);
  // A day on which several groups were done is a run. Where most days have one group only, nobody knows what they are.
  const several = (column: number) => {const days = [...holders(said[column].ids)].filter(([value]) => value > 0);return days.filter(([, images]) => new Set(images.map(image => group[image])).size > 1).length >= 0.5 * days.length;};
  // On a plate a replicate is mostly another well: it is a run only where every plate has its own.
  const replicate = (column: number) => plates === null || new Set(plates).size > 1 && follows(said[column].ids, plates);
  // Samples that lie beside a batch or a day are what n would count, and nobody knows whether they do.
  const samples = named("sample").some(column => !unique(column) && follows(group, said[column].ids) && !follows(said[column].ids, group)), loose = (column: number) => dated(column) || /batch|\u30d0\u30c3\u30c1/i.test(headers[column].header);
  // Several samples of one genotype in one experiment (embryos on one day of staining): n may count either, and nobody knows which.
  // Dishes that are numbered anew in every group say nothing about it.
  const finer = (run: number) => named("sample").some(column => {
    const cells = [...holders(joint(size, group, said[run].ids)).values()];
    return !unique(column) && (first ?? []).some(own => follows(said[own].ids, said[column].ids)) && cells.filter(images => new Set(images.map(image => said[column].ids[image])).size > 1).length >= 0.25 * cells.length;
  });
  const [run] = [...runs.filter(column => isIndependent(headers[column].header) && !loose(column)), ...runs.filter(column => !isIndependent(headers[column].header) && !loose(column) && replicate(column)), ...samples ? [] : runs.filter(column => loose(column) && several(column))];
  if (run !== undefined) {if (!finer(run)) uses[run] = "run";return uses;}
  // The number of an animal stands in the names, and each has several images.
  const keys = columns.filter(column => headers[column].key), [key] = keys;
  if (keys.length === 1 && covers && by !== "well" && by !== "day" && uses[key] === "image" && !["below", "note", "stain", "value"].includes(headers[key].meaning ?? "") && !isImage(headers[key].header)) uses[key] = "animal";
  return uses;
}

/* ---- The reading ---- */

interface List {headers: string[]; meanings: Array<Meaning | null>; rows: string[][]; best: Found; other: Found | null}
/** A table as rows that speak of images each. */
function listOf(cells: string[][], merged: Cells["merged"], images: Images, start = headerOf(cells)): List | null {
  const whole = filled(cells, merged, start + 1), body = whole.slice(start + 1).filter(row => row.some(Boolean));
  /** The words above a column; where the row of the header leaves one empty, those of the row above it. */
  const headers = whole[0].map((_, column) => start < 0 ? "" : whole[start][column] || (start > 0 ? whole[start - 1][column] : "")), meanings = headers.map(header => header ? meaningOf(header) : null);
  const [best, other = null] = found(meanings, body, images);
  return best ? {headers, meanings, rows: body, best, other} : null;
}
/** The images that rows find, by the column that the researcher says where there is one. */
function found(meanings: ReadonlyArray<Meaning | null>, rows: string[][], images: Images, only?: number): Found[] {
  const told = new Map(meanings.flatMap((meaning, column) => {
    if (["note", "stain", "value", "below"].includes(meaning ?? "")) return [];
    const own = ids(rows.map(row => row[column])), distinct = new Set(own).size;
    return distinct > 1 && (meaning !== null || distinct < 0.6 * rows.length) ? [[column, own] as const] : [];
  }));
  return rows.length ? findImages(rows, images, told, only, new Set(meanings.flatMap((meaning, column) => meaning === "value" ? [column] : []))) : [];
}
/** Whether a reading tells images apart. One that finds all of them by one and the same row says nothing: an `m` in the column of the sex
 * stands in m1, m2, m3. */
const tells = ({rows}: Found, images: number) => new Set([...rows.values()].map(([row]) => row)).size >= Math.min(2, images);
/** A table with a column for every group, whose cells are the images or the animals, as a list: the cell, the words above it, and those
 * at the side of its row. Null where the words above are no groups: two names of one image, by its colours. */
function ofColumns(cells: string[][], merged: Cells["merged"]): string[][] | null {
  const start = headerOf(cells), whole = filled(cells, merged, start + 1), top = Math.max(0, start), above = whole[top], titles = above.filter(Boolean), kinds = titles.map(meaningOf);
  if (whole.length < 2 || titles.length < 2 || above.length > 40 || kinds.some(kind => ["stain", "note", "value", "below"].includes(kind ?? ""))) return null;
  // `Mouse 1`, `Mouse 2` above the columns are animals, and no groups.
  const word = ["animal", "run"].includes(kinds[0] ?? "") && kinds.every(kind => kind === kinds[0]) ? titles[0].replace(/[\d\s_.#-]+$/, "") : "", side = whole.slice(top + 1).some(row => row[0]) && !above[0];
  return [["", word, ...side ? [""] : []], ...whole.slice(top + 1).flatMap(row => row.flatMap((cell, column) => cell && above[column] && !(side && !column) ? [[cell, above[column], ...side ? [row[0]] : []]] : []))];
}

/** Whether all rows of a number stand together, in a table where it has several: case 1 with its core and its edge is one case. In a list
 * of the groups, the numbers that begin anew in each of them are far apart. */
function gathered(cells: readonly string[]): boolean {
  const rows = [...holders(ids(cells))].filter(([value, own]) => value > 0 && own.length > 1);
  return rows.length > 0 && rows.filter(([, own]) => own.at(-1)! - own[0] === own.length - 1).length >= 0.9 * rows.length;
}

/** Words for people, whose cells are often divided among all treatments, and words for what cells are treated with. */
const PEOPLE = /donor|patient|subject|participant|volunteer|\u30c9\u30ca\u30fc|\u60a3\u8005/i, GIVEN = /treat|drug|compound|stimul|inhibitor|cytokine|agonist|dose|conc|\u51e6|\u85ac|\u523a\u6fc0|\u963b\u5bb3|\u6fc3\u5ea6/i;
/** Whether the animals of a column have the same numbers for several values of another one, and are others all the same. */
function beginsAnew({rows, columns}: Table, said: readonly Said[], factor: number, unit: number): boolean {
  const {ids: values, texts} = said[factor], names = [...new Set(texts.filter(Boolean))], {meaning, header} = columns[factor], numbers = said[unit].texts.map(cell => /^\D{0,12}(\d{1,2})\D?$/.exec(cell.normalize("NFKC"))?.[1]);
  const held = [...holders(values)].filter(([value]) => value > 0).map(([, images]) => new Set(images.map(image => said[unit].ids[image]).filter(Boolean)));
  if (meaning === "time" || meaning === "region" || oppositeOf(names) || !held.some((own, at) => held.slice(at + 1).some(other => [...own].some(value => other.has(value))))) return false;
  // Nobody is born twice: the wild type and the knockout with one number are two animals.
  if (names.some(name => BORN.test(name))) return true;
  if (said[unit].texts.some((cell, image) => cell && numbers[image] === undefined) || PEOPLE.test(columns[unit].header) && GIVEN.test(header) || gathered(rows.map(row => row[unit]))) return false;
  const sets = [...holders(values)].filter(([value]) => value > 0).map(([, images]) => images.flatMap(image => numbers[image] === undefined ? [] : [Number(numbers[image])])).filter(own => own.length);
  return sets.filter(own => counting(own)).length >= 0.5 * sets.length;
}

/** Reads a table that was copied. Null when no two of its rows find an image each. */
export function readTable({rows, merged}: Cells, images: readonly NamedImage[]): Table | null {
  const known = new Images(images), plate = listOfPlates(rows, merged, known.wells), lists: List[] = [];
  const add = (list: List | null) => {if (list && tells(list.best, images.length)) lists.push(list);};
  const turned = (cells: string[][]) => cells[0].map((_, column) => cells.map(row => row[column])), side = merged?.map(({row, column, rows: down, columns: across}) => ({row: column, column: row, rows: across, columns: down})) ?? null, count = () => Math.max(0, ...lists.map(({best}) => best.rows.size));
  if (plate) add(listOf(plate, [], known, 0));
  // Drugs called A, B, C beside the values 1, 2, 3 look like the corner of a plate: it is one when nearly all images lie on it.
  if (count() < 0.9 * images.length) add(listOf(rows, merged, known));
  // It may lie on its side: the animals above, and what is said of them below.
  if (count() <= 0.4 * images.length && rows.length < 400) add(listOf(turned(rows), side, known));
  // Or every group has a column of its own. Read as a list, it lacks the images of all columns but one.
  if (count() < 0.9 * images.length) for (const own of [ofColumns(rows, merged), ...rows.length < 400 ? [ofColumns(turned(rows), side)] : []]) {
    // Every image stands in one column, and the images in several of them.
    const list = own && own.length > 2 ? listOf(own, [], known, 0) : null;
    if (list && list.best.rows.size > 1.2 * count() && list.best.columns.includes(0) && new Set([...list.best.rows.values()].flat().map(row => list.rows[row][1])).size > 1 && [...list.best.rows.values()].every(held => new Set(held.map(row => list.rows[row][1])).size === 1)) lists.unshift(list);
  }
  // The first that finds as many as any other, or nearly.
  const most = Math.max(0, ...lists.map(({best}) => best.rows.size)), own = lists.find(({best}) => best.rows.size >= 0.9 * most);
  return own ? tableOf(own, known, own.best, own.other) : null;
}
function tableOf({headers, meanings, rows}: Pick<List, "headers" | "meanings" | "rows">, images: Images, found: Found, other: Found | null): Table {
  const columns = headers.map((header, column): TableColumn => ({header, meaning: meanings[column], key: found.columns.includes(column)})), held = [...found.rows.values()], said = columns.map((_, column) => saidIn(rows, column, held));
  const spoken = new Set(held.flat()), covers = new Set(held.map(own => own.join(" "))).size < 0.75 * held.length, plates = images.wells?.sure ? numbered([...found.rows.keys()].map(id => images.wells!.plates.get(id) ?? null)) : null;
  const uses = usesOf(columns, said, held.length, {by: found.by, covers, plates});
  const table: Table = {columns, rows, found: found.rows, by: found.by, other, images, uses, split: uses.includes("group") ? [] : splitIn(columns, said, held.length),
    // Rows with a name or a number like those that were found.
    without: rows.filter((row, at) => !spoken.has(at) && found.columns.every(column => row[column] && !isEmpty(row[column]) && [...spoken].slice(0, 50).some(one => form(rows[one][column]) === form(row[column])))).length};
  told.set(table, said);
  return table;
}
/** What the images have in the columns of a table: the same for every use of the columns. */
const told = new WeakMap<Table, Said[]>();
const listed = ({columns, rows}: Table) => ({headers: columns.map(({header}) => header), meanings: columns.map(({meaning}) => meaning), rows});
/** The same table when the researcher says which column names the images; null when its cells find none. */
export function readBy(table: Table, column: number): Table | null {
  const own = listed(table), [best, other = null] = found(own.meanings, own.rows, table.images, column);
  return best && tells(best, table.images.all.length) ? tableOf(own, table.images, best, other) : null;
}
/** The same table with the number taken from the other place in the names. */
export const readOtherwise = (table: Table): Table => table.other ? tableOf(listed(table), table.images, table.other, {columns: table.columns.flatMap(({key}, column) => key ? [column] : []), by: table.by, rows: table.found}) : table;

/* ---- The images divided ---- */

export interface Placed {group: number | null; level: number | null; unit: string | null}
export interface Division {
  /** The names of the groups in the order of the table, and of the levels of the further difference. */
  groups: string[]; control: number | null; levels: string[];
  units: {kind: "run" | "animal"; labels: Map<string, string>} | null;
  places: Map<string, Placed>;
  /** Images whose rows say several things, so that nothing is said of them. */
  torn: string[];
  /** Columns that are not used and tell images apart that stand together. */
  unused: number[];
  /** Columns that say what was done or where, and say several things of single images: they can divide nothing. */
  several: number[];
}
/** A label of several columns: a drug with its dose. What says nothing alone gets the word above it. */
function labelOf(row: ReadonlyArray<readonly [cell: string, header: string]>): string {
  const place = ([, header]: readonly [string, string]) => {const meaning = header ? meaningOf(header) : null;return meaning === "time" ? 2 : meaning === "dose" ? 1 : 0;};
  const parts = row.filter(([cell]) => !isEmpty(cell)).sort((a, b) => place(a) - place(b)).map(([cell, header]) => needsHeader(cell) && header ? withHeader(cell, header) : cell);
  return parts.filter((part, at) => !parts.slice(0, at).some(before => text(before).includes(text(part)))).join(" ");
}
/** The images as the table divides them when its columns are what `uses` says. */
export function divide(table: Table, uses: readonly Use[] = table.uses): Division {
  const images = [...table.found.keys()], held = [...table.found.values()], size = images.length, said = told.get(table) ?? table.columns.map((_, column) => saidIn(table.rows, column, held));
  const of = (...own: Use[]) => uses.flatMap((use, column) => own.includes(use) ? [column] : []), torn = new Set<number>();
  /** Whether the rows of an image say several things in a column. */
  const differ = (column: number, image: number) => !said[column].ids[image] && held[image].some(row => !isEmpty(table.rows[row][column]));
  if (!of("group").length) images.forEach((_, image) => {if (table.split.some(column => differ(column, image))) torn.add(image);});
  /** The images by several columns: a name for each combination, null where none of them says anything. */
  const named = (columns: readonly number[]) => {
    const labelAt = (image: number) => labelOf(columns.map(column => [said[column].texts[image], table.columns[column].header]));
    const labels: string[] = [], keys = new Map<string, number>(), at = images.map((_, image) => {
      if (!columns.length) return null;
      if (columns.some(column => said[column].torn && differ(column, image))) {torn.add(image);return null;}
      const label = labelAt(image), key = columns.length > 1 ? text(label) : `${said[columns[0]].ids[image] || ""}`;
      if (!label || !key) return null;
      if (!keys.has(key)) {keys.set(key, labels.length);labels.push(label);}
      return keys.get(key)!;
    });
    // The writing that most images have.
    const most = labels.map((label, index) => {const count = new Map<string, number>();images.forEach((_, image) => {if (at[image] === index) {const own = labelAt(image);count.set(own, (count.get(own) ?? 0) + 1);}});return [...count].sort((a, b) => b[1] - a[1])[0]?.[0] ?? label;});
    return {labels: most, at};
  };
  const groups = named(of("group")), levels = named(of("second"));
  // Images for which a further difference is left empty stand together, and are not left out of the figure.
  if (levels.labels.length && levels.at.some((level, image) => level === null && groups.at[image] !== null && !torn.has(image))) {
    const [column] = of("second"), at = levels.labels.push(`${table.columns[column].header.trim() || `${column + 1} \u5217\u76ee`} \u306a\u3057`) - 1;
    levels.at.forEach((level, image) => {if (level === null && groups.at[image] !== null && !torn.has(image)) levels.at[image] = at;});
  }
  const [animal] = of("animal"), [run] = of("run"), unit = animal ?? run;
  const cells = joint(size, numbered(groups.at.map(own => own === null ? null : `${own}`)), numbered(levels.at.map(own => own === null ? null : `${own}`)));
  let units: Division["units"] = null;
  const own: Array<string | null> = images.map(() => null);
  if (unit !== undefined) {
    const {ids: values, texts, torn: several} = said[unit], header = table.columns[unit].header, labels = new Map<string, string>();
    // Animals that are numbered anew in every group are others: 1, 2, 3 among the wild types and 1, 2, 3 among the knockouts. An animal
    // of which several days or tissues were taken is one.
    const anew = animal === undefined ? [] : [...of("group"), ...of("second")].filter(column => beginsAnew(table, said, column, unit)), apart = joint(size, ...anew.map(column => said[column].ids));
    images.forEach((_, image) => {
      if (!values[image]) {if (several && held[image].length > 1) torn.add(image);return;}
      const key = anew.length ? `${apart[image]} ${values[image]}` : `${values[image]}`;
      own[image] = key;
      if (!labels.has(key)) labels.set(key, needsHeader(texts[image]) && header ? withHeader(texts[image], header) : texts[image]);
    });
    if (labels.size) units = {kind: animal !== undefined ? "animal" : "run", labels};
  }
  const together = joint(size, cells, numbered(own)), chosen = new Set(uses.flatMap((use, column) => use === "none" ? [] : [column])), places = [...holders(cells).values()];
  /** Every group that is large enough has every value: somebody chose them (raw and processed files, two magnifications). */
  const complete = ({ids: values, distinct}: Said) => {const large = places.filter(fields => fields.length >= 2 * distinct);return distinct <= PLACES && large.length > 0 && large.every(fields => new Set(fields.map(field => values[field]).filter(Boolean)).size === distinct);};
  /** Ages that were chosen, `child` and `adult`: each of them has several animals. */
  const chosenAge = (column: number) => / ages? |\u9f62/.test(` ${table.columns[column].header.toLowerCase().replace(/[^\p{L}]+/gu, " ").trim()} `) && !said[column].numeric && said[column].distinct <= PLACES && [...holders(said[column].ids)].every(([value, fields]) => !value || new Set(fields.map(field => own[field])).size > 1);
  // Whatever else tells images apart that are taken for the same is said: a mean of them would hide it. What differs only between the
  // animals of a group is no such thing where it is known (their sex, their day); a word that nobody knows may be what they were given.
  const unused = table.columns.flatMap(({header, meaning: told, key}, column) => {
    // Words are no measurement, whatever stands above them.
    const meaning = told === "value" && !said[column].numeric ? null : told;
    const {ids: values, texts, torn: rows, distinct, empty, numeric, measured} = said[column], within = (by: readonly number[]) => follows(values, by) ? [] : [column];
    if (chosen.has(column) || key || meaning === "value" || distinct < 2 || measured && meaning !== "stain" || !few(rows, size) || distinct > Math.max(12, size / 3) || !header && empty >= 0.5 * size || onlyCounts(table.columns[column], said[column]) || numeric && isHowMany(header) && !["group", "time", "dose"].includes(meaning ?? "")) return [];
    if (meaning === "note") return complete(said[column]) ? within(cells) : [];
    // A place in the dish or the tube that has a word (top, middle); fields and wells have numbers.
    if (meaning === "below") return distinct <= PLACES && texts.every(cell => !/\d/.test(cell) && (!cell || !isCount(cell))) ? within(cells) : [];
    if (meaning === "run") return units ? [] : within(cells);
    return meaning === null && numeric ? complete(said[column]) ? within(cells) : [] : within(meaning === "trait" && !chosenAge(column) || meaning === "animal" || meaning === "sample" ? together : cells);
  });
  const several = groups.labels.length ? table.columns.flatMap(({meaning}, column) => {
    const values = table.rows.map(row => row[column]).filter(cell => !isEmpty(cell));
    return !chosen.has(column) && said[column].torn > 0.5 * size && ["group", "time", "dose", "region"].includes(meaning ?? "") && !values.every(cell => /^[\d.,]+$/.test(cell)) && new Set(values.map(text)).size <= 12 ? [column] : [];
  }) : [];
  return {groups: groups.labels, control: controlOf(groups.labels), levels: levels.labels.length > 1 ? levels.labels : [], units, unused, several, torn: [...torn].map(image => images[image]),
    places: new Map(images.map((id, image) => [id, {group: groups.at[image], level: levels.labels.length > 1 ? levels.at[image] : null, unit: own[image]}]))};
}
