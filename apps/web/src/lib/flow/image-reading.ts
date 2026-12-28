import type {components} from "../generated";
import type {ReviewField} from "../workspace/review-preview";

/** How an image was read from its files (docs/drafts/open-any-image/plan.md §2.3), and how it can be read instead. */
export type HowRead = components["schemas"]["FieldReading"];
export type ReadingChoice = components["schemas"]["ReadingChoice"];

/** What of the reading changes the brightness, for the axis of the figure: the words of the images when all say the same,
 * the span of their planes along Z, or that they were read in different ways. */
export function axisNote(fields: ReadonlyArray<Pick<ReviewField, "read">>): string | null {
  const notes = new Set(fields.map(({read}) => read?.note ?? null));
  if (notes.size < 2) return notes.values().next().value ?? null;
  const planes = fields.map(({read}) => {const heights = read?.how.heights;return heights?.mode === "projection" && !read?.how.times ? heights.last - heights.first + 1 : null;});
  return planes.every(count => count !== null) ? `Z ${Math.min(...planes)}〜${Math.max(...planes)} 枚の合計` : "画像によって、読み方が違う";
}

/** What stands below the image of how it was read. That the pixels decided which files are one image (`how`, WT_c1 and WT_c2) is
 * left to the list that opens: it is right nearly always, and there one looks for it. */
export function readingBelow({lines, how}: {lines: readonly string[]; how: Pick<HowRead, "how">}): {first: string; more: number} {
  const shown = how.how ? lines.filter(line => !line.includes(BY_THE_PIXELS)) : lines;
  return {first: shown[0] ?? "", more: shown.length ? lines.length - 1 : 0};
}
/** As the service words it (reading_lines in import_words.py). */
export const BY_THE_PIXELS = "画素を比べて";

/** The choice that gives the present reading, so that changing one thing leaves the others. */
export function choiceOf(how: HowRead): ReadingChoice {
  const {heights, times} = how;
  return {
    heights: !heights || heights.mode === "middle" ? null : heights.mode === "plane" ? {mode: "plane", first: heights.first, last: null}
      : heights.first === 0 && heights.last === heights.count - 1 ? null : {mode: "projection", first: heights.first, last: heights.last},
    time: times?.used || null,
    axis: how.axis === "chosen" ? heights ? "heights" : times ? "times" : "colours" : null,
    exported: how.exported === "largest" ? "largest" : null,
  };
}

export interface ReadingOption {key: string; label: string; chosen: boolean; choice: ReadingChoice}
/** What can be changed about the reading of an image, in the words of the screen. ``plane`` and ``time``: how many there
 * are to choose from by their number. */
export function readingOptions(how: HowRead): {options: ReadingOption[]; plane: number | null; time: number | null} {
  const now = choiceOf(how), {heights, times} = how, options: ReadingOption[] = [];
  const add = (key: string, label: string, chosen: boolean, change: Partial<ReadingChoice>) => options.push({key, label, chosen, choice: {...now, ...change}});
  if (heights && heights.mode !== "middle") {
    add("all", `Z の ${heights.count} 枚を合わせる`, !now.heights, {heights: null});
    const middle = Math.floor((heights.count - 1) / 2);
    add("middle", `真ん中の ${middle + 1} 枚目だけを使う`, now.heights?.mode === "plane" && now.heights.first === middle, {heights: {mode: "plane", first: middle, last: null}});
  }
  // Nobody wrote down what differs between the planes of the file.
  if (how.axis !== "recorded") {
    const kept = {...now, heights: null, time: null};
    options.push({key: "colours", label: "色の違いとして読む", chosen: how.axis === "chosen" ? now.axis === "colours" : !heights, choice: {...kept, axis: "colours"}},
      {key: "heights", label: "高さ（Z）の違いとして読む", chosen: now.axis === "heights", choice: {...kept, axis: "heights"}},
      {key: "times", label: "時刻の違いとして読む", chosen: now.axis === "times", choice: {...kept, axis: "times"}});
  }
  if (how.exported === "three" || how.exported === "largest") {
    add("three", "赤、緑、青を、3 つの色として読む", how.exported === "three", {exported: "three"});
    add("largest", "1 つの色として読む", how.exported === "largest", {exported: "largest"});
  }
  return {options, plane: heights ? heights.count : null, time: times ? times.count : null};
}
/** One plane or one moment by its number, counted from 1. */
export const planeChoice = (how: HowRead, number: number): ReadingChoice => ({...choiceOf(how), heights: {mode: "plane", first: number - 1, last: null}});
export const timeChoice = (how: HowRead, number: number): ReadingChoice => ({...choiceOf(how), time: number - 1});
