/** What the names already say about newly added images (genellect/cytellect#337, which replaced the confirmation card of
 * #317): the nuclear stain, the runs and groups and the control group. What a name settles is saved at once, with its
 * source beside it and a way to change it. Nothing is asked before an image is shown; only what gives nothing to guess from
 * is chosen by the researcher, and only the detection waits for it.
 *  - The nuclear stain is taken from a recorded stain name known as a nuclear stain (DAPI, Hoechst, DRAQ: the
 *    import grouping's table, `stainOf`), else from the pixels, and an only colour is it. Channel numbers, colours and
 *    order never decide one (U02).
 *  - Runs and groups come from the names of folders and files (`suggestAssignments`, `applySuggestions`). They arrange the images and
 *    the descriptions; they never say that runs are independent (E-05).
 *  - The control group is taken only from a name that means one (Untreated, DMSO, WT, Control). Otherwise no group is
 *    called the control and the groups are shown in their order. */
import {applySuggestions, admitted, planSuggestions, suggestAssignments, suggestedGroups, type FieldPaths, type Suggestion} from "./assignment-suggestions";
import type {ChannelAssignment, Decided} from "./api-adapter";
import {controlGroup} from "./channel-words";
import {emptyDesign, newId, type ExperimentDesign, type FieldPlace} from "./experiment-design";
import {isAntibody, isNuclei, wordKind} from "./channel-words";
import {standsBehind} from "./channel-assignments";
import {stainOf} from "./grouping";
import {throughTheSample, type ReviewField} from "./review-preview";

export interface SetupChannel {id: string; label: string; stain: string | null; role: "nuclear" | "measure" | "unused" | null; stainSource?: string;
  /** By what the service knows that it is the colour of this ID (colour_identity.py). A place or a number among the colours is no evidence. */
  matched?: "new" | "name" | "nuclear" | "shade" | "wavelength" | "number" | "position"}
export interface SetupField {id: string; label: string; channels: SetupChannel[]; paths: string[];
  /** The channel of adopted nuclei saved before channel assignments existed (counts as a recorded nuclear stain). */
  nuclearChannelId?: string; excluded?: boolean; reference?: boolean;
  /** How it was taken: images with another value may hold their colours in another order. `frame`: more of it, where the file says little. */
  taken?: string; frame?: string;
  /** What the name of its file says of its colours (`patternOf`). A picture of nuclei and one of an antibody hold one unnamed colour each,
   * and as pictures of red, green and blue the same three: no answer for the one is true of the other. */
  pattern?: string;
  /** Of an image of one colour: the words of its name. */
  words?: string[];
  /** The channel that shows the nuclei by its pixels, where no name says it (nuclear_colour.py). */
  nuclei?: string;
  /** The one that is most like nuclei, where they do not tell. */
  likely?: string;
  /** Its channels in light through the sample: pictures to look at, and no stain. */
  through?: readonly string[];
  /** A colour picture on a bright ground (a photograph, DAB, H&E): none of its colours shows nuclei as light. */
  bright?: boolean;
  /** Just registered in this session: placed by its folder also in a design that exists already. */
  added?: boolean;
  /** It has saved results: a guess would change under which stains they were made. */
  measured?: boolean;
  /** These could not be read now, so that nobody knows here what they were made with: without roles of its own nothing is said of it. */
  unread?: boolean;
  /** Its roles were not chosen by a person: by the names in its own file, or by what its pixels and the other images say. */
  decided?: Decided;
  /** What is saved of the latter, as long as it is not measured. It is no evidence: `channels` are then those of the file, and it is
   * decided anew with every image that comes, so that neither the order nor the number of additions matters. */
  standing?: readonly ChannelAssignment[];
  /** Where it has roles: its channels as its own file has them. A person may have called them otherwise. */
  file?: readonly SetupChannel[]}

/** `channels` and what is saved of them, for the choice of the nuclear colour. */
export function rolesSaved({channels, decided, fileChannels}: Pick<ReviewField, "channels" | "decided" | "fileChannels">, measured: boolean): Pick<SetupField, "channels" | "decided" | "standing" | "file"> {
  if (decided !== "image" || measured || !fileChannels) return {channels, ...(decided ? {decided} : {}), ...(fileChannels ? {file: fileChannels} : {})};
  return {channels: fileChannels, decided, standing: channels.map(({id, stain, role}) => ({channel_id: id, stain, role: role ?? "measure"}))};
}

/** Where a recorded stain name came from, as the screen names it. */
const SOURCES: Record<string, string> = {ome_metadata: "OME の名前", filename: "ファイル名", user_entered: "入力", assignment: "染色対応"};

/** The nuclear stain of images whose channels are the same and called the same, and that have no roles yet. */
export interface NuclearItem {
  /** One of them: the screen asks with it. */
  fieldId: string;
  /** All of them: the answer is saved for these, and for no other image. */
  fieldIds: string[];
  fields: number;
  /** What is saved with the answer: the name of a colour in its own file, else the one that images before it were given. */
  channels: Array<{id: string; label: string; stain: string | null; unused: boolean}>;
  /** The proposed channel, or "" when nothing proposes one. */
  proposed: string;
  /** Why it is proposed: the recorded stain's source (「OME の名前」), or "" without a proposal. */
  basis: string;
  /** How it was found: what stands behind it is that of the images that it was taken from, and never more. */
  decided: Decided;
}

export interface GroupingItem {
  suggestions: Suggestion[];
  groups: string[];
  runs: number;
  fields: number;
  /** The suggested group names to choose the control from; null when the design already settles it. */
  controlChoice: string[] | null;
}

/** How an image was taken, as far as its file says it: its form (the kind of file and the colours in it) and its pixels. */
export function takenAs({read, pixelSizeUm, width, height, channels, paths}: Pick<ReviewField, "read" | "pixelSizeUm" | "width" | "height"> & Partial<Pick<ReviewField, "channels" | "paths">>): Pick<SetupField, "taken" | "frame" | "nuclei" | "likely" | "through" | "bright" | "pattern"> {
  const pixels = pixelSizeUm ? [pixelSizeUm.x, pixelSizeUm.y].map(size => Number(size.toPrecision(3))) : null;
  const through = read ? [...throughTheSample({read})] : [];
  return {taken: JSON.stringify([read?.how.form ?? null, pixels]), ...(pixels ? {} : {frame: `${width}×${height}`}), ...(read?.how.nuclei ? {nuclei: read.how.nuclei} : {}), ...(read?.how.nuclei_likely ? {likely: read.how.nuclei_likely} : {}), ...(through.length ? {through} : {}), ...(read?.how.bright_ground ? {bright: true} : {}),
    ...(paths?.length ? {pattern: patternOf(paths), ...(channels?.length === 1 ? {words: wordsIn(paths[0])} : {})} : {})};
}

const wordsIn = (path: string) => path.split(/[\\/]/).at(-1)!.replace(/(?:\.[a-z][a-z\d]{1,4}){1,2}$/i, "").normalize("NFKC")
  .replace(/(\d)(?=\p{L}{2})|(\p{Ll})(?=\p{Lu}{2})/gu, "$& ").split(/[^\p{L}\p{N}]+/u).filter(Boolean);
const saysColour = (word: string) => /^(?:c|ch|w|channel)0*\d+$/i.test(word) || !!wordKind(word) || !!stainOf(word) || isNuclei(word) || isAntibody(word);
const saysNuclei = (pattern: string) => pattern.split(/[ |]+/).some(word => isNuclei(word) || stainOf(word)?.role === "nuclear");
/** The words of the names of an image's files that say its colour (c1, DAPI, 核); "" when none does. */
export const patternOf = (paths: readonly string[]): string => [...new Set(paths.map(path => wordsIn(path).filter(saysColour).map(word => word.replace(/(?<=\D)0+(?=\d)/, "")).join(" ").toLowerCase()))].sort().join(" | ");
/** An image of a field has this many colours in files of their own at most, as far as names that nobody knows can tell. */
const COLOURS = 4;
/** What the names of these images say of their colours. Where one says nothing, and the images come in sets whose names differ in one
 * word alone (1_Ki67, 1_X, 2_Ki67, 2_X), that word may be the colour: it is what parts them, too. */
function patterns(fields: readonly SetupField[]): Map<string, string> {
  const own = new Map(fields.map(field => [field.id, field.pattern ?? ""])), sets = new Map<string, Map<string, string[]>>();
  for (const {id, pattern, words} of fields) if (!pattern) words?.forEach((word, at) => {
    if (/^\d+$/.test(word)) return;
    const rest = JSON.stringify([at, words.with(at, "")]), set = sets.get(rest) ?? new Map<string, string[]>(), key = word.toLowerCase();
    set.set(key, [...set.get(key) ?? [], id]);sets.set(rest, set);
  });
  const alike = new Map<string, Array<Map<string, string[]>>>();
  for (const set of sets.values()) if (set.size > 1 && set.size <= COLOURS) {const names = [...set.keys()].sort().join("\u0000");alike.set(names, [...alike.get(names) ?? [], set]);}
  for (const same of alike.values()) if (same.length > 1) for (const set of same) for (const [word, ids] of set) for (const id of ids) own.set(id, word);
  return own;
}

const channelLabel = (channel: SetupChannel) => channel.stain || channel.label || channel.id;
const configuration = (field: SetupField) => field.channels.map(channel => channel.id).sort().join("\u0000");
/** Whether a name says that a channel shows the nuclei: a stain known for it (spaces, hyphens and underscores are ignored), or a file
 * that is called so (nuclei, 核). */
export function nuclearStain(channel: SetupChannel): boolean {
  if (!channel.stain && calledSo(channel)) return isNuclei(channel.label);
  if (!channel.stain || channel.stainSource === "unresolved") return false;
  return stainOf(channel.stain.replace(/[\s_-]/g, ""))?.role === "nuclear";
}

/** Whether a channel without a stain has a name in its file (EdU, 抗体) and no number alone (c1, CH2). */
const calledSo = ({id, label, stainSource}: SetupChannel) => (stainSource === "filename" || label !== id && stainSource !== "unresolved") && !/^(?:c|chs?|cam|channel|track)?[\s_-]*\d+$/i.test(label) && !/^(?:red|green|blue|gr[ae]y|透過光)$/i.test(label);
const nameOf = (channel: SetupChannel | undefined) => channel && channel.stainSource !== "unresolved" ? channel.stain || (calledSo(channel) ? channel.label : null) : null;
const folded = (name: string) => name.normalize("NFKC").replace(/[\s_-]/g, "").toLowerCase();
const settled = (field: SetupField) => standsBehind(field) !== null;
const nuclearOf = (field: SetupField | undefined) => field?.nuclearChannelId ?? field?.channels.find(channel => channel.role === "nuclear")?.id;

const table = (name: string) => stainOf(name.replace(/[\s_-]/g, ""))?.stain;
/** Two ways to write one stain: DAPI and dapi, or what the service has found to be one (Hoechst 33342 and Hoechst). */
const sameStain = (channel: SetupChannel, other: SetupChannel | undefined) => !!nameOf(channel) && !!nameOf(other) && (channel.matched === "name" || sameWord(channel, other));
const sameWord = (channel: SetupChannel, other: SetupChannel | undefined) => {
  const own = nameOf(channel), name = nameOf(other);
  return !!own && !!name && (folded(own) === folded(name) || !!table(own) && table(own) === table(name));
};
/** The one that more than half of them say; undefined when they do not agree. */
function mostly<T>(all: readonly T[]): T | undefined {
  const counts = new Map<T, number>();for (const value of all) counts.set(value, (counts.get(value) ?? 0) + 1);
  return [...counts].find(([, count]) => count * 2 > all.length)?.[0];
}

/** The images that have no stain roles yet, each kind with the channel that shows its nuclei. It is decided for each image: the names in its
 * own file come first; what was chosen for images before it, with the same channels, is taken only for a colour that has no name, and only
 * where more than its number says that it is the same: its wavelength, or an image that was taken in the same way. Where neither
 * says it, the pixels may. Where all of them leave it open, the best guess is taken (`guessed`), and changed beside the image if it
 * is wrong. Only what gives nothing to guess from is left to the researcher. An image whose colour was guessed is no evidence for
 * the next one, and is decided anew with it (`standing`). A role that was taken from an image before it stands from then on, like one that a
 * person chose: only a person changes it.
 * Every image keeps the names of its own file: DAPI, dapi and Hoechst are compared by what they show. */
export function nuclearItems(fields: readonly SetupField[]): NuclearItem[] {
  // What stands already was said of the colours, also where the image itself is left out of the comparison or is only looked at.
  const spoken = fields.filter(field => !field.bright && lit(field).length && settled(field) && standsBehind(field) !== "guess");
  const usable = fields.filter(field => !field.excluded && !field.reference && !field.bright && !(field.unread && !settled(field)) && lit(field).length);
  const ready = new Map<string, SetupField[]>(), kinds = new Map<string, {item: NuclearItem; images: SetupField[]}>(), known = new Map<string, NuclearItem | null>();
  const said = patterns([...new Set([...usable, ...spoken])]), patternOfField = (field: SetupField) => said.get(field.id) ?? "";
  for (const field of spoken) {const own = configuration(field);ready.set(own, [...ready.get(own) ?? [], field]);}
  for (const field of usable) if (!settled(field)) {
    const like = JSON.stringify([field.taken, field.frame, patternOfField(field), field.channels.map(channel => [channel.id, nameOf(channel), channel.matched]).sort()]);
    if (!known.has(like)) known.set(like, nuclearItem(field, (ready.get(configuration(field)) ?? []).filter(before => nameOf(field.channels[0]) || patternOfField(before) === patternOfField(field))));
    const item = known.get(like);if (!item) continue;
    const kind = JSON.stringify([field.taken, field.channels.some(nameOf) ? "" : patternOfField(field), item.channels, item.proposed, item.basis, item.decided, !item.proposed && !!field.measured]), found = kinds.get(kind);
    if (found) found.images.push(field); else kinds.set(kind, {item, images: [field]});
  }
  // Pictures of one colour whose names tell several (WT_c1 and WT_c2, 1_Ki67 and 1_DAPI) are the colours of images that stayed apart: none is the only one.
  const words = usable.flatMap(field => lit(field).length === 1 ? [field.pattern ?? ""] : []), alone = new Set(words.some(saysNuclei) ? words : words.filter(Boolean)).size < 2;
  // No name and no image before it says it: then the pixels do.
  const parts = [...kinds.values()].flatMap(({item, images}) => (item.proposed ? [{proposed: item.proposed, images}] : byTheirPixels(images)).map(part => ({...part, item})));
  // Images that are compared get the same colour: those that are left open are guessed together, whatever their pixel size.
  // A guess that was measured stays, and speaks for the others with its pixels alone, as it would without having been measured.
  const guesses = usable.filter(field => standsBehind(field) === "guess");
  const firm = spoken.map(field => ({field, nuclear: nuclearOf(field)})).concat(guesses.flatMap(field => field.nuclei ? [{field, nuclear: field.nuclei as string | undefined}] : []), parts.flatMap(({proposed, images}) => proposed ? images.map(field => ({field, nuclear: proposed})) : []));
  const open = parts.flatMap(({proposed, images}) => proposed ? [] : images.filter(({measured}) => !measured)).concat(guesses.filter(({nuclei}) => !nuclei)), best = new Map<string, readonly string[]>();
  const orderFor = (field: SetupField) => {
    const colours = configuration(field), own = JSON.stringify([colours, field.channels.map(channel => [channel.id, nameOf(channel)]).sort()]);
    /** What is known of other images counts for a colour without a name, or of the same name: not for NPM1 where an unnamed one was meant. */
    const same = (id: string | undefined, other: SetupField) => {const channel = field.channels.find(one => one.id === id);return channel && (!nameOf(channel) || sameStain(channel, other.channels.find(one => one.id === id)));};
    const found = best.get(own) ?? [firm.flatMap(({field: other, nuclear}) => configuration(other) === colours && same(nuclear, other) ? nuclear ?? [] : []), open.flatMap(other => configuration(other) === colours ? other.nuclei ?? other.likely ?? [] : [])]
      .flatMap(votes => [...new Set(votes)].sort().map(id => ({id, count: votes.filter(vote => vote === id).length})).sort((one, other) => other.count - one.count).map(({id}) => id));
    best.set(own, found);return found;
  };
  return parts.map(({item, proposed, images}) => {
    const guess = proposed ? null : guessed(images[0], alone, orderFor(images[0]));
    return {...item, fieldId: images[0].id, fieldIds: images.map(({id}) => id), fields: images.length, ...(guess ?? (item.proposed ? {} : {proposed, basis: "画像", decided: "image" as const}))};
  });
}

const lit = (field: SetupField) => field.channels.filter(({id}) => !field.through?.includes(id));
/** The best guess for an image where nothing says which colour shows the nuclei: the only colour there is; else the first that is named after
 * a stain of the nuclei; else the first of `order` whose name is not that of something else: what is known of images with the same colours, by a
 * researcher, a name or certain pixels, then what most of them are most like. An image that is measured already is left as it is. */
function guessed(image: SetupField, alone: boolean, order: readonly string[]): Pick<NuclearItem, "proposed" | "basis" | "decided"> {
  const none = {proposed: "", basis: "", decided: "image" as const}, colours = lit(image);
  if (image.measured) return none;
  if (colours.length === 1) return alone ? {proposed: colours[0].id, basis: "1 色", decided: "image"} : none;
  const named = colours.find(nuclearStain);
  // One of several names is a guess as well.
  if (named) return {proposed: named.id, basis: basisOf(named), decided: "image"};
  const other = ({stain, label}: SetupChannel) => [stain, label].some(name => !!name && (wordKind(name) === "structure" || isAntibody(name)));
  const most = order.find(id => colours.some(channel => channel.id === id && !other(channel)));
  return most ? {proposed: most, basis: "画像", decided: "image"} : none;
}
const basisOf = (channel: SetupChannel) => SOURCES[channel.stainSource ?? ""] ?? "記録された染色名";

/** The one colour that these images say shows the nuclei, where nearly all that tell anything say so: one of them may be wrong, five of six are not. */
function agreed(images: readonly SetupField[]): string | undefined {
  const told = images.flatMap(({nuclei}) => nuclei ?? []), most = mostly(told);
  return most !== undefined && told.filter(value => value === most).length * 6 >= told.length * 5 ? most : undefined;
}
/** Images of one kind by the colour that shows their nuclei, "" where the pixels do not tell. All together are asked first. Where they do not
 * agree, or the images of one folder say another colour than the others (two colours can be swapped on one day), each folder is asked, then each
 * image; an image that says nothing itself is then one for the researcher. */
function byTheirPixels(images: readonly SetupField[]): Array<{proposed: string; images: SetupField[]}> {
  const folders = new Map<string, SetupField[]>(), all = agreed(images);
  for (const image of images) {const folder = image.paths[0]?.split(/[\\/]/).slice(0, -1).join("/") ?? "";folders.set(folder, [...folders.get(folder) ?? [], image]);}
  const others = [...folders.values()].some(own => {const told = own.filter(({nuclei}) => nuclei);return told.length > 1 && told.every(({nuclei}) => nuclei !== all);});
  // A few images that tell something say it for a few others, and not for a dozen.
  const telling = images.filter(({nuclei}) => nuclei).length, enough = telling > 0 && telling * 4 >= images.length && (telling > 1 || images.length < 4);
  if (all !== undefined && !others || !telling) return [{proposed: enough ? all ?? "" : "", images: [...images]}];
  const found = new Map<string, {proposed: string; images: SetupField[]}>();
  for (const [folder, own] of folders) {
    const theirs = own.filter(({nuclei}) => nuclei).length > 1 ? agreed(own) : undefined;
    for (const image of own) {const proposed = theirs ?? image.nuclei ?? "", key = proposed || `?${folder}`, part = found.get(key);if (part) part.images.push(image); else found.set(key, {proposed, images: [image]});}
  }
  return [...found.values()];
}
/** The stain of a colour that another image may take with its role: what a person entered, or what the record of the file says. What comes from
 * the name of a file is said of that file alone, and can be that of any of its colours (GFP, GFP (2)). */
function lendable(before: SetupField, id: string): string | null {
  const name = nameOf(before.channels.find(channel => channel.id === id)), own = (before.file ?? before.channels).find(channel => channel.id === id);
  const ofTheFile = own?.stainSource === "filename" ? own.stain || own.label : null;
  return name && (!ofTheFile || folded(name) !== folded(ofTheFile)) ? name : null;
}
/** `ready`: the images before it with the same channels. Null: there is nothing to save or to ask. */
function nuclearItem(field: SetupField, ready: readonly SetupField[]): NuclearItem | null {
  const known = field.channels.filter(nuclearStain);
  const alike = ready.filter(before => before.taken === field.taken && before.frame === field.frame), theirs = (id: string, from = ready) => {
    const before = from.flatMap(({channels}) => channels.find(channel => channel.id === id) ?? []);
    return {role: mostly(before.map(({role}) => role)), stain: mostly(before.map(nameOf))};
  };
  // Roles already saved are the researcher's, also when none of them is the nuclear stain (「核の画像はない」, 染色対応).
  const chosen = mostly((alike.length ? alike : ready).map(before => nuclearOf(before) ?? "")), same = (channel: SetupChannel) => ready.some(before => sameStain(channel, before.channels.find(other => other.id === channel.id)));
  if (chosen === "" && known.every(same)) return null;
  /** What the images before say of a colour without a name, as far as it is known to be the same one. */
  const lentTo = (channel: SetupChannel) => {
    const from = alike.length ? alike : channel.matched === "wavelength" || channel.matched === "shade" ? ready : [];
    return nameOf(channel) ? null : {role: theirs(channel.id, from).role, stain: mostly(from.map(before => lendable(before, channel.id)))};
  };
  const against = known.length === 1 ? contradicted(field, known[0], ready, alike) : undefined;
  // None of these colours shows nuclei, whatever they are called.
  if (against === "") return null;
  const own = field.channels.find(channel => channel.id === chosen), taken = own && (nameOf(own) ? same(own) || known.includes(own) : lentTo(own)?.role === "nuclear" || alike.some(before => before.nuclearChannelId === own.id)) ? own : undefined;
  const proposed = against !== undefined ? field.channels.find(channel => channel.id === against) : known.length === 1 ? known[0] : taken && (!known.length || known.includes(taken)) ? taken : undefined;
  // Images whose files say it and images for which a person did can agree: then no more than the names is behind it.
  const follows = (id: string): Decided => (alike.length ? alike : ready).filter(before => nuclearOf(before) === id).every(before => standsBehind(before) === "person") ? "as_person" : "as_name";
  const channels = field.channels.map(channel => {
    const other = lentTo(channel), lent = other && !(other.role === "nuclear" && channel !== proposed) ? other.stain ?? null : null, own = channel.stainSource === "unresolved" ? lent : channel.stain ?? lent;
    // Where a person has set the names right, the same names mean the same here.
    const stain = against !== undefined && nameOf(channel) ? theirs(channel.id).stain ?? null : own;
    return {id: channel.id, label: stain || channelLabel(channel), stain, unused: nameOf(channel) ? same(channel) && theirs(channel.id).role === "unused" : other?.role === "unused"};
  });
  return {fieldId: field.id, fieldIds: [], fields: 0, channels, proposed: proposed?.id ?? "", basis: !proposed ? "" : known.includes(proposed) ? basisOf(proposed) : "前の画像", decided: known.length === 1 && against === undefined ? "name" : proposed ? follows(proposed.id) : "image"};
}
/** The colour that a person chose for images before it although their files call `name` the nuclei, as this one does: "" for none of them. Undefined:
 * nobody did, or for one of several images only, while the others stand as they are called. */
function contradicted(field: SetupField, name: SetupChannel, ready: readonly SetupField[], alike: readonly SetupField[]): string | undefined {
  const called = (before: SetupField, channel: SetupChannel) => {const other = (before.file ?? before.channels).find(({id}) => id === channel.id);return nameOf(channel) ? sameWord(channel, other) : !nameOf(other);};
  const own = (alike.length ? alike : ready).filter(before => called(before, name));
  if (!own.some(before => standsBehind(before) === "person")) return undefined;
  const said = mostly(own.map(before => nuclearOf(before) ?? "")), chosen = field.channels.find(({id}) => id === said);
  if (said === undefined || said === name.id || said && !(chosen && own.some(before => nuclearOf(before) === said && called(before, chosen)))) return undefined;
  return said;
}
/** What is saved for the images of an item once their nuclear channel is known; "": none shows nuclei. */
export const rolesOf = ({channels}: Pick<NuclearItem, "channels">, nuclear: string): ChannelAssignment[] =>
  channels.map(({id, stain, unused}) => ({channel_id: id, stain, role: id === nuclear ? "nuclear" : unused ? "unused" : "measure"}));

/** The design the suggestions are applied to: the saved one, or, before one exists, an empty 1 画面 (one group) or
 * 2 画面 (two groups) design without runs (the suggestions name the runs; no date is invented). */
function baseDesign(design: ExperimentDesign | null, suggestions: readonly Suggestion[]): ExperimentDesign | null {
  if (design) return design;
  const groups = suggestedGroups(suggestions).length;
  return groups === 1 ? emptyDesign("single") : groups === 2 ? emptyDesign("pair") : null;
}

/** The run and group suggestions for the fields not yet assigned, when applying them would place any field. `among`: all images of the
 * workspace. Their names are read together: one more image is told by what it has in common with the others, or not. */
export function groupingItem(design: ExperimentDesign | null, fields: readonly SetupField[], among: readonly SetupField[] = fields): GroupingItem | null {
  const assigned = new Set(Object.keys(design?.fields ?? {}));
  const open: FieldPaths[] = fields.filter(field => !field.reference && !assigned.has(field.id)).map(field => ({id: field.id, label: field.label, paths: field.paths}));
  const suggestions = suggestAssignments(design, open, among.filter(({reference}) => !reference));
  const base = suggestions.length ? baseDesign(design, suggestions) : null;
  if (!base) return null;
  const choice = planSuggestions(base, suggestions).controlChoice;
  // With the control chosen (any suggested name serves to test), would any field be placed?
  const trial = applySuggestions(base, suggestions, choice?.[0] ?? "");
  if (trial.left.length === suggestions.length) return null;
  return {suggestions, groups: suggestedGroups(suggestions), runs: new Set(suggestions.map(value => value.runLabel)).size, fields: suggestions.length, controlChoice: choice};
}

/** The design with the suggested runs and groups. Without a name that means a control, the groups keep their order and
 * no group is the control. */
export function groupedDesign(design: ExperimentDesign | null, item: GroupingItem): ExperimentDesign | null {
  const base = baseDesign(design, item.suggestions);
  if (!base) return null;
  const control = item.controlChoice ? controlGroup(item.controlChoice) : null;
  // A design made earlier keeps its groups; only one made here can be left without a control.
  if (item.controlChoice && !control && design) return null;
  const next = applySuggestions(base, item.suggestions, control ?? item.controlChoice?.[0] ?? "").design;
  return item.controlChoice && !control ? {...next, control_group_id: null} : next;
}

/** What is saved without asking: the stains of the images whose nuclear channel is settled, and the design. */
export interface AutomaticSetup {stains: Array<{fieldIds: string[]; assignments: ChannelAssignment[]; decided?: Decided}>; design: ExperimentDesign | null}

/** What the names alone make of images without a design. */
function madeOf(fields: readonly SetupField[], among: readonly SetupField[]): ExperimentDesign | null {
  const item = groupingItem(null, fields, among);
  return item && groupedDesign(null, item);
}
/** All that a design says, without its ids and what it leaves open: the same for the one that the names make and the one that was saved of it. */
function contentOf(design: ExperimentDesign): string {
  const said = (value: object) => Object.entries(value).filter(([key, own]) => key !== "id" && own !== null && own !== undefined && own !== false).sort(([a], [b]) => a < b ? -1 : 1);
  const group = new Map(design.groups.map(({id, label}) => [id, label])), run = new Map((design.runs ?? []).map(({id, label}) => [id, label]));
  return JSON.stringify([said({...design, version: null, groups: null, runs: null, fields: null, control_group_id: group.get(design.control_group_id ?? "") ?? null}), design.groups.map(said).map(own => JSON.stringify(own)).sort(), (design.runs ?? []).map(said).map(own => JSON.stringify(own)).sort(),
    Object.entries(design.fields ?? {}).sort(([a], [b]) => a < b ? -1 : 1).map(([id, place]) => [id, said({...place, group_id: group.get(place.group_id), run_id: run.get(place.run_id)})])]);
}
/** The design made anew of all images, where the one that is there is what the names made of the images before: images added in steps come
 * where they come all at once (N=1/WT and N=1/KO, then N=2/WT, then N=2/KO). Null when the researcher changed anything in it, when all images
 * at once have more groups than a design holds, when an image would lose its place, or when all groups or all runs of several images each would become one
 * (two images alone, as WT4 and WT5, are easily taken for two groups). Images that are neither new nor in the design stay out of
 * it. Groups and runs that keep their name keep their id. */
function madeAnew(design: ExperimentDesign, fields: readonly SetupField[]): ExperimentDesign | null {
  const placed = fields.filter(({id}) => design.fields?.[id]), rest = fields.filter(field => field.added && !field.reference && !design.fields?.[field.id]), own = contentOf(design);
  if (!placed.length || !rest.length || placed.length < Object.keys(design.fields ?? {}).length) return null;
  if (![placed, fields.filter(field => !rest.includes(field))].some(among => {const made = madeOf(placed, among);return made && contentOf(made) === own;})) return null;
  const all = madeOf(fields.filter(({reference}) => !reference), fields), mine = new Set([...placed, ...rest].map(({id}) => id));
  const cell = (place: FieldPlace) => `${place.group_id}\u0000${place.run_id}`, cells = (ids: readonly string[]) => ids.flatMap(id => {const place = all?.fields?.[id];return place ? [{id, group: all!.groups.find(own => own.id === place.group_id)!.label, run: all!.runs!.find(own => own.id === place.run_id)!.label}] : [];});
  const may = admitted(fields.filter(({reference}) => !reference), cells(placed.map(({id}) => id)), cells(rest.map(({id}) => id)));
  const places = Object.entries(all?.fields ?? {}).filter(([id]) => mine.has(id) && (design.fields![id] || may.has(id)));
  const used = (key: "group_id" | "run_id", id: string) => places.some(([, place]) => place[key] === id);
  if (!all || placed.some(({id}) => !all.fields?.[id]) || !all.groups.every(({id}) => used("group_id", id))) return null;
  const count = new Map<string, number>(), several: FieldPlace[] = [];
  for (const {id} of placed) {const own = design.fields![id], more = (count.get(cell(own)) ?? 0) + 1;count.set(cell(own), more);if (more === 2) several.push(own);}
  // The repeats of one day (20250310/BR1, 20250310/BR2) become that day when a second day comes: beside it they would count as three runs.
  const one = (key: "group_id" | "run_id") => new Set(placed.map(({id}) => all.fields![id][key])).size < 2 && new Set(several.map(place => place[key])).size > 1;
  if (one("group_id") || one("run_id") && all.runs!.length < 2) return null;
  // Images that all wait change nothing for those that stand, and one run stays called what it is: with N=2 beside it, N=1 is not the folder above both.
  if (places.length === placed.length) return null;
  const left = (all.runs ?? []).filter(({id}) => used("run_id", id)), named = left.length === 1 && design.runs?.length === 1 ? [{...design.runs[0], id: left[0].id}] : left;
  const next = {...all, runs: named, fields: Object.fromEntries(places)};
  const kept = <Item extends {id: string; label: string}>(items: readonly Item[], before: ReadonlyArray<{id: string; label: string}>) => {
    const taken = new Set(before.map(({id}) => id));
    return new Map(items.map(({id, label}) => {const to = before.find(item => item.label === label)?.id ?? newId(label, taken);taken.add(to);return [id, to] as const;}));
  };
  const groups = kept(next.groups, design.groups), runs = kept(next.runs, design.runs ?? []);
  return {...next, groups: next.groups.map(group => ({...group, id: groups.get(group.id)!})), runs: next.runs.map(run => ({...run, id: runs.get(run.id)!})), control_group_id: next.control_group_id ? groups.get(next.control_group_id)! : null,
    fields: Object.fromEntries(Object.entries(next.fields).map(([id, place]) => [id, {...place, group_id: groups.get(place.group_id)!, run_id: runs.get(place.run_id)!}]))} as ExperimentDesign;
}

/** Whether an image that stood in the design before has another group or another run in the new one. */
export function rearranged(before: ExperimentDesign | null | undefined, next: ExperimentDesign): boolean {
  const at = (design: ExperimentDesign, id: string) => {const place = design.fields?.[id];return place && [design.groups.find(({id}) => id === place.group_id)?.label, design.runs?.find(({id}) => id === place.run_id)?.label].join("\u0000");};
  return !!before && Object.keys(before.fields ?? {}).some(id => at(before, id) !== at(next, id));
}

/** What the names of the workspace's images settle now, or null when nothing is left to save. The folders of fields added
 * to an existing design place only the fields added in this session: a field the researcher took out stays out. */
export function automaticSetup(fields: readonly SetupField[], design: ExperimentDesign | null): AutomaticSetup | null {
  // What stands already is not saved again. A guess that nothing speaks for any more is taken back: none of its colours shows nuclei until somebody says so.
  const standing = new Map(fields.flatMap(({id, standing}) => standing ? [[id, standing] as const] : [])), said = (roles: readonly ChannelAssignment[]) => JSON.stringify(roles.map(({channel_id, stain, role}) => [channel_id, stain, role]).sort());
  const before = new Map(fields.map(({id, decided}) => [id, decided] as const));
  const stains = nuclearItems(fields).flatMap(item => {
    const assignments = rolesOf(item, item.proposed), fieldIds = item.fieldIds.filter(id => standing.has(id) ? said(standing.get(id)!) !== said(assignments) || before.get(id) !== item.decided : item.proposed);
    return fieldIds.length ? [{fieldIds, assignments, decided: item.decided}] : [];
  });
  // A workspace analysed earlier without a design keeps its own way (groups typed in 統計): opening it changes nothing.
  const analysed = !design && fields.some(field => field.nuclearChannelId) && !fields.some(field => field.added);
  const grouping = analysed ? null : groupingItem(design, design ? fields.filter(field => field.added) : fields, fields);
  const next = design && madeAnew(design, fields) || (grouping ? groupedDesign(design, grouping) : null);
  return stains.length || next ? {stains, design: next} : null;
}

/** The images that give nothing to guess from: the researcher picks the colour that shows nuclei, beside the image. */
export const undecidedNuclei = (fields: readonly SetupField[]) => nuclearItems(fields).filter(item => !item.proposed);

/** Where the runs and groups of all placed fields were read, as long as each stands where the names place it: the screen then says so. A
 * label the researcher changed, or a field they moved, is theirs and is not called that of the names. */
export function placedBy(design: ExperimentDesign | null | undefined, fields: ReadonlyArray<Pick<SetupField, "id" | "paths">>): "folder" | "name" | null {
  const placed = fields.filter(field => design?.fields?.[field.id]);
  if (!design || !placed.length) return null;
  // Without the groups of the design: what is read, and not the one group of a design that has no other.
  const told = new Map(suggestAssignments({...design, groups: []}, placed.map(({id, paths}) => ({id, label: id, paths})), fields).map(own => [own.fieldId, own]));
  let folders = true;
  for (const {id, paths} of placed) {
    const place = design.fields![id], own = told.get(id), run = design.runs?.find(item => item.id === place.run_id)?.label, group = design.groups.find(item => item.id === place.group_id)?.label;
    // The only run of a design, called by its date, is not that of the names; the groups can be.
    if (!paths.length || !own || !group || own.groupLabel !== group || run && own.runLabel !== run) return null;
    const above = new Set(paths.flatMap(path => path.split(/[\\/]/).slice(0, -1)));
    folders &&= above.has(group);
  }
  return folders ? "folder" : "name";
}
