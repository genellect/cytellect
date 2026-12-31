/** The colours of all images together. Which colour of one image is which of another is decided by the service alone, for the results and for
 * this list (one_colour.py): images can hold one stain under several IDs, and one ID can be the nuclei here and another stain there. */
import {useEffect, useMemo, useState} from "react";
import {askedTwice, unanswered} from "../unanswered";
import type {WorkspaceColour} from "./api-adapter";
import type {ReviewField} from "./review-preview";

/** The stain that the researcher looks at and compares: one for the whole analysis, whichever image is open. `field`: it was chosen on that
 * image, as the channel that shows it there; without one, `channel` is what the list of all images calls it (`channel_id`). */
export interface ChosenStain {channel: string; field?: string}

/** The colour that an image shows in this channel; undefined for one that no result can be asked for. */
export const colourIn = (colours: readonly WorkspaceColour[], field: string | undefined, channel: string) =>
  field === undefined ? undefined : colours.find(({ids}) => ids[field] === channel);
export const colourOf = (colours: readonly WorkspaceColour[], {channel, field}: ChosenStain) =>
  field === undefined ? colours.find(({channel_id}) => channel_id === channel) : colourIn(colours, field, channel);

/** The channel that shows a stain in an image; undefined where the image does not have it: then it is not another one instead. */
export function channelIn(colours: readonly WorkspaceColour[], chosen: ChosenStain | null, field: {id: string; channels: ReadonlyArray<{id: string}>} | undefined): string | undefined {
  if (!chosen || !field) return undefined;
  // (Without the list, in the public demo and before it is read, one ID is one stain.)
  const own = chosen.field === field.id || !colours.length ? chosen.channel : colourOf(colours, chosen)?.ids[field.id];
  return field.channels.some(({id}) => id === own) ? own : undefined;
}
/** What 統計 and グラフ ask for: the chosen stain. While none is chosen, `usual` (that of the nucleoli), else the first one beside the nuclei. */
export const askedColour = (colours: readonly WorkspaceColour[], chosen: ChosenStain | null, usual?: ChosenStain): WorkspaceColour | undefined =>
  chosen && colourOf(colours, chosen) || usual && colourOf(colours, usual) || colours.find(({nuclear}) => !nuclear) || colours[0];

const NONE: WorkspaceColour[] = [];
const WAIT_MS = 250;  // while images come one by one

/** `read`: false while it is not known which stain of one image is which of another; no result is asked for by itself then. */
export function useColours(get: ((workspace: string) => Promise<WorkspaceColour[]>) | undefined, workspace: string | undefined, fields: readonly ReviewField[]): {colours: WorkspaceColour[]; read: boolean} {
  const [found, setFound] = useState<{workspace: string; colours: WorkspaceColour[]} | null>(null);
  const said = useMemo(() => JSON.stringify(fields.map(({id, channels, nuclearChannelId, exclusionReason}) => [id, nuclearChannelId, !!exclusionReason, channels.map(({id, stain, label, role}) => [id, stain, label, role])])), [fields]);
  useEffect(() => {
    if (!get || !workspace || said === "[]") return;
    let gone = false;
    // Without an answer the channels of the image on the screen are offered.
    const wait = setTimeout(() => void askedTwice(() => get(workspace)).then(colours => {if (!gone) setFound({workspace, colours});},
      error => {if (!gone && !unanswered(error)) setFound({workspace, colours: []});}), WAIT_MS);
    return () => {gone = true;clearTimeout(wait);};
  }, [get, workspace, said]);
  const own = found && found.workspace === workspace ? found.colours : null;
  return {colours: own ?? NONE, read: !get || !!own};
}
