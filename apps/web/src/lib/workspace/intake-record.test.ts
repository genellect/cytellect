import {describe, expect, it} from "vitest";
import {missingImages} from "./intake-record";
import type {SelectionEntry} from "./api-adapter";
import type {ExperimentDesign} from "./experiment-design";

const design = {version:"1.0.0",layout:"pair",control_group_id:"c",independence_confirmed:false,groups:[{id:"c",label:"未処理"},{id:"t",label:"ActD"}],runs:[{id:"r1",label:"Rep1"}],fields:{}} as unknown as ExperimentDesign;
const row = (id:string, value:Partial<SelectionEntry>):SelectionEntry => ({id, field_id:null, revision_id:null, exclusion_reason:null, ...value});

describe("the images that a comparison saved earlier counts as missing", () => {
  it("counts images that never became a field by the group the researcher chose, without mask candidates or registered rows", () => {
    const entries = [
      row("field", {field_id:"f", intake:{names:["a.tif"], state:"registered"}}),
      row("broken", {intake:{names:["test-truncated-DRAQ.tif"], state:"rejected", stage:"register", code:"unsupported_or_invalid_region_image", target:{run_id:"r1", group_id:"c", sample:null}}}),
      row("lost", {intake:{names:["b.tif"], state:"pending", target:{run_id:"r1", group_id:"c", sample:null}}}),
      row("mask", {intake:{names:["mask.tif"], state:"rejected", stage:"register", code:"region_image_bit_depth_unsupported"}}),
      row("fractions", {intake:{names:["float.ome.tif"], state:"rejected", stage:"register", code:"region_image_sample_type_unsupported"}}),
      row("old", {}),
      row("older", {exclusion_reason:"Upload interrupted"}),
    ];
    expect(missingImages({entries}, design)).toEqual([
      {group:"未処理", run:"Rep1", reason:"読めない TIFF", count:1},
      {group:"未処理", run:"Rep1", reason:"登録未完了", count:1},
      {group:"群の指定なし", run:null, reason:"8/16-bit 以外の画像", count:1},
      {group:"群の指定なし", run:null, reason:"理由の記録なし", count:1},
      {group:"群の指定なし", run:null, reason:"除外の理由：Upload interrupted", count:1},
    ]);
    expect(missingImages(null, design)).toEqual([]);
  });
});
