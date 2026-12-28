import {describe, expect, it} from "vitest";
import {isControl, marksOf, shownBy} from "./experiment-marks";

/** What a name says alone: each stretch with its kind. The other names of the same choice decide the rest. */
const said = (name: string) => marksOf(name).map(({says, text}) => `${says} ${text}`).join(" · ");
const all = (rows: Array<[name: string, marks: string]>) => {for (const [name, marks] of rows) expect(said(name), name).toBe(marks);};

describe("amounts, however they are written", () => {
  const said = (text: string) => marksOf(text).filter(({says}) => says === "amount").map(({text, value}) => `${text}=${Number(value.toPrecision(6))}`);
  it("the unit belongs to the whole number, whatever stands between them", () => {
    for (const unit of ["uM", "µM", "mM", "nM", "h", "cm", "mm", "kPa", "ug", "%", "°C", "M", "J", "mT", "\u6642\u9593"]) for (const gap of ["", " ", "_", "-"]) for (const number of ["1.5", "2.5", "12.5", "0.5", "1,5", "1.0"])
      for (const text of [`${number}${gap}${unit}`, `drug ${number}${gap}${unit}`, `drug_${number}${gap}${unit}_1`]) expect(said(text).map(own => own.split("=")[0]), text).toEqual([`${number}${gap}${unit}`]);
  });
  it("thousands, powers and ranges", () => {
    expect(said("1,000 nM")).toEqual(["1,000 nM=0.000001"]);expect(said("1e-5 M")).toEqual(["1e-5 M=0.00001"]);expect(said("10^-6 M")).toEqual(["10^-6 M=0.000001"]);expect(said("drug 10-20 uM")).toEqual(["10-20 uM=0.00001"]);
    // Beside the count of an image a lens is one alone, and numbers without a unit are two.
    expect(said("mouse 1.2")).toEqual([]);expect(marksOf("8-60x").map(({text}) => text)).toEqual(["8", "60x"]);
  });
});
describe("what one name says about the experiment", () => {
  it("a run is what the name calls one; a repeat of the measurement and a time of exposure are none", () => all([
    ["Rep1_DMSO_3", "run Rep1 · word DMSO · number 3"], ["Replicate 2", "run Replicate 2"], ["Exp3_WT", "run Exp3 · word WT"], ["Experiment 5", "run Experiment 5"], ["Rep B", "run Rep B"],
    ["WTrep2", "word WT · run rep2"], ["Rep1a", "run Rep1 · image a"], ["bio rep 1_tech rep 2", "word bio · run rep 1 · none tech · image rep 2"], ["techrep2", "image techrep2"], ["exp200ms", "word exp200ms"],
    ["1\u56de\u76ee", "run 1\u56de\u76ee"], ["\u5b9f\u9a132_\u5bfe\u7167_1", "run \u5b9f\u9a132 · word \u5bfe\u7167 · number 1"], ["Exp II_WT", "run Exp II · word WT"], ["RepIII", "run RepIII"], ["expt2024_018_WT", "run expt2024_018 · word WT"],
  ]));
  it("several numbers behind a counting word are none of them; sets and batches are a mark of their own", () => all([
    ["replicates1-3", "mark replicates1-3"], ["mice 1 to 5", "mark mice 1 to 5"], ["embryo 1&2_3", "mark embryo 1&2 · number 3"], ["ppERK (1_to_6)", "word ppERK · number 1_to_6"], ["Rep1-3", "run Rep1 · number 3"], ["7to3", "word 7to3"],
    ["set2_WT", "mark set2 · word WT"], ["Dataset III", "mark Dataset III"], ["batch 4", "mark batch 4"], ["DishIV", "image DishIV"], ["collagen IV", "word collagen · word IV"],
  ]));
  it("an animal is what the name calls one; an antibody and in-situ hybridisation are none", () => all([
    ["mouse12_WT", "animal mouse12 · word WT"], ["mouse 3L", "animal mouse 3 · side L"], ["MonkeyC_s1", "animal MonkeyC · mark s1"], ["Fish-A1", "animal Fish-A1"], ["Case27", "animal Case27"], ["donor#2", "animal donor#2"], ["patient 4", "animal patient 4"],
    ["3\u5339\u76ee", "animal 3\u5339\u76ee"], ["\u672a\u51e6\u7406\u30de\u30a6\u30b93", "word \u672a\u51e6\u7406 · animal \u30de\u30a6\u30b93"],
    ["Mouse488", "word Mouse · number 488"], ["vasaRat633", "word vasaRat · number 633"], ["RNA-FISH_2", "word RNA · word FISH · number 2"], ["mouse 12w", "word mouse · amount 12w"],
  ]));
  it("a date has a year; four digits and a gene like Sep4 have none", () => all([
    ["2024-08-19", "date 2024-08-19"], ["20240816_WT", "date 20240816 · word WT"], ["04242023_WT", "date 04242023 · word WT"], ["WT_2021-01-25-173712_1", "word WT · date 2021-01-25 · number 1"], ["PAS 2025-06-11 12.03.34", "word PAS · date 2025-06-11"], ["210304", "date 210304"], ["1-11-2022", "date 1-11-2022"], ["3\u67084\u65e5", "date 3\u67084\u65e5"], ["0304", "number 0304"], ["Sep4", "word Sep · number 4"],
  ]));
  it("doses and times are amounts, written with their unit in any way; a lens and the size of a picture are none", () => {
    all([["10 \u00b5M", "amount 10 \u00b5M"], ["0_5uM", "amount 0_5uM"], ["15minAL140", "amount 15min · word AL · number 140"], ["Day5", "amount Day5"], ["2 kPa", "amount 2 kPa"], ["2hap", "amount 2hap"], ["E12.5", "amount E12.5"], ["10%", "amount 10%"],
      ["20x", "lens 20x"], ["3xFLAG", "word 3xFLAG"], ["1024x1024", "none 1024x1024"]]);
    const value = (name: string) => marksOf(name)[0].value;
    expect(value("100nM")).toBeCloseTo(value("0.1uM"), 12);
    expect(value("90min")).toBe(value("1p5h"));
    expect(value("Day2")).toBe(value("48h"));
  });
  it("wells, fields and sections count images, and so does what a microscope calls a position", () => all([
    ["A01_f02", "image A01 · image f02"], ["r02c04f01p01", "image r02 · image c04 · image f01 · image p01"], ["A24f00d0", "image A24 · image f00 · image d0"], ["slide_3", "image slide_3"], ["Pos0_GL10", "image Pos0 · word GL · number 10"], ["T_1", "number T · number 1"],
    ["XY01", "image XY01"], ["Position001", "image Position001"], ["Series003", "image Series003"], ["Region 1", "image Region 1"], ["Scene-01", "image Scene-01"], ["Point0001", "image Point0001"], ["Seq0003", "image Seq0003"], ["FOV_1", "image FOV_1"], ["\u4f4d\u7f6e1", "image \u4f4d\u7f6e1"], ["\u753b\u50cf1", "image \u753b\u50cf1"],
  ]));
  it("letters and numbers in one piece that no software writes are the name of cells or marks", () => all([
    ["C2C12_3", "word C2C12 · number 3"], ["H9c2_1", "word H9c2 · number 1"], ["m21_R1p5", "mark m21 · mark R1 · mark p5"], ["D2M1", "mark D2 · mark M1"], ["F2_1", "mark F2 · number 1"],
  ]));
  it("a number is never cut: digits, a point and digits are one, whatever stands behind them", () => {
    all([["1.5E-6M", "amount 1.5E-6M"], ["1.5E-6 M", "amount 1.5E-6 M"], ["1.5x10-6 M", "amount 1.5x10-6 M"], ["1\u00b75 uM", "amount 1\u00b75 uM"], ["1.5 wt%", "amount 1.5 wt%"], ["5vol%", "amount 5vol%"], ["10 ppm", "amount 10 ppm"], ["10 microM", "amount 10 microM"], ["5 dyn", "amount 5 dyn"], ["0.6 jcm2", "amount 0.6 jcm2"], ["E13.5", "amount E13.5"]]);
    expect(marksOf("1.5E-6M")[0].value).toBeCloseTo(1.5e-6, 12);expect(marksOf("10 microM")[0].value).toBeCloseTo(marksOf("10 uM")[0].value, 12);expect(marksOf("Drug 1.5").map(({text}) => text)).toEqual(["Drug", "1.5"]);
  });
  it("different numbers beside a word that nobody knows are amounts of it, unless they count or are the numbers of the samples", () => {
    const amounts = (...names: string[]) => {const shown = shownBy([names, names.map((_, at) => `${at}`)]);return names.map(name => marksOf(name, shown).filter(({says}) => says === "amount").map(({text}) => text).join("|"));};
    expect(amounts("Drug 5 foo", "Drug 10 foo")).toEqual(["5 foo", "10 foo"]);expect(amounts("Drug 0.5_foo", "Drug 5_foo")).toEqual(["0.5_foo", "5_foo"]);
    expect(amounts("IL2 0.5 U", "IL2 5 U")).toEqual(["0.5 U", "5 U"]);expect(amounts("Drug 0.5", "Drug 5")).toEqual(["0.5", "5"]);
    expect(amounts("1 foo", "2 foo", "3 foo")).toEqual(["", "", ""]);expect(amounts("13512_liver", "13514_liver")).toEqual(["", ""]);expect(amounts("5 WT", "10 WT")).toEqual(["", ""]);
    expect(amounts("5 sham", "8 MCAO")).toEqual(["", ""]);expect(amounts("slice 1.1", "slice 1.2", "slice 2.1")).toEqual(["", "", ""]);
  });
  it("an amino acid that was changed is a word", () => all([["T199A", "word T199A"], ["S125A", "word S125A"], ["F508L", "word F508L"]]));
  it("the stage of an embryo is an amount, the number of a cell is none", () => all([["2-cell_WT", "amount 2-cell · word WT"], ["cell 2", "image cell 2"], ["WT_3_cell5", "word WT · number 3 · image cell5"]]));
  it("a mark that can mean several things stays what it is; numbers that belong to a name are part of it", () => all([
    ["P3", "mark P3"], ["#1", "mark #1"], ["C1", "mark C1"], ["n=2", "mark n=2"], ["No. 3", "mark No. 3"], ["con1c2", "word con · number 1 · image c2"],
    ["\u85ac1", "word \u85ac · number 1"], ["1\u53f3", "number 1 · side \u53f3"], ["\u2460\u53f3", "number \u2460 · side \u53f3"], ["WT1\u53f3", "word WT · number 1 · side \u53f3"], ["3\u65e5", "amount 3\u65e5"], ["1R", "number 1R"], ["Fig 4d", "mark Fig 4d"], ["KO1", "word KO · number 1"],
    ["H1299", "word H1299"], ["A549", "word A549"], ["Cdk6A", "word Cdk6A"], ["group 2", "word group 2"], ["clone5", "word clone5"],
  ]));
  it("signs, sides and what was done with the picture", () => all([
    ["Dox+", "word Dox · word +"], ["-Dox_1", "word - · word Dox · number 1"], ["+_-", "word +_-"], ["WT-Dox", "word WT · word Dox"], ["left", "side left"], ["\u53f3", "side \u53f3"], ["\u2640", "word \u2640"], ["MAX_WT_crop01", "none MAX · word WT · none crop01"], ["WT_best", "word WT · none best"], ["BEST4", "word BEST · number 4"],
  ]));
  it("tells a picture that shows another one again from how one was saved", () => {
    const again = (name: string) => marksOf(name).filter(({says}) => says === "none").map(({text, name}) => `${text} ${name}`.trim());
    expect(again("WT_3_mask")).toEqual(["mask copy"]);
    expect(again("zoom_WT_crop01")).toEqual(["zoom enlarged", "crop01 enlarged"]);
    expect(again("WT_merge")).toEqual(["merge copy"]);
    expect(again("data_WT_1024x1024.lif")).toEqual(["data", "1024x1024", "lif"]);
    expect(again("raw_WT_old")).toEqual([]);
  });
  it("reads full-width letters and characters stored in parts like the usual ones", () => {
    expect(marksOf("\uff2d\uff4f\uff55\uff53\uff45\uff11\uff12")[0]).toMatchObject({says: "animal", text: "\uff2d\uff4f\uff55\uff53\uff45\uff11\uff12", key: "12"});
    expect(marksOf("\u30c9\u30ca\u30fc1".normalize("NFD"))[0]).toMatchObject({says: "animal", key: "1"});
  });
  it("finds a control inside a word and where it is misspelt", () => {
    for (const label of ["MYO10WT", "wild type", "siCtrl_1", "Cre_contorl", "\u5bfe\u7167\u7fa4"]) expect(isControl(label), label).toBe(true);
    for (const label of ["KO", "Wnt", "FUS"]) expect(isControl(label), label).toBe(false);
    // The two spellings are not the same word all the same.
    expect(marksOf("contorl")[0].key).not.toBe(marksOf("control")[0].key);
    expect(marksOf("Lymph-Node").map(({key}) => key)).toEqual(marksOf("lymph_node").map(({key}) => key));
  });
});
