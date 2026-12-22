import type {ReviewField} from "@/lib/workspace/review-preview";

const NUCLEAR = "#3f86ff";
/** One colour per other stain, in channel order. */
const STAINS = ["#ff4fb3", "#4fd36a", "#ffc23d", "#3fd9e6"];

/** The nuclear stain as the image shows it: the confirmed one, else the one the card proposes (display only), so the
 * confirmation leaves the colours as they are (#326 U07). */
const shownNuclear = (field: Pick<ReviewField, "channels" | "nuclearChannelId" | "proposedNuclearId">) =>
  field.nuclearChannelId ?? field.channels.find(channel => channel.role === "nuclear")?.id ?? field.proposedNuclearId;

/**
 * The colour merge (重ねて表示) of a field's grayscale previews, display only: the nuclear stain of the adopted
 * nuclei (else the channel assigned to nuclear detection) is blue, and every other stain keeps the colour of its
 * channel position, so assigning the nuclear stain does not recolour the others.
 * A channel assigned 「使用しない」 and a preview not yet loaded are left out; measurements never use these colours.
 */
export function compositeLayers(field: Pick<ReviewField, "channels" | "previews" | "nuclearChannelId" | "proposedNuclearId">, only?: readonly string[] | null): Array<{channel: string; src: string; color: string}> {
  const nuclear = shownNuclear(field);
  const all = field.channels.map((channel, index) => ({channel, index})).filter(({channel}) => channel.role !== "unused" && field.previews[channel.id])
    .map(({channel, index}) => ({channel: channel.id, src: field.previews[channel.id], color: channel.id === nuclear ? NUCLEAR : STAINS[index % STAINS.length]}));
  // The stains chosen to merge (重ねる染色, #317 D5), each in its own colour; every stain when none of them is present.
  const chosen = only ? all.filter(layer => only.includes(layer.channel)) : all;
  return chosen.length ? chosen : all;
}

/**
 * The stains merged by default (#317 D5), display only: the nuclear stain and the stains the requested measure reads,
 * so a stain the measure does not use does not brighten the background (the merge is a screen blend). A stain's
 * intensity: that stain. A nucleolar measure with nucleoli defined on a stain (`nucleolarMarker`): that stain. A
 * measure that reads no stain (an area, a shape, nucleoli found as the dim regions of the nuclear stain): the nuclear
 * stain only. Without a requested measure: the nuclear stain and the first other stain in use (null with fewer than two).
 * Roles and measurements are not changed.
 */
export function overlayChannels(field: Pick<ReviewField, "channels" | "nuclearChannelId" | "proposedNuclearId">, request: {metric: string; region_set_id: string; channel_id: string | null} | null | undefined, nucleolarMarker?: string | null): string[] | null {
  const nuclear = shownNuclear(field);
  // Without a requested measure (#326 U07): the nuclear stain and one other stain, the first in channel order that is not
  // set aside, not every stain (three or more stains brightened the background); 重ねる染色 adds the others.
  if (!request) {
    const other = field.channels.find(channel => channel.id !== nuclear && channel.role !== "unused")?.id;
    const ids = [nuclear, other].filter((id): id is string => !!id);
    return ids.length > 1 ? ids : null;
  }
  const nucleolar = request.region_set_id === "nucleoli" || request.region_set_id === "nucleoplasm";
  const read = request.channel_id ?? (nucleolar && nucleolarMarker ? nucleolarMarker : null);
  const ids = [nuclear, read].filter((id, index, all): id is string => !!id && all.indexOf(id) === index && field.channels.some(channel => channel.id === id));
  return ids.length ? ids : null;
}
