import {describe, expect, it} from "vitest";
import {compositeLayers, overlayChannels} from "./composite-layers";
import type {ReviewChannel} from "@/lib/workspace/review-preview";

const channel = (id: string, role: ReviewChannel["role"]): ReviewChannel => ({id, label: id, stain: id.toUpperCase(), role});
const previews = (...ids: string[]) => Object.fromEntries(ids.map(id => [id, `blob:${id}`]));

describe("colour merge", () => {
  it("shows the nuclear stain blue and gives each other stain its own colour", () => {
    const layers = compositeLayers({channels: [channel("hoechst", "nuclear"), channel("npm1", "measure"), channel("eu5", "measure")], previews: previews("hoechst", "npm1", "eu5")});
    expect(layers.map(layer => layer.channel)).toEqual(["hoechst", "npm1", "eu5"]);
    expect(layers[0].color).toBe("#3f86ff");
    expect(new Set(layers.map(layer => layer.color)).size).toBe(3);
  });

  it("takes the nuclear stain from the adopted nuclei, and from the assignment before any", () => {
    const channels = [channel("c1", null), channel("c2", null)];
    expect(compositeLayers({channels, previews: previews("c1", "c2"), nuclearChannelId: "c2"}).map(layer => layer.color)).toEqual(["#ff4fb3", "#3f86ff"]);
    // Before the stains are assigned no channel is the nuclear one, and the two still differ.
    const unassigned = compositeLayers({channels, previews: previews("c1", "c2")});
    expect(unassigned.map(layer => layer.color)).not.toContain("#3f86ff");
    expect(new Set(unassigned.map(layer => layer.color)).size).toBe(2);
    // Assigning the nuclear stain recolours only that channel.
    expect(compositeLayers({channels, previews: previews("c1", "c2"), nuclearChannelId: "c1"})[1].color).toBe(unassigned[1].color);
  });

  it("leaves out channels assigned 「使用しない」 and previews not yet loaded", () => {
    const layers = compositeLayers({channels: [channel("dapi", "nuclear"), channel("bright", "unused"), channel("gfp", "measure"), channel("late", "measure")], previews: previews("dapi", "bright", "gfp")});
    expect(layers.map(layer => layer.channel)).toEqual(["dapi", "gfp"]);
  });
});

describe("light through the sample", () => {
  const how = {colours: [{channel_id: "dapi", transmitted: false}, {channel_id: "td", transmitted: true}, {channel_id: "gfp", transmitted: false}]};
  const field = {channels: [channel("dapi", "nuclear"), channel("td", "measure"), channel("gfp", "measure")], previews: previews("dapi", "td", "gfp"), read: {lines: [], note: null, how: how as never}};
  it("is no stain and is not merged", () => {
    expect(compositeLayers(field).map(layer => layer.channel)).toEqual(["dapi", "gfp"]);
    expect(overlayChannels(field, null)).toEqual(["dapi", "gfp"]);
  });
  it("is shown grey where it is all there is", () => {
    expect(compositeLayers({...field, channels: [channel("td", null)]})).toEqual([{channel: "td", src: field.previews.td, color: "#ffffff"}]);
  });
});

describe("the stains merged for a requested measure (#317 D5)", () => {
  const channels = [channel("hoechst", "nuclear"), channel("npm1", "measure"), channel("eu5", "measure")];
  const field = {channels, previews: previews("hoechst", "npm1", "eu5"), nuclearChannelId: "hoechst"};
  const merged = (only: string[] | null) => compositeLayers(field, only).map(layer => layer.channel);
  it("merges the nuclear stain and the stain an intensity reads", () => {
    expect(merged(overlayChannels(field, {metric: "mean", region_set_id: "nuclei", channel_id: "npm1"}))).toEqual(["hoechst", "npm1"]);
  });
  it("merges the nucleolar stain for a nucleolar measure when the nucleoli are defined on it", () => {
    expect(merged(overlayChannels(field, {metric: "nucleolar_area_fraction", region_set_id: "nucleoplasm", channel_id: null}, "npm1"))).toEqual(["hoechst", "npm1"]);
  });
  it("merges the nuclear stain only for a measure that reads no stain", () => {
    expect(merged(overlayChannels(field, {metric: "area_px", region_set_id: "nuclei", channel_id: null}))).toEqual(["hoechst"]);
    // Nucleoli found as the dim regions of the nuclear stain read no other stain.
    expect(merged(overlayChannels(field, {metric: "nucleolar_count", region_set_id: "nucleoplasm", channel_id: null}, ""))).toEqual(["hoechst"]);
  });
  it("merges the nuclear stain and the first other stain without a requested measure, in the colours of the full merge (#326 U07)", () => {
    expect(overlayChannels(field, null)).toEqual(["hoechst", "npm1"]);
    expect(merged(null)).toEqual(["hoechst", "npm1", "eu5"]);
    const all = compositeLayers(field);
    expect(compositeLayers(field, ["eu5"])[0].color).toBe(all[2].color);
  });
  it("falls back to every stain when none of the chosen stains is shown", () => {
    expect(merged(["missing"])).toEqual(["hoechst", "npm1", "eu5"]);
  });
});

