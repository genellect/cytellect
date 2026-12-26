import {EMPTY, idFor, tidy, type Experiment, type ImagePlace, type Kind, type Label} from "./experiment";

/**
 * Two changes of one experiment put together. It is what lets a later step stand beside an earlier one without a word being lost: images
 * that come later beside what was corrected by hand (later-images.ts), a change in one window beside one in another (keeper.ts), and a step
 * that is taken back after others (`undone`).
 */
export interface Merged {
  experiment: Experiment;
  /** A change of `mine` stands where `theirs` had changed the same. */
  over: boolean;
  /** Something of `mine` has no place any more: its image or its group is gone. */
  lost: boolean;
}

const KEYS = {groups: "group_id", levels: "level_id", units: "unit_id"} as const, KINDS = ["groups", "levels", "units"] as const, PLACES = ["group_id", "level_id", "unit_id"] as const;
export const labelsOf = (experiment: Experiment, kind: Kind): readonly Label[] => (kind === "levels" ? experiment.second?.levels : experiment[kind]) ?? [];
const NOWHERE: ImagePlace = {group_id: null, level_id: null, unit_id: null};

/** What is absent, null or empty says the same; the order in which an object was written says nothing. */
export const written = (value: unknown): string => JSON.stringify(value, (_, item) => item && typeof item === "object" && !Array.isArray(item)
  ? Object.fromEntries(Object.entries(item as Record<string, unknown>).filter(([, own]) => own !== null && own !== undefined && !(typeof own === "object" && !Array.isArray(own) && !Object.keys(own).length)).sort(([a], [b]) => a < b ? -1 : 1)) : item ?? null);
/** Whether two experiments say the same of every image and have the same names, in the same order. */
export const sameExperiment = (one: Experiment, other: Experiment) => one === other || written({...EMPTY, ...one}) === written({...EMPTY, ...other});

/** Names in the order of `first`; those that only `other` has stand behind the one that they stand behind there. */
function inOrderOf(first: readonly string[], other: readonly string[]): string[] {
  const order = [...first], known = new Set(first);
  other.forEach((id, at) => {
    if (known.has(id)) return;
    const before = other.slice(0, at).findLast(own => known.has(own));
    order.splice(before === undefined ? 0 : order.indexOf(before) + 1, 0, id);known.add(id);
  });
  return order;
}

/** `mine` and `theirs` were both made from `base`. The place of every image, every name, the order of the groups and each choice stands by
 * itself: what one side changed counts, and where both changed the same, `mine` does. */
export function merged(base: Experiment, mine: Experiment, theirs: Experiment): Merged {
  let over = false, lost = false;
  const pick = <T,>(before: T, own: T, other: T): T => {
    const [b, m, t] = [before, own, other].map(value => written(value ?? null));
    if (m === b) return other;
    if (t !== b && t !== m) over = true;
    return own;
  };
  /** What theirs is called in the end, by its id: as I renamed it, else as they did. */
  const called = (kind: Kind) => {const [b, m] = [base, mine].map(own => new Map(labelsOf(own, kind).map(({id, label}) => [id, label])));return ({id, label}: Label) => b.has(id) && m.has(id) && m.get(id) !== b.get(id) ? m.get(id)! : label;};
  // A name that is new on both sides is one where it is written the same; where it only has the same id, mine gets another one.
  const ids = Object.fromEntries(KINDS.map(kind => {
    const known = new Set(labelsOf(base, kind).map(({id}) => id)), there = labelsOf(theirs, kind), taken = new Set([...there, ...labelsOf(mine, kind), ...labelsOf(base, kind)].map(({id}) => id)), own = new Map<string, string>(), name = called(kind);
    for (const {id, label} of labelsOf(mine, kind)) {
      if (known.has(id)) continue;
      const same = there.find(other => name(other) === label && (kind !== "units" || mine.unit === "run" || other.id === id));
      if (same) own.set(id, same.id);
      else if (there.some(other => other.id === id)) {const next = idFor(label, taken);taken.add(next);own.set(id, next);}
    }
    return [kind, (id: string | null | undefined) => id == null ? null : own.get(id) ?? id];
  })) as Record<Kind, (id: string | null | undefined) => string | null>;
  const placeOf = (place: ImagePlace | undefined): ImagePlace | undefined => place && {group_id: ids.groups(place.group_id), level_id: ids.levels(place.level_id), unit_id: ids.units(place.unit_id)};

  const fields: Record<string, ImagePlace> = {};
  for (const image of new Set([...Object.keys(theirs.fields ?? {}), ...Object.keys(mine.fields ?? {})])) {
    const before = base.fields?.[image], own = placeOf(mine.fields?.[image]), other = theirs.fields?.[image];
    if (before && !own) {if (other && written(other) !== written(before)) fields[image] = other;continue;}
    if (before && !other) {lost ||= written(own) !== written(before);continue;}
    const place = {...NOWHERE};
    for (const key of PLACES) place[key] = before ? pick(before[key] ?? null, own?.[key] ?? null, other?.[key] ?? null) : own?.[key] ?? other?.[key] ?? null;
    fields[image] = place;
  }

  const joined = new Map<string, string>(), labels = Object.fromEntries(KINDS.map(kind => {
    const before = new Map(labelsOf(base, kind).map(label => [label.id, label])), own = new Map(labelsOf(mine, kind).map(label => [ids[kind](label.id)!, {...label, id: ids[kind](label.id)!}])), other = new Map(labelsOf(theirs, kind).map(label => [label.id, label]));
    const [was, here, there] = [before, own, other].map(held => [...held.keys()].filter(id => before.has(id) && own.has(id) && other.has(id)).join("\n")), order = was === here ? inOrderOf([...other.keys()], [...own.keys()]) : inOrderOf([...own.keys()], [...other.keys()]);
    if (was !== here && was !== there && here !== there) over = true;
    const used = new Set(Object.values(fields).map(place => place[KEYS[kind]])), found: Label[] = [];
    for (const id of order) {
      const [b, m, t] = [before.get(id), own.get(id), other.get(id)], renamed = !!b && !!m && m.label !== b.label;
      if (!used.has(id)) {lost ||= renamed;continue;}
      const label = !m || !t ? (m ?? t)! : renamed ? (pick(b.label, m.label, t.label), m) : t, twin = kind === "units" ? undefined : found.find(one => one.label === label.label);
      // Two that were given one name are one: a figure cannot tell them apart.
      if (!twin) {found.push(label);continue;}
      joined.set(`${kind} ${id}`, twin.id);
      for (const place of Object.values(fields)) if (place[KEYS[kind]] === id) place[KEYS[kind]] = twin.id;
    }
    return [kind, found];
  })) as Record<Kind, Label[]>, at = (kind: "groups" | "levels", id: string | null | undefined) => id == null ? null : joined.get(`${kind} ${id}`) ?? id;

  const record = <T,>(key: "stains" | "shifts"): Record<string, T> => {
    const [b, m, t] = [base[key], mine[key], theirs[key]] as Array<Record<string, T> | null | undefined>;
    return Object.fromEntries([...new Set([...Object.keys(t ?? {}), ...Object.keys(m ?? {})])].flatMap(own => {const value = pick(b?.[own] ?? null, m?.[own] ?? null, t?.[own] ?? null);return value === null ? [] : [[own, value]];}));
  };
  const contrasts = mine.contrasts?.map(pair => pair.map(({group_id, level_id}) => ({group_id: ids.groups(group_id), level_id: ids.levels(level_id)}))) ?? null, control = at("groups", pick(base.control_group_id ?? null, ids.groups(mine.control_group_id), theirs.control_group_id ?? null));
  const stains = record<string>("stains"), shifts = record<number>("shifts"), measure = pick(base.measure ?? null, mine.measure ?? null, theirs.measure ?? null), from = pick(base.p_from ?? null, mine.p_from ?? null, theirs.p_from ?? null), pairs = pick(base.contrasts ?? null, contrasts, theirs.contrasts ?? null)?.map(pair => pair.map(({group_id, level_id}) => ({group_id: at("groups", group_id), level_id: at("levels", level_id)})));
  const experiment = tidy({version: EMPTY.version, groups: labels.groups, control_group_id: labels.groups.some(({id}) => id === control) ? control : null,
    second: labels.levels.length ? {label: pick(base.second?.label ?? null, mine.second?.label ?? null, theirs.second?.label ?? null), levels: labels.levels} : null,
    unit: pick(base.unit, mine.unit, theirs.unit), units: labels.units, fields,
    ...Object.keys(stains).length ? {stains} : {}, ...Object.keys(shifts).length ? {shifts} : {}, ...measure ? {measure} : {}, ...from ? {p_from: from} : {}, ...pairs ? {contrasts: pairs} : {}});
  return {experiment, over, lost};
}

/** Takes one step back, whatever has been done or has come since: `before` and `after` are the experiment around that step. */
export const undone = (now: Experiment, before: Experiment, after: Experiment): Experiment => now === after ? before : merged(after, before, now).experiment;
