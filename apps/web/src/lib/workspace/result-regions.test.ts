import {describe, expect, it} from "vitest";
import type {SavedResult} from "./api-adapter";
import {isPartial, isSaturated, measuredChannels, regionCount, withoutRegions} from "./result-regions";

const row = (region_id: number, channel_id: string, saturation = 0) => ({region_id, channel_id, storage_limit_fraction: saturation, acquisition_saturation_fraction: 0});
/** Three nuclei in two stains: a saturated pixel in one of them, and in one that is excluded. */
const whole = {rows: [row(1, "dapi"), row(1, "gfp", 0.01), row(2, "dapi"), row(2, "gfp"), row(3, "dapi", 0.5), row(3, "gfp")], exclusions: [{region_id: 3}],
  masks: {regions: [{id: 1, points: []}, {id: 2, points: []}, {id: 3, points: []}, {id: 3, points: []}]}} as unknown as SavedResult;

describe("a result whose rows and outlines are not read", () => {
  it("answers as the whole one: its regions, its stains and those with a saturated pixel in a region that counts", () => {
    const partial = withoutRegions(whole);
    expect([isPartial(whole), isPartial(partial), partial.rows, partial.masks.regions]).toEqual([false, true, [], []]);
    for (const result of [whole, partial]) {
      expect(regionCount(result)).toBe(3);expect(measuredChannels(result)).toEqual(["dapi", "gfp"]);
      expect([isSaturated(result, "gfp"), isSaturated(result, "dapi")]).toEqual([true, false]);
    }
  });
});
