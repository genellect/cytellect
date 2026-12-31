import {describe, expect, it} from "vitest";
import {defaultNucleolarMarker, markerOf, nextNucleolarBasis, nucleolarBasis, nucleolarDetectorV2} from "./nucleolar-definition";

describe("nucleolar definition", () => {
  it("uses pixel defaults without a pixel size and DAPI-poor as the default source", () => {
    expect(nucleolarDetectorV2({source: "dapi_poor", marker: "", pixelUm: null, relative: 0.7})).toMatchObject({
      protocol_version: "2.0.0", source: "dapi_poor", smoothing_sigma_px: 2, rim_exclusion_px: 4, minimum_area_px: 4});
  });
  it("scales physical marker defaults while retaining the recorded marker sigma", () => {
    const detector = nucleolarDetectorV2({source: "marker", marker: "ubf", pixelUm: 0.0355, relative: 0.7});
    expect(detector).toMatchObject({protocol_version: "2.1.0", source: "marker", smoothing_sigma_px: 0.7, rim_exclusion_px: 17, background_radius_px: 28, minimum_area_px: 238});
  });
  it("defaults to the recorded nucleolar stain every field has in the same channel, NPM1 first (A02)", () => {
    const field = (stains: Array<string | null>, roles: Record<number, string> = {}) => ({channels: stains.map((stain, index) => ({id: `c${index + 1}`, stain, role: roles[index + 1] ?? null}))});
    expect(defaultNucleolarMarker([field(["Hoechst", "NPM1", "5-EU"]), field(["Hoechst", "npm1 ", "5-EU"])])).toBe("c2");
    expect(defaultNucleolarMarker([field(["DAPI", "UBF", "NPM1"])])).toBe("c3");
    expect(defaultNucleolarMarker([field(["DAPI", "Fibrillarin"])])).toBe("c2");
    // None, or not the same one everywhere: the DNA-poor region stays. NCL has its own method and is never chosen here.
    expect(defaultNucleolarMarker([])).toBe("");
    // A slide's record writes the dye behind the marker (tests/test_colour_identity.py has the same names).
    expect(["NCL (Opal 570)", "FBL (Opal 570)", " npm1 ", "CD8", "(Opal 520)", null].map(markerOf)).toEqual(["ncl", "fbl", "npm1", "cd8", "", ""]);
    expect(defaultNucleolarMarker([field(["DAPI", "FBL (Opal 570)"])])).toBe("c2");
    expect(defaultNucleolarMarker([field(["DAPI", "GFP", null])])).toBe("");
    expect(defaultNucleolarMarker([field(["DAPI", "NCL"])])).toBe("");
    expect(defaultNucleolarMarker([field(["DAPI", "UBF", "FBL"])])).toBe("");
    expect(defaultNucleolarMarker([field(["DAPI", "NPM1"]), field(["DAPI", "GFP", "NPM1"])])).toBe("");
    // A channel used for the nuclei, or set aside, is not a marker.
    expect(defaultNucleolarMarker([field(["DAPI", "NPM1"], {2: "unused"})])).toBe("");
    expect(defaultNucleolarMarker([field(["DAPI", "NPM1"], {2: "nuclear"})])).toBe("");
  });
  it("names what the nucleoli are detected from, for a result and for the next measurement (A02)", () => {
    const stain = (id: string) => ({c0: "Hoechst", c1: "NPM1"})[id] ?? id;
    expect(nucleolarBasis({defining_channel_id: "c0", detector: {engine: "cytellect-nucleolar-v2", source: "dapi_poor"}}, stain)).toBe("Hoechst の暗い部分");
    expect(nucleolarBasis({defining_channel_id: "c1", detector: {engine: "cellpose-sam-ncl-parent"}}, stain)).toBe("NPM1 の陽性領域");
    expect(nucleolarBasis(undefined, stain)).toBe("");
    const definition = {marker: "", pixelUm: null, relative: 0.7};
    expect(nextNucleolarBasis({...definition, source: "dapi_poor"}, "c0", stain)).toBe("Hoechst の暗い部分");
    expect(nextNucleolarBasis({...definition, source: "marker", marker: "c1"}, "c0", stain)).toBe("NPM1 の陽性領域");
    // No stain chosen yet: nothing is claimed.
    expect(nextNucleolarBasis({...definition, source: "marker"}, "c0", stain)).toBe("");
  });
});
