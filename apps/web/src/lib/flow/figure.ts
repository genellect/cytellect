import type {components} from "../generated";
import {familiesOf} from "./families";
import {formatNumber, formatP} from "../result-summary";

/**
 * The figure beside the images: where every mark of a live comparison stands, in pixels. Small points are the cells (or
 * the images, for a count), large points the runs or animals that n counts, the bar their mean. The values and the tests
 * come from the API as they are; the saved figure is drawn by the analysis package (publication_figure.py).
 */
export type Live = components["schemas"]["LiveComparison"];
/** A group on the axis: its name in the answer, the text below it, and the level it stands in when there is a further difference. */
export interface AxisGroup {condition: string; label: string; level: string | null}
export interface FigureRequest {
  width: number; height: number; groups: readonly AxisGroup[];
  /** The runs in the order of the images; the colour of a run is the same there and here. */
  runs: readonly string[];
  /** Fractions are written in percent. */
  percent: boolean;
  /** Without axis and texts, for the small figures of other measures. */
  small?: boolean;
  /** While the pairs are chosen, those without a p value have a bracket as well. */
  picking?: boolean;
  /** The image that is open: its points stand beside the cloud of their group, where they cover no others. */
  opened?: string | null;
}
export interface Dots {colour: string; path: string}
/** ``hollow``: its groups were taken differently. ``pale``: it has nothing to be compared with, and its mean is without it. */
export interface UnitMark {x: number; y: number; unit: number; colour: string; hollow: boolean; pale: boolean}
export interface FigureLayout {
  plot: {left: number; right: number; top: number; bottom: number};
  ticks: Array<{y: number; text: string}>;
  columns: Array<{condition: string; x: number; half: number; lines: string[]; slanted: boolean}>;
  levels: Array<{label: string; from: number; to: number; y: number}>;
  /** Small points of one colour as one path of round dots, so that thousands stay fast. The runs take turns in several
   * layers: where points cover each other, no run lies above the others. */
  dots: Dots[]; dot: number;
  /** The points of the image that is open, in the colour of their run; they are not among the others. Null when none is here. */
  own: Dots | null;
  /** The place of every small point, in the order of the answer's points. */
  xs: Float32Array; ys: Float32Array;
  joins: Array<{colour: string; path: string}>;
  units: UnitMark[];
  means: Array<{x: number; half: number; y: number}>;
  brackets: Array<{from: number; to: number; y: number; text: string}>;
  /** The p value above each group, when there are too many differences for brackets. */
  above: Array<{x: number; y: number; text: string}>;
}

/** The images that hold the values of these runs or animals. */
export function imagesOf(live: Live, units: readonly string[]): string[] {
  const wanted = new Set(live.units.flatMap(({unit, pair}, index) => units.includes(unit) || pair && units.includes(pair) ? [index] : [])), own = new Set<number>();
  live.points.unit.forEach((unit, at) => {if (wanted.has(unit)) own.add(live.points.image[at]);});
  return live.images.filter((_, image) => own.has(image));
}

/** Okabe and Ito's colours without yellow, as in the saved figure (figure_style.py). */
export const COLOURS = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#000000"];
export const colourOf = (index: number) => COLOURS[index % COLOURS.length];
const UNIT = 13, FONT = 13, LINE = 17, ROW = 24, LAYERS = 8;

/** The width of a text, near enough to break lines: the browser is not asked, so a figure is the same everywhere. */
export const textWidth = (text: string, size = FONT) => [...text].reduce((sum, char) => sum + (/[\u2e80-\uffef]/.test(char) ? 1 : /[ilj.,:;'|!()[\] ]/.test(char) ? .3 : /[A-Zmw%]/.test(char) ? .72 : .56), 0) * size;

/** A name broken at blanks (or inside, where a part alone is too long) into at most three lines. */
export function wrap(text: string, width: number, size = FONT): string[] {
  const lines: string[] = [];
  let line = "";
  const add = (part: string, joint: string) => {
    if (!line) line = part;
    else if (textWidth(line + joint + part, size) <= width) line += joint + part;
    else {lines.push(line);line = part;}
    while (textWidth(line, size) > width && [...line].length > 1) {
      let head = "";
      for (const char of line) {if (head && textWidth(head + char, size) > width) break;head += char;}
      lines.push(head);line = line.slice(head.length);
    }
  };
  // A number stays with its unit.
  for (const part of text.replace(/(\d) (?=\S)/g, "$1\u00a0").split(" ")) add(part, " ");
  if (line) lines.push(line);
  return lines.length > 3 ? [...lines.slice(0, 2), `${[...lines[2]].slice(0, -1).join("")}…`] : lines;
}

/** How high a name stands that is turned by 50 degrees, for each pixel of its length. */
const SLANT = Math.sin(50 / 180 * Math.PI);
/** Whether a name can stand below its group without being broken inside a word. Japanese breaks anywhere. */
const stands = (text: string, width: number) => text.split(" ").every(part => /[\u2e80-\uffef]/.test(part) || textWidth(part) <= width);

/** Round steps that enclose every value; the axis ends on them. */
export function ticksOf(low: number, high: number, wanted = 5): number[] {
  if (!(high > low)) {const around = Math.abs(low) || 1;return ticksOf(low - around / 2, high + around / 2, wanted);}
  const rough = (high - low) / wanted, power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map(own => own * power).find(own => own >= rough * .999)!;
  const first = Math.floor(low / step + 1e-9), last = Math.ceil(high / step - 1e-9);
  return Array.from({length: last - first + 1}, (_, index) => Number(((first + index) * step).toPrecision(12)));
}

/** The numbers of the axis, all with the digits that the step needs. */
export function tickTexts(ticks: readonly number[], percent: boolean): string[] {
  const shown = ticks.map(value => percent ? value * 100 : value), step = shown.length > 1 ? Math.abs(shown[1] - shown[0]) : 1;
  const largest = Math.max(...shown.map(Math.abs));
  if (largest >= 1e6 || (largest > 0 && largest < 1e-3)) return shown.map(value => formatNumber(value).replace(/^-/, "−"));
  const digits = Math.max(0, ...[0, 1, 2, 3, 4, 5].filter(own => Math.abs(step * 10 ** own - Math.round(step * 10 ** own)) > 1e-6).map(own => own + 1));
  return shown.map(value => `${value.toLocaleString("en-US", {minimumFractionDigits: digits, maximumFractionDigits: digits}).replace("-", "−")}${percent ? "%" : ""}`);
}

/** Points of nearly the same height side by side around the middle: a cloud as wide as there are values. Where the widest
 * row has no room, all rows of all groups come closer together, so that the clouds keep their shape and can be compared. */
export function swarms(groups: ReadonlyArray<readonly number[]>, size: number, half: number): number[][] {
  const rows = groups.map(ys => {
    const own = new Map<number, number[]>();
    ys.forEach((y, index) => {const row = Math.round(y / size), found = own.get(row);if (found) found.push(index);else own.set(row, [index]);});
    return [...own.values()];
  });
  const widest = rows.reduce((most, own) => own.reduce((longest, row) => Math.max(longest, row.length), most), 1);
  const step = widest > 1 ? Math.min(size, 2 * half / (widest - 1)) : size;
  return groups.map((ys, group) => {
    const xs = new Array<number>(ys.length).fill(0);
    // The values of a row stand to the left and to the right by turns, so that no side means anything.
    for (const row of rows[group]) row.sort((a, b) => ys[b] - ys[a] || a - b).forEach((index, place) => {xs[index] = ((place % 2 ? 1 : -1) * Math.ceil(place / 2) - (row.length % 2 ? 0 : .5)) * step;});
    return xs;
  });
}

/** Large points beside each other where they would cover each other. */
function spread(ys: readonly number[], size: number): number[] {
  const placed: Array<{x: number; y: number}> = [], xs = new Array<number>(ys.length).fill(0);
  [...ys.keys()].sort((a, b) => ys[a] - ys[b] || a - b).forEach(index => {
    for (let turn = 0; ; turn++) {
      const x = (turn % 2 ? 1 : -1) * Math.ceil(turn / 2) * (size / 2);
      if (placed.every(own => (own.x - x) ** 2 + (own.y - ys[index]) ** 2 >= size ** 2)) {placed.push({x, y: ys[index]});xs[index] = x;return;}
    }
  });
  return xs;
}

/** Rows for the brackets: those that do not meet share one. */
function rowsOf(spans: ReadonlyArray<readonly [number, number]>): number[] {
  const ends: Array<Array<readonly [number, number]>> = [];
  return spans.map(span => {
    let row = ends.findIndex(own => own.every(([from, to]) => span[1] < from || span[0] > to));
    if (row < 0) row = ends.push([]) - 1;
    ends[row].push(span);
    return row;
  });
}

/** The differences with a bracket: those with a p value, and while pairs are chosen the others as well. The shorter a bracket, the
 * lower it stands. ``ends``: the places of its groups, ``over``: the one that is compared. */
interface Bracket {text: string; over: number; ends: [number, number]; row: number}
/** ``shown``: as brackets, or where these would be a tall stair, above the groups that are compared with one other; the table below
 * the figure holds them all. ``taller``: what the brackets need beyond the room that a figure has for three rows of them. */
export function bracketsOf(live: Live, groups: readonly AxisGroup[], picking = false): {brackets: Bracket[]; rows: number; shown: "brackets" | "above" | null; taller: number} {
  const place = new Map(groups.map(({condition}, index) => [condition, index])), seen = ({group_a, group_b}: {group_a: string; group_b: string}) => place.has(group_a) && place.has(group_b);
  const tested = live.comparisons.filter(seen), untested = picking ? live.changes.filter(row => seen(row) && !tested.some(({group_a, group_b}) => group_a === row.group_a && group_b === row.group_b)) : [];
  const all = [...tested.map(row => ({...row, text: formatP(tested.length > 1 ? row.p_holm : row.p_value)})), ...untested.map(row => ({...row, text: ""}))].map(({text, group_a, group_b}) =>
    ({text, from: group_b, over: place.get(group_a)!, ends: [place.get(group_a)!, place.get(group_b)!].sort((a, b) => a - b) as [number, number]})).sort((a, b) => a.ends[1] - a.ends[0] - (b.ends[1] - b.ends[0]) || a.ends[0] - b.ends[0]);
  // Every pair of four groups takes five rows.
  const row = rowsOf(all.map(({ends}) => ends)), rows = Math.max(-1, ...row) + 1, one = new Set(all.map(({from}) => from)).size === 1, shown = !rows ? null : rows <= (one ? 3 : 6) ? "brackets" : one ? "above" : null;
  return {brackets: all.map((own, index) => ({...own, row: row[index]})), rows, shown, taller: shown === "brackets" ? Math.max(0, rows - 3) * ROW : 0};
}

/** Whether the figure tells the runs apart by colour: only where they hold several groups. Otherwise the groups have the colours. */
export const byRun = (live: Live) => live.spec.design?.kind === "paired";

const point = (value: number) => Math.round(value * 10) / 10;

/** Amounts and shares are drawn from 0 on, as in the figure that is saved (publication_figure.py), so that a small change does not
 * look large. A shape has no 0 that says something: its axis goes around its values (group_comparison_contracts.py). */
const SHAPE = /^(?:nucleolar_)?(?:solidity|axis_ratio|eccentricity|circularity)$|^log2_/;

export function layoutOf(live: Live, {width, height, groups, runs, percent, small = false, picking = false, opened = null}: FigureRequest): FigureLayout {
  const place = new Map(groups.map(({condition}, index) => [condition, index])), values = live.points.value, units = live.units;
  const of = (unit: number) => place.get(units[unit].condition) ?? -1;
  let low = Infinity, high = -Infinity;
  for (const value of [...units.map(({value}) => value)]) {low = Math.min(low, value);high = Math.max(high, value);}
  if (!small) for (const value of values) {low = Math.min(low, value);high = Math.max(high, value);}
  if (low > high) [low, high] = [0, 1];
  if (low > 0 && !SHAPE.test(live.spec.selection.metric)) low = 0;
  // Values a little below zero, as some are above a background, do not get a step of the axis for themselves.
  const dips = low < 0 && -low < high * .06, ticks = ticksOf(dips ? 0 : low, high, small ? 3 : 5), texts = small ? [] : tickTexts(ticks, percent);

  // A gap stands between the levels of a further difference.
  const starts = groups.map((group, index) => index > 0 && group.level !== groups[index - 1].level);
  const gaps = starts.filter(Boolean).length, left = small ? 4 : 10 + Math.max(0, ...texts.map(text => textWidth(text, 12))) + 8, right = width - (small ? 4 : 8);
  const column = (right - left) / Math.max(1, groups.length + gaps * .5);
  let shift = 0;
  const middles = groups.map((_, index) => {if (starts[index]) shift += .5;return left + (index + shift + .5) * column;});
  // Where the whole names have no room, the doses of a drug share its name.
  const whole = groups.map(({label}) => label), crowded = (labels: readonly string[]) => !small && labels.some(label => !stands(label, column - 6));
  const {short, families} = crowded(whole) && !gaps ? familiesOf(whole) : {short: whole, families: []};
  const half = Math.min(column * .42, 90), slanted = crowded(short);
  const names = short.map(label => small ? [] : slanted ? [[...label].length > 18 ? `${[...label].slice(0, 17).join("")}…` : label] : wrap(label, column - 6));

  const {brackets, rows, shown} = bracketsOf(live, small ? [] : groups, picking);
  const top = small ? 6 : 10 + (shown === "brackets" ? rows * ROW + 4 : shown ? 22 : 0);
  const lines = Math.max(0, ...names.map(name => name.length)), levelled = !small && (families.length > 0 || groups.some(({level}) => level));
  const below = small ? 6 : slanted ? Math.max(...names.map(([name]) => textWidth(name))) * SLANT + 26 + (levelled ? LINE + 4 : 0) : lines * LINE + 10 + (levelled ? LINE + 6 : 0), bottom = height - below;
  const first = dips ? low : ticks[0], last = ticks[ticks.length - 1], toY = (value: number) => bottom - (value - first) / (last - first) * (bottom - top);

  const matched = byRun(live), runIndex = new Map(runs.map((run, index) => [run, index]));
  const colour = (unit: number) => colourOf(matched ? runIndex.get(units[unit].pair ?? units[unit].unit) ?? 0 : Math.max(0, of(unit)));

  const byGroup: number[][] = groups.map(() => []), xs = new Float32Array(values.length), ys = new Float32Array(values.length);
  values.forEach((value, index) => {ys[index] = toY(value);const own = of(live.points.unit[index]);if (own >= 0) byGroup[own].push(index);});
  const crowd = Math.max(0, ...byGroup.map(own => own.length)), dot = crowd > 3000 ? 2 : crowd > 600 ? 3 : 4.5;
  const paths = new Map<string, string[]>();
  const image = small || opened === null ? -1 : live.images.indexOf(opened), isOwn = (index: number) => live.points.image[index] === image;
  const theirs = image < 0 ? [] : byGroup.flatMap(all => all.filter(isOwn)), others = image < 0 ? byGroup : byGroup.map(all => all.filter(index => !isOwn(index)));
  const clouds = small ? [] : swarms([...others, theirs].map(own => own.map(index => ys[index])), dot, half);
  const steps: string[] = [];
  if (theirs.length) {
    // Beside the others of its group; where both have no room, they come closer together, and stay in their column.
    const group = of(live.points.unit[theirs[0]]), wide = (xs: readonly number[]) => xs.reduce((most, x) => Math.max(most, Math.abs(x)), 0), cloud = clouds[clouds.length - 1];
    const apart = others[group].length ? wide(clouds[group]) + wide(cloud) + dot * 2 : 0, room = Math.min(1, (column / 2 - dot) / (apart + wide(cloud) || 1));
    clouds[group] = clouds[group].map(x => x * room);
    theirs.forEach((index, at) => {xs[index] = middles[group] + (apart + cloud[at]) * room;steps.push(`M${point(xs[index])} ${point(ys[index])}h0`);});
  }
  if (!small) others.forEach((own, group) => {
    own.forEach((index, at) => {
      xs[index] = middles[group] + clouds[group][at];
      const key = `${index % LAYERS} ${colour(live.points.unit[index])}`, path = paths.get(key), step = `M${point(xs[index])} ${point(ys[index])}h0`;
      if (path) path.push(step);else paths.set(key, [step]);
    });
  });

  const marks: UnitMark[] = [];
  groups.forEach((_, group) => {
    const own = units.map((_, index) => index).filter(index => of(index) === group), offsets = spread(own.map(index => toY(units[index].value)), small ? 7 : UNIT);
    own.forEach((unit, at) => marks.push({x: middles[group] + offsets[at], y: toY(units[unit].value), unit, colour: colour(unit), hollow: units[unit].other_settings,
      pale: !units[unit].compared}));
  });
  const joins = matched ? runs.flatMap((run, index) => {
    const own = marks.filter(mark => units[mark.unit].pair === run).sort((a, b) => of(a.unit) - of(b.unit));
    // A further difference is not crossed: what is compared is within a level.
    const parts = own.map((mark, at) => `${at && groups[of(mark.unit)].level === groups[of(own[at - 1].unit)].level ? "L" : "M"}${point(mark.x)} ${point(mark.y)}`);
    return own.length > 1 ? [{colour: colourOf(index), path: parts.join("")}] : [];
  }) : [];

  const levels: FigureLayout["levels"] = [];
  for (const {name, from, to} of families) levels.push({label: name, from: middles[from] - column / 2 + 6, to: middles[to] + column / 2 - 6, y: height - 6});
  if (levelled && !families.length) groups.forEach(({level}, index) => {
    const own = levels[levels.length - 1];
    if (own && !starts[index]) own.to = middles[index] + column / 2 - 6;
    else levels.push({label: level ?? "", from: middles[index] - column / 2 + 6, to: middles[index] + column / 2 - 6, y: height - 6});
  });
  return {
    plot: {left, right, top, bottom}, ticks: texts.map((text, index) => ({y: toY(ticks[index]), text})), dot, xs, ys, joins, units: marks, levels,
    columns: groups.map(({condition}, index) => ({condition, x: middles[index], half, lines: names[index], slanted})),
    dots: [...paths].sort(([a], [b]) => a < b ? -1 : 1).map(([key, steps]) => ({colour: key.split(" ")[1], path: steps.join("")})),
    means: live.means.flatMap(({condition, mean}) => mean === null || !place.has(condition) ? [] : [{x: middles[place.get(condition)!], half: Math.min(half, small ? 14 : 32), y: toY(mean)}]),
    own: theirs.length ? {colour: colour(live.points.unit[theirs[0]]), path: steps.join("")} : null,
    brackets: shown === "brackets" ? brackets.map(({ends, text, row}) => ({from: middles[ends[0]] + 2, to: middles[ends[1]] - 2, y: top - 10 - row * ROW, text})) : [],
    above: shown === "above" ? brackets.map(({text, over: group}) => ({x: middles[group], y: top - 8, text: text.replace("p = ", "").replace("p < ", "< ")})) : [],
  };
}

/** The small point nearest to a place, within a few pixels. */
export function pointAt(layout: FigureLayout, x: number, y: number, within = 9): number | null {
  let best: number | null = null, distance = within ** 2;
  for (let index = 0; index < layout.xs.length; index++) {
    const own = (layout.xs[index] - x) ** 2 + (layout.ys[index] - y) ** 2;
    if (own < distance) {distance = own;best = index;}
  }
  return best;
}
