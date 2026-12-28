/**
 * The names of fields chosen together, laid over each other: folder by folder from the outermost, then the names of the
 * files. A column holds what stands at one place in all of them. What each stretch says alone is told by
 * experiment-marks.ts; here the others decide whether a number counts the images, belongs to a word (`KO1`, `KO2` beside
 * `WT`) or stays open. What the columns mean for the experiment is decided in experiment-reading.ts.
 */
import {isControl, isLiving, marksOf, shownBy, spelt, type Mark, type Says} from "./experiment-marks";
import {layouts, type Token} from "./name-parts";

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
/** A number behind a word that counts several things (set 2, Fig. 4d): it never is a part of a name. */
const isCount = ({says, name}: Mark) => says === "mark" && name.length > 1;

/** Words of tissues and of an operation: what is counted beside them are animals. */
const LIVING = /^(?:sham|brains?|cort(?:ex|ical)|hippocamp(?:us|al|i)|cerebell(?:um|ar)|spinal|retinas?|livers?|kidneys?|hearts?|lungs?|spleens?|muscles?|skin|tumou?rs?|colon|intestines?|gut|ovar(?:y|ies)|test[ie]s|uterus|thymus|pancreas|\u8133|\u809d\u81d3?|\u814e\u81d3?|\u5fc3\u81d3?|\u80ba|\u813e\u81d3?|\u7b4b\u8089|\u76ae\u819a|\u816b\u760d|\u8178|\u5375\u5de3|\u7cbe\u5de3|\u6d77\u99ac|\u7db2\u819c|\u810a\u9ac4)$/;
const COMPARED: ReadonlySet<Says> = new Set(["word", "amount", "side", "number", "mark"]);
/** The level of the file names; folders count from the outermost. */
export const STEM = 1000;
/** A mark of one field, with the place where it stands. */
export interface Told {key: string; text: string; level: number; start: number}

/** The names that are compared, level by level, with what each says. */
export class Names {
  readonly size: number; readonly levels: number[];
  /** For fields in whose names two words were put in the order of the others: these words. */
  readonly turned: Array<ReadonlyMap<number, string>> = [];
  /** The minus signs that were taken for hyphens, with the word that they stand at, for every field. */
  readonly hyphens: Array<ReadonlyArray<string | null>> = [];
  private readonly known = new Map<string, Mark[]>();
  private readonly fixed = new Map<number, ReadonlySet<string>>();
  private readonly ends = new Map<string, number>();
  private readonly shared = new Map<number, ReadonlySet<string>>();
  private readonly folders = new Map<number, Values>();
  private readonly echoed = new Map<string, ReadonlySet<string>>();
  /** The levels at which not all fields have the same folder. */
  private readonly varied: ReadonlySet<number>;
  /** What the names show about each other: beside `neg`, `pos` is no position; beside `t01`, `t10` is no time. */
  private readonly named: ReadonlySet<string>;
  constructor(readonly paths: ReadonlyArray<readonly string[]>) {
    this.size = paths.length;this.levels = [...Array(Math.max(0, ...paths.map(path => path.length - 1))).keys(), STEM];
    this.varied = new Set(this.levels.filter(level => paths.some((_, field) => this.at(level, field) !== this.at(level, 0))));
    this.named = shownBy(this.levels.map(level => paths.map((_, field) => this.at(level, field))));
  }
  at(level: number, field: number): string {const path = this.paths[field];return level === STEM ? path.at(-1) ?? "" : level < path.length - 1 ? path[level] : "";}
  marks(name: string): Mark[] {const own = this.known.get(name) ?? marksOf(name, this.named);this.known.set(name, own);return own;}
  /** The words of a name cut as the other names have them. */
  recut(name: string, compared: readonly Mark[]): void {this.known.set(name, [...this.marks(name).filter(({says}) => !COMPARED.has(says)), ...compared.filter(({says}) => COMPARED.has(says))].sort((a, b) => a.start - b.start));}
  living(): boolean {return [...this.named].some(isLiving) || this.paths.some(path => path.some(name => this.marks(name).some(({says, key}) => says === "word" && LIVING.test(key))));}
  /** What counts images in a name (Pos0, field 3), unless it is the same in all names. The count of a channel does not. */
  counts(level: number, field: number): Mark[] {
    const own = (name: string) => this.marks(name).filter(({says, name}) => says === "image" && name !== "channel"), key = (mark: Mark) => `${mark.name} ${mark.key}`;
    if (!this.fixed.has(level)) {
      const [first, ...rest] = [...new Set(this.paths.map((_, field) => this.at(level, field)))].map(name => new Set(own(name).map(key)));
      this.fixed.set(level, new Set([...first].filter(text => rest.every(other => other.has(text)))));
    }
    return own(this.at(level, field)).filter(mark => !this.fixed.get(level)!.has(key(mark)));
  }
  /** Whether every name of a level has a mark somewhere. */
  constant(level: number, mark: Mark): boolean {
    const saying = ({says, name, key}: Mark) => `${says} ${name} ${key}`;
    if (!this.shared.has(level)) {const [first, ...rest] = [...new Set(this.paths.map((_, field) => this.at(level, field)))].map(name => new Set(this.marks(name).map(saying)));this.shared.set(level, new Set([...first].filter(key => rest.every(other => other.has(key)))));}
    return this.shared.get(level)!.has(saying(mark));
  }
  /** The folders above a level, as a number for every field. */
  above(level: number): Values {
    const known = this.folders.get(level), own = known ?? numbered(this.paths.map((_, field) => this.levels.filter(other => other < level).map(other => this.at(other, field)).join("/")));
    this.folders.set(level, own);return own;
  }
  /** Whether a word of a name only repeats the folder above it: a folder that is not the same for all, and whose whole name is
   * in the name. */
  echoes(field: number, level: number, key: string): boolean {
    const name = this.at(level, field), place = `${level} ${this.above(level)[field]} ${name}`, known = this.echoed.get(place);
    if (known) return known.has(key);
    const said = new Set(this.marks(name).map(mark => mark.key)), folders = this.levels.filter(other => other < level && this.varied.has(other)).map(other => this.marks(this.at(other, field)).map(mark => mark.key));
    const own = new Set(folders.filter(above => above.every(word => said.has(word))).flat());
    this.echoed.set(place, own);return own.has(key);
  }
  /** Where the number at the end of a file name begins, which counts its images: nothing behind it differs between the names. */
  tail(field: number): number {
    const name = this.at(STEM, field), known = this.ends.get(name);
    if (known !== undefined) return known;
    const last = this.marks(name).findLast(mark => mark.says !== "none" && mark.says !== "lens" && mark.name !== "channel" && (isNumber(mark) || !this.constant(STEM, mark))), end = last && (isNumber(last) || last.says === "image") ? last.start : Infinity;
    this.ends.set(name, end);return end;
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
/** The compared marks of every different name of a level. */
type Lines = Map<string, Mark[]>;

/** Two neighbouring words that stand the other way round in the fewer of the names (ADAR_dsRNA, dsRNA_ADAR) are put in the
 * order of the others, unless that would put them in no order that another name has: `gfp A rfp B` and `gfp B rfp A` say two things.
 * Returns the names that were changed, with the two words as they are written there. */
function turn(lines: Lines, own: readonly string[]): Map<string, string> {
  const pairs = new Map<string, number>(), changed = new Map<string, string>(), pair = (a: Mark, b: Mark) => `${a.key}|${b.key}`;
  /** Words that stand twice in a name have a place each (SRRM2_FL Srrm2). */
  const neighbours = (marks: readonly Mark[]) => {
    const words = marks.filter(isWord), once = ({key}: Mark) => words.filter(word => word.key === key).length === 1;
    return words.slice(1).map((mark, index) => [words[index], mark] as const).filter(([a, b]) => once(a) && once(b));
  };
  const near = new Map([...lines].map(([name, marks]) => [name, neighbours(marks)]));
  for (const name of own) for (const [a, b] of near.get(name) ?? []) pairs.set(pair(a, b), (pairs.get(pair(a, b)) ?? 0) + 1);
  const spoken = new Map([...lines].map(([name, marks]) => [name, marks.filter(isWord).map(({key}) => key)])), holding = new Map<string, string[]>();
  for (const [name, all] of near) for (const [a, b] of all) holding.set(pair(a, b), [...holding.get(pair(a, b)) ?? [], name]);
  /** Whether a name with the words the other way round has them in the order that this one would get, with all else that both say. */
  const fits = (name: string, a: Mark, b: Mark) => {
    const own = spoken.get(name)!.map(key => key === a.key ? b.key : key === b.key ? a.key : key);
    return holding.get(pair(b, a))!.some(other => {const words = spoken.get(other)!, both = (all: readonly string[], beside: readonly string[]) => all.filter(key => beside.includes(key)).join("|");return both(own, words) === both(words, own);});
  };
  for (const [name, marks] of lines) {
    const found = near.get(name)!.find(([a, b]) => {const here = pairs.get(pair(a, b))!, other = pairs.get(pair(b, a)) ?? 0;return a.key !== b.key && (other > here || other === here && b.key < a.key) && other > 0 && fits(name, a, b);});
    if (!found) continue;
    const [a, b] = found;
    lines.set(name, marks.map(mark => mark === a ? b : mark === b ? a : mark));changed.set(name, name.slice(a.start, b.end));
  }
  return changed;
}

/** Names that end in a word with a number that counts and a letter (deep1a, deep1b, deep2a) are cut before the number; the
 * names of genes do not count (Wnt3a, Wnt5a) or have a number behind them (Rab1a_1). */
function lettered(lines: Lines): void {
  const parts = ({says, text}: Mark) => says === "word" ? /^(\D*\p{L})(\d+)[a-h]$/u.exec(text.normalize("NFKC")) : null, stems = new Map<string, Set<number>>(), other = new Set<string>();
  const users = new Map<string, number>();
  for (const marks of lines.values()) for (const key of new Set(marks.map(({key}) => key))) users.set(key, (users.get(key) ?? 0) + 1);
  for (const marks of lines.values()) marks.forEach((mark, at) => {
    const own = parts(mark);
    if (own && marks.slice(at + 1).some(({key}) => users.get(key) !== lines.size)) other.add(own[1]);
    if (own) stems.set(own[1], (stems.get(own[1]) ?? new Set()).add(Number(own[2])));
  });
  const several = [...stems].filter(([stem, values]) => values.size > 2 && !other.has(stem)), all = several.flatMap(([, values]) => [...values]), counted = new Set(all.length && Math.min(...all) < 2 && Math.max(...all) < 1.5 * new Set(all).size + 1 ? several.map(([stem]) => stem) : []);
  for (const [name, marks] of counted.size ? lines : []) lines.set(name, marks.flatMap((mark): Mark[] => {
    const own = parts(mark), at = mark.start + (own?.[1].length ?? 0);
    return own && counted.has(own[1]) ? [{...mark, text: mark.text.slice(0, own[1].length), end: at, key: spelt(own[1])}, {says: "number", text: mark.text.slice(own[1].length), start: at, end: mark.end, key: own[0].slice(own[1].length).toLowerCase().replace(/^0+(?=\d)/, ""), name: "", value: Number(own[2]), glued: true}] : [mark];
  }));
}
/** As many doses, clones or genes as one word is likely to have. */
const MOST = 6;
/** What was done to a gene: the number before it is part of the gene's name (ATG7 KO). */
const DONE = /^(?:c|d|t)?(?:ko|kd)$|^(?:wt|oe|null|mut(?:ants?)?|rnai|si|sh|sirna|flox(?:ed)?|fl|hets?|homo?|tg)$/;
/** With these words a number is that of a sample. */
const SAMPLE = /^(?:pat|sub|subj|id|cage|tube|tag|ear)$/;
/** Numbers written on to a word that belong to a name (ATG7, ATG13; yAT2487, yAT3110; PEGDA500, PEGDA700): they do not
 * count, are few, have no zeros before them, and each has several images. Those of samples are many, or CSL021 and WT710. Where one name
 * has a word with two numbers (gfp PATZ1 rfp PATZ2) they tell two things apart, also when they count. */
function called(lines: Lines, own: readonly string[], level: number): void {
  const number = (marks: readonly Mark[], at: number) => at > 0 && marks[at].says === "number" && marks[at].glued && /^\d+$/.test(marks[at].key) && marks[at - 1].says === "word" && /^\D{2,}$/.test(marks[at - 1].key) && !DONE.test(marks[at - 1].key) && !SAMPLE.test(marks[at - 1].key) && !isControl(marks[at - 1].text);
  const stems = new Map<string, {values: Map<string, number>; texts: string[]; genes: boolean; two: boolean}>(), names = level === STEM ? [...lines.keys()] : own;
  for (const name of names) lines.get(name)?.forEach((mark, at, marks) => {
    if (!number(marks, at)) return;
    const stem = stems.get(marks[at - 1].key) ?? {values: new Map<string, number>(), texts: [], genes: true, two: false}, behind = marks[at + 1];
    stem.two ||= marks.some((other, index) => number(marks, index) && marks[index - 1].key === marks[at - 1].key && other.key !== mark.key);
    stem.values.set(mark.key, (stem.values.get(mark.key) ?? 0) + 1);stem.texts.push(mark.text.normalize("NFKC"));stem.genes &&= behind?.says === "word" && DONE.test(behind.key);stems.set(marks[at - 1].key, stem);
  });
  const told = new Set([...stems].filter(([, {values, texts, genes, two}]) => values.size > 1 && (genes || values.size <= MOST && (two || !counting([...values.keys()].map(Number))) && !texts.some(text => /^0/.test(text)) && [...values.values()].every(count => count > 1))).map(([stem]) => stem));
  for (const [name, marks] of told.size ? lines : []) lines.set(name, marks.flatMap((mark, at): Mark[] => {
    if (number(marks, at) && told.has(marks[at - 1].key)) return [];
    const next = marks[at + 1];
    return next && number(marks, at + 1) && told.has(mark.key) ? [{...mark, text: name.slice(mark.start, next.end), end: next.end, key: mark.key + next.key}] : [mark];
  }));
}
/** A word that other names write in two or three pieces (lymphnode, lymph node; LerFLCvenus, Ler_FLCVenus) is cut as they do. */
function respelt(lines: Lines): void {
  const pieces = new Map<string, Mark[]>(), single = new Set([...lines.values()].flatMap(marks => marks.flatMap(({says, text}) => says === "word" ? [spelt(text)] : [])));
  for (const [name, marks] of lines) marks.forEach((first, from) => {
    let whole = spelt(first.text);
    // A letter alone is no word (flow A), and a sign is none either.
    const piece = (mark: Mark) => mark.name !== "letter" && spelt(mark.text) !== "";
    for (let to = from + 1; piece(first) && to < Math.min(marks.length, from + 5) && piece(marks[to]) && /^[ _.-]?$/.test(name.slice(marks[to - 1].end, marks[to].start)); to++) {
      whole += spelt(marks[to].text);
      if (single.has(whole) && !pieces.has(whole)) pieces.set(whole, marks.slice(from, to + 1));
    }
  });
  for (const [name, marks] of pieces.size ? lines : []) lines.set(name, marks.flatMap(mark => {
    const own = mark.says === "word" ? pieces.get(spelt(mark.text)) : undefined;
    let {start} = mark;
    return own && own.reduce((sum, {text}) => sum + text.length, 0) === mark.text.length ? own.map((piece, at) => {const end = start + piece.text.length, part = {...piece, text: name.slice(start, end), start, end, glued: at > 0 || mark.glued};start = end;return part;}) : [mark];
  }));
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
  const [layout, ...apart] = layouts([row(columns, index => pairs.includes(index) ? index : -1), row(other, index => pairs[index])]);
  if (apart.length) return [...columns, ...other];
  const [a, b] = [0, 1].map(index => layout.rows[layout.names.indexOf(index)]);
  return a.map((token, at) => {
    const x = token && columns[token.start], y = b[at] && other[b[at].start];
    return x && y ? {...x, marks: x.marks.map((mark, field) => mark ?? y.marks[field])} : x ?? y!;
  });
}
/** A word stands at one place in all names. Where a name leaves out what stands beside it in the others (ZnO-PEEK beside
 * UV ZnO-PEEK, WT_dox beside WT) it is put where the most names can have it: nothing else stands there or between. */
function placed(columns: Column[]): Column[] {
  const places = new Map<string, Set<number>>();
  columns.forEach(({marks}, at) => {for (const mark of marks) if (mark?.says === "word") places.set(mark.key, (places.get(mark.key) ?? new Set()).add(at));});
  for (const [key, own] of places) {
    if (own.size < 2) continue;
    const has = (at: number, field: number) => columns[at].marks[field]?.says === "word" && columns[at].marks[field].key === key;
    const free = (from: number, to: number, field: number) => !columns.slice(Math.min(from + 1, to), Math.max(from, to + 1)).some(({marks}) => marks[field]);
    /** For a place the fields whose word can be put there, with the place where it is. */
    const moves = (to: number) => columns[to].marks.flatMap((_, field) => [...own].filter(from => from !== to && !has(to, field) && has(from, field) && free(from, to, field)).slice(0, 1).map(from => ({from, field}))), held = (at: number) => columns[at].marks.filter((_, field) => has(at, field)).length;
    // Of places that are as good, the one where other names have another word (Ctrl beside Srrm2).
    const beside = (at: number) => columns[at].marks.filter((mark, field) => mark && !has(at, field)).length;
    const [best] = [...own].map(to => ({to, moved: moves(to), held: held(to), beside: beside(to)})).sort((a, b) => b.moved.length + b.held - a.moved.length - a.held || b.beside - a.beside || b.held - a.held || a.to - b.to);
    for (const {from, field} of best.moved) {columns[best.to].marks[field] = columns[from].marks[field];columns[from].marks[field] = null;}
  }
  return columns.filter(({marks}) => marks.some(mark => mark));
}
/** The names of a level laid over each other. Names with the same words and the same kinds of marks lie so at once. */
function laid(lines: Lines, own: readonly string[], level: number): Column[] {
  // A letter alone never lies over a number, and a set never over an experiment of the other names.
  const shapes = new Map<string, {marks: Mark[]; fields: number[]}>(), sort = (mark: Mark) => isCount(mark) || mark.name === "letter" ? mark.name : "number";
  own.forEach((name, field) => {
    const marks = lines.get(name);
    if (!marks?.length) return;
    const shape = marks.map(mark => mark.says === "word" ? `w${mark.key}` : mark.says === "amount" ? `a${mark.name}` : isNumber(mark) ? sort(mark) : mark.says).join("|"), known = shapes.get(shape);
    if (known) known.fields.push(field);else shapes.set(shape, {marks, fields: [field]});
  });
  const ways = [...shapes.values()], rows = ways.map(({marks}) => marks.map((mark, index): Token => ({kind: !isNumber(mark) ? "word" : sort(mark) === "number" ? "number" : "known", text: mark.says === "word" ? mark.key : mark.says === "amount" ? `\u0000${mark.name}` : mark.says === "side" ? "\u0001" : sort(mark) === "number" ? "0" : `\u0004${mark.name}`, start: index, end: index + 1, says: null})));
  const laidOver = layouts(rows).map(layout => layout.rows[0].map((_, at): Column => {
    const marks: Array<Mark | null> = new Array(own.length).fill(null);
    layout.rows.forEach((row, index) => {for (const field of ways[layout.names[index]].fields) if (row[at]) marks[field] = lines.get(own[field])![row[at].start];});
    return {level, at, kind: "word", marks, ids: [], last: false};
  }));
  // The number of a figure or a set that came to lie over words has a place of its own.
  const parted = (column: Column): Column[] => {
    const counts = column.marks.map(mark => mark && isCount(mark) ? mark : null), rest = column.marks.map(mark => mark && !isCount(mark) ? mark : null);
    return [counts, rest].filter(marks => marks.some(mark => mark)).map(marks => ({...column, marks}));
  };
  return laidOver.length ? placed(laidOver.reduce(joined).flatMap(parted)).map((column, at) => ({...column, at})) : [];
}

/** Whether all names have a letter at both places, never the same one, and have them the other way round as well. */
function changePlaces(a: Column, b: Column): boolean {
  const pairs = new Set<string>();
  for (const [field, own] of a.marks.entries()) {
    const other = b.marks[field];
    if (own?.name !== "letter" || other?.name !== "letter" || own.key === other.key) return false;
    pairs.add(`${own.key} ${other.key}`);
  }
  return [...pairs].every(pair => pairs.has(pair.split(" ").reverse().join(" ")));
}
/** Whether the numbers behind some words may count images or repeats. Something has to say so: every word has the same numbers, or several,
 * or they count on from one word to the next; or a word is there without a number as well, or a control has several. Else the number belongs
 * to the name: KO1 and KO2 beside WT, siCDK1 beside siNIN, IL2 beside IL6. */
function repeats(column: Column, before: Column, lines: ReadonlyArray<readonly Mark[] | undefined>): boolean {
  const words = new Set(before.marks.flatMap(mark => mark ? [mark.key] : [])), told = new Map<string, {numbers: Set<string>; bare: boolean}>(), marks = column.marks.filter(mark => mark !== null), glued = marks.every(mark => mark.glued);
  for (const line of lines) line?.forEach(({key}, at) => {
    if (!words.has(key)) return;
    const own = told.get(key) ?? {numbers: new Set<string>(), bare: false}, next = line[at + 1];
    if (isNumber(next) && column.marks.includes(next)) own.numbers.add(next.key);else own.bare = true;
    told.set(key, own);
  });
  const all = [...told].map(([key, own]) => ({key, ...own})), some = all.filter(({numbers}) => numbers.size);
  // Marks of their own (P1, #1), 07, and long numbers, which are those of samples.
  if (!some.length || marks.some(({says, text, value}) => says !== "number" || /^0\d/.test(text) || value > (glued ? 999 : 99))) return true;
  if (some.some(({key, numbers, bare}) => bare || numbers.size > MOST || numbers.size > 1 && isControl(key))) return true;
  // One word alone: an siRNA, a knockout of which each number has several images, or numbers that count nothing (IL2, IL6).
  if (all.length < 2) return !glued || !RNA.test(some[0].key) && (last(column, lines) || !DONE.test(some[0].key)) && counting([...some[0].numbers].map(Number));
  if (some.length < all.length) return false;
  const [first, ...rest] = some.map(({numbers}) => numbers), values = some.flatMap(({numbers}) => [...numbers].map(Number));
  return !glued || [...first].some(key => rest.every(other => other.has(key))) || some.every(({numbers}) => numbers.size > 1) || values.length > some.length && new Set(values).size === values.length && counting(values);
}
/** Whether no other number stands behind the ones of a column. */
const last = ({marks}: Column, lines: ReadonlyArray<readonly Mark[] | undefined>) => lines.every((line, field) => !line || !marks[field] || !line.slice(line.indexOf(marks[field]) + 1).some(isNumber));
/** The name of an siRNA begins with what it is. */
const RNA = /^(?:si|sh|sg)\p{L}/u;
/** Whether numbers or letters are the name of a condition, not a count. */
function named(column: Column, columns: readonly Column[], lines: ReadonlyArray<readonly Mark[] | undefined>): boolean {
  const marks = column.marks.filter(mark => mark !== null);
  if (marks.some(isCount)) return false;
  const letters = [...new Set(marks.filter(({name}) => name === "letter").map(({value}) => value))].sort((a, b) => a - b);
  // Two letters that change places behind their words are what each word stands beside: gfp A rfp B, gfp B rfp A.
  if (letters.length > 1 && columns.some(other => other !== column && changePlaces(column, other))) return true;
  // Two rows of a plate, one below the other, with the columns behind them: B_02, B_03, C_02, C_03.
  const behind = columns[column.at + 1];
  if (letters.length === 2 && letters[1] - letters[0] === 1 && letters[1] <= 16 && behind?.kind === "number" && column.marks.every((mark, field) => mark && isNumber(behind.marks[field]))) return false;
  // Letters that are not A, B, C are initials (C and T); cells kept flat and in three dimensions are 2D and 3D.
  if (letters.length > 1 && !(letters[0] === 1 && letters.at(-1) === letters.length || letters.length > 2 && letters.at(-1)! - letters[0] < letters.length + 1)) return true;
  if (distinct(column.ids.filter(Boolean)) === 2 && marks.every(({key}) => /^[23]d$/.test(key))) return true;
  const before = columns.slice(0, column.at).findLast(({kind}) => kind !== "number"), onto = marks.every(({glued}) => glued), values = marks.map(({value}) => value), count = counting(values);
  if (before && !repeats(column, before, lines)) return true;
  if (!before || column.level === STEM && columns.slice(column.at + 1).every(({kind, ids}) => kind !== "number" || !varies(ids))) return false;
  // A number written on to a word is part of it where it does not count (glr31, glr33, Cdk6). Longer numbers are those of
  // samples (KD0035).
  if (onto && !count && marks.every(({text}) => text.normalize("NFKC").replace(/\D/g, "").length < 3)) return true;
  // One that only some words have belongs to them (siCEP192 beside siCon; WT, KO1, KO2; Ctrl, LPS_10, LPS_100; Ctrl, drug A,
  // drug B), but a control that is counted was taken several times.
  const having = new Map<string, Set<boolean>>(), told = new Map<string, Set<string>>(), words = new Set(before.marks.flatMap(mark => mark ? [mark.key] : []));
  for (const line of lines) line?.forEach((mark, at) => {
    if (!words.has(mark.key)) return;
    const has = isNumber(line[at + 1]) && column.marks.includes(line[at + 1]);
    having.set(mark.key, (having.get(mark.key) ?? new Set()).add(has));
    if (has) told.set(mark.key, (told.get(mark.key) ?? new Set()).add(line[at + 1].key));
  });
  // Many numbers behind one word are those of samples.
  if ([...told.values()].some(({size}) => size > MOST)) return false;
  const own = [...having].filter(([, has]) => has.has(true));
  return own.length > 0 && own.length < having.size && (onto ? !values.includes(1) || !own.some(([key]) => isControl(key)) : (!count || letters.length > 1) && own.every(([, has]) => has.size === 1));
}

/** What the names of one level say, laid over each other. */
export function columnsOf(names: Names, level: number): Column[] {
  const own = names.paths.map((_, field) => names.at(level, field)), lines: Lines = new Map(own.filter(Boolean).map(name => [name, names.marks(name).filter(({says}) => COMPARED.has(says))]));
  const before = new Map(lines);
  // A minus says something only beside a plus; else it is a hyphen, unless it is what tells two names apart (_-Dox, __Dox).
  if (![...lines.values()].some(marks => marks.some(({name}) => name === "+"))) {
    const signed = new Map<string, string[]>();
    for (const [name, marks] of lines) {
      signed.set(name, marks.flatMap((mark, at) => {const beside = mark.name === "-" && (marks[at + 1]?.start === mark.end ? marks[at + 1] : marks[at - 1]?.end === mark.start ? marks[at - 1] : null);return beside ? [name.slice(Math.min(mark.start, beside.start), Math.max(mark.end, beside.end))] : [];}));
      lines.set(name, marks.filter(({name}) => name !== "-"));
    }
    const all = [...signed.values()], told = (text: string) => !all.every(own => own.includes(text));
    if (all.some(own => own.some(told))) names.hyphens.push(own.map(name => signed.get(name)?.filter(told).join(" ") || null));
  }
  lettered(lines);called(lines, own, level);respelt(lines);
  for (const [name, marks] of lines) if (marks.some((mark, at) => mark !== before.get(name)![at])) names.recut(name, marks);
  const changed = turn(lines, own), columns = laid(lines, own, level), byField = own.map(name => lines.get(name));
  if (changed.size) names.turned.push(new Map(own.flatMap((name, field) => changed.has(name) ? [[field, changed.get(name)!] as const] : [])));
  /** Words that every name has somewhere, and as often: names written in another way do not differ by them. */
  const often = (marks: readonly Mark[]) => {const own = new Map<string, number>();for (const {key} of marks) own.set(key, (own.get(key) ?? 0) + 1);return own;}, [first, ...rest] = [...lines.values()].map(often);
  const common = new Set(own.every(Boolean) && first ? [...first].filter(([key, count]) => rest.every(other => other.get(key) === count)).map(([key]) => key) : []);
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
  // So are times when there are very many of them.
  for (const {kind, marks, ids} of columns) if (level === STEM && kind === "amount" && distinct(ids) > Math.max(12, own.length / 6) && marks.every(mark => !mark || mark.name === "time")) ids.fill(0);
  const numbers = columns.filter(({kind, ids}) => kind === "number" && varies(ids)), counts = own.map((_, field) => names.counts(level, field));
  for (const column of numbers) if (!column.marks.every((mark, field) => !mark || counts[field].some(({end}) => end <= mark.start)) && named(column, columns, byField)) column.kind = "word";
  // The last number of a name counts its images, unless the name says which number does (series 3).
  const settled = joint(names.size, ...columns.filter(({kind}) => kind !== "number").map(({ids}) => ids)), free = numbers.filter(({kind, ids}) => kind === "number" && !follows(ids, settled));
  if (level === STEM) for (const column of free) {
    const given = column.marks.flatMap((mark, field) => mark ? [{start: mark.start, field}] : []);
    column.last = given.filter(({start, field}) => !counts[field].length && start >= names.tail(field) && !free.some(({marks}) => marks[field] && marks[field].start > start)).length > 0.9 * given.length;
  }
  return columns;
}

/** Whether a place only says again what the folders above it say. Where some files of a folder leave it out, the others
 * must repeat the whole name of the folder (Scr_Cy/Scr_Cy_1 beside Scr_Cy/2); else it is what tells them apart. */
export function repeated({level, kind, marks, ids}: Column, names: Names): boolean {
  if (kind === "number") return false;
  const given = [...marks.keys()].filter(field => marks[field]), paths = names.above(level), without = new Set([...marks.keys()].filter(field => !marks[field]).map(field => paths[field]));
  const folders = new Map<number, Set<string>>();
  return given.every(field => {
    const path = paths[field], own = folders.get(path) ?? new Set(names.levels.filter(other => other < level).flatMap(other => names.marks(names.at(other, field)).map(mark => mark.key)));
    folders.set(path, own);return own.has(marks[field]!.key) && (!without.has(path) || names.echoes(field, level, marks[field]!.key));
  }) && follows(given.map(field => ids[field]), given.map(field => paths[field]));
}
