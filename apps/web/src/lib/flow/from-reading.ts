import type {ExperimentReading} from "../workspace/experiment-reading";
import {EMPTY, idFor, nameOf, type Experiment, type ImagePlace, type Label} from "./experiment";
import {inOrder} from "./group-order";

const natural = new Intl.Collator("ja", {numeric: true, sensitivity: "base"});
/** Runs and animals have no order of their own that anybody chose: they stand as their names count (Rep1, Rep2, Rep10). */
export const counted = (units: readonly Label[]): Label[] => [...units].sort((a, b) => natural.compare(a.label, b.label));

/** Names that get an id each. `same`: two that are written alike are one. */
export function naming(known: readonly Label[] = []) {
  const labels = [...known], taken = new Set(known.map(({id}) => id)), given = new Map<string, string>();
  return {labels, find(key: string, text: string, {same = true, read}: {same?: boolean; read?: Label["read_from"]} = {}): string {
    const own = given.get(key) ?? (same ? labels.find(({label}) => label === nameOf(text))?.id : undefined), id = own ?? idFor(text, taken);
    if (!own) {taken.add(id);labels.push({id, label: nameOf(text), ...read ? {read_from: read} : {}});}
    given.set(key, id);
    return id;
  }};
}

/** The experiment that the names of the images tell (experiment-reading.ts), in the form in which it is corrected and saved: the control
 * first, the other groups by dose, time or degree where their names tell it. */
export function fromReading(reading: ExperimentReading): Experiment {
  const unit = reading.units.kind === "animal" ? "animal" : "run", groups = naming(), levels = naming(), units = naming(), second = reading.second.length > 1, groupIds: string[] = [], levelIds: string[] = [], fields: Record<string, ImagePlace> = {};
  for (const index of inOrder(reading.groups, reading.control)) groupIds[index] = groups.find(`${index}`, reading.groups[index]);
  if (second) for (const index of inOrder(reading.second)) levelIds[index] = levels.find(`${index}`, reading.second[index]);
  for (const [id, own] of reading.fields) fields[id] = {group_id: own.group === null ? null : groupIds[own.group], level_id: own.second === null || !second ? null : levelIds[own.second],
    // Animals are numbered anew in every group: one of the same name is another one.
    unit_id: own.unit && units.find(own.unit.id, own.unit.label, {same: unit === "run", read: {place: own.unit.source.place, text: own.unit.source.text.slice(0, 200)}})};
  return {...EMPTY, groups: groups.labels, units: counted(units.labels), fields, unit, second: second ? {label: null, levels: levels.labels} : null, control_group_id: reading.control === null ? null : groupIds[reading.control]};
}
