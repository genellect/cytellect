/**
 * The names of fields chosen together, laid over each other: folder by folder from the outermost, then the names of the
 * files. A column holds what stands at one place in all of them. What each stretch says alone is told by
 * experiment-marks.ts; here the others decide whether a number counts the images, belongs to a word (`KO1`, `KO2` beside
 * `WT`) or stays open. What the columns mean for the experiment is decided in experiment-reading.ts.
 */
import {isControl, marksOf, type Mark, type Says} from "./experiment-marks";
import {overlaid, tokens, type Token} from "./name-parts";

/** What every field has in one respect, as a number; 0 where it has nothing. */
export type Values = readonly number[];
/** Numbers equal texts alike; nothing at all is 0. */
export function numbered(keys: ReadonlyArray<string | null | undefined>): number[] {
  const seen = new Map<string, number>();
  return keys.map(key => {if (key == null) return 0;const own = seen.get(key) ?? seen.size + 1;seen.set(key, own);return own;});
}
/** The different values that fields have in several respects together. */
export function joint(size: number, ...respects: Values[]): number[] {
  let own: number[] = new Array(size).fill(0);
  for (const values of respects) {
    const seen = new Map<number, number>();
    own = own.map((value, field) => {const key = value * (size + 1) + values[field], known = seen.get(key) ?? seen.size + 1;seen.set(key, known);return known;});
  }
  return own;
}
export const distinct = (values: Values) => new Set(values).size, varies = (values: Values) => values.some(value => value !== values[0]);
/** Whether what a field has in `of` follows from what it has in `by`. */
export function follows(of: Values, by: Values): boolean {
  const known = new Map<number, number>();
  return of.every((value, field) => {const own = known.get(by[field]) ?? value;known.set(by[field], own);return own === value;});
}
/** For each value the fields that have it. */
export function holders(values: Values): Map<number, number[]> {
  const found = new Map<number, number[]>();
  values.forEach((value, field) => {const own = found.get(value);if (own) own.push(field);else found.set(value, [field]);});
  return found;
}
/** Two differences are apart when two values of each meet all four times; else they are one (LA beside LA + AcAc). */
export function crossed(a: Values, b: Values): boolean {
  const beside = [...holders(a).values()].map(fields => new Set(fields.map(field => b[field]))).filter(own => own.size > 1);
  return beside.some((own, index) => beside.slice(index + 1).some(other => [...own].filter(value => other.has(value)).length > 1));
}
/** Whether numbers count something: 1, 2, 3, with few left out, or a longer row that begins later (GL10, GL11, GL12). */
export function counting(numbers: readonly number[]): boolean {
  const own = [...new Set(numbers)].sort((a, b) => a - b), last = own.at(-1)!;
  return own[0] <= 1 && last <= own.length + 1 || own.length > 2 && last - own[0] < 1.5 * own.length;
}

export const isWord = ({says}: Mark) => says === "word" || says === "amount";
export const isNumber = (mark: Mark | null | undefined) => mark?.says === "number" || mark?.says === "mark";

/** Words of tissues and of an operation: what is counted beside them are animals. */
const LIVING = /^(?:sham|brains?|cort(?:ex|ical)|hippocamp(?:us|al|i)|cerebell(?:um|ar)|spinal|retinas?|livers?|kidneys?|hearts?|lungs?|spleens?|muscles?|skin|tumou?rs?|colon|intestines?|gut|ovar(?:y|ies)|test[ie]s|uterus|thymus|pancreas|\u8133|\u809d\u81d3?|\u814e\u81d3?|\u5fc3\u81d3?|\u80ba|\u813e\u81d3?|\u7b4b\u8089|\u76ae\u819a|\u816b\u760d|\u8178|\u5375\u5de3|\u7cbe\u5de3|\u6d77\u99ac|\u7db2\u819c|\u810a\u9ac4)$/;
/** The level of the file names; folders count from the outermost. */
export const STEM = 1000;
/** A mark of one field, with the place where it stands. */
export interface Told {key: string; text: string; level: number; start: number}

/** The names that are compared, level by level, with what each says. */
export class Names {
  readonly size: number; readonly levels: number[];
  /** For fields in whose names two words were put in the order of the others: these words. */
  readonly turned: Array<ReadonlyMap<number, string>> = [];
  private readonly known = new Map<string, Mark[]>();
  private readonly fixed = new Map<number, ReadonlySet<string>>();
  /** Beside `neg`, `pos` is no position. */
  private readonly named: ReadonlySet<string>;
  constructor(readonly paths: ReadonlyArray<readonly string[]>) {
    this.size = paths.length;this.levels = [...Array(Math.max(0, ...paths.map(path => path.length - 1))).keys(), STEM];
    this.named = new Set(paths.some(path => path.some(name => /(?<![a-z])neg(?![a-z])/i.test(name))) ? ["pos"] : []);
  }
  at(level: number, field: number): string {const path = this.paths[field];return level === STEM ? path.at(-1) ?? "" : level < path.length - 1 ? path[level] : "";}
  marks(name: string): Mark[] {const own = this.known.get(name) ?? marksOf(name, this.named);this.known.set(name, own);return own;}
  living(): boolean {return this.paths.some(path => path.some(name => this.marks(name).some(({says, key}) => says === "word" && LIVING.test(key))));}
  /** What counts images in a name (Pos0, field 3), unless it is the same in all names. */
  counts(level: number, field: number): Mark[] {
    const own = (name: string) => this.marks(name).filter(({says}) => says === "image"), key = (mark: Mark) => `${mark.name} ${mark.key}`;
    if (!this.fixed.has(level)) {
      const [first, ...rest] = [...new Set(this.paths.map((_, field) => this.at(level, field)))].map(name => new Set(own(name).map(key)));
      this.fixed.set(level, new Set([...first].filter(text => rest.every(other => other.has(text)))));
    }
    return own(this.at(level, field)).filter(mark => !this.fixed.get(level)!.has(key(mark)));
  }
  /** The marks of a kind that the fields have, from the outermost: the first of each, the second of each, … */
  every(says: Says, name?: string): Array<Array<Told | null>> {
    const all = this.paths.map((_, field) => this.levels.flatMap(level => this.marks(this.at(level, field)).filter(mark => mark.says === says && (!name || mark.name === name)).map((mark): Told => ({key: `${mark.name} ${mark.key}`, text: mark.text, level, start: mark.start}))));
    return Array.from({length: Math.max(0, ...all.map(told => told.length))}, (_, at) => all.map(told => told[at] ?? null));
  }
  /** The outermost of them; where that is the same for all (Experiment 2_exp3), the next. */
  outermost(says: Says, name?: string): Array<Told | null> {
    const all = this.every(says, name);
    return all.find(told => new Set(told.flatMap(own => own ? [own.key] : [])).size > 1) ?? all[0] ?? new Array(this.size).fill(null);
  }
}

type Kind = "word" | "amount" | "side" | "number";
/** One place in the names of one level, with what each field has there. `last`: the number that counts the images. */
export interface Column {level: number; at: number; kind: Kind; marks: Array<Mark | null>; ids: number[]; last: boolean}
const COMPARED: ReadonlySet<Says> = new Set(["word", "amount", "side", "number", "mark"]);
/** The compared marks of every different name of a level. */
type Lines = Map<string, Mark[]>;

/** Two neighbouring words that stand the other way round in the fewer of the names (ADAR_dsRNA, dsRNA_ADAR) are put in the
 * order of the others. Returns the names that were changed, with the two words as they are written there. */
function turn(lines: Lines, own: readonly string[]): Map<string, string> {
  const pairs = new Map<string, number>(), changed = new Map<string, string>(), pair = (a: Mark, b: Mark) => `${a.key}|${b.key}`;
  /** Words that stand twice in a name have a place each (SRRM2_FL Srrm2). */
  const neighbours = (marks: readonly Mark[]) => {
    const words = marks.filter(isWord), once = ({key}: Mark) => words.filter(word => word.key === key).length === 1;
    return words.slice(1).map((mark, index) => [words[index], mark] as const).filter(([a, b]) => once(a) && once(b));
  };
  const near = new Map([...lines].map(([name, marks]) => [name, neighbours(marks)]));
  for (const name of own) for (const [a, b] of near.get(name) ?? []) pairs.set(pair(a, b), (pairs.get(pair(a, b)) ?? 0) + 1);
  for (const [name, marks] of lines) {
    const found = near.get(name)!.find(([a, b]) => {const here = pairs.get(pair(a, b))!, other = pairs.get(pair(b, a)) ?? 0;return a.key !== b.key && (other > here || other === here && b.key < a.key);});
    if (!found) continue;
    const [a, b] = found;
    lines.set(name, marks.map(mark => mark === a ? b : mark === b ? a : mark));changed.set(name, name.slice(a.start, b.end));
  }
  return changed;
}

/** Whether places of two ways of writing have some words in common. */
function alike(a: Column, b: Column): boolean {
  const [x, y] = [a, b].map(({marks}) => new Set(marks.flatMap(mark => mark && (isWord(mark) || mark.name === "letter") ? [mark.key] : [])));
  return [...x].some(key => y.has(key));
}
/** Lays the names of a way of writing over those of another that has little in common with it (WT_1 and KO2_1): the same
 * words over each other, else the same kinds of marks in the same order, and the last number over the last. */
function joined(columns: Column[], other: Column[]): Column[] {
  const pairs = other.map(column => columns.findIndex(known => alike(known, column)));
  const row = (list: readonly Column[], pair: (index: number) => number) => {
    const last = list.findLastIndex(({marks}) => marks.some(isNumber));
    return list.map(({marks}, index): Token => {
      const mark = marks.find(own => own !== null)!, same = pair(index), number = isNumber(mark);
      return {kind: index === last ? "id" : number && !mark.name ? "number" : number || same >= 0 ? "known" : "word", text: same >= 0 ? `\u0002${same}` : number ? mark.name : mark.says === "word" ? "\u0003" : mark.says + mark.name, start: index, end: index + 1, says: null};
    });
  };
  const [layout, ...apart] = overlaid([row(columns, index => pairs.includes(index) ? index : -1), row(other, index => pairs[index])]);
  if (apart.length) return [...columns, ...other];
  const [a, b] = [0, 1].map(index => layout.rows[layout.names.indexOf(index)]);
  return a.map((token, at) => {
    const x = token && columns[token.start], y = b[at] && other[b[at].start];
    return x && y ? {...x, marks: x.marks.map((mark, field) => mark ?? y.marks[field])} : x ?? y!;
  });
}
/** The names of a level laid over each other. Names with the same words and the same kinds of marks lie so at once. */
function laid(lines: Lines, own: readonly string[], level: number): Column[] {
  const shapes = new Map<string, {marks: Mark[]; fields: number[]}>();
  own.forEach((name, field) => {
    const marks = lines.get(name);
    if (!marks?.length) return;
    const shape = marks.map(mark => mark.says === "word" ? `w${mark.key}` : mark.says === "amount" ? `a${mark.name}` : isNumber(mark) ? "number" : mark.says).join("|"), known = shapes.get(shape);
    if (known) known.fields.push(field);else shapes.set(shape, {marks, fields: [field]});
  });
  const ways = [...shapes.values()], rows = ways.map(({marks}) => marks.map((mark, index): Token => ({kind: isNumber(mark) ? "number" : "word", text: mark.says === "word" ? mark.key : mark.says === "amount" ? `\u0000${mark.name}` : mark.says === "side" ? "\u0001" : "0", start: index, end: index + 1, says: null})));
  const layouts = overlaid(rows).map(layout => layout.rows[0].map((_, at): Column => {
    const marks: Array<Mark | null> = new Array(own.length).fill(null);
    layout.rows.forEach((row, index) => {for (const field of ways[layout.names[index]].fields) if (row[at]) marks[field] = lines.get(own[field])![row[at].start];});
    return {level, at, kind: "word", marks, ids: [], last: false};
  }));
  return layouts.length ? layouts.reduce(joined).map((column, at) => ({...column, at})) : [];
}

/** Whether numbers or letters are the name of a condition, not a count. */
function named(column: Column, columns: readonly Column[], lines: ReadonlyArray<readonly Mark[] | undefined>): boolean {
  const marks = column.marks.filter(mark => mark !== null), letters = [...new Set(marks.filter(({name}) => name === "letter").map(({value}) => value))].sort((a, b) => a - b);
  // Letters that are not A, B, C are initials (C and T); cells kept flat and in three dimensions are 2D and 3D.
  if (letters.length > 1) return !(letters[0] === 1 && letters.at(-1) === letters.length || letters.length > 2 && letters.at(-1)! - letters[0] < letters.length + 1);
  if (distinct(column.ids.filter(Boolean)) === 2 && marks.every(({key}) => /^[23]d$/.test(key))) return true;
  const before = columns.slice(0, column.at).findLast(({kind}) => kind !== "number"), onto = marks.every(({glued}) => glued), values = marks.map(({value}) => value), count = counting(values);
  if (!before) return false;
  // A number written on to a word is part of it where it does not count (glr31, glr33, Cdk6). Longer numbers are those of
  // samples (KD0035).
  if (onto && !count && marks.every(({text}) => text.replace(/\D/g, "").length < 3)) return true;
  if (column.level === STEM && columns.slice(column.at + 1).every(({kind, ids}) => kind !== "number" || !varies(ids))) return false;
  // One that only some words have belongs to them (siCEP192 beside siCon; WT, KO1, KO2; Ctrl, LPS_10, LPS_100), but a
  // control that is counted was taken several times.
  const having = new Map<string, Set<boolean>>(), words = new Set(before.marks.flatMap(mark => mark ? [mark.key] : []));
  for (const line of lines) line?.forEach((mark, at) => {if (words.has(mark.key)) having.set(mark.key, (having.get(mark.key) ?? new Set()).add(isNumber(line[at + 1]) && column.marks.includes(line[at + 1])));});
  const own = [...having].filter(([, has]) => has.has(true));
  return own.length > 0 && own.length < having.size && (onto ? !values.includes(1) || !own.some(([key]) => isControl(key)) : !count && own.every(([, has]) => has.size === 1));
}

/** What the names of one level say, laid over each other. */
export function columnsOf(names: Names, level: number): Column[] {
  const own = names.paths.map((_, field) => names.at(level, field)), lines: Lines = new Map(own.filter(Boolean).map(name => [name, names.marks(name).filter(({says}) => COMPARED.has(says))]));
  // A minus says something only beside a plus.
  if (![...lines.values()].some(marks => marks.some(({name}) => name === "+"))) for (const [name, marks] of lines) lines.set(name, marks.filter(({name}) => name !== "-"));
  const changed = turn(lines, own), columns = laid(lines, own, level), byField = own.map(name => lines.get(name));
  if (changed.size) names.turned.push(new Map(own.flatMap((name, field) => changed.has(name) ? [[field, changed.get(name)!] as const] : [])));
  /** Words that every name has somewhere: names written in another way do not differ by them. */
  const common = own.every(Boolean) ? [...lines.values()].map(marks => new Set(marks.map(({key}) => key))).reduce((a, b) => new Set([...a].filter(key => b.has(key))), new Set([...lines.values()][0]?.map(({key}) => key))) : new Set<string>();
  for (const column of columns) {
    const marks = column.marks.filter(mark => mark !== null), kinds = new Set(marks.map(mark => isNumber(mark) ? "number" : mark.says as Kind)), all = (test: (mark: Mark) => boolean) => marks.every(test);
    column.kind = kinds.size > 1 ? "word" : [...kinds][0];
    column.ids = numbered(column.marks.map(mark => mark && `${mark.says === "mark" ? mark.name : ""}${mark.key}`));
    if (column.kind !== "number" && common.has(marks[0].key) && all(({key}) => key === marks[0].key)) column.ids.fill(0);
    if (column.kind !== "number") continue;
    // Times without a unit (t0, T24). Many of them in the names of files, or with zeros before them, are frames (t1 to t50, t01).
    if (all(({name}) => name === "t")) {
      column.kind = "amount";
      if (level === STEM && (distinct(column.ids) > 9 || own.some((_, field) => names.counts(level, field).some(({name}) => name === "t")))) column.ids.fill(0);
    }
    // L and R alone are the two sides; other letters count until they show that they do not.
    if (all(({name, key}) => name === "letter" && /^[lr]$/.test(key)) && distinct(column.ids.filter(Boolean)) === 2) column.kind = "side";
  }
  const numbers = columns.filter(({kind, ids}) => kind === "number" && varies(ids)), counts = own.map((_, field) => names.counts(level, field));
  for (const column of numbers) if (!column.marks.every((mark, field) => !mark || counts[field].some(({end}) => end <= mark.start)) && named(column, columns, byField)) column.kind = "word";
  // The last number of a name counts its images, unless the name says which number does (series 3).
  const settled = joint(names.size, ...columns.filter(({kind}) => kind !== "number").map(({ids}) => ids)), free = numbers.filter(({kind, ids}) => kind === "number" && !follows(ids, settled));
  if (level === STEM) for (const column of free) {
    const given = column.marks.flatMap((mark, field) => mark ? [{start: mark.start, field}] : []);
    column.last = given.filter(({start, field}) => !counts[field].length && !free.some(({marks}) => marks[field] && marks[field].start > start)).length > 0.9 * given.length;
  }
  return columns;
}

/** Whether a place only says again what the folders above it say, also where some names leave it out. */
export function repeated({level, kind, marks, ids}: Column, names: Names): boolean {
  if (kind === "number") return false;
  const given = [...marks.keys()].filter(field => marks[field]), above = given.map(field => names.levels.filter(other => other < level).map(other => names.at(other, field))), folders = new Map<string, Set<string>>();
  return given.every((field, index) => {
    const key = above[index].join("/"), own = folders.get(key) ?? new Set(above[index].flatMap(name => names.marks(name).map(mark => mark.key)));
    folders.set(key, own);return own.has(marks[field]!.key);
  }) && follows(given.map(field => ids[field]), numbered(above.map(path => path.join("/"))));
}

const EXTENSION = /\.(?:ome\.)?[a-z][a-z0-9]{1,4}$/i;
/** The folders and the name of a field as they are written, without the colour that was taken out of its key. */
export function written(key: string, paths: readonly string[]): string[] {
  const own = key.split("/").filter(Boolean), path = [...paths].sort()[0]?.replaceAll("\\", "/").replace(EXTENSION, "") ?? key;
  if (path === key) return own;
  const left = tokens(key).filter(({kind}) => kind !== "between").map(({text}) => text.toLowerCase());
  const found = path.split("/").filter(Boolean).map(name => {
    // `between`: the signs before the next piece; those beside a piece that was taken out are written once.
    let text = "", between = "", end = 0, cut = false;
    for (const token of tokens(name)) {
      if (token.kind === "between") between ||= token.text;
      else if (token.text.toLowerCase() !== left[0]) cut = true;
      else {left.shift();text += (cut && !text ? "" : between || (token.start > end && text ? "_" : "")) + token.text;between = "";end = token.end;cut = false;}
    }
    return cut ? text : text && text + between;
  }).filter(Boolean);
  return left.length || !found.length ? own : found;
}
