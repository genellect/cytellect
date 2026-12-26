/**
 * Tables that are no plain list, laid out as one: the same table several times side by side, or below each other with a title above each,
 * and several animals in one cell. What stands above a block is said of every row in it.
 */
import type {Cells} from "./cells";
import {isLiving, isName, meaningOf} from "./table-words";
import {dayIn} from "./table-key";

/** A cell as cells are compared: blanks and capitals say nothing. */
const plain = (cell: string) => cell.normalize("NFKC").toLowerCase().replace(/[\s_.-]+/g, "");
/** The form of a cell: digits and letters without their number and kind (`20230407_1` is 9_9). */
export const form = (cell: string) => cell.normalize("NFKC").replace(/\p{L}+/gu, "a").replace(/\d+(?:[.,]\d+)?/g, "9");

/** Every cell of a merged one with its text. */
export function expanded(rows: string[][], merged: NonNullable<Cells["merged"]>): string[][] {
  const own = rows.map(row => [...row]);
  for (const {row, column, rows: down, columns: across} of merged) for (let r = 0; r < down; r++) for (let c = 0; c < across; c++) if (own[row + r]?.[column + c] === "") own[row + r][column + c] = rows[row][column];
  return own;
}

/** What titles are titles of: `Exp 1` and `Exp 2` are experiments, days are days, and `WT` and `KO` say it themselves. */
function headOf(titles: readonly string[]): string {
  if (titles.every(title => dayIn(title) !== null)) return "Date";
  const words = titles.map(title => /^(\D*?)[\s_.#:-]*\d+$/.exec(title.normalize("NFKC").trim())?.[1]), [first] = words;
  return first && words.every(word => word === first) ? first : "";
}
const alone = (row: readonly string[]): string | null => {const given = new Set(row.filter(Boolean));return given.size === 1 ? [...given][0] : null;};

/** The same table several times side by side, as one below the other. `header`: the row with the words above the columns. */
export function sideBySide(rows: string[][], header: number): string[][] | null {
  if (header < 0) return null;
  const width = rows[header].length, empty = (column: number) => rows.every(row => !row[column]), blocks: Array<[from: number, to: number]> = [];
  for (let from = 0; from < width; from++) {if (empty(from)) continue;let to = from + 1;while (to < width && !empty(to)) to++;blocks.push([from, to]);from = to;}
  const heads = ([from, to]: readonly [number, number]) => rows[header].slice(from, to).map(plain).join("\u0000");
  // Without an empty column between them the words above come again.
  if (blocks.length === 1) {
    const [[from, to]] = blocks, wide = to - from, size = Array.from({length: wide}, (_, at) => at + 1).find(own => own > 1 && own < wide && wide % own === 0 && Array.from({length: wide / own}, (_, at) => heads([from + at * own, from + (at + 1) * own])).every((own, _, all) => own === all[0]));
    if (size) blocks.splice(0, 1, ...Array.from({length: wide / size}, (_, at): [number, number] => [from + at * size, from + (at + 1) * size]));
  }
  const [first] = blocks, own = first ? rows[header].slice(...first) : [];
  if (blocks.length < 2 || !blocks.every(block => heads(block) === heads(first)) || new Set(own.filter(Boolean).map(plain)).size < 2 || !own.some(cell => cell && meaningOf(cell))) return null;
  const titles = blocks.map(([from, to]) => header ? alone(rows[header - 1].slice(from, to)) ?? "" : ""), told = new Set(titles).size > 1;
  return [[...own, ...told ? [headOf(titles)] : []], ...blocks.flatMap(([from, to], at) => rows.slice(header + 1).flatMap(row => {const cells = row.slice(from, to);return cells.some(Boolean) ? [[...cells, ...told ? [titles[at]] : []]] : [];}))];
}

/** Titles between the rows, each above those that it speaks of (`WT`, then its mice; `KO`, then its mice), as a column. The words above
 * the columns may come again below every title. */
export function belowTitles(rows: string[][], header: number): string[][] | null {
  const heads = header < 0 ? [] : rows[header].flatMap((cell, column) => cell ? [{cell: plain(cell), column}] : []), again = (row: readonly string[]) => heads.length > 1 && heads.filter(({cell, column}) => plain(row[column]) === cell).length >= 0.8 * heads.length;
  const filled = rows.filter(row => row.some(Boolean)), told = (row: readonly string[]) => row.filter(Boolean).length > 1 && alone(row) === null && !again(row), body = filled.filter(told);
  // A row with one cell that has the form of the others in its column is one of them, with nothing beside it (m9, whose group is not known).
  const title = (at: number) => {
    const row = filled[at], text = alone(row), next = filled[at + 1];
    if (text === null || !next || alone(next) !== null) return null;
    const column = row.findIndex(Boolean), beside = body.map(own => own[column]).filter(Boolean);
    return again(next) || beside.filter(cell => form(cell) === form(text)).length < 0.2 * beside.length ? text : null;
  };
  const found: Array<{text: string; rows: string[][]}> = [];
  filled.forEach((row, at) => {const text = title(at);if (text !== null) found.push({text, rows: []});else if (told(row)) {if (!found.length) found.push({text: "", rows: []});found.at(-1)!.rows.push(row);}});
  const parts = found.filter(({rows: own}) => own.length), titles = [...new Set(parts.map(({text}) => text))];
  if (titles.length < 2 || titles.includes("") || !parts.some(({rows: own}) => own.length > 1)) return null;
  return [...header < 0 ? [] : [[...rows[header], headOf(titles)]], ...parts.flatMap(({text, rows: own}) => own.map(row => [...row, text]))];
}

/** As many animals as are counted from the first to the last of `1-8`. */
const MANY = 200;
/** What a cell names: `m1, m2, m3` are three, `1-4` are four. Null where it is no list of names. */
function namesIn(cell: string): string[] | null {
  const own = cell.normalize("NFKC").trim(), range = /^(\D{0,12}?)\s*(\d{1,3})\s*(?:[-\u2013\u2014~\u301c:]|\u304b\u3089|to)\s*\1\s*(\d{1,3})$/i.exec(own);
  if (range) {const [from, to] = [Number(range[2]), Number(range[3])];return to > from && to - from < MANY ? Array.from({length: to - from + 1}, (_, at) => `${range[1]}${from + at}`) : null;}
  const parts = own.split(/\s*[,;\u3001&\n]\s*|\s+and\s+/).filter(Boolean);
  return parts.every(part => part.length <= 24 && isName(part)) && new Set(parts).size === parts.length ? parts : null;
}
/** Rows whose cell names several animals, as one row for each of them. */
export function oneByOne(rows: string[][], header: number): string[][] {
  const body = rows.slice(header + 1), column = rows[0].findIndex((_, at) => {
    const head = header < 0 ? "" : rows[header][at], meaning = head ? meaningOf(head) : null, given = body.map(row => row[at]).filter(Boolean);
    if (!["animal", "sample"].includes(meaning ?? "") && !(meaning === null && given.some(cell => cell.split(/[,;\u3001&]/).some(part => isLiving(part) || /^\p{L}{1,3}\d+$/u.test(part.trim())))) || given.every(cell => /^\d+,\d+$/.test(cell))) return false;
    const names = given.map(namesIn);
    return names.some(own => own && own.length > 1) && names.every(own => own !== null) && new Set(names.flatMap(own => own!.map(form))).size < 4;
  });
  return column < 0 ? rows : [...rows.slice(0, header + 1), ...body.flatMap(row => {const own = row[column] ? namesIn(row[column])! : [row[column]];return own.map(name => row.map((cell, at) => at === column ? name : cell));})];
}

/** A label that says its well or its number before the condition (`A1`, `A1-JEDI2P`), as the condition alone. `names`: whether a column names
 * the images (`m1`, `m1_a.tif`), which begins in the same way and stays whole. */
export function withoutKey(rows: string[][], header: number, names: (column: number) => boolean): string[][] {
  const body = rows.slice(header + 1).filter(row => row.some(Boolean)), own = rows.map(row => [...row]);
  rows[0]?.forEach((_, column) => {
    // Only what every row has for itself is such a key: `Apo 1` in the group `Apo` stays what it is.
    // Most wells of a plate may be empty: only the rows that say something are looked at.
    const given = body.filter(row => row[column]), before = rows[0].findIndex((__, at) => at !== column && given.length > 3 && new Set(given.map(row => row[at])).size > 0.9 * given.length && given.filter(row => row[at] && row[column].startsWith(row[at]) && /^[\s_:-]+\S/.test(row[column].slice(row[at].length))).length >= 0.9 * given.length);
    if (before >= 0 && !names(column)) for (const row of own.slice(header + 1)) if (row[before] && row[column].startsWith(row[before])) row[column] = row[column].slice(row[before].length).replace(/^[\s_:-]+/, "");
  });
  return own;
}
