import {describe, expect, it} from "vitest";
import type {Point} from "../types";
import {corrected, regionsAfter, withoutStep, type Contour, type OutlineStep} from "./outline-steps";

const box = (x: number, y: number, size = 4): Point[] => [[x, y], [x + size, y], [x + size, y + size], [x, y + size]];
const saved = {contours: [{id: 1, points: box(0, 0)}, {id: 2, points: box(10, 0)}, {id: 5, points: box(20, 0)}] as Contour[], ids: [1, 2, 5]};
let count = 0;
const step = (operation: OutlineStep["operation"], ids: number[] = [], polygon: Point[] = []): OutlineStep => ({key: `s${++count}`, operation, ids, polygon});
const area = (contours: readonly Contour[], own: number) => contours.filter(({id}) => id === own).reduce((sum, {points}) => sum + Math.abs(points.reduce((part, [x, y], at) => {const [nx, ny] = points[(at + 1) % points.length];return part + x * ny - nx * y;}, 0)) / 2, 0);

describe("the outlines before they are saved", () => {
  it("numbers what is made as the service does: after the largest number that is still there", () => {
    const shown = corrected(saved, [step("delete", [5]), step("add", [], box(30, 0)), step("split", [2], box(10, 0, 2)), step("merge", [2, 3])]);
    // 5 is gone, so the drawn one is 3; what was cut off is 4; the smaller number stays.
    expect([...new Set(shown.map(({id}) => id))].sort()).toEqual([1, 2, 4]);
    expect(area(shown, 4)).toBe(4);expect(area(shown, 2)).toBe(12 + 16);
  });
  it("counts a region that is too small to have an outline", () => {
    expect(corrected({...saved, ids: [...saved.ids, 9]}, [step("add", [], box(30, 0))]).at(-1)!.id).toBe(10);
  });
  it("cuts a region without what lies outside of it", () => {
    const shown = corrected(saved, [step("split", [1], [[2, -5], [30, -5], [30, 30], [2, 30]])]);
    expect(area(shown, 1)).toBe(8);expect(area(shown, 6)).toBe(8);expect(area(shown, 2)).toBe(16);
  });
});

describe("without one of the corrections", () => {
  it("keeps the others, and calls what they made by the new number", () => {
    const first = step("add", [], box(30, 0)), second = step("add", [], box(40, 0)), third = step("replace", [7], box(41, 0)), left = withoutStep(saved.ids, [first, second, third], first.key);
    expect(left.map(({key, ids}) => [key, ids])).toEqual([[second.key, []], [third.key, [6]]]);
    expect([...regionsAfter(saved.ids, left)]).toEqual([1, 2, 5, 6]);
  });
  it("leaves out what was done to a region that is not made now", () => {
    const first = step("split", [1], box(0, 0, 2)), second = step("delete", [2]), third = step("merge", [1, 6]), left = withoutStep(saved.ids, [first, second, third], first.key);
    expect(left).toEqual([second]);
  });
  it("knows a deleted region again that has come back", () => {
    const first = step("delete", [5]), second = step("add", [], box(30, 0)), third = step("delete", [3]);
    expect(withoutStep(saved.ids, [first, second, third], first.key).map(({ids}) => ids)).toEqual([[], [6]]);
  });
});
