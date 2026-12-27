/**
 * What the names tell of an experiment, in the form in which it is corrected, saved and compared (experiment design 2.0.0, docs/methods.md):
 * the groups in the order of the figure, a further difference, the runs or animals, and the place of every image. What the names do not
 * tell is left null there and never filled in; the comparison takes it so.
 */
import type {ExperimentReading, Unit} from "./experiment-reading";

/** As the API keeps it (ExperimentLayout). `read_from`: where a run or an animal was read, as it is written there. */
export interface LayoutLabel {id: string; label: string; read_from?: {place: "folder" | "name"; text: string}}
export interface LayoutPlace {group_id: string | null; level_id: string | null; unit_id: string | null}
export interface ExperimentLayout {
  version: "2.0.0"; groups: LayoutLabel[]; control_group_id: string | null; second: {label: null; levels: LayoutLabel[]} | null;
  unit: "run" | "animal"; units: LayoutLabel[]; fields: Record<string, LayoutPlace>;
}

/** The longest names of the form, in characters: of a group, a level, a run or an animal, and of the text where it was read. */
const NAME = 80, SOURCE = 200;
const natural = new Intl.Collator("ja", {numeric: true, sensitivity: "base"});
/** A text as it can be saved: in one form (a Mac writes \u304c in two characters), without control characters, and not too long. */
const written = (text: string, most: number) => [...text.normalize("NFC").replace(/[\u0000-\u001f\ud800-\udfff]+/gu, " ").replace(/\s+/g, " ").trim()].slice(0, most).join("").trim();

/** Labels with an id each, by what they were found with. */
function naming() {
  const labels: LayoutLabel[] = [], ids = new Map<string, string>(), taken = new Set<string>();
  return {labels, idOf(key: string, text: string, source?: Unit["source"]): string {
    const known = ids.get(key);
    if (known) return known;
    const label = written(text, NAME) || "?", base = label.replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "item";
    let id = base;
    for (let count = 2; taken.has(id); count++) id = `${base}-${count}`;
    taken.add(id);ids.set(key, id);labels.push({id, label, ...source ? {read_from: {place: source.place, text: written(source.text, SOURCE) || label}} : {}});
    return id;
  }};
}

export function layoutOf({groups, control, second, units, fields}: ExperimentReading): ExperimentLayout {
  const named = naming(), levels = naming(), told = naming(), further = second.length > 1;
  // The reading has them in their order: the control first, amounts by their size.
  const groupIds = groups.map((text, at) => named.idOf(`${at}`, text)), levelIds = further ? second.map((text, at) => levels.idOf(`${at}`, text)) : [];
  // A unit of one id is one, also where two of the same name are not (mouse 1 of each group).
  const own = Object.fromEntries([...fields].map(([id, {group, second: level, unit}]): [string, LayoutPlace] => [id, {group_id: group === null ? null : groupIds[group], level_id: level === null || !further ? null : levelIds[level], unit_id: unit && told.idOf(unit.id, unit.label, unit.source)}]));
  // Runs and animals have no order that anybody chose: they stand as their names count (Rep1, Rep2, Rep10).
  return {version: "2.0.0", groups: named.labels, control_group_id: control === null ? null : groupIds[control], second: further ? {label: null, levels: levels.labels} : null,
    unit: units.kind === "animal" ? "animal" : "run", units: [...told.labels].sort((a, b) => natural.compare(a.label, b.label)), fields: own};
}
