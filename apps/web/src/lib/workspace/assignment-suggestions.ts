/** Run and group suggestions for unassigned fields (#284 W6). A suggestion never decides a stain or a biological role. Rules, in order:
 *  1. What the names of the folders and files tell together (experiment-reading.ts). It is the reading that also tells the colours apart,
 *     so a folder called DAPI or a run is no group. Images whose names tell no run are of the design's only run, or of the one that they lie in.
 *  2. A design with one run and one group (1 画面): that run and group.
 *  Otherwise no suggestion: a name that can mean several things is left open. */
import {addRun, assignEach, labelProblem, renameGroup, updateRun, type ExperimentDesign, type FieldPlace} from "./experiment-design";
import {readExperiment, sharedPlace, type ExperimentReading} from "./experiment-reading";

export interface FieldPaths {id: string; label: string; paths: string[]}
/** `source`: fixed rules (folders, a one-screen design) or an AI answer (#284 W7). Absent means the rules. */
export interface Suggestion {fieldId: string; runLabel: string; groupLabel: string; source?: "rules" | "ai"}

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

/** The screens ask for the same names again and again. */
let last: {key: string; reading: ExperimentReading; shared: ReturnType<typeof sharedPlace>} | null = null;
function readingOf(fields: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>) {
  const named = fields.filter(({paths}) => paths.length).map(({id, paths}) => ({id, paths: paths.map(path => path.replaceAll("\\", "/"))})), key = JSON.stringify(named);
  if (last?.key !== key) last = {key, reading: readExperiment(named), shared: sharedPlace(named)};
  return last;
}
/** What differs in the names of images that stand in one group, and was not used because it can mean several things (P1, P2; #1, #2): as it is
 * written, with the images that have it. The screen names it beside the groups, so that no difference that the names tell is hidden in a mean.
 * Without `design` the groups are those that the names tell. */
export function unusedMarks(among: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>, design?: ExperimentDesign | null): Array<{mark: string; ids: string[]}> {
  const {reading} = readingOf(among), groupOf = (id: string) => design ? design.fields?.[id]?.group_id : reading.fields.get(id)?.group, found = new Map<string, string[]>();
  for (const {why, of} of reading.unread) {
    if (why === "order") continue;
    const parts = new Map<unknown, Set<string>>(), held = among.filter(({id}) => groupOf(id) != null);
    for (const {id} of held) parts.set(groupOf(id), (parts.get(groupOf(id)) ?? new Set()).add(of.get(id) ?? ""));
    if ([...parts.values()].some(texts => texts.size > 1)) for (const {id} of held) if (of.has(id)) found.set(of.get(id)!, [...new Set([...found.get(of.get(id)!) ?? [], id])]);
  }
  return [...found].map(([mark, ids]) => ({mark, ids})).sort((a, b) => natural.compare(a.mark, b.mark));
}
const natural = new Intl.Collator("en", {numeric: true, sensitivity: "base"});
/** `among`: all images of the workspace, whose names are read together. */
export function suggestAssignments(design: ExperimentDesign | null, fields: readonly FieldPaths[], among: ReadonlyArray<Pick<FieldPaths, "id" | "paths">> = fields): Suggestion[] {
  if (!fields.length) return [];
  const runs = design?.runs ?? [], groups = design?.groups ?? [];
  const result: Suggestion[] = [];
  // A folder name the design cannot hold as a label (too long, a separator) gives no suggestion: it is never shortened.
  const push = (value: Suggestion) => {if (!labelProblem(value.runLabel) && !labelProblem(value.groupLabel)) result.push(value);};
  const {reading, shared} = readingOf(among), known = [...reading.fields.values()], group = (at: {group: number | null; second: number | null}) => [at.second === null ? "" : reading.second[at.second], at.group === null ? "" : reading.groups[at.group]].filter(Boolean).join(" ").replace(/ ?\u00b7 ?/g, " ");
  // Animals are numbered anew in every group: two of one name are told apart by it.
  const alike = new Map<string, Set<string>>();
  for (const {unit} of known) if (unit) alike.set(unit.label, (alike.get(unit.label) ?? new Set()).add(unit.id));
  const only = runs.length === 1 ? runs[0].label : null, read = (id: string) => {
    const own = reading.fields.get(id), groupLabel = own && (own.group !== null || own.second !== null) ? group(own) : reading.groups.length ? null : shared.group;
    return {groupLabel, runLabel: own?.unit ? alike.get(own.unit.label)!.size > 1 && groupLabel ? `${own.unit.label} ${groupLabel}` : own.unit.label : reading.units.kind === "single" ? only ?? shared.run : null};
  };
  // Images that the names put together with others go where these stand, whatever the researcher calls it now. Where those stand in several places
  // because some were moved, the ones with the same mark tell it (all P2 in another group).
  interface Placed {id: string; groupLabel: string | null; runLabel: string | null; group: string; run: string}
  const placed = among.flatMap(({id}): Placed[] => {const place = design?.fields?.[id];return place?.group_id && place.run_id ? [{id, ...read(id), group: place.group_id, run: place.run_id}] : [];}), marks = reading.unread.map(({of}) => of);
  const by = (key: (own: Placed) => string) => {const found = new Map<string, Placed[]>();for (const own of placed) {const at = found.get(key(own));if (at) at.push(own);else found.set(key(own), [own]);}return found;};
  const cellOf = (groupLabel: string | null, runLabel: string | null) => `${groupLabel}\u0000${runLabel}`, alikes = by(own => cellOf(own.groupLabel, own.runLabel)), ofGroup = by(own => `${own.groupLabel}`), ofRun = by(own => `${own.runLabel}`);
  /** For some placed images and each mark: the one place where all with it stand, or null. Worked out once for all images that ask. */
  const places = new Map<string, {all: string | null; marked: Array<Map<string, string | null>>}>();
  const standing = (name: string, others: readonly Placed[] | undefined, at: (own: Placed) => string, id: string): string | null => {
    if (!others) return null;
    let known = places.get(name);
    if (!known) {
      const one = (before: string | null | undefined, own: string) => before === undefined || before === own ? own : null;
      let all: string | null | undefined;
      const marked = marks.map(() => new Map<string, string | null>());
      for (const own of others) {all = one(all, at(own));marks.forEach((of, index) => {const text = of.get(own.id);if (text !== undefined) marked[index].set(text, one(marked[index].get(text), at(own)));});}
      places.set(name, known = {all: all ?? null, marked});
    }
    if (known.all !== null) return known.all;
    const told = new Set(marks.flatMap((of, index) => known.marked[index].get(of.get(id) ?? "\u0000") ?? []));
    return told.size === 1 ? [...told][0] : null;
  };
  // A day, a run or an animal that the names tell and that is not used (a day with one group) may be another run than the one that is there.
  const others = reading.unread.filter(({why}) => why === "unit").map(({of}) => ({of, there: new Set(placed.map(({id}) => of.get(id)))})), apart = (id: string) => others.some(({of, there}) => there.size > 0 && of.has(id) && !there.has(of.get(id)));
  const labelOf = (labels: ReadonlyArray<{id: string; label: string}>, id: string | null) => labels.find(own => own.id === id)?.label;
  // Two groups of the names come into one group and run only where such ones share one already: a design can hold the runs as groups and the
  // groups as runs, as the rule before this one made it of WT/Rep1 and KO/Rep1.
  const held = new Map<string, Set<string>>(), share = new Set<string>(), hold = (cell: string, told: string | null) => {if (told) held.set(cell, (held.get(cell) ?? new Set()).add(told));};
  const fold = (text: string) => text.trim().toLowerCase(), key = (group: string | undefined, run: string | undefined) => `${fold(group ?? "")}\u0000${fold(run ?? "")}`, pairs = (told: ReadonlySet<string>) => [...told].sort().flatMap((a, at, all) => all.slice(at + 1).map(b => `${a}\u0000${b}`));
  for (const {groupLabel, group, run} of placed) hold(key(labelOf(groups, group), labelOf(runs, run)), groupLabel);
  for (const told of held.values()) for (const pair of pairs(told)) share.add(pair);
  const shares = (a: string, b: string) => a === b || share.has([a, b].sort().join("\u0000")), inGroup = new Map<string, Set<string>>();
  for (const {groupLabel, group} of placed) if (groupLabel) inGroup.set(group, (inGroup.get(group) ?? new Set()).add(groupLabel));
  const wanted: Array<Suggestion & {told: string}> = [];
  for (const field of fields) {
    const {groupLabel, runLabel} = read(field.id);
    if (!reading.fields.get(field.id)?.unit && apart(field.id)) continue;
    if (groupLabel && runLabel) {
      const cell = cellOf(groupLabel, runLabel), [group, run] = standing(`cell ${cell}`, alikes.get(cell), own => `${own.group}\u0000${own.run}`, field.id)?.split("\u0000")
        ?? [standing(`group ${groupLabel}`, ofGroup.get(groupLabel), own => own.group, field.id), standing(`run ${runLabel}`, ofRun.get(runLabel), own => own.run, field.id)];
      // A group of the design that holds this one and another one apart, in runs of their own, is none of the names.
      if (!alikes.has(cell) && group && [...inGroup.get(group) ?? []].some(own => !shares(own, groupLabel))) continue;
      wanted.push({fieldId: field.id, runLabel: labelOf(runs, run) ?? runLabel, groupLabel: labelOf(groups, group) ?? groupLabel, told: groupLabel});
    } else if (runs.length === 1 && groups.length === 1) push({fieldId: field.id, runLabel: runs[0].label, groupLabel: groups[0].label});
  }
  for (const {groupLabel, runLabel, told} of wanted) hold(key(groupLabel, runLabel), told);
  for (const {told, ...own} of wanted) if ([...held.get(key(own.groupLabel, own.runLabel))!].every(other => shares(other, told))) push(own);
  return result;
}

/** The rule suggestions with the AI's for the listed fields: the AI's replaces the rule's for the same field, since the
 * researcher asked for it. AI suggestions for other fields (already assigned, or not listed) are left out, so applying
 * never moves a field the table does not show. */
export function mergeSuggestions(rules: readonly Suggestion[], ai: readonly Suggestion[], fieldIds: readonly string[]): Suggestion[] {
  const listed = new Set(fieldIds), chosen = new Map<string, Suggestion>();
  for (const value of rules) if (listed.has(value.fieldId)) chosen.set(value.fieldId, {...value, source: "rules"});
  for (const value of ai) if (listed.has(value.fieldId) && !labelProblem(value.runLabel) && !labelProblem(value.groupLabel)) chosen.set(value.fieldId, {...value, source: "ai"});
  return fieldIds.flatMap(id => chosen.has(id) ? [chosen.get(id)!] : []);
}

/** The runs an application names anew or adds, stated before it is applied: `renamed` is the design's only, still empty
 * run taking a suggested name. */
export function runChanges(design: ExperimentDesign, suggestions: readonly Suggestion[], control = ""): {renamed: {from: string; to: string} | null; added: string[]} {
  const before = design.runs ?? [], after = applySuggestions(design, suggestions, control).design.runs ?? [];
  const renamed = before.flatMap(run => {const next = after.find(value => value.id === run.id);return next && next.label !== run.label ? [{from: run.label, to: next.label}] : [];})[0] ?? null;
  return {renamed, added: after.filter(run => !before.some(value => value.id === run.id)).map(run => run.label)};
}

/** The number of groups the suggestions name, for proposing 1 画面 or 2 画面 before a design exists. */
export function suggestedGroups(suggestions: readonly Suggestion[]): string[] {
  return [...new Set(suggestions.map(value => value.groupLabel))];
}

/** What applying the suggestions would change in the design besides placing fields. */
export interface SuggestionPlan {
  /** Groups that take a suggested name: only a group without fields that no suggestion names. */
  renames: Array<{groupId: string; from: string; to: string}>;
  /** A two-group design whose groups are both empty and unnamed by the suggestions: the researcher says which
   * suggested group is the control before anything is applied. The names, in the order suggested. */
  controlChoice: string[] | null;
  /** Suggested group names the design has no group for; their fields stay unassigned. */
  unplaced: string[];
}

/**
 * Plans the group names of an application. A group that has fields is never renamed, and neither is one a suggestion
 * names. The control is never decided by the order of folder names or of an answer: when both groups of a two-group
 * design would be named, `control` (one of the suggested names) says which becomes the control group.
 */
export function planSuggestions(design: ExperimentDesign, suggestions: readonly Suggestion[], control = ""): SuggestionPlan {
  const labels = suggestedGroups(suggestions), used = new Set(Object.values(design.fields ?? {}).map(value => value.group_id));
  const unmatched = labels.filter(label => !design.groups.some(group => same(group.label, label)));
  const free = design.groups.filter(group => !used.has(group.id) && !labels.some(label => same(group.label, label)));
  if (!unmatched.length) return {renames: [], controlChoice: null, unplaced: []};
  if (design.layout === "pair" && unmatched.length === 2 && free.length === 2) {
    const chosen = unmatched.find(label => label === control), other = unmatched.find(label => label !== control);
    if (!chosen || !other) return {renames: [], controlChoice: unmatched, unplaced: unmatched};
    const controlGroup = free.find(group => group.id === design.control_group_id) ?? free[0], treated = free.find(group => group.id !== controlGroup.id)!;
    return {renames: [{groupId: controlGroup.id, from: controlGroup.label, to: chosen}, {groupId: treated.id, from: treated.label, to: other}], controlChoice: unmatched, unplaced: []};
  }
  if (unmatched.length === 1 && free.length === 1) {
    const rename = {groupId: free[0].id, from: free[0].label, to: unmatched[0]};
    // The only group left to name is the control group: naming it makes the suggested group the control, which the
    // researcher confirms first, as when both groups are named.
    if (design.layout === "pair" && free[0].id === design.control_group_id)
      return control === unmatched[0] ? {renames: [rename], controlChoice: unmatched, unplaced: []} : {renames: [], controlChoice: unmatched, unplaced: unmatched};
    return {renames: [rename], controlChoice: null, unplaced: []};
  }
  return {renames: [], controlChoice: null, unplaced: unmatched};
}

/**
 * Applies suggestions as planned (`planSuggestions`): empty groups take the suggested names, the design's only, still
 * empty run takes the first run the suggestions name, other runs they name are added, and each field goes to its run
 * and group. Fields whose group the design cannot hold are left unassigned. Returns the design and the fields left.
 */
export function applySuggestions(design: ExperimentDesign, suggestions: readonly Suggestion[], control = ""): {design: ExperimentDesign; left: string[]} {
  let next = design;
  for (const rename of planSuggestions(design, suggestions, control).renames) next = renameGroup(next, rename.groupId, rename.to);
  // Only suggestions whose group exists place a field; a run is named or added only for those.
  const placeable = suggestions.filter(value => next.groups.some(group => same(group.label, value.groupLabel)));
  // The design's only run, still empty (the dated run 1 画面/2 画面 creates), takes the first run the suggestions name.
  const runLabels = [...new Set(placeable.map(value => value.runLabel))], onlyRun = next.runs?.length === 1 ? next.runs[0] : null;
  if (runLabels.length && onlyRun && !runLabels.some(label => same(onlyRun.label, label)) && !Object.values(next.fields ?? {}).some(value => value.run_id === onlyRun.id))
    next = updateRun(next, onlyRun.id, {label: runLabels[0]});
  const left: string[] = [], places: Array<[string, FieldPlace]> = [];
  for (const suggestion of suggestions) {
    const group = next.groups.find(value => same(value.label, suggestion.groupLabel));
    if (!group) {left.push(suggestion.fieldId);continue;}
    let run = (next.runs ?? []).find(value => same(value.label, suggestion.runLabel));
    if (!run) {next = addRun(next, {label: suggestion.runLabel});run = (next.runs ?? []).find(value => same(value.label, suggestion.runLabel));}
    if (!run) {left.push(suggestion.fieldId);continue;}
    places.push([suggestion.fieldId, {run_id: run.id, group_id: group.id}]);
  }
  return {design: places.length ? assignEach(next, places) : next, left};
}
