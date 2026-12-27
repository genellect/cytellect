/**
 * What is sent when a model says what the columns of a pasted table mean (docs/drafts/researcher-flow/table-reading.md §4): headings,
 * values with their number of images, the places in the names, and a few images with their rows. People are replaced, measured values are
 * left out, and nothing says where a file lies on the computer. Nothing is sent here.
 *
 * Everything that is sent has a token, and an answer names tokens alone (table-answer.ts). The token of a value is its place among all
 * values of its column in the order of their letters, so that an answer that was kept still fits when rows moved or came again.
 */
import type {components} from "../generated";
import type {Divided} from "./by-table";
import type {Cells} from "./cells";
import {saidOf, spelling, type Said, type Table, type TableColumn, type Use} from "./table";
import {dayIn, type NamedImage} from "./table-key";
import {silentOf, toldByTable, type Source} from "./table-mixed";
import {isEmpty, isPerson} from "./table-words";

type Schemas = components["schemas"];
export type Context = Schemas["TableReadingContext"];
type Column = Schemas["TableReadingColumn"];
export type Kind = Column["kind"];
type Value = Schemas["TableReadingValue"];

/** As many bytes as are sent at most; the relay refuses more (table_reading_contracts.py). */
export const BYTES = 24 * 1024;
const PLACES = 40, EARLIER = 40;
/** The groups and the further difference that the names gave before the table came. They are made of the places in the names and are not
 * sent, but the images may be divided by them, and that is kept. */
const BEFORE = [{token: "n998", from: {name: 0} as Source}, {token: "n999", from: {name: 1} as Source}];
/** How much is told of each, from all of it down to little: the first that fits is sent. */
const STEPS = [
  {values: 40, examples: 6, pairs: 20, text: 80, around: 2000}, {values: 25, examples: 6, pairs: 15, text: 80, around: 1500}, {values: 15, examples: 5, pairs: 10, text: 60, around: 1000},
  {values: 10, examples: 4, pairs: 8, text: 50, around: 600}, {values: 6, examples: 3, pairs: 6, text: 40, around: 300}, {values: 4, examples: 2, pairs: 3, text: 30, around: 0},
];
type Step = typeof STEPS[number];

export interface Asked {
  context: Context;
  /** What each token that was sent stands for. */
  sources: ReadonlyMap<string, Source>;
  values: ReadonlyMap<string, {from: Source; spelt: string}>;
  /** The same for all columns and places, also for those that were left out: a division is kept by these tokens. */
  all: ReadonlyMap<string, Source>;
  /** What each column was taken for, by its place in the table. */
  kinds: readonly Kind[];
  /** The same for two tables of which one answer is right for both (§6); `keyOf` makes a key of it. */
  same: string;
}

const encoder = new TextEncoder();
export const bytesOf = (value: unknown) => encoder.encode(JSON.stringify(value)).byteLength;
/** One line without control characters or halves of characters. */
const plain = (text: string) => text.replace(/[\p{Cc}\p{Cs}\u2028\u2029\s]+/gu, " ").trim();
const cut = (text: string, most: number) => {const all = [...text];return all.length > most ? `${all.slice(0, most - 1).join("")}\u2026` : text;};
/** Of a long path its end says the most. */
const tail = (text: string, most: number) => {const all = [...text];return all.length > most ? `\u2026${all.slice(1 - most).join("")}` : text;};
const byLetters = (a: string, b: string) => a < b ? -1 : a > b ? 1 : 0;

/** Where a file lies on a computer (`C:\\Users\\…`, `/home/…`, a server): of such a cell only the name of the file is sent. */
const isPlace = (cell: string) => /^(?:[a-z]:[\\/]|\\\\|file:|~?\/[^/\s]+\/|(?:users|home|volumes)[\\/])/i.test(cell.trim());

/* ---- What is replaced ---- */

/** Where words end in names and cells. */
const BREAK = /([\s\\/_.,;:()[\]\u3000-]+)/, compared = (text: string) => text.normalize("NFKC").toLowerCase();
/** A number of many digits that finds a person or a sample somewhere else, and nothing in this table. A day is none, and neither is an
 * amount (1000000 cells) or the code of a genotype. The day or the number of a cohort in front of it stays. */
function longNumber(cell: string): {before: string} | null {
  const own = cell.normalize("NFKC").trim(), digits = own.replace(/\D/g, "");
  if (!/^\d[\d\s_-]*$/.test(own) || digits.length < 7 || /^\d+000$/.test(own) || dayIn(own) !== null && digits.length <= 8) return null;
  const parts = /^(.*[\s_-])(\d+)$/.exec(own);
  if (parts) return parts[1].split(/[\s_-]+/).every(part => part.length < 7 || part.length === 8 && dayIn(part) !== null) ? {before: parts[1]} : {before: ""};
  return own.length > 8 && dayIn(own.slice(0, 8)) !== null ? {before: `${own.slice(0, 8)} `} : {before: ""};
}
/** What stands for every hidden value, the same wherever it comes again. */
class Hidden {
  readonly #called = new Map<string, string>();
  readonly #pieces = new Map<string, Array<{pieces: string[]; called: string}>>();
  /** `whole`: every cell is a person; else only long numbers are. */
  add(cell: string, whole: boolean) {
    const own = plain(cell), key = compared(own), long = whole ? {before: ""} : longNumber(own);
    if (!own || isEmpty(own) || !long || this.#called.has(key)) return;
    const called = `${long.before}ID ${this.#called.size + 1}`, pieces = key.split(BREAK).filter((_, at) => at % 2 === 0).filter(Boolean);
    this.#called.set(key, called);
    // A letter or a small number says nobody's name, and stands in many names for something else.
    if (!pieces.length || pieces.length === 1 && /^(?:[a-z]|\d{1,3})$/.test(pieces[0])) return;
    const held = this.#pieces.get(pieces[0]) ?? [];
    held.push({pieces, called});held.sort((a, b) => b.pieces.length - a.pieces.length);this.#pieces.set(pieces[0], held);
  }
  of(cell: string) {return this.#called.get(compared(plain(cell))) ?? null;}
  /** A text in which what fills the place between two breaks is replaced where it is a hidden value. */
  out(text: string): string {
    const own = plain(isPlace(text) ? text.trim().split(/[\\/]+/).findLast(Boolean) ?? "" : text);
    if (!this.#pieces.size) return own;
    const parts = own.split(BREAK), keys = parts.map(compared);
    let made = "";
    for (let at = 0; at < parts.length;) {
      const found = at % 2 === 0 ? this.#pieces.get(keys[at])?.find(({pieces}) => pieces.every((piece, index) => keys[at + 2 * index] === piece)) : undefined;
      made += found ? found.called : parts[at];
      at += found ? 2 * found.pieces.length - 1 : 1;
    }
    return made;
  }
}
/** The form of hidden values: `Aa Aa`, `9-9`, without how long they are. */
const shapeOf = (cell: string) => plain(cell).normalize("NFKC").replace(/\p{Lu}+/gu, "A").replace(/\p{Ll}+/gu, "a").replace(/\p{Lo}+/gu, "\u6587").replace(/\d+/g, "9");
const mostOf = (texts: readonly string[]) => {const count = new Map<string, number>();for (const text of texts) count.set(text, (count.get(text) ?? 0) + 1);return [...count].sort((a, b) => b[1] - a[1] || byLetters(a[0], b[0]))[0]?.[0] ?? null;};

/* ---- What a column is sent as ---- */

/** What a column says of every image: `N/A`, which is written, is a value among the others, as in the groups that are made of it; 0 where
 * nothing is written, and -1 where the rows of an image say several things. */
export function givenIn(table: Table, column: number): {of: number[]; texts: Map<number, string>} {
  const {ids, texts, tornAt} = saidOf(table)[column], held = [...table.found.values()], named = new Map(ids.flatMap((id, image) => id ? [[id, texts[image]] as const] : [])), unsaid = new Map<string, number>();
  let next = Math.max(0, ...ids);
  const of = ids.map((id, image) => {
    if (id || tornAt.has(image)) return id || -1;
    const cell = held[image].map(row => table.rows[row][column].trim()).find(Boolean) ?? "", key = compared(cell).replace(/[^\p{L}\p{N}]/gu, "") || cell;
    if (!cell) return 0;
    if (!unsaid.has(key)) {unsaid.set(key, ++next);named.set(next, cell);}
    return unsaid.get(key)!;
  });
  return {of, texts: named};
}

/** Whether nearly every image has a value of its own. */
export const isOwn = (distinct: number, given: number) => given > 4 && distinct > 0.9 * given;
function kindOf(column: TableColumn, said: Said, cells: readonly string[]): Kind {
  const {header, meaning, key} = column, {numeric, measured, answers, distinct, ids, texts} = said, amount = meaning === "dose" || meaning === "time" || meaning === "value" || meaning === "group";
  if (isPerson(header) || !amount && cells.length > 0 && cells.filter(cell => longNumber(cell)).length > 0.5 * cells.length) return "hidden";
  const own = isOwn(distinct, texts.filter(Boolean).length), counts = meaning === "animal" || meaning === "run" || meaning === "sample";
  if (numeric && !key && !answers && !counts && (measured || silentOf(column, said, ids.map(() => null)) === "measured" || own && meaning !== "group" && meaning !== "dose" && meaning !== "time")) return "measured";
  return own ? "image" : "values";
}
const numberOf = (cell: string): number | null => {
  const own = cell.normalize("NFKC").replace(/^[<>~\u2264\u2265\s]+|[%\s]+$/g, ""), number = Number(/^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$/.test(own) ? own.replaceAll(",", "") : own.replace(",", "."));
  return own && Number.isFinite(number) ? Number(number.toPrecision(4)) : null;
};
export const countIn = (of: readonly number[]) => new Set(of.filter(id => id > 0)).size;
/** What a column or a place says of every image: the number of its value, 0 for none. */
interface Told {token: string; from: Source; of: readonly number[]; spelt: ReadonlyMap<number, string>; shown: (id: number) => string; own: boolean}
function toldOf(token: string, from: Source, of: readonly number[], texts: ReadonlyMap<number, string>, shown: (text: string) => string): Told {
  return {token, from, of, spelt: new Map([...texts].map(([id, text]) => [id, spelling(text)])), shown: id => shown(texts.get(id)!), own: isOwn(countIn(of), of.filter(id => id > 0).length)};
}

/** What of a name stays the same when the pictures are others: 9 for every number. */
const nameForm = (name: string) => compared(plain(name)).replace(/\d+/g, "9");
const speltOf = (one: Told) => [...new Set(one.spelt.values())].sort(byLetters);
/** What says the same in two tables of which one answer is right for both; of names and numbers of images their form alone. */
const signOf = (one: Told, own = one.own) => own ? [...new Set(speltOf(one).map(nameForm))].sort(byLetters) : speltOf(one);
/** A place among words, and its token by what it says: which of them is found first depends on the order of the images. */
interface Place extends Told {column: string | null; before: string}
function numberedBy(first: string, places: readonly Place[], order: readonly number[]): Place[] {
  const signs = new Map(places.map(own => [own, JSON.stringify([spelling(own.before), signOf(own)])])), along = (own: Place) => order.map(image => own.spelt.get(own.of[image]) ?? "").join("|");
  return places.toSorted((a, b) => byLetters(signs.get(a)!, signs.get(b)!) || byLetters(along(a), along(b))).map((own, at) => ({...own, token: `${first}${at}`}));
}

/** The values of every image as they are sent, the most frequent first. Those of nearly every image are examples. */
function valuesOf({token, of, spelt, shown, own}: Told, step: Step): {values: Value[]; ids: number[]} {
  const count = new Map<number, number>(), rank = new Map([...spelt].sort((a, b) => byLetters(a[1], b[1])).map(([id], at) => [id, at]));
  for (const id of of) if (id > 0) count.set(id, (count.get(id) ?? 0) + 1);
  const ids = [...count.keys()].sort((a, b) => count.get(b)! - count.get(a)! || rank.get(a)! - rank.get(b)!).slice(0, own ? step.examples : step.values);
  return {ids, values: ids.map(id => ({token: `${token}v${rank.get(id)}`, text: cut(shown(id), step.text), images: count.get(id)!}))};
}

/* ---- The whole ---- */

/** Title, legend and notes: what stands in the cells that came, and in no column of the table that was made of them. A number alone may have been
 * measured, and what stands beside `Operator` is a person. */
function aroundOf(cells: Cells, table: Table): string {
  // A row with one cell alone is a note below the table, and no image.
  const within = new Set([...table.columns.map(({header}) => header), ...table.rows.filter(row => row.filter(Boolean).length > 1).flat()].map(plain)), said: string[] = [];
  let long = 0;
  for (const row of cells.rows) for (const [at, cell] of row.entries()) {
    const own = plain(cell), before = row.slice(0, at).findLast(Boolean) ?? "";
    if (!own || within.has(own) || !/\p{L}/u.test(own) || isPerson(before.replace(/[:\uff1a]\s*$/, "")) || isPerson(own)) continue;
    within.add(own);said.push(own);long += own.length;
    if (long > 2 * STEPS[0].around) return said.join(" | ");
  }
  return said.join(" | ");
}

export interface Given {
  /** What the table made of the images by the rules. */
  made: Pick<Divided, "table" | "told">;
  images: readonly NamedImage[];
  /** What was copied, for what stands around the table. */
  cells?: Cells | null;
  /** The table that was pasted before this one. */
  earlier?: {table: Table; uses: readonly Use[]} | null;
}
/** What is sent about a table, in `BYTES` at most. */
export function askedOf({made: {table, told}, images, cells = null, earlier = null}: Given): Asked {
  const said = saidOf(table), found = [...table.found.keys()], hidden = new Hidden(), paths = new Map(images.map(({id, paths: own}) => [id, own[0] ?? ""]));
  const kinds = table.columns.map((column, at) => kindOf(column, said[at], [...new Set(said[at].texts.filter(cell => cell && !isEmpty(cell)))]));
  kinds.forEach((kind, at) => {if (kind === "hidden") for (const row of table.rows) hidden.add(row[at], isPerson(table.columns[at].header));});
  const out = (text: string) => hidden.out(text);
  const columns = said.map((_, at) => givenIn(table, at)).map(({of, texts}, at) => toldOf(`c${at}`, {column: at}, of, texts, text => kinds[at] === "hidden" ? hidden.of(text) ?? (isEmpty(text) ? text : "ID") : out(text)));
  // A line about the table (`Operator`, and who it was) may have been taken for its headings: then a sign or many empty ones show it.
  const bare = table.columns.filter(({header}) => header).length <= 0.5 * table.columns.length;
  const heads = table.columns.map(({header, meaning}, at) => {const before = table.columns[at - 1]?.header ?? "";return header && meaning === null && isPerson(before) && (bare || /[:\uff1a]\s*$/.test(before)) ? "ID" : out(header);});
  const none = table.columns.map((): Use => "none"), byName = [...found.keys()].sort((a, b) => byLetters(paths.get(found[a]) ?? "", paths.get(found[b]) ?? ""));
  const inside = toldByTable(table, said, none, found.map(() => null)).flatMap(({from, of, texts, header}): Place[] => "column" in from && from.part !== undefined && (kinds[from.column] === "values" || kinds[from.column] === "image") && !said[from.column].texts.some(isPlace)
    ? [{...toldOf("", from, of.map(id => Math.max(0, id)), texts, out), column: `c${from.column}`, before: header === table.columns[from.column].header ? "" : header}] : []);
  const parts = [...Map.groupBy(inside, ({column}) => column)].flatMap(([column, all]) => numberedBy(`${column}p`, all, byName));
  // The first two are the groups that there were, which are made of the others.
  const names = numberedBy("n", told.flatMap(({of, header}, name): Place[] => {
    if (name < 2) return [];
    const ids = new Map<string, number>(), texts = new Map<number, string>(), own = found.map(id => {const text = of.get(id), key = text ? spelling(text) : "";if (!key) return 0;if (!ids.has(key)) {ids.set(key, ids.size + 1);texts.set(ids.size, text!);}return ids.get(key)!;});
    return ids.size > 1 ? [{...toldOf("", {name}, own, texts, out), column: null, before: header}] : [];
  }), byName);
  // Many values at many places say little each: those that divide the images into few come first.
  const size = (own: Told) => new Set(own.of).size, places = [...names, ...parts].sort((a, b) => Number(a.own) - Number(b.own) || size(a) - size(b) || byLetters(a.token, b.token)).slice(0, PLACES), around = cells ? out(aroundOf(cells, table)) : "";
  const before = earlier ? earlier.table.columns.map(({header}, at) => ({header, use: earlier.uses[at] ?? "none"})).sort((a, b) => Number(a.use === "none") - Number(b.use === "none")).slice(0, EARLIER) : [];
  // What is given up first where a table is too wide: measured values, then the last columns. Those that found the images stay.
  const order = [...columns.keys()].sort((a, b) => Number(table.columns[b].key) - Number(table.columns[a].key) || Number(kinds[a] === "measured") - Number(kinds[b] === "measured") || a - b);

  const contextOf = (step: Step, wide: number, deep: number): Omit<Asked, "same" | "kinds" | "all"> => {
    const sources = new Map<string, Source>(), values: Array<[string, {from: Source; spelt: string}]> = [], tokens = found.map((): string[] => []), kept = new Set(order.slice(0, wide));
    const listed = (own: Told) => {
      const {values: all, ids} = valuesOf(own, step), token = new Map(ids.map((id, at) => [id, all[at].token]));
      sources.set(own.token, own.from);ids.forEach((id, at) => values.push([all[at].token, {from: own.from, spelt: own.spelt.get(id)!}]));
      if (!own.own) own.of.forEach((id, image) => {const given = token.get(id);if (given) tokens[image].push(given);});
      return all;
    };
    const sent = columns.flatMap((own, at): Column[] => {
      if (!kept.has(at)) return [];
      const {key} = table.columns[at], {torn, texts} = said[at], distinct = countIn(own.of), empty = own.of.filter(id => !id).length, kind = kinds[at], numbers = kind === "measured" ? texts.flatMap(cell => numberOf(cell) ?? []) : [];
      const all = kind === "measured" ? [] : listed(own);
      if (kind === "measured") sources.set(own.token, own.from);
      return [{token: own.token, header: cut(heads[at], step.text), kind, finds: key, distinct, empty, several: torn, values: all, low: numbers.length ? numbers.reduce((a, b) => Math.min(a, b)) : null, high: numbers.length ? numbers.reduce((a, b) => Math.max(a, b)) : null,
        shape: kind === "hidden" ? cut(mostOf(texts.filter(Boolean).map(shapeOf)) ?? "", step.text) : null}];
    });
    const placed = places.filter(({column}) => column === null || kept.has(Number(column.slice(1)))).slice(0, deep).map(own => ({token: own.token, column: own.column, before: cut(out(own.before), step.text), distinct: countIn(own.of), empty: own.of.filter(id => !id).length, values: listed(own)}));
    // Images that show the values together, each time the one with the most that were not shown yet.
    const pairs: Context["pairs"] = [], seen = new Set<string>(), left = new Set(found.keys()), keys = table.columns.flatMap(({key}, at) => key && kept.has(at) ? [at] : []);
    while (pairs.length < step.pairs && left.size) {
      let best = -1, most = -1;
      for (const image of left) {const own = tokens[image].reduce((sum, token) => sum + Number(!seen.has(token)), 0);if (own > most) {best = image;most = own;}}
      if (most <= 0 && pairs.length >= step.examples) break;
      left.delete(best);for (const token of tokens[best]) seen.add(token);
      pairs.push({name: tail(out(paths.get(found[best]) ?? ""), step.text), row: cut(keys.map(at => columns[at].of[best] > 0 ? columns[at].shown(columns[at].of[best]) : "").filter(Boolean).join(" "), step.text), values: tokens[best]});
    }
    return {sources, values: new Map(values), context: {protocol: "table-reading/1.0.0", images: images.length, around: step.around ? cut(around, step.around) : "", columns: sent, places: placed, pairs,
      earlier: before.map(({header, use}) => ({header: cut(out(header), step.text), use})), left_out: columns.length - sent.length + names.length + parts.length - placed.length}};
  };
  let own = contextOf(STEPS[0], columns.length, places.length), wide = columns.length, deep = places.length;
  for (const step of STEPS.slice(1)) {if (bytesOf(own.context) <= BYTES) break;own = contextOf(step, wide, deep);}
  while (bytesOf(own.context) > BYTES && wide > 1) {
    const share = BYTES / bytesOf(own.context);
    wide = Math.max(1, Math.min(wide - 1, Math.floor(wide * share)));deep = Math.max(0, Math.min(deep - 1, Math.floor(deep * share)));
    own = contextOf(STEPS.at(-1)!, wide, deep);
  }
  const forms = [...new Set(found.map(id => nameForm(paths.get(id) ?? "")))].sort(byLetters);
  const same = JSON.stringify([own.context.protocol, columns.map((one, at) => [spelling(table.columns[at].header), kinds[at], table.columns[at].key, kinds[at] === "measured" ? [] : signOf(one, kinds[at] === "image")]),
    [...names, ...parts].map(one => [one.token, spelling(one.before), signOf(one)]), forms]);
  return {...own, kinds, same, all: new Map([...columns, ...names, ...parts, ...BEFORE].map(one => [one.token, one.from]))};
}

/** The key by which a table that comes again is known (§6): the same for other measured values, for rows in another order and for more rows
 * that say the same. Another prompt reads anew. Null where the browser gives no digest (a page without https). */
export async function keyOf({same}: Pick<Asked, "same">, prompt: string): Promise<string | null> {
  if (!globalThis.crypto?.subtle) return null;
  const digest = await crypto.subtle.digest("SHA-256", encoder.encode(`${prompt}\n${same}`));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}
