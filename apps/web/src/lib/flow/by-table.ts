import {joint, numbered} from "../workspace/experiment-columns";
import type {ExperimentReading} from "../workspace/experiment-reading";
import {columnKey, EMPTY, idFor, nameOf, tidy, type Experiment, type ImagePlace, type Label} from "./experiment";
import {settle} from "./settle";
import {beginsAnew, divide, groupsIn, GROUPS, LEVELS, saidOf as columnsOf, spelling, type Division, type Table, type Use} from "./table";
import {dayIn, daysOf} from "./table-key";
import {needsHeader, withHeader} from "./table-words";
import {ALL, mixedIn, severalIn, silentOf, toldByNames, toldByTable, wordByWord, type Before, type Known, type Mixed} from "./table-mixed";

/** What a table made of an experiment: kept with the experiment that came of it. What the screen says about the table goes with the next
 * change and comes back with 「1 つ戻す」. */
export interface Divided {
  table: Table; uses: readonly Use[]; division: Division;
  /** The experiment before the table came, and what it, or the names, said of every image then. */
  before: Experiment; told: Before;
  /** The names of groups and levels that the names of the files gave; the others are the researcher's or those of an earlier table. */
  read: ReadonlySet<string>;
  /** Which of these differences divide the images beside the table. */
  also: readonly number[];
  /** What parts the animals or runs of one number: the researcher said that they are others. */
  apart: ReadonlyArray<Known["from"]>;
}
const known = new WeakMap<Experiment, Divided>();
export const dividedBy = (experiment: Experiment): Divided | null => known.get(experiment) ?? null;

/** What stood apart before a table came: the groups, the levels of a further difference, and whatever else differs among the names. Places
 * (wells, slides, fields) are none of it: the reader of the names has known them as such. `read`: the groups and levels that the names gave. */
export function knownBefore({groups, second, fields}: Experiment, reading: Pick<ExperimentReading, "groups" | "second" | "unread"> | null = null): Pick<Divided, "told" | "read"> {
  const read = new Set([...reading?.groups ?? [], ...reading?.second ?? []].map(nameOf)), unread = reading?.unread ?? [], given = (labels: readonly Label[]) => labels.some(({label}) => !read.has(label));
  const named = (labels: readonly Label[], id: "group_id" | "level_id") => {const own = new Map(labels.map(({id: key, label}) => [key, label]));return new Map(Object.entries(fields ?? {}).flatMap(([image, place]) => {const label = own.get(place[id] ?? "");return label === undefined ? [] : [[image, label] as const];}));};
  const further = (["word", "mark"] as const).flatMap(says => unread.filter(({why}) => why !== "place" && (why === "word") === (says === "word")).flatMap(({of}) => says === "word" ? wordByWord(of) : [of]).map(of => ({says, of, given: false})));
  return {read, told: [{says: "group", of: named(groups, "group_id"), given: given(groups)}, {says: "level", of: named(second?.levels ?? [], "level_id"), given: given(second?.levels ?? [])}, ...further]};
}

/** Labels that go on: a group that is there under this name is the same, in the writing of the table; any other is new, with the cell that
 * it was read from. */
function naming(before: readonly Label[], read: ReadonlySet<string>) {
  const labels = [...before], taken = new Set(before.map(({id}) => id)), from = (text: string): Label["read_from"] => ({place: "table", text: [...text].slice(0, 200).join("")});
  const add = (label: string, text: string): string => {const id = idFor(label, taken);taken.add(id);labels.push({id, label, read_from: from(text)});return id;};
  return {labels, add, find: (text: string) => {
    const label = nameOf(text), at = labels.findIndex(own => own.label === label), same = at < 0 ? labels.findIndex(own => read.has(own.label) && spelling(own.label) === spelling(label)) : at;
    if (same < 0) return add(label, text);
    if (at < 0) labels[same] = {id: labels[same].id, label, read_from: from(text)};
    return labels[same].id;
  }};
}
/** Two groups whose names are the same in the first 80 characters are told apart by a number. */
function fitted(texts: readonly string[]): string[] {
  const names = texts.map(nameOf);
  return names.map((name, at) => {const same = names.slice(0, at).filter(own => own === name).length;return same ? `${[...name].slice(0, 74).join("")} (${same + 1})` : name;});
}
/** The group of every image as the figure has it, 0 for none; one group of all while none is known. */
export function cellsOf({fields}: Experiment, images: readonly string[]): number[] {
  const all = Object.values(fields ?? {}), grouped = all.some(({group_id}) => group_id), leveled = all.some(({group_id, level_id}) => level_id && (group_id || !grouped));
  return numbered(images.map(id => {const {group_id = null, level_id = null} = fields?.[id] ?? {};return grouped && !group_id || leveled && !level_id ? null : columnKey(group_id, level_id) || "all";}));
}
const NONE: ImagePlace = {group_id: null, level_id: null, unit_id: null};

/**
 * The experiment as a table divides it. What the table says goes before what the names or the researcher had said of the same images:
 * their groups where it has groups, their runs where it has runs. A further difference that the table does not have divides no more, so
 * that no image of the table stands without a place; it is told (`saidOf`). `also`: which of the differences told before divide as well.
 */
export function divided(before: Experiment, table: Table, {uses = table.uses, told = knownBefore(before).told, read = new Set(), also = [], apart = []}: Partial<Pick<Divided, "uses" | "told" | "read" | "also" | "apart">> = {}): Experiment {
  const division = divide(table, uses, told[0].of), {units: counted, places} = division, grouped = division.groups.length > 0, leveled = division.levels.length > 0, groups = naming(before.groups, read), levels = naming(before.second?.levels ?? [], read), units = naming(before.units ?? [], new Set());
  const groupIds = fitted(division.groups).map(groups.find), levelIds = fitted(division.levels).map(levels.find), unitIds = new Map<string, string>(), fields: Record<string, ImagePlace> = {};
  // Animals are numbered anew in every group: one of the same name is another one.
  const unit = (key: string) => {
    const own = unitIds.get(key) ?? (counted!.kind === "run" ? units.find(counted!.labels.get(key)!) : units.add(nameOf(counted!.labels.get(key)!), counted!.labels.get(key)!));
    unitIds.set(key, own);return own;
  };
  // An image that the table lacks keeps the group that the researcher or an earlier table gave it, and that of its name where the table
  // speaks of the same groups. `30s JDU233` of a name is no group beside `control` and `RNAi` of the table.
  const words = new Set([...groupsIn(table, uses)].map(spelling)), alike = before.groups.some(({label}) => read.has(label) && words.has(spelling(label))), kept = new Set(before.groups.filter(({label}) => !read.has(label) || alike).map(({id}) => id));
  for (const [id, place] of Object.entries(before.fields ?? {})) {
    const own = places.get(id);
    fields[id] = own ? {group_id: grouped ? own.group === null ? null : groupIds[own.group] : place.group_id, level_id: leveled ? own.level === null ? null : levelIds[own.level] : grouped ? null : place.level_id, unit_id: counted ? own.unit === null ? null : unit(own.unit) : place.unit_id}
      : grouped ? {...place, group_id: place.group_id && kept.has(place.group_id) ? place.group_id : null, level_id: leveled ? place.level_id : null} : place;
  }
  for (const [id, own] of places) if (!fields[id]) fields[id] = {...NONE, group_id: own.group === null ? null : groupIds[own.group], level_id: own.level === null ? null : levelIds[own.level], unit_id: own.unit === null ? null : unit(own.unit)};
  const images = Object.keys(fields), alone = !images.some(id => fields[id].group_id);
  if (also.length) {
    const parts = toldByNames(told, images, cellsOf({...before, fields}, images), images.map(id => fields[id].unit_id ?? null), platedBy(table)), named = new Map(levels.labels.map(({id, label}) => [id, label]));
    images.forEach((id, image) => {
      const own = also.map(at => parts[at].texts.get(parts[at].of[image]) ?? "").filter(Boolean).join(" \u00b7 "), {group_id, level_id} = fields[id];
      if (alone) fields[id] = {...fields[id], group_id: groups.find(own || "なし")};
      else if (group_id) fields[id] = {...fields[id], level_id: levels.find([own, level_id && named.get(level_id)].filter(Boolean).join(" \u00b7 ") || "なし")};
    });
  }
  // One number under two values is two animals, each called by the value and its number.
  for (const from of apart) {
    const {of, texts} = valuesOf(from, table, told, images, cellsOf({...before, fields}, images), images.map(id => fields[id].unit_id ?? null)), named = new Map(units.labels.map(({id, label}) => [id, label])), own = new Map<string, string>();
    images.forEach((id, image) => {
      const {unit_id} = fields[id], value = texts.get(of[image]);
      if (!unit_id || value === undefined) return;
      const key = `${of[image]} ${unit_id}`, label = `${value} ${named.get(unit_id)}`;
      if (!own.has(key)) own.set(key, units.add(nameOf(label), label));
      fields[id] = {...fields[id], unit_id: own.get(key)!};
    });
  }
  const next = tidy({...before, version: EMPTY.version, unit: counted?.kind ?? before.unit, groups: groups.labels, units: units.labels, fields, second: levels.labels.length > 1 ? {label: before.second?.label ?? null, levels: levels.labels} : null});
  const settled = settle(tidy({...before, groups: before.groups.filter(({id}) => next.groups.some(own => own.id === id))}), next);
  known.set(settled, {table, uses, division, before, told, read, also, apart});
  return settled;
}
/** Whether the names are those of a plate. */
const platedBy = ({images}: Table): boolean => images.wells?.sure ?? false;
/** What a column or the names say of every image, with the word above it where a value says nothing alone. */
function valuesOf(from: Known["from"], table: Table, told: Before, images: readonly string[], cells: readonly number[], units: ReadonlyArray<string | null>): Pick<Known, "of" | "texts"> {
  if ("name" in from) return toldByNames(told, images, cells, units, platedBy(table))[from.name];
  const {ids, texts} = columnsOf(table)[from.column], {header} = table.columns[from.column], at = new Map([...table.found.keys()].map((id, index) => [id, index]));
  return {of: images.map(id => {const own = at.get(id);return own === undefined ? -1 : ids[own];}), texts: new Map(ids.flatMap((id, image) => id ? [[id, needsHeader(texts[image]) && header ? withHeader(texts[image], header) : texts[image]] as const] : []))};
}
/** The same with other uses of the columns, or with another reading of the table: from the places before the table came, with everything
 * else as it is now. */
export function dividedAnew(now: Experiment, {before, told, read, ...own}: Divided, {table = own.table, uses = table === own.table ? own.uses : table.uses, also = own.also, apart = table === own.table ? own.apart : []}: Partial<Pick<Divided, "table" | "uses" | "also" | "apart">>): Experiment {
  const {groups, control_group_id, second, unit, units, fields, contrasts} = before;
  return divided({...now, groups, control_group_id, second, unit, units, fields, contrasts}, table, {uses, told, read, also, apart});
}

/** What a column is called where it is spoken of. */
export const columnName = ({columns}: Table, column: number) => columns[column].header.trim() || `${column + 1} 列目`;
export interface Said {
  /** 「表から分けた：27 枚すべて。群 3、実験回 3（名前の日付）」 */
  text: string;
  /** Whether an image has a group, from the table or from before. */
  grouped: boolean;
  /** Where n comes from, when the table does not say it; null when it does, or when nothing says it. */
  origin: string | null;
  /** Images that the table does not name, those whose rows contradict each other, and those for which it leaves the group empty. */
  lost: string[]; torn: string[]; blank: string[];
  /** What was put together in one group, by its values. `take`: what dividing by it makes; null where there would be more parts than an
   * experiment can hold. */
  mixed: ReadonlyArray<Mixed & {take: (() => Experiment) | null}>;
  /** What parts the images of one animal, or of one run, whose number may only have begun anew (1, 2, 3 under one probe and under the next).
   * `take`: they are others. A name (m101) is that of one animal wherever it stands. */
  joined: ReadonlyArray<Mixed & {take: () => Experiment}>;
  /** What n counts. */
  kind: "animal" | "run";
  /** What the table says several times of single images, so that it can divide nothing. */
  several: string[];
  /** The column that most probably says what n counts, where nothing else does. */
  counts: {column: number; as: "animal" | "run"} | null;
}
/** Where names were read: 「フォルダの日付」, 「名前の Rep1 など」. Null for those of the researcher. */
function originOf(labels: readonly Label[]): string | null {
  const own = labels.filter(({read_from}) => read_from), [first] = own;
  if (own.length < 0.5 * labels.length || !first) return null;
  const {place, text} = first.read_from!, days = own.every(({read_from}) => dayIn(read_from!.text) !== null || (read_from!.text.match(/\d{4,8}/g) ?? []).some(number => daysOf(number).length) || /(?:19|20)\d\d[-_. ]\d\d?[-_. ]\d\d?/.test(read_from!.text));
  return place === "table" ? "前の表" : `${place === "folder" ? "フォルダ" : "名前"}の${days ? "日付" : ` ${[...text.trim()].slice(0, 16).join("")} など`}`;
}
/** What the screen says of a table that was pasted: what it made of the images, and what stands together although the table or the names
 * tell it apart. `images`: those that are used. */
export function saidOf(experiment: Experiment, made: Divided, images: readonly string[]): Said {
  const {table, uses, division, told, read, also} = made, {fields} = experiment, cells = cellsOf(experiment, images), units = images.map(id => fields?.[id]?.unit_id ?? null), placed = images.filter((_, at) => cells[at] > 0), grouped = images.some(id => fields?.[id]?.group_id), found = [...table.found.keys()], at = new Map(found.map((id, index) => [id, index]));
  const ofTable = <Value,>(values: readonly Value[], none: Value) => images.map(id => {const own = at.get(id);return own === undefined ? none : values[own];}), said = columnsOf(table), byTable = toldByTable(table, said, uses, found.map(id => fields?.[id]?.unit_id ?? null)).map((own): Known => ({...own, of: ofTable(own.of, -1)}));
  const all = [...byTable, ...toldByNames(told, images, cells, units, platedBy(table)).filter((_, name) => !also.includes(name))], mixed = mixedIn(images, cells, units, all).map(own => {
    const parts = (ids: readonly (string | null | undefined)[]) => new Set(joint(images.length, numbered(ids), images.map(id => own.of.get(id) ?? 0)).filter((_, image) => cells[image] > 0)).size, {from} = own;
    const fits = grouped ? parts(images.map(id => fields?.[id]?.level_id)) <= LEVELS : parts(images.map(() => null)) <= GROUPS;
    return {...own, take: fits ? () => dividedAnew(experiment, made, "column" in from ? {uses: uses.map((use, column) => column === from.column ? grouped ? "second" : "group" : use)} : {also: [...also, from.name]}) : null};
  });
  const held = (labels: readonly Label[], id: "group_id" | "level_id" | "unit_id") => {const own = new Set(placed.map(image => fields?.[image]?.[id]));return labels.filter(label => own.has(label.id));}, groups = held(experiment.groups, "group_id"), levels = held(experiment.second?.levels ?? [], "level_id"), counted = held(experiment.units ?? [], "unit_id"), origin = division.units || !counted.length ? null : originOf(counted);
  const joined = joinedIn(experiment, made, images, cells, units, all).map(own => ({...own, take: () => dividedAnew(experiment, made, {apart: [...made.apart, own.from]})}));
  // Run 1 of the one group and of the other are the same run; of animals it is one that both groups have.
  const shared = counted.some(({id}) => new Set(cells.filter((cell, image) => cell > 0 && units[image] === id)).size > 1) ? "群で共通" : null;
  const beside = (...own: (string | null)[]) => {const given = own.filter(Boolean);return given.length ? `（${given.join("、")}）` : "";}, byNames = !division.groups.length && groups.length > 0 && groups.every(({label}) => read.has(label)) ? "名前" : null;
  const parts = [groups.length ? `群 ${groups.length}${beside(byNames)}` : "群の列がない", levels.length > 1 && `もう 1 つの違い ${levels.length}`, counted.length > 0 && `${experiment.unit === "animal" ? "個体" : "実験回"} ${counted.length}${beside(origin, shared)}`].filter(Boolean), number = grouped ? placed.length : images.filter(id => at.has(id)).length;
  const count = counted.length ? null : countsIn(made, found.map(() => null));
  return {text: `${division.groups.length || division.units || also.length ? "表から分けた" : "表を読んだ"}：${number === images.length ? `${images.length} 枚すべて` : `${images.length} 枚のうち ${number} 枚`}。${parts.join("、")}`, grouped, origin, mixed, joined, kind: experiment.unit === "animal" ? "animal" : "run", several: severalIn(table, said, uses), counts: count,
    lost: images.filter(id => !at.has(id)), torn: division.torn.filter(id => images.includes(id)), blank: division.groups.length ? images.filter(id => division.places.get(id)?.group === null && !division.torn.includes(id)) : []};
}
/** What differs among the images of one animal or run although nothing but its number says that it is one: the numbers are counted from 1
 * on under every value. Of a run the groups are none of it: every group has the same runs. */
function joinedIn(experiment: Experiment, {table, uses, apart, told}: Divided, images: readonly string[], cells: readonly number[], units: ReadonlyArray<string | null>, known: readonly Known[]): Mixed[] {
  const counted = uses.findIndex(use => use === "animal" || use === "run"), numbers = counted < 0 ? null : valuesOf({column: counted}, table, told, images, cells, units), labels = new Map((experiment.units ?? []).map(({id, label}) => [id, label]));
  // The number as the table writes it, else as the names do.
  const said = columnsOf(table)[counted], own = numbers && images.map((_, image) => numbers.of[image] > 0 ? said.texts[said.ids.indexOf(numbers.of[image])] : ""), texts = images.map((_, image) => units[image] === null || !cells[image] ? "" : own?.[image] || labels.get(units[image]!)!), number = {ids: numbered(texts.map(text => text || null)), texts};
  const groups = experiment.unit !== "animal" ? [] : uses.flatMap((use, column): Known[] => use === "group" || use === "second" ? [{from: {column}, ...valuesOf({column}, table, told, images, cells, units), header: "", silent: null, rank: 0}] : []);
  // How a picture was made, and what was written or measured beside it, makes no other animal; and neither do many marks of the names (img
  // 1 to 140). Within a run only a column of its own does, not the words of the names. A list that begins with 7 goes on in the next group.
  const could = ({from, rank, texts}: Known) => experiment.unit === "animal" ? rank !== 5 && ("column" in from || texts.size <= ALL) : "column" in from && rank < 2, begins = texts.some(text => /^\D{0,12}0*1$/.test(text.normalize("NFKC").trim()));
  const open = [...groups, ...known.filter(own => own.silent === null && could(own))].filter(({from, of}) => !apart.some(done => JSON.stringify(done) === JSON.stringify(from)) && begins && beginsAnew(number, {ids: of.map(value => Math.max(0, value))}));
  return mixedIn(images, numbered(units.map((unit, image) => cells[image] ? unit : null)), images.map(() => null), open);
}
/** The column that may say what n counts: numbers of animals and samples before those of days and replicates. */
function countsIn({table, uses}: Divided, units: ReadonlyArray<null>): Said["counts"] {
  const said = columnsOf(table), open: Array<NonNullable<Said["counts"]> & {rank: number}> = [];
  table.columns.forEach((column, at) => {
    const why = uses[at] === "none" || uses[at] === "image" ? silentOf(column, said[at], units) : null, {meaning} = column, {distinct, torn} = said[at], sample = meaning === "animal" || meaning === "sample";
    if (distinct < 2 || torn > 0.05 * units.length) return;
    // Samples with several images each, then one for each image.
    if (why === "animal" || why === "image" && sample) open.push({column: at, as: "animal", rank: meaning === "animal" ? 0 : why === "animal" ? 1 : 2});
    else if (why === "run" && meaning === "run") open.push({column: at, as: "run", rank: 3});
  });
  const [own] = open.sort((a, b) => a.rank - b.rank);
  return own ? {column: own.column, as: own.as} : null;
}
