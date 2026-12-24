import {describe, expect, it} from "vitest";
import {automaticBackgrounds, type BackgroundSource} from "./automatic-background";

const source = (field_id: string, condition: string | null, value: number | null, kind = "automatic_candidate"): BackgroundSource => ({field_id, metadata: {condition},
  channel_provenance: [{channel: {channel_id: "dna"}, background: {background_source: "automatic_candidate", background_median: 1}},
    {channel: {channel_id: "rna"}, background: {background_source: kind, background_median: value}}]});
const channel = {channel_id: "rna"};

describe("the automatic background beside corrected values", () => {
  it("lists the saved background of the compared stain, by group and highest first", () => {
    const result = automaticBackgrounds({metric: "mean_corrected", channel, source_fields: [source("a", "Control", 113), source("b", "Control", 1312), source("c", "KO", 106)]});
    expect(result).toMatchObject({metric: "mean_corrected", raw: "mean", channel: "rna",
      groups: [{group: "Control", fields: 2, low: 113, high: 1312, missing: 0}, {group: "KO", fields: 1, low: 106, high: 106}]});
    expect(result!.groups[0].values).toEqual([{field: "b", value: 1312}, {field: "a", value: 113}]);
  });
  it("counts a field without an estimate as missing, never as zero", () => {
    expect(automaticBackgrounds({metric: "integrated_corrected", channel, source_fields: [source("a", null, null), source("b", null, 0)]})!.groups)
      .toMatchObject([{group: null, fields: 2, low: 0, high: 0, missing: 1}]);
  });
  it("adds nothing to raw values, to a background the researcher outlined, or to a measure without a stain", () => {
    expect(automaticBackgrounds({metric: "mean", channel, source_fields: [source("a", "Control", 113)]})).toBeNull();
    expect(automaticBackgrounds({metric: "mean_corrected", channel, source_fields: [source("a", "Control", 113, "confirmed_roi")]})).toBeNull();
    expect(automaticBackgrounds({metric: "area_px", channel: null, source_fields: [source("a", "Control", 113)]})).toBeNull();
    expect(automaticBackgrounds({metric: "mean_corrected", channel})).toBeNull();
  });
  it("reads the stain of a distribution from its request", () => {
    expect(automaticBackgrounds({metric: "mean_corrected", spec: {selection: {channel_id: "rna"}}, source_fields: [source("a", null, 113), source("b", null, 900), source("c", null, null), source("d", null, null), source("e", null, null)],
      field_summary: [{field_id: "a", status: "selected"}, {field_id: "b", status: "no_selected_values", excluded: 3, missing_metric_selected: 0},
        // c: selected regions without a value; d: every region excluded, with no estimate either; e: no region found.
        {field_id: "c", status: "no_selected_values", excluded: 0, missing_metric_selected: 4}, {field_id: "d", status: "no_selected_values", excluded: 5, missing_metric_selected: 0}, {field_id: "e", status: "no_regions", excluded: 0, missing_metric_selected: 0}]}))
      .toMatchObject({channel: "rna", groups: [{fields: 2, low: 113, high: 113, missing: 1}]});
  });
  it("leaves out the fields whose values are not in the comparison", () => {
    const fields = [source("a", "Control", 113), source("b", "Control", 1312), source("c", "KO", 106), source("d", "Rescue", 500), source("e", "KO", 700)];
    const ledger = [{field_id: "a", in_scope: true, explicitly_excluded: false, status: "selected"}, {field_id: "b", in_scope: true, explicitly_excluded: true, status: "excluded"},
      {field_id: "c", in_scope: true, explicitly_excluded: false, status: "selected"}, {field_id: "d", in_scope: false, explicitly_excluded: false, status: "out_of_scope"},
      {field_id: "e", in_scope: true, explicitly_excluded: false, status: "channel_negative_control"}];
    expect(automaticBackgrounds({metric: "mean_corrected", channel, source_fields: fields, source_field_ledger: ledger})!.groups)
      .toMatchObject([{group: "Control", fields: 1, low: 113, high: 113}, {group: "KO", fields: 1, low: 106, high: 106}]);
  });
  it("reads the corrected axis of an association", () => {
    expect(automaticBackgrounds({x_source: {metric: "area_px", channel: null, source_fields: [source("a", "Control", 113)]},
      y_source: {metric: "mean_corrected", channel, source_fields: [source("a", "Control", 113)]}})).toMatchObject({raw: "mean", groups: [{low: 113}]});
  });
});
