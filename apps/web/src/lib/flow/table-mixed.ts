/**
 * What stands together in one group although the researcher's table or the names of the files tell it apart.
 *
 * A mean hides what was put together. So every difference among the images of one group that is known either divides them, or it is told by
 * its values (`DMSO`, `Wort`, `BrefA`), and one press divides by it. No column is passed over because nobody knows its heading. A
 * difference goes without a word for five reasons alone (`Silent`), and `silentOf` is the only place that gives one.
 */
import {ACQUISITION} from "../workspace/channel-words";
import {counting, holders, joint, numbered} from "../workspace/experiment-columns";
import {placesOf} from "../workspace/experiment-reading";
import {inOrder} from "./group-order";
import {running, spelling, type Said, type Table, type TableColumn, type Use} from "./table";
import {dayIn} from "./table-key";
import {areConditions, areMarks, isCount, isEmpty, isGrade, isHome, isHowMany, isImage, isName, needsHeader, withHeader} from "./table-words";
import {wellIn} from "./wells";

/** It names the image, the animal or the experiment, or a place in the dish or on the slide; or it was measured. */
export type Silent = "image" | "animal" | "run" | "place" | "measured";

/** A column of the table, or one place among the words of its cells; or one place in the names. */
export type Source = {column: number; part?: number} | {name: number};
export const sameSource = (a: Source, b: Source) => JSON.stringify(a) === JSON.stringify(b);
/** What one source says of every image: a column of the table, or what the names had said. */
export interface Known {
  from: Source;
  /** For every image the number of its value; 0 where nothing is said, -1 where nobody knows (its rows contradict each other). */
  of: readonly number[];
  /** What the values are called, by their number. */
  texts: ReadonlyMap<number, string>;
  /** What stands above them, for values that say nothing alone (yes, no; 4, 30). */
  header: string;
  silent: Silent | null;
  /** The least is told first: what was done to the cells, then words nobody knows, the names, numbers, remarks, stains, and what
   * hardly two images have in common. */
  rank: number;
}
/** A difference among the images of one group. */
export interface Mixed {
  from: Known["from"]; rank: number;
  /** What stands above it; where nothing does, that the names of the files differ, or the values of a column. */
  name: string;
  /** As it is told: 「DMSO・Wort・BrefA」, 「0.1・1・10 µM」, 「KO yes・no」. */
  text: string;
  /** What the parts are called when it divides, by their number; `none` for the images of which it says nothing. */
  labels: ReadonlyMap<number, string>; none: string;
  of: ReadonlyMap<string, number>;
}

/** As many values as are all told, and as many as are told first of more. */
export const ALL = 6;
const FIRST = 3;
/** A name that is longer is cut: what the values share says nothing. */
const LONG = 30;
const natural = (cell: string) => cell.normalize("NFKC").trim();

/* ---- What a column of the table says ---- */

const share = (cells: readonly string[], is: (cell: string) => boolean) => cells.filter(is).length / Math.max(1, cells.length);
/** Whether every unit has a value of its own: its other name, or the day on which it was born. */
function ownOfUnit(of: readonly number[], units: ReadonlyArray<string | null>): boolean {
  const pairs = new Set<string>(), values = new Set<number>(), known = new Set<string>();
  of.forEach((value, image) => {const unit = units[image];if (value > 0 && unit !== null) {pairs.add(`${unit} ${value}`);values.add(value);known.add(unit);}});
  return known.size > 2 && pairs.size === known.size && values.size > 0.8 * known.size;
}
/** The reason for which a column may differ within a group and is not told; null when it has to be. */
export function silentOf({header, meaning, key}: TableColumn, said: Said, units: ReadonlyArray<string | null>): Silent | null {
  const {ids, texts, numeric, measured, distinct, answers} = said, size = ids.length, given = [...new Set(texts.filter(Boolean))], done = meaning === "group" || meaning === "time" || meaning === "dose";
  if (distinct > 0.9 * size && size > 4 && !(done && !numeric) || isImage(header) && distinct > 0.5 * size) return "image";
  // The cells of a picture that were measured: 01-01, 01-02, 02-01.
  if (/^\W*cells?\W*$/i.test(header) && running(texts)) return "image";
  // Numbers that were counted or measured. 0 and 1 are an answer, and a grade is given.
  // Under a word that nobody knows only what nearly every image has for itself is a measurement: twelve doses are none.
  const many = meaning === null ? distinct > 8 && distinct > 0.25 * size : measured && meaning !== "stain";
  if (numeric && !answers && (many || meaning === "value" && !isGrade(header) || !done && meaning !== "note" && isHowMany(header))) return "measured";
  if (meaning === "run" && share(given, cell => isCount(cell) || dayIn(cell) !== null) > 0.8 || share(given, cell => dayIn(cell) !== null) > 0.8) return "run";
  if (isHome(header) || meaning === null && share(given, cell => wellIn(cell) !== null) > 0.8) return "place";
  if (meaning === "below" && share(given, cell => isName(cell) || isCount(cell)) > 0.5) return "place";
  if ((meaning === "animal" || meaning === "sample") && share(given, isName) > 0.5 || !done && ownOfUnit(ids, units)) return "animal";
  // A number that found the images, under a word that nobody knows, counts them; names without a word above them are those of samples.
  return !key || meaning !== null ? null : numeric ? "image" : header === "" && distinct > ALL && share(given, cell => /\d/.test(cell)) === 1 ? "animal" : null;
}
const RANK: Partial<Record<NonNullable<TableColumn["meaning"]>, number>> = {group: 0, time: 0, dose: 0, note: 5, value: 5};
/** The words in the cells of a table, taken apart once: they stay the same whatever its columns are used for. */
const parts = new WeakMap<readonly Said[], Map<number, ReturnType<typeof partsOf>>>();
/** What every column says of the images, but for those that divide them. */
export function toldByTable({columns}: Table, said: readonly Said[], uses: readonly Use[], units: ReadonlyArray<string | null>): Known[] {
  const taken = parts.get(said) ?? new Map<number, ReturnType<typeof partsOf>>();
  parts.set(said, taken);
  return columns.flatMap((column, at): Known[] => {
    if (uses[at] === "group" || uses[at] === "second") return [];
    const {ids, texts, tornAt, numeric, answers} = said[at], names = new Map<number, string>();
    ids.forEach((id, image) => {if (id && !names.has(id)) names.set(id, texts[image]);});
    const known = {from: {column: at} as const, of: ids.map((id, image) => tornAt.has(image) ? -1 : id), texts: names, header: column.header}, silent = silentOf(column, said[at], units);
    const rank = RANK[column.meaning!] ?? (numeric && !answers ? 4 : 1), inside = !(column.key && isImage(column.header)) && silent !== "measured" && silent !== "run" && names.size > ALL ? taken.get(at) ?? partsOf(known) : [];
    if (inside.length) taken.set(at, inside);
    return [{...known, silent, rank: silent === null && names.size > ALL && inside.length ? 9 : areConditions([...names.values()]) ? Math.min(rank, 0.5) : rank}, ...inside.filter(own => silent === null || own.silent !== null || areWords([...own.texts.values()])).map(own => ({...own, rank: likely(silent || !rank ? 3 : rank, [...own.texts.values()])}))];
  });
}
/** What was done to the cells is told before what only names a stain or a figure. */
const likely = (rank: number, values: readonly string[]) => areConditions(values) ? Math.min(rank, 0.5) : areMarks(values) ? rank + 3 : rank;
/** Of the names of samples, wells and images only words are told, no further codes. */
const areWords = (values: readonly string[]) => areConditions(values) || values.filter(value => /^\D{2,}$/.test(value)).length >= 0.5 * values.length;
/** Sentences and long names in the cells (`fig 3d WT VCAM1/CD31`, `P27_LN`) say several things: each place among their words is one. */
function partsOf({from, of, texts, header}: Omit<Known, "silent" | "rank" | "from"> & {from: {column: number}}): Array<Omit<Known, "rank">> {
  if ([...texts.values()].filter(text => (text.match(/\p{L}{2,}/gu) ?? []).length > 1 || /\p{L}{2,}/u.test(text) && /\d/.test(text)).length < 0.5 * texts.size) return [];
  // Whatever row came first, the same words are taken apart in the same way.
  return placesOf([...texts].sort((a, b) => a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0).map(([id, text]) => ({id: `${id}`, paths: [text.replace(/[\\/]+/g, " ")]}))).flatMap(({kind, before, of: places}, part): Array<Omit<Known, "rank">> => {
    const values = numbered([...places.values()]), names = [...places.values()], ids = new Map([...places.keys()].map((id, at) => [Number(id), values[at]])), size = new Set(values).size;
    // What nearly every cell has for itself is its name; a number says something behind a word alone.
    return kind === "number" && !before || size > 0.5 * texts.size && size > ALL ? [] : [{from: {...from, part}, silent: kind === "animal" || kind === "run" ? kind : null, header: before || header, of: of.map(id => id > 0 ? ids.get(id) ?? 0 : id), texts: new Map(values.map((value, at) => [value, names[at]]))}];
  });
}

/* ---- What the names had said ---- */

/** What the names, or whoever divided the images before the table came, said of every image: the group, the level of the further
 * difference, and then whatever else differs among the names, words or marks (numbers, days, codes). */
export type Before = ReadonlyArray<{says: "group" | "level" | "word" | "mark" | "animal" | "run"; of: ReadonlyMap<string, string>; /** The word in front of a number that stands alone. */ header: string; /** The researcher said it, or an earlier table: a number is one of theirs, and no count of the names. */ given: boolean}>;
/** Numbers that only count the pictures: 1, 2, 3; img 7, img 8; s1, s2. `d1, d2` may be days, and `C1, P1` and `5, 10, 50` do more than count. */
function counted(texts: readonly string[]): boolean {
  const own = texts.map(text => /^(\D*?)[\s_.#-]*(\d{1,4})$/.exec(text.normalize("NFKC").trim())), word = own[0]?.[1] ?? "";
  return texts.length > 1 && own.every(found => found?.[1] === word) && (word === "" || ACQUISITION.test(word) || /^(?:c|im|img|image|pic|picture)s?$/i.test(word)) && counting(own.map(found => Number(found![2])));
}
/** A place says so by its word: `C1` and `P1` alone may be the control and the patient. */
const PLACE = /^(?:well|plate|slide|dish|field|fov|section|position|pos|image|img|scene|series|site|chamber|coverslip)[\s_.-]*(?:[a-p]?\d{1,4}[a-z]?|[a-p])$/i, RUN = /^(?:rep(?:licate|eat)?|exp(?:eriment)?|run|trial|batch|n)[\s_.#-]*\d+$/i;
/** Of what the names had said, the words that differ within a present group: `4min · AL156` is `4min` where the table has made a group of
 * AL156. They are the same for all images, so that a group with one time alone has its time as well. `wells`: the names are those of a
 * plate, where B2 is a place. */
export function toldByNames(before: Before, images: readonly string[], cells: readonly number[], units: ReadonlyArray<string | null>, wells: boolean): Known[] {
  return before.map(({says, of: told, header, given: said}, name): Known => {
    const further = says !== "group" && says !== "level";
    // Words, and at the odd places the signs between them.
    const parts = images.map(id => (told.get(id) ?? "").split(/(\s+\u00b7\s+|[\s_,]+)/)), differs = new Set<string>();
    for (const [cell, all] of holders(cells)) {
      const given = cell ? all.filter(image => told.has(images[image])) : [], count = new Map<string, number>();
      for (const image of given) for (const part of new Set(parts[image].filter((_, at) => at % 2 === 0))) count.set(part, (count.get(part) ?? 0) + 1);
      for (const [part, own] of count) if (part && own < given.length) differs.add(part);
    }
    const left = parts.map((own, image) => {
      // One place of the names says one thing: it is told as it stands.
      if (further) return told.get(images[image]) ?? "";
      const kept = own.flatMap((part, at) => at % 2 === 0 && differs.has(part) ? [at] : []);
      const text = kept.map((at, index) => `${index ? kept[index - 1] === at - 2 ? own[at - 1] : " " : ""}${own[at]}`).join("");
      // A number alone says less than with the word before it: `Fig 4`, `set 2`.
      return /^[\d\s.,]+$/.test(text) ? own.join("") : text;
    });
    // An image whose name says no group may belong to any; one without a word that others have is without it.
    const ids = new Map<string, number>(), of = left.map((text, image) => {const key = text.toLowerCase();if (!told.has(images[image])) return further ? 0 : -1;if (!key) return 0;if (!ids.has(key)) ids.set(key, ids.size + 1);return ids.get(key)!;});
    const texts = new Map(left.flatMap((text, image) => of[image] > 0 ? [[of[image], text] as const] : [])), given = [...texts.values()], every = (is: (text: string) => boolean) => given.length > 0 && given.every(is);
    const own = new Map<number, number>();
    for (const id of of) if (id > 0) own.set(id, (own.get(id) ?? 0) + 1);
    // Most images have a word that no other has: it is their name.
    const alone = [...own.values()].filter(count => count === 1).length, silent: Silent | null = says === "animal" || says === "run" ? says : alone > 0.5 * images.length && images.length > 4 || !said && header === "" && counted(given) ? "image" : every(text => dayIn(text) !== null || RUN.test(text)) ? "run" : every(text => PLACE.test(text) || wells && !said && wellIn(text) !== null) ? "place" : ownOfUnit(of, units) ? "animal" : null;
    // Names that are all different may have words in common (DAPI, crop): those are told.
    if (silent === "image") {
      const common = wordsInCommon(images.map(id => told.get(id) ?? ""), cells);
      if (common) return {from: {name}, ...common, header, silent: null, rank: 8};
    }
    return {from: {name}, of, texts, header, silent, rank: likely(texts.size > ALL && !further && !said ? 9 : says === "mark" ? 4 : 2, given)};
  });
}

/** The words that several images of a group have and others of it have not; null when there are none. */
function wordsInCommon(names: readonly string[], cells: readonly number[]): Pick<Known, "of" | "texts"> | null {
  const words = names.map(name => [...new Set(name.match(/\p{L}{2,}/gu) ?? [])]), kept = new Set<string>();
  for (const [cell, all] of holders(cells)) {
    const count = new Map<string, number>();
    if (cell) for (const image of all) for (const word of new Set(words[image].map(own => own.toLowerCase()))) count.set(word, (count.get(word) ?? 0) + 1);
    for (const [word, own] of count) if (own > 1 && own < all.length) kept.add(word);
  }
  const left = words.map(own => own.filter(word => kept.has(word.toLowerCase())).join(" ")), of = numbered(left.map(text => text.toLowerCase() || null));
  return kept.size ? {of, texts: new Map(left.flatMap((text, image) => of[image] ? [[of[image], text] as const] : []))} : null;
}

/* ---- What a group puts together ---- */

/** What the values of one place in the words share is left out of long ones: they are told apart by the rest. */
function short(values: readonly string[]): string[] {
  const cut = (text: string) => [...text].length > LONG ? `${[...text].slice(0, LONG - 1).join("").trim()}\u2026` : text;
  if (values.length < 2 || values.every(value => [...value].length <= LONG)) return values.map(cut);
  const half = LONG / 2, middle = (text: string) => [...text].length > LONG ? `${[...text].slice(0, half - 1).join("").trim()}\u2026${[...text].slice(1 - half).join("").trim()}` : text;
  const parts = values.map(value => value.split(/(?<=[\s_,;/])/)), least = Math.min(...parts.map(own => own.length));
  let from = 0, end = 0;
  while (from < least - 1 && parts.every(own => own[from] === parts[0][from])) from++;
  while (end < least - from - 1 && parts.every(own => own.at(-1 - end)!.trim() === parts[0].at(-1 - end)!.trim())) end++;
  const rest = parts.map(own => own.slice(from, own.length - end).join("").replace(/[\s_,;/]+$/, "")), begin = rest.map(cut);
  // Where their beginnings are the same, their ends are shown as well.
  return (new Set(begin).size === begin.length ? begin : rest.map(middle)).map(text => `${from ? "\u2026" : ""}${text}`);
}
/** The values as they are read in one line, those without a word last. */
function written(values: readonly string[], header: string, none: boolean): string {
  const shown = values.length > ALL ? values.slice(0, FIRST) : values, rest = values.length - shown.length, bare = header !== "" && values.every(needsHeader), one = bare ? withHeader("1", header) : "1";
  const told = [...bare ? shown.map(value => value.trim()) : short(shown), ...none ? ["なし"] : []].join("・"), whole = !bare ? told : one.startsWith("1") ? `${told}${one.slice(1)}` : `${one.slice(0, -1)}${told}`;
  return rest ? `${whole} ほか ${rest}` : whole;
}

/**
 * The differences that a group puts together, the most telling first. `cells`: the group of every image, 0 for none. A difference is left
 * out only when one that is told already, with all its values, says the same; never because several of them together would.
 */
export function mixedIn(images: readonly string[], cells: readonly number[], units: ReadonlyArray<string | null>, known: readonly Known[]): Mixed[] {
  const found: Mixed[] = [], told: Known[] = [], said: Known[] = [], within = (by: readonly number[], of: readonly number[]) => [...holders(by)].filter(([cell, all]) => cell > 0 && new Set(all.map(image => of[image]).filter(value => value >= 0)).size > 1).flatMap(([, all]) => all);
  /** Whether within every group what `of` says follows from what `by` says. */
  const follow = (held: readonly number[], by: readonly number[], of: readonly number[]) => {
    const seen = new Map<number, number>();
    return held.every((cell, image) => {
      const value = of[image], key = cell * (images.length + 2) + by[image] + 1;
      if (!cell || value < 0) return true;
      if (!seen.has(key)) seen.set(key, value);
      return seen.get(key) === value;
    });
  };
  /** The images by two things together, 0 where the first is 0. */
  const joined = (a: readonly number[], b: readonly number[]) => {const both = joint(images.length, a, b.map(value => value + 1));return a.map((own, image) => own ? both[image] : 0);}, animals = numbered(units);
  const count = ({of}: Known) => new Set(of.filter(value => value > 0)).size;
  // What most images do not have, a word here and there, comes behind what nearly all of them have; and so do many values, which nobody can
  // read, a word alone, and answers (0 and 1, yes and no) behind words that say something by themselves.
  const placed = cells.filter(Boolean).length, weight = (own: Known) => own.rank + (own.of.filter((value, image) => cells[image] && value > 0).length < 0.5 * placed ? 4 : 0) + (count(own) > ALL ? 2 : count(own) < 2 ? 1.5 : [...own.texts.values()].every(needsHeader) ? 0.5 : 0);
  // Two that say the same words of nearly every image are one, however many values it has.
  const spelt = new Map<Known, ReadonlyMap<number, string>>(), speltOf = (own: Known) => {const texts = spelt.get(own) ?? new Map([...own.texts].map(([id, text]) => [id, spelling(text)]));spelt.set(own, texts);return texts;};
  const alike = (a: Known, b: Known) => {
    const [x, y] = [speltOf(a), speltOf(b)];
    let one = 0, other = 0, both = 0, equal = 0;
    cells.forEach((cell, image) => {const [own, beside] = [a.of[image], b.of[image]];if (!cell) return;if (own > 0) one++;if (beside > 0) other++;if (own > 0 && beside > 0) {both++;if (x.get(own) === y.get(beside)) equal++;}});
    return both >= 0.9 * Math.max(one, other) && equal >= 0.95 * both;
  };
  // What looks like a condition goes before everything else: under a word that says so, however many values it has and however few images
  // have it, or by its values, where most images have one and they are few enough to be read.
  const isCondition = (own: Known) => own.rank === 0 || own.rank < 1 && weight(own) < 2;
  for (const own of [...known].sort((a, b) => Number(isCondition(b)) - Number(isCondition(a)) || weight(a) - weight(b) || count(a) - count(b))) {
    // An animal that was looked at on several days, or a run that was: its mean hides them as well.
    const held = own.silent === null ? cells : own.silent === "run" && units.some(Boolean) ? joined(cells, animals).map((id, image) => animals[image] ? id : 0) : null, mixed = held ? within(held, own.of) : [];
    if (!mixed.length || said.some(other => alike(own, other)) || told.some(other => follow(held!, other.of, own.of) && follow(held!, own.of, other.of))) continue;
    const labels = new Map([...own.texts].map(([id, text]) => [id, needsHeader(text) && own.header ? withHeader(text, own.header) : text])), all = [...new Set(mixed.map(image => own.of[image]).filter(value => value > 0))], order = inOrder(all.map(id => labels.get(id)!)), values = order.map(at => all[at]);
    const text = written(values.map(id => own.texts.get(id)!), own.header, mixed.some(image => own.of[image] === 0));
    found.push({from: own.from, rank: own.rank, name: own.header.replace(/\s+/g, " ").trim() || ("name" in own.from ? "ファイル名の違い" : text), text, labels, none: own.header ? `${own.header.trim()} なし` : "なし", of: new Map(images.flatMap((id, image) => own.of[image] < 0 ? [] : [[id, own.of[image]] as const]))});
    said.push(own);
    if (values.length <= ALL) told.push(own);
  }
  return found;
}
/** Columns that say several things of most images: they can divide none of them. By their values, as they are told. Under a word that
 * nobody knows it may be a list of what was measured in the image; what comes again in others is told. */
export function severalIn({columns, rows, found}: Table, said: readonly Said[], uses: readonly Use[]): string[] {
  const spoken = [...new Set([...found.values()].flat())].map(row => rows[row]);
  return columns.flatMap(({header, meaning}, column) => {
    if (uses[column] !== "none" || said[column].torn <= 0.5 * said[column].ids.length) return [];
    const cells = [...new Map(spoken.map(row => row[column]).filter(cell => !isEmpty(cell)).map(cell => [natural(cell).toLowerCase(), cell])).values()], again = spoken.length > 2 * cells.length;
    // Many times of one image are those of a film; doses and groups are not.
    const told = meaning === null ? header !== "" && again && cells.length <= 4 * ALL && !cells.some(cell => /\d[.,]\d/.test(cell)) : ["group", "dose"].includes(meaning) ? again || cells.length <= 2 * ALL : ["time", "region", "run"].includes(meaning) && cells.length <= 2 * ALL && !cells.every(cell => /^[\d.,]+$/.test(cell));
    return told ? [written(inOrder(cells).map(at => cells[at]), header, false)] : [];
  });
}
