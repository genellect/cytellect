/**
 * The wells of a plate, however they are written: `A1`, `A01`, `A001`, `B - 02`, `P1A4`, `r02c03`, `Row 2 Col 3`. In a table a cell is a well as
 * a whole; in the names of the images a well is a part, and which part it is only the names of all images together tell.
 */
export interface Well {row: number; column: number}

/** Rows of a plate of 1536 wells go on with AA to AF. */
const LETTER = "A[A-F]|[A-P]", NUMBER = "0{0,2}[1-9]|0?[1-3]\\d|0?4[0-8]";
const rowOf = (letters: string) => {const text = letters.toUpperCase();return text.length > 1 ? 26 + text.charCodeAt(1) - 65 : text.charCodeAt(0) - 65;};
export const rowName = (row: number) => row < 26 ? String.fromCharCode(65 + row) : `A${String.fromCharCode(39 + row)}`;
export const wellName = ({row, column}: Well) => `${rowName(row)}${column + 1}`;
export const wellKey = ({row, column}: Well) => `${row} ${column}`;
const made = (row: number, column: number): Well | null => row >= 0 && row < 32 && column >= 0 && column < 48 ? {row, column} : null;

const plain = (text: string) => text.normalize("NFKC").trim();
const ROW = new RegExp(`^(?:rows?|\u884c)?[ _:]*(${LETTER})[ _:.]*\u884c?$`, "i"), COLUMN = new RegExp(`^(?:col(?:umn)?s?|\u5217)?[ _:.#]*(${NUMBER})(?:\\.0+)?[ _:.]*\u5217?$`, "i");
/** No header of a row or a column is longer; tables of results have many thousand cells. */
const SHORT = 14;
/** The row of a plate as a header says it: `B`, `Row B`, `B:`, 「B 行」. */
export function rowIn(text: string): number | null {
  const own = text && text.length <= SHORT ? ROW.exec(plain(text)) : null;
  return own ? rowOf(own[1]) : null;
}
/** The column of a plate as a header says it: `2`, `02`, `Col 2`, `2.0`, 「2 列」. */
export function columnIn(text: string): number | null {
  const own = text && text.length <= SHORT ? COLUMN.exec(plain(text)) : null;
  return own ? Number(own[1]) - 1 : null;
}

const WHOLE = new RegExp(`^(?:well)?[ _:.#-]*(${LETTER})[ _:.-]{0,3}(${NUMBER})$`, "i"), COUNTED = /^r(?:ow)?[ _-]?(\d{1,2})[ _,-]*c(?:ol(?:umn)?)?[ _-]?(\d{1,2})$/i;
/** The well that a whole cell of a table says. */
export function wellIn(text: string): Well | null {
  const own = plain(text), letters = WHOLE.exec(own), counted = letters ? null : COUNTED.exec(own);
  return letters ? made(rowOf(letters[1]), Number(letters[2]) - 1) : counted ? made(Number(counted[1]) - 1, Number(counted[2]) - 1) : null;
}
/** All wells that a cell says: one, several (`A1, A2`), or a part of the plate from corner to corner (`B2-B4`, `A1:C3`). */
export function wellsIn(text: string): Well[] | null {
  const parts = plain(text).split(/\s*[,;\u3001/&+]\s*|\s+(?:and|to(?=\s))\s+|\s*\n\s*/).filter(Boolean), found: Well[] = [];
  if (!parts.length || parts.length > 400) return null;
  for (const part of parts) {
    const one = wellIn(part);
    if (one) {found.push(one);continue;}
    const ends = part.split(/\s*(?:[\u2013\u2014~\u301c\uff5e:]|-|\bto\b)\s*/i).map(wellIn);
    if (ends.length !== 2 || !ends[0] || !ends[1]) return null;
    const [a, b] = ends as [Well, Well];
    if (b.row < a.row || b.column < a.column) return null;
    for (let row = a.row; row <= b.row; row++) for (let column = a.column; column <= b.column; column++) found.push({row, column});
  }
  return found;
}

/** One well in a name, with what stands before it in the same way in the other names. */
interface Place {well: Well; start: number; end: number; sure: boolean}
/** `sure`: written as only wells are (`A01`, `r02c03`, `Well B2`); `A1` may be animal 1 of cage A as well. */
const IN_NAMES: ReadonlyArray<{pattern: RegExp; counted: boolean; sure: (match: RegExpExecArray) => boolean}> = [
  {pattern: /(?<![\p{L}\d])r(?:ow)?[ _-]?(\d{1,2})[ _,-]*c(?:ol(?:umn)?)?[ _-]?(\d{1,2})(?!\d)/giu, counted: true, sure: () => true},
  // Behind the number nothing of the same word may stand, but for a count of the microscope (A01f00d0, A01_T0001).
  {pattern: new RegExp(`(?<![\\p{L}\\d])(well[ _-]?)?(${LETTER})( ?[_-]? ?)(\\d{1,2}|0\\d\\d)(?![\\p{L}\\d]|\\.\\d)(?=.*)|(?<![\\p{L}\\d])(well[ _-]?)?(${LETTER})()(\\d{2})(?=f\\d|s\\d|t\\d)`, "giu"), counted: false,
    sure: match => !!(match[1] || match[5]) || /^0\d\d?$/.test(match[4] ?? match[8]) || /[ _-]/.test(match[3] ?? "") && /^\d\d$/.test(match[4] ?? "")},
  // The plate stands right before the well: P1A4.
  {pattern: new RegExp(`(?<=(?<![\\p{L}\\d])(?:p|pl|plate)[ _-]?\\d{1,3})()(${LETTER})()(\\d{1,2})(?![\\p{L}\\d]|\\.\\d)`, "giu"), counted: false, sure: match => /^0\d$/.test(match[4])},
];
function placesIn(name: string): Place[] {
  const text = name.length === name.normalize("NFKC").length ? name.normalize("NFKC") : name, found: Place[] = [];
  for (const {pattern, counted, sure} of IN_NAMES) for (const match of text.matchAll(pattern)) {
    const [row, column] = counted ? [Number(match[1]) - 1, Number(match[2]) - 1] : [rowOf(match[2] ?? match[6]), Number(match[4] ?? match[8]) - 1], well = made(row, column);
    if (well) found.push({well, start: match.index, end: match.index + match[0].length, sure: sure(match as RegExpExecArray)});
  }
  return found.sort((a, b) => a.start - b.start);
}

export interface PlatedImages {
  /** The well of every image whose name has one. */
  wells: ReadonlyMap<string, Well>;
  /** What the names say beside the well and before it, the folders included: images with another one lie on another plate. */
  plates: ReadonlyMap<string, string>;
  /** Written as only wells are. */
  sure: boolean;
}
/**
 * The wells in the names of images. A name may hold several letters with numbers (`E14_B02`, `H2_A01`): the well is what stands at
 * the same place in nearly all names and differs the most. Null when the names hold none.
 */
export function wellsOfNames(images: ReadonlyArray<{id: string; names: readonly string[]}>): PlatedImages | null {
  if (!images.length) return null;
  // The name of the file first, then its folders from the inside: a folder can be a well as well (A1/Image_0001.tif).
  const depth = Math.max(...images.map(({names}) => names.length));
  let best: {wells: Map<string, Well>; plates: Map<string, string>; count: number; sure: boolean} | null = null;
  for (let level = 0; level < depth; level++) {
    const held = images.map(({id, names}) => {const name = names.at(-1 - level) ?? "";return {id, names, name, places: placesIn(name)};}), most = Math.max(0, ...held.map(({places}) => places.length));
    // Counted from the left and from the right: a name may have more before the well, or behind it.
    for (let at = -most; at < most; at++) {
      const own = held.flatMap(image => {const place = image.places.at(at < 0 ? at : at);return place && (at < 0 || at < image.places.length) ? [{...image, place}] : [];});
      if (own.length < 0.8 * images.length) continue;
      const count = new Set(own.map(({place}) => wellKey(place.well))).size, sure = own.filter(({place}) => place.sure).length > 0.5 * own.length;
      if (count < 2 || best && (sure !== best.sure ? !sure : count <= best.count)) continue;
      best = {count, sure, wells: new Map(own.map(({id, place}) => [id, place.well])),
        plates: new Map(own.map(({id, names, name, place}) => [id, [...names.slice(0, names.length - 1 - level), name.slice(0, place.start).replace(/[\s_.-]+$/, "")].filter(Boolean).join("/")]))};
    }
  }
  return best && {wells: best.wells, plates: best.plates, sure: best.sure};
}

/* ---- The picture of a plate ---- */

/** As many rows and columns as plates have that are sold. */
export const PLATES: ReadonlyArray<readonly [rows: number, columns: number]> = [[2, 3], [3, 4], [4, 6], [6, 8], [8, 12], [16, 24], [32, 48]];
export interface PlatePicture {
  rows: number; columns: number;
  /** The plates by what their names say, in order; one where the images lie on a single one. */
  plates: string[];
  /** The images in every well, plate by plate. */
  images: ReadonlyMap<string, ReadonlyArray<{id: string; plate: string}>>;
}
/** The part of a plate's name that the others do not have, else its last part. */
function shortNames(names: readonly string[]): string[] {
  const parts = names.map(name => name.split("/")), [first] = parts;
  let from = 0, end = 0;
  while (from < first.length - 1 && parts.every(own => own[from] === first[from])) from++;
  while (end < first.length - from - 1 && parts.every(own => own.at(-1 - end) === first.at(-1 - end))) end++;
  return parts.map(own => own.slice(from, own.length - end).filter(Boolean).join("/") || "プレート");
}
/** The plate on which images lie, as it is drawn: the smallest that holds all wells of their names. Null when the names hold no wells,
 * or letters with numbers that no plate would have (one row, a few places far apart). */
export function plateOf(plated: PlatedImages | null, images: readonly string[]): PlatePicture | null {
  const own = plated ? images.flatMap(id => {const well = plated.wells.get(id);return well ? [{id, well, plate: plated.plates.get(id) ?? ""}] : [];}) : [];
  if (!plated || own.length < 0.8 * images.length) return null;
  const wells = new Map<string, Array<{id: string; plate: string}>>(), high = {row: Math.max(...own.map(({well}) => well.row)), column: Math.max(...own.map(({well}) => well.column))}, size = PLATES.find(([rows, columns]) => high.row < rows && high.column < columns);
  const names = [...new Set(own.map(({plate}) => plate))].sort((a, b) => a.localeCompare(b, "ja", {numeric: true})), short = new Map(names.map((name, at) => [name, shortNames(names)[at]]));
  for (const {id, well, plate} of own) {const key = wellKey(well), held = wells.get(key);if (held) held.push({id, plate: short.get(plate)!});else wells.set(key, [{id, plate: short.get(plate)!}]);}
  const spread = new Set(own.map(({well}) => well.row)).size * new Set(own.map(({well}) => well.column)).size;
  if (!size || wells.size < 4 || !plated.sure && (new Set(own.map(({well}) => well.row)).size < 2 || wells.size < 0.4 * spread)) return null;
  return {rows: size[0], columns: size[1], plates: [...new Set(names.map(name => short.get(name)!))], images: wells};
}
