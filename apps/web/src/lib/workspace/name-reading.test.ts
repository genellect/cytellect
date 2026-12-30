import {describe, expect, it} from "vitest";
import {stainIn, stainOf, wordKind} from "./channel-words";
import {countsOf} from "./name-axes";
import {splitPath} from "./name-parts";
import {colourOf, readNames} from "./name-reading";

/** What single words say. Which files are one field is tried on whole selections (import-plan.test.ts). */
describe("what a name says about a colour", () => {
  it("filters, dyes and proteins name a channel and never what was stained", () => {
    for (const word of ["FITC", "TRITC", "Cy3", "Cy5", "Cy7", "Texas Red", "Alexa Fluor 488", "CFP", "YFP", "BFP", "tdTomato", "iRFP", "mNeonGreen", "SYTOX Green", "BF", "DIC", "phase contrast"]) {
      expect(wordKind(word), word).not.toBeNull();
      expect(stainOf(word), word).toBeNull();
      expect(colourOf(word), word).toMatchObject({colour: word, stain: null});
    }
    expect(["DAPI", "Hoechst33342", "DRAQ5"].map(word => stainOf(word)?.role)).toEqual(["nuclear", "nuclear", "nuclear"]);
    // Conditions, genes and ordinary words are no colours.
    for (const word of ["WT", "KO", "ctrl", "KRAS", "day", "cell", "sample", "Merger", "Redd1"]) expect(wordKind(word), word).toBeNull();
  });
  it("a stain stays known with the number of its dye, its laser line or its antibody, and with nothing else", () => {
    const names = ["Hoechst 33342", "Hoechst-33342", "DAPI 405", "DAPI_405", "NCL-488", "NCL-Alexa488", "anti-NCL", "\u03b1-NCL"];
    expect(names.map(name => stainIn(name)?.stain)).toEqual(["Hoechst33342", "Hoechst33342", "DAPI405", "DAPI405", "NCL488", "NCL", "NCL", "NCL"]);
    for (const name of ["NCL-KO", "WT DAPI", "DAPI GFP", "H2B-GFP", "slide 1 GFP"]) expect(stainIn(name), name).toBeNull();
  });
  it("one colour is the same however it is written, and different ones are never taken for the same", () => {
    for (const same of [["CY3", "cy3", "Cy3"], ["Hoechst 33342", "Hoechst_33342", "hoechst33342"], ["Alexa 488", "Alexa488"], ["Cy5.5", "Cy5-5"], ["ch 1", "ch1"], ["Channel 1", "channel1"]]) expect(new Set(same.map(name => colourOf(name).token)).size, same[0]).toBe(1);
    const names = ["Cy3", "vsvg-cfp", "γH2AX", "βH2AX", "核膜", "細胞膜", "\u03bb1", "\u03bb2", "(!)", "IL-1a", "IL-1b", "IL1"];
    expect(new Set(names.map(name => colourOf(name).token)).size).toBe(names.length);
  });
  it("a name of two proteins says neither, also where they are pieces of longer names, and a dye beside a protein is the colour", () => {
    const said = (name: string) => readNames([`${name}.tif`]).get(`${name}.tif`)!.colour;
    for (const name of ["U2OS_mRFP-KDEL_CBLN3-GFP_06", "HeLa_H2B-GFP_mCherry_1", "mCherry_HeLa_H2B-GFP", "GFP-LC3_mCherry-Parkin", "GFP_mCherry_01"]) expect(said(name), name).toBeNull();
    expect(["U2OS_CBLN3-GFP_06", "H2B-GFP_GFP_1", "HeLa_H2B-GFP_DAPI_1"].map(said)).toEqual(["GFP", "GFP", "DAPI"]);
  });
  it("a folder says a colour only with its whole name, which may be numbered", () => {
    const said = (folder: string) => readNames([`${folder}/1.tif`]).get(`${folder}/1.tif`)!.colour;
    expect(["DAPI", "1_DAPI", "FITC", "20585-Hoechst", "ch01", "Channel 2"].map(said)).toEqual(["DAPI", "DAPI", "FITC", "Hoechst", "ch01", "Channel 2"]);
    for (const name of ["HeLa GFP", "slide 1 GFP", "H2B-GFP", "GFP+", "GFP-", "DAPI 001", "DAPI2", "C1", "w2", "WT", "2026-12-25"]) expect(said(name), name).toBeNull();
  });
});

describe("what a name counts", () => {
  it("cuts a path into its folders, its name and its ending", () => {
    expect(splitPath("plate 1/day 2/A01_DAPI.ome.tif")).toEqual({folders: ["plate 1", "day 2"], stem: "A01_DAPI", ending: ".ome.tif"});
    expect(splitPath("plate\\A01f00d0.C01")).toEqual({folders: ["plate"], stem: "A01f00d0", ending: ".C01"});
    expect(splitPath("A01.v2_DAPI")).toEqual({folders: [], stem: "A01.v2_DAPI", ending: ""});
  });
  it("gives all planes and moments of a picture one name, with the places of what it counts", () => {
    const names = ["day 1/x_z9_t001_c1.tif", "day 1/x_z10_t001_c1.tif", "day 1/x_z9_t002_c1.tif", "day 1/x_z10_t002_c1.tif"], counts = countsOf(names);
    expect(names.map(name => [counts.get(name)!.z, counts.get(name)!.t])).toEqual([[9, 1], [10, 1], [9, 2], [10, 2]]);
    expect(new Set([...counts.values()].map(({rest}) => rest))).toEqual(new Set(["day 1/x_z0_t000_c1.tif"]));
    const {rest, cuts} = counts.get(names[1])!, {stem} = splitPath(rest);
    expect(cuts.map(({level, range}) => [level, stem.slice(...range!)])).toEqual([[0, "z0"], [0, "t000"]]);
  });
});
