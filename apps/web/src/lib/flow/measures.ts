import type {components} from "../generated";
import type {ReviewField} from "../workspace/review-preview";

/** What can be asked of the nuclei of these images, in the words of the figure's title (docs/drafts/researcher-flow/plan.md §3). */
export type Selection = components["schemas"]["LiveMeasure"]["selection"];
/** Where a stain is measured. Most antibodies stain something else than the nucleus, so the title always says it. A place around the
 * nuclei gets its words here, its measures in `measuresOf`, and stands in the same titles. */
export type Place = "nucleus";
const PLACES: Record<Place, {inside: string; counted: string}> = {nucleus: {inside: "核の中の", counted: "核"}};
/** `place`: null for what is asked of the nuclei themselves, their size and number. */
export interface Measure {key: string; title: string; place: Place | null; selection: Selection}
export interface Stain {id: string; label: string}

/** The stains of the images in the order of their files; the same channel of several images is one. ``names``: what the
 * researcher calls them. */
export function stainsOf(fields: readonly Pick<ReviewField, "channels" | "nuclearChannelId">[], names: Readonly<Record<string, string>> = {}): {nuclear: Stain | null; others: Stain[]} {
  const stains = new Map<string, Stain>();
  let nuclear: string | undefined;
  for (const field of fields) {
    nuclear ??= field.nuclearChannelId ?? field.channels.find(({role}) => role === "nuclear")?.id;
    for (const {id, label, stain, role} of field.channels) if (role !== "unused" && !stains.has(id)) stains.set(id, {id, label: names[id] || stain || label || id});
  }
  return {nuclear: (nuclear && stains.get(nuclear)) || null, others: [...stains.values()].filter(({id}) => id !== nuclear)};
}

/** For every set of channels that holds this one, an image of it: the role of a channel is saved for all images of the set. */
export function nuclearIn(fields: readonly Pick<ReviewField, "id" | "channels">[], channel: string): Array<{fieldId: string; channel: string}> {
  const sets = new Map<string, string>();
  for (const {id, channels} of fields) if (channels.some(own => own.id === channel)) {const key = channels.map(own => own.id).sort().join("\n");if (!sets.has(key)) sets.set(key, id);}
  return [...sets.values()].map(fieldId => ({fieldId, channel}));
}

/** Stains of the nucleus of which one asks how many nuclei have them: cells that divide, that were active, or of one kind. */
const COUNTED = /(^|[^a-z0-9])(ki-?67|mib-?1|edu|brdu|ph3|phh3|p-?histone ?h3|phospho-?histone ?h3|mcm2|pcna|c-?fos|fos|arc|egr1|p-?rb|p21|p27|p16|tunel|neun|sox2|sox9|sox10|pax6|pax7|tbr1|tbr2|ctip2|satb2|olig2|oct-?4|nanog|foxp3|gfp-?nls)([^a-z0-9]|$)/i;
export const isCounted = (stain: string) => COUNTED.test(stain);

/** The channel whose positive nuclei a measure counts, or null. */
export const positiveChannel = (selection: Selection): string | null => "positivity" in selection && selection.positivity?.gate_protocol === "positive-nuclei/1.0.0" ? selection.positivity.channel_id : null;

/** The measures of the figure and of the small figures beside it, the one to begin with first: what a name tells is asked of
 * a stain, else its brightness. ``sized``: the images say how large a pixel is. ``shifts``: how far the researcher moved the
 * limit of the positive nuclei. */
export function measuresOf({nuclear, others}: {nuclear: Stain | null; others: readonly Stain[]}, {sized, shifts = {}}: {sized: boolean; shifts?: Readonly<Record<string, number>>}): Measure[] {
  const region = (metric: string, channel: string | null) => ({source: "region", region_set_id: "nuclei", channel_id: channel, metric}) as Selection;
  const place: Place = "nucleus", {inside, counted} = PLACES[place];
  const brightness = ({id, label}: Stain): Measure => ({key: `brightness ${id}`, title: `${inside} ${label} の明るさ`, place, selection: region("mean", id)});
  const positive = ({id, label}: Stain): Measure => ({key: `positive ${id}`, title: `${label} 陽性の${counted}の割合`, place, selection: {source: "field-summary", version: "1.0.0", region_set_id: "nuclei", metric: "positive_fraction",
    positivity: {gate_protocol: "positive-nuclei/1.0.0", channel_id: id, shift: shifts[id] ?? 0}} as Selection});
  const stains = others.flatMap(stain => isCounted(stain.label) ? [positive(stain), brightness(stain)] : [brightness(stain), positive(stain)]);
  const first = others.findIndex(({label}) => isCounted(label));
  return [...first > 0 ? [stains[2 * first]] : [], ...stains.filter((_, index) => first <= 0 || index !== 2 * first),
    {key: "size", title: "核の大きさ", place: null, selection: region(sized ? "area_um2" : "area_px", null)},
    {key: "count", title: "核の数（1 枚あたり）", place: null, selection: {source: "field-summary", version: "1.0.0", region_set_id: "nuclei", metric: "nucleus_count"} as Selection},
    ...nuclear ? [brightness(nuclear)] : []];
}
