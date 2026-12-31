import {describe, expect, it} from "vitest";
import type {MeasuredChannelProvenance, SavedResult} from "./api-adapter";
import {atLimitIn, atLimitMark, atLimitShare, limitText} from "./saturation";
import {withoutRegions} from "./result-regions";

const row = (region_id: number, channel_id: string, storage_limit_fraction: number | null = 0) => ({region_id, channel_id, storage_limit_fraction, acquisition_saturation_fraction: null});
const rows = [...Array(24)].flatMap((_, index) => [row(index + 1, "dapi"), row(index + 1, "gfp", index < 2 ? 0.01 : 0), row(index + 1, "sum", null)]);
const whole = {rows, exclusions: [{region_id: 1}], masks: {regions: [...Array(24)].map((_, index) => ({id: index + 1, points: []}))}} as unknown as SavedResult;

describe("the regions of an image that reach the largest brightness it can hold", () => {
  it("counts them among those that are not excluded, also when the regions are not read", () => {
    for (const result of [whole, withoutRegions(whole)]) {
      expect(atLimitIn(result, "gfp")).toEqual({count: 1, unknown: 0, of: 23});
      expect(atLimitIn(result, "dapi")).toBeNull();expect(atLimitIn(result, "sum")).toBeNull();
    }
    expect(atLimitIn(undefined, "gfp")).toBeNull();
  });
  it("knows no number of a summary without counts", () => {
    const earlier = {...withoutRegions(whole), summary: {regions: 24, channels: ["dapi", "gfp"], saturated: ["gfp"]}} as SavedResult;
    expect(atLimitIn(earlier, "gfp")).toEqual({count: null, unknown: 0, of: 23});expect(atLimitIn(earlier, "dapi")).toBeNull();
  });
  // An image that was calculated: where its limit shows, the regions without such a pixel are unknown, not free of it.
  const calculated = {...whole, exclusions: [], rows: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(id => row(id, "gfp", id < 4 ? 0.1 : null)), masks: {regions: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(id => ({id, points: []}))}} as unknown as SavedResult;
  it("tells regions of which nobody can know it from those that do not reach the limit, and gives no share then", () => {
    for (const result of [calculated, withoutRegions(calculated)]) {
      expect(atLimitIn(result, "gfp")).toEqual({count: 3, unknown: 7, of: 10});
      expect(atLimitMark(result, [{id: "gfp", name: "GFP"}], "核")).toEqual({stain: null, text: "飽和した核あり", said: "飽和（明るさが上限）した画素を含む核：3 個（30%）と不明 7 個（70%）"});
      // Of a merge the stain that is cut off most is named, also where some of its regions are unknown.
      const also = {...result, ...(result.summary ? {summary: {...result.summary, saturated: ["gfp", "npm1"], saturatedRegions: {gfp: 3, npm1: 1}}} : {rows: [...calculated.rows, ...[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(id => row(id, "npm1", id < 2 ? 0.1 : 0))]})} as unknown as SavedResult;
      expect(atLimitMark(also, [{id: "npm1", name: "NPM1"}, {id: "gfp", name: "GFP"}], "核")).toMatchObject({stain: "GFP", text: "飽和した核あり"});
    }
  });
  it("counts the rows of a result once, however often the list is drawn", () => {
    let read = 0;const rows = calculated.rows, own = {...calculated, rows: {[Symbol.iterator]: () => {read++;return rows[Symbol.iterator]();}}} as unknown as SavedResult;
    for (let drawing = 0; drawing < 5; drawing++) for (const id of ["gfp", "dapi"]) atLimitMark(own, [{id, name: id}], "核");
    expect(read).toBe(1);
  });
  it("never rounds some regions to none", () => {
    expect([atLimitShare(1, 200), atLimitShare(2, 200), atLimitShare(200, 200), atLimitShare(199, 200)]).toEqual(["1% 未満", "1%", "100%", "99%"]);
  });
});

describe("the limit in words", () => {
  it("does not give the end of a file of 16 bits as that of the detector where no value reaches it: 12 bits may lie in it", () => {
    expect(limitText({...whole, channelProvenance: [{channel: {channel_id: "dapi"}, storage_maximum: 65535}]}, "dapi")).toBeNull();
    expect(limitText({...whole, channelProvenance: [{channel: {channel_id: "dapi"}, storage_maximum: 65535, saturation: {limit: 65535, found_by: "type", of_added_planes: true}}]}, "dapi")).toBeNull();
    expect(limitText({...whole, channelProvenance: [{channel: {channel_id: "dapi"}, storage_maximum: 255}]}, "dapi")).toEqual({limit: "255", from: "ファイルの形式"});
  });
  const said = (one: object, channel: object = {}) => limitText({...whole, channelProvenance: [{channel: {channel_id: "gfp", ...channel}, dtype: "uint16", storage_maximum: 65535, ...one} as MeasuredChannelProvenance]}, "gfp");
  it("says where it was found", () => {
    expect(said({saturation: {limit: 4095, found_by: "values"}})).toEqual({limit: "4,095", from: "画素の値から"});
    expect(said({saturation: {limit: 4095, found_by: "recorded_bits"}})).toEqual({limit: "4,095", from: "ファイルの記録"});
    expect(said({})).toEqual({limit: "65,535", from: "ファイルの形式"});
    expect(said({storage_maximum: 255})).toEqual({limit: "255", from: "ファイルの形式"});
    expect(said({}, {acquisition_saturation_value: 4000})).toEqual({limit: "4,000", from: "入力"});
    expect(said({saturation: {limit: null, found_by: null}})).toEqual({limit: "不明", from: null});
    expect(said({saturation: {limit: 4095, found_by: "values", of_added_planes: true}})).toEqual({limit: "4,095", from: "Z の各面、画素の値から"});
  });
  it("says nothing where no brightness was measured, nothing is known of the stain, or the regions are not read", () => {
    expect(limitText({...whole, protocol: "2.0.0", channelProvenance: [{channel: {channel_id: "gfp"}, storage_maximum: 255}]}, "gfp")).toBeNull();
    expect(limitText(whole, "gfp")).toBeNull();expect(limitText(undefined, "gfp")).toBeNull();
    expect(limitText({...withoutRegions(whole), channelProvenance: [{channel: {channel_id: "gfp"}, storage_maximum: 255}]}, "gfp")).toBeNull();
  });
});

describe("the mark at the corner of an image", () => {
  const gfp = [{id: "gfp", name: "GFP"}];
  it("says the share on it and the whole to a screen reader, and is absent where no region has saturated pixels", () => {
    expect(atLimitMark(whole, gfp, "核")).toEqual({stain: null, text: "核の 4% が飽和", said: "飽和（明るさが上限）した画素を含む核：1 個（4%）"});
    expect(atLimitMark(whole, [{id: "dapi", name: "DAPI"}], "核")).toBeNull();expect(atLimitMark(undefined, gfp, "核")).toBeNull();
    expect(atLimitMark(whole, gfp, "細胞ROI")).toEqual({stain: null, text: "細胞の 4% が飽和", said: "飽和（明るさが上限）した画素を含む細胞：1 個（4%）"});
  });
  it("is absent below 1% of the regions: an 8-bit image that was stretched to 255 has one such nucleus or two by that alone", () => {
    const of = (count: number, all: number) => ({...whole, exclusions: [], rows: [...Array(all)].map((_, index) => row(index + 1, "gfp", index < count ? 0.01 : 0))}) as unknown as SavedResult;
    expect([of(1, 215), of(2, 282), of(1, 100), of(3, 282)].map(result => atLimitMark(result, gfp, "核")?.text ?? null)).toEqual([null, null, "核の 1% が飽和", "核の 1% が飽和"]);
  });
  it("names the stain with the largest share in a colour merge, and tells the screen reader of each", () => {
    const two = {...whole, rows: [...rows, ...[1, 2, 3, 4].map(id => row(id, "npm1", 0.5))]} as unknown as SavedResult;
    expect(atLimitMark(two, ["dapi", "gfp", "npm1"].map(id => ({id, name: id.toUpperCase()})), "核")).toEqual({stain: "NPM1", text: "核の 100% が飽和", said: "GFP：飽和（明るさが上限）した画素を含む核：1 個（4%）\nNPM1：飽和（明るさが上限）した画素を含む核：3 個（100%）"});
  });
  it("waits for the image where an earlier version saved no count: whether they are 1% is not known", () => {
    const earlier = {...withoutRegions(whole), summary: {regions: 24, channels: ["gfp"], saturated: ["gfp"]}} as SavedResult;
    expect(atLimitMark(earlier, gfp, "核")).toBeNull();
  });
});
