/**
 * The heights (planes along Z) and the times that the names of one selection count: `z0001`, `_z0_`, `T01`, `time_1`,
 * `ZStep_2/…`.
 *
 * Files that differ only in such a count are planes or moments of one place. Read wrongly, two samples would be added up as
 * planes, or all but the first would wait as its later moments, and nobody would see it. So a count is read where its form
 * leaves no doubt (`z001`), and elsewhere only where the other names of the selection leave none: T1 and T2 may be tumours or
 * treatments, t0 and t6 dishes that were fixed at different hours, Z1 to Z3 zones of a tissue. An amount (t24h, z5um) counts
 * nothing.
 */
import {ACQUISITION, CHANNEL_MARKER, UNIT} from "./channel-words";
import {splitPath, tokens, type Cut, type Range, type Token} from "./name-parts";

export interface Counted {
  /** The numbers as they are written; null where the name counts none. */
  z: number | null; t: number | null;
  /** The path with zeros in their place: all planes and moments of one picture have the same. */
  rest: string;
  /** Where the counts stand in `rest`, with the words that say what they count. */
  cuts: Cut[];
}

const HEIGHT = /^(?:z|zs|zstep|zplane|zslice|zpos(?:ition)?|zlevel|zsection|focal(?:plane)?|plane)$/i;
const TIME = /^(?:t|tp|tpt|tl|time(?:points?|frames?|steps?)?|frame)$/i;
/** The second of two words: z plane 3, time point 2. */
const STEP = /^(?:step|plane|slice|level|position|section|point|frame)$/i;
/** Counts of a place, behind which no sample is named: XY01_T01. */
const PLACE = /^(?:xy|pos|position|series|scene|site|fld|field|z|zs|tile)$/i;
/** Counts behind which programs write that of a time or a plane: exp_w1DAPI_s1_t1, XY01_z1. */
const IN_FRONT = /^(?:w|wv|xy|pos|position|series|scene|site|f|fld|field|z|zs|t|p|m|tile)$/i;

interface Count {
  axis: "z" | "t";
  /** The words in front of the number as they are written, and what stands between them and it. */
  marker: string; gap: string;
  digits: string;
  /** From the marker to the number, with the bracket around it; and the number alone. */
  range: Range; number: Range;
  level: number;
  /** Another count is written on to it (t01z01). `row`: how many stand beside it as programs write them (s1_t1, Z00_C0_T0,
   * t0_xy0_z0). */
  glued: boolean; row: 0 | 1 | 2;
  /** A capital letter with nothing but colours and numbers in front of it: T1_DAPI and DAPI_T001 may be a tumour, and T0003
   * a tomogram. So may HE_T01 and HE_T02: `alone` is a capital T of up to three digits that no position or height stands in front
   * of. What stands behind it says nothing: the images of a tumour are counted as well (T01_XY01). */
  leading: boolean; alone: boolean;
  /** Nothing else is in the name. */
  bare: boolean;
}

/** The marker of the count whose number stands at `at` and is written on to it; empty when it counts nothing known. */
function markerOf(name: readonly Token[], at: number): string {
  const word = name[at - 1];
  return name[at]?.kind === "number" && word && word.kind !== "between" && (ACQUISITION.test(word.text) || CHANNEL_MARKER.test(word.text)) ? word.text.toLowerCase() : "";
}
/** The markers of the last two counts in front of a token, each set apart by a separator. The name of the wave may stand behind
 * its count (w1DAPI_s1_t1, w1DAPI_t1). */
function inFront(name: readonly Token[], from: number): [string, string] {
  const next = (at: number) => {
    let index = name[at - 1]?.kind === "between" ? at - 2 : -1;
    while (index > 0 && name[index].kind !== "number" && name[index - 1].kind !== "between") index--;
    return index;
  };
  const first = next(from), marker = markerOf(name, first);
  return [marker, marker ? markerOf(name, next(first - 1)) : ""];
}
/** Every number of a text that could count heights or times. */
function countsIn(name: readonly Token[], level: number): Count[] {
  const found: Count[] = [];
  for (let at = 1; at < name.length; at++) {
    const {kind, text: digits, start, end} = name[at];
    if (kind !== "number" || !/^\p{Nd}{1,9}$/u.test(digits)) continue;
    const gap = name[at - 1].kind === "between" ? name[at - 1].text : "", word = gap ? at - 2 : at - 1;
    let first = word, marker = name[word]?.text ?? "", axis: Count["axis"] | null = HEIGHT.test(marker) ? "z" : TIME.test(marker) ? "t" : null;
    const lead = name[word - 2]?.text ?? "";
    if (STEP.test(marker) && /^[ _-]$/.test(name[word - 1]?.text ?? "") && /^(?:z|time)$/i.test(lead)) {first = word - 2;marker = lead + marker;axis = /^z$/i.test(lead) ? "z" : "t";}
    const letter = marker.length < 2, usual = letter ? axis === "z" ? /^[ _-]?[[(]?$/ : /^[[(]?$/ : /^[ _.-]{0,2}[[(]?$/;
    if (!axis || !usual.test(gap)) continue;
    // An amount (t24h, z5um), a cell line (T47D, 3T3), a decimal (z_1.72) and the second image of a sample (T1-2) are no counts.
    const next = name[at + 1], after = name[at + 2], before = name[first - 1];
    if (next && next.kind !== "between" && !markerOf(name, at + 2) && (UNIT.test(next.text) || next.kind === "word" && next.text.length < 2)) continue;
    if (next?.kind === "between" && /^[.-]$/.test(next.text) && after?.kind === "number") continue;
    if (letter && before?.kind === "number" && !markerOf(name, first - 1) && !/^0/.test(digits)) continue;
    const bracket = /[[(]$/.test(gap) && next?.kind === "between" && /^[\])]/.test(next.text) ? 1 : 0;
    const wave = name.some((_, index) => /^wv?$/.test(markerOf(name, index))), known = (marker: string) => IN_FRONT.test(marker) || marker === "s" && (wave || axis === "z"), [front, second] = inFront(name, first);
    const behind = (step: number) => name[at + 3 * step - 2]?.kind === "between" ? markerOf(name, at + 3 * step) : "";
    found.push({axis, marker, gap, digits, range: [name[first].start, end + bracket], number: [start, end], level,
      glued: !!markerOf(name, first - 1) || next?.kind !== "between" && !!markerOf(name, at + 2),
      row: known(front) ? known(second) ? 2 : 1 : /^ch?$/.test(front) && known(second) || axis === "t" && IN_FRONT.test(behind(1)) && IN_FRONT.test(behind(2)) ? 2 : axis === "z" && /^(?:t|c|ch|w)$/.test(behind(1)) ? 1 : 0,
      alone: marker === "T" && digits.length < 4 && !PLACE.test(/^ch?$/.test(front) ? second : front),
      leading: letter && /^\p{Lu}/u.test(marker) && name.slice(0, first).every(({kind, text}) => kind !== "word" || CHANNEL_MARKER.test(text)), bare: !first && at + bracket >= name.length - 1});
  }
  return found;
}

/** `texts`: the file name, then its folders from the last to the first; `alike`: the same without what is another one in
 * every file (an identifier). */
interface Named {path: string; texts: string[]; alike: string[]; counts: Count[]}
const withoutIds = (text: string) => tokens(text).reduce((made, {kind, start, end}) => kind === "id" ? made.slice(0, start) + "#".repeat(end - start) + made.slice(end) : made, text);
interface Way {
  /** Whether the names differ in this count alone, and the zeros that stand for its numbers. */
  varies: boolean; zeros: string;
}
/** The path around a count: the same for all numbers that stand there. */
const around = (texts: readonly string[], level: number, [start, end]: Range) => texts.map((text, index) => index === level ? `${text.slice(0, start)}\u0000${text.slice(end)}` : text).join("/");
/** What letters and words are counted in the places of `wanted`. */
function markersAt(names: readonly Named[], wanted: ReadonlySet<string>): Map<string, Set<string>> {
  const found = new Map<string, Set<string>>();
  if (wanted.size) for (const {texts, alike} of names) texts.forEach((text, level) => {
    const name = tokens(text);
    for (let at = 1; at < name.length; at++) {
      if (name[at].kind !== "number" || name[at - 1].kind === "between" || name[at - 1].kind === "id") continue;
      const rest = around(alike, level, [name[at - 1].start, name[at].end]);
      if (wanted.has(rest)) found.set(rest, (found.get(rest) ?? new Set()).add(name[at - 1].text.toLowerCase()));
    }
  });
  return found;
}
/** Whether counts written in one way are heights or times: by their form, or by how the names differ in them. */
function reads(own: ReadonlyArray<{count: Count; rest: string}>, there: ReadonlyMap<string, ReadonlySet<string>>): Way | null {
  const {axis, marker, gap, level} = own[0].count, leading = own.some(({count}) => count.leading), alone = own.some(({count}) => count.alone && !count.glued), bare = own.some(({count}) => count.bare), letter = marker.length < 2, series = new Map<string, Set<number>>(), widths = new Set<number>();
  let padded = false;
  for (const {count: {digits}, rest} of own) {
    // Another letter in its place counts something else: the tumours T01 and T02 beside the normal tissues N01 and N02.
    if ([...there.get(rest) ?? []].some(other => other !== marker.toLowerCase())) return null;
    widths.add(digits.length);padded ||= /^0\d/.test(digits);series.set(rest, (series.get(rest) ?? new Set()).add(valueOf(digits)));
  }
  const values = [...new Set([...series.values()].flatMap(set => set.size > 1 ? [...set] : []))].sort((a, b) => a - b), size = values.length, varies = size > 1;
  const width = widths.size < 2 && padded ? [...widths][0] : 1, gaps = varies ? values[size - 1] - values[0] + 1 - size : 0;
  // A long series may lack a few.
  const whole = varies && gaps <= size / 10;
  const glued = own.every(({count}) => count.glued), row = Math.min(...own.map(({count}) => count.row));
  const sure = (): boolean => {
    if (leading) return width > 1 && glued || axis === "z" && whole && values[0] < 2 && size > 4;
    if (alone && !/[[(]$/.test(gap)) return false;
    if (width > 2 || /[[(]$/.test(gap)) return !bare || whole;
    // A count that is the same in all names is one where only software writes it.
    if (!varies) return width > 1 && glued || !letter && level > 0 && /^(?:z|time)(?:step|point)/i.test(marker);
    // Z1 to Z3 may be zones of a tissue, whatever is counted beside them; none is called Z0.
    if (marker === "Z" && width < 2) return whole && (glued || values[0] === 0 || values[0] === 1 && size > 4);
    if (axis === "z") return width > 1 || whole && (!letter || glued || row > 0 || values[0] === 0 || size > 3);
    if (width > 1 || glued) return whole;
    return whole && (letter ? row > (marker === "t" ? 0 : 1) || size > 9 : /^t[pl]/i.test(marker) ? size > 4 : values[0] < 2 || size > 9);
  };
  return sure() ? {varies, zeros: "0".repeat(widths.size < 2 ? [...widths][0] : 1)} : null;
}
const valueOf = (digits: string) => Number(digits.normalize("NFKC"));

/** Reads the heights and times of all names of a selection. */
export function countsOf(paths: readonly string[]): Map<string, Counted> {
  const names = paths.map((path): Named => {const {folders, stem} = splitPath(path), texts = [stem, ...folders.toReversed()];return {path, texts, alike: texts.map(withoutIds), counts: texts.flatMap((text, level) => countsIn(tokens(text), level))};});
  // Counts written in one way are judged together: the same words in the same place among the counts of a name.
  const ways = new Map<string, Array<{count: Count; rest: string}>>();
  for (const {alike, counts} of names) counts.forEach((count, index) => {
    const same = (other: Count) => other.level === count.level && other.marker === count.marker && other.gap === count.gap, way = [count.level, count.marker, count.gap, counts.slice(0, index).filter(same).length].join("\u0000"), own = ways.get(way), one = {count, rest: around(alike, count.level, count.range)};
    if (own) own.push(one);else ways.set(way, [one]);
  });
  const there = markersAt(names, new Set([...ways.values()].flatMap(own => own.map(({rest}) => rest)))), read = new Map<Count, Way>();
  for (const own of ways.values()) {const way = reads(own, there);if (way) for (const {count} of own) read.set(count, way);}
  return new Map(names.map(({path, texts, counts}): [string, Counted] => {
    // Of two counts of times in one path (TimePoint_1/x_t01) the one that changes is read, first that of the file name, and
    // there the last: what stands in front belongs to the sample.
    const pick = (axis: Count["axis"]) => {const own = counts.filter(count => count.axis === axis && read.has(count)), change = own.filter(count => read.get(count)!.varies);return change.findLast(({level}) => level === change[0].level) ?? own[0];};
    const z = pick("z"), t = pick("t"), cuts: Cut[] = [];
    const rest = texts.map((text, level) => {
      let made = "", at = 0;
      for (const count of [z, t].filter(own => own?.level === level).sort((a, b) => a!.range[0] - b!.range[0]) as Count[]) {
        const {range: [first, last], number: [start, end]} = count, from = made.length + first - at;
        made += text.slice(at, start) + read.get(count)!.zeros + text.slice(end, last);
        cuts.push({level, range: [from, made.length]});at = last;
      }
      return made + text.slice(at);
    });
    return [path, {z: z ? valueOf(z.digits) : null, t: t ? valueOf(t.digits) : null, rest: rest.toReversed().join("/") + splitPath(path).ending, cuts}];
  }));
}
