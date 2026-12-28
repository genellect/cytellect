/**
 * Compares the names of files chosen together: which parts of them change, and which stay the same.
 *
 * Every name is cut where letters, digits and separators meet, and the names that are written alike are laid over each
 * other, column by column. A stretch that changes between them is a *part*: a well, a site, a time, a colour. Which
 * part is the colour is not decided here (name-reading.ts); no rule about one microscope is needed to find the parts, so
 * names nobody has looked at are compared the same way.
 */
import {UNIT, isControl, isWavelength, wordKind, type WordKind} from "./channel-words";

/** Where a stretch of a text begins and ends. */
export type Range = [start: number, end: number];
/** A stretch of the file name (`level` 0) or of one of its folders (1: the one the file lies in). */
export interface Cut {level: number; range: Range | null}

/** A stretch of a name. `between` stands between words and numbers; `id` is a GUID, different in every file. */
export interface Token {kind: "word" | "number" | "known" | "between" | "id"; text: string; start: number; end: number; says: WordKind | null}

const GUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|(?<![\p{L}\d])[0-9a-f]{32}(?![\p{L}\d])/giu;
/** Japanese words end where Latin letters begin (対照DAPI), not at a mark that is stored apart from its kana (macOS, half width).
 * Digits are those of every script, also circled ones. */
const JAPANESE = "\\p{Script=Han}\\p{Script=Hiragana}\\p{Script=Katakana}\u30fc\u3099\u309a", RUN = new RegExp(`[${JAPANESE}]+|(?:(?![${JAPANESE}])[\\p{L}\\p{M}])+|[\\p{Nd}\\p{No}]+|[^\\p{L}\\p{M}\\p{Nd}\\p{No}]+`, "gu");
/** The same for the letters of English, which is much quicker. */
const PLAIN = /^[ -~]*$/, PLAIN_RUN = /[A-Za-z]+|\d+|[^A-Za-z\d]+/g;
/** The counts that NIS-Elements writes on to a title: nucleiz001c1, WTxy02c1. A `t` may be the end of the title (Set1c1). */
const WRITTEN_ON = /(?<=\p{L}{2})(?:xy|z)\d+(?:(?:xy|[tzc])\d+)+(?![\p{L}\d])/giu;
/** The separators of a name, also those of full width. */
export const GAP = "-_ .\uff0d\uff3f\uff0e\u3000";
const HYPHENS = /[-\uff0d]/g, BETWEEN = /[^\p{L}\p{M}\p{Nd}\p{No}]+/gu, SPACE = /^[_ .\uff3f\uff0e\u3000]$/;
/** A name with the signs of its words set apart from the hyphens between them, which are written as U+2212: a sign stands in
 * front of a number (_-1), on one side of a word (-Dox_1, Dox-_1), alone in brackets or at an end of the name ((-), -_1), or
 * beside another one (-_-_1, +_-_1). Behind a title it may be written for a hyphen (Fig3C- GFP); then it stays with the title,
 * alike in all names. Every place in the text stays the same. */
export function signed(text: string): string {
  if (text.search(HYPHENS) < 0) return text;
  return text.replace(BETWEEN, (run, from: number) => {
    const count = run.match(HYPHENS)?.length ?? 0, left = from > 0, right = from + run.length < text.length;
    if (!count) return run;
    const minus = () => run.replace(HYPHENS, "\u2212");
    // Two in front of a name are what a separator leaves (--W00001).
    if (count === run.length) return right && (left || count > 1) ? run : minus();
    // Two signs with something between them are those of a genotype, as two at the start are (--_1); a dash of two hyphens (WT -- DAPI) is none.
    if (count + (run.match(/\+/g)?.length ?? 0) > 1) return run.includes("+") || !/[-\uff0d]{2}/.test(run) || (left || /^[-\uff0d]/.test(run)) && /^[-\uff0d]/.test(run) !== (right && /[-\uff0d]$/.test(run)) ? minus() : run;
    const at = run.search(HYPHENS), before = run[at - 1], after = run[at + 1];
    const behind = !at && (!after || SPACE.test(after) || after === ")"), front = at === run.length - 1 && (!before || SPACE.test(before) || before === "(");
    return behind || front || before === "(" && after === ")" ? minus() : run;
  });
}
/** Letters, digits and signs of full width as the ordinary ones, one for one. */
const ordinary = (text: string) => PLAIN.test(text) ? text : Array.from(text, char => {const own = char.normalize("NFKC");return own.length === char.length ? own : char;}).join("");
/** Where a word written in one piece may hold two: `controlDAPI`, `ERSyto`, `DAPIMerge`. */
const HUMP = /(?<=\p{Ll})(?=\p{Lu})|(?<=\p{Lu})(?=\p{Lu}\p{Ll})/u;
const letters = (text: string) => /^[A-Za-z]/.test(text) || /^\p{L}/u.test(text), digits = (text: string) => /^\d/.test(text) || /^[\p{Nd}\p{No}]/u.test(text);

/** The words of a name written in one piece, when one of them names a colour; else the piece as it is. */
function wordsIn(run: string): string[] {
  if (wordKind(run)) return [run];
  const marked = /^(channel|chan|ch|wv)(.{2,})$/i.exec(run);
  if (marked && wordKind(marked[2])) return [marked[1], marked[2]];
  const upper = /^(\p{Lu}{3,})(\p{Ll}{2,})$/u.exec(run);
  if (upper && wordKind(upper[1])) return [upper[1], upper[2]];
  // Two words in capitals: a dye, or a condition and a protein (WTDAPI, KOGFP).
  const colour = (word: string) => wordKind(word) === "dye" || wordKind(word) === "protein";
  if (/^\p{Lu}+$/u.test(run)) for (let at = 2; at < run.length - 1; at++) {
    const pair = [run.slice(0, at), run.slice(at)];
    if (pair.some(word => word.length > 3 && wordKind(word) === "dye") || pair.some(isControl) && pair.some(colour)) return pair;
  }
  const humps = run.split(HUMP);
  for (let length = humps.length - 1; length > 0; length--) for (let from = 0; from + length <= humps.length; from++) {
    const word = humps.slice(from, from + length).join(""), says = wordKind(word);
    if (word.length > 2 && (says === "dye" || says === "protein" || says === "composite")) {
      return [humps.slice(0, from).join(""), word, humps.slice(from + length).join("")].filter(Boolean);
    }
  }
  return [run];
}

/** What was cut already, for as long as one selection is read: folders come again with every file, words in every name, and
 * most names are looked at several times. */
const WORDS = new Map<string, readonly string[]>(), CUT = new Map<string, readonly Token[]>(), PATHS = new Map<string, Path>();
/** Forgets the names that were cut. */
export function forgetNames() {WORDS.clear();CUT.clear();PATHS.clear();}
function remembered<Made>(made: Map<string, Made>, text: string, make: (text: string) => Made): Made {
  let own = made.get(text);
  if (own === undefined) {own = make(text);made.set(text, own);}
  return own;
}
/** The stretches of a name. Their texts are read in ordinary letters and with signs; what is shown is cut out of the name. */
export const tokens = (name: string): readonly Token[] => remembered(CUT, name, text => cutUp(signed(ordinary(text))));

/** A path: its folders, the name of the file without its ending, and the ending. */
export interface Path {folders: readonly string[]; stem: string; ending: string}
const EXTENSION = /\.(?:ome\.(?:tiff?|btf|tf[28])|tiff?|btf|tf[28]|bmp|dib|png|jpe?g|jp2|gif|webp|stk|c01)$/i;
export const splitPath = (path: string): Path => remembered(PATHS, path, () => {
  const folders = path.replaceAll("\\", "/").split("/").filter(Boolean), name = folders.pop() ?? "", ending = EXTENSION.exec(name)?.[0] ?? "";
  return {folders, stem: name.slice(0, name.length - ending.length), ending};
});

/** A stretch of letters, of digits, or of what stands between them: `gap` where a name of several pieces may have it. */
interface Run {text: string; start: number; is: "letters" | "digits" | "gap" | "sign"}
function runsIn(text: string, from: number): Run[] {
  const runs: Run[] = [], first = from, counts = /[yz]\d+[tzcx]y?\d/i.test(text) ? new Set(Array.from(text.matchAll(WRITTEN_ON), ({index}) => first + index)) : null;
  for (const [piece] of text.matchAll(PLAIN.test(text) ? PLAIN_RUN : RUN)) {
    const is = letters(piece) ? "letters" : digits(piece) ? "digits" : piece === "_" || piece === " " || piece === "-" ? "gap" : "sign";
    const cut = counts && is === "letters" ? Array.from(piece, (_, index) => index).find(index => index && counts.has(from + index)) : undefined, words = cut === undefined ? [piece] : [piece.slice(0, cut), piece.slice(cut)];
    for (const word of is === "letters" ? words.flatMap(own => remembered(WORDS, own, wordsIn)) : words) {runs.push({text: word, start: from, is});from += word.length;}
  }
  return runs;
}
/** The longest name of several pieces that begins with a word: Cy3, Alexa Fluor 488, Hoechst 33342, Texas Red. */
function known(name: string, runs: readonly Run[], index: number): {taken: number; says: WordKind | null} {
  const {text, start} = runs[index];
  let last = index;
  while (last < runs.length - 1 && last < index + 4 && runs[last + 1].is !== "sign" && (runs[last + 1].is !== "gap" || text.length > 1)) last++;
  for (; last > index; last--) {
    const own = runs[last], apart = runs[last - 1].is === "gap";
    // A letter set apart belongs to what follows, when the name is complete without it: BF_p53 is no BFP, Overlay_S no plural.
    if (own.is === "gap" || apart && own.is === "letters" && own.text.length < 2 && wordKind(name.slice(start, runs[last - 1].start))) continue;
    const says = wordKind(name.slice(start, own.start + own.text.length));
    if (!says) continue;
    // Behind a name that is complete a number is a part of its own: a laser line (DAPI-405), an amount (Cy5-5uM), or the count
    // of an image (Cy3_5, SYTO_13). Where it is none of these the other names say so (name `parts`). Not so in the names that
    // are written with it: Alexa 488, Hoechst 33342.
    if (apart && own.is === "digits" && own.text.length < 5 && !(isWavelength(own.text) && /^alexa/i.test(text)) && wordKind(name.slice(start, runs[last - 1].start))) continue;
    return {taken: last - index + 1, says};
  }
  return {taken: 1, says: wordKind(text)};
}
function cutUp(name: string): Token[] {
  const result: Token[] = [];
  const add = (kind: Token["kind"], text: string, start: number, says: WordKind | null = null) => result.push({kind, text, start, end: start + text.length, says});
  const stretch = (from: number, to: number) => {
    const runs = runsIn(name.slice(from, to), from);
    for (let index = 0; index < runs.length;) {
      const {text, start, is} = runs[index], next = runs[index + 1], after = runs[index + 2];
      // An amount with a point in it is one number (0.5uM, 1.5h).
      if (is === "digits" && next?.text === "." && after?.is === "digits" && (text === "0" || UNIT.test(runs[index + 3]?.text ?? ""))) {add("number", `${text}.${after.text}`, start);index += 3;continue;}
      const {taken, says} = is === "letters" ? known(name, runs, index) : {taken: 1, says: null}, end = runs[index + taken - 1], whole = name.slice(start, end.start + end.text.length);
      // A short word glued to a number counts something (TL0, td1): it is not a kind of light.
      if (says && !(says === "light" && whole.length < 3 && runs[index + taken]?.is === "digits")) {add("known", whole, start, says);index += taken;continue;}
      // `C=0` counts like `C0`: the sign between the marker and its number is no separator.
      if (!(text === "=" && result.at(-1)?.kind === "word" && next?.is === "digits")) add(is === "letters" ? "word" : is === "digits" ? "number" : "between", text, start);
      index++;
    }
  };
  let at = 0;
  if (name.length > 31) for (const match of name.matchAll(GUID)) {stretch(at, match.index);add("id", match[0], match.index);at = match.index + match[0].length;}
  stretch(at, name.length);
  return result;
}

/** Names written alike, laid over each other: `rows[r][c]` is the token of name r in column c, null where it has none. */
export interface Layout {names: number[]; rows: ReadonlyArray<ReadonlyArray<Token | null>>}
interface Column {kind: Token["kind"]; texts: Set<string>; markers: Set<string>}

const textKind = (kind: Token["kind"]) => kind === "known" ? "word" : kind;
const TEXTS = 64;
function describe(rows: ReadonlyArray<ReadonlyArray<Token | null>>): Column[] {
  return rows[0].map((_, index) => {
    const column: Column = {kind: "word", texts: new Set(), markers: new Set()};
    for (const row of rows) {
      const token = row[index], before = row[index - 1];
      if (!token) continue;
      column.kind = column.kind === "known" || token.kind === "known" ? "known" : token.kind;
      if (column.texts.size < TEXTS) column.texts.add(token.text.toLowerCase());
      if (token.kind === "number" && column.markers.size < TEXTS) column.markers.add(before && textKind(before.kind) === "word" ? before.text.toLowerCase() : "");
    }
    return column;
  });
}
const meet = (a: Set<string>, b: Set<string>) => {const [few, many] = a.size < b.size ? [a, b] : [b, a];for (const text of few) if (many.has(text)) return true;return false;};
/** How well two columns fit. Words never lie over numbers; the same text or the same marker (s1 over s2) holds best. */
function fit(a: Column, b: Column): number {
  if (textKind(a.kind) !== textKind(b.kind)) return -Infinity;
  if (a.kind === "between") return meet(a.texts, b.texts) ? 1 : 0.4;
  if (a.kind === "id") return 3;
  if (a.kind === "number") return (meet(a.markers, b.markers) ? a.markers.has("") && b.markers.has("") ? 1.2 : 2.5 : 0.4) + (meet(a.texts, b.texts) ? 0.6 : 0);
  if (meet(a.texts, b.texts)) return 3;
  return a.kind === "known" && b.kind === "known" ? 2 : a.kind === "known" || b.kind === "known" ? 0.6 : 0.3;
}
/** What a column costs that the other side has not: little behind another one of these, as a word of many pieces may stand in
 * the place of a short one (H3K4me3 over DAPI). */
const LEFT_OUT = -0.4, LEFT_TOO = -0.1;

/** The best scores of the first i columns of `a` and j of `b`, in one row for each i, by what stands at the end: two laid over each other, one of
 * `a` alone, or one of `b`. Names that everybody writes in another way are compared by the thousand, so this is written for speed. */
function scoresOf(a: readonly Column[], b: readonly Column[]): {width: number; ends: readonly [over: Float64Array, left: Float64Array, right: Float64Array]} {
  const width = b.length + 1, size = (a.length + 1) * width, over = new Float64Array(size), left = new Float64Array(size), right = new Float64Array(size);
  for (let i = 0, at = 0; i <= a.length; i++) for (let j = 0; j < width; j++, at++) {
    const both = i && j ? Math.max(over[at - width - 1], left[at - width - 1], right[at - width - 1]) : -Infinity;
    over[at] = both > -Infinity ? both + fit(a[i - 1], b[j - 1]) : at ? -Infinity : 0;
    left[at] = i ? Math.max(over[at - width] + LEFT_OUT, left[at - width] + LEFT_TOO, right[at - width] + LEFT_OUT) : -Infinity;
    right[at] = j ? Math.max(over[at - 1] + LEFT_OUT, left[at - 1] + LEFT_OUT, right[at - 1] + LEFT_TOO) : -Infinity;
  }
  return {width, ends: [over, left, right]};
}
const scoreOf = (a: readonly Column[], b: readonly Column[]) => Math.max(...scoresOf(a, b).ends.map(scores => scores.at(-1)!));
/** Lays the columns `b` over the columns `a`: for each step the column of each side, or null where one has none. */
function overlay(a: readonly Column[], b: readonly Column[]): Array<[number | null, number | null]> {
  const {width, ends} = scoresOf(a, b), last = ends.map(scores => scores.at(-1)!), steps: Array<[number | null, number | null]> = [];
  /** What stood before a column that ends so. */
  const before = (end: number, at: number) => {
    let found = 0, most = -Infinity;
    for (const other of [0, 1, 2]) {const score = ends[other][at] + (end ? other === end ? LEFT_TOO : LEFT_OUT : 0);if (score > most) [most, found] = [score, other];}
    return found;
  };
  for (let i = a.length, j = b.length, end = last.indexOf(Math.max(...last)); i || j;) {
    const other = before(end, (end === 2 ? i : i - 1) * width + (end === 1 ? j : j - 1));
    steps.push([end === 2 ? null : --i, end === 1 ? null : --j]);end = other;
  }
  return steps.reverse();
}

/** Numbers of one length written without a gap may hold several counts (001001003): they are cut where they change, each
 * count with the zeros it begins with. A number that changes without such zeros (a time, 101503) stays whole. */
function cutLongNumbers(rows: ReadonlyArray<readonly Token[]>): ReadonlyArray<readonly Token[]> {
  const cuts = new Map<number, number[]>();
  for (let index = 0; index < rows[0].length; index++) {
    const first = rows[0][index], length = first.text.length;
    if (first.kind !== "number" || length < 6 || rows.some(row => row[index].text.length !== length)) continue;
    const varies = Array.from({length}, (_, at) => rows.some(row => row[index].text[at] !== first.text[at])), points = new Set<number>();
    for (let at = 0, free = 0; at < length; at++) {
      if (!varies[at] || at && varies[at - 1]) continue;
      let from = at, to = at;while (to < length && varies[to]) to++;
      while (from > free && first.text[from - 1] === "0") from--;
      if (rows.some(row => row[index].text[from] === "0")) points.add(from);
      points.add(to);free = to;
    }
    const inside = [...points].filter(at => at > 0 && at < length);
    if (inside.length) cuts.set(index, [0, ...inside.sort((a, b) => a - b), length]);
  }
  return cuts.size ? rows.map(row => row.flatMap((token, index) => {
    const at = cuts.get(index);
    return at ? at.slice(1).map((end, part) => ({...token, text: token.text.slice(at[part], end), start: token.start + at[part], end: token.start + end})) : [token];
  })) : rows;
}

/** How much of a name has to fit for it to be laid over others: less where both are set apart by the same separators, as one
 * word may be cut into many pieces (GFP_H3K4me1 over GFP_DAPI). And how many ways of writing are compared with each other: in
 * a folder of names that are nearly all written differently there is little to compare, and less the longer they are (sentences). */
const ALIKE = 0.45, SPACED_ALIKE = 0.25, WAYS = 48, CELLS = 60_000;
interface Way {names: number[]; rows: ReadonlyArray<readonly Token[]>; columns: Column[]; own: number; gaps: string}

/** Lays names over each other, each given as its stretches. Names cut into the same kinds of stretches lie over each other at
 * once. The others follow from the most alike to the least, and names that fit nowhere start a layout of their own. `whole`: only
 * whether one layout holds all of them is asked, and the second one ends the search. */
export function layouts(cut: ReadonlyArray<readonly Token[]>, whole = false): Layout[] {
  const shapes = new Map<string, number[]>();
  cut.forEach((row, index) => {const shape = row.map(token => token.kind[0]).join(""), members = shapes.get(shape);if (members) members.push(index);else shapes.set(shape, [index]);});
  const ways: Way[] = [...shapes.values()].sort((a, b) => b.length - a.length).map(members => {
    const rows = cutLongNumbers(members.map(index => cut[index])), columns = describe(rows);
    return {names: members, rows, columns, own: columns.reduce((sum, column) => sum + fit(column, column), 0), gaps: rows[0].filter(token => token.kind === "between").map(token => token.text).join("\u0000")};
  });
  // A long word in the place of a short one (A01_H3K9me3, A01_actin) does not make two names different.
  const share = (a: Way, b: Way) => a.own && b.own ? scoreOf(a.columns, b.columns) / Math.min(a.own, b.own) / (a.gaps === b.gaps ? SPACED_ALIKE : ALIKE) : 0;
  const result: Layout[] = [], waiting = new Set(ways);
  while (waiting.size) {
    const [first] = waiting;
    waiting.delete(first);
    let layout: Layout = {names: [...first.names], rows: first.rows}, columns = first.columns;
    let cells = 0;
    const near = new Map([...waiting].slice(0, WAYS).filter((way, at) => (cells += first.columns.length * way.columns.length) < CELLS || at < 3).map(way => [way, share(first, way)]));
    for (;;) {
      const next = [...near.entries()].filter(([way, value]) => waiting.has(way) && value >= 1).sort((a, b) => b[1] - a[1])[0]?.[0];
      if (!next) break;
      const steps = overlay(columns, next.columns);
      waiting.delete(next);
      layout = {names: [...layout.names, ...next.names], rows: [...layout.rows.map(row => steps.map(([a]) => a === null ? null : row[a])), ...next.rows.map(row => steps.map(([, b]) => b === null ? null : row[b]))]};
      columns = describe(layout.rows);
      for (const [way, value] of near) if (waiting.has(way)) near.set(way, Math.max(value, share(next, way)));
    }
    result.push(layout);
    if (whole && result.length > 1) break;
  }
  return result;
}

/** The layout that holds all names, or null. */
export function layoutOfAll(cut: ReadonlyArray<readonly Token[]>): Layout | null {const [first, ...others] = layouts(cut, true);return others.length ? null : first;}

/** A part: neighbouring columns that change together, and with a number the marker that says what it counts. */
export interface Part {from: number; to: number; marker: number | null}
const cell = (row: ReadonlyArray<Token | null>, part: Part): Token[] => row.slice(part.from, part.to + 1).filter(token => token !== null);
/** The stretch of a name that a part covers, without its marker; null where the name has none. */
export function span(row: ReadonlyArray<Token | null>, part: Part): {start: number; end: number} | null {
  const own = cell(row, part).filter((token, index, all) => token.kind !== "between" || index > 0 && index < all.length - 1);
  return own.length ? {start: own[0].start, end: own.at(-1)!.end} : null;
}

/** The parts of a layout that change, from left to right. A word that only some names have goes with the word beside it
 * when that word says whether it is there (TUBB + 3, vsvg- + cfp). */
export function parts(names: readonly string[], layout: Layout): Part[] {
  const {rows} = layout, text = (row: number, part: Part) => {const at = span(rows[row], part);return at ? names[layout.names[row]].slice(at.start, at.end) : "";};
  const kindOf = (index: number) => rows.find(row => row[index])?.[index]?.kind ?? "between";
  const changes = (index: number) => {const first = rows[0][index]?.text ?? null;return rows.some(row => (row[index]?.text ?? null) !== first);};
  let result: Part[] = [];
  for (let index = 0; index < (rows[0]?.length ?? 0); index++) {
    const kind = kindOf(index);
    if (kind === "between" || kind === "id" || !changes(index)) continue;
    const before = index && kind === "number" ? rows.every(row => !row[index] || row[index - 1] && textKind(row[index - 1]!.kind) === "word" && row[index - 1]!.text.toLowerCase() === (rows.find(value => value[index])![index - 1]?.text.toLowerCase())) : false;
    result.push({from: index, to: index, marker: before ? index - 1 : null});
  }
  const optional = (part: Part) => rows.some(row => !cell(row, part).length);
  /** Whether the text of `owner` says, name by name, whether `part` is there. */
  const settles = (owner: Part, part: Part) => {
    const there = new Map<string, boolean>();let some = false;
    for (let row = 0; row < rows.length; row++) {const key = text(row, owner), has = cell(rows[row], part).length > 0;
      if (there.has(key) && there.get(key) !== has) return false;
      there.set(key, has);some ||= has;}
    return some && there.size > 1;
  };
  const worded = (part: Part) => rows.some(row => cell(row, part).some(token => textKind(token.kind) === "word"));
  const beside = (a: Part, b: Part) => rows.every(row => row.slice(a.to + 1, b.from).every(token => !token || token.kind === "between"));
  /** Whether what a part has is written on to what stands on its other side (0h_green: h goes with 0, not with green). */
  const taken = (part: Part, side: 1 | -1) => rows.some(row => {
    const own = row.slice(part.from, part.to + 1).some(Boolean), next = side < 0 ? row.slice(0, part.from).findLast(Boolean) : row.slice(part.to + 1).find(Boolean);
    return own && !!next && next.kind !== "between";
  });
  /** Whether something stands between two parts in a name that has both. */
  const across = (a: Part, b: Part) => rows.some(row => row.slice(a.to + 1, b.from).some(token => token?.kind === "between") && cell(row, a).length > 0 && cell(row, b).length > 0);
  for (let again = true; again;) {
    again = false;
    for (let index = 0; index + 1 < result.length && !again; index++) {
      const [a, b] = [result[index], result[index + 1]];
      if (!beside(a, b)) continue;
      const apart = across(a, b);
      if (optional(b) && worded(a) && !(apart && taken(b, 1)) && settles(a, b) || optional(a) && worded(b) && !(apart && taken(a, -1)) && settles(b, a)) {
        result = [...result.slice(0, index), {from: a.from, to: b.to, marker: a.marker}, ...result.slice(index + 2)];again = true;
      }
    }
  }
  return result;
}
export const partTokens = cell;
