import {describe, expect, it} from "vitest";
import {mergedPresentation} from "./figure-presentation";

describe("an answer's figure presentation (#347)", () => {
  const first = {composition: "images-quantification" as const, legend_terms: {cell_line: "U2OS", treatment: "ActD", stains: null}};
  it("keeps the earlier one when an answer says nothing about the figure", () => {
    expect(mergedPresentation(first, null)).toEqual(first);
    expect(mergedPresentation(undefined, undefined)).toBeNull();
  });
  it("takes the latest composition and keeps the legend terms it leaves out", () => {
    expect(mergedPresentation(first, {composition: "quantification", legend_terms: {cell_line: null, treatment: "ActD, 1 h", stains: "NPM1"}}))
      .toEqual({composition: "quantification", legend_terms: {cell_line: "U2OS", treatment: "ActD, 1 h", stains: "NPM1"}});
    expect(mergedPresentation(first, {composition: "quantification", legend_terms: null})).toEqual({composition: "quantification", legend_terms: first.legend_terms});
  });
});
