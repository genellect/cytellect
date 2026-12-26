/** What the names already say about newly added images (genellect/cytellect#337, which replaced the confirmation card of
 * #317): the nuclear stain, the runs and groups and the control group. What a name settles is saved at once, with its
 * source beside it and a way to change it; what no name settles is chosen by the researcher, and only the nuclear stain
 * holds anything back (its images cannot be detected without it).
 *  - The nuclear stain is taken only from a recorded stain name known as a nuclear stain (DAPI, Hoechst, DRAQ: the
 *    import grouping's table, `stainOf`). Channel numbers, colours and order never decide one (U02).
 *  - Runs and groups come from the folder names (`suggestAssignments`, `applySuggestions`). They arrange the images and
 *    the descriptions; they never say that runs are independent (E-05).
 *  - The control group is taken only from a name that means one (Untreated, DMSO, WT, Control). Otherwise no group is
 *    called the control and the groups are shown in their order. */
import {applySuggestions, planSuggestions, suggestAssignments, suggestedGroups, type FieldPaths, type Suggestion} from "./assignment-suggestions";
import type {ChannelAssignment} from "./api-adapter";
import {isControlWord, isState} from "./channel-words";
import {emptyDesign, type ExperimentDesign} from "./experiment-design";
import {stainOf} from "./grouping";

export interface SetupChannel {id: string; label: string; stain: string | null; role: "nuclear" | "measure" | "unused" | null; stainSource?: string}
export interface SetupField {id: string; label: string; channels: SetupChannel[]; paths: string[];
  /** The channel of adopted nuclei saved before channel assignments existed (counts as a recorded nuclear stain). */
  nuclearChannelId?: string; excluded?: boolean; reference?: boolean;
  /** Just registered in this session: placed by its folder also in a design that exists already. */
  added?: boolean}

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

const channelLabel = (channel: SetupChannel) => channel.stain || channel.label || channel.id;
const configuration = (field: SetupField) => field.channels.map(channel => channel.id).sort().join("\u0000");
/** A recorded stain name known as a nuclear stain; spaces, hyphens and underscores in the name are ignored. */
export function nuclearStain(channel: SetupChannel): boolean {
  if (!channel.stain || channel.stainSource === "unresolved") return false;
  return stainOf(channel.stain.replace(/[\s_-]/g, ""))?.role === "nuclear";
}

const nameOf = (channel: SetupChannel | undefined) => channel && channel.stainSource !== "unresolved" ? channel.stain : null;
const folded = (name: string) => name.normalize("NFKC").replace(/[\s_-]/g, "").toLowerCase();
const settled = (field: SetupField) => field.channels.some(channel => channel.role) || !!field.nuclearChannelId;
const nuclearOf = (field: SetupField | undefined) => field?.nuclearChannelId ?? field?.channels.find(channel => channel.role === "nuclear")?.id;

/** The images that have no stain roles yet, each kind with the channel that shows its nuclei. The names in their own files come first;
 * what was chosen for images before them, with the same channels, is taken only for a colour that has no name. Where the two say
 * different things, the researcher is asked. */
export function nuclearItems(fields: readonly SetupField[]): NuclearItem[] {
  const usable = fields.filter(field => !field.excluded && !field.reference && field.channels.length), kinds = new Map<string, SetupField[]>();
  for (const field of usable) if (!settled(field)) {
    const kind = JSON.stringify(field.channels.map(channel => [channel.id, nameOf(channel)]).sort());
    kinds.set(kind, [...kinds.get(kind) ?? [], field]);
  }
  return [...kinds.values()].flatMap(members => {
    const [first] = members, before = usable.find(field => settled(field) && configuration(field) === configuration(first)), theirs = (id: string) => before?.channels.find(channel => channel.id === id);
    const known = first.channels.filter(nuclearStain), chosen = nuclearOf(before), same = (channel: SetupChannel) => {const own = nameOf(channel), other = nameOf(theirs(channel.id));return !!own && !!other && folded(own) === folded(other);};
    // Roles already saved are the researcher's, also when none of them is the nuclear stain (「核の画像はない」, 染色対応).
    if (before && !chosen && known.every(same)) return [];
    const own = first.channels.find(channel => channel.id === chosen), taken = own && (!nameOf(own) || same(own) || known.includes(own)) ? own : undefined;
    const proposed = known.length === 1 ? (!taken || taken === known[0] ? known[0] : undefined) : taken && (!known.length || known.includes(taken)) ? taken : undefined;
    const channels = first.channels.map(channel => {
      const other = theirs(channel.id), lent = !nameOf(channel) && !(other?.role === "nuclear" && channel !== proposed) ? nameOf(other) : null, stain = nameOf(channel) ?? lent;
      return {id: channel.id, label: stain || channelLabel(channel), stain, unused: other?.role === "unused" && (!nameOf(channel) || same(channel))};});
    return [{fieldId: first.id, fieldIds: members.map(({id}) => id), fields: members.length, channels, proposed: proposed?.id ?? "", basis: !proposed ? "" : known.includes(proposed) ? SOURCES[proposed.stainSource ?? ""] ?? "記録された染色名" : "前の画像"}];
  });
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

/** Labels that mean a control group as a whole: these count only alone, as they are also initials and pieces of other things (NT, NC;
 * SPT5-CTR). A word that means a control (channel-words.ts) counts as one word of the label as well. */
const CONTROL_LABELS = new Set(["nt", "nc", "con", "ctr", "cntrl", "cntl", "no treatment", "negative control"]);
/** `non-treated`, `not treated` and `wild type` as one word. */
const joined = (text: string) => text.replace(/(?<!\p{L})no[nt][\s_-]+(?=\p{L})/gu, "non").replace(/(?<!\p{L})wild[\s_-]+type(?!\p{L})/gu, "wildtype");

/** The one group whose name means a control, or null when none or several do: then nothing is guessed. */
export function controlGroup(labels: readonly string[]): string | null {
  const folded = labels.map(label => {const text = joined(label.normalize("NFKC").trim().toLowerCase());return {label, text, words: text.split(/[^\p{L}\p{N}]+/u)};});
  // Beside primed stem cells or memory T cells, naive ones are another kind of cell and no control.
  const kinds = folded.some(({words}) => words.some(word => /^(?:primed|memory|effector)$/.test(word))), means = (word: string) => isControlWord(word) && !(kinds && /^na[i\u00ef]ve$/.test(word));
  const whole = folded.filter(({text}) => means(text) || CONTROL_LABELS.has(text));
  if (whole.length) return whole.length === 1 ? whole[0].label : null;
  const named = folded.filter(({words}) => words.some(means) && !words.includes("positive"));
  if (named.length !== 1) return null;
  // The state of a sample is compared with the same sample: a naive lymph node is the control of the immunized one, and not of a liver or
  // a lung. Where no other group has the sample (normal chow, high fat diet), the state is all there is to go by.
  const [{label, words}] = named, sample = words.filter(word => /\p{L}/u.test(word) && !means(word)), others = folded.filter(own => own.label !== label), alike = others.filter(own => own.words.some(word => sample.includes(word)));
  return words.every(word => !means(word) || isState(word)) && alike.length && alike.length * 2 < others.length ? null : label;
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

/** The images whose nuclear stain nothing settles: the researcher picks the one that shows nuclei. */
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
