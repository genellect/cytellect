import {describe, expect, it} from "vitest";
import {COLOURS, bracketsOf, imagesOf, layoutOf, naturalOrder, pointAt, textWidth, ticksOf, wrap, type AxisGroup, type Live} from "./figure";
import {liveOf, type Cells} from "./live-fixture";

const axis = (live: Live, levels?: string[]): AxisGroup[] => live.spec.conditions.map((condition, index) => ({condition, label: condition, level: levels?.[index] ?? null}));
const draw = (live: Live, more: Partial<Parameters<typeof layoutOf>[1]> = {}) =>
  layoutOf(live, {width: 560, height: 420, groups: axis(live), ...more});
const cells = (groups: string[], runs: string[], values: (group: number, run: number) => number[]): Cells =>
  Object.fromEntries(groups.map((group, g) => [group, Object.fromEntries(runs.map((run, r) => [run, {[`${group}-${run}`]: values(g, r)}]))]));

describe("the axis", () => {
  it.each([[310, 4060, [0, 1000, 2000, 3000, 4000, 5000]], [1010, 1290, [1000, 1100, 1200, 1300]], [-3, 9, [-5, -2.5, 0, 2.5, 5, 7.5, 10]], [.12, .66, [0, .2, .4, .6, .8]]])(
    "ends on round numbers around %d to %d", (low, high, ticks) => expect(ticksOf(low, high)).toEqual(ticks));
  it("has a length also when all values are the same", () => {
    for (const value of [0, 7, -2]) {const ticks = ticksOf(value, value);expect(ticks[0]).toBeLessThan(value);expect(ticks.at(-1)).toBeGreaterThan(value);}
  });
  it("is that of the saved figure, with room for half a mark below it", () => {
    const live = {...liveOf({A: {r: {a: [0, 3]}}}), axis: {bottom: 0, top: 4, ticks: [{value: 0, text: "0"}, {value: 4, text: "4"}], multiplier: "×10⁶"}}, {ticks, plot, zero} = draw(live);
    expect(ticks.map(({text}) => text)).toEqual(["0", "4"]);expect(ticks[1].y).toBeCloseTo(plot.top);
    expect((plot.bottom - ticks[0].y) / (ticks[0].y - ticks[1].y)).toBeCloseTo(.03);expect(zero).toBeNull();
    expect(draw({...live, axis: {...live.axis, bottom: -4}}).zero).not.toBeNull();
  });
});

describe("the runs", () => {
  it("stand in the order of the saved figure", () => expect(naturalOrder(["Rep10", "rep2", "Rep1", "0602", "0512", "Rep"])).toEqual(["0512", "0602", "Rep", "Rep1", "rep2", "Rep10"]));
  it("are grey where the figure gives them no colour, and squares where the colours are used up", () => {
    const names = Array.from({length: 9}, (_, index) => `R${index + 1}`), live = liveOf(cells(["A", "B"], names, (g, r) => [g + r]), {matched: true}), many = draw(live);
    expect(many.units.filter(({square}) => square).map(({unit}) => live.units[unit].unit)).toEqual(["R8", "R9", "R8", "R9"]);
    const lone = draw({...live, runs: names.slice(1)});
    expect(new Set(lone.units.filter(({unit}) => live.units[unit].unit === "R1").map(({colour}) => colour))).toEqual(new Set(["#6B6B6B"]));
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
  it.each([560, 330, 160])("stand where they are in the saved figure, above the others, in the colour of their run, at %d px", width => {
    const closed = draw(live, {width}), figure = draw(live, {width, opened: "a2"}), own = places(figure.own!.path), others = places(figure.dots.map(({path}) => path).join(""));
    expect(closed.own).toBeNull();expect(figure.own!.colour).toBe(COLOURS[0]);expect(draw(live, {width, opened: "b2"}).own!.colour).toBe(COLOURS[1]);
    // Each point is there once, and none has moved.
    expect([own.length, others.length]).toEqual([3, 8]);expect({...figure, dots: 0, own: 0}).toEqual({...closed, dots: 0, own: 0});
  });
  it("change nothing when the figure does not hold the image", () => expect(draw(live, {opened: "elsewhere"})).toEqual(draw(live)));
});

describe("the figure", () => {
  const runs = ["Rep1", "Rep2", "Rep3"], four = ["DMSO", "A", "B", "C"];
  const matched = liveOf(cells(four, runs, (g, r) => [100 + 40 * g + 10 * r, 130 + 40 * g + 12 * r]), {matched: true, control: "DMSO"});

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
    // The order of the saved figure decides, not that of the values.
    expect(draw({...matched, runs: ["Rep3", "Rep2", "Rep1"]}).units.find(({unit}) => matched.units[unit].unit === "Rep3")!.colour).toBe(COLOURS[0]);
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
  it("has the brackets of the saved figure, and those that do not cross in one row", () => {
    expect(draw(matched).brackets.map(({lines}) => lines)).toEqual(matched.brackets.map(({lines}) => lines));
    expect(new Set(draw(matched).brackets.map(({y}) => y)).size).toBe(3);
    // DMSO to A and B to C stand side by side; A to B between them as well, as in the saved figure.
    const beside = {...matched, brackets: [["DMSO", "A"], ["A", "B"], ["B", "C"]].map(([left, right]) => ({left, right, lines: ["P = 0.02"]}))};
    expect(new Set(draw(beside).brackets.map(({y}) => y)).size).toBe(1);
    expect(draw({...matched, brackets: []}).brackets).toEqual([]);
  });
  it("breaks a size with its interval where the figure is narrow, and keeps it inside", () => {
    const live = {...matched, brackets: [{left: "DMSO", right: "A", lines: ["+52% (95% CI +12 to +101%)", "P = 0.02"]}]}, wide = draw(live, {width: 560}).brackets[0], thin = draw(live, {width: 190}).brackets[0];
    expect(wide.lines).toHaveLength(2);expect(thin.lines).toEqual(["+52%", "(95% CI +12 to +101%)", "P = 0.02"]);
    expect(thin.x - textWidth(thin.lines[1], 12.5) / 2).toBeGreaterThanOrEqual(-.01);expect(thin.x + textWidth(thin.lines[1], 12.5) / 2).toBeLessThanOrEqual(190.01);
  });
  it("has a bracket for every pair while the pairs are chosen, and more height for them", () => {
    const every = four.flatMap((from, index) => four.slice(index + 1).map(to => [to, from])), live = liveOf(cells(four, runs, (g, r) => [100 + 40 * g + 10 * r]), {matched: true, chosen: every});
    const own = bracketsOf(live, axis(live), true);expect(own.heights).toHaveLength(4);expect(own.taller).toBeGreaterThan(0);
    const {brackets, plot} = draw(live, {height: 420 + own.taller, picking: true});
    expect(brackets).toHaveLength(6);expect(Math.min(...brackets.map(({y}) => y))).toBeGreaterThan(12);expect(Math.max(...brackets.map(({y}) => y))).toBeLessThan(plot.top);
    brackets.forEach((one, index) => brackets.slice(index + 1).filter(({y}) => y === one.y).forEach(({from, to}) => expect(to <= one.from || from >= one.to).toBe(true)));
    const once = liveOf(cells(four, ["Rep1"], g => [100 + 40 * g]), {chosen: [["B", "A"]], tested: false});
    expect(draw(once).brackets.map(({lines}) => lines)).toEqual([["+1%"]]);
    expect(draw({...once, brackets: []}, {picking: true}).brackets).toEqual([expect.objectContaining({lines: []})]);
  });
  it("draws the interval of the mean, and writes n below every group", () => {
    const live = {...matched, means: matched.means.map((own, index) => index ? own : {...own, ci_low: 90, ci_high: 140})}, {intervals, columns} = draw(live);
    expect(intervals).toHaveLength(1);expect(intervals[0].from).toBeGreaterThan(intervals[0].to);expect(columns.map(({n}) => n)).toEqual(["n = 3", "n = 3", "n = 3", "n = 3"]);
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
