import {describe, expect, it} from "vitest";
import {nucleusMeasure, proposalRequest, requestedMetric, requestLabel, sameRequest} from "./requested-metric";

describe("the requested measure (#317 B6)", () => {
  it("names the region its values come from and the stain only where it reads one, as the API accepts it", () => {
    expect(requestedMetric("nucleolar_area_fraction", "nucleoli", "npm1")).toEqual({version: "1.0.0", metric: "nucleolar_area_fraction", region_set_id: "nucleoplasm", channel_id: null});
    expect(requestedMetric("mean", "nucleoplasm", "npm1")).toEqual({version: "1.0.0", metric: "mean", region_set_id: "nucleoplasm", channel_id: "npm1"});
    expect(requestedMetric("area_px", "nuclei", "dna")?.channel_id).toBeNull();
    // What the API would refuse is not requested: a stain missing or a field's positivity.
    expect(requestedMetric("mean", "nuclei", null)).toBeNull();
    expect(requestedMetric("log2_nucleoplasm_over_nucleolus", "nucleoplasm", null)).toBeNull();
    expect(requestedMetric("solidity", "nucleoli", null)?.region_set_id).toBe("nuclei");
    expect(requestedMetric("positive_fraction", "nuclei", "gfp")).toBeNull();
  });
  it("reads an applied proposal's comparison outcome, else its first measure", () => {
    const draft = {metrics: [{metric: "nucleolar_count", channel: null, region: "nucleoplasm"}], statistics: {y: {metric: "nucleolar_area_fraction", channel: null, region: null}}};
    expect(proposalRequest(draft, "nucleoplasm")).toMatchObject({metric: "nucleolar_area_fraction", region_set_id: "nucleoplasm"});
    expect(proposalRequest({...draft, statistics: {y: null}}, "nucleoplasm")).toMatchObject({metric: "nucleolar_count"});
    expect(proposalRequest({metrics: [{metric: "mean_raw", channel: "npm1", region: "nucleoplasm"}], statistics: {}}, "nuclei"))
      .toEqual({version: "1.0.0", metric: "mean", region_set_id: "nucleoplasm", channel_id: "npm1"});
    expect(proposalRequest({metrics: [], statistics: {}}, "nuclei")).toBeNull();
  });
  it("tells a value of each nucleus from a value of each region", () => {
    expect(nucleusMeasure(requestedMetric("nucleolar_area_fraction", "nucleoli", null)!)).toBe(true);
    expect(nucleusMeasure(requestedMetric("mean", "nuclei", "npm1")!)).toBe(true);
    expect(nucleusMeasure(requestedMetric("mean", "nucleoplasm", "npm1")!)).toBe(false);
    expect(nucleusMeasure(requestedMetric("median", "nuclei", "npm1")!)).toBe(false);
  });
  it("compares and names a request", () => {
    const request = requestedMetric("mean", "nucleoplasm", "npm1")!;
    expect(sameRequest(request, {metric: "mean", region_set_id: "nucleoplasm", channel_id: "npm1"})).toBe(true);
    expect(sameRequest(request, {...request, channel_id: "dna"})).toBe(false);
    expect(sameRequest(null, undefined)).toBe(true);
    expect(requestLabel(request, () => "NPM1")).toBe("核質の平均輝度（NPM1）");
    expect(requestLabel(requestedMetric("nucleolar_area_fraction", "nucleoplasm", null)!, () => "x")).toBe("核小体面積割合");
  });
});
