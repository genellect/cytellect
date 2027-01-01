import {crossed, numbered} from "../workspace/experiment-columns";
import {oppositeOf, type ExperimentReading} from "../workspace/experiment-reading";
import {EMPTY, idFor, nameOf, tidy, type Experiment, type ImagePlace, type Label} from "./experiment";
import {settle} from "./settle";
import {divide, type Division, type Table, type Use} from "./table";

/** What a table made of an experiment: kept with the experiment that came of it. What the screen says about the table goes with the next
 * change and comes back with 「1 つ戻す」. */
export interface Divided {table: Table; uses: readonly Use[]; division: Division; /** The experiment before the table came. */ before: Experiment}
const known = new WeakMap<Experiment, Divided>();
export const dividedBy = (experiment: Experiment): Divided | null => known.get(experiment) ?? null;

/** Labels that go on: a group that is there under this name is the same, any other is new, with the cell that it was read from. */
function naming(before: readonly Label[]) {
  const labels = [...before], taken = new Set(before.map(({id}) => id));
  const add = (label: string, read: string): string => {const id = idFor(label, taken);taken.add(id);labels.push({id, label, read_from: {place: "table", text: [...read].slice(0, 200).join("")}});return id;};
  return {labels, add, find: (text: string) => {const label = nameOf(text);return labels.find(own => own.label === label)?.id ?? add(label, text);}};
}
/** Two groups whose names are the same in the first 80 characters are told apart by a number. */
function fitted(texts: readonly string[]): string[] {
  const names = texts.map(nameOf);
  return names.map((name, at) => {const same = names.slice(0, at).filter(own => own === name).length;return same ? `${[...name].slice(0, 74).join("")} (${same + 1})` : name;});
}

/**
 * The experiment as a table divides it. What the table says goes before what the names or the researcher had said of the same images:
 * their groups where it has groups, their runs where it has runs. Images that it does not name stay as they are.
 */
export function divided(before: Experiment, table: Table, uses: readonly Use[] = table.uses): Experiment {
  const division = divide(table, uses), {units: counted, places} = division, groups = naming(before.groups), levels = naming(before.second?.levels ?? []), units = naming(before.units ?? []), grouped = division.groups.length > 0;
  const groupIds = fitted(division.groups).map(groups.find), levelIds = fitted(division.levels).map(levels.find), unitIds = new Map<string, string>(), fields: Record<string, ImagePlace> = {...before.fields};
  // Animals are numbered anew in every group: one of the same name is another one.
  const unit = (key: string) => {
    const own = unitIds.get(key) ?? (counted!.kind === "run" ? units.find(counted!.labels.get(key)!) : units.add(nameOf(counted!.labels.get(key)!), counted!.labels.get(key)!));
    unitIds.set(key, own);return own;
  };
  for (const [id, {group, level, unit: counts}] of places) {
    const place = fields[id] ?? {group_id: null, level_id: null, unit_id: null};
    fields[id] = {group_id: grouped ? group === null ? null : groupIds[group] : place.group_id, level_id: grouped ? level === null ? null : levelIds[level] : place.level_id, unit_id: counted ? counts === null ? null : unit(counts) : place.unit_id};
  }
  const next = tidy({...before, version: EMPTY.version, unit: counted?.kind ?? before.unit, groups: groups.labels, units: units.labels, fields, second: levels.labels.length > 1 ? {label: before.second?.label ?? null, levels: levels.labels} : null});
  const settled = settle(tidy({...before, groups: before.groups.filter(({id}) => next.groups.some(own => own.id === id))}), next);
  known.set(settled, {table, uses, division, before});
  return settled;
}
/** The same with other uses of the columns, or with another reading of the table: from the places before the table came, with everything
 * else as it is now. */
export function dividedAnew(now: Experiment, {before}: Divided, table: Table, uses: readonly Use[]): Experiment {
  const {groups, control_group_id, second, unit, units, fields, contrasts} = before;
  return divided({...now, groups, control_group_id, second, unit, units, fields, contrasts}, table, uses);
}

export interface TableWords {
  /** 「27 枚すべて。群 3、実験回 3」 */
  text: string;
  /** Images that the table does not name, and those whose rows contradict each other. */
  lost: string[]; torn: string[];
  /** Columns in which images of one group differ, so that a mean would hide it. They are taken as another difference where the uses of the
   * columns are shown. */
  within: number[];
  /** Columns that say several things of one image: the table alone cannot divide by them. */
  several: number[];
  /** The column that most probably says what n counts, where nothing else does. */
  counts: number | null;
}
/** What a table was understood to say. `images`: those that are used. */
export function wordsOfTable({table, division}: Divided, images: readonly string[]): TableWords {
  const {groups, levels, units, places, unused} = division, found = images.filter(id => places.has(id)), sample = units ? -1 : unused.findIndex(column => table.columns[column].meaning === "sample");
  const parts = [groups.length > 0 && `群 ${groups.length}`, levels.length > 0 && `もう 1 つの違い ${levels.length}`, units && `${units.kind === "animal" ? "個体" : "実験回"} ${units.labels.size}`].filter(Boolean);
  return {text: `${found.length === images.length ? `${images.length} 枚すべて` : `${images.length} 枚のうち ${found.length} 枚`}。${parts.join("、") || "群の列がない"}`,
    lost: images.filter(id => !places.has(id)), torn: division.torn.filter(id => images.includes(id)), within: unused, several: division.several, counts: sample < 0 ? null : unused[sample]};
}
/** What a column is called where it is spoken of. */
export const columnName = ({columns}: Table, column: number) => columns[column].header.trim() || `${column + 1} 列目`;

/** As many values as a difference of the names can have that is offered beside a table. */
const FEW = 6;
/**
 * What the names tell beside the table (`CA1` and `DG` beside the genotype of every mouse). A table is the researcher's word: the
 * names mostly add folders, numbers of animals and stains, so this is offered and not done. `reading`: that of the names.
 */
export function besideNames(experiment: Experiment, made: Divided, reading: ExperimentReading, images: readonly string[]): {values: string[]; take: () => Experiment} | null {
  const {groups} = reading, own = images.map(id => reading.fields.get(id)?.group ?? null), place = images.map(id => {const at = experiment.fields?.[id];return at?.group_id ? `${at.level_id} ${at.group_id}` : null;});
  if (made.division.levels.length || experiment.second || groups.length < 2 || groups.length > FEW || own.filter(at => at === null).length > 0.1 * images.length || oppositeOf(groups)) return null;
  if (!crossed(numbered(own.map(at => at === null ? null : `${at}`)), numbered(place))) return null;
  const several = [...Map.groupBy(images.map((_, at) => at), at => place[at])].filter(([key]) => key !== null).every(([, all]) => new Set(all.map(at => own[at])).size > 1);
  return several ? {values: groups, take: () => {
    const levels = naming([]), ids = groups.map(levels.find), fields = {...experiment.fields};
    images.forEach((id, index) => {const at = own[index];if (fields[id]) fields[id] = {...fields[id], level_id: at === null ? null : ids[at]};});
    return tidy({...experiment, second: {label: null, levels: levels.labels.map(({id, label}) => ({id, label, read_from: {place: "name" as const, text: label}}))}, fields});
  }} : null;
}
