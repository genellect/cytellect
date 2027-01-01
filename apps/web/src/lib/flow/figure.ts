import type {components} from "../generated";
import {familiesOf} from "./families";
import {beeswarm} from "./beeswarm";

/**
 * The figure beside the images: where every mark of a live comparison stands, in pixels. It is the figure that is saved
 * (publication_figure.py), as wide as the screen allows: small points are the cells (or the images, for a count), large points the
 * runs or animals that n counts, the bar their mean with its 95% interval. The axis, the intervals and what stands on the brackets come
 * from the API as they are; the sizes of the marks and the rule by which the points stand beside each other are those of that file.
 */
export type Live = components["schemas"]["LiveComparison"];
/** A group on the axis: its name in the answer, the text below it, and the level it stands in when there is a further difference. */
export interface AxisGroup {condition: string; label: string; level: string | null}
export interface FigureRequest {
  width: number; height: number; groups: readonly AxisGroup[];
  /** Without axis and texts, for the small figures of other measures. */
  small?: boolean;
  /** While the pairs are chosen, those without a p value have a bracket as well. */
  picking?: boolean;
  /** The image that is open: its points are drawn above the others, where they stand. */
  opened?: string | null;
}
export interface Dots {colour: string; path: string}
/** ``hollow``: its groups were taken differently. ``pale``: it has nothing to be compared with, and its mean is without it. */
export interface UnitMark {x: number; y: number; unit: number; colour: string; hollow: boolean; pale: boolean; square: boolean}
export interface FigureLayout {
  plot: {left: number; right: number; top: number; bottom: number};
  /** How large the marks are and how thick the lines. */
  marks: Marks;
  ticks: Array<{y: number; text: string}>;
  /** Where nothing has changed, for a measure that can lie on both sides of it. */
  zero: number | null;
  columns: Array<{condition: string; x: number; lines: string[]; n: string; slanted: boolean}>;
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
  intervals: Array<{x: number; from: number; to: number}>;
  brackets: Array<{from: number; to: number; y: number; lines: string[]; x: number}>;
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
/** Beside a run that holds a single group, and where there are more runs than colours. */
export const GREY = "#6B6B6B";
/** The colour of a run. ``runs``: those that have one, in the order of the saved figure. */
export const runColour = (runs: readonly string[], run: string | null) => {const at = run === null ? -1 : runs.indexOf(run);return at < 0 ? GREY : colourOf(at);};
/** Rep2 before Rep10, as the saved figure orders the runs (publication_figure.py, natural_order). */
export function naturalOrder(names: readonly string[]): string[] {
  const parts = (name: string) => name.split(/(\d+)/).map((part, index) => index % 2 ? Number(part) : part.toLowerCase());
  return [...names].sort((one, other) => {
    const [a, b] = [parts(one), parts(other)], at = a.findIndex((part, index) => part !== b[index]);
    return at < 0 ? a.length - b.length : b[at] === undefined ? 1 : a[at] < b[at] ? -1 : 1;
  });
}

const FONT = 13, LINE = 17, LAYERS = 8;
/** The sizes of the saved figure (publication_figure.py), in points of a page: a figure 50 mm high whose groups stand 11 mm apart. On the
 * screen all of them grow together with the figure, so that the clouds have the same shape. */
const HIGH = 50 / 25.4 * 72, APART = 11 / 25.4 * 72, MM = 72 / 25.4;
const MARKS = {unit: Math.sqrt(26), edge: .5, hollow: 1.1, join: .6, mean: 1.1, interval: .7, cap: 2.2};
export type Marks = typeof MARKS;
/** The room below the end of the axis, by its share of the length: for half a mark. */
const END_MARGIN = .03;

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

/** What stands above two groups. ``ends``: the places of these groups. */
interface Bracket {lines: string[]; ends: [number, number]; row: number}
/** A line that is too long for the figure has its parenthesis below it. */
const fitted = (line: string, width: number) => {const at = line.lastIndexOf(" (");return at < 0 || textWidth(line, 12.5) <= width ? [line] : [line.slice(0, at), line.slice(at + 1)];};
/** The brackets of the saved figure, in its rows: the shorter one stands lower, and those that do not cross share a row. While the pairs
 * are chosen, every pair has one, also without a p value. ``taller``: the height that they need beyond that of three rows. */
export function bracketsOf(live: Live, groups: readonly AxisGroup[], picking = false, width = Infinity): {brackets: Bracket[]; heights: number[]; taller: number} {
  const place = new Map(groups.map(({condition}, index) => [condition, index])), told = new Map(live.brackets.map(({left, right, lines}) => [`${left}\n${right}`, lines]));
  const pairs = picking ? live.changes.map(({group_a, group_b}) => ({left: group_b, right: group_a, lines: told.get(`${group_b}\n${group_a}`)?.slice(-1) ?? []})) : live.brackets;
  const all = pairs.flatMap(({left, right, lines}) => place.has(left) && place.has(right) ? [{lines: lines.flatMap(line => fitted(line, width)), ends: [place.get(left)!, place.get(right)!].sort((a, b) => a - b) as [number, number]}] : [])
    .sort((a, b) => a.ends[1] - a.ends[0] - (b.ends[1] - b.ends[0]) || a.ends[0] - b.ends[0]);
  const rows: Bracket[][] = [];
  for (const one of all) {
    let row = rows.findIndex(own => own.every(({ends}) => one.ends[1] <= ends[0] || one.ends[0] >= ends[1]));
    if (row < 0) row = rows.push([]) - 1;
    rows[row].push({...one, row});
  }
  const heights = rows.map(own => Math.max(1, ...own.map(({lines}) => lines.length)) * LINE + 7);
  // Every pair of four groups takes five rows; more of them are a stair that nobody reads.
  return rows.length > 6 ? {brackets: [], heights: [], taller: 0} : {brackets: rows.flat(), heights, taller: Math.max(0, heights.reduce((sum, own) => sum + own, 0) - 72)};
}

/** Whether the figure tells the runs apart by colour: only where they hold several groups. Otherwise the groups have the colours. */
export const byRun = (live: Live) => live.runs.length > 0;

const point = (value: number) => Math.round(value * 10) / 10;

export function layoutOf(live: Live, {width, height, groups, small = false, picking = false, opened = null}: FigureRequest): FigureLayout {
  const place = new Map(groups.map(({condition}, index) => [condition, index])), values = live.points.value, units = live.units;
  const of = (unit: number) => place.get(units[unit].condition) ?? -1;
  // A small figure has the runs alone, and goes around them.
  const around = () => {const own = units.map(({value}) => value), low = own.length ? Math.min(...own) : 0, high = own.length ? Math.max(...own) : 1, ticks = ticksOf(low > 0 && live.axis.bottom === 0 ? 0 : low, high, 3);return [ticks[0], ticks[ticks.length - 1]];};
  const [low, high] = small ? around() : [live.axis.bottom, live.axis.top], texts = small ? [] : live.axis.ticks.map(({text}) => text);

  // A gap stands between the levels of a further difference.
  const starts = groups.map((group, index) => index > 0 && group.level !== groups[index - 1].level);
  const gaps = starts.filter(Boolean).length, left = small ? 4 : 10 + Math.max(0, ...[...texts, live.axis.multiplier].map(text => textWidth(text, 12))) + 8, right = width - (small ? 4 : 8);
  const column = (right - left) / Math.max(1, groups.length + gaps * .5);
  let shift = 0;
  const middles = groups.map((_, index) => {if (starts[index]) shift += .5;return left + (index + shift + .5) * column;});
  // Where the whole names have no room, the doses of a drug share its name.
  const whole = groups.map(({label}) => label), crowded = (labels: readonly string[]) => !small && labels.some(label => !stands(label, column - 6));
  const {short, families} = crowded(whole) && !gaps ? familiesOf(whole) : {short: whole, families: []};
  const slanted = crowded(short);
  const names = short.map(label => small ? [] : slanted ? [[...label].length > 18 ? `${[...label].slice(0, 17).join("")}…` : label] : wrap(label, column - 6));

  const {brackets, heights} = bracketsOf(live, small ? [] : groups, picking, right - left), rows = heights.reduce((sum, own) => sum + own, 0);
  const top = small ? 6 : 12 + (rows ? rows + 10 : 0), n = new Map(live.means.map(own => [own.condition, own.n]));
  const lines = Math.max(0, ...names.map(name => name.length)), levelled = !small && (families.length > 0 || groups.some(({level}) => level));
  // The names, n below them, and the levels.
  const below = small ? 6 : (slanted ? Math.max(...names.map(([name]) => textWidth(name))) * SLANT + 26 : lines * LINE + 10) + LINE + (levelled ? LINE + 6 : 0), bottom = height - below;
  const first = low - (small ? 0 : END_MARGIN * (high - low)), scale = (bottom - top) / (high - first), toY = (value: number) => bottom - (value - first) * scale;

  // The size of a point of the page on the screen.
  const size = Math.max(1.3, Math.min(height / HIGH, column / APART)), marks = Object.fromEntries(Object.entries(MARKS).map(([name, own]) => [name, own * size])) as Marks;
  const matched = live.spec.design?.kind === "paired", coloured = byRun(live);
  const colour = (unit: number) => coloured ? runColour(live.runs, units[unit].pair) : colourOf(Math.max(0, of(unit)));

  const byGroup: number[][] = groups.map(() => []), xs = new Float32Array(values.length), ys = new Float32Array(values.length);
  values.forEach((value, index) => {ys[index] = toY(value);const own = of(live.points.unit[index]);if (own >= 0) byGroup[own].push(index);});
  const crowd = Math.max(0, ...byGroup.map(own => own.length)), dot = Math.sqrt(crowd <= 40 ? 7 : crowd <= 150 ? 4.5 : crowd <= 600 ? 2.6 : 1.4) * size;
  const image = small || opened === null ? -1 : live.images.indexOf(opened), paths = new Map<string, string[]>(), steps: string[] = [];
  if (!small) byGroup.forEach((own, group) => {
    const places = beeswarm(own.map(index => values[index]), {dx: dot * 1.05, dy: dot * 1.05 / scale, half: Math.min(.33 * column, 9 * MM * size)});
    own.forEach((index, at) => {
      xs[index] = middles[group] + places[at];
      const step = `M${point(xs[index])} ${point(ys[index])}h0`;
      if (live.points.image[index] === image) {steps.push(step);return;}
      const key = `${index % LAYERS} ${colour(live.points.unit[index])}`, path = paths.get(key);
      if (path) path.push(step);else paths.set(key, [step]);
    });
  });
  const theirs = image < 0 ? -1 : live.points.image.indexOf(image);

  const placed: UnitMark[] = [];
  groups.forEach((_, group) => {
    const own = units.map((_, index) => index).filter(index => of(index) === group), across = small ? 7 : marks.unit;
    const offsets = beeswarm(own.map(index => units[index].value), {dx: across, dy: across / scale, half: Math.min(.18 * column, 4.5 * MM * size)});
    own.forEach((unit, at) => placed.push({x: middles[group] + offsets[at], y: toY(units[unit].value), unit, colour: colour(unit), hollow: units[unit].other_settings,
      // More runs than colours: the next ones are squares.
      pale: !units[unit].compared, square: coloured && live.runs.indexOf(units[unit].pair ?? "") >= COLOURS.length}));
  });
  const joins = matched ? naturalOrder([...new Set(units.flatMap(({pair}) => pair ?? []))]).flatMap(run => {
    const own = placed.filter(mark => units[mark.unit].pair === run).sort((a, b) => of(a.unit) - of(b.unit));
    // A further difference is not crossed: what is compared is within a level.
    const parts = own.map((mark, at) => `${at && groups[of(mark.unit)].level === groups[of(own[at - 1].unit)].level ? "L" : "M"}${point(mark.x)} ${point(mark.y)}`);
    return own.length > 1 ? [{colour: coloured ? runColour(live.runs, run) : GREY, path: parts.join("")}] : [];
  }) : [];

  const levels: FigureLayout["levels"] = [];
  for (const {name, from, to} of families) levels.push({label: name, from: middles[from] - column / 2 + 6, to: middles[to] + column / 2 - 6, y: height - 6});
  if (levelled && !families.length) groups.forEach(({level}, index) => {
    const own = levels[levels.length - 1];
    if (own && !starts[index]) own.to = middles[index] + column / 2 - 6;
    else levels.push({label: level ?? "", from: middles[index] - column / 2 + 6, to: middles[index] + column / 2 - 6, y: height - 6});
  });
  return {
    plot: {left, right, top, bottom}, ticks: small ? [] : live.axis.ticks.map(({value, text}) => ({y: toY(value), text})), zero: !small && low < 0 && high > 0 ? toY(0) : null, dot, xs, ys, joins, units: placed, marks, levels,
    columns: groups.map(({condition}, index) => ({condition, x: middles[index], lines: names[index], n: n.has(condition) ? `n = ${n.get(condition)}` : "", slanted})),
    dots: [...paths].sort(([a], [b]) => a < b ? -1 : 1).map(([key, steps]) => ({colour: key.split(" ")[1], path: steps.join("")})),
    means: live.means.flatMap(({condition, mean}) => mean === null || !place.has(condition) ? [] : [{x: middles[place.get(condition)!], half: Math.min(.27 * column, small ? 14 : 5 * MM * size), y: toY(mean)}]),
    intervals: small ? [] : live.means.flatMap(({condition, ci_low, ci_high}) => ci_low === null || ci_high === null || !place.has(condition) ? [] : [{x: middles[place.get(condition)!], from: toY(ci_low), to: toY(ci_high)}]),
    own: steps.length ? {colour: colour(live.points.unit[theirs]), path: steps.join("")} : null,
    brackets: brackets.map(({ends, lines, row}) => {
      const [from, to] = ends.map(end => middles[end]), wide = Math.max(0, ...lines.map(line => textWidth(line, 12.5))) / 2;
      return {from, to, lines, y: top - 8 - heights.slice(0, row).reduce((sum, own) => sum + own, 0), x: Math.min(Math.max((from + to) / 2, wide), Math.max(width - wide, wide))};
    }),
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
