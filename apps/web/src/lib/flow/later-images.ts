import {asBefore, divideBy, runsByDate} from "./divisions";
import {EMPTY, idFor, type Experiment, type ImagePlace, type Kind, type Label} from "./experiment";
import {fromReading} from "./from-reading";
import {inOneTree, readNames, type NamedImage} from "./image-names";
import {labelsOf, merged} from "./merge";

/**
 * Images that come later, a run a week after the other, give the experiment that they would have given if all had been chosen at once: the
 * names are compared with each other, and what a part of them does not tell (one date alone, one group alone) the whole does. What the
 * researcher has given stays: it is what differs from what the names had told of the images that were there.
 */
export function withImages(images: readonly NamedImage[], before: Experiment): Experiment {
  const tree = inOneTree(images), known = before.fields ?? {}, there = tree.filter(({id}) => known[id]), old = there.map(({id}) => id);
  const then = inIdsOf(before, told(there)), all = inIdsOf(then, told(tree), before), now = tellsAsMuch(all, then, old) ? all : added(then, all, old);
  const {experiment} = merged(then, before, countedAlike(now, before, old));
  return asBefore(experiment, tree, readNames(tree), new Set(tree.map(({id}) => id).filter(id => !known[id])));
}

/** What the names, and the days in the files, tell of these images. */
export function told(images: readonly NamedImage[]): Experiment {
  if (!images.length) return EMPTY;
  const reading = readNames(images), experiment = fromReading(reading), runs = runsByDate(reading, images);
  return runs ? divideBy(experiment, runs, [...runs.parts.keys()]) : experiment;
}

const KEYS = {groups: "group_id", levels: "level_id", units: "unit_id"} as const, ids = (labels: readonly Label[]) => labels.map(({id}) => id);
/** The same experiment with the ids that the groups, levels and runs of `known` have: a group that was renamed is still the one that the
 * names call otherwise. `taken`: ids that stand for something else there. */
function inIdsOf(known: Experiment, own: Experiment, taken: Experiment = known): Experiment {
  const renamed = (kind: Kind): Map<string, string> => {
    const labels = labelsOf(own, kind), there = labelsOf(known, kind), key = KEYS[kind], given = new Map<string, string>(), used = new Set([...ids(there), ...ids(labelsOf(taken, kind))]), count = new Map(labels.map(({id}) => [id, new Map<string | null, number>()]));
    for (const [image, place] of Object.entries(own.fields ?? {})) {
      const id = place[key], before = known.fields?.[image];
      if (id && before) {const held = count.get(id)!, other = before[key] ?? null;held.set(other, (held.get(other) ?? 0) + 1);}
    }
    // Images that all went to one place: their name was written like another one, and those that come later go there as well.
    for (const [id, held] of count) {const [[other, images] = [null, 0], ...more] = held;if (other && !more.length && images > 1) given.set(id, other);}
    const free = () => {const gone = new Set(given.values());return there.filter(({id}) => !gone.has(id));};
    if (kind !== "units" || own.unit === "run") for (const {id, label} of labels) if (!given.has(id)) {const same = free().find(other => other.label === label);if (same) given.set(id, same.id);}
    for (const [id, other] of [...count].flatMap(([id, held]) => [...held].map(([other, images]) => ({id, other, images}))).sort((a, b) => b.images - a.images).map(({id, other}) => [id, other] as const)) if (other && !given.has(id) && free().some(label => label.id === other)) given.set(id, other);
    for (const {id, label} of labels) if (!given.has(id)) {const next = used.has(id) ? idFor(label, used) : id;used.add(next);given.set(id, next);}
    return given;
  };
  const [groups, levels, units] = (["groups", "levels", "units"] as const).map(renamed), to = (map: Map<string, string>, id: string | null | undefined) => id == null ? null : map.get(id)!;
  // Several names that mean one group now stand once.
  const once = (labels: readonly Label[], map: Map<string, string>) => [...new Map(labels.map(label => [map.get(label.id)!, {...label, id: map.get(label.id)!}] as const).reverse()).values()].reverse();
  return {...own, groups: once(own.groups, groups), units: once(own.units ?? [], units), second: own.second && {...own.second, levels: once(own.second.levels, levels)}, control_group_id: to(groups, own.control_group_id),
    fields: Object.fromEntries(Object.entries(own.fields ?? {}).map(([image, place]) => [image, {group_id: to(groups, place.group_id), level_id: to(levels, place.level_id), unit_id: to(units, place.unit_id)}]))};
}

const cellOf = (place: ImagePlace | undefined) => `${place?.level_id ?? ""} ${place?.group_id ?? ""}`;
/** Whether the names of all images still tell apart what those of the images before did. A file that is called otherwise must not take the
 * groups of a finished figure away. */
function tellsAsMuch(now: Experiment, then: Experiment, images: readonly string[]): boolean {
  const cells = new Map<string, string>(), runs = new Map<string, string>();
  return images.every(image => {
    const [a, b] = [now.fields?.[image], then.fields?.[image]], cell = cells.get(cellOf(a)) ?? cellOf(b), run = a?.unit_id ? runs.get(a.unit_id) ?? b?.unit_id ?? "" : "";
    cells.set(cellOf(a), cell);if (a?.unit_id) runs.set(a.unit_id, run);
    return cell === cellOf(b) && run === (b?.unit_id ?? run) && !(b?.unit_id && !a?.unit_id) && !(b?.group_id && !a?.group_id);
  });
}
/** The images before as they were told then, with what nothing said of them, and the new ones beside them. */
function added(then: Experiment, now: Experiment, images: readonly string[]): Experiment {
  const fields: Record<string, ImagePlace> = {...now.fields};
  for (const image of images) {const [a, b] = [then.fields![image], now.fields?.[image]];fields[image] = {group_id: a.group_id ?? b?.group_id ?? null, level_id: a.level_id ?? b?.level_id ?? null, unit_id: a.unit_id ?? b?.unit_id ?? null};}
  const both = (kind: Kind) => [...labelsOf(then, kind), ...labelsOf(now, kind).filter(({id}) => !ids(labelsOf(then, kind)).includes(id))], levels = both("levels");
  return {...now, groups: both("groups"), units: both("units"), second: levels.length ? {label: null, levels} : null, control_group_id: then.control_group_id ?? now.control_group_id, fields};
}
/** What n counts was decided with the first run or animal: images that come later do not turn runs into animals. */
function countedAlike(now: Experiment, before: Experiment, images: readonly string[]): Experiment {
  if (now.unit === before.unit || !images.some(image => before.fields![image].unit_id)) return now;
  return {...now, unit: before.unit, units: labelsOf(before, "units") as Label[], fields: Object.fromEntries(Object.entries(now.fields ?? {}).map(([image, place]) => [image, {...place, unit_id: before.fields?.[image]?.unit_id ?? null}]))};
}
