import type {Experiment} from "./experiment";

/** What n counts, in the researcher's word for it, and how many of it are written: 「マウス 1 匹」, 「各群 3 人」, 「3 回」. */
export interface UnitWords {
  /** One of them, as a point of the figure is the mean of one. */
  one: string;
  /** Behind 「どの」 and 「同じ」. */
  each: string; counter: string;
  /** Null where only 「個体」 is known. */
  noun: string | null;
}
const RUN: UnitWords = {one: "1 回の実験", each: "回", counter: "回", noun: "実験"}, ANIMAL: UnitWords = {one: "1 個体", each: "個体", counter: "個体", noun: null};
/** The words are looked for in the heading of the column, or in the names of all animals (Mouse 1). */
const KINDS: ReadonlyArray<readonly [RegExp, noun: string, counter: string]> = [
  [/(?<![a-z])(?:mouse|mice)(?![a-z])|\u30de\u30a6\u30b9/i, "マウス", "匹"], [/(?<![a-z])rats?(?![a-z])|\u30e9\u30c3\u30c8/i, "ラット", "匹"],
  [/(?<![a-z])(?:zebra)?fish(?:es)?(?![a-z])|\u9b5a|\u30d5\u30a3\u30c3\u30b7\u30e5/i, "魚", "匹"], [/(?<![a-z])(?:rabbits?)(?![a-z])|\u30a6\u30b5\u30ae/i, "ウサギ", "匹"],
  [/(?<![a-z])patients?(?![a-z])|\u60a3\u8005/i, "患者", "人"], [/(?<![a-z])donors?(?![a-z])|\u30c9\u30ca\u30fc/i, "ドナー", "人"], [/(?<![a-z])embryos?(?![a-z])|\u80da/i, "胚", "個"],
];
export function unitWords({unit, units}: Pick<Experiment, "unit" | "units">, heading = ""): UnitWords {
  if (unit !== "animal") return RUN;
  const plain = (text: string) => text.normalize("NFKC").replaceAll("_", " "), names = (units ?? []).map(({label}) => plain(label));
  const [, noun, counter] = KINDS.find(([own]) => own.test(plain(heading))) ?? KINDS.find(([own]) => names.length > 0 && names.every(name => own.test(name))) ?? [];
  return noun && counter ? {one: `${noun} 1 ${counter}`, each: noun, counter, noun} : ANIMAL;
}
/** How many there are, by the groups in which they stand: the same count, the same lines and the same p value go by the ids of the
 * animals. `cells`: the group of every image, 0 for none; `units`: its animal or run. */
export function howMany(cells: readonly number[], units: ReadonlyArray<string | null>, {unit}: Pick<Experiment, "unit">, {counter}: UnitWords): string {
  const held = new Map<number, Set<string>>();
  cells.forEach((cell, image) => {const own = units[image];if (cell > 0) {const all = held.get(cell) ?? new Set<string>();if (own) all.add(own);held.set(cell, all);}});
  const sizes = [...held.values()].map(({size}) => size), all = new Set([...held.values()].flatMap(own => [...own])).size, low = Math.min(...sizes), high = Math.max(...sizes), some = `各群 ${low === high ? low : `${low}〜${high}`} ${counter}`;
  if (sizes.length < 2) return `${all} ${counter}`;
  if (sizes.reduce((sum, own) => sum + own, 0) === all) return some;
  return low === all ? unit === "animal" ? `どの群も同じ ${all} ${counter}` : `${all} ${counter}` : `${some}、計 ${all} ${counter}`;
}
