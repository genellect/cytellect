import {describe, expect, it} from "vitest";
import {pictureSize} from "@/components/flow/ImagesPanel";
import {EMPTY, gridOf, type Experiment} from "./experiment";

/** Runs × groups, each with so many images. */
function grid(runs: number, groups: number, images: number) {
  const fields: Record<string, {group_id: string; level_id: null; unit_id: string}> = {};
  for (let run = 0; run < runs; run++) for (let group = 0; group < groups; group++) for (let image = 0; image < images; image++) fields[`${run}-${group}-${image}`] = {group_id: `g${group}`, level_id: null, unit_id: `r${run}`};
  const names = (kind: string, count: number) => Array.from({length: count}, (_, index) => ({id: `${kind}${index}`, label: `${kind}${index}`})), experiment: Experiment = {...EMPTY, groups: names("g", groups), units: names("r", runs), fields};
  return gridOf(experiment, Object.keys(fields));
}
/** What the images need below the heading. */
const tall = (runs: number, images: number, {size, across}: {size: number; across: number}, ratio: number) => runs * (Math.ceil(images / across) * (size * ratio + 6) + 10) + 64;

describe("the size of the pictures", () => {
  it("is the largest at which all are seen at once", () => {
    // Four groups, three runs, two images each: one above the other is larger than side by side.
    const own = pictureSize(grid(3, 4, 2), 760, 720, .75);
    expect(own.across).toBe(1);expect(own.size).toBeGreaterThan(120);expect(tall(3, 2, own, .75)).toBeLessThanOrEqual(720);
    // Two groups with six images each: side by side.
    const wide = pictureSize(grid(3, 2, 6), 760, 720);
    expect(wide.across).toBeGreaterThan(2);expect(tall(3, 6, wide, 1)).toBeLessThanOrEqual(720);
  });
  it("is never too small to be seen: then the images are scrolled", () => {
    const own = pictureSize(grid(3, 5, 40), 760, 720);
    expect(own.size).toBe(48);expect(tall(3, 40, own, 1)).toBeGreaterThan(720);
  });
  it("has an upper limit, so that one image does not fill the screen", () => {expect(pictureSize(grid(1, 1, 1), 760, 720)).toEqual({size: 200, across: 1});});
});
