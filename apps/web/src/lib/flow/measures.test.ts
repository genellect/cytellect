import {expect, it} from "vitest";
import {isCounted, measuresOf, positiveChannel, stainsOf} from "./measures";
import type {ReviewField} from "../workspace/review-preview";

const channel = (id: string, stain: string | null, role: ReviewField["channels"][number]["role"] = null) => ({id, label: id, stain, role});

it("offers the stains first, then the nuclei, and the nuclear stain last", () => {
  const stains = stainsOf([{channels: [channel("c1", "Hoechst", "nuclear"), channel("c2", "NPM1", "measure"), channel("c3", null, "unused")]}, {channels: [channel("c1", "Hoechst", "nuclear"), channel("c4", null)]}]);
  expect(stains).toEqual({nuclear: {id: "c1", label: "Hoechst"}, others: [{id: "c2", label: "NPM1"}, {id: "c4", label: "c4"}]});
  const measures = measuresOf(stains, {sized: false});
  expect(measures.map(({title}) => title)).toEqual(["核の中の NPM1 の明るさ", "NPM1 陽性の核の割合", "核の中の c4 の明るさ", "c4 陽性の核の割合", "核の大きさ", "核の数（1 枚あたり）", "核の中の Hoechst の明るさ"]);
  expect(measures.map(({place}) => place)).toEqual(["nucleus", "nucleus", "nucleus", "nucleus", null, null, "nucleus"]);
  expect(measures[0].selection).toMatchObject({source: "region", channel_id: "c2", metric: "mean"});
  expect(measuresOf(stains, {sized: true}).map(({selection}) => (selection as {metric: string}).metric)).toEqual(["mean", "positive_fraction", "mean", "positive_fraction", "area_um2", "nucleus_count", "mean"]);
});
it("begins with the share of positive nuclei where the name of a stain asks for it", () => {
  const stains = stainsOf([{channels: [channel("c1", "Hoechst", "nuclear"), channel("c2", "Actin"), channel("c3", "Ki-67")]}]), measures = measuresOf(stains, {sized: false, shifts: {c3: -.5}});
  expect(measures.map(({title}) => title)).toEqual(["Ki-67 陽性の核の割合", "核の中の Actin の明るさ", "Actin 陽性の核の割合", "核の中の Ki-67 の明るさ", "核の大きさ", "核の数（1 枚あたり）", "核の中の Hoechst の明るさ"]);
  expect(measures[0].selection).toMatchObject({metric: "positive_fraction", positivity: {channel_id: "c3", shift: -.5}});
  expect(measures.map(({selection}) => positiveChannel(selection))).toEqual(["c3", null, "c2", null, null, null, null]);
  for (const name of ["Ki67", "EdU-488", "anti-c-Fos", "cFos", "pH3", "phospho-Histone H3", "p21", "NeuN Alexa 594"]) expect(isCounted(name), name).toBe(true);
  for (const name of ["Cy3", "GFP", "Education", "Archaerhodopsin", "Actin", "H3K27me3", "γH2AX"]) expect(isCounted(name), name).toBe(false);
});
it("works without a known nuclear stain", () => {
  expect(measuresOf(stainsOf([{channels: [channel("c1", null)]}]), {sized: false}).map(({title}) => title)).toEqual(["核の中の c1 の明るさ", "c1 陽性の核の割合", "核の大きさ", "核の数（1 枚あたり）"]);
});
