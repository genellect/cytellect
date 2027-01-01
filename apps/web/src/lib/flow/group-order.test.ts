import {describe, expect, it} from "vitest";
import {inOrder} from "./group-order";

const ordered = (names: readonly string[], first: number | null = null) => inOrder(names, first).map(index => names[index]);

describe("the order of the groups", () => {
  it.each([
    [["ActD_high", "ActD_low"], ["ActD_low", "ActD_high"]],
    [["High dose", "Low dose", "Medium dose"], ["Low dose", "Medium dose", "High dose"]],
    [["1uM", "100nM", "10 µM", "0"], ["0", "100nM", "1uM", "10 µM"]],
    [["ActD 5 nM", "ActD 50 nM", "ActD 0.5 nM"], ["ActD 0.5 nM", "ActD 5 nM", "ActD 50 nM"]],
    [["24h", "6h", "30min", "0h"], ["0h", "30min", "6h", "24h"]],
    [["day14", "day7", "day0"], ["day0", "day7", "day14"]],
    [["E14.5", "E12.5", "E18.5"], ["E12.5", "E14.5", "E18.5"]],
    [["10Gy", "2Gy", "5Gy"], ["2Gy", "5Gy", "10Gy"]],
    [["KO", "Het", "WT"], ["WT", "Het", "KO"]],
    [["after", "before"], ["before", "after"]],
    [["高濃度", "低濃度"], ["低濃度", "高濃度"]],
    [["24時間", "3日", "1時間"], ["1時間", "24時間", "3日"]],
    [["10 ug/ml", "1 mg/ml", "500 ng/ml"], ["500 ng/ml", "10 ug/ml", "1 mg/ml"]],
    [["ActD 5nM 24h", "ActD 5nM 6h", "ActD 1nM 24h"], ["ActD 1nM 24h", "ActD 5nM 6h", "ActD 5nM 24h"]],
  ])("%j", (names, expected) => {expect(ordered(names)).toEqual(expected);});
  it("leaves names as they are when they tell no order", () => {
    for (const names of [["ActD", "CX-5461", "Nutlin"], ["siNPM1", "siCtrl"], ["TNFa", "IL6"], ["DMSO", "1uM", "5%"], ["medium", "TNF"], []]) expect(ordered(names)).toEqual(names);
  });
  it("puts the doses of one drug together, where its first one stood", () => {
    expect(ordered(["ActD 50nM", "CX 1uM", "ActD 5nM", "CX 100nM"])).toEqual(["ActD 5nM", "ActD 50nM", "CX 100nM", "CX 1uM"]);
    expect(ordered(["Rescue", "ActD 50nM", "KO", "ActD 5nM"])).toEqual(["Rescue", "ActD 5nM", "ActD 50nM", "KO"]);
  });
  it("keeps the control in front", () => {
    expect(ordered(["10nM", "1nM", "Untreated"], 2)).toEqual(["Untreated", "1nM", "10nM"]);
    expect(ordered(["High", "Low"], 0)).toEqual(["High", "Low"]);
  });
});
