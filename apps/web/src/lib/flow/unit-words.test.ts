import {describe, expect, it} from "vitest";
import {howMany, unitWords} from "./unit-words";

const animals = (...labels: string[]) => ({unit: "animal" as const, units: labels.map((label, at) => ({id: `u${at}`, label}))});

describe("the word for what n counts", () => {
  it.each([["Mouse", "マウス 1 匹"], ["mouse_ID", "マウス 1 匹"], ["Mice", "マウス 1 匹"], ["Rat no.", "ラット 1 匹"], ["Patient", "患者 1 人"], ["Donor", "ドナー 1 人"], ["Zebrafish", "魚 1 匹"], ["マウス番号", "マウス 1 匹"], ["Genotype ratio", "1 個体"], ["Sample", "1 個体"]])("is read in %s", (heading, one) => expect(unitWords(animals("1"), heading).one).toBe(one));
  it("is read in the names where all of them say it", () => {
    expect(unitWords(animals("Mouse 1", "Mouse 2")).one).toBe("マウス 1 匹");expect(unitWords(animals("Mouse 1", "m2")).one).toBe("1 個体");expect(unitWords(animals()).one).toBe("1 個体");
    expect(unitWords({unit: "run", units: [{id: "a", label: "Mouse 1"}]}, "Mouse")).toMatchObject({one: "1 回の実験", counter: "回"});
  });
});

describe("how many there are", () => {
  const of = (cells: number[], units: Array<string | null>, unit: "run" | "animal" = "animal") => howMany(cells, units, {unit}, unitWords({unit, units: []}, "Mouse"));
  it("counts different animals in each group", () => {
    expect(of([1, 1, 2, 2], ["a", "b", "c", "d"])).toBe("各群 2 匹");expect(of([1, 1, 2, 2], ["a", "b", "c", "c"])).toBe("各群 1〜2 匹");expect(of([1, 1], ["a", "b"])).toBe("2 匹");
  });
  it("counts the same animal once", () => {
    expect(of([1, 1, 2, 2], ["a", "b", "a", "b"])).toBe("どの群も同じ 2 匹");
    expect(of([1, 1, 2, 2, 3, 3], ["a", "b", "a", "c", "b", "c"])).toBe("各群 2 匹、計 3 匹");
    expect(of([1, 1, 2, 2], ["a", "b", "a", "b"], "run")).toBe("2 回");
  });
  it("leaves out what has no group", () => expect(of([1, 2, 0], ["a", "b", "c"])).toBe("各群 1 匹"));
});
