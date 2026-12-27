/**
 * What a model said about the columns of a pasted table, held against the table field by field and handed to the same way in as the
 * researcher's presses (docs/drafts/researcher-flow/table-reading.md §3). The answer says what columns mean; groups, n and everything
 * after them are made of the table by the same code as ever.
 *
 * A doubt about the images, the condition or the further difference throws the whole answer away. A doubt about n leaves n open: the n
 * that was there before belongs to other groups, and never stays under new ones.
 */
import {holders, joint} from "../workspace/experiment-columns";
import {cellsOf, dividedAnew, isWhole, madeBySame, sayingOf, withUse, type Divided} from "./by-table";
import {setControl, type Experiment} from "./experiment";
import {GROUPS, LEVELS, readBy, spelling, type Table, type Use} from "./table";
import {countIn, givenIn, isOwn, type Asked} from "./table-asked";
import {sameSource, type Source} from "./table-mixed";

/** Why nothing was taken of an answer. */
export type Refusal =
  /** It is no answer, or names something that was not sent. */
  | "form" | "unknown"
  /** Its column does not name the images. */
  | "images"
  /** One column is said to be two things. */
  | "conflict"
  /** Measured or hidden values cannot be a condition. */
  | "kind"
  /** Rows of one image say several things. */
  | "several"
  /** One group or too many, or most images alone in theirs; too many further differences, or none. */
  | "groups" | "second"
  /** Only names would divide, and the researcher had made groups by hand. */
  | "own"
  /** The images did not come apart as the answer says. */
  | "result";
/** `given`: by the column that was named. `not_in_table`, `unknown`: the answer says so. `unusable`: what it named cannot be counted. In all
 * but the first n is open. */
export type Counted = "given" | "not_in_table" | "unknown" | "unusable";
export type Taken = {refused: Refusal} | {refused: null; experiment: Experiment; n: Counted};

/** Up to so many images, one of every group is an ordinary experiment. */
const SINGLE = 12;
interface Read {image_by: string[]; condition: string[]; second: string[]; unit: {state: Counted; counts: "animal" | "run" | null; by: string | null; renewed_in: string[]}; others: string[]; nothing: string[]}
const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const listOf = (value: unknown): string[] | null => Array.isArray(value) && value.every(own => typeof own === "string") ? [...new Set(value)] : null;
/** The fields one by one: what cannot be read of n or of the two last ones does not harm the others. */
function readOf(answer: unknown): Read | null {
  if (!isObject(answer)) return null;
  const image_by = listOf(answer.image_by), condition = listOf(answer.condition), second = listOf(answer.second), {unit} = answer;
  if (!image_by || !condition || !second) return null;
  const own = isObject(unit) ? unit : {}, renewed_in = listOf(own.renewed_in), state = own.state === "not_in_table" || own.state === "unknown" ? own.state : own.state === "given" && renewed_in && typeof own.by === "string" && (own.counts === "animal" || own.counts === "run") ? "given" as const : "unusable" as const;
  return {image_by, condition, second, others: listOf(answer.others) ?? [], nothing: listOf(answer.nothing) ?? [], unit: {state, counts: own.counts === "animal" || own.counts === "run" ? own.counts : null, by: typeof own.by === "string" ? own.by : null, renewed_in: renewed_in ?? []}};
}

/** The images by several places together, 0 for those of which none of them says anything. */
const together = (all: ReadonlyArray<readonly number[]>, size: number) => {const own = joint(size, ...all);return own.map((value, image) => all.some(of => of[image]) ? value : 0);};
/** No groups, runs or animals of before: those of the names, or of another reading. */
export function without({before}: Pick<Divided, "before">, groups: boolean): Divided["before"] {
  const fields = Object.fromEntries(Object.entries(before.fields ?? {}).map(([id, place]) => [id, {...place, unit_id: null, ...groups ? {group_id: null, level_id: null} : {}}]));
  return {...before, units: [], fields, ...groups ? {groups: [], second: null, control_group_id: null, contrasts: null} : {}};
}

/** `now`: the experiment as it stands. `made`: what the table made of it by the rules, and `asked` what was sent about that. */
export function takeAnswer(now: Experiment, made: Divided, asked: Asked, answer: unknown): Taken {
  const read = readOf(answer), refuse = (refused: Refusal): Taken => ({refused});
  if (!read) return refuse("form");
  const sourcesOf = (tokens: readonly string[]): Source[] | null => {const own = tokens.map(token => asked.sources.get(token));return own.every(from => from !== undefined) ? own : null;};
  const imageBy = sourcesOf(read.image_by), named = sourcesOf(read.condition), second = sourcesOf(read.second);
  if (!imageBy || !named || !second) return refuse("unknown");

  const table = tableBy(made.table, imageBy);
  if (!table) return refuse("images");
  const images = [...table.found.keys()], own = {table, told: made.told};
  /** What a place says of every image; -1 where the rows of an image contradict each other. */
  const saying = (from: Source): readonly number[] => isWhole(from) ? givenIn(table, from.column).of : sayingOf(from, own, images);
  const has = (all: readonly Source[], one: Source) => all.some(from => sameSource(from, one)), kindOf = (from: Source) => "column" in from ? asked.kinds[from.column] : "values";
  const by = read.unit.by === null ? undefined : asked.sources.get(read.unit.by);
  if (second.some(from => has(named, from)) || read.unit.state === "given" && by && has([...named, ...second], by)) return refuse("conflict");
  if ([...named, ...second].some(from => kindOf(from) === "measured" || kindOf(from) === "hidden")) return refuse("kind");
  // What is the same for all images (one cell line under a drug) belongs to the condition and divides nothing.
  const condition = named.filter(from => {const of = saying(from);return of.some(value => value !== of[0] || value < 0);}), divides = condition.map(saying), further = second.map(saying);
  if ([...divides, ...further].some(of => of.includes(-1))) return refuse("several");
  const groups = together(divides, images.length), placed = groups.filter(Boolean).length, alone = [...holders(groups)].filter(([group, all]) => group > 0 && all.length === 1).length;
  if (!condition.length || countIn(groups) < 2 || countIn(groups) > GROUPS || alone > 0.5 * placed && (images.length > SINGLE || named.some(from => has(imageBy, from)))) return refuse("groups");
  const levels = together(further, images.length);
  if (second.length && (countIn(levels) < 2 || countIn(levels) > LEVELS)) return refuse("second");
  const columns = condition.filter(isWhole);
  if (!columns.length && (made.told[0].given || made.told[1].given)) return refuse("own");

  const uses = table.columns.map(({key}): Use => key ? "image" : "none");
  for (const {column} of columns) uses[column] = "group";
  for (const from of second) if (isWhole(from)) uses[from.column] = "second";
  const also = [...condition, ...second].filter(from => !isWhole(from)), base: Divided = {...made, open: true, before: without(made, !columns.length), first: sourcesOf(read.others.filter(token => asked.sources.has(token))) ?? []};
  const anew = (more: Partial<Pick<Divided, "uses" | "unit" | "apart">>) => dividedAnew(now, base, {table, uses, also, unit: null, apart: [], by: "ai", ...more});

  // What n counts, where the answer says it and the table bears it out.
  let n: Counted = read.unit.state, experiment = anew({});
  if (n === "given") {
    const renewed = sourcesOf(read.unit.renewed_in), counts = read.unit.counts!, of = by && kindOf(by) !== "measured" ? saying(by) : [], given = of.filter(value => value > 0).length;
    // A column with a value of its own for every image names pictures, whatever stands above it.
    const fits = by && renewed && !has(renewed, by) && !of.includes(-1) && countIn(of) > 0 && countIn(of) < given && !isOwn(countIn(of), given);
    n = "unusable";
    if (fits) {
      const unit = isWhole(by) ? {uses: withUse({table, uses}, by.column, counts)} : {unit: {from: by, as: counts}}, units = (one: Experiment) => new Set(images.map(id => one.fields?.[id]?.unit_id).filter(Boolean)).size;
      let next = anew(unit), apart: readonly Source[] = [];
      // Only what makes others of them is kept. Nothing begins anew but where the answer says it, and between a wild type and a knockout.
      for (const from of renewed) {const more = anew({...unit, apart: [...apart, from]});if (units(more) > units(next)) {next = more;apart = [...apart, from];}}
      if (units(next)) {experiment = next;n = "given";}
    }
  }

  // The images stand apart just as the places that were named say it: nothing got lost on the way, and nothing else divides them.
  const cells = cellsOf(experiment, images), all = [...divides, ...further], whole = images.flatMap((_, image) => all.every(of => of[image] > 0) ? [image] : []), key = joint(images.length, ...all);
  const pairs = new Set(whole.map(image => `${key[image]} ${cells[image]}`)).size;
  if (whole.some(image => !cells[image]) || pairs !== new Set(whole.map(image => key[image])).size || pairs !== new Set(whole.map(image => cells[image])).size) return refuse("result");
  if (experiment.groups.length > GROUPS || (experiment.second?.levels.length ?? 0) > LEVELS) return refuse("groups");
  return {refused: null, experiment: withControl(experiment, table, condition, read.nothing.flatMap(token => asked.values.get(token) ?? [])), n};
}
/** Where no name says which group is the control, it is the one in which nothing was done. */
function withControl(experiment: Experiment, table: Table, condition: readonly Source[], nothing: ReadonlyArray<{from: Source; spelt: string}>): Experiment {
  const columns = condition.filter(isWhole), images = [...table.found.keys()];
  if (experiment.control_group_id || columns.length < condition.length) return experiment;
  // Of every column that says something of the image it says that nothing was done, and one says something.
  const all = columns.map(from => ({...givenIn(table, from.column), none: nothing.filter(own => sameSource(own.from, from)).map(({spelt}) => spelt)}));
  const isNothing = (image: number) => all.some(({of}) => of[image]) && all.every(({of, texts, none}) => !of[image] || none.includes(spelling(texts.get(of[image])!)));
  const own = experiment.groups.filter(({id}) => {const held = images.flatMap((image, at) => experiment.fields?.[image]?.group_id === id ? [at] : []);return held.length > 0 && held.every(isNothing);});
  return own.length === 1 ? madeBySame(experiment, setControl(experiment, own[0].id)) : experiment;
}
/** The table whose images are found by the column that was named; the same where it is one of those that find them already. */
function tableBy(table: Table, sources: readonly Source[]): Table | null {
  const columns = sources.flatMap(from => isWhole(from) ? [from.column] : []);
  if (!columns.length || columns.length < sources.length) return null;
  if (columns.some(column => table.columns[column].key)) return table;
  const own = columns.length === 1 ? readBy(table, columns[0]) : null;
  return own && own.found.size >= table.found.size ? own : null;
}
