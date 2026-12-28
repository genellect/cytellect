import type {components} from "../generated";
import type {WorkspaceColour} from "../workspace/api-adapter";
import type {ReviewField} from "../workspace/review-preview";

/** What can be asked of the nuclei of these images, in the words of the figure's title (docs/drafts/researcher-flow/plan.md §3). */
export type Selection = components["schemas"]["LiveMeasure"]["selection"];
/** Where a stain is measured. Most antibodies stain something else than the nucleus, so the title always says it. A place around the
 * nuclei gets its words here, its measures in `measuresOf`, and stands in the same titles. */
export type Place = "nucleus";
const PLACES: Record<Place, {inside: string; counted: string}> = {nucleus: {inside: "核の中の", counted: "核"}};
/** `place`: null for what is asked of the nuclei themselves, their size and number. */
export interface Measure {key: string; title: string; place: Place | null; selection: Selection}
/** One stain of all images. ``ids``: what its channel is called in every image that has it. */
export interface Stain {id: string; label: string; ids: Readonly<Record<string, string>>}
type Shown = Pick<ReviewField, "id" | "channels" | "nuclearChannelId">;
const nuclearOf = ({channels, nuclearChannelId}: Shown) => nuclearChannelId ?? channels.find(({role}) => role === "nuclear")?.id;

/** The stains of the images. Which colour of one image is which of another is decided by the service alone (``colours``, one_colour.py): the same
 * for the figure and for this list. An image that it was not asked about yet has its channels where others have the same ones. ``names``: what
 * the researcher calls them. */
export function stainsOf(colours: readonly WorkspaceColour[], fields: readonly Shown[], names: Readonly<Record<string, string>> = {}): {nuclear: Stain | null; others: Stain[]} {
  const channels = new Map(fields.flatMap(({id, channels}) => channels.map(channel => [`${id}\n${channel.id}`, channel] as const)));
  const stains = colours.map(({channel_id: id, label, stain, nuclear, ids}) => ({id, nuclear, label: names[id] || stain || label || id, ids: Object.fromEntries(Object.entries(ids).filter(([field, channel]) => channels.has(`${field}\n${channel}`)))}));
  const known = new Set(stains.flatMap(({ids}) => Object.entries(ids).map(([field, channel]) => `${field}\n${channel}`))), first = fields.map(nuclearOf).find(Boolean);
  for (const field of fields) for (const {id, label, stain} of field.channels) if (!known.has(`${field.id}\n${id}`)) {
    const nuclear = id === (nuclearOf(field) ?? first), there = stains.find(own => !own.ids[field.id] && (own.nuclear ? nuclear : !nuclear && own.id === id));
    if (there) there.ids[field.id] = id;
    else stains.push({id, nuclear: nuclear && !stains.some(own => own.nuclear), label: names[id] || stain || label || id, ids: {[field.id]: id}});
  }
  // What is used in no image is not asked for.
  const used = stains.filter(({ids}) => Object.entries(ids).some(([field, channel]) => channels.get(`${field}\n${channel}`)!.role !== "unused")), nuclear = used.find(own => own.nuclear);
  const plain = ({id, label, ids}: Stain): Stain => ({id, label, ids});
  return {nuclear: nuclear ? plain(nuclear) : null, others: used.filter(own => own !== nuclear).map(plain)};
}

/** The channel that shows this stain in every image that has it: its role is saved for each of them. */
export const nuclearIn = (fields: readonly Pick<ReviewField, "id">[], {ids}: Pick<Stain, "ids">): Array<{fieldId: string; channel: string}> =>
  fields.flatMap(({id}) => ids[id] ? [{fieldId: id, channel: ids[id]}] : []);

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
