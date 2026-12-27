import {describe, expect, it} from "vitest";
import {COLOURS, bracketsOf, imagesOf, layoutOf, pointAt, swarms, textWidth, tickTexts, ticksOf, wrap, type AxisGroup, type Live} from "./figure";
import {liveOf, type Cells} from "./live-fixture";

const axis = (live: Live, levels?: string[]): AxisGroup[] => live.spec.conditions.map((condition, index) => ({condition, label: condition, level: levels?.[index] ?? null}));
const draw = (live: Live, more: Partial<Parameters<typeof layoutOf>[1]> = {}) =>
  layoutOf(live, {width: 560, height: 420, groups: axis(live), runs: [...new Set(live.units.map(({unit}) => unit))], percent: false, ...more});
const cells = (groups: string[], runs: string[], values: (group: number, run: number) => number[]): Cells =>
  Object.fromEntries(groups.map((group, g) => [group, Object.fromEntries(runs.map((run, r) => [run, {[`${group}-${run}`]: values(g, r)}]))]));

describe("the axis", () => {
  it.each([[310, 4060, [0, 1000, 2000, 3000, 4000, 5000]], [1010, 1290, [1000, 1100, 1200, 1300]], [-3, 9, [-5, -2.5, 0, 2.5, 5, 7.5, 10]], [.12, .66, [0, .2, .4, .6, .8]]])(
    "ends on round numbers around %d to %d", (low, high, ticks) => expect(ticksOf(low, high)).toEqual(ticks));
  it("has a length also when all values are the same", () => {
    for (const value of [0, 7, -2]) {const ticks = ticksOf(value, value);expect(ticks[0]).toBeLessThan(value);expect(ticks.at(-1)).toBeGreaterThan(value);}
  });
  it("writes every number with the digits of the step", () => {
    expect(tickTexts([0, .5, 1], false)).toEqual(["0.0", "0.5", "1.0"]);
    expect(tickTexts([-2000, 0, 2000], false)).toEqual(["−2,000", "0", "2,000"]);
    expect(tickTexts([0, .2, .4], true)).toEqual(["0%", "20%", "40%"]);
    expect(tickTexts([0, .25, .5], false)).toEqual(["0.00", "0.25", "0.50"]);
  });
});

describe("names", () => {
  it("breaks at blanks, keeps a number with its unit, and breaks Japanese anywhere", () => {
    expect(wrap("Drug B 10 µM", 80)).toEqual(["Drug B", "10\u00a0µM"]);
    expect(wrap("とても長い名前の群", 60).every(line => textWidth(line) <= 60)).toBe(true);
    expect(wrap("a b c d e f g h i j k l m n o p", 20)).toHaveLength(3);
  });
});

describe("the points of the image that is open", () => {
  const live = liveOf({A: {r1: {a1: [1, 2, 2, 2], a2: [2, 2, 3]}, r2: {a3: [2]}}, B: {r1: {b1: [4]}, r2: {b2: [5, 6]}}}, {matched: true});
  const places = (path: string) => [...path.matchAll(/M([\d.]+) ([\d.]+)h0/g)].map(([, x, y]) => [Number(x), Number(y)]);
  it.each([560, 330, 160])("stand beside the others of their group in the colour of their run, cover none, and stay in their column at %d px", width => {
    const runs = ["r1", "r2"], closed = draw(live, {runs, width}), figure = draw(live, {runs, width, opened: "a2"}), own = places(figure.own!.path), others = places(figure.dots.map(({path}) => path).join(""));
    expect(closed.own).toBeNull();expect(figure.own!.colour).toBe(COLOURS[0]);expect(draw(live, {runs, width, opened: "b2"}).own!.colour).toBe(COLOURS[1]);
    // Each point is there once, at the height of its value.
    expect([own.length, others.length]).toEqual([3, 8]);expect(figure.ys).toEqual(closed.ys);
    const [first, second] = figure.columns, left = Math.min(...own.map(([x]) => x)), group = others.filter(([x]) => x < (first.x + second.x) / 2).map(([x]) => x);
    expect(left).toBeGreaterThan(Math.max(...group));expect(Math.max(...own.map(([x]) => x))).toBeLessThan((first.x + second.x) / 2);
    // They are found where they are seen, and nothing else moves: groups, means, runs.
    live.points.image.forEach((image, index) => {if (live.images[image] === "a2") expect(own.some(([x]) => Math.abs(x - figure.xs[index]) < .06)).toBe(true);});
    expect({...figure, dots: 0, own: 0, xs: 0}).toEqual({...closed, dots: 0, own: 0, xs: 0});
  });
  it("change nothing when the figure does not hold the image, and stay in the middle where they are alone", () => {
    const runs = ["r1", "r2"], closed = draw(live, {runs});expect(draw(live, {runs, opened: "elsewhere"})).toEqual(closed);
    const alone = liveOf({A: {r1: {a: [1]}}, B: {r1: {b: [2]}}}), figure = draw(alone, {opened: "a"});expect(places(figure.own!.path)[0][0]).toBeCloseTo(figure.columns[0].x, 0);
  });
});

describe("the clouds", () => {
  it("keep every value, stand around the middle, and do not cover each other while there is room", () => {
    const ys = [[10, 10.5, 11, 40, 41, 90]], [xs] = swarms(ys, 5, 50);
    expect(xs).toHaveLength(6);
    expect(xs[5]).toBeCloseTo(0);
    ys[0].forEach((y, a) => ys[0].forEach((other, b) => {if (a < b) expect(Math.hypot(xs[a] - xs[b], y - other)).toBeGreaterThanOrEqual(4.9);}));
  });
  it("become narrower together where one has no room", () => {
    const [wide, thin] = swarms([Array<number>(101).fill(10), Array<number>(11).fill(10)], 5, 50);
    expect([Math.min(...wide), Math.max(...wide)]).toEqual([-50, 50]);
    expect([Math.min(...thin), Math.max(...thin)]).toEqual([-5, 5]);
  });
});

describe("the figure", () => {
  const runs = ["Rep1", "Rep2", "Rep3"], four = ["DMSO", "A", "B", "C"];
  const matched = liveOf(cells(four, runs, (g, r) => [100 + 40 * g + 10 * r, 130 + 40 * g + 12 * r]), {matched: true, control: "DMSO"});

  it("begins the axis at nothing for an amount, and around the values for a shape", () => {
    const live = liveOf(cells(["A", "B"], ["1", "2", "3"], (g, r) => [90 + 4 * g + r, 92 + 4 * g + r])), texts = (own: Live) => draw(own).ticks.map(({text}) => text);
    expect(texts(live)[0]).toBe("0");
    expect(Number(texts({...live, spec: {...live.spec, selection: {...live.spec.selection, metric: "circularity"}} as Live["spec"]})[0])).toBeGreaterThan(80);
  });
  it("draws every value, run and mean inside the plot", () => {
    const figure = draw(matched), {left, right, top, bottom} = figure.plot;
    expect(figure.units).toHaveLength(12);
    expect(figure.means).toHaveLength(4);
    // Values on different scales have no mean: their points are drawn, and no line.
    const [first, ...others] = matched.means, lineless = draw({...matched, means: [{...first, mean: null, mean_missing_reason: "values_on_different_scales"}, ...others]});
    expect([lineless.means.length, lineless.units.length]).toEqual([3, figure.units.length]);
    expect(figure.dots.map(({path}) => path.split("M").length - 1).reduce((a, b) => a + b)).toBe(24);
    for (const [x, y] of [...figure.units.map(({x, y}) => [x, y]), ...[...figure.xs].map((x, index) => [x, figure.ys[index]])]) {
      expect(x).toBeGreaterThan(left);expect(x).toBeLessThan(right);expect(y).toBeGreaterThanOrEqual(top);expect(y).toBeLessThanOrEqual(bottom);
    }
  });
  it("joins the runs in their own colours, and gives the groups the colours where nothing is matched", () => {
    expect(draw(matched).joins.map(({colour}) => colour)).toEqual(COLOURS.slice(0, 3));
    // The order of the rows of the images decides, not that of the answer.
    expect(draw(matched, {runs: ["Rep3", "Rep2", "Rep1"]}).units.find(({unit}) => matched.units[unit].unit === "Rep3")!.colour).toBe(COLOURS[0]);
    const apart = liveOf(cells(["WT", "KO"], ["a", "b", "c"], (g, r) => [g + r]), {matched: false});
    expect(draw(apart).joins).toEqual([]);
    expect(new Set(draw(apart).units.map(({unit, colour}) => `${apart.units[unit].condition} ${colour}`))).toEqual(new Set([`WT ${COLOURS[0]}`, `KO ${COLOURS[1]}`]));
  });
  it("keeps the place of a group whose images are not measured yet", () => {
    const waiting = {...matched, units: matched.units.filter(({condition}) => condition !== "B"), means: matched.means.filter(({condition}) => condition !== "B"),
      comparisons: [], points: {unit: [], image: [], region: [], value: []}};
    const figure = draw(waiting);
    expect(figure.columns.map(({condition}) => condition)).toEqual(four);
    expect(figure.columns.map(({x}) => x)).toEqual(draw({...matched, comparisons: []}).columns.map(({x}) => x));
  });
  it("puts p values on brackets, side by side where they do not meet, and above the groups when there are many", () => {
    expect(draw(matched).brackets.map(({text}) => text)).toEqual(matched.comparisons.map(row => `p = ${row.p_holm}`));
    expect(new Set(draw(matched).brackets.map(({y}) => y)).size).toBe(3);
    const pairs = {...matched, comparisons: [matched.comparisons[0], {...matched.comparisons[2], group_b: "B"}]};
    expect(new Set(draw(pairs).brackets.map(({y}) => y)).size).toBe(1);
    const many = ["ctrl", ..."abcdef"], figure = draw(liveOf(cells(many, runs, (g, r) => [g + r]), {matched: true, control: "ctrl"}));
    expect(figure.brackets).toEqual([]);
    expect(figure.above).toHaveLength(6);
  });
  it("has a bracket for every pair of four groups, and more height for them", () => {
    const every = four.flatMap((from, index) => four.slice(index + 1).map(to => [to, from])), values = cells(four, runs, (g, r) => [100 + 40 * g + 10 * r]), live = liveOf(values, {matched: true, chosen: every});
    expect(bracketsOf(live, axis(live))).toMatchObject({rows: 5, shown: "brackets", taller: 48});
    const {brackets, plot} = draw(live, {height: 468});
    expect(brackets).toHaveLength(6);expect(Math.min(...brackets.map(({y}) => y))).toBeGreaterThan(12);expect(Math.max(...brackets.map(({y}) => y))).toBeLessThan(plot.top);
    // No two of one height meet.
    brackets.forEach((one, index) => brackets.slice(index + 1).filter(({y}) => y === one.y).forEach(({from, to}) => expect(to < one.from || from > one.to).toBe(true)));
    // Too many for a figure: the table below it holds them.
    const seven = ["ctrl", ..."abcdef"], crowded = liveOf(cells(seven, runs, (g, r) => [g + r]), {matched: true, chosen: seven.flatMap((from, index) => seven.slice(index + 1).map(to => [to, from]))});
    expect(bracketsOf(crowded, axis(crowded))).toMatchObject({shown: null, taller: 0});expect(draw(crowded)).toMatchObject({brackets: [], above: []});
    // While the pairs are chosen, those without a p value are seen as well.
    const once = liveOf(cells(four, ["Rep1"], g => [100 + 40 * g]), {chosen: [["B", "A"]], tested: false});
    expect(draw(once).brackets).toEqual([]);expect(draw(once, {picking: true}).brackets).toEqual([expect.objectContaining({text: ""})]);
  });
  it("shows runs taken with other settings hollow", () => {
    expect(draw({...matched, units: matched.units.map(unit => ({...unit, other_settings: unit.pair === "Rep2"}))}).units.filter(({hollow}) => hollow).map(({unit}) => matched.units[unit].unit)).toEqual(["Rep2", "Rep2", "Rep2", "Rep2"]);
  });
  it("finds the images of a run in all its groups", () => {
    const images = imagesOf(matched, ["Rep2"]);
    expect(images).toHaveLength(matched.images.length / runs.length);
    expect(images.every(image => matched.points.image.some((at, index) => matched.images[at] === image && matched.units[matched.points.unit[index]].pair === "Rep2"))).toBe(true);
  });
  it("shows a run that has nothing to be compared with pale, also without a p value", () => {
    const live = {...matched, units: matched.units.map((unit, index) => ({...unit, compared: index !== 0}))};
    for (const shown of [true, false]) expect(draw({...live, p_value: {...live.p_value, shown}}).units.filter(({pale}) => pale).map(({unit}) => unit)).toEqual([0]);
  });
  it("sets the levels of a further difference apart and joins nothing across them", () => {
    const figure = draw(matched, {groups: axis(matched, ["HeLa", "HeLa", "A549", "A549"])});
    expect(figure.levels.map(({label}) => label)).toEqual(["HeLa", "A549"]);
    const [a, b, c] = figure.columns.map(({x}) => x);
    expect(c - b).toBeGreaterThan(b - a);
    expect(figure.joins[0].path.split("M")).toHaveLength(3);
  });
  it("turns names that do not fit instead of breaking a word", () => {
    const names = Array.from({length: 12}, (_, index) => `siPOLR1A${index}`), figure = draw(liveOf(cells(names, runs, () => [1, 2]), {matched: true}));
    expect(figure.columns.every(({slanted, lines}) => slanted && lines.length === 1)).toBe(true);
  });
  it("finds the point under the pointer", () => {
    const figure = draw(matched);
    expect(pointAt(figure, figure.xs[5] + 2, figure.ys[5] - 2)).toBe(5);
    expect(pointAt(figure, 1, 1)).toBeNull();
  });
  it("stays fast with tens of thousands of cells", () => {
    const live = liveOf(cells(["a", "b"], runs, (g, r) => Array.from({length: 10000}, (_, index) => 1000 + ((index * 7919) % 997) * (1 + g) + r)), {matched: true}), started = performance.now();
    draw(live);
    expect(performance.now() - started).toBeLessThan(6000);
  });
});
