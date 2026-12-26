import {counting, crossed, follows, numbered} from "../workspace/experiment-columns";
import type {ExperimentReading} from "../workspace/experiment-reading";
import {idFor, nameOf, tidy, type Experiment, type ImagePlace, type Label} from "./experiment";
import {counted} from "./from-reading";
import {foldersOf, formOf, type NamedImage} from "./image-names";
import {settle} from "./settle";

/**
 * How images can be divided into runs where their names do not say it without doubt: by a mark that can mean several things (`0512`, `n1`),
 * by the folders, or by the day that their files record (docs/drafts/researcher-flow/plan.md §4.1). The most probable is offered, the others
 * are there to be chosen, and what the researcher has divided once is divided in the same way for the images that come later.
 */
export interface Division {
  kind: "run" | "animal" | "group"; by: "folder" | "name" | "day";
  /** What each image would be. */
  parts: ReadonlyMap<string, Part>;
}
interface Part {key: string; label: string; read?: Label["read_from"]}

const DAY = /^\d{4}-\d{2}-\d{2}/, LONGEST = 200;
const distinct = <T,>(values: Iterable<T>) => [...new Set(values)];
const divided = (kind: Division["kind"], by: Division["by"], parts: ReadonlyArray<readonly [string, Part]>): Division => ({kind, by, parts: new Map(parts)});
/** The names of the parts, as they count. */
export const namesOfParts = ({parts}: Pick<Division, "parts">): string[] => counted(distinct([...parts.values()].map(({label}) => label)).map(label => ({id: label, label}))).map(({label}) => label);
const runOf = (experiment: Experiment, image: string) => experiment.fields?.[image]?.unit_id ?? null;
const groupOf = (experiment: Experiment, image: string) => {const place = experiment.fields?.[image];return place?.group_id || place?.level_id ? `${place.level_id} ${place.group_id}` : null;};
/** Whether several groups lie in one part, so that something is compared within a run. Where one group is known, or none, nobody can tell. */
function across({parts}: Division, images: readonly NamedImage[], group: (image: string) => string | null): boolean {
  const own = images.map(({id}) => id).filter(id => parts.has(id)), groups = own.map(group);
  return distinct(groups).length < 2 || crossed(numbered(own.map(id => parts.get(id)!.key)), numbered(groups));
}

/* ---- What the names and the files offer ---- */

/** A letter that counts runs (n1, #2, exp3), or patients and mice (P1, m2); a number alone can be a day or a count. */
const RUNS = /^(?:|#|[ern]|no|exp|rep|run)$/, ANIMALS = /^[pm]$/;
/** The marks of the names that may be runs or animals: what the reading proposes, then what it left unread because nearly every image has one
 * of its own. The number at the end of a name counts pictures and is none of them. */
function marksOf({proposal, unread}: ExperimentReading, images: readonly NamedImage[]): Division[] {
  const byId = new Map(images.map(image => [image.id, image])), found: Division[] = [];
  if (proposal) found.push(divided(proposal.kind, [...proposal.units.values()][0]?.source.place ?? "name", [...proposal.units].map(([id, {id: key, label, source}]) => [id, {key, label, read: {place: source.place, text: source.text.slice(0, LONGEST)}}])));
  for (const {why, of} of unread) {
    if (why !== "mark" && why !== "unit") continue;
    const marks = [...of].map(([id, text]) => ({image: byId.get(id)!, text, plain: text.normalize("NFKC").toLowerCase()})), [letters, ...others] = distinct(marks.map(({plain}) => plain.replace(/[\s_.-]*\d+$/, "")));
    const place = marks.every(({image, text}) => foldersOf(image).some(folder => folder.includes(text))) ? "folder" as const : "name" as const;
    const pictures = place === "name" && letters === "" && marks.every(({image, text}) => (image.paths[0] ?? "").replace(/\.[^./\\]*$/, "").endsWith(text));
    const days = marks.every(({plain}) => /^\d{4}$/.test(plain)), counts = counting(marks.map(({plain}) => Number(/\d+$/.exec(plain)?.[0] ?? NaN)));
    if (others.length || pictures || !RUNS.test(letters) && !ANIMALS.test(letters) || !days && !counts) continue;
    found.push(divided(ANIMALS.test(letters) ? "animal" : "run", place, marks.map(({image, text, plain}) => [image.id, {key: plain, label: text, read: {place, text: text.slice(0, LONGEST)}}])));
  }
  return found;
}
/** The folders above the images, one division for every level, the nearest first. */
function foldersAbove(images: readonly NamedImage[]): Division[] {
  const all = images.map(image => ({id: image.id, folders: foldersOf(image).reverse()})), depth = Math.max(0, ...all.map(({folders}) => folders.length));
  return Array.from({length: depth}, (_, level) => divided("run", "folder", all.flatMap(({id, folders: {[level]: folder}}) => folder ? [[id, {key: folder, label: folder, read: {place: "folder", text: folder.slice(0, LONGEST)}}] as const] : [])));
}
/** The days on which the images were taken. The name of such a run sorts by itself and is read everywhere. */
const daysOf = (images: readonly NamedImage[]): Division => divided("run", "day", images.flatMap(({id, day}) => {const own = DAY.exec(day ?? "")?.[0];return own ? [[id, {key: own, label: own}] as const] : [];}));

/** Whether a number means this day: `0512`, `512`, `20240512`, `12.05.24`. */
function says(text: string, day: string): boolean {
  const [y, m, d] = day.split("-"), short = y.slice(2);
  return [m + d, d + m, +m + d, y + m + d, short + m + d, d + m + y, d + m + short].includes(text.replace(/\D/g, ""));
}
/** What the names and the files together tell without doubt: a number is a day where the files were taken on that day, and a day on which
 * several groups were taken is a run, as with a date that is written out. */
export function runsByDate(reading: ExperimentReading, images: readonly NamedImage[]): Division | null {
  if (reading.units.kind !== "single" || reading.groups.length < 2) return null;
  const {parts: days} = daysOf(images), group = (id: string) => {const at = reading.fields.get(id)?.group ?? null;return at === null ? null : `${at} ${reading.fields.get(id)!.second}`;};
  return marksOf(reading, images).find(division => {
    const known = [...division.parts].filter(([id]) => days.has(id));
    return division.kind !== "group" && distinct(known.map(([, {key}]) => key)).length > 1 && known.every(([id, {label}]) => says(label, days.get(id)!.label)) && across(division, images, group);
  }) ?? null;
}

/* ---- What is done with it ---- */

/** Gives images their runs, animals or groups. A run that has its name already is that run; an animal is one within its group. */
export function divideBy(experiment: Experiment, {kind, parts}: Division, images: readonly string[]): Experiment {
  const group = kind === "group", unit = group || Object.values(experiment.fields ?? {}).some(place => place.unit_id) ? experiment.unit : kind, alone = !group && unit === "animal";
  const labels = [...group ? experiment.groups : experiment.units ?? []], taken = new Set(labels.map(({id}) => id)), fields: Record<string, ImagePlace> = {...experiment.fields};
  const cell = (place: ImagePlace | undefined) => alone ? `${place?.group_id} ${place?.level_id}` : "", ids = new Map<string, string>();
  for (const {id, label} of labels) for (const place of alone ? Object.values(fields).filter(({unit_id}) => unit_id === id) : [undefined]) ids.set(`${label}\n${cell(place)}`, id);
  for (const image of images) {
    const part = parts.get(image), place = fields[image] ?? {group_id: null, level_id: null, unit_id: null};
    if (!part) continue;
    const label = nameOf(part.label), key = `${label}\n${cell(place)}`;
    let id = ids.get(key);
    if (!id) {id = idFor(label, taken);taken.add(id);ids.set(key, id);labels.push({id, label, ...part.read ? {read_from: part.read} : {}});}
    fields[image] = {...place, [group ? "group_id" : "unit_id"]: id};
  }
  return settle(experiment, tidy(group ? {...experiment, groups: labels, fields} : {...experiment, unit, units: counted(labels), fields}));
}

/** Images that came later go to the runs by which the researcher divided the ones before: a new folder or number that is called like those
 * is a new run. One that is called otherwise may hold more pictures of an earlier one. `fresh`: the images that nobody has placed yet. */
export function asBefore(experiment: Experiment, images: readonly NamedImage[], reading: ExperimentReading, fresh: ReadonlySet<string>): Experiment {
  const open: string[] = [], placed: string[] = [], names = new Map(experiment.units?.map(({id, label}) => [id, label])), name = (id: string) => names.get(runOf(experiment, id)!)!;
  for (const {id} of images) if (fresh.has(id) !== !!runOf(experiment, id)) (fresh.has(id) ? open : placed).push(id);
  if (!open.length || !placed.length) return experiment;
  for (const division of [...marksOf(reading, images), ...foldersAbove(images), daysOf(images)]) {
    const {kind, parts} = division, called = (id: string) => formOf(parts.get(id)?.label ?? ""), [form, ...others] = distinct(placed.map(called)), alike = open.filter(id => form && called(id) === form);
    if (kind === "group" || others.length || !alike.length) continue;
    const keys = numbered(placed.map(id => parts.get(id)!.key)), runs = numbered(placed.map(id => runOf(experiment, id)));
    // One run says too little, unless it is called like its folder.
    if (!follows(keys, runs) || !follows(runs, keys) || distinct(keys).length < 2 && !placed.every(id => parts.get(id)!.label === name(id))) continue;
    const held = new Map(placed.map(id => [parts.get(id)!.key, name(id)]));
    return divideBy(experiment, divided(kind, division.by, [...parts].map(([id, part]) => [id, {...part, label: held.get(part.key) ?? part.label}])), alike);
  }
  return experiment;
}

/* ---- What the researcher sees of it ---- */

/** One thing to press that divides images, and what it does, in words. */
export interface Offer {text: string; take: (experiment: Experiment) => Experiment}
const MOST = 3, listed = (names: readonly string[]) => names.length > MOST ? `${names[0]}〜${names.at(-1)}` : names.join("、");
/** The one thing that marks which can mean several things most probably mean, else the days on which the images were taken. Images that
 * have a run already keep it, and the others are spoken of alone. `images`: those that are used. */
export function offerOf(experiment: Experiment, images: readonly NamedImage[], reading: ExperimentReading): Offer | null {
  const marks = marksOf(reading, images), groups = experiment.groups.length ? undefined : marks.find(({kind}) => kind === "group"), group = (id: string) => groupOf(experiment, id);
  if (groups) return {text: `${listed(namesOfParts(groups))} を、${namesOfParts(groups).length} つの群にする`, take: own => divideBy(own, groups, [...groups.parts.keys()])};
  const open = images.filter(({id}) => !runOf(experiment, id)).map(({id}) => id), some = open.length < images.length, days = distinct(images.map(({id}) => group(id))).length > 1 ? [daysOf(images)] : [];
  for (const division of open.length ? [...marks, ...days] : []) {
    const {kind, by} = division, own = open.filter(id => division.parts.has(id)), names = namesOfParts({parts: new Map(own.map(id => [id, division.parts.get(id)!]))}), there = new Set(experiment.units?.map(({label}) => label));
    if (kind === "group" || some && kind !== experiment.unit || own.length < 0.9 * open.length || names.length < (some ? 1 : 2) || !across(division, images, group)) continue;
    const day = by === "day" ? "撮った日 " : "", animal = kind === "animal";
    return {take: now => divideBy(now, division, own.filter(id => !runOf(now, id))), text: names.some(name => there.has(name)) ? `残りの ${own.length} 枚を、${day}${listed(names)} の${animal ? "個体" : "回"}に${names.length > 1 ? "分ける" : "入れる"}`
      : `${day}${listed(names)} を、${some ? "もう " : ""}${names.length} ${animal ? "つの個体" : "回の実験"}にする`};
  }
  return null;
}

/** What the names and the files offer for images that were chosen: their folders first, then the marks of their names, then the days. One
 * name where all chosen images have the same and others do not. */
export function waysFor(chosen: readonly string[], images: readonly NamedImage[], experiment: Experiment, reading: ExperimentReading): Division[] {
  const own = new Set(chosen), group = (id: string) => groupOf(experiment, id), groups = images.map(({id}) => group(id)), seen = new Set<string>();
  return [...foldersAbove(images), ...marksOf(reading, images).filter(({kind}) => kind !== "group"), daysOf(images)].flatMap(({kind, by, parts}) => {
    const everywhere = images.map(({id}) => parts.get(id)?.key ?? ""), mine = divided(kind, by, [...parts].filter(([id]) => own.has(id))), same = numbered(chosen.map(id => parts.get(id)?.key)).join(" ");
    // What goes with the groups divides nothing that is compared.
    const told = distinct(everywhere).length < 2 || distinct(groups).length > 1 && follows(numbered(everywhere), numbered(groups));
    if (mine.parts.size < own.size || told || seen.has(same) || namesOfParts(mine).length > 1 && !across(mine, images, group)) return [];
    seen.add(same);
    return [mine];
  });
}
