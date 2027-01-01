import {describe, expect, it} from "vitest";
import {placesLike, planWith} from "./joined-images";

const MUSCLE = ["siCON", "siCON_Dex", "siDUSP22_Dex"].flatMap(group => [1, 2, 3].flatMap(animal => ["2A", "L", "D"].map(stain => `Type ${stain}/${group} ${stain}/${group} ${animal} ${stain}.tif`)));
const single = (paths: readonly string[]) => paths.map(path => [path]);
const names = (fields: ReturnType<typeof placesLike>) => fields.map(({files}) => files.map(({path}) => path));

describe("images put together by the researcher", () => {
  it("bring every other place that is named alike", () => {
    const fields = placesLike(MUSCLE.slice(0, 3), single(MUSCLE));
    expect(fields).toHaveLength(9);
    expect(fields[0].files.map(({path, colour}) => [path, colour])).toEqual([["Type 2A/siCON 2A/siCON 1 2A.tif", "2A"], ["Type L/siCON L/siCON 1 L.tif", "L"], ["Type D/siCON D/siCON 1 D.tif", "D"]]);
    expect(new Set(names(fields).flat()).size).toBe(27);
  });
  it("keep a place that lacks a colour, and leave alone what is alone", () => {
    const paths = MUSCLE.filter(path => path !== "Type L/siCON_Dex L/siCON_Dex 2 L.tif" && !(path.includes("siDUSP22_Dex 3") && !path.includes("2A"))), fields = placesLike(MUSCLE.slice(0, 3), single(paths));
    expect(fields).toHaveLength(8);expect(names(fields).filter(files => files.length === 2)).toEqual([["Type 2A/siCON_Dex 2A/siCON_Dex 2 2A.tif", "Type D/siCON_Dex D/siCON_Dex 2 D.tif"]]);
  });
  it("tell nothing about other images when the chosen ones are not named alike", () => {
    expect(placesLike(["a/one.tif", "b/two/three.tif"], single(["a/one.tif", "b/two/three.tif"]))).toEqual([]);
    expect(placesLike(["a/1.tif"], single(["a/1.tif"]))).toEqual([]);
  });
  it("never put two files of one colour into one place", () => {
    const paths = ["x_red.tif", "x_green.tif", "y_red.tif", "Y_red.tif", "y_green.tif"];
    expect(names(placesLike(["x_red.tif", "x_green.tif"], single(paths)))).toEqual([["x_red.tif", "x_green.tif"]]);
  });
  it("change nothing about the places that were known", () => {
    const known = {fields: [{name: "a", files: [{path: "a_ch1.tif", colour: "ch1"}, {path: "a_ch2.tif", colour: "ch2"}], overlays: []}]}, images = [["a_ch1.tif", "a_ch2.tif"], ...single(MUSCLE)];
    const once = planWith(known, images, placesLike(MUSCLE.slice(0, 3), images));
    expect(once.fields).toHaveLength(10);expect(once.fields![0]).toBe(known.fields[0]);
    // A second choice keeps what the first one put together.
    const after = [["a_ch1.tif", "a_ch2.tif"], ...once.fields!.slice(1).map(({files}) => files.map(({path}) => path)), ["b red.tif"], ["b green.tif"]];
    const twice = planWith(known, after, placesLike(["b red.tif", "b green.tif"], after));
    expect(twice.fields).toHaveLength(11);expect(twice.fields!.map(({files}) => files.length)).toEqual([2, ...Array(9).fill(3), 2]);
  });
});
