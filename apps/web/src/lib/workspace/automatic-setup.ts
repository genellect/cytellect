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

/** The nuclear stain of one channel configuration (the fields with the same channels) that has none yet. */
export interface NuclearItem {
  /** A field of the configuration: saving the assignment for it covers every field with the same channels. */
  fieldId: string;
  fields: number;
  channels: Array<{id: string; label: string}>;
  /** The proposed channel, or "" when nothing proposes one. */
  proposed: string;
  /** Why it is proposed: the recorded stain's source (「OME の名前」), or "" without a proposal. */
  basis: string;
  /** The fields it is about, when others with the same channels are not: only these are written. */
  only?: string[];
}
export interface SharedChannel {channel_id: string; stain: string | null; role: "nuclear" | "measure" | "unused"}
/** Fields added later that get the same assignments, each its own names. */
export interface SharedStains {fieldIds: string[]; assignments: SharedChannel[]}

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

function configurations(fields: readonly SetupField[]): SetupField[][] {
  const byConfiguration = new Map<string, SetupField[]>();
  for (const field of fields) {
    if (field.excluded || field.reference || !field.channels.length) continue;
    const key = configuration(field);
    byConfiguration.set(key, [...byConfiguration.get(key) ?? [], field]);
  }
  return [...byConfiguration.values()];
}

const settled = (field: SetupField) => field.channels.some(channel => channel.role);
/** The name a file records for a channel, written as the import writes it; null when it records none. */
const recorded = (channel: SetupChannel) => channel.stainSource === "unresolved" || !channel.stain?.trim() ? null : channel.stain.trim();
const known = (stain: string | null) => stain ? stainOf(stain.replace(/[\s_-]/g, "")) : null;
const sameStain = (a: string | null, b: string | null) => !!a && !!b && (known(a)?.stain ?? a.toLowerCase()) === (known(b)?.stain ?? b.toLowerCase());
/** Whether the names an image records speak against the roles of an earlier one with the same channels: a nuclear stain where
 * that one has none, or another known stain where that one has its nuclei. Channel numbers never say this. */
function contradicts(image: SetupField, earlier: SetupField): boolean {
  const before = new Map(earlier.channels.map(channel => [channel.id, channel]));
  return image.channels.some(channel => {
    const own = recorded(channel), other = before.get(channel.id), stain = known(own);
    return !!stain && !!other && !sameStain(own, other.stain) && (stain.role === "nuclear") !== (other.role === "nuclear");
  });
}
const rolesOf = (field: SetupField) => JSON.stringify(field.channels.map(channel => [channel.id, channel.role]).sort());

/** What an image without roles takes over from the earlier images with the same channels, or null when that does not decide it:
 * its own names speak against them, or those that remain differ among themselves. Its own names stay. */
function takenOver(image: SetupField, earlier: readonly SetupField[]): SharedChannel[] | null {
  const fitting = earlier.filter(field => !contradicts(image, field));
  if (new Set(fitting.map(rolesOf)).size !== 1) return null;
  const before = new Map(fitting[0].channels.map(channel => [channel.id, channel]));
  return image.channels.map(channel => {
    const own = recorded(channel), other = before.get(channel.id)!;
    return {channel_id: channel.id, stain: !own || sameStain(own, other.stain) ? other.stain : own, role: other.role ?? "measure"};
  });
}
/** One of each: a thousand images with the same roles and names are compared once. */
const distinct = (fields: readonly SetupField[]) => [...new Map(fields.map(field => [JSON.stringify(field.channels.map(channel => [channel.id, channel.role, channel.stain])), field])).values()];

/** The channel configurations whose fields have no stain roles yet, each with the channel its recorded name settles. Decided for
 * each image by its own names: images that name their channels differently are separate items (`only`). */
export function nuclearItems(fields: readonly SetupField[]): NuclearItem[] {
  return configurations(fields).flatMap(members => {
    // Roles already saved are the researcher's, also when none of them is the nuclear stain (「核の画像はない」, 染色対応).
    // Images added later take them (`sharedStains`), unless their own names speak against it.
    const earlier = distinct(members.filter(settled));
    if (members.some(field => !settled(field) && field.nuclearChannelId) || !earlier.length && members.some(field => field.nuclearChannelId)) return [];
    const open = members.filter(field => !settled(field) && !(earlier.length && takenOver(field, earlier)));
    const alike = new Map<string, SetupField[]>();
    for (const field of open) {const key = JSON.stringify(field.channels.map(channel => [channel.id, recorded(channel)]).sort());alike.set(key, [...alike.get(key) ?? [], field]);}
    const items = [...alike.values()].map((group): NuclearItem => {
      const first = group[0], stained = first.channels.filter(nuclearStain), proposed = stained.length === 1 ? stained[0] : undefined;
      return {fieldId: first.id, fields: group.length, channels: first.channels.map(channel => ({id: channel.id, label: channelLabel(channel)})), proposed: proposed?.id ?? "",
        basis: proposed ? SOURCES[proposed.stainSource ?? ""] ?? "記録された染色名" : "", ...(group.length < members.length ? {only: group.map(field => field.id)} : {})};
    });
    // Those that a name settles come first: the others may then take over what these have.
    const named = items.filter(item => item.proposed);
    return named.length ? named : items;
  });
}

/** Images added after the stains of their channels were settled: they have no roles of their own, and cannot be detected or
 * measured without them. Each takes those of the earlier images with the same channels (`takenOver`). */
export function sharedStains(fields: readonly SetupField[]): SharedStains[] {
  return configurations(fields).flatMap(members => {
    const earlier = distinct(members.filter(settled)), given = new Map<string, SharedStains>();
    if (earlier.length) for (const field of members) {
      const assignments = settled(field) ? null : takenOver(field, earlier);if (!assignments) continue;
      const key = JSON.stringify(assignments), group = given.get(key);
      if (group) group.fieldIds.push(field.id);else given.set(key, {fieldIds: [field.id], assignments});
    }
    return [...given.values()];
  });
}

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

/** What is saved without asking: the nuclear channel of each configuration a name settles, the stains that images added later
 * share with the earlier ones, and the design. */
export interface AutomaticSetup {nuclear: Array<{fieldId: string; channel: string; only?: string[]}>; shared?: SharedStains[]; design: ExperimentDesign | null}

/** What the names of the workspace's images settle now, or null when nothing is left to save. The folders of fields added
 * to an existing design place only the fields added in this session: a field the researcher took out stays out. */
export function automaticSetup(fields: readonly SetupField[], design: ExperimentDesign | null): AutomaticSetup | null {
  const nuclear = nuclearItems(fields).filter(item => item.proposed).map(item => ({fieldId: item.fieldId, channel: item.proposed, ...(item.only ? {only: item.only} : {})}));
  const shared = sharedStains(fields);
  // A workspace analysed earlier without a design keeps its own way (groups typed in 統計): opening it changes nothing.
  const analysed = !design && fields.some(field => field.nuclearChannelId) && !fields.some(field => field.added);
  const grouping = analysed ? null : groupingItem(design, design ? fields.filter(field => field.added) : fields);
  const next = grouping ? groupedDesign(design, grouping) : null;
  return nuclear.length || shared.length || next ? {nuclear, ...(shared.length ? {shared} : {}), design: next} : null;
}

/** The configurations whose nuclear stain no name settles: the researcher picks the image that shows nuclei. */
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
