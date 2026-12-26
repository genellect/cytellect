import {readFileSync} from "node:fs";
import path from "node:path";
import {describe, expect, it} from "vitest";
import {axisNote, BY_THE_PIXELS, choiceOf, planeChoice, readingBelow, readingOptions, timeChoice, type HowRead} from "./image-reading";

const how = (more: Partial<HowRead>) => ({version: "field-reading/1.0.0", import_id: "i", sources: [{path: "a.czi", sha256: "0".repeat(64), bytes: 1}], format: "CZI", reader: "czifile", number: 0, of: 1, form: "f",
  colours: [{channel_id: "c1", number: 0, matched: "new", transmitted: false}], axis: "recorded", ...more}) as HowRead;
const stack = (first = 0, last = 13, mode: "projection" | "plane" | "middle" = "projection") => ({count: 14, mode, first, last});
const field = (note: string | null, reading: Partial<HowRead> = {}) => ({read: {lines: [], note, how: how(reading)}});

describe("the reading of an image", () => {
  it("names on the axis what changes the values", () => {
    expect(axisNote([field("Z 14 枚の合計", {heights: stack()}), field("Z 14 枚の合計", {heights: stack()})])).toBe("Z 14 枚の合計");
    expect(axisNote([{}, field(null)])).toBeNull();
    expect(axisNote([field("Z 14 枚の合計", {heights: stack()}), field("Z 12 枚の合計", {heights: stack(0, 11)})])).toBe("Z 12〜14 枚の合計");
    expect(axisNote([field("Z 14 枚の合計", {heights: stack()}), field(null)])).toBe("画像によって、読み方が違う");
  });
  it("says below the image what was done with it, and leaves what the pixels decided to the list that opens", () => {
    const planes = "Z 5 枚：明るさは合計、輪郭は最大値", decided = `名前だけでは決まらないため、${BY_THE_PIXELS}、同じ場所の別の色と判断した`;
    expect(readingBelow({lines: [planes, decided], how: {how: "one_place"}})).toEqual({first: planes, more: 1});
    expect(readingBelow({lines: [decided], how: {how: "one_place"}})).toEqual({first: "", more: 0});
    expect(readingBelow({lines: [planes, "透過光の画像を含む"], how: {}})).toEqual({first: planes, more: 1});
    expect(readingBelow({lines: [], how: {}})).toEqual({first: "", more: 0});
    // The service words it.
    expect(readFileSync(path.resolve(__dirname, "../../../../../packages/analysis/src/cytellect_analysis/import_words.py"), "utf8")).toContain(BY_THE_PIXELS);
  });
  it("changes one thing and keeps the others", () => {
    const reading = how({heights: stack(4, 4, "plane"), times: {count: 20, used: 3}});
    expect(choiceOf(reading)).toEqual({heights: {mode: "plane", first: 4, last: null}, time: 3, axis: null, exported: null});
    expect(planeChoice(reading, 8)).toMatchObject({heights: {mode: "plane", first: 7}, time: 3});
    expect(timeChoice(reading, 1)).toMatchObject({heights: {mode: "plane", first: 4}, time: 0});
    const {options, plane, time} = readingOptions(reading);
    expect(options.map(({label, chosen}) => [label, chosen])).toEqual([["Z の 14 枚を合わせる", false], ["真ん中の 7 枚目だけを使う", false]]);
    expect(options[0].choice).toMatchObject({heights: null, time: 3});
    expect([plane, time]).toEqual([14, 20]);
  });
  it("asks nothing where there is nothing to change", () => {
    expect(readingOptions(how({}))).toEqual({options: [], plane: null, time: null});
  });
  it("offers what the planes can be when the file does not say it", () => {
    const labels = readingOptions(how({axis: "not_recorded", heights: stack(6, 6, "middle")})).options.map(({label, choice, chosen}) => [label, choice.axis, chosen]);
    expect(labels).toEqual([["色の違いとして読む", "colours", false], ["高さ（Z）の違いとして読む", "heights", false], ["時刻の違いとして読む", "times", false]]);
    expect(readingOptions(how({axis: "chosen", heights: stack()})).options.map(({key, chosen}) => [key, chosen])).toEqual([["all", true], ["middle", false], ["colours", false], ["heights", true], ["times", false]]);
  });
  it("reads an exported picture as three colours or as one", () => {
    expect(readingOptions(how({exported: "three"})).options.map(({label, chosen, choice}) => [label, chosen, choice.exported])).toEqual([["赤、緑、青を、3 つの色として読む", true, "three"], ["1 つの色として読む", false, "largest"]]);
  });
});
