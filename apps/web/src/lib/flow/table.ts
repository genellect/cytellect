/**
 * Reads the researcher's own table: which row speaks of which image (table-key.ts), what every column is, and the groups, the
 * further difference and the runs or animals that follow.
 *
 * What is certain is used. A column that could be taken in several ways divides nothing, and the difference is told (table-mixed.ts):
 * a wrong division is seen by nobody, a missing one by everybody.
 */
import {counting, crossed, follows, holders, joint, numbered, varies} from "../workspace/experiment-columns";
import {wordKind} from "../workspace/channel-words";
import {controlOf, oppositeOf} from "../workspace/experiment-reading";
import type {Cells} from "./cells";
import {belowTitles, expanded, form, oneByOne, sideBySide, withoutKey} from "./table-forms";
import {dayIn, findImages, Images, type Found, type NamedImage} from "./table-key";
import {listOfPlates} from "./table-plate";
import {areConditions, areTechniques, BORN, isCount, isEmpty, isGrade, isHome, isHowMany, isImage, isIndependent, isLiving, isMinus, isName, isPerson, isPictureDay, isSample, meaningOf, needsHeader, withHeader, type Meaning} from "./table-words";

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

/** Empty cells below a merged one get its text. Where the clipboard does not say which cells were merged, a column is taken for
 * one with merged cells when its first cell is given, and no text comes again right behind the empty cells below it: a treatment
 * that only some rows have (ActD, –, ActD, –) stays as it is. */
function filled(rows: string[][], merged: Cells["merged"], from: number): string[][] {
  if (merged) return expanded(rows, merged);
  const own = rows.map(row => [...row]), lines = own.map((_, index) => index).filter(index => index >= from && own[index].some(Boolean)), width = own[0]?.length ?? 0;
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
  const below = (at: number, column: number) => rows.slice(at + 1, at + 200).map(row => row[column]).filter(Boolean);
  /** How many cells of a line are written like most of those below them, with a number (`img_1` above `img_2`). */
  const likeRows = (at: number, given: ReadonlyArray<{cell: string; column: number}>) => given.filter(({cell, column}) => {const own = form(cell), others = below(at, column);return /\p{L}/u.test(cell) && /9/.test(own) && others.length > 1 && others.filter(other => form(other) === own).length > 0.6 * others.length;}).length;
  const cellsOf = (at: number) => rows[at].flatMap((cell, column) => cell ? [{cell, column}] : []);
  /** Whether a line is one of the rows: it has a number like theirs, or a text that comes again below it. */
  const isRow = (at: number) => {const given = cellsOf(at);return likeRows(at, given) > 0 || given.length > 1 && given.some(({cell, column}) => below(at, column).some(other => text(other) === text(cell)));};
  const known = (at: number) => cellsOf(at).filter(({cell}) => meaningOf(cell)).length;
  const width = Math.max(...rows.slice(0, 200).map(row => row.filter(Boolean).length));
  let best = -1, score = 0;
  for (let at = 0; at < Math.min(rows.length - 1, 25); at++) {
    const given = rows[at].flatMap((cell, column) => cell ? [{cell, column}] : []);
    if (given.length < 2 || given.length < 0.4 * width || listed(at, given) || likeRows(at, given) >= 0.5 * given.length) continue;
    let points = 0;
    for (const {cell, column} of given) {
      // The same words may stand above a second block; and a merged cell is one word, however many columns it covers.
      if (column && rows[at][column - 1] === cell) {points--;continue;}
      const below = rows.slice(at + 1, at + 200).filter(row => given.some(own => row[own.column] !== own.cell)).map(row => row[column]).filter(Boolean), again = below.filter(other => text(other) === text(cell)).length;
      if (again > 0.1 * below.length || /^[\d.,%-]+$/.test(cell)) {points -= 1;continue;}
      const another = below.length > 0 && below.filter(other => form(other) === form(cell)).length < 0.2 * below.length;
      points += (meaningOf(cell) ? 1 : 0) + (another ? 0.6 : 0);
    }
    const own = points / given.length;
    if (own > score + 0.15) {best = at;score = own;}
    // What stands below the first good one are rows of the table.
    if (score > 0.5 && at > best) break;
  }
  if (score <= 0.45) return -1;
  // The words stand right above the rows. A line higher up (`Experimenter`, and who it was; a title and a day) may look like them, but names
  // fewer columns, or in words that are no headings; where both are headings, the lower ones stand above the rows.
  for (let at = best + 1; at < Math.min(rows.length - 2, best + 10) && !isRow(at); at++) {
    const [upper, lower] = [cellsOf(best).length, cellsOf(at).length];
    if (lower > 1 && known(at) > 0 && !cellsOf(at).some(({cell, column}) => /^[\d.,%-]+$/.test(cell) || !below(at, column).length) && (lower > upper || lower === upper && known(at) > known(best) - (rows.length - at > 6 ? 1 : 0))) best = at;
  }
  return best;
}
/** What stands above a column: where the line of the headings leaves it empty, the line over it, but for the second half of `Operator`, and
 * who it was. */
const headingOf = (rows: ReadonlyArray<readonly string[]>, start: number, column: number) => start < 0 ? "" : rows[start][column] || (start > 0 && !(column && isPerson(rows[start - 1][column - 1])) ? rows[start - 1][column] : "");

/* ---- What the columns are ---- */

/** What the images have in one column: a number for every image (0 where it is empty), and the images whose rows differ. */
export interface Said {ids: number[]; texts: string[]; torn: number; tornAt: ReadonlySet<number>; distinct: number; empty: number; numeric: boolean; measured: boolean; /** Only 0 and 1 stand there: no and yes. */ answers: boolean}
function saidIn(rows: ReadonlyArray<readonly string[]>, column: number, found: ReadonlyArray<readonly number[]>): Said {
  const cells = rows.map(row => row[column]), own = ids(cells), tornAt = new Set<number>();
  const at = found.map((held, image) => {const given = held.filter(row => own[row]), [first] = given;if (first === undefined) return -1;if (given.some(row => own[row] !== own[first])) {tornAt.add(image);return -2;}return first;});
  const values = at.map(row => row < 0 ? 0 : own[row]), known = new Set(values.filter(Boolean)), texts = at.map(row => row < 0 ? "" : cells[row]), given = texts.filter(Boolean), lines = new Set(at.filter(row => row >= 0 && own[row])).size;
  const numeric = given.filter(cell => /^[<>~\u2264\u2265]?\s*-?\d[\d.,]*(?:e[-+]?\d+)?\s*%?$/i.test(cell)).length > 0.8 * given.length;
  return {ids: values, texts, torn: tornAt.size, tornAt, distinct: known.size, empty: at.filter(row => row === -1).length, numeric, answers: known.size === 2 && given.every(cell => /^[01](?:\.0+)?$/.test(cell.normalize("NFKC").trim())),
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
function rankOf(columns: readonly number[], said: readonly Said[], headers: readonly TableColumn[]): number {
  const values = [...new Set(columns.flatMap(column => said[column].texts.filter(Boolean)))], control = controlOf(values), kinds = new Set(columns.map(column => headers[column].meaning));
  if (kinds.size === 1 && kinds.has("time")) return 5;
  if (values.some(value => BORN.test(value)) || columns.some(column => /genotype|strain|line|cell ?type|\u907a\u4f1d\u5b50\u578b|\u7cfb\u7d71|\u682a/i.test(headers[column].header))) return 1;
  return control !== null ? 0 : kinds.has("group") ? 2 : kinds.has("dose") ? 3 : 4;
}

/** Whether the cells only count, in one form: 01-01, 01-02, 02-01. A549 and H1299 do not. */
export function running(texts: readonly string[]): boolean {
  const given = [...new Set(texts.filter(Boolean))], [first] = given.map(form), numbers = given.map(cell => (cell.normalize("NFKC").match(/\d+/g) ?? []).map(Number));
  return given.length > 1 && given.every(cell => form(cell) === first) && numbers[0].length > 0 && numbers[0].every((_, at) => counting(numbers.map(own => own[at])));
}
/** Numbers under a word that names no groups by numbers: they were counted, or they number the cells that were measured. 0 and 1 are an
 * answer (`KO`, `HER2 status`), but not of cells (`infiltrating cells`). */
const onlyCounts = ({header, meaning}: TableColumn, {numeric, answers, texts}: Said) => meaning === "group" && !NUMBERED.test(header) && (numeric && !(answers && !/cells?(?![a-z])|\u7d30\u80de/i.test(header)) || /^\W*cells?\W*$/i.test(header) && running(texts));
/** As many groups and levels as an experiment can have (experiment design 2.0.0, docs/methods.md). */
export const GROUPS = 100, LEVELS = 50;
const NUMBERED = /group|condition|treat|genotype|strain|line|clone|cohort|arm|class|stage|type|generation|\u7fa4|\u6761\u4ef6|\u51e6/i;
/** As many places in the body as are shown side by side; more are those of single patients. */
const PLACES = 6;
/** One image in twenty, or a single one, may have rows that contradict each other: it is told, and the column is used all the same. */
const few = (torn: number, size: number) => torn <= Math.max(0.05 * size, size > 5 ? 1 : 0);
const splitIn = (headers: readonly TableColumn[], said: readonly Said[], size: number) => said.flatMap(({torn}, column) => !few(torn, size) && ["group", "time", "dose"].includes(headers[column].meaning ?? "") ? [column] : []);
interface Beside {by: Found["by"]; /** Columns whose number may mean something else in the names: n is not counted by them. */ unsure: Found["unsure"]; /** Every value of the key has several images. */ covers: boolean; /** The rows that speak of images. */ lines: number; /** For every image its plate; null where the names hold no wells. */ plates: readonly number[] | null}
/** What every column is, as far as that is certain. */
function usesOf(headers: readonly TableColumn[], said: readonly Said[], size: number, {by, unsure, covers, lines, plates}: Beside): Use[] {
  const uses: Use[] = headers.map(({key}) => key ? "image" : "none"), columns = headers.map((_, column) => column), dated = (column: number) => said[column].texts.some(cell => cell && dayIn(cell) !== null);
  // A column says something when the rows of one image agree in it and the images differ.
  const speaks = (column: number) => {const own = said[column];return few(own.torn, size) && own.distinct + (own.empty ? 1 : 0) > 1 && own.distinct > 0;};
  const unique = (column: number) => size > 4 && said[column].distinct > 0.9 * size;
  const named = (...meanings: Meaning[]) => columns.filter(column => speaks(column) && meanings.includes(headers[column].meaning!));
  const words = (column: number) => (!said[column].numeric || said[column].answers) && !unique(column) && said[column].distinct <= Math.max(12, size / 3) && !said[column].texts.some(cell => cell.length > 120);
  const idsOf = (factor: readonly number[]) => joint(size, ...factor.map(column => said[column].ids)), one = (factor: readonly number[]) => factor.length === 1 ? said[factor[0]].ids : idsOf(factor);
  // Names of dyes among the cells: what the picture shows, not what was done to the cells. One alone (`dapi` among the doses) is a
  // control, unless the column changes with those that name the stains.
  const stains = joint(size, ...columns.filter(column => headers[column].meaning === "stain" && speaks(column)).map(column => said[column].ids));
  const stained = (column: number) => {
    const given = [...new Set(said[column].texts.filter(Boolean))], dyes = given.filter(cell => wordKind(cell) === "dye" || wordKind(cell) === "light").length;
    return dyes > 0.3 * given.length || dyes > 0 && follows(said[column].ids, joint(size, stains, ...named("group").filter(other => other !== column).map(other => said[other].ids)));
  };

  const given = (column: number) => [...new Set(said[column].texts.filter(Boolean))], areNames = (column: number) => given(column).filter(isName).length > 0.5 * given(column).length;
  // The numbers of samples, or of something that every animal has (the bone of its ear): every row has its own, or every animal.
  const areNumbers = (column: number) => given(column).length > 4 && given(column).every(isName) && (said[column].distinct > 0.9 * lines || columns.some(other => other !== column && (headers[other].key || headers[other].meaning === "animal") && follows(said[column].ids, said[other].ids) && follows(said[other].ids, said[column].ids)));
  // Words under the name of an animal or a run say what was done to it (`Specimen`: infected, 8 h).
  const says = (column: number) => {const {meaning} = headers[column];return meaning === null || meaning === "sample" || (meaning === "animal" || meaning === "run") && !areNames(column) || meaning === "value" && said[column].answers && isGrade(headers[column].header);};
  // Numbers are the names of groups only under a word that says so (`Group` 1, `Clone` 7); below `infiltrating cells` they were counted.
  // The cells that were measured, 01-01 to 12-04, are none either.
  const numbered = (column: number) => onlyCounts(headers[column], said[column]);
  // The kind of the file, or of the experiment, tells how a picture was made. It divides beside a condition, and is none.
  const made = (column: number) => headers[column].meaning !== "group" && areTechniques(given(column));
  // Numbers and codes of samples are what n counts, and no groups.
  const sampled = (column: number) => headers[column].meaning === "sample" && isSample(headers[column].header) && !areConditions(given(column)) && given(column).every(cell => !/\s\p{L}{2,}/u.test(cell.trim()) && (isName(cell) || isCount(cell)));
  let conditions = named("group", "time", "dose").filter(column => !unique(column) && !said[column].measured && !stained(column) && !numbered(column) && !made(column));
  // Without a header that says it: a column of words, and only then one that names a place or a trait.
  if (!conditions.length) conditions = columns.filter(column => speaks(column) && !headers[column].key && words(column) && !stained(column) && says(column) && !areNumbers(column) && !dated(column) && !made(column) && !(sampled(column) && named("group", "time", "dose").length));
  const guessed = conditions.length > 1 && conditions.every(column => headers[column].meaning === null);
  if (!conditions.length) conditions = named("region", "trait").filter(column => words(column) && !made(column)).slice(0, 1);
  // A number alone, in a table that has nothing else (No., group 1 to 3).
  if (!conditions.length) {const left = columns.filter(column => speaks(column) && !headers[column].key && headers[column].meaning === null && !unique(column) && !said[column].measured && !made(column));if (left.length === 1) conditions = left;}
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
  // Several columns whose words nobody knows, and that make many small groups together (a fishing ground, a stage by two people), are not
  // put together by a guess: each of them is told.
  if (guessed && (factors[0]?.length ?? 0) > 1 && new Set(one(factors[0])).size > 12) factors = [];
  // A few places in the body that several groups have are never put together. The two sides are.
  if (factors.length) for (const column of named("region").filter(own => words(own) && !stained(own) && !factors.flat().includes(own) && said[own].distinct <= PLACES)) {
    if (!oppositeOf([...new Set(said[column].texts.filter(Boolean))]) && crossed(said[column].ids, one(factors[0])) && new Set(idsOf([...factors.slice(1).flat(), column])).size <= LEVELS && !follows(said[column].ids, idsOf(factors.flat()))) factors.push([column]);
  }
  const [first, ...others] = factors;
  if (!first && splitIn(headers, said, size).length) return uses;
  for (const column of first ?? []) uses[column] = "group";
  for (const column of others.flat()) uses[column] = "second";

  // What n counts: animals before runs. A run is what an experiment is called, before a replicate and a day.
  const free = (column: number) => (uses[column] === "none" || uses[column] === "image") && !unsure.includes(column);
  const single = (column: number) => areNames(column) && !(said[column].numeric && isHowMany(headers[column].header)) && !said[column].texts.some(cell => cell.length > 60);
  // `Fish1` and `Mouse 2` are animals under any word. Of a cage and its mice the mice are counted.
  const [animal] = columns.filter(column => speaks(column) && free(column) && (headers[column].meaning === "animal" ? single(column) : ["run", "sample", null].includes(headers[column].meaning) && given(column).every(isLiving))).sort((a, b) => Number(isHome(headers[a].header)) - Number(isHome(headers[b].header)) || said[b].distinct - said[a].distinct);
  if (animal !== undefined) {uses[animal] = "animal";return uses;}
  // A replicate that was done again (`3 redo` beside 3) is another one.
  const counted = (column: number) => given(column).filter(cell => isCount(cell) || /^\d+[\s_-]+\p{L}+$/u.test(cell.trim())).length > 0.8 * given(column).length;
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
  if (run !== undefined) {
    // Replicates 1 to 3 on each of several days are parts of a day: the day is the experiment, where it holds several groups.
    const outer = runs.find(other => other !== run && beginsAnew(said[run], said[other]) && several(other)) ?? run;
    if (!finer(outer)) uses[outer] = "run";
    return uses;
  }
  // The number of an animal stands in the names, and each has several images.
  const keys = columns.filter(column => headers[column].key), [key] = keys;
  if (keys.length === 1 && !unsure.includes(key) && covers && by !== "well" && by !== "day" && uses[key] === "image" && !["below", "note", "stain", "value"].includes(headers[key].meaning ?? "") && !isImage(headers[key].header) && (headers[key].header === "" || headers[key].meaning !== null || given(key).every(isLiving))) uses[key] = "animal";
  // Samples with several images each, or numbered anew in every group.
  const [sample] = uses.includes("animal") ? [] : columns.filter(column => speaks(column) && free(column) && !unique(column) && sampled(column) && !(said[column].numeric && isHowMany(headers[column].header))).sort((a, b) => said[b].distinct - said[a].distinct);
  if (sample !== undefined) uses[sample] = "animal";
  return uses;
}

/* ---- The reading ---- */

interface List {headers: string[]; meanings: Array<Meaning | null>; rows: string[][]; best: Found; other: Found | null}
/** A table as rows that speak of images each. */
function listOf(cells: string[][], merged: Cells["merged"], images: Images, start = headerOf(cells)): List | null {
  const list = oneByOne(filled(cells, merged, start + 1), start), whole = withoutKey(list, start, column => findImages(list.slice(start + 1).filter(row => row.some(Boolean)), images, new Map(), column)[0]?.by === "name"), body = whole.slice(start + 1).filter(row => row.some(Boolean));
  /** The words above a column; where the row of the header leaves one empty, those of the row above it. */
  const headers = whole[0].map((_, column) => headingOf(whole, start, column)), meanings = headers.map(header => header ? meaningOf(header) : null);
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
/** Whether the same numbers come again under several values of another column, counted from 1 on in most of them: larva 1 to 4 on each of
 * three days. Names (m101, K936, 10a) are those of one animal, wherever they stand. */
export function beginsAnew(unit: Pick<Said, "ids" | "texts">, other: Pick<Said, "ids">): boolean {
  const numbers = unit.texts.map(cell => /^\D{0,12}(\d{1,2})$/.exec(cell.normalize("NFKC").trim())?.[1]);
  if (unit.texts.some((cell, image) => cell && numbers[image] === undefined)) return false;
  const sets = [...holders(other.ids)].flatMap(([value, images]) => value > 0 ? [images.filter(image => unit.ids[image])] : []).filter(own => own.length), held = sets.map(own => new Set(own.map(image => unit.ids[image])));
  return held.some((own, at) => held.slice(at + 1).some(more => [...own].some(value => more.has(value)))) && sets.filter(own => counting(own.map(image => Number(numbers[image])))).length >= 0.5 * sets.length;
}

/** Words for people, whose cells are often divided among all treatments, and words for what cells are treated with. */
const PEOPLE = /donor|patient|subject|participant|volunteer|\u30c9\u30ca\u30fc|\u60a3\u8005/i, GIVEN = /treat|drug|compound|stimul|inhibitor|cytokine|agonist|dose|conc|\u51e6|\u85ac|\u523a\u6fc0|\u963b\u5bb3|\u6fc3\u5ea6/i;
/** How a picture was made: the sections of one animal are stained and photographed in several ways. */
const TECHNIQUE = /techn|assay|method|modalit|stain|imag|probe|antibod|channel|marker|panel|\u624b\u6cd5|\u67d3\u8272|\u6297\u4f53/i;
/**
 * The columns under which the numbers of the animals, or of the replicates, begin anew: those are others. In a notebook an animal of the
 * same number under another day, cage, stage or group is mostly another one; the table says otherwise by its name (m101), by the rows of
 * one number that stand together, and of two places or two sides of one body. `groups`: the columns that divide the images. `told`:
 * somebody who read the table says where they begin anew, and nothing else is guessed.
 */
function renewed({rows, columns}: Table, said: readonly Said[], unit: number, kind: "run" | "animal", groups: readonly number[], told: boolean): number[] {
  const together = gathered(rows.map(row => row[unit]));
  return columns.flatMap(({header, meaning}, column) => {
    const names = [...new Set(said[column].texts.filter(Boolean))], divides = groups.includes(column), home = isHome(header) || (meaning === "run" || names.length > 0 && names.every(name => dayIn(name) !== null)) && !isPictureDay(header);
    if (column === unit || names.length < 2 || !home && (kind === "run" || !divides || meaning === "region") || TECHNIQUE.test(header) || oppositeOf(names)) return [];
    // Nobody is born twice: the wild type and the knockout with one number are two animals, whatever they are called.
    if (kind === "animal" && divides && names.some(name => BORN.test(name))) return [column];
    return !told && !together && !(divides && PEOPLE.test(columns[unit].header) && GIVEN.test(header)) && beginsAnew(said[unit], said[column]) ? [column] : [];
  });
}

/** Reads a table that was copied. Null when no two of its rows find an image each. */
export function readTable({rows, merged}: Cells, images: readonly NamedImage[]): Table | null {
  const known = new Images(images), plate = listOfPlates(rows, merged, known.wells), lists: List[] = [];
  const add = (list: List | null) => {if (list && tells(list.best, images.length)) lists.push(list);};
  const turned = (cells: string[][]) => cells[0].map((_, column) => cells.map(row => row[column])), side = merged?.map(({row, column, rows: down, columns: across}) => ({row: column, column: row, rows: across, columns: down})) ?? null, count = () => Math.max(0, ...lists.map(({best}) => best.rows.size));
  if (plate) add(listOf(plate, [], known, 0));
  // Blocks side by side and titles between the rows are laid out as one list first: read as they stand, half of the images or what the
  // titles say would be missing.
  const flat = merged ? expanded(rows, merged) : rows, header = headerOf(flat), laid = sideBySide(flat, header) ?? belowTitles(flat, header);
  if (laid) add(listOf(laid, merged && [], known, header < 0 ? -1 : 0));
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
  const spoken = new Set(held.flat()), lines = new Set(held.map(own => own.join(" "))).size, covers = lines < 0.75 * held.length, plates = images.wells?.sure ? numbered([...found.rows.keys()].map(id => images.wells!.plates.get(id) ?? null)) : null;
  const uses = usesOf(columns, said, held.length, {by: found.by, unsure: found.unsure, covers, lines, plates});
  const table: Table = {columns, rows, found: found.rows, by: found.by, other, images, uses, split: uses.includes("group") ? [] : splitIn(columns, said, held.length),
    // Rows with a name or a number like those that were found.
    without: rows.filter((row, at) => !spoken.has(at) && found.columns.every(column => row[column] && !isEmpty(row[column]) && [...spoken].slice(0, 50).some(one => form(rows[one][column]) === form(row[column])))).length};
  told.set(table, said);
  return table;
}
/** What the images have in the columns of a table: the same for every use of the columns. */
const told = new WeakMap<Table, Said[]>();
/** What every column says of the images, in the order in which they were found. */
export const saidOf = (table: Table): Said[] => told.get(table) ?? table.columns.map((_, column) => saidIn(table.rows, column, [...table.found.values()]));
const listed = ({columns, rows}: Table) => ({headers: columns.map(({header}) => header), meanings: columns.map(({meaning}) => meaning), rows});
/** The same table when the researcher says which column names the images; null when its cells find none. */
export function readBy(table: Table, column: number): Table | null {
  const own = listed(table), [best, other = null] = found(own.meanings, own.rows, table.images, column);
  return best && tells(best, table.images.all.length) ? tableOf(own, table.images, best, other) : null;
}
/** The same table with the number taken from the other place in the names. */
export const readOtherwise = (table: Table): Table => table.other ? tableOf(listed(table), table.images, table.other, {columns: table.columns.flatMap(({key}, column) => key ? [column] : []), by: table.by, rows: table.found, unsure: []}) : table;

/* ---- The images divided ---- */

export interface Placed {group: number | null; level: number | null; unit: string | null}
export interface Division {
  /** The names of the groups in the order of the table, and of the levels of the further difference. */
  groups: string[]; control: number | null; levels: string[];
  units: {kind: "run" | "animal"; labels: Map<string, string>} | null;
  places: Map<string, Placed>;
  /** Images whose rows say several things, so that nothing is said of them. */
  torn: string[];
}
/** What a cell says in which somebody wrote that there is nothing to say (`N/A`, `null`, 「不明」); empty where nothing is written. */
const unsaid = (cell: string) => isEmpty(cell) ? cell.trim() : "";
/** A label of several columns: a drug with its dose. What says nothing alone gets the word above it. Where none of them says anything but one
 * has a word for that, the label is this word as it is written: whether `NA` is sodium or not known, those images stand together. */
function labelOf(row: ReadonlyArray<readonly [cell: string, header: string]>): string {
  const place = ([, header]: readonly [string, string]) => {const meaning = header ? meaningOf(header) : null;return meaning === "time" ? 2 : meaning === "dose" ? 1 : 0;};
  // The sign for nothing is no amount: DMSO beside `-` is DMSO.
  const told = row.filter(([cell]) => !isEmpty(cell)), parts = told.filter(own => told.length < 2 || !isMinus(own[0]) || !place(own)).sort((a, b) => place(a) - place(b)).map(([cell, header]) => needsHeader(cell) && header ? withHeader(cell, header) : cell);
  return told.length ? parts.filter((part, at) => !parts.slice(0, at).some(before => text(before).includes(text(part)))).join(" ") : row.map(([cell]) => unsaid(cell)).find(Boolean) ?? "";
}
/** The names of the groups in all rows of the table, also in those whose images are not here. */
export const groupsIn = ({columns, rows}: Table, uses: readonly Use[]): Set<string> => {const own = uses.flatMap((use, column) => use === "group" ? [column] : []);return new Set(rows.map(row => labelOf(own.map(column => [row[column], columns[column].header]))).filter(Boolean));};
/** A name as names are compared: how it is written, with blanks or capitals, says nothing. */
export const spelling = text;
/** The images as the table divides them when its columns are what `uses` says. `standing`: the name of the group in which an image stands
 * already, for a table that says no groups: animals are numbered anew in those as well. */
export function divide(table: Table, uses: readonly Use[] = table.uses, standing: ReadonlyMap<string, string> = new Map(), told = false): Division {
  const images = [...table.found.keys()], held = [...table.found.values()], size = images.length, said = saidOf(table);
  const of = (...own: Use[]) => uses.flatMap((use, column) => own.includes(use) ? [column] : []), torn = new Set<number>();
  /** Whether the rows of an image say several things in a column. */
  const differ = (column: number, image: number) => !said[column].ids[image] && held[image].some(row => !isEmpty(table.rows[row][column]));
  if (!of("group").length) images.forEach((_, image) => {if (table.split.some(column => differ(column, image))) torn.add(image);});
  /** The images by several columns: a name for each combination, null where none of them says anything. */
  const named = (columns: readonly number[]) => {
    const labelAt = (image: number) => labelOf(columns.map(column => [said[column].texts[image] || held[image].map(row => unsaid(table.rows[row][column])).find(Boolean) || "", table.columns[column].header]));
    const labels: string[] = [], keys = new Map<string, number>(), at = images.map((_, image) => {
      if (!columns.length) return null;
      if (columns.some(column => said[column].torn && differ(column, image))) {torn.add(image);return null;}
      const label = labelAt(image), nothing = columns.every(column => !said[column].ids[image]);
      // `N/A`, `NA` and `n.a.` are one way of saying it.
      const key = nothing ? `\u0000${text(label).replace(/[^\p{L}\p{N}]/gu, "") || label}` : columns.length > 1 ? text(label) : `${said[columns[0]].ids[image]}`;
      if (!label) return null;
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
  const [animal] = of("animal"), [run] = of("run"), unit = animal ?? run, own: Array<string | null> = images.map(() => null);
  let units: Division["units"] = null;
  if (unit !== undefined) {
    const {texts, tornAt} = said[unit], values = said[unit].ids.map((id, image) => isMinus(texts[image]) ? 0 : id), kind = animal === undefined ? "run" : "animal", labels = new Map<string, string>();
    // Animals that are numbered anew are others: 1, 2, 3 among the wild types and 1, 2, 3 among the knockouts, larva 1 of Monday and of
    // Thursday. Their day or cage stands before their number, as two of one name can come into one group.
    const divides = [...of("group"), ...of("second")], anew = renewed(table, said, unit, kind, divides, told), names = images.map(id => standing.get(id) ?? ""), stand = numbered(names.map(name => name || null));
    const beside: Said | null = kind === "animal" && !divides.length && new Set(names.filter(Boolean)).size > 1 ? {...said[unit], ids: stand, texts: names} : null, others = beside && (names.some(name => BORN.test(name)) || !told && beginsAnew(said[unit], beside)) && !oppositeOf([...new Set(names.filter(Boolean))]);
    const apart = joint(size, ...anew.map(column => said[column].ids), ...others ? [stand] : []), before = anew.filter(column => !divides.includes(column));
    images.forEach((_, image) => {
      if (!values[image]) {if (tornAt.has(image)) torn.add(image);return;}
      const key = anew.length || others ? `${apart[image]} ${values[image]}` : `${values[image]}`, named = (column: number) => {const text = said[column].texts[image], above = table.columns[column].header;return needsHeader(text) && above ? withHeader(text, above) : text;};
      own[image] = key;
      if (!labels.has(key)) labels.set(key, [...before, unit].map(named).filter(Boolean).join(" "));
    });
    if (labels.size) units = {kind, labels};
  }
  return {groups: groups.labels, control: controlOf(groups.labels), levels: levels.labels.length > 1 ? levels.labels : [], units, torn: [...torn].map(image => images[image]),
    places: new Map(images.map((id, image) => [id, {group: groups.at[image], level: levels.labels.length > 1 ? levels.at[image] : null, unit: own[image]}]))};
}
