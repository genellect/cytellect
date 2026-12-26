import {describe, expect, it} from "vitest";
import {stainOf} from "./grouping";

describe("the stains whose names say what they show", () => {
  it("are written in one way, with the number of the dye, and only those of DNA show nuclei", () => {
    expect(["dapi", "Hoechst33342", "DRAQ5", "egfp", "nucleolin", "mCherry"].map(name => stainOf(name))).toEqual([
      {stain: "DAPI", role: "nuclear"}, {stain: "Hoechst33342", role: "nuclear"}, {stain: "DRAQ5", role: "nuclear"},
      {stain: "EGFP", role: "measure"}, {stain: "NCL", role: "measure"}, {stain: "mCherry", role: "measure"}]);
  });
  it("are never a number or a colour of a channel", () => {
    for (const name of ["c1", "channel2", "w1", "Blue", "DNA", ""]) expect(stainOf(name)).toBeNull();
  });
});
