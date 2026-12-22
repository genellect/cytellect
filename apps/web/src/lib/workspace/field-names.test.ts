import {describe, expect, it} from "vitest";
import {shortFieldNames} from "./field-names";

const named = (...labels: string[]) => [...shortFieldNames(labels.map((label, index) => ({id: String(index), label}))).values()];

describe("shortFieldNames", () => {
  it("keeps the parts that tell exported files apart", () => {
    expect(named("40x_1.4_Rep2_Untreated_20211201_01_61.ome.tif", "40x_1.4_Rep2_ActD1_20211201_01_111.ome.tif", "40x_1.4_Rep1_ActD1_20211201_01_53.ome.tif"))
      .toEqual(["Rep2_Untreated_61", "Rep2_ActD1_111", "Rep1_ActD1_53"]);
  });
  it("leaves out the shared start and end of names of different shapes", () => {
    expect(named("exp_ctrl_a_1.tif", "exp_drug_1.tif")).toEqual(["ctrl_a", "drug"]);
    expect(named("day 1 ctrl.tif", "day 1 drug.tif", "day 2 drug.tif")).toEqual(["1 ctrl", "1 drug", "2 drug"]);
  });
  it("names a bare number as a field", () => {expect(named("img_01.tif", "img_02.tif")).toEqual(["視野 01", "視野 02"]);});
  it("keeps whole names when shortening would confuse them", () => {
    expect(named("a.tif", "a.png")).toEqual(["a.tif", "a.png"]);
    expect(named("View", "View 2")).toEqual(["View", "View 2"]);
    expect(named("same.tif")).toEqual(["same.tif"]);
    expect(named("A01", "B07")).toEqual(["A01", "B07"]);
  });
});
