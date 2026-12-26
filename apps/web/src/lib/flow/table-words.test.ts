import {describe, expect, it} from "vitest";
import {isCount, isEmpty, isHowMany, isImage, isMinus, isName, isPictureDay, meaningOf, needsHeader, withHeader, type Meaning} from "./table-words";

describe("what a header says", () => {
  it("is known from the words that laboratories write", () => {
    const told: Record<Meaning, string[]> = {
      group: ["Treatment", "Genotype", "Mouse strain", "hiPSC line", "drug", "Group", "Cell type", "siRNA", "Pathogen", "Sensor", "Induction", "Sample type (core/resection)", "Infection (24 hours)", "Group number", "Genotype/label in Figure", "群", "遺伝子型", "投与", "細胞株"],
      time: ["Time (min)", "time_point", "Hours", "Day", "時間", "投与後"], dose: ["Dose", "Concentration (nM)", "drug_dose", "conc", "濃度", "投与量"],
      run: ["Experiment", "Replicate", "Biological replicate", "Rep", "Batch", "Date", "実験回", "実験日", "日付"], animal: ["Mouse ID", "Animal", "Donor", "patient", "マウス番号", "個体"],
      sample: ["Sample", "ID", "Sample name", "試料", "標本番号"], below: ["Well", "Section", "slide", "Image_ID", "Field", "Technical replicate", "row", "column", "切片", "視野", "ウェル"],
      region: ["Brain region", "Tissue", "side", "部位", "左右"], trait: ["Sex", "Age (weeks)", "性別", "週齢"],
      stain: ["Primary antibody 2", "Channel1", "stain_cy5_647", "405", "Alexa 488", "抗体", "染色"], note: ["Comments", "Treatment notes", "Objective", "file type", "備考", "倍率"],
      value: ["Group size", "Total_cells", "Cell count", "Mean intensity", "Number of cells", "細胞数", "陽性率"],
    };
    for (const [meaning, headers] of Object.entries(told)) for (const header of headers) expect([header, meaningOf(header)]).toEqual([header, meaning]);
    expect(["", "Foo", "???"].map(meaningOf)).toEqual([null, null, null]);
  });
  it("may be only its unit: a capital M is an amount, a small one a length", () => {
    expect(["Paclitaxel (nM)", "X (h)", "X (mm)"].map(meaningOf)).toEqual(["dose", "time", null]);
  });
  it("asks how many there are, or for the day of the picture", () => {
    expect(["embryos", "Channels", "Number of mice (n)", "mice", "Mouse", "Class", "Status", "Analysis", "stain ID"].map(isHowMany)).toEqual([true, true, true, true, false, false, false, false, false]);
    expect(["scan date", "Acquisition Date", "date of imaging", "撮影日", "Date", "Experiment date", "実験日"].map(isPictureDay)).toEqual([true, true, true, true, false, false, false]);
  });
  it("is an image where the word says it, so that its number counts no animals", () => {
    expect(["Image_ID", "File name", "画像", "Mouse", "ID"].map(isImage)).toEqual([true, true, true, false, false]);
  });
});

describe("what a cell says", () => {
  it("is nothing for a line or n/a, and an answer for None and for a sign: - beside +, -/- beside +/+", () => {
    expect(["", "---", "n/a", "N.A.", "NaN", "?", "不明"].map(isEmpty)).toEqual(Array(7).fill(true));
    expect(["None", "0", "なし", "untreated", "no", "-", "+", "-/-", "+/+"].map(isEmpty)).toEqual(Array(9).fill(false));
    expect(["-", "\u2212", "--", "+", "-/-", "a-b"].map(isMinus)).toEqual([true, true, true, false, false, false]);
  });
  it("needs the header when it is a number, yes or no", () => {
    expect(["10", "0.5", "+", "yes", "なし"].map(needsHeader)).toEqual(Array(5).fill(true));
    expect(["10 nM", "WT", "Rep1"].map(needsHeader)).toEqual([false, false, false]);
    expect([withHeader("4", "Time (min)"), withHeader("10.0", "Concentration, %"), withHeader("101", "mouse ID"), withHeader("101", "マウス番号"), withHeader("3", "Dose_nM"), withHeader("yes", "ActD (matched)")]).toEqual(["4 min", "10%", "mouse 101", "マウス 101", "3 nM", "ActD yes"]);
  });
  it("is what an animal is called when it has a number or a letter", () => {
    expect(["101", "m101", "Monkey A", "WT-a", "infected cells", "Polystyrene beads"].map(isName)).toEqual([true, true, true, true, false, false]);
  });
  it("counts whatever word stands beside its number, and a kind of experiment does not", () => {
    expect(["3", "IF6", "batch 2", "B", "Rep 3", "2023-04-07", "実験 2", "III", "'01-02"].map(isCount)).toEqual(Array(9).fill(true));
    expect(["double KO experiment", "drug screen", "knockdown"].map(isCount)).toEqual([false, false, false]);
  });
});
