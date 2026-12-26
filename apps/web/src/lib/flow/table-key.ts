/**
 * Which row of a table speaks of which image. The cells of one column, or of a few together, find the images by their names: a
 * whole name, a part of it (`m101` in `m101_s2_L.czi`), a number that stands at one place in all names, a well, a day.
 *
 * Nothing here knows what the other columns mean. A way of finding is better when it finds more images, and when the rows that it
 * finds for an image say the same about it.
 */
import {restOf} from "../workspace/import-plan";
import {forgetNames, splitPath} from "../workspace/name-parts";
import {columnIn, rowIn, wellKey, wellsIn, wellsOfNames, type Well} from "./wells";

export interface NamedImage {id: string; paths: readonly string[]}

/* ---- Names and cells as they are compared ---- */

/** The endings under which images are saved; anything else behind a point is a part of a name (0.5uM, WT.2). */
const ENDING = /\.(?:ome\.)?(?:tiff?|btf|czi|zvi|lsm|nd2?|lif|lof|oib|oif|oir|vsi|ims|dv|r3d|stk|sld|scn|svs|ndpi|mrxs|qptiff|dm[34]|c01|bmp|png|jpe?g|jp2|gif|webp|zarr|zip|avi|mp4)$/i;
const PIECE = /\p{Nd}+|[\p{L}\p{M}]+/gu;
/** A text as its words and numbers, however they are divided and written: `B - 02(fld 1` is b, 2, fld, 1. */
export function piecesOf(text: string): string[] {
  return (text.normalize("NFKC").toLowerCase().replace(ENDING, "").replace(/(?<![\d.])(\d+)\.0+(?![\d.])/g, "$1").match(PIECE) ?? []).map(piece => /^\p{Nd}/u.test(piece) ? piece.replace(/^0+(?=\d)/, "") : piece);
}
const isNumber = (piece: string) => /^\d/.test(piece);

/** The day in a text: `2023-4-7`, with the month and the day by their size, as one laboratory writes 7/4 and another 4/7. */
const day = (year: number, a: number, b: number) => a > 0 && b > 0 && Math.min(a, b) < 13 && Math.max(a, b) < 32 ? `${year ? `${year < 100 ? 2000 + year : year}-` : ""}${Math.min(a, b)}-${Math.max(a, b)}` : null;
const DAYS: ReadonlyArray<readonly [RegExp, (parts: number[]) => string | null]> = [
  [/^(\d{4})[-/. \u5e74](\d{1,2})[-/. \u6708](\d{1,2})\u65e5?(?:[ T]\d.*)?$/, ([year, month, own]) => day(year, month, own)],
  [/^(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4}|\d{2})(?:[ T]\d.*)?$/, ([a, b, year]) => day(year, a, b)],
  // Behind a blank a word may stand: `20240313 dev 18C`.
  [/^(\d{4})(\d{2})(\d{2})(?: \p{L}.{0,40})?$/u, ([year, month, own]) => year > 1989 && year < 2040 ? day(year, month, own) : null],
  [/^(\d{1,2})[/\u6708](\d{1,2})\u65e5?$/, ([a, b]) => day(0, a, b)],
];
export function dayIn(text: string): string | null {
  const own = text.normalize("NFKC").trim();
  for (const [pattern, read] of DAYS) {const parts = pattern.exec(own);if (parts) return read(parts.slice(1).map(Number));}
  return null;
}
/** The days that a number of a name can mean: 230407 is one, 0407 is one without its year. */
export function daysOf(number: string): string[] {
  const cut = (...lengths: number[]) => {let at = 0;return lengths.map(length => Number(number.slice(at, at += length)));}, found: Array<string | null> = [];
  if (number.length === 8) {const [year, a, b] = cut(4, 2, 2), [c, d, end] = cut(2, 2, 4);found.push(year > 1989 && year < 2040 ? day(year, a, b) : null, end > 1989 && end < 2040 ? day(end, c, d) : null);}
  if (number.length === 6) {const [a, b, c] = cut(2, 2, 2);found.push(a > 9 && a < 40 ? day(a, b, c) : null, c > 9 && c < 40 ? day(c, a, b) : null);}
  if (number.length === 4) {const [a, b] = cut(2, 2);found.push(day(0, a, b));}
  return found.filter(own => own !== null);
}

/** The pieces of a path, and where each of its folders and the name of the file begins; the last place is the end. */
interface Text {pieces: string[]; starts: number[]}
const textOf = (parts: readonly string[]): Text => parts.map(piecesOf).reduce<Text>(({pieces, starts}, own) => ({pieces: [...pieces, ...own], starts: [...starts, pieces.length + own.length]}), {pieces: [], starts: [0]});
/** What is known of an image: the pieces of its paths (the files as they are called, and the name without its colour), and the
 * numbers of the name and of its folders with the place where each stands. What follows a point is a part of the number before it, and has
 * places of its own: the last number of `HUVEC1.2` is not the 2 of `HUVEC2`. */
interface Known {id: string; texts: Text[]; whole: string[][]; numbers: ReadonlyMap<string, string>; /** The places of numbers that go on behind a point: the 1 of `1.2`. */ headed: ReadonlySet<string>; days: ReadonlySet<string>; names: readonly string[]}
export class Images {
  readonly all: readonly Known[];
  /** The well in every name; null where the names hold none. */
  readonly wells: ReturnType<typeof wellsOfNames>;
  constructor(images: readonly NamedImage[]) {
    const rest = restOf(new Set(images.flatMap(({paths}) => paths)));
    this.all = images.map(({id, paths}) => {
      const [first = ""] = [...paths].sort(), {folders, stem} = splitPath(first), names = rest.get(first)?.names ?? [...folders, stem.replace(ENDING, "")], numbers = new Map<string, string>(), headed = new Set<string>(), days = new Set<string>();
      const texts = [...new Map([...paths.map(path => textOf(path.replaceAll("\\", "/").split("/").filter(Boolean))), textOf(names)].map(own => [own.pieces.join(" "), own])).values()];
      names.forEach((name, level) => {
        const text = name.normalize("NFKC").toLowerCase(), found = [...text.matchAll(PIECE)], raw = found.map(([piece]) => piece), from = names.length - 1 - level, own = raw.flatMap((piece, at) => isNumber(piece) ? [at] : []);
        /** Whether a point alone stands before a piece and a number before that. */
        const goesOn = (at: number) => at > 0 && isNumber(raw[at]) && isNumber(raw[at - 1]) && text.slice(found[at - 1].index + raw[at - 1].length, found[at].index) === ".";
        own.forEach((at, count) => {
          const number = raw[at].replace(/^0+(?=\d)/, ""), before = raw[at - 1], part = goesOn(at) ? " ." : "";
          // The same number by its place from the left, from the right, and by the word before it.
          for (const place of [`${from} < ${count}${part}`, `${from} > ${own.length - 1 - count}${part}`, ...before && !isNumber(before) ? [`${from} ${before}`] : []]) if (!numbers.has(place)) {numbers.set(place, number);if (at + 1 < raw.length && goesOn(at + 1)) headed.add(place);}
          for (const one of daysOf(raw[at])) days.add(one);
          if (raw[at + 2] && isNumber(raw[at + 1]) && isNumber(raw[at + 2])) {const one = dayIn(raw.slice(at, at + 3).join("-"));if (one) days.add(one);}
        });
      });
      return {id, texts, whole: paths.map(path => piecesOf(path.replaceAll("\\", "/").split("/").at(-1)!)), numbers, headed, days, names};
    });
    forgetNames();
    this.wells = wellsOfNames(this.all.map(({id, names}) => ({id, names})));
  }
}

/* ---- Ways of finding ---- */

/** One way of finding: for every image the value that it has, and for every row the values that it speaks of. */
interface Way {
  columns: readonly number[]; by: "name" | "part" | "number" | "well" | "day";
  /** For every image its value; -1 where the column has none of it, -2 where it has several. */
  of: Int32Array;
  rows: ReadonlyMap<number, readonly number[]>;
  /** The columns whose number stands at a place of the names, and those of them of which nobody knows what it means there: some names go
   * on behind it with a point (`1.2` beside `2`). */
  numbered: readonly number[]; unsure: readonly number[];
  /** How many images were found, and with how many different values. */
  found: number; values: number;
}
/** Numbers the texts of a column, and says which rows have each. */
function valuesOf(cells: ReadonlyArray<readonly string[]>) {
  const ids = new Map<string, number>(), rows = new Map<number, number[]>();
  cells.forEach((own, row) => {for (const text of own) {const id = ids.get(text) ?? ids.size;ids.set(text, id);const held = rows.get(id);if (held) {if (held.at(-1) !== row) held.push(row);} else rows.set(id, [row]);}});
  return {ids, rows};
}
function wayOf(columns: readonly number[], by: Way["by"], images: Images, rows: Way["rows"], valueOf: (image: Known) => number, {numbered = [], unsure = []}: Partial<Pick<Way, "numbered" | "unsure">> = {}): Way | null {
  const of = Int32Array.from(images.all, valueOf), own = of.filter(value => value >= 0);
  return own.length ? {columns, by, of, rows, numbered, unsure, found: own.length, values: new Set(own).size} : null;
}

/** Cells that are the name of the file, with or without its folders and its ending. */
function byName(column: number, cells: readonly string[], images: Images): Way | null {
  const {ids, rows} = valuesOf(cells.map(cell => {const own = piecesOf(cell);return own.length ? [own.join(" ")] : [];})), ends = new Map<string, Set<number>>();
  // Every end of a cell from its last folder on: `exp/Rep1/01.tif` is found by `Rep1/01`, and a name that comes twice by its folder.
  cells.forEach(cell => {
    const parts = cell.replaceAll("\\", "/").split("/").map(piecesOf), id = ids.get(parts.flat().join(" "));
    if (id !== undefined) for (let from = parts.length - 1; from >= 0; from--) {const end = parts.slice(from).flat().join(" "), own = ends.get(end) ?? new Set<number>();own.add(id);if (end) ends.set(end, own);}
  });
  return wayOf([column], "name", images, rows, ({texts, whole}) => {
    const found = new Set<number>();
    for (const text of [...texts.map(({pieces}) => pieces), ...whole]) {
      for (let from = 0; from < text.length; from++) {
        const own = ends.get(text.slice(from).join(" "));
        // As much of the path as a cell says, but never less than the whole name of the file.
        if (own && whole.some(name => text.length - from >= name.length && name.every((piece, at) => text.at(at - name.length) === piece))) {
          if (own.size === 1) return [...own][0];
          for (const id of own) found.add(id);
          break;
        }
      }
    }
    return found.size ? -2 : -1;
  });
}
/** Cells that stand in the name as words and numbers one after the other. The longest counts. A number alone can stand anywhere
 * (`3` in S46V3): it is found by its place (byNumber). */
function byPart(columns: readonly number[], cells: ReadonlyArray<readonly string[]>, images: Images): Way | null {
  const {ids, rows} = valuesOf(cells.map(own => own.length > 1 || own.length && !isNumber(own[0]) ? [own.join(" ")] : [])), lengths = [...new Set([...ids.keys()].map(text => text.split(" ").length))].filter(length => length < 60).sort((a, b) => b - a);
  return wayOf(columns, "part", images, rows, ({texts}) => {
    for (const length of lengths) {
      const found = new Set<number>();
      for (const {pieces, starts} of texts) for (let from = 0; from + length <= pieces.length; from++) {
        const to = from + length, id = ids.get(pieces.slice(from, to).join(" "));
        // Over the border of a folder only whole folders and names count: 24-0317-24 is not in `24-0317/24-0317-1`.
        if (id !== undefined && (!starts.some(own => own > from && own < to) || starts.includes(from) && starts.includes(to))) found.add(id);
      }
      if (found.size) return found.size === 1 ? [...found][0] : -2;
    }
    return -1;
  });
}
/** What only counts, beside a number: Mouse 101, No. 3, 「3 匹目」. Any other word is a part of the name: AP23 is not S23. */
const COUNTS = /^(?:no|nr|num|number|id|image|img|picture|photo|file|mouse|animal|rat|donor|patient|subject|sample|slide|section|well|field|fov|series|position|pos|scene|cell|fish|\u756a|\u756a\u53f7|\u753b\u50cf|\u5199\u771f|\u679a|\u679a\u76ee|\u5339|\u5339\u76ee|\u500b\u4f53|\u30de\u30a6\u30b9|\u30e9\u30c3\u30c8|\u60a3\u8005|\u8a66\u6599|\u30b9\u30e9\u30a4\u30c9|\u5207\u7247|\u8996\u91ce|\u7b2c)$/;
/** The number of a cell, where the words beside it only count and are the same in all cells, and several numbers where it says so:
 * `1-5`, `1, 3, 7`, 「1〜3」. */
function numbersIn(cells: readonly string[]): string[][] | null {
  const words = new Map<string, number>(), found = cells.map((cell): string[] | null => {
    const own = piecesOf(cell), numbers = own.filter(isNumber), beside = own.filter(piece => !isNumber(piece));
    if (!own.length) return [];
    if (!numbers.length || !beside.every(piece => COUNTS.test(piece))) return null;
    words.set(beside.join(" "), (words.get(beside.join(" ")) ?? 0) + 1);
    if (numbers.length < 2) return numbers;
    const list: string[] = [];
    for (const part of cell.normalize("NFKC").split(/\s*[,;\u3001\u30fb&+]\s*|\s+and\s+|\n/).filter(Boolean)) {
      const [from, to, ...more] = piecesOf(part).filter(isNumber).map(Number);
      if (from === undefined || more.length || to !== undefined && (!/\d\s*(?:[-\u2013\u2014~\u301c\uff5e:]|to|\u304b\u3089)\s*\D{0,4}\d/i.test(part) || to <= from || to - from > 500)) return null;
      for (let number = from; number <= (to ?? from); number++) list.push(`${number}`);
    }
    return list;
  });
  // A few cells may say something else (a remark, a number that was mistyped): they find nothing.
  const given = found.filter(cell => cell === null || cell.length).length, odd = found.filter(cell => cell === null).length;
  return given > odd && odd <= 0.1 * given && Math.max(...words.values()) >= 0.9 * (given - odd) ? found.map(cell => cell ?? []) : null;
}
const partly = (all: readonly boolean[]) => all.includes(true) && all.includes(false);
/** Cells with a number that stands at one place in all names. Every place that finds images is a way of its own: which of them
 * is meant, the numbers themselves tell, or nobody does. */
function byNumber(column: number, cells: readonly string[], images: Images): Way[] {
  const own = numbersIn(cells);
  if (!own) return [];
  const {ids, rows} = valuesOf(own), places = new Map<string, number>(), ways: Way[] = [], seen = new Set<string>();
  for (const {numbers} of images.all) for (const [place, number] of numbers) if (ids.has(number)) places.set(place, (places.get(place) ?? 0) + 1);
  for (const [place] of [...places].sort((a, b) => b[1] - a[1]).slice(0, 12)) {
    const way = wayOf([column], "number", images, rows, ({numbers}) => {const number = numbers.get(place);return number === undefined ? -1 : ids.get(number) ?? -1;}, {numbered: [column], unsure: partly(images.all.filter(({numbers}) => ids.has(numbers.get(place) ?? "")).map(({headed}) => headed.has(place))) ? [column] : []});
    // Counted from the left and from the right it is mostly the same number.
    const same = way?.of.join(",");
    if (way && !seen.has(same!)) {seen.add(same!);ways.push(way);}
  }
  return ways;
}
function byWell(columns: readonly number[], wells: ReadonlyArray<readonly Well[]>, images: Images): Way | null {
  if (!images.wells || wells.filter(own => own.length).length < 2) return null;
  const {ids, rows} = valuesOf(wells.map(own => own.map(wellKey))), {wells: held} = images.wells;
  return wayOf(columns, "well", images, rows, ({id}) => {const own = held.get(id);return own ? ids.get(wellKey(own)) ?? -1 : -1;});
}
function byDay(column: number, cells: readonly string[], images: Images): Way | null {
  const own = cells.map(dayIn);
  if (own.filter(Boolean).length < 0.8 * cells.filter(Boolean).length) return null;
  const {ids, rows} = valuesOf(own.map(day => day ? [day] : [])), short = new Map([...ids].map(([day, id]) => [day.split("-").slice(-2).join("-"), id]));
  return wayOf([column], "day", images, rows, ({days}) => {
    // A day without its year is one of the table's when no other has the same month and day.
    const found = new Set([...days].flatMap(day => {const id = ids.get(day) ?? (day.split("-").length < 3 || !ids.has(day) && [...ids.keys()].every(known => known.split("-").length < 3) ? short.get(day.split("-").slice(-2).join("-")) : undefined);return id === undefined ? [] : [id];}));
    return found.size > 1 ? -2 : [...found][0] ?? -1;
  });
}

/** Several ways together: an image is found by the rows that all of them find. */
function both(a: Way, b: Way, images: Images): Way | null {
  const ids = new Map<string, number>(), rows = new Map<number, number[]>(), other = new Map<number, number[]>();
  for (const [value, own] of b.rows) for (const row of own) {const held = other.get(row);if (held) held.push(value);else other.set(row, [value]);}
  for (const [value, own] of a.rows) for (const row of own) for (const second of other.get(row) ?? []) {
    const key = `${value} ${second}`, id = ids.get(key) ?? ids.size;
    ids.set(key, id);const held = rows.get(id);if (held) held.push(row);else rows.set(id, [row]);
  }
  let at = 0;
  return wayOf([...a.columns, ...b.columns], a.by, images, rows, () => {const [x, y] = [a.of[at], b.of[at]];at++;return x === -2 || y === -2 ? -2 : x < 0 || y < 0 ? -1 : ids.get(`${x} ${y}`) ?? -1;}, {numbered: [...a.numbered, ...b.numbered], unsure: [...a.unsure, ...b.unsure]});
}

export interface Found {
  /** The columns whose cells find the images, and how. */
  columns: readonly number[]; by: Way["by"];
  /** The rows that speak of every image that was found. */
  rows: ReadonlyMap<string, readonly number[]>;
  /** The columns whose numbers may mean something else in the names: they find the row, and are never counted by themselves. */
  unsure: readonly number[];
}
/** Whether a column holds measurements: 12.4, 0.07. They are the names of no images. */
const decimals = (cells: readonly string[]) => {const given = cells.filter(Boolean);return given.filter(cell => /^-?\d*[.,]\d+(?:e[-+]?\d+)?$/i.test(cell)).length > 0.8 * given.length;};
/** As many columns as are looked at together. */
const TOGETHER = 4;
/** How sure a way is. The whole name of a file is never there by accident, a word or a well seldom, a number easily. */
const SURE: Record<Way["by"], number> = {name: 0, well: 1, part: 1, day: 2, number: 2};
/** The share of the images that a number alone has to find: 1 to 12 are among the last numbers of any names. */
const NUMBERED = 0.6;
/**
 * The best way to find the images, or null. `told`: for every column that may say something about an image, the number of what each
 * row says there (0 where it is empty): the rows found for one image have to agree in them.
 * When two ways are as good and find other rows, both are given: nobody but the researcher knows which one is meant. `only`: the
 * column that has to find them. `measured`: columns with results, which never find an image together with another one by accident.
 */
export function findImages(rows: ReadonlyArray<readonly string[]>, images: Images, told: ReadonlyMap<number, readonly number[]>, only?: number, measured: ReadonlySet<number> = new Set()): Found[] {
  const width = rows[0]?.length ?? 0, size = images.all.length, columns = Array.from({length: width}, (_, column) => ({column, cells: rows.map(row => row[column])})).filter(({column, cells}) => only === undefined ? new Set(cells).size > 1 && !decimals(cells) : only === column && new Set(cells).size > 1);
  const known = new Map<number, Way[]>();
  /** The ways of one kind, looked for when they are needed: most tables name the files. */
  const waysOf = (sure: number): Way[] => {
    const before = known.get(sure);
    if (before) return before;
    const found: Array<Way | null> = [];
    for (const {column, cells} of columns) {
      if (sure === 0) found.push(byName(column, cells, images));
      if (sure === 1) {
        const wells = cells.map(cell => cell ? wellsIn(cell) ?? [] : []);
        if (wells.filter(own => own.length).length > 0.5 * cells.filter(Boolean).length) found.push(byWell([column], wells, images));
        found.push(byPart([column], cells.map(piecesOf), images));
        // The row and the column of a plate in columns of their own.
        for (const [a, b] of column + 1 < width ? [[column, column + 1], [column + 1, column]] : []) {
          const own = rows.map(row => {const [x, y] = [rowIn(row[a]) ?? columnIn(row[a]), columnIn(row[b])];return x === null || y === null ? [] : [{row: x, column: y}];}), lettered = rows.filter(row => rowIn(row[a]) !== null).length > 0.5 * rows.length;
          if (own.filter(well => well.length).length > 0.5 * rows.length && (lettered || images.wells?.sure)) found.push(byWell([a, b], own, images));
        }
      }
      if (sure === 2) found.push(byDay(column, cells, images), ...byNumber(column, cells, images));
    }
    const own = found.filter(way => way !== null);
    known.set(sure, own);return own;
  };
  interface Scored {way: Way; /** Images whose rows agree in everything but the columns that found them. */ agree: number; /** Rows for each image. */ each: number}
  const scored = (way: Way): Scored => {
    const held = [...told].filter(([column]) => !way.columns.includes(column)), seen = new Map<number, number>();
    let agree = 0, count = 0;
    for (const value of way.of) {
      if (value < 0) continue;
      const own = way.rows.get(value)!;
      let share = seen.get(value);
      if (share === undefined) {share = held.length ? held.filter(([, ids]) => own.every(row => ids[row] === ids[own[0]])).length / held.length : 1;seen.set(value, share);}
      agree += share;count += own.length;
    }
    return {way, agree, each: count / way.found};
  };
  // What finds more images whose rows agree; then fewer rows for each of them, fewer columns, and more different values.
  const better = (a: Scored, b: Scored) => Math.abs(b.agree - a.agree) > 0.02 * size ? b.agree - a.agree : Math.abs(a.each - b.each) > 0.05 ? a.each - b.each : a.way.columns.length - b.way.columns.length || SURE[a.way.by] - SURE[b.way.by] || b.way.values - a.way.values;
  /** The ways of one kind, and what they find together with any other column. */
  const best = (sure: number): Scored[] => {
    const single = waysOf(sure).filter(({by, found}) => (found > 1 || size === 1) && (by !== "number" || found >= NUMBERED * size)).map(scored).sort(better);
    let top = single.slice(0, 8), all = top;
    // Whole names whose rows say one thing need nothing more.
    if (!top.length || top[0].each === 1 || sure === 0 && top[0].agree > top[0].way.found - 1e-9) return top;
    const others = [0, 1, 2].flatMap(waysOf).filter(({found, columns}) => found > 0.5 * top[0].way.found && !columns.some(column => measured.has(column)));
    for (let count = 1; count < TOGETHER && top.length; count++) {
      const seen = new Set<string>(), more = top.flatMap(({way, each}) => others.flatMap(other => {
        if (each === 1 || other.columns.some(column => way.columns.includes(column))) return [];
        const key = [...way.columns, ...other.columns].sort((a, b) => a - b).join(" ") + other.of.slice(0, 40).join(",");
        if (seen.has(key)) return [];
        seen.add(key);
        const own = both(way, other, images);
        return own && own.found > 0.9 * way.found ? [scored(own)] : [];
      })).filter(own => own.each < top[0].each - 0.05).sort(better).slice(0, 8);
      all = [...all, ...more].sort(better);top = more;
    }
    return all;
  };
  const given = ({way}: Scored, unsure: readonly number[] = []): Found => ({columns: way.columns, by: way.by, unsure: [...new Set([...way.unsure, ...unsure])], rows: new Map(images.all.flatMap(({id}, at) => way.of[at] < 0 ? [] : [[id, way.rows.get(way.of[at])!] as const]))});
  let first: Scored | undefined, all: Scored[] = [];
  // A surer way is left for another one only where that finds many more images. A word that stands in all names (`Propidium iodide`, a
  // folder that ends in C2) finds every image by the same row and tells nothing: another word or well goes before it, but no number, as
  // 1 to 12 stand in any names.
  for (const sure of [0, 1, 2]) {
    if (first && first.way.found > 0.8 * size) break;
    const every = best(sure), telling = every.filter(({way}) => way.values > 1 && way.found >= 0.9 * every[0].way.found), own = telling.length ? telling : every;
    if (own.length && (!first || own[0].agree > 1.5 * first.way.found)) {[first] = own;all = own;}
  }
  if (!first) return [];
  // Another place of the same number that finds as many images, with as many values, and other rows. Where the rows say the same but for
  // that number itself, only what it counts is open; else the researcher says which number is meant.
  const {way, agree} = first, rowsOf = (own: Way, at: number) => own.of[at] < 0 ? [] : own.rows.get(own.of[at])!, differ = (own: Way, columns: readonly number[]) => own.of.some((_, at) => {const [a] = rowsOf(own, at), [b] = rowsOf(way, at);return a !== undefined && b !== undefined && columns.some(column => (told.get(column)?.[a] ?? rows[a][column]) !== (told.get(column)?.[b] ?? rows[b][column]));});
  const rivals = !way.numbered.length ? [] : all.slice(1).filter(own => own.way.numbered.length === way.numbered.length && own.way.columns.length === way.columns.length && own.way.columns.every(column => way.columns.includes(column))
    && Math.abs(own.agree - agree) <= 0.02 * size && own.way.values > 0.8 * way.values && own.way.of.some((_, at) => rowsOf(own.way, at)[0] !== rowsOf(way, at)[0]));
  const others = [...told.keys()].filter(column => !way.numbered.includes(column)), rival = rivals.find(own => way.by === "number" && way.columns.length === 1 || differ(own.way, others));
  return rival ? [given(first), given(rival)] : [given(first, way.numbered.filter(column => rivals.some(own => differ(own.way, [column]))))];
}
