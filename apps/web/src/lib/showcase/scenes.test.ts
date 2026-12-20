import {describe, expect, it} from "vitest";
import {validScenes} from "./index";

const dataset = {title: "Public images", attribution: "Source, CC0", licence: "CC0-1.0", licenceUrl: "https://example.org/l", sourceUrl: "https://example.org/s", caveats: ["note"]};
describe("demo scenes", () => {
  it("keeps complete scenes with their own dataset, regions and examples", () => {
    const scenes = validScenes({version: 1, scenes: [
      {id: "count", label: "核数", workspaceId: "w1", ...dataset, regions: ["nuclei"], examples: [{label: "a", instruction: "b"}]},
      {id: "nucleoli", label: "核小体", workspaceId: "w2", ...dataset, regions: ["nuclei", "nucleoli", "nucleoplasm"], examples: []},
      {id: "broken", label: "", workspaceId: "w3", ...dataset},
    ]});
    expect(scenes.map(scene => scene.id)).toEqual(["count", "nucleoli"]);
    expect(scenes[0].dataset.regions).toEqual(["nuclei"]);
    expect(scenes[0].examples).toEqual([{label: "a", instruction: "b"}]);
  });
  it("reads a single-scene demo as no scenes", () => {
    expect(validScenes(null)).toEqual([]);
    expect(validScenes({version: 1})).toEqual([]);
  });
  it("keeps the opening channel only as a channel id", () => {
    const [kept, dropped] = validScenes({version: 1, scenes: [
      {id: "nucleoli", label: "核小体", workspaceId: "w1", ...dataset, channel: "eu5"},
      {id: "other", label: "他", workspaceId: "w2", ...dataset, channel: "<b>eu5</b>"},
    ]});
    expect(kept.channel).toBe("eu5");
    expect(dropped.channel).toBeUndefined();
  });
  it("keeps the opening measure only as a measure a result can have (D1)", () => {
    const scene = (id: string, requested: unknown) => ({id, label: id, workspaceId: id, ...dataset, requested});
    const [summary, stain, stainless, unknownRegion, positive] = validScenes({version: 1, scenes: [
      scene("a", {metric: "nucleolar_eccentricity", region: "nucleoplasm", channel: null}),
      scene("b", {metric: "mean", region: "nucleoli", channel: "eu5"}),
      scene("c", {metric: "mean", region: "nucleoli", channel: null}),
      scene("d", {metric: "area_px", region: "<svg>", channel: null}),
      scene("e", {metric: "positive_fraction:npm1", region: "nuclei", channel: "npm1"}),
    ]});
    expect(summary.requested).toEqual({version: "1.0.0", metric: "nucleolar_eccentricity", region_set_id: "nucleoplasm", channel_id: null});
    expect(stain.requested).toEqual({version: "1.0.0", metric: "mean", region_set_id: "nucleoli", channel_id: "eu5"});
    expect(stainless.requested).toBeUndefined();
    expect(unknownRegion.requested).toBeUndefined();
    expect(positive.requested).toBeUndefined();
  });
});
