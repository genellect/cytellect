import {describe, expect, it} from "vitest";
import {isControl, marksOf} from "./experiment-marks";

/** What a name says alone: each stretch with its kind. The other names of the same choice decide the rest. */
const said = (name: string) => marksOf(name).map(({says, text}) => `${says} ${text}`).join(" · ");
const all = (rows: Array<[name: string, marks: string]>) => {for (const [name, marks] of rows) expect(said(name), name).toBe(marks);};

describe("what one name says about the experiment", () => {
  it("a run is what the name calls one; a repeat of the measurement and a time of exposure are none", () => all([
    ["Rep1_DMSO_3", "run Rep1 · word DMSO · number 3"], ["Replicate 2", "run Replicate 2"], ["Exp3_WT", "run Exp3 · word WT"], ["Experiment 5", "run Experiment 5"], ["Rep B", "run Rep B"],
    ["WTrep2", "word WT · run rep2"], ["Rep1a", "run Rep1 · image a"], ["bio rep 1_tech rep 2", "word bio · run rep 1 · none tech · image rep 2"], ["techrep2", "image techrep2"], ["exp200ms", "word exp200ms"],
    ["1\u56de\u76ee", "run 1\u56de\u76ee"], ["\u5b9f\u9a132_\u5bfe\u7167_1", "run \u5b9f\u9a132 · word \u5bfe\u7167 · number 1"],
  ]));
  it("an animal is what the name calls one; an antibody and in-situ hybridisation are none", () => all([
    ["mouse12_WT", "animal mouse12 · word WT"], ["mouse 3L", "animal mouse 3 · side L"], ["MonkeyC_s1", "animal MonkeyC · mark s1"], ["Fish-A1", "animal Fish-A1"], ["Case27", "animal Case27"], ["donor#2", "animal donor#2"], ["patient 4", "animal patient 4"],
    ["3\u5339\u76ee", "animal 3\u5339\u76ee"], ["\u672a\u51e6\u7406\u30de\u30a6\u30b93", "word \u672a\u51e6\u7406 · animal \u30de\u30a6\u30b93"],
    ["Mouse488", "word Mouse · number 488"], ["vasaRat633", "word vasaRat · number 633"], ["RNA-FISH_2", "word RNA · word FISH · number 2"], ["mouse 12w", "word mouse · amount 12w"],
  ]));
  it("a date has a year; four digits and a gene like Sep4 have none", () => all([
    ["2024-08-19", "date 2024-08-19"], ["20240816_WT", "date 20240816 · word WT"], ["210304", "date 210304"], ["1-11-2022", "date 1-11-2022"], ["3\u67084\u65e5", "date 3\u67084\u65e5"], ["0304", "number 0304"], ["Sep4", "word Sep · number 4"],
  ]));
  it("doses and times are amounts, written with their unit in any way; a lens and the size of a picture are none", () => {
    all([["10 \u00b5M", "amount 10 \u00b5M"], ["0_5uM", "amount 0_5uM"], ["15minAL140", "amount 15min · word AL · number 140"], ["Day5", "amount Day5"], ["2 kPa", "amount 2 kPa"], ["2hap", "amount 2hap"], ["E12.5", "amount E12.5"], ["10%", "amount 10%"],
      ["20x", "lens 20x"], ["3xFLAG", "word 3xFLAG"], ["1024x1024", "none 1024x1024"]]);
    const value = (name: string) => marksOf(name)[0].value;
    expect(value("100nM")).toBeCloseTo(value("0.1uM"), 12);
    expect(value("90min")).toBe(value("1p5h"));
    expect(value("Day2")).toBe(value("48h"));
  });
  it("wells, fields and sections count images", () => all([
    ["A01_f02", "image A01 · image f02"], ["r02c04f01p01", "image r02 · image c04 · image f01 · image p01"], ["slide_3", "image slide_3"], ["Pos0_GL10", "image Pos0 · word GL · number 10"], ["T_1", "number T · number 1"],
  ]));
  it("a mark that can mean several things stays what it is; numbers that belong to a name are part of it", () => all([
    ["P3", "mark P3"], ["#1", "mark #1"], ["C1", "mark C1"], ["n=2", "mark n=2"], ["No. 3", "mark No. 3"], ["Fig 4d", "mark Fig 4d"], ["KO1", "word KO · number 1"],
    ["H1299", "word H1299"], ["A549", "word A549"], ["Cdk6A", "word Cdk6A"], ["group 2", "word group 2"], ["clone5", "word clone5"],
  ]));
  it("signs, sides and what was done with the picture", () => all([
    ["Dox+", "word Dox · word +"], ["-Dox_1", "word - · word Dox · number 1"], ["+_-", "word +_-"], ["WT-Dox", "word WT · word Dox"], ["left", "side left"], ["\u53f3", "side \u53f3"], ["\u2640", "word \u2640"], ["MAX_WT_crop01", "none MAX · word WT · none crop01"], ["WT_best", "word WT · none best"], ["BEST4", "word BEST · number 4"],
  ]));
  it("reads full-width letters and characters stored in parts like the usual ones", () => {
    expect(marksOf("\uff2d\uff4f\uff55\uff53\uff45\uff11\uff12")[0]).toMatchObject({says: "animal", text: "\uff2d\uff4f\uff55\uff53\uff45\uff11\uff12", key: "12"});
    expect(marksOf("\u30c9\u30ca\u30fc1".normalize("NFD"))[0]).toMatchObject({says: "animal", key: "1"});
  });
  it("finds a control inside a word and where it is misspelt", () => {
    for (const label of ["MYO10WT", "wild type", "siCtrl_1", "Cre_contorl", "\u5bfe\u7167\u7fa4"]) expect(isControl(label), label).toBe(true);
    for (const label of ["KO", "Wnt", "FUS"]) expect(isControl(label), label).toBe(false);
  });
});
