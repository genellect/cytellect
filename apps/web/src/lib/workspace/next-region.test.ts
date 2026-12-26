import {expect, it} from "vitest";
import {neighbourOf, firstRegion, nextRegion, type Middle} from "./next-region";

const KEYS = ["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"] as const;
it("goes to the nearest region in the direction of the key, whatever its number", () => {
  const all: Middle[] = [{id: 7, x: 10, y: 10}, {id: 3, x: 40, y: 14}, {id: 9, x: 90, y: 10}, {id: 1, x: 12, y: 50}];
  expect(KEYS.map(key => nextRegion(all, 7, key))).toEqual([3, 1, null, null]);
  expect(nextRegion(all, 9, "ArrowLeft")).toBe(3);expect(nextRegion(all, 5, "ArrowLeft")).toBeNull();
  expect(firstRegion(all)).toBe(7);expect(neighbourOf(all, 9)).toBe(3);expect(neighbourOf([all[0]], 7)).toBeNull();expect(firstRegion([])).toBeNull();
});
it("reaches every region from the first one, however they lie", () => {
  let seed = 1;const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  for (const [count, grid] of [[2, 1000], [30, 1000], [300, 1000], [120, 12]]) {
    const all = Array.from({length: count}, (_, id) => ({id, x: Math.floor(random() * grid), y: Math.floor(random() * grid)})), seen = new Set([firstRegion(all)!]);
    for (const own of seen) for (const key of KEYS) {const next = nextRegion(all, own, key);if (next !== null) seen.add(next);}
    expect(seen.size).toBe(count);
  }
});
