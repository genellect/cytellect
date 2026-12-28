import {expect, it} from "vitest";
import {cases} from "../../../../../fixtures/beeswarm-places.json";
import {beeswarm} from "./beeswarm";

// The saved figure is held to the same places by tests/test_figure_dots.py.
it.each(cases)("puts the points where the saved figure has them: $name", ({values, dx, dy, half, offsets}) => {
  beeswarm(values, {dx, dy, half}).forEach((x, index) => expect(Math.abs(x - offsets[index])).toBeLessThan(1e-6));
});

it("leaves one point, and points without a size, in the middle", () => {
  expect(beeswarm([3], {dx: 1, dy: 1, half: 9})).toEqual([0]);
  expect(beeswarm([3, 3], {dx: 1, dy: 0, half: 9})).toEqual([0, 0]);
});

it("places 300,000 nuclei in the time of a glance", () => {
  const values = Array.from({length: 75000}, (_, index) => index * 7919 % 60013), started = performance.now();
  for (let group = 0; group < 4; group++) beeswarm(values, {dx: 2.3, dy: 480, half: 40});
  expect(performance.now() - started).toBeLessThan(10000);
});
