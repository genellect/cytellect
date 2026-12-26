import {describe, expect, it} from "vitest";
import {nextPicture} from "./next-picture";

/** Two groups of two pictures beside each other, over two runs; the second run has one picture more in the first group. */
const at = (name: string, left: number, top: number) => ({name, left, top});
const PICTURES = [at("a1", 100, 0), at("a2", 170, 0), at("b1", 260, 0), at("b2", 330, 0), at("a3", 100, 80), at("a4", 170, 80), at("a5", 100, 150), at("b3", 260, 80)];
const from = (name: string, key: string) => nextPicture(PICTURES, PICTURES.find(own => own.name === name)!, key)?.name ?? null;

describe("the arrow keys among the pictures", () => {
  it("goes along a row over the groups, and stops at its ends", () => {
    expect([from("a1", "ArrowRight"), from("a2", "ArrowRight"), from("b1", "ArrowLeft"), from("b2", "ArrowRight"), from("a1", "ArrowLeft")]).toEqual(["a2", "b1", "a2", null, null]);
  });
  it("goes up and down to the picture that stands there, or to the nearest one", () => {
    expect([from("a1", "ArrowDown"), from("a3", "ArrowDown"), from("a5", "ArrowUp"), from("b2", "ArrowDown"), from("a1", "ArrowUp")]).toEqual(["a3", "a5", "a3", "b3", null]);
  });
});
