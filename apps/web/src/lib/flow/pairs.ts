import type {components} from "../generated";
import {columnKey, type Experiment} from "./experiment";
import type {Live} from "./figure";

/** A group of the figure by its ids, as the API names it. */
export type Compared = components["schemas"]["ComparedGroup"];
/** A difference a − b as [a, b]. */
export type Pair = readonly Compared[];

const key = ({group_id, level_id}: Compared) => columnKey(group_id, level_id);
const holds = (pair: Pair, group: Compared) => pair.some(own => key(own) === key(group));

/** The differences that the figure shows: those that the researcher chose, or those that follow from the control. ``groups``: the
 * groups of the answer, in the order of the figure. */
export function pairsOf(experiment: Experiment, live: Live, groups: ReadonlyArray<Compared & {condition: string}>): Pair[] {
  const named = new Map(groups.map(group => [group.condition, group]));
  return experiment.contrasts ?? live.changes.flatMap(({group_a, group_b}) => {const a = named.get(group_a), b = named.get(group_b);return a && b ? [[a, b]] : [];});
}

/** With these differences, each once, in the order of the figure. Each is seen from the control, else from the group further left. */
function withPairs(experiment: Experiment, pairs: readonly Pair[], groups: readonly Compared[]): Experiment {
  const place = new Map(groups.map((group, index) => [key(group), index])), at = (group: Compared) => place.get(key(group)) ?? -1;
  const control = ({group_id}: Compared) => !!group_id && group_id === experiment.control_group_id;
  const seen = pairs.map(([one, other]) => (control(one) === control(other) ? at(one) < at(other) : control(one)) ? [other, one] : [one, other]).sort(([a, b], [c, d]) => at(b) - at(d) || at(a) - at(c));
  return {...experiment, contrasts: seen.map(pair => pair.map(({group_id, level_id}) => ({group_id: group_id ?? null, level_id: level_id ?? null})))};
}

/** Two groups are compared, or no longer when they were. */
export function togglePair(experiment: Experiment, now: readonly Pair[], one: Compared, other: Compared, groups: readonly Compared[]): Experiment {
  if (key(one) === key(other)) return experiment;
  const rest = now.filter(pair => !(holds(pair, one) && holds(pair, other)));
  return withPairs(experiment, rest.length < now.length ? rest : [...now, [one, other]], groups);
}

/** Every group with every other one. */
export const allPairs = (experiment: Experiment, groups: readonly Compared[]): Experiment =>
  withPairs(experiment, groups.flatMap((one, index) => groups.slice(index + 1).map(other => [one, other])), groups);

/** The comparison with the control again. */
export const withoutPairs = (experiment: Experiment): Experiment => experiment.contrasts ? {...experiment, contrasts: null} : experiment;
