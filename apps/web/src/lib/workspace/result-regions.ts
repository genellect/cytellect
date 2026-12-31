/** The regions of a saved result, as far as they are read. A field's values and outlines are read when it comes on the
 * screen; of every other field the workspace holds the API's summary (`partial`): how many regions, which channels, which
 * of them with saturated pixels. The list, the counts and the comparison of a thousand fields ask no more than that. */
import type {components} from "../generated";
import type {Recipe, SavedResult} from "./api-adapter";

export interface ResultSummary {regions: number; channels: string[]; /** With a saturated pixel in a region that is not excluded. */ saturated: string[];
  /** How many regions those are, by channel; absent in a result saved by an earlier version. */ saturatedRegions?: Record<string, number>;
  /** And of how many nobody can know it. */ unknownRegions?: Record<string, number>}
/** A result as `adopted-results` and the steps of a followed run give it. */
export type FieldResult = Omit<components["schemas"]["FieldResult"], "recipe"> & {recipe: Recipe};
type Measured = Partial<Pick<SavedResult, "rows" | "summary">> & {exclusions?: ReadonlyArray<{region_id: number | null}>};

/** The outlined regions of a result, excluded ones included. */
export const regionCount = (result: Pick<SavedResult, "masks" | "summary">) => result.summary?.regions ?? new Set(result.masks.regions.map(region => region.id)).size;
/** The channels a result was measured in. */
export const measuredChannels = (result: Measured) => result.summary?.channels ?? [...new Set((result.rows ?? []).map(row => row.channel_id))];
/** Whether a channel has saturated or storage-limit pixels in a region that is not excluded. */
export function isSaturated(result: Measured, channel: string): boolean {
  if (result.summary) return result.summary.saturated.includes(channel);
  return !!limitCounts(result)[channel]?.count;
}
export interface LimitCounts {/** Regions with such a pixel. */ count: number; /** Those of which nobody can know it. */ unknown: number; of: number}
const counted = new WeakMap<object, Record<string, LimitCounts>>();
/** Of the regions that are not excluded, by channel. Kept with the result, which never changes: the list asks at every drawing. */
export function limitCounts(result: Measured): Record<string, LimitCounts> {
  const known = counted.get(result);
  if (known) return known;
  const excluded = new Set((result.exclusions ?? []).map(item => item.region_id)), counts: Record<string, LimitCounts> = {};
  for (const row of result.rows ?? []) if (!excluded.has(row.region_id)) {
    const own = counts[row.channel_id] ??= {count: 0, unknown: 0, of: 0};
    own.of++;
    if ((row.storage_limit_fraction ?? 0) > 0 || (row.acquisition_saturation_fraction ?? 0) > 0) own.count++;
    else if (row.storage_limit_fraction == null && row.acquisition_saturation_fraction == null) own.unknown++;
  }
  counted.set(result, counts);
  return counts;
}
/** Whether only the summary of a result is read. */
export const isPartial = (result: Pick<SavedResult, "summary"> | undefined) => !!result?.summary;

/** The API's summary of a result as the workspace holds it until the field comes on the screen. */
export function summarised(value: FieldResult): SavedResult {
  return {regionSet: value.recipe.region_set_id || "nuclei", revision: value.revision_id, field: value.field_id, rows: [],
    masks: {regions: [], metadata: {mask_revision_id: value.mask_revision_id ?? ""}}, exclusions: value.exclusions as SavedResult["exclusions"],
    protocol: value.protocol_version, channelProvenance: value.channel_provenance as SavedResult["channelProvenance"],
    measurement: value.measurement as SavedResult["measurement"], backgrounds: value.backgrounds as SavedResult["backgrounds"],
    confirmedChannelIds: value.confirmed_channel_ids, summary: {regions: value.regions, channels: value.channels, saturated: value.saturated, saturatedRegions: value.saturated_regions, unknownRegions: value.saturation_unknown_regions}};
}
/** A result whose field left the screen long ago: its values and outlines are given back. */
export function withoutRegions(result: SavedResult): SavedResult {
  if (result.summary) return result;
  const channels = measuredChannels(result), counts = limitCounts(result), of = (what: "count" | "unknown") => Object.fromEntries(Object.entries(counts).flatMap(([id, own]) => own[what] ? [[id, own[what]]] : []));
  return {...result, rows: [], masks: {...result.masks, regions: []}, summary: {regions: regionCount(result), channels, saturated: channels.filter(id => counts[id]?.count), saturatedRegions: of("count"), unknownRegions: of("unknown")}};
}
