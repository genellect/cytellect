import {describe, expect, it} from "vitest";
import {differenceText, fieldsText, pixelSizeText, resultAcquisition,otherStainsText, withheldText, runDatesText, settingsLine, type SettingsComparison} from "./acquisition";

const settings = (change: Partial<SettingsComparison> = {}): SettingsComparison => ({state: "same", field_count: 6, recorded_field_ids: ["a1", "a2", "a3", "b1", "b2", "b3"], differences: [], ...change});
const where = (ids: string[]) => fieldsText(ids, id => id.startsWith("a") ? "ActD" : "Untreated");
const exposure = {item: "exposure_ms", channel_id: "c2", values: [{value: 500, field_ids: ["a1", "a2", "a3"]}, {value: 999.992, field_ids: ["b1", "b2", "b3", "b4"]}]};

describe("what the files record, in words (genellect/cytellect#337)", () => {
  it("says whether the records agree, and never that the images are comparable", () => {
    expect(settingsLine(settings(), where)).toBe("撮影設定：6 視野で同じ");
    expect(settingsLine(settings({state: "absent", recorded_field_ids: []}), where)).toBe("撮影設定：記録なし");
    expect(settingsLine(settings({state: "partial", recorded_field_ids: ["a1", "a2"]}), where)).toBe("撮影設定：6 視野中 2 視野に記録");
    expect(settingsLine(settings({state: "different", differences: [exposure]}), where)).toBe("撮影設定：ActD の 3 視野だけ露光が違う");
    expect(differenceText(exposure, where)).toBe("ActD の 3 視野だけ露光が 500 ms（ほかは 1000 ms）");
    const laser = {...exposure, item: "light_power", values: [{value: 2, field_ids: ["a1", "a2", "a3"]}, {value: 4, field_ids: ["b1", "b2", "b3", "b4"]}]};
    expect(differenceText(laser, where)).toBe("ActD の 3 視野だけ光の強さが 2（ほかは 4）");
    expect(differenceText({...laser, item: "scanned", values: [{value: false, field_ids: ["a1"]}, {value: true, field_ids: ["b1", "b2"]}]}, where)).toBe("ActD の 1 視野だけ顕微鏡の種類が カメラ（ほかは レーザー走査）");
  });
  it("names what keeps a test away, and what stands beside the values otherwise", () => {
    expect(resultAcquisition({settings: settings(), test_withheld: []}, where)).toEqual({alerts: [], note: "撮影設定は 6 視野で同じ（ファイルの記録）。"});
    const differing = {settings: settings({state: "different", differences: [exposure]}), test_withheld: ["acquisition_settings_differ"]};
    expect(resultAcquisition(differing, where)).toEqual({alerts: ["ActD の 3 視野だけ露光が 500 ms（ほかは 1000 ms）。輝度の差に影響します。p 値は出しません。"], note: ""});
    // Without separate runs no p value was expected: only the fact is said.
    // The reason stands whatever was chosen about the runs: the choice is not offered then.
    expect(withheldText(["acquisition_settings_differ"])).toBe("差が、撮影の設定によるかもしれない（p 値なし）");
    expect(withheldText(["acquisition_value_types_differ"])).toBe("画像の数値の種類が違うため、p 値なし");
    expect(withheldText(["acquisition_nuclear_stains_differ"])).toBe("核の染色が違うため、p 値なし");
    expect(otherStainsText([{stain: "NPM1", field_ids: ["a"]}, {stain: null, field_ids: ["b", "c"]}, {stain: null, unnamed: true, field_ids: ["d"]}, {stain: null, unpaired: true, field_ids: ["e"]}])).toEqual(["1 枚は NPM1 なので、この図に入らない。", "2 枚にはこの染色がないので、この図に入らない。", "1 枚は、どの色がこの染色か分からないので、この図に入らない。", "1 枚は、同じ実験回の相手の群にこの染色がないので、この図に入らない。"]);
    expect(resultAcquisition({settings: settings(), test_withheld: ["acquisition_value_types_differ"]}, where).alerts).toEqual(["数値の種類が違う画像（16 ビットと小数など）があります。明るさの目盛りが同じとは限りません。p 値は出しません。"]);
    expect(resultAcquisition({settings: settings(), test_withheld: ["acquisition_dates_disjoint"]}, where).alerts[0]).toContain("撮影日が 1 日も重なりません");
    // A result calculated before the records were read says nothing about them.
    expect(resultAcquisition({field_batches: {}}, where)).toEqual({alerts: [], note: ""});
    expect(resultAcquisition(null, where)).toEqual({alerts: [], note: ""});
  });
  it("shows the dates of the runs without answering for the researcher", () => {
    const run = (label: string, ...dates: Array<string | null>) => ({label, dates});
    expect(runDatesText([run("Rep1", "2021-12-01"), run("Rep2", "2021-12-01"), run("Rep3", "2021-12-01")])).toBe("3 回とも 2021-12-01");
    expect(runDatesText([run("Rep1", "2021-12-01"), run("Rep2", "2021-12-08")])).toBe("Rep1 2021-12-01、Rep2 2021-12-08");
    expect(runDatesText([run("Rep1", "2021-12-01"), run("Rep2", null)])).toBe("Rep1 2021-12-01、Rep2 記録なし");
    expect(runDatesText([run("Rep1", null)])).toBe("記録なし");
  });
  it("writes a pixel size to four significant digits", () => {
    expect([pixelSizeText({x: 0.1625, y: 0.1625}), pixelSizeText({x: 0.16250001, y: 0.2})]).toEqual(["0.1625 µm", "0.1625 × 0.2 µm"]);
  });
});
