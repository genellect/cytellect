import {placesOf, readExperiment, type ExperimentReading, type Proposal, type Said} from "../workspace/experiment-reading";
import {idFor, nameOf, type Experiment, type ImagePlace, type Label} from "./experiment";

/**
 * The names of an image as they are read for its group and run: its files with their folders and, of a file that holds
 * several pictures, the name of the picture in it, like a file in a folder (``plate.lif/siCtrl/Series003``).
 */
export function namesOf(paths: readonly string[], picture: string | null | undefined): string[] {
  if (!picture) return [...paths];
  const own = picture.split(/[\\/]+/).map(part => part.trim()).filter(Boolean).join("/");
  return paths.map(path => {const [, stem, extension] = /^(.*?)(\.[^./\\]*)?$/.exec(path)!;return `${stem}/${own}${extension ?? ""}`;});
}

/** An image and its names. Images that are still on their way have names already. */
export interface NamedImage {id: string; paths: readonly string[]}
/** The names that were read last: images come one by one, and their names were read before they came. */
let last: {names: string; reading: ExperimentReading} | null = null;
/** The names of images as they are read, with every place in them taken for itself (`places`), which a table asks for alone. */
export interface NamesRead extends ExperimentReading {places: () => Said[]}
/** What the names tell. They are compared with each other, so all are read together. */
export function readNames(images: readonly NamedImage[]): NamesRead {
  const written = new Map(images.map(({id, paths}) => [id, JSON.stringify(paths)])), all = [...new Set(written.values())].sort(), names = all.join("\n");
  if (last?.names !== names) last = {names, reading: readExperiment(all.map(own => {const paths = JSON.parse(own) as string[];return {id: own, key: paths[0].replace(/\.[^./]+$/, ""), paths};}))};
  const {reading} = last, ofImages = <T,>(values: ReadonlyMap<string, T>) => new Map(images.flatMap(({id}) => {const value = values.get(written.get(id)!);return value ? [[id, value] as const] : [];}));
  // The same names are taken apart in the same way, in whatever order their images came.
  const sorted = () => images.toSorted((a, b) => {const [one, other] = [written.get(a.id)!, written.get(b.id)!];return one < other ? -1 : one > other ? 1 : 0;});
  return {...reading, places: () => placesOf(sorted()), fields: ofImages(reading.fields), unread: reading.unread.map(own => ({...own, of: ofImages(own.of)})), proposal: reading.proposal && {...reading.proposal, units: ofImages(reading.proposal.units)}};
}

export interface Offer {
  /** What pressing it does, with the marks as they are written: 「0512、0519、0602 を、3 回の実験にする」. */
  text: string;
  take: (experiment: Experiment) => Experiment;
}
const MOST = 3;
/** The one thing that marks which can mean several things most probably mean (docs/drafts/researcher-flow/plan.md §4.1).
 * It is never used by itself; nothing is offered where the images have a run, an animal or a group already. */
export function offerOf(proposal: Proposal | null, experiment: Experiment): Offer | null {
  if (!proposal) return null;
  const group = proposal.kind === "group";
  if (group ? experiment.groups.length : hasUnits(experiment)) return null;
  const {marks, count} = proposal, named = marks.length > MOST ? `${marks[0]}〜${marks.at(-1)}` : marks.join("、");
  return {text: `${named} を、${group ? `${count} つの群` : proposal.kind === "animal" ? `${count} つの個体` : `${count} 回の実験`}にする`, take: own => taken(proposal, own)};
}
const hasUnits = (experiment: Experiment) => Object.values(experiment.fields ?? {}).some(place => place.unit_id);
/** Something is still open that a mark of the names could tell. */
export const isOpen = (experiment: Experiment) => !experiment.groups.length || !hasUnits(experiment);
function taken({kind, units}: Proposal, experiment: Experiment): Experiment {
  const ids = new Map<string, string>(), used = new Set<string>(), labels: Label[] = [], fields: Record<string, ImagePlace> = {...experiment.fields};
  for (const [image, unit] of units) {
    if (!fields[image]) continue;
    let id = ids.get(unit.id);
    if (!id) {
      id = idFor(unit.label, used);
      used.add(id);ids.set(unit.id, id);
      labels.push({id, label: nameOf(unit.label), read_from: {place: unit.source.place, text: unit.source.text.slice(0, 200)}});
    }
    fields[image] = {...fields[image], [kind === "group" ? "group_id" : "unit_id"]: id};
  }
  const sorted = labels.sort((a, b) => natural.compare(a.label, b.label));
  return kind === "group" ? {...experiment, groups: sorted, fields} : {...experiment, unit: kind, units: sorted, fields};
}
const natural = new Intl.Collator("ja", {numeric: true});
