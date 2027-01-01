import {controlOf} from "../workspace/experiment-reading";
import type {Experiment, Label} from "./experiment";
import {inOrder} from "./group-order";

const natural = new Intl.Collator("ja", {numeric: true, sensitivity: "base"});
const names = (labels: readonly Label[] | null | undefined) => labels?.map(({label}) => label) ?? [];

/** The places in which groups, levels and runs stand when nobody put them otherwise: the control first, doses, times and
 * degrees by their amount, and runs and animals as they count (Rep2, Rep10). */
function standing(experiment: Experiment) {
  const control = experiment.groups.findIndex(({id}) => id === experiment.control_group_id), units = experiment.units ?? [];
  return {groups: inOrder(names(experiment.groups), control < 0 ? null : control), levels: inOrder(names(experiment.second?.levels)),
    units: units.map((_, index) => index).sort((a, b) => natural.compare(units[a].label, units[b].label) || a - b)};
}
const kept = (places: readonly number[]) => places.every((place, index) => place === index);

/**
 * What a change by hand brings with it. A group that came or got another name stands where its name belongs, and is the
 * control where its name says so, as if the names of the files had told it (from-reading.ts). An order or a control that the
 * researcher chose stays as it is.
 */
export function settle(before: Experiment, after: Experiment): Experiment {
  const known = new Set(names(before.groups)), told = after.control_group_id ? null : controlOf(names(after.groups));
  const next = told !== null && !known.has(after.groups[told].label) ? {...after, control_group_id: after.groups[told].id} : after;
  const was = standing(before), now = standing(next), sorted = (labels: readonly Label[], old: readonly number[], places: readonly number[]) => kept(old) && !kept(places) ? places.map(place => labels[place]) : [...labels];
  return {...next, groups: sorted(next.groups, was.groups, now.groups), units: sorted(next.units ?? [], was.units, now.units),
    second: next.second && {...next.second, levels: sorted(next.second.levels, was.levels, now.levels)}};
}
