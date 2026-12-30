/** Where picked images can be moved in one step: to a run or a group that is there, or to a new one that is called like the mark by which they were
 * picked (0523), or as their names call it. What is not named stays: images that change their run keep their group. */
import type {UnusedMarks} from "./assignment-suggestions";
import {addRun, assignEach, expandToPair, labelProblem, renameGroup, unassignFields, type ExperimentDesign} from "./experiment-design";

export interface MoveTarget {key: string; kind: "run" | "group" | "both" | "out"; label: string; apply: () => ExperimentDesign}
const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

/** The marks of one place that make up exactly these images, each with its own. */
function marksOfAll(ids: readonly string[], unused: readonly UnusedMarks[]): Array<{mark: string; ids: string[]}> {
  const chosen = new Set(ids);
  for (const {marks} of unused) {
    const own = marks.filter(({ids: held}) => held.every(id => chosen.has(id)));
    if (own.length && own.reduce((sum, {ids: held}) => sum + held.length, 0) === chosen.size) return own;
  }
  return [];
}
/** The design with a run of this name for each part of the images: the one that is there, or a new one. */
function inRuns(design: ExperimentDesign, parts: ReadonlyArray<{label: string; ids: readonly string[]}>): ExperimentDesign {
  let next = design;
  for (const {label} of parts) if (!(next.runs ?? []).some(run => same(run.label, label))) next = addRun(next, {label});
  return assignEach(next, parts.flatMap(({label, ids}) => {const run = next.runs!.find(own => same(own.label, label))!.id;return ids.map(id => [id, {run_id: run, group_id: next.fields![id].group_id, sample: next.fields![id].sample ?? null}] as const);}));
}
/** The names of groups that nobody has named yet (`emptyDesign`). */
const UNNAMED = /^(?:対照|処理|群 \d+)$/;
/** The design with a new group of this name, where it can hold one: a design of one group gets its second, and one of two takes the place of the one
 * that these images leave, or of an empty one without a name of its own. An empty group that the researcher named waits for its images. */
export function withGroup(design: ExperimentDesign, label: string, moved: ReadonlySet<string> = new Set()): {design: ExperimentDesign; id: string} | null {
  if (labelProblem(label) || design.groups.some(group => same(group.label, label))) return null;
  if (design.layout === "single") {const next = expandToPair(design, label);return {design: next, id: next.groups.at(-1)!.id};}
  const held = new Set(Object.entries(design.fields ?? {}).flatMap(([id, {group_id}]) => moved.has(id) ? [] : [group_id])), left = new Set([...moved].map(id => design.fields?.[id]?.group_id)), empty = design.groups.find(({id, label: own}) => !held.has(id) && (left.has(id) || UNNAMED.test(own)));
  return empty ? {design: renameGroup(design, empty.id, label), id: empty.id} : null;
}

export function placesFor(design: ExperimentDesign, ids: readonly string[], unused: readonly UnusedMarks[]): MoveTarget[] {
  if (!ids.length) return [];
  const runs = design.runs ?? [], {groups} = design, sampleOf = (id: string) => design.fields?.[id]?.sample ?? null, marks = marksOfAll(ids, unused), targets: MoveTarget[] = [];
  const known = (label: string) => runs.some(run => same(run.label, label)), usable = marks.length > 0 && marks.every(({mark}) => !labelProblem(mark)) && !marks.every(({mark}) => known(mark));
  let count = runs.length + 1;while (known(`実験回 ${count}`)) count++;
  const parts = usable ? marks.map(({mark, ids: own}) => ({label: mark, ids: own})) : [{label: `実験回 ${count}`, ids}];
  const offer = (key: string, own: typeof parts) => {const names = own.map(({label}) => label);targets.push({key, kind: "run", label: `新しい実験回：${names.length < 5 ? names.join("、") : `${names.slice(0, 3).join("、")} など ${names.length}`}`, apply: () => inRuns(design, own)});};
  // Images of several runs stay apart by them: P2 of N=1 and P2 of N=2 are two runs before they are one.
  const chosen = new Set(ids), from = runs.filter(run => ids.some(id => design.fields![id].run_id === run.id)), split = from.flatMap(run => parts.flatMap(({label, ids: own}) => {const theirs = own.filter(id => design.fields![id].run_id === run.id);return theirs.length ? [{label: `${run.label} ${usable ? label : "2"}`, ids: theirs}] : [];}));
  const remain = Object.entries(design.fields ?? {}).some(([id, {run_id}]) => !chosen.has(id) && from.some(run => run.id === run_id));
  if (from.length > 1 && (remain || parts.length > 1) && split.every(({label}) => !labelProblem(label) && !known(label))) offer("run each", split);
  offer("run new", parts);
  for (const run of runs) if (ids.some(id => design.fields![id].run_id !== run.id)) targets.push({key: `run ${run.id}`, kind: "run", label: run.label, apply: () => inRuns(design, [{label: run.label, ids}])});
  const into = (next: ExperimentDesign, group: string, run?: string) => assignEach(next, ids.map(id => [id, {group_id: group, run_id: run ?? design.fields![id].run_id, sample: sampleOf(id)}] as const));
  const name = marks.length === 1 && !labelProblem(marks[0].mark) ? marks[0].mark : `群 ${groups.length + 1}`, made = withGroup(design, name, new Set(ids));
  if (made) targets.push({key: "group new", kind: "group", label: `新しい群：${name}`, apply: () => into(made.design, made.id)});
  for (const group of groups) if (ids.some(id => design.fields![id].group_id !== group.id)) targets.push({key: `group ${group.id}`, kind: "group", label: group.label, apply: () => into(design, group.id)});
  if (runs.length > 1 && groups.length > 1) for (const run of runs) for (const group of groups) targets.push({key: `both ${run.id} ${group.id}`, kind: "both", label: `${run.label} · ${group.label}`, apply: () => into(design, group.id, run.id)});
  targets.push({key: "out", kind: "out", label: "割り当てを外す", apply: () => unassignFields(design, ids)});
  return targets;
}
