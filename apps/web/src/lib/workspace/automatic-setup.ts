/** What the names already say about newly added images (genellect/cytellect#337, which replaced the confirmation card of
 * #317): the nuclear stain, the runs and groups and the control group. What a name settles is saved at once, with its
 * source beside it and a way to change it. Nothing is asked before an image is shown; only what gives nothing to guess from
 * is chosen by the researcher, and only the detection waits for it.
 *  - The nuclear stain is taken from a recorded stain name known as a nuclear stain (DAPI, Hoechst, DRAQ: the
 *    import grouping's table, `stainOf`), else from the pixels, and an only colour is it. Channel numbers, colours and
 *    order never decide one (U02).
 *  - Runs and groups come from the folder names (`suggestAssignments`, `applySuggestions`). They arrange the images and
 *    the descriptions; they never say that runs are independent (E-05).
 *  - The control group is taken only from a name that means one (Untreated, DMSO, WT, Control). Otherwise no group is
 *    called the control and the groups are shown in their order. */
import {applySuggestions, planSuggestions, suggestAssignments, suggestedGroups, type FieldPaths, type Suggestion} from "./assignment-suggestions";
import type {ChannelAssignment} from "./api-adapter";
import {emptyDesign, type ExperimentDesign} from "./experiment-design";
import {isAntibody, isNuclei, wordKind} from "./channel-words";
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
  measured?: boolean}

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
const settled = (field: SetupField) => field.channels.some(channel => channel.role) || !!field.nuclearChannelId;
const nuclearOf = (field: SetupField | undefined) => field?.nuclearChannelId ?? field?.channels.find(channel => channel.role === "nuclear")?.id;

const table = (name: string) => stainOf(name.replace(/[\s_-]/g, ""))?.stain;
/** Two ways to write one stain: DAPI and dapi, or what the service has found to be one (Hoechst 33342 and Hoechst). */
const sameStain = (channel: SetupChannel, other: SetupChannel | undefined) => {
  const own = nameOf(channel), name = nameOf(other);
  return !!own && !!name && (folded(own) === folded(name) || channel.matched === "name" || !!table(own) && table(own) === table(name));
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
 * is wrong. Only what gives nothing to guess from is left to the researcher.
 * Every image keeps the names of its own file: DAPI, dapi and Hoechst are compared by what they show. */
export function nuclearItems(fields: readonly SetupField[]): NuclearItem[] {
  const usable = fields.filter(field => !field.excluded && !field.reference && !field.bright && lit(field).length);
  const ready = new Map<string, SetupField[]>(), kinds = new Map<string, {item: NuclearItem; images: SetupField[]}>(), known = new Map<string, NuclearItem | null>();
  const said = patterns(usable), patternOfField = (field: SetupField) => said.get(field.id) ?? "";
  for (const field of usable) if (settled(field)) {const own = configuration(field);ready.set(own, [...ready.get(own) ?? [], field]);}
  for (const field of usable) if (!settled(field)) {
    const like = JSON.stringify([field.taken, field.frame, patternOfField(field), field.channels.map(channel => [channel.id, nameOf(channel), channel.matched]).sort()]);
    if (!known.has(like)) known.set(like, nuclearItem(field, (ready.get(configuration(field)) ?? []).filter(before => nameOf(field.channels[0]) || patternOfField(before) === patternOfField(field))));
    const item = known.get(like);if (!item) continue;
    const kind = JSON.stringify([field.taken, field.channels.some(nameOf) ? "" : patternOfField(field), item.channels, item.proposed, item.basis, !item.proposed && !!field.measured]), found = kinds.get(kind);
    if (found) found.images.push(field); else kinds.set(kind, {item, images: [field]});
  }
  // Pictures of one colour whose names tell several (WT_c1 and WT_c2, 1_Ki67 and 1_DAPI) are the colours of images that stayed apart: none is the only one.
  const words = usable.flatMap(field => lit(field).length === 1 ? [field.pattern ?? ""] : []), alone = new Set(words.some(saysNuclei) ? words : words.filter(Boolean)).size < 2;
  // No name and no image before it says it: then the pixels do.
  return [...kinds.values()].flatMap(({item, images}) => (item.proposed ? [{proposed: item.proposed, images}] : byTheirPixels(images)).map(({proposed, images}) =>
    ({...item, fieldId: images[0].id, fieldIds: images.map(({id}) => id), fields: images.length, ...(item.proposed ? {} : proposed ? {proposed, basis: "画像"} : guessed(images, alone))})));
}

const lit = (field: SetupField) => field.channels.filter(({id}) => !field.through?.includes(id));
/** The best guess for images of one kind where nothing says which colour shows the nuclei: the only colour there is; else the first that is
 * named after a stain of the nuclei; else the one that most of the images show as most like nuclei, unless its name is that of something else.
 * Images that are measured already are left as they are. */
function guessed(images: readonly SetupField[], alone: boolean): Pick<NuclearItem, "proposed" | "basis"> {
  if (images[0].measured) return {proposed: "", basis: ""};
  const colours = lit(images[0]), only = colours.length === 1 ? colours[0] : undefined;
  if (only) return alone ? {proposed: only.id, basis: "1 色"} : {proposed: "", basis: ""};
  const named = colours.find(nuclearStain);
  if (named) return {proposed: named.id, basis: basisOf(named)};
  const other = ({stain, label}: SetupChannel) => [stain, label].some(name => !!name && (wordKind(name) === "structure" || isAntibody(name)));
  const votes = new Map<string, number>();
  for (const {nuclei, likely, channels} of images) {const id = nuclei ?? likely, own = channels.find(channel => channel.id === id);if (own && !other(own)) votes.set(own.id, (votes.get(own.id) ?? 0) + 1);}
  const most = [...votes].reduce<[string, number] | null>((best, one) => best && best[1] >= one[1] ? best : one, null);
  return most ? {proposed: most[0], basis: "画像"} : {proposed: "", basis: ""};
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
  const lentTo = (channel: SetupChannel) => nameOf(channel) ? null : theirs(channel.id, alike.length ? alike : channel.matched === "wavelength" || channel.matched === "shade" ? ready : []);
  const own = field.channels.find(channel => channel.id === chosen), taken = own && (nameOf(own) ? same(own) || known.includes(own) : lentTo(own)?.role === "nuclear" || alike.some(before => before.nuclearChannelId === own.id)) ? own : undefined;
  const proposed = known.length === 1 ? (!taken || taken === known[0] ? known[0] : undefined) : taken && (!known.length || known.includes(taken)) ? taken : undefined;
  const channels = field.channels.map(channel => {
    const other = lentTo(channel), lent = other && !(other.role === "nuclear" && channel !== proposed) ? other.stain ?? null : null, stain = channel.stainSource === "unresolved" ? lent : channel.stain ?? lent;
    return {id: channel.id, label: stain || channelLabel(channel), stain, unused: nameOf(channel) ? same(channel) && theirs(channel.id).role === "unused" : other?.role === "unused"};
  });
  return {fieldId: field.id, fieldIds: [], fields: 0, channels, proposed: proposed?.id ?? "", basis: !proposed ? "" : known.includes(proposed) ? basisOf(proposed) : "前の画像"};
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

/** The run and group suggestions for the fields not yet assigned, when applying them would place any field. */
export function groupingItem(design: ExperimentDesign | null, fields: readonly SetupField[]): GroupingItem | null {
  const assigned = new Set(Object.keys(design?.fields ?? {}));
  const open: FieldPaths[] = fields.filter(field => !field.reference && !assigned.has(field.id)).map(field => ({id: field.id, label: field.label, paths: field.paths}));
  const suggestions = suggestAssignments(design, open);
  const base = suggestions.length ? baseDesign(design, suggestions) : null;
  if (!base) return null;
  const choice = planSuggestions(base, suggestions).controlChoice;
  // With the control chosen (any suggested name serves to test), would any field be placed?
  const trial = applySuggestions(base, suggestions, choice?.[0] ?? "");
  if (trial.left.length === suggestions.length) return null;
  return {suggestions, groups: suggestedGroups(suggestions), runs: new Set(suggestions.map(value => value.runLabel)).size, fields: suggestions.length, controlChoice: choice};
}

/** (`\u578b` is written as an escape: the bundled font covers the words of the screen, and this one is only compared.)
 * Names that mean a control group, as a whole label or as one word of it. `NT` and `NC` count only alone: they are
 * also initials of other things. */
const CONTROL_WORDS = new Set(["untreated", "dmso", "vehicle", "control", "ctrl", "ctl", "cont", "wt", "wildtype", "mock", "sicontrol", "sictrl", "sinc",
  "shcontrol", "shctrl", "scramble", "scrambled", "solvent", "対照", "対照群", "未処理", "無処理", "溶媒", "野生\u578b", "コントロール"]);
const CONTROL_LABELS = new Set(["nt", "nc", "wild type", "wild-type", "non treated", "non-treated", "not treated", "no treatment", "negative control"]);

/** The one group whose name means a control, or null when none or several do: then nothing is guessed. */
export function controlGroup(labels: readonly string[]): string | null {
  const folded = labels.map(label => ({label, text: label.normalize("NFKC").trim().toLowerCase()}));
  const whole = folded.filter(item => CONTROL_WORDS.has(item.text) || CONTROL_LABELS.has(item.text));
  if (whole.length) return whole.length === 1 ? whole[0].label : null;
  const named = folded.filter(item => {const words = item.text.split(/[^\p{L}\p{N}]+/u);
    return words.some(word => CONTROL_WORDS.has(word)) && !words.includes("positive");});
  return named.length === 1 ? named[0].label : null;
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
export interface AutomaticSetup {stains: Array<{fieldIds: string[]; assignments: ChannelAssignment[]}>; design: ExperimentDesign | null}

/** What the names of the workspace's images settle now, or null when nothing is left to save. The folders of fields added
 * to an existing design place only the fields added in this session: a field the researcher took out stays out. */
export function automaticSetup(fields: readonly SetupField[], design: ExperimentDesign | null): AutomaticSetup | null {
  const stains = nuclearItems(fields).filter(item => item.proposed).map(item => ({fieldIds: item.fieldIds, assignments: rolesOf(item, item.proposed)}));
  // A workspace analysed earlier without a design keeps its own way (groups typed in 統計): opening it changes nothing.
  const analysed = !design && fields.some(field => field.nuclearChannelId) && !fields.some(field => field.added);
  const grouping = analysed ? null : groupingItem(design, design ? fields.filter(field => field.added) : fields);
  const next = grouping ? groupedDesign(design, grouping) : null;
  return stains.length || next ? {stains, design: next} : null;
}

/** The images that give nothing to guess from: the researcher picks the colour that shows nuclei, beside the image. */
export const undecidedNuclei = (fields: readonly SetupField[]) => nuclearItems(fields).filter(item => !item.proposed);

/** Whether every placed field stands in the run and group its own folders name: the screen then says where they came
 * from. A label the researcher changed, or a field they moved, is theirs and is not called the folders'. */
export function placedByFolders(design: ExperimentDesign | null | undefined, fields: readonly SetupField[]): boolean {
  const placed = fields.filter(field => design?.fields?.[field.id]);
  if (!design || !placed.length) return false;
  return placed.every(field => {
    const place = design.fields![field.id], folders = new Set(field.paths.flatMap(path => path.split(/[\\/]/).slice(0, -1)));
    const run = design.runs?.find(item => item.id === place.run_id)?.label, group = design.groups.find(item => item.id === place.group_id)?.label;
    return !!group && folders.has(group) && (!run || folders.has(run));
  });
}
