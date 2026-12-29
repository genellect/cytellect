import {describe, expect, it} from "vitest";
import {planOf} from "./import-plan";
import {laterPlan} from "./later-plan";

const said = (before: string[], fresh: string[]) => (laterPlan(planOf(before), planOf([...before, ...fresh]), planOf(fresh), new Set(fresh)).fields ?? [])
  .map(({files, overlays}) => [...files.map(({path}) => path.replace(".tif", "")).sort(), ...(overlays ?? []).map(path => `(${path.replace(".tif", "")})`)].join(" + ")).sort();
const tif = (...names: string[]) => names.map(name => `${name}.tif`);
const pairs = (names: string[], ends: string[]) => tif(...names.flatMap(name => ends.map(end => `${name}${end}`)));

describe("files that are given to an import later", () => {
  it("leave what was said of the others, though read together no name would say a colour", () => {
    const before = pairs(["WT_1", "WT_2", "KO_1", "KO_2"], ["-ch1", "-ch2"]), fresh = pairs(["WT_3", "KO_3"], ["-c1", "-c2"]);
    expect(planOf([...before, ...fresh]).fields).toEqual([]);
    expect(said(before, fresh)).toEqual(["KO_1-ch1 + KO_1-ch2", "KO_2-ch1 + KO_2-ch2", "KO_3-c1 + KO_3-c2", "WT_1-ch1 + WT_1-ch2", "WT_2-ch1 + WT_2-ch2", "WT_3-c1 + WT_3-c2"]);
  });
  it("complete one image that is there, and leave the picture of all its colours aside", () => {
    expect(said(tif("A05_DAPI", "A06_DAPI", "A06_GFP"), tif("A05_GFP", "A07_GFP"))).toEqual(["A05_DAPI + A05_GFP", "A06_DAPI + A06_GFP", "A07_GFP"]);
    const before = planOf(tif("A05_DAPI", "A05_GFP")), names = tif("A05_merge"), together = planOf(tif("A05_DAPI", "A05_GFP", "A05_merge")).fields!;
    expect(laterPlan(before, {fields: together.map(field => ({...field, name: "05"}))}, planOf(names), new Set(names)).fields).toEqual([{...before.fields![0], overlays: names}]);
  });
  it("take no image apart that is there", () => {
    const before = planOf(tif("A05_DAPI", "A05_GFP")), names = tif("B_DAPI"), field = (...own: string[]) => ({files: tif(...own).map(path => ({path}))});
    expect(laterPlan(before, {fields: [field("A05_GFP"), field("A05_DAPI", "B_DAPI")]}, {fields: [field("B_DAPI")]}, new Set(names)).fields).toEqual([...before.fields!, field("B_DAPI")]);
  });
  it("join no two images that are there", () => {
    // DAPI and GFP were chosen by themselves and are images of their own.
    const names = tif("A05_RFP"), before = {fields: tif("A05_DAPI", "A05_GFP").map(path => ({files: [{path}]}))};
    const {fields} = laterPlan(before, planOf(tif("A05_DAPI", "A05_GFP", "A05_RFP")), planOf(names), new Set(names));
    expect(fields!.map(({files}) => files.map(({path}) => path))).toEqual([["A05_DAPI.tif"], ["A05_GFP.tif"], ["A05_RFP.tif"]]);
    expect(laterPlan({fields: []}, {fields: [{files: tif("a_1", "a_2", "a_3").map(path => ({path}))}]}, {fields: []}, new Set(tif("a_3"))).fields).toEqual([]);
  });
});
