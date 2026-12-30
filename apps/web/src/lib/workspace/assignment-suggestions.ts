/** Run and group suggestions for unassigned fields (#284 W6). A suggestion never decides a stain or a biological role. Rules, in order:
 *  1. What the names of the folders and files tell together (experiment-reading.ts). It is the reading that also tells the colours apart,
 *     so a folder called DAPI or a run is no group. Images whose names tell no run are of the design's only run, or of the one that they lie in.
 *  2. A design with one run and one group (1 画面): that run and group.
 *  Otherwise no suggestion: a name that can mean several things is left open. */
import {addRun, assignEach, labelProblem, renameGroup, updateRun, type ExperimentDesign, type FieldPlace} from "./experiment-design";
import {isProcessing} from "./channel-words";
import {counting} from "./experiment-marks";
import {readExperiment, sharedPlace, type ExperimentReading, type Said} from "./experiment-reading";

export interface FieldPaths {id: string; label: string; paths: string[]}
/** `source`: fixed rules (folders, a one-screen design) or an AI answer (#284 W7). Absent means the rules. */
export interface Suggestion {fieldId: string; runLabel: string; groupLabel: string; source?: "rules" | "ai"}

const fold = (text: string) => text.trim().toLowerCase(), same = (a: string, b: string) => fold(a) === fold(b);

/** The screens ask for the same names again and again: all of them, and those that were there before. */
interface Read {key: string; reading: ExperimentReading; shared: ReturnType<typeof sharedPlace>}
let last: Read[] = [];
function readingOf(fields: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>) {
  const named = fields.filter(({paths}) => paths.length).map(({id, paths}) => ({id, paths: paths.map(path => path.replaceAll("\\", "/"))})), key = JSON.stringify(named);
  const own = last.find(read => read.key === key) ?? {key, reading: readExperiment(named), shared: sharedPlace(named)};
  if (last[0] !== own) last = [own, ...last.filter(read => read !== own)].slice(0, 3);
  return own;
}
/** Where an image stands or would come: the names of the group and the run. */
export interface Cell {id: string; group: string; run: string}
const inCell = ({group, run}: Cell) => `cell ${fold(group)}\u0000${fold(run)}`, inGroup = ({group}: Cell) => `group ${fold(group)}`, inRun = ({run}: Cell) => `run ${fold(run)}`;
const READ = /^(?:group|second|lens)$/, UNIT = /^(?:unit|run|animal|date)\b/, MARK = /^(?:mark|unread)/, WORD = /^word /;
/** What the images of each cell, each group and each run say: at every place of their names the values with the images that have them. Two images
 * agree at a place where they have one value; a word is there or not. */
interface Mates {size: number; values: Map<string, Map<string, string[]>>}
function matesOf({said}: ExperimentReading, cells: readonly Cell[]): Map<string, Mates> {
  const found = new Map<string, Mates>();
  for (const own of cells) for (const key of [inCell(own), inGroup(own), inRun(own)]) {
    const there = found.get(key) ?? {size: 0, values: new Map()};
    found.set(key, there);there.size++;
    for (const [place, {key: value}] of said.get(own.id) ?? []) {
      const at = there.values.get(place) ?? new Map<string, string[]>(), ids = at.get(value);
      there.values.set(place, at);if (ids) ids.push(own.id);else at.set(value, [own.id]);
    }
  }
  return found;
}
/** What differs in the names of images that stand in one group, and was not used because it can mean several things (P1, P2; #1, #2). One entry
 * for each place of the names, those that may be a difference before what probably counts: the marks as they are written with the images that
 * have them, and where they stand (WT_□_2). The screens name them beside the groups, so that no difference that the names tell is hidden in a
 * mean. Marks that have a run each are used. Without `design` the groups are those that the names tell. */
export interface UnusedMarks {where: string; marks: Array<{mark: string; ids: string[]}>}
export function unusedMarks(among: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>, design?: ExperimentDesign | null): UnusedMarks[] {
  const {reading} = readingOf(among), placeOf = (id: string) => {const place = design?.fields?.[id];return !design ? {group_id: reading.fields.get(id)?.group?.toString() ?? null, run_id: ""} : place;}, cell = (id: string) => {const place = placeOf(id)!;return `${place.group_id}\u0000${place.run_id}`;};
  const held = among.map(({id}) => id).filter(id => placeOf(id)?.group_id != null);
  // What is read, and a word that only some runs of a group have, is said as well where the design does not keep it apart.
  const labels = (items: ReadonlyArray<{id: string; label: string}>, id: string) => items.find(own => own.id === id)?.label ?? "", stands = design ? held.map((id): Cell => ({id, group: labels(design.groups, design.fields![id].group_id), run: labels(design.runs ?? [], design.fields![id].run_id)})) : [];
  const texts = new Map<string, Map<string, string>>(), known = new Set(reading.unread.flatMap(({why, marks}) => why === "word" ? marks.map(fold) : [])), unitIn = reading.units.kind === "run" ? "run " : "cell ";
  const say = (place: string, id: string, text: string) => {const own = texts.get(place) ?? new Map<string, string>(), before = own.get(id);texts.set(place, own.set(id, before === undefined ? text : `${before} ${text}`));};
  const runOf = new Map(stands.map(own => [own.id, fold(own.run).replaceAll(" ", "")])), byRun = (place: string, at: ReadonlyMap<string, string[]>) => {
    const runs = [...at].map(([, ids]) => ({value: fold(reading.said.get(ids[0])!.get(place)!.text).replaceAll(" ", ""), of: new Set(ids.map(id => runOf.get(id)!))}));
    return new Set(runs.flatMap(({of}) => [...of])).size === runs.reduce((sum, {of}) => sum + of.size, 0) && !runs.some(({value, of}) => [...of].every(run => run.includes(value)));
  };
  const mates = matesOf(reading, stands), within = (place: string) => [...mates].some(([key, {values}]) => key.startsWith("cell ") && (values.get(place)?.size ?? 0) > 1);
  for (const [key, {size, values}] of mates) for (const [place, at] of values) {
    const inGroup = key.startsWith("group "), parts = at.size > 1, read = inGroup && READ.test(place) && parts, unit = key.startsWith(unitIn) && place === "unit" && parts;
    // A mark that goes with the runs of a group, and is not their name (mice of SD3, mice of SD6), parts them all the same.
    const mark = inGroup && place.startsWith("mark") && parts && byRun(place, at), word = inGroup && WORD.test(place) && at.get("")!.length < size;
    // Days that differ between the groups of one run, of which each has one (20250310/WT, 20250317/KO): no image of a group says so.
    const day = key.startsWith("run ") && /^(?:run|animal|date) /.test(place) && parts && reading.units.kind === "single" && !within(place);
    if (read || unit || mark || word || day) for (const id of [...at.values()].flat()) {
      const own = reading.fields.get(id)!, {text} = reading.said.get(id)!.get(place)!;
      if (word) {if (!known.has(fold(text))) say("word", id, text);}
      else say(place, id, unit ? own.unit!.label : place === "group" ? reading.groups[own.group!] : place === "second" ? reading.second[own.second!] : text);
    }
  }
  const used = [...texts].map(([place, of]) => ({why: place === "word" ? "word" as const : "unit" as const, where: "", of, scope: () => ""}));
  return [...used, ...reading.unread.map(({why, of, where = ""}) => ({why, of, where, scope: cell}))].flatMap(({why, of, where, scope}): Array<UnusedMarks & {rank: number}> => {
    if (why === "order") return [];
    const first = new Map<string, string>(), found = new Map<string, string[]>();
    let parts = false;
    for (const id of held) {
      const text = of.get(id), key = scope(id), before = first.get(key);
      if (before === undefined) first.set(key, text ?? "");else parts ||= before !== (text ?? "");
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
/**
 * The one condition of every design that the names make, all at once, made anew or added to: in one group and one run all images agree in what the
 * names of all images, also of those that wait, are read to differ in. Of the images that would come, the ones that keep it: where those that
 * stand in a place agree, a new one says the same; where they do not (the researcher put them together, or a mark only counts), it is one of the
 * groups, levels and runs that are there. The others wait. What stands is never touched: what it does not separate is said (`unusedMarks`).
 */
export function admitted(among: ReadonlyArray<Pick<FieldPaths, "id" | "paths">>, standing: readonly Cell[], coming: readonly Cell[]): Set<string> {
  const {reading} = readingOf(among), none: ReadonlyMap<string, Said> = new Map(), said = (id: string) => reading.said.get(id) ?? none, mates = matesOf(reading, standing);
  // The wells and dishes of a run differ; only where a run is called by one (dish1), another one is none of it.
  const called = ({run}: Cell, there: Map<string, string[]> | undefined) => !!there && [...there.keys()].some(text => fold(text) === fold(run));
  const agrees = (own: Cell, {size, values}: Mates, of: (place: string) => boolean) => [...new Set([...values.keys(), ...said(own.id).keys()])].filter(place => place.startsWith("place") ? called(own, values.get(place)) : of(place)).every(place => {
    const text = said(own.id).get(place)?.key, there = values.get(place), count = there ? [...there.values()].reduce((sum, ids) => sum + ids.length, 0) : 0;
    // A name that leaves out its magnification says nothing about it.
    return place === "lens" && !(text && count) ? true : text === undefined ? count < size : there?.has(text) || count > 0 && (there!.size > 1 || count < size) && !READ.test(place) && place !== "unit";
  });
  const fits = (own: Cell) => {
    const [here, group, run] = [inCell(own), inGroup(own), inRun(own)].map(key => mates.get(key));
    // A group agrees over its runs too, in all that differs within a run of the images that are there, also of those that wait: KO2 of the second
    // run is not KO1 of the first. What only goes with a run is part of it. Where the names tell no runs, a mark beside another
    // group may be one all the same.
    return here ? agrees(own, here, () => true) : (!group || agrees(own, group, place => READ.test(place) || place.startsWith("unread"))) && (!run || agrees(own, run, place => said(own.id).has("unit") ? place === "unit" : UNIT.test(place) || MARK.test(place)));
  };
  // Into a cell where nobody stands come those of the one name that the group has, or of several that share a cell there already: a design can hold
  // the runs as its groups, and the groups as its runs.
  const namesOf = (cells: readonly Cell[], key: (own: Cell) => string) => {const found = new Map<string, Set<string>>();for (const own of cells) {const at = found.get(key(own)) ?? new Set();found.set(key(own), at.add(JSON.stringify([said(own.id).get("group")?.key, said(own.id).get("second")?.key])));}return found;};
  const names = namesOf([...standing, ...coming], inGroup), held = [...namesOf(standing, inCell)], one = new Map([...names].map(([key, own]) => [key, own.size < 2 || held.some(([at, there]) => at.startsWith(`cell ${key.slice(6)}\u0000`) && own.size <= there.size)]));
  return new Set(coming.filter(own => (mates.has(inCell(own)) || one.get(inGroup(own))) && fits(own)).map(({id}) => id));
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
  // A folder around all images (Fig1, a project) says nothing about the runs: it is called one only where no numbered folders in it may be several.
  const around = shared.stated || !reading.maybeRuns ? shared.run : null;
  const single = reading.units.kind === "single", only = runs.length === 1 ? runs[0].label : null, read = (id: string) => {
    const own = reading.fields.get(id), groupLabel = own && (own.group !== null || own.second !== null) ? group(own) : reading.groups.length || reading.maybeGroups ? null : shared.group;
    return {groupLabel, runLabel: own?.unit ? alike.get(own.unit.label)!.size > 1 && groupLabel ? `${own.unit.label} ${groupLabel}` : own.unit.label : single ? only ?? around : null};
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
  const labelOf = (labels: ReadonlyArray<{id: string; label: string}>, id: string | null) => labels.find(own => own.id === id)?.label;
  // Runs of the design may be the parts of one that the names tell now (BR1 and BR2 of Rep1, since Rep2 came): a further run beside them would count
  // one more than there are. A run that was divided by hand is still there, or its parts are not called as the names call them: then the next one comes as ever.
  const pathsOf = new Map(among.map(({id, paths}) => [id, paths.map(fold)])), calls = (path: string, label: string) => path.split(label).some((before, at, all) => at + 1 < all.length && !/[\p{L}\d]$/u.test(before) && !/^[\p{L}\d]/u.test(all[at + 1]));
  const divided = [...ofRun].some(([label, own]) => {
    const parts = new Map([...new Set(own.map(({run}) => run))].map(run => [run, fold(labelOf(runs, run) ?? "")]));
    return label !== "null" && parts.size > 1 && ![...parts.values()].includes(fold(label)) && [...parts].some(([run, part]) => part && own.every(({id, run: at}) => at !== run || pathsOf.get(id)!.some(path => calls(path, part))));
  });
  for (const field of fields) {
    const {groupLabel, runLabel} = read(field.id);
    if (groupLabel && runLabel) {
      const cell = cellOf(groupLabel, runLabel), [group, run] = standing(`cell ${cell}`, alikes.get(cell), own => `${own.group}\u0000${own.run}`, field.id)?.split("\u0000")
        ?? [standing(`group ${groupLabel}`, ofGroup.get(groupLabel), own => own.group, field.id), standing(`run ${runLabel}`, ofRun.get(runLabel), own => own.run, field.id)];
      // Of several runs that the names do not tell apart nobody knows which one it is.
      if ((single && placed.length || divided) && !run) continue;
      push({fieldId: field.id, runLabel: labelOf(runs, run) ?? runLabel, groupLabel: labelOf(groups, group) ?? groupLabel});
    } else if (runs.length === 1 && groups.length === 1) push({fieldId: field.id, runLabel: runs[0].label, groupLabel: groups[0].label});
  }
  const may = admitted(among, placed.map(({id, group, run}) => ({id, group: labelOf(groups, group) ?? "", run: labelOf(runs, run) ?? ""})), result.map(own => ({id: own.fieldId, group: own.groupLabel, run: own.runLabel})));
  return result.filter(({fieldId}) => may.has(fieldId));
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
