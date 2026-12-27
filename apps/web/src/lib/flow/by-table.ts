import {follows, holders, joint, numbered} from "../workspace/experiment-columns";
import {isControl} from "../workspace/experiment-marks";
import {columnKey, EMPTY, idFor, nameOf, tidy, type Experiment, type ImagePlace, type Label} from "./experiment";
import type {NamesRead} from "./image-names";
import {inOrder} from "./group-order";
import {settle} from "./settle";
import {beginsAnew, divide, groupsIn, GROUPS, LEVELS, saidOf as columnsOf, spelling, type Division, type Table, type Use} from "./table";
import {dayIn, daysOf} from "./table-key";
import {areConditions, areTechniques, BORN, isLiving, needsHeader, withHeader} from "./table-words";
import {ALL, mixedIn, sameSource, severalIn, silentOf, toldByNames, toldByTable, type Before, type Known, type Mixed, type Source} from "./table-mixed";

/** What a table made of an experiment: kept with the experiment that came of it. What the screen says about the table goes with the next
 * change and comes back with 「1 つ戻す」. */
export interface Divided {
  table: Table; uses: readonly Use[]; division: Division;
  /** The experiment before the table came, and what it, or the names, said of every image then. */
  before: Experiment; told: Before;
  /** The names of groups and levels that the names of the files gave; the others are the researcher's or those of an earlier table. */
  read: ReadonlySet<string>;
  /** Which places of the names, or of the words in a cell, divide the images beside the columns, and what each is called by its values. */
  also: readonly Source[]; called: readonly string[];
  /** The one that says what n counts, where no column does. */
  unit: {from: Source; as: "animal" | "run"} | null;
  /** What parts the animals or runs of one number: the researcher said that they are others. */
  apart: readonly Source[];
  /** What is told first of the differences that were put together, where somebody who read the table said so (table-answer.ts). */
  first: readonly Source[];
  /** Who said what the columns are: the rules of the reader, a model, or the researcher. */
  by: "rules" | "ai" | "researcher";
  /** The groups, runs and animals of the names count for nothing: a model read the table, and said itself
   * what n counts and where its numbers begin anew. */
  open: boolean;
}
const known = new WeakMap<Experiment, Divided>();
export const dividedBy = (experiment: Experiment): Divided | null => known.get(experiment) ?? null;
/** `to` is what the same table made, with something that follows from it. */
export const madeBySame = (from: Experiment, to: Experiment): Experiment => {const own = known.get(from);if (own) known.set(to, own);return to;};

/** What stood apart before a table came: the groups, the levels of a further difference, and whatever else differs among the names. Places
 * (wells, slides, fields) are none of it: the reader of the names has known them as such. `read`: the groups and levels that the names gave. */
export function knownBefore({groups, second, fields}: Experiment, reading: Pick<NamesRead, "groups" | "second" | "unread" | "places"> | null = null): Pick<Divided, "told" | "read"> {
  const read = new Set([...reading?.groups ?? [], ...reading?.second ?? []].map(nameOf)), unread = reading?.unread ?? [], given = (labels: readonly Label[]) => labels.some(({label}) => !read.has(label));
  const named = (labels: readonly Label[], id: "group_id" | "level_id") => {const own = new Map(labels.map(({id: key, label}) => [key, label]));return new Map(Object.entries(fields ?? {}).flatMap(([image, place]) => {const label = own.get(place[id] ?? "");return label === undefined ? [] : [[image, label] as const];}));};
  // The words of the names are taken apart, a drug and its dose; a number only says something behind a word (`conc` 5).
  const words = (reading?.places() ?? []).filter(({kind, before}) => kind !== "number" || before !== "").map(({kind, before, of}) => ({says: kind === "number" ? "mark" as const : kind === "animal" || kind === "run" ? kind : "word" as const, of, header: before, given: false})), marks = unread.filter(({why}) => why !== "place" && why !== "word").map(({of}) => ({says: "mark" as const, of, header: "", given: false}));
  return {read, told: [{says: "group", of: named(groups, "group_id"), header: "", given: given(groups)}, {says: "level", of: named(second?.levels ?? [], "level_id"), header: "", given: given(second?.levels ?? [])}, ...words, ...marks]};
}

/** Labels that go on: a group that is there under this name is the same, in the writing of the table; any other is new, with the cell that
 * it was read from. */
function naming(before: readonly Label[], read: ReadonlySet<string>) {
  const labels = [...before], taken = new Set(before.map(({id}) => id)), from = (text: string, place: "table" | "name" = "table"): Label["read_from"] => ({place, text: [...text].slice(0, 200).join("")});
  const add = (label: string, text: string, place?: "table" | "name"): string => {const id = idFor(label, taken);taken.add(id);labels.push({id, label, read_from: from(text, place)});return id;};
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
export function divided(before: Experiment, table: Table, {uses = table.uses, told = knownBefore(before).told, read = new Set(), apart = [], first = [], by = "rules", open = false, ...given}: Partial<Pick<Divided, "uses" | "told" | "read" | "also" | "unit" | "apart" | "first" | "by" | "open">> = {}): Experiment {
  const division = divide(table, uses, told[0].of, open), {units: counted, places} = division, grouped = division.groups.length > 0, leveled = division.levels.length > 0, groups = naming(before.groups, read), levels = naming(before.second?.levels ?? [], read), units = naming(before.units ?? [], new Set());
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
  const images = Object.keys(fields), of = (from: Source) => valuesOf(from, table, uses, told, images, cellsOf({...before, fields}, images), images.map(id => fields[id].unit_id ?? null));
  // What the names, or the words in a cell, surely tell divides as a column does.
  const also = given.also ?? conditionsIn(everyOf(table, uses, told, images, cellsOf({...before, fields}, images), images.map(id => fields[id].unit_id ?? null)), images, cellsOf({...before, fields}, images), callingOf({groups: groups.labels, levels: levels.labels}, images.map(id => fields[id])));
  let called: string[] = [];
  if (also.length) {
    const alone = !images.some(id => fields[id].group_id), parts = also.map(of), named = new Map(levels.labels.map(({id, label}) => [id, label]));
    called = parts.map(({texts}) => {const own = [...new Set(texts.values())];return inOrder(own).slice(0, FEW).map(at => own[at]).join("・") + (own.length > FEW ? ` ほか ${own.length - FEW}` : "");});
    images.forEach((id, image) => {
      const own = parts.map(({of: values, texts}) => texts.get(values[image]) ?? "").filter(Boolean).join(" \u00b7 "), {group_id, level_id} = fields[id];
      if (alone) fields[id] = {...fields[id], group_id: groups.find(own || "なし")};
      else if (group_id) fields[id] = {...fields[id], level_id: levels.find([own, level_id && named.get(level_id)].filter(Boolean).join(" \u00b7 ") || "なし")};
    });
  }
  const cells = cellsOf({...before, fields}, images), unit_ = given.unit === undefined ? images.some(id => fields[id].unit_id) ? null : countedIn(everyOf(table, uses, told, images, cells, images.map(() => null)), cells) : given.unit;
  if (unit_) {
    // Animals are numbered anew in every group, unless they have names; a run holds several groups.
    const {of: values, texts} = of(unit_.from), anew = unit_.as === "animal" && !isOfBody(table, uses) && (open ? groups.labels.some(({label}) => BORN.test(label)) : isBornAnew(values, texts, cells, groups.labels)), own = new Map<string, string>();
    images.forEach((id, image) => {
      const label = texts.get(values[image]), key = `${anew ? cells[image] : ""} ${values[image]}`;
      if (label === undefined) return;
      if (!own.has(key)) own.set(key, unit_.as === "run" ? units.find(label) : units.add(nameOf(label), label, "name" in unit_.from ? "name" : "table"));
      fields[id] = {...fields[id], unit_id: own.get(key)!};
    });
  }
  // One number under two values is two animals, each called by the value and its number: where the researcher says so, and where a place of
  // the names divides animals that are numbered anew under each of its values.
  const renewed_ = counted?.kind !== "animal" ? [] : also.filter(from => {const {of: values, texts} = of(from), number = images.map(id => fields[id].unit_id && division.places.get(id)?.unit?.split(" ").at(-1) || null), called = number.map((_, image) => {const own = table.found.get(images[image])?.[0], column = uses.indexOf("animal");return own === undefined ? "" : table.rows[own][column];});return [...texts.values()].some(text => BORN.test(text)) || !open && beginsAnew({ids: numbered(number), texts: called}, {ids: values.map(value => Math.max(0, value))});});
  for (const from of [...apart, ...renewed_]) {
    const {of: values, texts} = of(from), named = new Map(units.labels.map(({id, label}) => [id, label])), own = new Map<string, string>();
    images.forEach((id, image) => {
      const {unit_id} = fields[id], value = texts.get(values[image]);
      if (!unit_id || value === undefined) return;
      const key = `${values[image]} ${unit_id}`, label = `${value} ${named.get(unit_id)}`;
      if (!own.has(key)) own.set(key, units.add(nameOf(label), label));
      fields[id] = {...fields[id], unit_id: own.get(key)!};
    });
  }
  const next = tidy({...before, version: EMPTY.version, unit: counted?.kind ?? unit_?.as ?? before.unit, groups: groups.labels, units: units.labels, fields, second: levels.labels.length > 1 ? {label: before.second?.label ?? null, levels: levels.labels} : null});
  const settled = settle(tidy({...before, groups: before.groups.filter(({id}) => next.groups.some(own => own.id === id))}), next);
  known.set(settled, {table, uses, division, before, told, read, also, called, unit: unit_, apart, first, by, open});
  return settled;
}
/** Whether the names are those of a plate. */
const platedBy = ({images}: Table): boolean => images.wells?.sure ?? false;
/** Whatever the table and the names say of these images, one after the other. */
function everyOf(table: Table, uses: readonly Use[], told: Before, images: readonly string[], cells: readonly number[], units: ReadonlyArray<string | null>): Known[] {
  const found = [...table.found.keys()], at = new Map(found.map((id, index) => [id, index])), own = new Map(images.map((id, image) => [id, units[image]]));
  const ofTable = (values: readonly number[]) => images.map(id => {const index = at.get(id);return index === undefined ? -1 : values[index];});
  return [...toldByTable(table, columnsOf(table), uses, found.map(id => own.get(id) ?? null)).map(one => ({...one, of: ofTable(one.of)})), ...toldByNames(told, images, cells, units, platedBy(table))];
}
/** What a column or the names say of every image, with the word above it where a value says nothing alone. */
function valuesOf(from: Source, table: Table, uses: readonly Use[], told: Before, images: readonly string[], cells: readonly number[], units: ReadonlyArray<string | null>): Pick<Known, "of" | "texts"> {
  if (isWhole(from)) {
    const {ids, texts} = columnsOf(table)[from.column], {header} = table.columns[from.column], at = new Map([...table.found.keys()].map((id, index) => [id, index]));
    return {of: images.map(id => {const own = at.get(id);return own === undefined ? -1 : ids[own];}), texts: new Map(ids.flatMap((id, image) => id ? [[id, needsHeader(texts[image]) && header ? withHeader(texts[image], header) : texts[image]] as const] : []))};
  }
  const own = everyOf(table, uses, told, images, cells, units).find(one => sameSource(one.from, from));
  return own ? {of: own.of, texts: new Map([...own.texts].map(([id, text]) => [id, needsHeader(text) && own.header ? withHeader(text, own.header) : text]))} : {of: images.map(() => -1), texts: new Map()};
}
/** What a place says of the images of the table while nothing is divided yet; -1 where its rows contradict each other. */
export function sayingOf(from: Source, {table, told}: Pick<Divided, "table" | "told">, images: readonly string[]): readonly number[] {
  const uses = table.columns.map((): Use => "none");
  return valuesOf(from, table, uses, told, images, images.map(() => 1), images.map(() => null)).of;
}
/** A column as it stands, and no place among the words of its cells or of the names. */
export const isWhole = (from: Source): from is {column: number} => "column" in from && from.part === undefined;
/** As many values as say which place of the names is meant. */
const FEW = 3;
/** How many groups the names may make by themselves; more are put to the researcher. */
const SURE = 8;
/** What the group and the level of every image are called, as names are compared. */
const callingOf = ({groups, levels}: {groups: readonly Label[]; levels: readonly Label[]}, places: readonly ImagePlace[]) => {const own = new Map([...groups, ...levels].map(({id, label}) => [id, label]));return places.map(({group_id, level_id}) => [group_id, level_id].map(id => own.get(id ?? "") ?? "").join(" "));};
/** The places in the names, or in the words of the cells, that surely say a condition: a wild type, a control, times, doses. Nearly every
 * image has it, every value has several images, and it differs within most of the groups, or there is no group yet. What only says the
 * name of the group again is none, and where it says another one the table counts. */
function conditionsIn(all: readonly Known[], images: readonly string[], cells: readonly number[], called: readonly string[]): Source[] {
  const placed = images.flatMap((_, image) => cells[image] ? [image] : []), large = [...holders(cells)].filter(([cell, own]) => cell > 0 && own.length > 3).map(([, own]) => own), taken: Source[] = [];
  let now = [...cells];
  for (const {from, of, texts, silent, header} of all) {
    if (isWhole(from) || silent !== null || header !== "" && [...texts.values()].every(needsHeader)) continue;
    const held = holders(placed.map(image => of[image])), values = [...held.keys()].filter(value => value > 0), missing = placed.filter(image => of[image] <= 0).length, names = values.map(value => texts.get(value)!);
    if (missing > 0.05 * placed.length || values.length < 2 || values.length > SURE || values.some(value => held.get(value)!.length < 2) || !areConditions(names) || areTechniques(names)) continue;
    const again = placed.filter(image => {const own = texts.get(of[image]);return own !== undefined && (spelling(called[image]).includes(spelling(own)) || isControl(own) && called[image].split(/[\s_-]+/).some(isControl));}).length;
    if (again > 0.4 * placed.length || large.filter(own => new Set(own.map(image => of[image])).size > 1).length < 0.5 * large.length || follows(placed.map(image => of[image]), placed.map(image => now[image]))) continue;
    now = joint(images.length, now, of.map(value => Math.max(0, value)));
    taken.push(from);
  }
  return new Set(placed.map(image => now[image])).size <= 0.5 * placed.length ? taken : [];
}
/** The animals that the names, or the words of a cell, call so (`mouse718`), where all images of a group have one or none has. One name in
 * twenty may lack it: such an image belongs to no animal. */
function countedIn(all: readonly Known[], cells: readonly number[]): Divided["unit"] {
  const groups = [...holders(cells)].filter(([cell]) => cell > 0).map(([, images]) => images), given = (of: readonly number[], images: readonly number[]) => images.filter(image => of[image] > 0).length / images.length;
  const own = all.find(({from, of, silent, texts}) => silent === "animal" && !isWhole(from) && [...texts.values()].some(isLiving) && groups.some(images => given(of, images) >= 0.95) && groups.every(images => {const share = given(of, images);return share === 0 || share >= 0.95;}));
  return own ? {from: own.from, as: "animal"} : null;
}
/** Whether the groups are places in one body, which every animal has. */
const isOfBody = ({columns}: Table, uses: readonly Use[]) => {const own = uses.flatMap((use, column) => use === "group" ? [column] : []);return own.length > 0 && own.every(column => columns[column].meaning === "region");};
/** Whether animals of one number in two groups are two: they were born with their group, or their numbers count from 1 on in each. */
function isBornAnew(values: readonly number[], texts: ReadonlyMap<number, string>, cells: readonly number[], groups: readonly Label[]): boolean {
  const own = {ids: values.map(value => Math.max(0, value)), texts: values.map(value => texts.get(value) ?? "")};
  return groups.some(({label}) => BORN.test(label)) || own.texts.every(text => !text || (text.match(/\d+/g) ?? []).every(number => Number(number) < 100) && !/\p{L}\d+\p{L}|\d\p{L}/u.test(text)) || beginsAnew(own, {ids: [...cells]});
}
/** The same with other uses of the columns, or with another reading of the table: from the places before the table came, with everything
 * else as it is now. */
export function dividedAnew(now: Experiment, {before: {groups, control_group_id, second, unit: kind, units, fields, contrasts}, told, read, ...own}: Divided, {table = own.table, uses = table === own.table ? own.uses : table.uses, also = own.also, unit = own.unit, apart = table === own.table ? own.apart : [], by = "researcher"}: Partial<Pick<Divided, "table" | "uses" | "also" | "unit" | "apart" | "by">>): Experiment {
  return divided({...now, groups, control_group_id, second, unit: kind, units, fields, contrasts}, table, {uses, told, read, also, unit, apart, first: own.first, by, open: own.open});
}

/** What a column is called where it is spoken of. */
export const columnName = ({columns}: Table, column: number) => columns[column].header.trim() || `${column + 1} 列目`;
/** The uses of the columns with another one for one of them; one column alone says what n counts. */
export const withUse = ({table, uses}: Pick<Divided, "table" | "uses">, column: number, own: Use): Use[] => uses.map((before, at) => at === column ? own : (own === "run" || own === "animal") && (before === "run" || before === "animal") ? table.columns[at].key ? "image" : "none" : before);
/** A difference as it is told. `joined`: what one number unites. `count`: a column that may say what n counts, where nothing does. */
export interface Line {kind: "mixed" | "joined" | "count"; /** Its heading, or its values where it has none. */ name: string; text: string; /** Divides by it, or makes others of the animals or runs that it unites. */ take: (() => Experiment) | null; /** Makes it what n counts. */ count: {as: "animal" | "run"; take: () => Experiment} | null}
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
  mixed: ReadonlyArray<Mixed & {take: (() => Experiment) | null; /** The same as what n counts. */ count: {as: "animal" | "run"; take: () => Experiment}}>;
  /** What the images are divided by, in the words of its column or by its values, each to be taken back. */
  divides: ReadonlyArray<{text: string; take: () => Experiment}>;
  /** What parts the images of one animal, or of one run, whose number may only have begun anew (1, 2, 3 under one probe and under the next).
   * `take`: they are others. A name (m101) is that of one animal wherever it stands. */
  joined: ReadonlyArray<Mixed & {take: () => Experiment}>;
  /** All of these as they stand below each other: first what may change n, then what may change the groups, the likeliest first. What parts
   * the images of a group and of an animal is told once: divided by it, the animals are others as well. */
  lines: ReadonlyArray<Line>;
  /** What n counts. */
  kind: "animal" | "run";
  /** What the table says several times of single images, so that it can divide nothing. */
  several: string[];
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
  const said = columnsOf(table), all = everyOf(table, uses, told, images, cells, units).filter(({from}) => !also.some(own => sameSource(own, from)) && !(made.unit && sameSource(made.unit.from, from)));
  /** The difference as what n counts, instead of what counted it before. */
  const counting = (from: Source, as: "animal" | "run") => () => dividedAnew(experiment, made, isWhole(from) ? {uses: withUse(made, from.column, as), unit: null} : {uses: uses.map((use, column) => use === "animal" || use === "run" ? table.columns[column].key ? "image" : "none" : use), unit: {from, as}});
  const placed_ = (from: Source) => {const place = made.first.findIndex(own => sameSource(own, from));return place < 0 ? made.first.length : place;};
  const mixed = mixedIn(images, cells, units, all).sort((a, b) => placed_(a.from) - placed_(b.from)).map(own => {
    const parts = (ids: readonly (string | null | undefined)[]) => new Set(joint(images.length, numbered(ids), images.map(id => own.of.get(id) ?? 0)).filter((_, image) => cells[image] > 0)).size, {from} = own, meaning = "column" in from ? table.columns[from.column].meaning : null;
    const fits = grouped ? parts(images.map(id => fields?.[id]?.level_id)) <= LEVELS : parts(images.map(() => null)) <= GROUPS, as = meaning === "animal" || meaning === "sample" || [...own.labels.values()].every(isLiving) ? "animal" as const : "run" as const;
    return {...own, take: fits ? () => dividedAnew(experiment, made, isWhole(from) ? {uses: withUse(made, from.column, grouped ? "second" : "group")} : {also: [...also, from]}) : null, count: {as, take: counting(from, as)}};
  });
  /** What divides the images now, each to be taken back. */
  const divides = [...uses.flatMap((use, column) => use === "group" || use === "second" ? [{text: columnName(table, column), take: () => dividedAnew(experiment, made, {uses: withUse(made, column, "none")})}] : []), ...also.map((from, at) => ({text: made.called[at], take: () => dividedAnew(experiment, made, {also: also.filter(own => own !== from)})}))];
  const held = (labels: readonly Label[], id: "group_id" | "level_id" | "unit_id") => {const own = new Set(placed.map(image => fields?.[image]?.[id]));return labels.filter(label => own.has(label.id));}, groups = held(experiment.groups, "group_id"), levels = held(experiment.second?.levels ?? [], "level_id"), counted = held(experiment.units ?? [], "unit_id"), origin = division.units || !counted.length ? null : made.unit && "column" in made.unit.from ? columnName(table, made.unit.from.column) : originOf(counted);
  const joined = joinedIn(experiment, made, images, cells, units, all).map(own => ({...own, take: () => dividedAnew(experiment, made, {apart: [...made.apart, own.from]})}));
  // Run 1 of the one group and of the other are the same run; of animals it is one that both groups have.
  const shared = counted.some(({id}) => new Set(cells.filter((cell, image) => cell > 0 && units[image] === id)).size > 1) ? "群で共通" : null;
  const beside = (...own: (string | null)[]) => {const given = own.filter(Boolean);return given.length ? `（${given.join("、")}）` : "";}, byNames = !division.groups.length && groups.length > 0 && groups.every(({label}) => read.has(label)) ? "名前" : null;
  const parts = [groups.length ? `群 ${groups.length}${beside(byNames)}` : "群の列がない", levels.length > 1 && `もう 1 つの違い ${levels.length}`, counted.length > 0 && `${experiment.unit === "animal" ? "個体" : "実験回"} ${counted.length}${beside(origin, shared)}`].filter(Boolean), number = grouped ? placed.length : images.filter(id => at.has(id)).length;
  const count = counted.length ? null : countsIn(made, found.map(() => null), all), lineOf = (kind: "mixed" | "joined") => (own: {name: string; text: string; take: Line["take"]; count?: Line["count"]}): Line => ({kind, name: own.name, text: own.text, take: own.take, count: own.count ?? null}), [one, ...others] = joined.filter(({from}) => !mixed.some(own => sameSource(own.from, from))).map(lineOf("joined"));
  const lines: Line[] = [...count ? [{kind: "count" as const, name: count.text, text: count.text, take: null, count: {as: count.as, take: counting(count.from, count.as)}}] : [], ...one ? [one] : [], ...mixed.map(lineOf("mixed")), ...others];
  return {text: `${division.groups.length || division.units || also.length || made.unit ? "表から分けた" : "表を読んだ"}：${number === images.length ? `${images.length} 枚すべて` : `${images.length} 枚のうち ${number} 枚`}。${parts.join("、")}`, grouped, origin, divides, mixed, joined, lines, kind: experiment.unit === "animal" ? "animal" : "run", several: severalIn(table, said, uses),
    lost: images.filter(id => !at.has(id)), torn: division.torn.filter(id => images.includes(id)), blank: division.groups.length ? images.filter(id => division.places.get(id)?.group === null && !division.torn.includes(id)) : []};
}
/** What differs among the images of one animal or run although nothing but its number says that it is one: the numbers are counted from 1
 * on under every value. Of a run the groups are none of it: every group has the same runs. */
function joinedIn(experiment: Experiment, {table, uses, apart, told}: Divided, images: readonly string[], cells: readonly number[], units: ReadonlyArray<string | null>, known: readonly Known[]): Mixed[] {
  const counted = uses.findIndex(use => use === "animal" || use === "run"), numbers = counted < 0 ? null : valuesOf({column: counted}, table, uses, told, images, cells, units), labels = new Map((experiment.units ?? []).map(({id, label}) => [id, label]));
  // The number as the table writes it, else as the names do.
  const said = columnsOf(table)[counted], own = numbers && images.map((_, image) => numbers.of[image] > 0 ? said.texts[said.ids.indexOf(numbers.of[image])] : ""), texts = images.map((_, image) => units[image] === null || !cells[image] ? "" : own?.[image] || labels.get(units[image]!)!), number = {ids: numbered(texts.map(text => text || null)), texts};
  const groups = experiment.unit !== "animal" ? [] : uses.flatMap((use, column): Known[] => use === "group" || use === "second" ? [{from: {column}, ...valuesOf({column}, table, uses, told, images, cells, units), header: "", silent: null, rank: 0}] : []);
  // How a picture was made, and what was written or measured beside it, makes no other animal; and neither do many marks of the names (img
  // 1 to 140). Within a run only a column of its own does, not the words of the names. A list that begins with 7 goes on in the next group.
  const could = ({from, rank, texts, of}: Known) => experiment.unit === "animal" ? rank !== 5 && ("column" in from || texts.size <= ALL) : isWhole(from) && rank < 2 && !follows(of, cells), begins = texts.some(text => /^\D{0,12}0*1$/.test(text.normalize("NFKC").trim()));
  const open = [...groups, ...known.filter(own => own.silent === null && could(own))].filter(({from, of}) => !apart.some(done => JSON.stringify(done) === JSON.stringify(from)) && begins && beginsAnew(number, {ids: of.map(value => Math.max(0, value))}));
  return mixedIn(images, numbered(units.map((unit, image) => cells[image] ? unit : null)), images.map(() => null), open);
}
/** What may say what n counts: numbers of animals and samples before those of days and replicates, columns before places in the names. */
function countsIn({table, uses}: Divided, units: ReadonlyArray<null>, all: readonly Known[]): {from: Source; text: string; as: "animal" | "run"} | null {
  const said = columnsOf(table), open: Array<{from: Source; text: string; as: "animal" | "run"; rank: number}> = [];
  table.columns.forEach((column, at) => {
    const why = uses[at] === "none" || uses[at] === "image" ? silentOf(column, said[at], units) : null, {meaning} = column, {distinct, torn} = said[at], sample = meaning === "animal" || meaning === "sample", from = {column: at}, text = columnName(table, at);
    // One value for every image names the picture, whatever stands above it: it would make animals of the pictures.
    if (distinct < 2 || distinct >= units.length || torn > 0.05 * units.length) return;
    if (why === "animal" || why === "image" && sample) open.push({from, text, as: "animal", rank: meaning === "animal" ? 0 : why === "animal" ? 1 : 2});
    else if (why === "run" && meaning === "run") open.push({from, text, as: "run", rank: 3});
  });
  for (const {from, of, texts, silent} of all) {
    const count = new Set(of.filter(value => value > 0)).size;
    if (isWhole(from) || silent !== "animal" && silent !== "run" || count < 2 || count >= of.length) continue;
    const names = [...texts.values()], shown = inOrder(names).slice(0, FEW).map(at => names[at]);
    open.push({from, text: `${shown.join("・")}${names.length > FEW ? ` ほか ${names.length - FEW}` : ""}`, as: silent, rank: silent === "animal" ? 1.5 : 4});
  }
  return open.sort((a, b) => a.rank - b.rank)[0] ?? null;
}
