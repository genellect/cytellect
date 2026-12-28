/** Run and group suggestions for unassigned fields (#284 W6). A suggestion never decides a stain or a biological role. Rules, in order:
 *  1. What the names of the folders and files tell together (experiment-reading.ts). It is the reading that also tells the colours apart,
 *     so a folder called DAPI or a run is no group. Images whose names tell no run are of the design's only run, or of the one that they lie in.
 *  2. A design with one run and one group (1 画面): that run and group.
 *  Otherwise no suggestion: a name that can mean several things is left open. */
import {addRun, assignEach, labelProblem, renameGroup, updateRun, type ExperimentDesign, type FieldPlace} from "./experiment-design";
import {isProcessing} from "./channel-words";
import {counting} from "./experiment-marks";
import {readExperiment, sharedPlace, type ExperimentReading, type FieldReading} from "./experiment-reading";

export interface FieldPaths {id: string; label: string; paths: string[]}
/** `source`: fixed rules (folders, a one-screen design) or an AI answer (#284 W7). Absent means the rules. */
export interface Suggestion {fieldId: string; runLabel: string; groupLabel: string; source?: "rules" | "ai"}

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

/** The screens ask for the same names again and again: all of them, and those that were there before. */
interface Read {key: string; reading: ExperimentReading; shared: ReturnType<typeof sharedPlace>}
let last: Read[] = [];
function readingOf(fields: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>) {
  const named = fields.filter(({paths}) => paths.length).map(({id, paths}) => ({id, paths: paths.map(path => path.replaceAll("\\", "/"))})), key = JSON.stringify(named);
  const own = last.find(read => read.key === key) ?? {key, reading: readExperiment(named), shared: sharedPlace(named)};
  if (last[0] !== own) last = [own, ...last.filter(read => read !== own)].slice(0, 3);
  return own;
}
/** What differs in the names of images that stand in one group, and was not used because it can mean several things (P1, P2; #1, #2). One entry
 * for each place of the names, those that may be a difference before what probably counts: the marks as they are written with the images that
 * have them, and where they stand (WT_□_2). The screens name them beside the groups, so that no difference that the names tell is hidden in a
 * mean. Marks that have a run each are used. Without `design` the groups are those that the names tell. */
export interface UnusedMarks {where: string; marks: Array<{mark: string; ids: string[]}>}
export function unusedMarks(among: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>, design?: ExperimentDesign | null): UnusedMarks[] {
  const {reading} = readingOf(among), groupOf = (id: string) => {const place = design?.fields?.[id];return !design ? reading.fields.get(id)?.group : place && `${place.group_id}\u0000${place.run_id}`;}, held = among.filter(({id}) => groupOf(id) != null);
  return reading.unread.flatMap(({why, of, where = ""}): Array<UnusedMarks & {rank: number}> => {
    const first = new Map<unknown, string>(), found = new Map<string, string[]>();
    let parts = why !== "order";
    if (!parts || !held.length) return [];
    parts = false;
    for (const {id} of held) {
      const group = groupOf(id), text = of.get(id), before = first.get(group);
      if (before === undefined) first.set(group, text ?? "");else parts ||= before !== (text ?? "");
      if (text !== undefined) {const ids = found.get(text);if (ids) ids.push(id);else found.set(text, [id]);}
    }
    const marks = [...found].map(([mark, ids]) => ({mark, ids})).sort((a, b) => natural.compare(a.mark, b.mark));
    return parts ? [{where, marks, rank: rankOf(why, marks.map(({mark}) => mark))}] : [];
  }).sort((a, b) => a.rank - b.rank || a.marks.length - b.marks.length).map(({where, marks}) => ({where, marks}));
}
/** How probably some marks only count: words, days and runs do not, nor numbers that are no count (0.1 and 1; 7, 14 and 28); then letters with a
 * number and wells, how a picture was made, and last 1, 2, 3. */
function rankOf(why: ExperimentReading["unread"][number]["why"], marks: readonly string[]): number {
  if (why === "unit") return 0;
  if (why === "word") return marks.every(mark => isProcessing(mark)) ? 3 : 0;
  const numbers = marks.map(mark => Number(/\d+(?:[.,]\d+)?/.exec(mark.normalize("NFKC"))?.[0].replace(",", "."))), counts = numbers.every(Number.isInteger) && counting(numbers), many = marks.length > 12 ? 1 : 0;
  return why === "place" ? 2 : (counts ? marks.every(mark => /^\d+$/.test(mark.normalize("NFKC"))) ? 4 : 1 : 0) + many;
}
/** The marks of one place in a few characters: P1、P2, or 1〜24 where they count. */
export function marksText({marks}: UnusedMarks): string {
  const texts = marks.map(({mark}) => mark), numbers = texts.map(Number);
  if (texts.length < 5) return texts.join("、");
  return texts.every(text => /^\d+$/.test(text)) && numbers.at(-1)! - numbers[0] === texts.length - 1 ? `${texts[0]}〜${texts.at(-1)}` : `${texts.slice(0, 3).join("、")} など`;
}
/** What the marks are called on every screen. */
export const UNUSED = "名前にあり、群に使っていない印";
/** The line that every screen has: what was not used, at three places of the names. */
export const unusedText = (unused: readonly UnusedMarks[]) => `${UNUSED}：${unused.slice(0, 3).map(marksText).join(" / ")}${unused.length > 3 ? " など" : ""}`;
/** Whether the names of an image say something beside its group that those of the images that stand there do not (N=2, 0519, P2, a word): it may be
 * of another run or another group, and waits. Images added in steps so come where they come all at once, or nowhere. A run that is read says itself
 * where the image belongs. `units`: asks for a day, a run or an animal alone. */
export function saysMore(among: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>): (id: string, there: readonly string[], units?: boolean) => boolean {
  const {reading} = readingOf(among), known = new Map<readonly string[], Set<string>>();
  return (id, there, units = false) => {
    if (!there.length || reading.fields.get(id)?.unit) return false;
    const said = known.get(there) ?? new Set(there.flatMap(own => reading.said.get(own) ?? []));
    known.set(there, said);return !!reading.said.get(id)?.some(own => !said.has(own) && (!units || /^(?:date|run|animal) /.test(own)));
  };
}
/** What the names call the run and the group of these images, where they all have one name for it: also a day or a mark that was not used. */
export function sharedName(among: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>, ids: readonly string[]): {run: string | null; group: string | null} {
  const {reading} = readingOf(among), one = (texts: ReadonlyArray<string | null | undefined>) => texts.length && texts.every(text => text && text === texts[0]) && !labelProblem(texts[0]!) ? texts[0]! : null, own = ids.map(id => reading.fields.get(id));
  const marks = [...reading.unread].sort((a, b) => rankOf(a.why, a.marks) - rankOf(b.why, b.marks)).filter(({why}) => why !== "word" && why !== "order");
  return {run: one(own.map(at => at?.unit?.label)) ?? marks.map(({of}) => one(ids.map(id => of.get(id)))).find(Boolean) ?? null, group: one(own.map(at => at?.group == null ? null : reading.groups[at.group]))};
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
  const single = reading.units.kind === "single", only = runs.length === 1 ? runs[0].label : null, read = (id: string) => {
    const own = reading.fields.get(id), groupLabel = own && (own.group !== null || own.second !== null) ? group(own) : reading.groups.length ? null : shared.group;
    return {groupLabel, runLabel: own?.unit ? alike.get(own.unit.label)!.size > 1 && groupLabel ? `${own.unit.label} ${groupLabel}` : own.unit.label : single ? only ?? shared.run : null};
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
  const there = placed.map(({id}) => id), more = saysMore(among), beside = by(({group, run}) => `${group}\u0000${run}`), besideIds = new Map([...beside].map(([cell, own]) => [cell, own.map(({id}) => id)]));
  /** Whether a group or a run of the design is called by what the names of other images say, and this image says another thing there that none of
   * those in it say: a design can hold the days as groups and the groups as runs. What the researcher put there stays its rule. */
  const saying = (of: (own: FieldReading) => string | null) => [...reading.fields].flatMap(([id, own]): Array<[string, string]> => {const text = of(own);return text === null ? [] : [[id, text]];});
  const sayings = [new Map(saying(({group: at}) => at === null ? null : reading.groups[at])), new Map(saying(({unit}) => unit?.label ?? null)), ...marks].map(of => ({of, texts: new Set([...of.values()].map(text => text.trim().toLowerCase()))}));
  const against = (id: string, label: string | undefined, inIt: (own: Placed) => boolean) => !!label && sayings.some(({of, texts}) => {const own = of.get(id);return own !== undefined && !same(own, label) && texts.has(label.trim().toLowerCase()) && !placed.some(other => inIt(other) && of.get(other.id) === own);});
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
    if (more(field.id, there)) continue;
    if (groupLabel && runLabel) {
      const cell = cellOf(groupLabel, runLabel), [group, run] = standing(`cell ${cell}`, alikes.get(cell), own => `${own.group}\u0000${own.run}`, field.id)?.split("\u0000")
        ?? [standing(`group ${groupLabel}`, ofGroup.get(groupLabel), own => own.group, field.id), standing(`run ${runLabel}`, ofRun.get(runLabel), own => own.run, field.id)];
      // Of several runs that the names do not tell apart nobody knows which one it is.
      if (single && placed.length && !run || more(field.id, besideIds.get(`${group}\u0000${run}`) ?? [])) continue;
      if (group && against(field.id, labelOf(groups, group), own => own.group === group) || run && against(field.id, labelOf(runs, run), own => own.run === run)) continue;
      // A group of the design that holds this one and another one apart, in runs of their own, is none of the names.
      if (!alikes.has(cell) && group && [...inGroup.get(group) ?? []].some(own => !shares(own, groupLabel))) continue;
      wanted.push({fieldId: field.id, runLabel: labelOf(runs, run) ?? runLabel, groupLabel: labelOf(groups, group) ?? groupLabel, told: groupLabel});
    } else if (runs.length === 1 && groups.length === 1 && (!placed.length || (!groupLabel || ofGroup.has(groupLabel)) && (!runLabel || ofRun.has(runLabel)))) push({fieldId: field.id, runLabel: runs[0].label, groupLabel: groups[0].label});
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
