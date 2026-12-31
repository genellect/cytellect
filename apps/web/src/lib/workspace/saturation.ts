/** What the screen says of brightness that was cut off: how many regions of an image reach the largest brightness that it can hold, and
 * where that limit lies (docs/methods.md, saturation/1.0.0). It is told and holds nothing back. */
import type {SavedResult} from "./api-adapter";
import {isPartial, limitCounts, regionCount} from "./result-regions";

/** `count` is null where a result saved by an earlier version names the stain alone; of `unknown` regions nobody can know it. */
export interface AtLimitIn {count: number | null; unknown: number; of: number}

/** 「4%」; some are never none. */
export const atLimitShare = (count: number, of: number) => count * 100 < of ? "1% 未満" : `${count < of ? Math.min(99, Math.round(count * 100 / of)) : 100}%`;

/** The regions of an image that reach the limit in a stain, among those that are not excluded; null where none is known to. */
export function atLimitIn(result: SavedResult | undefined, channel: string | undefined): AtLimitIn | null {
  if (!result || !channel) return null;
  const {summary} = result;
  if (!summary) {const own = limitCounts(result)[channel];return own?.count ? own : null;}
  if (!summary.saturated.includes(channel)) return null;
  const excluded = new Set(result.exclusions.map(item => item.region_id).filter(id => id !== null));
  return {count: summary.saturatedRegions?.[channel] ?? null, unknown: summary.unknownRegions?.[channel] ?? 0, of: Math.max(0, regionCount(result) - excluded.size)};
}

export interface LimitText {limit: string; from: string | null}
const FOUND = {values: "画素の値から", recorded_bits: "ファイルの記録", type: "ファイルの形式"};
/** The largest brightness that an image can hold in a stain, and how that was found: 「4,095」, 「画素の値から」. Null where nothing
 * says it, its brightness was not measured, or its regions are not read yet. */
export function limitText(result: SavedResult | undefined, channel: string | undefined): LimitText | null {
  const own = result && !isPartial(result) && result.protocol !== "2.0.0" ? result.channelProvenance?.find(item => item.channel?.channel_id === channel) : undefined;
  if (own?.storage_maximum === undefined) return null;
  const words = (limit: number, how: string) => ({limit: limit.toLocaleString("ja-JP"), from: how}), entered = own.channel?.acquisition_saturation_value;
  if (entered != null) return words(entered, "入力");
  const found = own.saturation ?? {limit: own.storage_maximum, found_by: "type" as const, of_added_planes: false};
  if (found.limit === null || !found.found_by) return {limit: "不明", from: null};
  // A file of 16 bits holds what a detector of fewer bits gives: its end is the limit where values reach it, and says nothing elsewhere, which
  // is not told on every image (docs/drafts/researcher-flow/plan.md, section 5).
  if (found.found_by === "type" && found.limit > 255 && !atLimitIn(result, channel)) return null;
  return words(found.limit, `${found.of_added_planes ? "Z の各面、" : ""}${FOUND[found.found_by]}`);
}

/** `stain`: which stain of a colour merge `text` speaks of. `said`: the whole, for a screen reader. */
export interface AtLimitMark {stain: string | null; text: string; said: string}
/** The mark at the corner of an image: 「核の 63% が飽和」, of a colour merge for the stain with the largest share (at least that, where some regions are unknown). Where nobody can know of some
 * regions there is no share: it would count them as free of such pixels. Null below 1% of the regions, and where a result does not say how
 * many they are: images of 8 bits are often stretched until their brightest pixels reach 255, so that nearly each of them has a nucleus or two
 * with such pixels, and a mark on every image says nothing. The number stands above the table and at the comparison all the same. */
export function atLimitMark(result: SavedResult | undefined, stains: ReadonlyArray<{id: string; name: string}>, region: string): AtLimitMark | null {
  const found = stains.flatMap(({id, name}) => {
    const at = atLimitIn(result, id);
    return at?.count && at.count * 100 >= at.of ? [{name, count: at.count, unknown: at.unknown, of: at.of, share: at.count / at.of}] : [];
  });
  if (!found.length) return null;
  const most = found.reduce((one, other) => other.share > one.share ? other : one), own = region.replace("ROI", ""), several = stains.length > 1;
  const number = (count: number, of: number) => `${count} 個（${atLimitShare(count, of)}）`;
  return {stain: several ? most.name : null, text: most.unknown ? `飽和した${own}あり` : `${own}の ${atLimitShare(most.count, most.of)} が飽和`,
    said: found.map(({name, count, unknown, of}) => `${several ? `${name}：` : ""}飽和（明るさが上限）した画素を含む${own}：${number(count, of)}${unknown ? `と不明 ${number(unknown, of)}` : ""}`).join("\n")};
}
