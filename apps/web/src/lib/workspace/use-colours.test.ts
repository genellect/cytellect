import {describe, expect, it} from "vitest";
import type {WorkspaceColour} from "./api-adapter";
import {askedColour, channelIn, colourOf, type ChosenStain} from "./use-colours";

const colour = (channel_id: string, stain: string, nuclear: boolean, ids: Record<string, string>): WorkspaceColour => ({channel_id, label: stain, stain, nuclear, ids});
const image = (id: string, ...channels: string[]) => ({id, channels: channels.map(channel => ({id: channel}))});
/** What 統計 shows for a chosen stain, and the channel of an image, whichever is open. */
const sets: Array<[string, WorkspaceColour[], Array<ReturnType<typeof image>>]> = [
  ["two antibodies, each on days of its own", [colour("nuc", "核", true, {a: "nuc", b: "nuc"}), colour("c2", "NPM1抗体", false, {a: "c2"}), colour("c2-2", "抗FBL抗体", false, {b: "c2-2"})], [image("a", "nuc", "c2"), image("b", "nuc", "c2-2")]],
  ["names on one day and numbers on another", [colour("dapi", "DAPI", true, {a: "ch1", b: "dapi"}), colour("ch2", "CH2", false, {a: "ch2"}), colour("edu", "EdU", false, {b: "edu"})], [image("a", "ch1", "ch2"), image("b", "edu", "dapi")]],
  ["two colours that were swapped on one day", [colour("ch1", "CH1", true, {a: "ch1", b: "ch2"}), colour("ch2", "CH2", false, {a: "ch2"})], [image("a", "ch1", "ch2"), image("b", "ch1", "ch2")]],
];

describe.each(sets)("the chosen stain of an analysis with %s", (_name, colours, images) => {
  it("is the one that was chosen in 統計, whichever image is open, before and after", () => {
    for (const {channel_id, ids} of colours) {
      const chosen: ChosenStain = {channel: channel_id};
      expect(askedColour(colours, chosen)?.channel_id).toBe(channel_id);
      for (const open of images) expect(channelIn(colours, chosen, open)).toBe(ids[open.id]);
    }
  });
  it("is the one that was chosen on an image, also on the other images", () => {
    for (const {id, channels} of images) for (const {id: channel} of channels) {
      const chosen = {channel, field: id}, own = colourOf(colours, chosen);
      expect(channelIn(colours, chosen, images.find(open => open.id === id))).toBe(channel);
      if (own) {expect(askedColour(colours, chosen)).toBe(own);for (const open of images) expect(channelIn(colours, chosen, open)).toBe(own.ids[open.id]);}
    }
  });
  it("is never the nuclei for want of another", () => {
    expect(askedColour(colours, null)?.nuclear).toBe(false);
    expect(askedColour(colours, {channel: "gone"})?.nuclear).toBe(false);
  });
});
it("is the channel itself while there is no list of the stains", () => {
  expect(channelIn([], {channel: "c2"}, image("a", "c1", "c2"))).toBe("c2");
  expect(channelIn([], {channel: "c3"}, image("a", "c1", "c2"))).toBeUndefined();
  expect(askedColour([], {channel: "c2"})).toBeUndefined();
});
