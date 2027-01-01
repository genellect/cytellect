import type {components} from "../generated";
import {settle} from "./settle";

/**
 * The experiment of the screen: which image is in which group, and in which run or animal (experiment design 2.0.0,
 * docs/methods.md). Everything here moves images and names; what counts for n and what is compared with what is decided
 * by the API alone (cytellect_analysis.experiment_layout).
 */
export type Experiment = components["schemas"]["ExperimentLayout"];
export type Label = components["schemas"]["ExperimentLabel"];
export type ImagePlace = components["schemas"]["ImagePlace"];
/** What of an image's place changes: the id of a group, level or run, or null for "not known". */
export type Move = Partial<ImagePlace>;
export type Kind = "groups" | "levels" | "units";

export const EMPTY: Experiment = {version: "2.0.0", groups: [], control_group_id: null, second: null, unit: "run", units: [], fields: {}};
export const NAME_LIMIT = 80;

const KEYS = {groups: "group_id", levels: "level_id", units: "unit_id"} as const;
const labelsOf = (experiment: Experiment, kind: Kind): Label[] => kind === "levels" ? experiment.second?.levels ?? [] : experiment[kind] ?? [];
const withLabels = (experiment: Experiment, kind: Kind, labels: Label[]): Experiment =>
  kind === "levels" ? {...experiment, second: {label: experiment.second?.label ?? null, levels: labels}} : {...experiment, [kind]: labels};
const places = (experiment: Experiment): Array<[string, ImagePlace]> => Object.entries(experiment.fields ?? {});

/** A name as it can be saved: without blanks around it, without control characters, not longer than the limit, and in the one form that the
 * API keeps (a folder of a Mac and one of Windows look alike and differ in their bytes). */
export const nameOf = (text: string) => [...text.normalize("NFC").replace(/[\u0000-\u001f\ud800-\udfff]+/gu, " ").replace(/\s+/g, " ").trim()].slice(0, NAME_LIMIT).join("").trim();

/** An identifier of its own for a new name; it means nothing beyond that. */
export function idFor(label: string, taken: ReadonlySet<string>): string {
  const base = label.replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "item";
  let id = base;
  for (let index = 2; taken.has(id); index++) id = `${base}-${index}`;
  return id;
}
const idsOf = (labels: readonly Label[]) => new Set(labels.map(({id}) => id));

/** The groups in which images stand, as the figure has them. */
const standing = (experiment: Experiment) => {
  const own = places(experiment).map(([, place]) => place), grouped = own.some(({group_id}) => group_id), leveled = own.some(({group_id, level_id}) => level_id && (group_id || !grouped));
  return new Set(own.map(({group_id, level_id}) => columnKey(grouped ? group_id : null, leveled ? level_id : null)));
};
/** The differences that the researcher chose, as long as both groups are in the figure. When none is left, those with the control
 * are shown again. */
const chosen = (experiment: Experiment): Experiment => {
  if (!experiment.contrasts?.length) return experiment;
  const held = standing(experiment), left = experiment.contrasts.filter(pair => pair.every(({group_id, level_id}) => held.has(columnKey(group_id, level_id))));
  return left.length === experiment.contrasts.length ? experiment : {...experiment, contrasts: left.length ? left : null};
};

/** Names that no image has any more are gone, and one level alone tells nothing apart. */
export function tidy(experiment: Experiment): Experiment {
  const held = (kind: Kind) => new Set(places(experiment).map(([, place]) => place[KEYS[kind]]));
  const kept = (kind: Kind) => {const own = held(kind);return labelsOf(experiment, kind).filter(({id}) => own.has(id));};
  const groups = kept("groups"), levels = kept("levels");
  const second = experiment.second && levels.length > 1 ? {...experiment.second, levels} : null;
  return chosen({...experiment, groups, units: kept("units"), second,
    control_group_id: groups.some(({id}) => id === experiment.control_group_id) ? experiment.control_group_id : null,
    fields: second ? experiment.fields : Object.fromEntries(places(experiment).map(([id, place]) => [id, {...place, level_id: null}]))});
}

/** Gives images another group, level or run. */
export function move(experiment: Experiment, images: readonly string[], to: Move): Experiment {
  const fields = {...experiment.fields};
  for (const id of images) fields[id] = {group_id: null, level_id: null, unit_id: null, ...fields[id], ...to};
  return tidy({...experiment, fields});
}

/** Gives images a group, level or run of this name: the one that has it, or a new one. */
export function moveTo(experiment: Experiment, images: readonly string[], kind: Kind, text: string): Experiment {
  const label = nameOf(text), labels = labelsOf(experiment, kind), found = labels.find(own => own.label === label);
  if (!label || !images.length) return experiment;
  const own = found ?? {id: idFor(label, idsOf(labels)), label};
  return settle(experiment, move(found ? experiment : withLabels(experiment, kind, [...labels, own]), images, {[KEYS[kind]]: own.id}));
}

/** The differences after a group or a level went into another one: each once, and none with itself. */
function joinedPairs(pairs: NonNullable<Experiment["contrasts"]>, kind: Kind, from: string, to: string): NonNullable<Experiment["contrasts"]> {
  const moved = kind === "units" ? pairs : pairs.map(pair => pair.map(own => own[KEYS[kind]] === from ? {...own, [KEYS[kind]]: to} : own));
  const between = moved.map(pair => pair.map(({group_id, level_id}) => columnKey(group_id, level_id)).sort());
  return moved.filter((_, index) => between[index][0] !== between[index][1] && between.findIndex(own => own.join(" ") === between[index].join(" ")) === index);
}

/** Writes a name anew. The name of another group or run joins both. */
export function rename(experiment: Experiment, kind: Kind, id: string, text: string): Experiment {
  const label = nameOf(text), labels = labelsOf(experiment, kind);
  if (!label || labels.find(own => own.id === id)?.label === label) return experiment;
  const other = labels.find(own => own.label === label && own.id !== id && (kind !== "units" || experiment.unit === "run" || sharesGroup(experiment, own.id, id)));
  if (other) {
    return tidy({...experiment, ...(experiment.contrasts ? {contrasts: joinedPairs(experiment.contrasts, kind, id, other.id)} : {}), control_group_id: kind === "groups" && experiment.control_group_id === id ? other.id : experiment.control_group_id,
      fields: Object.fromEntries(places(experiment).map(([image, place]) => [image, place[KEYS[kind]] === id ? {...place, [KEYS[kind]]: other.id} : place]))});
  }
  return settle(experiment, withLabels(experiment, kind, labels.map(own => own.id === id ? {id, label} : own)));
}
/** Animals are numbered anew in every group: two of one name are the same only within a group. */
const sharesGroup = (experiment: Experiment, a: string, b: string) => {
  const groups = (unit: string) => new Set(places(experiment).filter(([, place]) => place.unit_id === unit).map(([, place]) => `${place.group_id} ${place.level_id}`));
  const first = groups(a);
  return [...groups(b)].some(group => first.has(group));
};

/** Images that are one run or one animal together. */
export function together(experiment: Experiment, images: readonly string[], unit: Experiment["unit"], text: string): Experiment {
  return moveTo({...experiment, unit}, images, "units", text);
}

/** Every image an animal of its own, numbered within its group. */
export function apart(experiment: Experiment, images: readonly string[]): Experiment {
  const units = [...experiment.units ?? []], taken = idsOf(units), fields = {...experiment.fields}, count = new Map<string, number>();
  let next = units.length;
  for (const id of images) {
    const place = fields[id] ?? {group_id: null, level_id: null, unit_id: null}, group = `${place.group_id} ${place.level_id}`, number = (count.get(group) ?? 0) + 1;
    count.set(group, number);
    let own = `image-${++next}`;
    while (taken.has(own)) own = `image-${++next}`;
    units.push({id: own, label: `${number}`});
    fields[id] = {...place, unit_id: own};
  }
  return tidy({...experiment, unit: "animal", units, fields});
}

/** What the others are compared with. It stands in front of them, unless the researcher put the groups in an order of their own. */
export const setControl = (experiment: Experiment, group: string | null): Experiment => {const next = {...experiment, control_group_id: group};return group ? settle(experiment, next) : next;};
/** Puts a group in front of another one, or last. */
export function putBefore(experiment: Experiment, group: string, before: string | null): Experiment {
  const own = experiment.groups.find(({id}) => id === group);
  if (!own || group === before) return experiment;
  const others = experiment.groups.filter(({id}) => id !== group), at = before === null ? others.length : others.findIndex(({id}) => id === before);
  return {...experiment, groups: [...others.slice(0, at), own, ...others.slice(at)]};
}

/** Puts a group one place to the left (-1) or right (1) among those that hold images. */
export function shift(experiment: Experiment, group: string, step: -1 | 1): Experiment {
  const held = new Set(places(experiment).map(([, {group_id}]) => group_id)), shown = experiment.groups.map(({id}) => id).filter(id => held.has(id)), at = shown.indexOf(group), to = at + step;
  if (at < 0 || to < 0 || to >= shown.length) return experiment;
  return putBefore(experiment, group, step < 0 ? shown[to] : shown[to + 1] ?? null);
}

/** What the researcher calls a stain. Without words of theirs it has the name of the file again. */
export function nameStain(experiment: Experiment, stain: string, text: string): Experiment {
  const label = nameOf(text), {[stain]: before, ...others} = experiment.stains ?? {};
  return label === (before ?? "") ? experiment : {...experiment, stains: label ? {...others, [stain]: label} : others};
}

/** How far the limit of the positive nuclei of a stain is moved: 0 is where the calculation puts it. */
export function shiftLimit(experiment: Experiment, stain: string, shift: number): Experiment {
  const {[stain]: before = 0, ...others} = experiment.shifts ?? {}, own = Math.round(shift * 100) / 100;
  return own === before ? experiment : {...experiment, shifts: own ? {...others, [stain]: own} : others};
}

/** The part of an experiment that is about these images. While others are still to come, their places are shown, and the API knows nothing of
 * them yet. */
export const ofImages = (experiment: Experiment, images: ReadonlySet<string>): Experiment => Object.keys(experiment.fields ?? {}).every(id => images.has(id)) ? experiment
  : {...experiment, fields: Object.fromEntries(places(experiment).filter(([id]) => images.has(id)))};

/** A column of the images: a group, in one level when there is a further difference. */
export interface Column {key: string; group: Label; level: Label | null; control: boolean}
export interface Stack {unit: Label | null; images: string[]}
export interface Grid {
  columns: Column[];
  /** The runs side by side, one row each: what was done together stands together. Null when no run or animal holds several groups. */
  rows: Array<{unit: Label | null; cells: string[][]}> | null;
  /** Without rows, the animals of every column one below the other. */
  stacks: Stack[][];
  /** Images whose group is not known. */
  loose: string[];
}
/** Ids hold neither blanks nor slashes. */
export const columnKey = (group: string | null | undefined, level: string | null | undefined) => level ? `${level}/${group ?? ""}` : group ?? "";

/** The images by group and run. `images` are in the order in which they are shown. What no image has yet, a group or a level,
 * does not count, as in the comparison (experiment_layout.py): levels alone are the columns, and without either there are none. */
export function gridOf(experiment: Experiment, images: readonly string[]): Grid {
  const placed = Object.values(experiment.fields ?? {}), grouped = placed.some(({group_id}) => group_id), leveled = placed.some(({group_id, level_id}) => level_id && (group_id || !grouped));
  const levels: Array<Label | null> = leveled ? experiment.second?.levels ?? [] : [null], place = (id: string) => experiment.fields?.[id];
  const columns: Column[] = grouped ? levels.flatMap(level => experiment.groups.map(group => ({key: columnKey(group.id, level?.id), group, level, control: group.id === experiment.control_group_id})))
    : levels.flatMap(level => level ? [{key: columnKey(null, level.id), group: level, level: null, control: false}] : []);
  const cells = new Map<string, string[]>(), loose: string[] = [];
  for (const id of images) {
    const own = place(id), group = grouped ? own?.group_id : null, level = leveled ? own?.level_id : null;
    if (!own || grouped && !group || leveled && !level || !grouped && !leveled) {loose.push(id);continue;}
    const key = `${columnKey(group, level)} ${own.unit_id ?? ""}`, cell = cells.get(key);
    if (cell) cell.push(id);else cells.set(key, [id]);
  }
  const filled = new Set([...cells.keys()].map(key => key.slice(0, key.indexOf(" "))));
  const shown = columns.filter(({key}) => filled.has(key)), units = [...experiment.units ?? [], null];
  const byUnit = units.map(unit => ({unit, cells: shown.map(({key}) => cells.get(`${key} ${unit?.id ?? ""}`) ?? [])})).filter(row => row.cells.some(cell => cell.length));
  const several = byUnit.some(row => row.unit && row.cells.filter(cell => cell.length).length > 1);
  return {columns: shown, loose, rows: several || experiment.unit === "run" || shown.length < 2 ? byUnit : null,
    stacks: shown.map((_, column) => byUnit.map(({unit, cells: own}) => ({unit, images: own[column]})).filter(stack => stack.images.length))};
}
