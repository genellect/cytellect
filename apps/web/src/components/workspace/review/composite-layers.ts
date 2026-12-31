import {nuclearStain} from "@/lib/workspace/automatic-setup";
import {throughTheSample, type ReviewField} from "@/lib/workspace/review-preview";

const NUCLEAR = "#3f86ff";
/** One colour per other stain, in channel order. */
const STAINS = ["#ff4fb3", "#4fd36a", "#ffc23d", "#3fd9e6"];
/** The red, green and blue of a picture (their ids, open_images.py) are drawn as they are called, whatever they show. */
const OWN: Record<string, string> = {red: "#ff5a4d", green: "#4fd36a", blue: NUCLEAR};
/** So many stains are merged at once: both the screen and two images side by side carry no more. */
const MOST = 4;

/** The nuclear stain as the image shows it. */
const shownNuclear = (field: Pick<ReviewField, "channels" | "nuclearChannelId">) =>
  field.nuclearChannelId ?? field.channels.find(channel => channel.role === "nuclear")?.id;

/**
 * The colour merge (重ねて表示) of a field's grayscale previews, display only: the nuclear stain of the adopted
 * nuclei (else the channel assigned to nuclear detection) is blue, and every other stain keeps the colour of its
 * channel position, so assigning the nuclear stain does not recolour the others. Red, green and blue keep their own colours; only
 * where another stain is the blue one, blue has that of its position.
 * Light through the sample (bright field, DIC) is bright nearly everywhere and would cover the stains: it is left out beside
 * them, and grey where it is alone.
 * A channel assigned 「使用しない」 and one whose preview could not be read are left out; measurements never use these colours.
 */
type Shown = Pick<ReviewField, "channels" | "previews" | "nuclearChannelId" | "read" | "missing">;
export function compositeStains(field: Shown, only?: readonly string[] | null): Array<{channel: string; color: string}> {
  const nuclear = shownNuclear(field), light = throughTheSample(field), stains = field.channels.some(({id}) => !light.has(id));
  const nuclearBlue = !!nuclear && !OWN[nuclear], others = STAINS.filter(color => !field.channels.some(({id}) => OWN[id] === color));
  const colourOf = (id: string, index: number) => OWN[id] && !(id === "blue" && nuclearBlue) ? OWN[id] : id === nuclear ? NUCLEAR : light.has(id) ? "#ffffff" : others[index % others.length];
  const all = field.channels.map((channel, index) => ({channel, index})).filter(({channel}) => channel.role !== "unused" && (field.previews[channel.id] || !field.missing?.includes(channel.id)) && !(stains && light.has(channel.id)))
    .map(({channel, index}) => ({channel: channel.id, color: colourOf(channel.id, index)}));
  // The stains chosen to merge (重ねる染色, #317 D5), each in its own colour; every stain when none of them is present.
  const chosen = only ? all.filter(layer => only.includes(layer.channel)) : all;
  return chosen.length ? chosen : all;
}
/** The same with the previews that are there. */
export const compositeLayers = (field: Shown, only?: readonly string[] | null) => compositeStains(field, only).flatMap(layer => field.previews[layer.channel] ? [{...layer, src: field.previews[layer.channel]}] : []);
/** Whether every one of them is there: a merge without one of its stains would look as if that stain were dark. */
export const compositeReady = (field: Shown, only?: readonly string[] | null) => compositeStains(field, only).every(({channel}) => !!field.previews[channel]);

/**
 * The stains merged by default (#317 D5), display only: the nuclear stain and the stains the requested measure reads,
 * so a stain the measure does not use does not brighten the background (the merge is a screen blend). A stain's
 * intensity: that stain. A nucleolar measure with nucleoli defined on a stain (`nucleolarMarker`): that stain. A
 * measure that reads no stain (an area, a shape, nucleoli found as the dim regions of the nuclear stain): the nuclear
 * stain only. Without a requested measure: the nuclear stain and the first other stain in use (null with fewer than two); where no
 * name says that the nuclear stain is one, all stains, also once its outlines are used: it can be a wrong guess, and the nuclei are
 * then seen in another colour.
 * Roles and measurements are not changed.
 */
export function overlayChannels(field: Pick<ReviewField, "channels" | "nuclearChannelId" | "read">, request: {metric: string; region_set_id: string; channel_id: string | null} | null | undefined, nucleolarMarker?: string | null): string[] | null {
  const nuclear = shownNuclear(field);
  // Without a requested measure (#326 U07): the nuclear stain and one other stain, the first in channel order that is not
  // set aside, not every stain (three or more stains brightened the background); 重ねる染色 adds the others.
  if (!request) {
    const light = throughTheSample(field), other = field.channels.find(channel => channel.id !== nuclear && channel.role !== "unused" && !light.has(channel.id))?.id;
    const known = field.channels.some(channel => channel.id === nuclear && nuclearStain(channel));
    if (nuclear && !known) return [nuclear, ...field.channels.filter(({id, role}) => id !== nuclear && role !== "unused" && !light.has(id)).map(({id}) => id)].slice(0, MOST);
    const ids = [nuclear, other].filter((id): id is string => !!id);
    return ids.length > 1 ? ids : null;
  }
  const nucleolar = request.region_set_id === "nucleoli" || request.region_set_id === "nucleoplasm";
  const read = request.channel_id ?? (nucleolar && nucleolarMarker ? nucleolarMarker : null);
  const ids = [nuclear, read].filter((id, index, all): id is string => !!id && all.indexOf(id) === index && field.channels.some(channel => channel.id === id));
  return ids.length ? ids : null;
}
