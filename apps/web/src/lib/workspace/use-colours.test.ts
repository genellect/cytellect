import {describe, expect, it} from "vitest";
import {askedColour, colourIn} from "./use-colours";

const nuclei = {channel_id: "ch1", label: "DAPI", stain: "DAPI", nuclear: true, ids: {day1: "ch1", day3: "ch2"}};
const edu = {channel_id: "ch2", label: "EdU", stain: "EdU", nuclear: false, ids: {day1: "ch2", day3: "ch1"}};

describe("the colour that a result is asked for", () => {
  it("is that of the image on the screen, whatever its channel is called there", () => {
    expect(askedColour([nuclei, edu], "", "day1", "ch2")).toBe(edu);
    expect(askedColour([nuclei, edu], "", "day3", "ch2")).toBe(nuclei);
    expect(colourIn([nuclei, edu], "day3", "ch1")).toBe(edu);
  });
  it("stays the chosen one, and is never the nuclei for want of another", () => {
    expect(askedColour([nuclei, edu], "ch2", "day3", "ch2")).toBe(edu);
    expect(askedColour([nuclei, edu], "", "another", "c7")).toBe(edu);
    expect(askedColour([], "ch2", "day1", "ch2")).toBeUndefined();
  });
});
