import type {ExperimentReading} from "../workspace/experiment-reading";
import {EMPTY, idFor, nameOf, type Experiment, type ImagePlace, type Label} from "./experiment";
import {inOrder} from "./group-order";

const natural = new Intl.Collator("ja", {numeric: true, sensitivity: "base"});

/** The names of the screen for the names of the reading: those of the images placed before, whatever they are called now,
 * else one that is written the same, else a new one. */
function naming(known: readonly Label[]) {
  const labels = [...known], taken = new Set(known.map(({id}) => id)), votes = new Map<string, Map<string, number>>(), given = new Map<string, string>();
  return {labels,
    /** An image placed before under ``id`` is called ``key`` by the reading. */
    placed(key: string, id: string) {const own = votes.get(key) ?? new Map<string, number>();own.set(id, (own.get(id) ?? 0) + 1);votes.set(key, own);},
    find(key: string, text: string, {same = true, read}: {same?: boolean; read?: Label["read_from"]} = {}): string {
      const most = given.get(key) ?? [...votes.get(key) ?? []].sort((a, b) => b[1] - a[1])[0]?.[0] ?? (same ? labels.find(({label}) => label === nameOf(text))?.id : undefined);
      const id = most ?? idFor(text, taken);
      if (!most) {taken.add(id);labels.push({id, label: nameOf(text), ...read ? {read_from: read} : {}});}
      given.set(key, id);
      return id;
    }};
}

/**
 * The experiment that the names of the images tell (experiment-reading.ts), in the form in which it is corrected and
 * saved. Images added later are put beside those that are there: names that the researcher wrote anew and images that
 * they moved stay as they are.
 */
export function fromReading(reading: ExperimentReading, before: Experiment = EMPTY): Experiment {
  const fields: Record<string, ImagePlace> = {...before.fields}, first = !Object.keys(fields).length, unit = first ? reading.units.kind === "animal" ? "animal" : "run" : before.unit;
  const groups = naming(before.groups), levels = naming(before.second?.levels ?? []), units = naming(before.units ?? []), second = reading.second.length > 1;
  for (const [id, own] of reading.fields) {
    const place = fields[id];
    if (place && own.group !== null && place.group_id) groups.placed(`${own.group}`, place.group_id);
    if (place && own.second !== null && place.level_id) levels.placed(`${own.second}`, place.level_id);
    if (place && own.unit && place.unit_id) units.placed(own.unit.id, place.unit_id);
  }
  // The control first, the others by dose, time or degree where their names tell it.
  const groupIds: string[] = [], levelIds: string[] = [];
  for (const index of inOrder(reading.groups, reading.control)) groupIds[index] = groups.find(`${index}`, reading.groups[index]);
  if (second) for (const index of inOrder(reading.second)) levelIds[index] = levels.find(`${index}`, reading.second[index]);
  const level = (own: number | null) => own === null || !second ? null : levelIds[own];
  for (const [id, own] of reading.fields) {
    // The further difference came with the new images: those placed before stand on one of its sides as well.
    if (fields[id]) {if (!before.second && second) fields[id] = {...fields[id], level_id: level(own.second)};continue;}
    // Animals are numbered anew in every group: one of the same name is another one.
    fields[id] = {group_id: own.group === null ? null : groupIds[own.group], level_id: level(own.second),
      unit_id: own.unit && units.find(own.unit.id, own.unit.label, {same: unit === "run", read: {place: own.unit.source.place, text: own.unit.source.text.slice(0, 200)}})};
  }
  // Runs and animals have no order of their own that anybody chose: they stand as their names count (Rep1, Rep2, Rep10).
  return {...before, groups: groups.labels, units: units.labels.sort((a, b) => natural.compare(a.label, b.label)), fields, unit,
    second: levels.labels.length > 1 ? {label: before.second?.label ?? null, levels: levels.labels} : null,
    control_group_id: before.control_group_id ?? (first && reading.control !== null ? groupIds[reading.control] : null)};
}
