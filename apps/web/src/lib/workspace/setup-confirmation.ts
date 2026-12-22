/** One confirmation before a run (genellect/cytellect#317 B1, B2; fast-intuitive-analysis plan GD-01 to GD-03): the
 * nuclear stain, the runs and groups the folders (or an AI answer) suggest, and the control group, gathered in one card.
 * Nothing here saves anything: the card shows what would be saved, and the researcher's 「確認して適用」 or
 * 「確認して実行」 saves it with the workspace's own save functions (channel assignments, the experiment design).
 *  - The nuclear stain is proposed only from a recorded stain name known as a nuclear stain (DAPI, Hoechst, DRAQ: the
 *    import grouping's table, `stainOf`), or from the answer the card stands under. Channel numbers, colours and order
 *    never propose one (U02); without a proposal the researcher chooses the channel.
 *  - Runs and groups come from the existing suggestions (`suggestAssignments`, `mergeSuggestions`, `applySuggestions`).
 *  - The control group is never guessed (`planSuggestions` `controlChoice`, I11): the card waits for the researcher. */
import {applySuggestions, mergeSuggestions, planSuggestions, suggestAssignments, suggestedGroups, type FieldPaths, type Suggestion} from "./assignment-suggestions";
import {emptyDesign, type ExperimentDesign, withAcquisition} from "./experiment-design";
import {stainOf} from "./grouping";

export interface SetupChannel {id: string; label: string; stain: string | null; role: "nuclear" | "measure" | "unused" | null; stainSource?: string}
export interface SetupField {id: string; label: string; channels: SetupChannel[]; paths: string[];
  /** The channel of adopted nuclei saved before channel assignments existed (counts as a recorded nuclear stain). */
  nuclearChannelId?: string; excluded?: boolean; reference?: boolean;
  /** The confirmed pixel size and the one the file records (plan section 13.14). */
  pixelSizeUm?: {x: number; y: number} | null; pixelSizeProposal?: {x: number; y: number} | null;
  /** Not offered: the field is analysed (the API then keeps its pixel size) or the researcher already answered the card. */
  calibrationClosed?: boolean}

/** Where a recorded stain name came from, as the card names it. */
const SOURCES: Record<string, string> = {ome_metadata: "OME の名前", filename: "ファイル名", user_entered: "入力", assignment: "染色対応"};

/** The nuclear stain of one channel configuration (the fields with the same channels) that has none yet. */
export interface NuclearItem {
  /** A field of the configuration: saving the assignment for it covers every field with the same channels. */
  fieldId: string;
  fields: number;
  /** Every field of the configuration (the nuclei are detected on the proposed channel meanwhile, IN-05). */
  fieldIds: string[];
  channels: Array<{id: string; label: string}>;
  /** The proposed channel, or "" when nothing proposes one. */
  proposed: string;
  /** Why it is proposed: the recorded stain's source (「OME の名前」), 「AI の案」, or "" without a proposal. */
  basis: string;
  /** Proposed by the answer the card stands under: the answer's settings depend on that channel, so it is not changed
   * in the card (染色対応 changes it). */
  fixed: boolean;
}

export interface GroupingItem {
  suggestions: Suggestion[];
  groups: string[];
  runs: number;
  fields: number;
  basis: "フォルダー名" | "AI の案";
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

/**
 * The channel configurations whose fields have no nuclear stain, each with its proposal. `answer`: the channels the
 * answer the card stands under proposes as the nuclear stain of its field (the API's `needs_confirmation`).
 */
export function nuclearItems(fields: readonly SetupField[], answer?: {fieldId: string; channels: readonly string[]}): NuclearItem[] {
  const byConfiguration = new Map<string, SetupField[]>();
  for (const field of fields) {
    if (field.excluded || field.reference || !field.channels.length) continue;
    const key = configuration(field);
    byConfiguration.set(key, [...byConfiguration.get(key) ?? [], field]);
  }
  const answered = answer ? fields.find(field => field.id === answer.fieldId) : undefined;
  return [...byConfiguration.values()].flatMap(members => {
    const first = members[0];
    if (first.channels.some(channel => channel.role === "nuclear") || members.some(field => field.nuclearChannelId)) return [];
    const channels = first.channels.map(channel => ({id: channel.id, label: channelLabel(channel)}));
    if (answered && configuration(answered) === configuration(first) && answer!.channels.length) {
      const proposed = answer!.channels.length === 1 ? answer!.channels[0] : "";
      return [{fieldId: answered.id, fields: members.length, fieldIds: members.map(field => field.id), channels, proposed, basis: proposed ? "AI の案" : "", fixed: !!proposed}];
    }
    // A stain the researcher set aside (「使用しない」) is not proposed.
    const known = first.channels.filter(channel => channel.role !== "unused" && nuclearStain(channel));
    const proposed = known.length === 1 ? known[0] : undefined;
    return [{fieldId: first.id, fields: members.length, fieldIds: members.map(field => field.id), channels, proposed: proposed?.id ?? "",
      basis: proposed ? SOURCES[proposed.stainSource ?? ""] ?? "記録された染色名" : "", fixed: false}];
  });
}

/** The nuclear stain each field's nuclei are detected on before it is confirmed: only one proposed by the file's own
 * record of the stain (U02). A field without a proposal waits for the researcher's choice. */
export const proposedStains = (items: readonly NuclearItem[]): Record<string, string> =>
  Object.fromEntries(items.flatMap(item => item.proposed ? item.fieldIds.map(id => [id, item.proposed]) : []));

/** The design the suggestions are applied to: the saved one, or, before one exists, an empty 1 画面 (one group) or
 * 2 画面 (two groups) design without runs (the suggestions name the runs; no date is invented). */
function baseDesign(design: ExperimentDesign | null, suggestions: readonly Suggestion[]): ExperimentDesign | null {
  if (design) return design;
  const groups = suggestedGroups(suggestions).length;
  return groups === 1 ? emptyDesign("single") : groups === 2 ? emptyDesign("pair") : null;
}

/** The run and group suggestions for the fields not yet assigned, when applying them would place any field. */
export function groupingItem(design: ExperimentDesign | null, fields: readonly SetupField[], ai: readonly Suggestion[] = []): GroupingItem | null {
  const assigned = new Set(Object.keys(design?.fields ?? {}));
  const open: FieldPaths[] = fields.filter(field => !field.reference && !assigned.has(field.id)).map(field => ({id: field.id, label: field.label, paths: field.paths}));
  const suggestions = mergeSuggestions(suggestAssignments(design, open), ai, open.map(field => field.id));
  const base = suggestions.length ? baseDesign(design, suggestions) : null;
  if (!base) return null;
  const choice = planSuggestions(base, suggestions).controlChoice;
  // With the control chosen (any suggested name serves to test), would any field be placed?
  const trial = applySuggestions(base, suggestions, choice?.[0] ?? "");
  if (trial.left.length === suggestions.length) return null;
  return {suggestions, groups: suggestedGroups(suggestions), runs: new Set(suggestions.map(value => value.runLabel)).size, fields: suggestions.length,
    basis: suggestions.some(value => value.source === "ai") ? "AI の案" : "フォルダー名", controlChoice: choice};
}

/** The design to save for the grouping, with the control the researcher chose; null while the control is unchosen. */
export function confirmedDesign(design: ExperimentDesign | null, item: GroupingItem, control: string): ExperimentDesign | null {
  if (item.controlChoice && !item.controlChoice.includes(control)) return null;
  const base = baseDesign(design, item.suggestions);
  return base ? applySuggestions(base, item.suggestions, control).design : null;
}

/** 「群と実験回：2 群 × 実験回 3 · 18 視野」. */
export function groupingText(item: GroupingItem): string {
  return `${item.groups.length} 群 × 実験回 ${item.runs} · ${item.fields} 視野`;
}

/** What the card saves once every choice is made: the nuclear channel of each configuration and the design. */
export interface SetupChoice {nuclear: Array<{fieldId: string; channel: string}>; design: ExperimentDesign | null;
  /** The pixel size the researcher confirmed for these fields (µm per pixel), or none. */
  calibration?: CalibrationItem | null}

/** The pixel size the registered fields' files record, offered for confirmation (requirement M-02, plan section 13.14): one
 * size for every field that has a proposal and no confirmed size; none when they disagree (each is then set apart). */
export interface CalibrationItem {fieldIds: string[]; x: number; y: number}
export function calibrationItem(fields: readonly SetupField[]): CalibrationItem | null {
  const open = fields.filter(field => !field.reference && !field.excluded && !field.calibrationClosed && !field.pixelSizeUm && field.pixelSizeProposal);
  if (!open.length) return null;
  const first = open[0].pixelSizeProposal!;
  if (open.some(field => field.pixelSizeProposal!.x !== first.x || field.pixelSizeProposal!.y !== first.y)) return null;
  return {fieldIds: open.map(field => field.id), x: first.x, y: first.y};
}
/** 「0.1625 µm」, or 「0.1625 × 0.2 µm」 when X and Y differ. */
export const pixelSizeText = (item: {x: number; y: number}) => item.x === item.y ? `${item.x} µm` : `${item.x} × ${item.y} µm`;

/** The researcher's statements the comparison needs (S10), stated on the card as in 実験 (#317): never inferred, and
 * an unticked box leaves the design as it was (a comparison then stays descriptive or asks for it, as before). */
export interface SetupStatements {independence: boolean; acquisition: boolean}

/** The choice to save, or null while a nuclear channel or the control group is still unchosen. */
export function setupChoice(items: readonly NuclearItem[], chosen: Readonly<Record<string, string>>, design: ExperimentDesign | null,
  grouping: GroupingItem | null, control: string, statements: SetupStatements = {independence: false, acquisition: false}): SetupChoice | null {
  const nuclear = items.map(item => ({fieldId: item.fieldId, channel: item.fixed ? item.proposed : chosen[item.fieldId] ?? item.proposed}));
  if (nuclear.some(value => !value.channel)) return null;
  let next = grouping ? confirmedDesign(design, grouping, control) : null;
  if (grouping && !next) return null;
  if (next && statements.independence) next = {...next, independence_confirmed: true};
  if (next && statements.acquisition) next = withAcquisition(next, true);
  return {nuclear, design: next};
}
