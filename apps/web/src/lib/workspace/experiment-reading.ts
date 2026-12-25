/**
 * The experiment that folders and names tell: the groups, the independent runs or the animals, and the control.
 *
 * The fields chosen together are compared folder by folder and name by name (experiment-columns.ts). What can mean only
 * one thing is used; what can mean several is left unread and said so, with at most one proposal that the researcher may
 * take. A wrong reading does more harm than none:
 *  - Words, doses and times that differ are never put together. Those that vary beside the groups are a further
 *    difference (cell lines, days), kept apart from the first.
 *  - A run is what the names call one (`Rep1`, 1回目), a day on which several groups were taken, or numbered folders that
 *    hold the same groups. An animal is what the names call one (`mouse12`, 3匹目).
 *  - A number at the end of a name counts images. The same number in two groups is not the same animal.
 *
 * The result depends neither on the order of the fields nor on anything but their names.
 */
import {controlGroup} from "./automatic-setup";
import {columnsOf, counting, crossed, distinct, follows, holders, isNumber, isWord, joint, Names, numbered, repeated, STEM, varies, written, type Column, type Told, type Values} from "./experiment-columns";
import {isControl, wordsOf, type Mark} from "./experiment-marks";

/** A field as the list has it: its key without the colour, and the paths of its files. */
export interface NamedField {id: string; key: string; paths: readonly string[]}
/** Where something was read: the folder or the part of the name, as it is written. */
export interface Source {place: "folder" | "name"; text: string}
/** A run or an animal. Its id stays the same when images are added, as long as they do not change the name of its group. */
export interface Unit {id: string; label: string; source: Source}
export interface FieldReading {
  /** Places in `groups` and `second`; null where the names do not say it. */
  group: number | null; second: number | null;
  unit: Unit | null;
}
export interface Unread {
  /** `mark`: it can mean several things (P3, #1, a number). `unit`: a run, an animal or a day that was not used, because
   * only some names have it or each group has a day of its own. `place`: wells, dishes or slides, where no groups were
   * read. `word`: a word on some images that makes no group; those that nobody else has leave their image without one.
   * `order`: two words the other way round, taken for the same. */
  why: "mark" | "unit" | "place" | "word" | "order";
  /** The marks as they are written, in order, and which of them each field has. */
  marks: string[]; of: ReadonlyMap<string, string>;
}
export interface Proposal {
  /** What each mark would be: a run, an animal, or a group where the names tell no groups. */
  kind: "run" | "animal" | "group";
  marks: string[];
  /** What it would make of the fields that have the mark. */
  units: ReadonlyMap<string, Unit>; count: number; matched: boolean;
}
export interface ExperimentReading {
  /** The names of the groups as they are written, the control first, doses and times by their amount. */
  groups: string[];
  /** The place of the control in `groups`; null when no name says it. */
  control: number | null;
  /** A further difference between the fields (a cell line, a genotype, a time), empty when there is none. It is never averaged over. */
  second: string[];
  /** `single`: nothing says that there was more than one run. `matched`: a run or an animal holds several groups. */
  units: {kind: "run" | "animal" | "single"; matched: boolean; count: number};
  fields: ReadonlyMap<string, FieldReading>;
  unread: Unread[];
  proposal: Proposal | null;
}

const natural = new Intl.Collator("en", {numeric: true, sensitivity: "base"});
const keysOf = (told: ReadonlyArray<Told | null>) => numbered(told.map(own => own?.key));

/* ---- The control and the order of groups ---- */

/** The place of the one label that means a control; none where another one may (NT, NC). */
function controlOf(labels: readonly string[]): number | null {
  const words = labels.map(wordsOf), whole = controlGroup(labels), told = whole === null ? words.indexOf(controlGroup(words) ?? "\u0000") : labels.indexOf(whole);
  if (told >= 0) return whole === null && words.some((label, index) => index !== told && /(?:^| )n[tc](?: |$)/i.test(label)) ? null : told;
  // Of the genotypes +/+, +/- and -/- the first is the wild type. The dose of nothing is no control by itself: cells
  // without serum, glucose or an inducer are the treated ones.
  const signs = labels.map(label => label.replace(/[^+-]/g, "")), both = signs.indexOf("++");
  return both >= 0 && signs.lastIndexOf("++") === both && signs.some(own => own === "+-" || own === "--") ? both : null;
}
/** Groups that an animal is born with: the same number in two of them is never the same animal. */
const BORN = /^(?:wt|wildtype|ko|dko|tko|cko|het|hets|hom|homo|mut|mutant|tg|transgenic|floxed|flox|fl|cre|null|\u91ce\u751f\u578b|\u6b20\u640d)$/;
const born = (labels: readonly string[]) => labels.some(label => wordsOf(label).toLowerCase().split(" ").some(word => BORN.test(word)));
/** What was there before the treatment, or without it, stands first. */
const EARLY = /^(?:before|pre|baseline|minus|without|no)$|(?:\u524d|\u306a\u3057|\u7121\u3057?)$/;
/** The order of two values by what they have at one place: amounts by their size, +/+ before +/- and -/-. */
function order(a: Mark | null, b: Mark | null): number {
  if (!a || !b) return Number(!!a) - Number(!!b);
  if (a.says === "amount" && a.name === b.name) return a.value - b.value;
  return Number(EARLY.test(b.key)) - Number(EARLY.test(a.key)) || (/^[+-]{2}$/.test(a.key) && /^[+-]+$/.test(b.key) ? -1 : 1) * natural.compare(a.key, b.key);
}

/* ---- Differences between the fields ---- */

/** One difference between the fields: the places that say it, and the value of every field. */
interface Factor {columns: Column[]; ids: number[]}
/** A difference with the names of its values in order, and which of them each field has (-1: none). */
interface Difference {factor: Factor; values: string[]; at: number[]}

const together = (size: number, ...factors: Factor[]): Factor => ({columns: factors.flatMap(({columns}) => columns).sort((a, b) => a.level - b.level || a.at - b.at), ids: joint(size, ...factors.map(({ids}) => ids))});
/** The places that tell all conditions apart, as few as do; those with the fewest values go first. */
function telling(columns: readonly Column[], size: number): Column[] {
  let chosen: Column[] = [], all = joint(size);
  for (const column of [...columns].sort((a, b) => distinct(a.ids) - distinct(b.ids))) if (!follows(column.ids, all)) {chosen.push(column);all = joint(size, all, column.ids);}
  for (const column of [...chosen]) {const others = chosen.filter(other => other !== column);if (others.length && follows(column.ids, joint(size, ...others.map(({ids}) => ids)))) chosen = others;}
  return chosen;
}
/** The differences that the words make: each word belongs to one of them alone. */
function factorsOf(columns: readonly Column[], chosen: readonly Column[], size: number): Factor[] {
  let factors: Factor[] = chosen.map(column => ({columns: [column], ids: column.ids}));
  // A word of the same folder that neither of two differences tells alone holds them together.
  const holding = ({ids, level}: Column) => factors.filter(factor => factor.columns.some(own => own.level === level)).length > 1 && !factors.some(factor => follows(ids, factor.ids));
  // Of several that are one with another the closest neighbours in the names go together first.
  const far = (a: Factor, b: Factor) => Math.min(...a.columns.flatMap(x => b.columns.map(y => Math.abs((x.level - y.level) * 100 + x.at - y.at))));
  const torn = () => {
    const held = columns.filter(holding), pairs = factors.flatMap((a, index) => factors.slice(index + 1).map(b => [a, b] as const));
    return pairs.find(([a, b]) => held.some(({ids}) => follows(ids, joint(size, a.ids, b.ids)))) ?? pairs.filter(([a, b]) => !crossed(a.ids, b.ids)).sort((x, y) => far(...x) - far(...y))[0];
  };
  for (let found = torn(); found; found = torn()) {const [a, b] = found, one = together(size, a, b);factors = factors.filter(factor => factor !== b).map(factor => factor === a ? one : factor);}
  return columns.some(holding) ? [together(size, ...factors)] : factors;
}

/** Words that say nothing without the one that they stand beside. */
const SIGN = /^(?:[+-]+|plus|minus|with|without|no|\u3042\u308a|\u306a\u3057)$/i;
/** The values of a difference as they are written, from the outermost folder that tells all of them apart. */
function labelsOf(factor: Factor, others: readonly Factor[], columns: readonly Column[], names: Names): Map<number, string> {
  const {size} = names, beside = joint(size, ...others.map(({ids}) => ids)), groups = holders(factor.ids), said = columns.filter(({kind, last}) => kind !== "number" && !last);
  const own = said.filter(({ids}) => varies(ids) && follows(ids, factor.ids) && !(others.length && follows(ids, beside))), foreign = columns.filter(({ids, last}) => last || varies(ids) && others.some(other => follows(ids, other.ids)) && !follows(ids, factor.ids));
  // One level when it tells all values apart, else as many as it takes.
  let used: number[] = [], known = joint(size);
  const levels = [...new Set(own.map(({level}) => level))].map(level => ({level, ids: joint(size, ...own.filter(column => column.level === level).map(({ids}) => ids))})), single = levels.find(({ids}) => follows(factor.ids, ids));
  if (single) used = [single.level];else for (const {level, ids} of levels) if (!follows(ids, known)) {used.push(level);known = joint(size, known, ids);}
  /** The marks that all fields of a value have at a level. */
  const shared = new Map<string, Set<string>>(), saying = ({says, key}: Mark) => `${says} ${key}`;
  const sharedBy = (id: number, level: number) => {
    const place = `${id} ${level}`, found = shared.get(place);
    if (found) return found;
    const [first, ...rest] = [...new Set(groups.get(id)!.map(field => names.at(level, field)))].map(name => new Set(names.marks(name).map(saying))), all = new Set([...first].filter(key => rest.every(other => other.has(key))));
    shared.set(place, all);return all;
  };
  const written = (field: number, level: number, whole: boolean): string => {
    const name = names.at(level, field), marks = names.marks(name), at = (from: readonly Column[]) => new Set(from.flatMap(column => column.level === level && column.marks[field] ? [column.marks[field].start] : []));
    const mine = at(own), other = at(foreign), same = (mark: Mark) => sharedBy(factor.ids[field], level).has(saying(mark)), several = level !== STEM || groups.get(factor.ids[field])!.length > 1;
    let fits = (mark: Mark) => mine.has(mark.start) || whole && !other.has(mark.start) && (isWord(mark) || mark.says === "side");
    // A value without any word is told by the marks that all of its fields have (N2 beside pdl-1).
    if (!marks.some(fits)) fits = mark => isNumber(mark) && !other.has(mark.start) && same(mark);
    let from = marks.findIndex(fits), to = marks.findLastIndex(fits);
    if (from < 0) return "";
    // A number written on to a word goes with it where all fields of the value have it (MKL1, IL-18, SRRM2_FL).
    const onto = (at: number) => marks[at].glued || several && (marks[at].name === "letter" ? /^[-_ ]$/ : level === STEM ? /^-$/ : /^[-_]$/).test(name.slice(marks[at - 1].end, marks[at].start));
    while (from > 0 && marks[from].glued && !other.has(marks[from - 1].start) && (marks[from - 1].says === "word" || marks[from - 1].says === "number")) from--;
    while (to + 1 < marks.length && isNumber(marks[to + 1]) && !other.has(marks[to + 1].start) && onto(to + 1) && same(marks[to + 1])) to++;
    const shown = marks.slice(from, to + 1), left = shown.filter(mark => mark.says !== "none" && !other.has(mark.start) && (isWord(mark) || mark.says === "side" || isNumber(mark) && same(mark)));
    return left.length === shown.length ? name.slice(shown[0].start, shown.at(-1)!.end) : left.map((mark, at) => `${at && left[at - 1].end < mark.start ? " " : ""}${mark.text}`).join("");
  };
  /** The writing that most fields of a value have; a long list is judged by its first names. `whole`: with the words that
   * every field has there, when a value has no word of its own (Macro beside LA_Macro). */
  const labels = (whole: boolean) => new Map([...groups].map(([id, fields]) => {
    const found = new Map<string, number>();
    for (const field of fields.slice(0, 24)) {const text = used.map(level => written(field, level, whole)).filter(Boolean).join(" ");found.set(text, (found.get(text) ?? 0) + 1);}
    return [id, [...found].sort((a, b) => Number(controlGroup([b[0]]) !== null) - Number(controlGroup([a[0]]) !== null) || b[1] - a[1] || natural.compare(a[0], b[0]))[0][0]];
  }));
  const short = labels(false), texts = [...short.values()];
  return texts.every(text => text && !SIGN.test(text)) && new Set(texts).size === texts.length ? short : labels(true);
}
function differenceOf(factor: Factor, labels: ReadonlyMap<number, string>, columns: readonly Column[]): Difference {
  const first = new Map([...holders(factor.ids)].map(([id, [field]]) => [id, field])), own = columns.filter(({kind, ids, last}) => kind !== "number" && !last && varies(ids) && follows(ids, factor.ids));
  const ids = [...labels.keys()].sort((a, b) => own.reduce((by, {marks}) => by || order(marks[first.get(a)!], marks[first.get(b)!]), 0) || natural.compare(labels.get(a)!, labels.get(b)!));
  const control = controlOf(ids.map(id => labels.get(id)!));
  if (control !== null) ids.unshift(...ids.splice(control, 1));
  // Fields without a word of their own say no group.
  const told = ids.filter(id => labels.get(id));
  return {factor, values: told.map(id => labels.get(id)!), at: factor.ids.map(id => told.indexOf(id))};
}
/** Images at several magnifications are not averaged either. A name that leaves it out says nothing about it. */
function scaled(names: Names): Difference[] {
  const lens = names.outermost("lens"), ids = keysOf(lens), texts = new Map(lens.flatMap((own, field) => own ? [[ids[field], own.text] as const] : [])), order = [...texts.keys()].sort((a, b) => natural.compare(texts.get(a)!, texts.get(b)!));
  return texts.size < 2 ? [] : [{factor: {columns: [], ids}, values: [...order.map(id => texts.get(id)!), ...ids.includes(0) ? [""] : []], at: ids.map(id => id ? order.indexOf(id) : order.length)}];
}
/** The groups are what was done to the cells: a difference with the control of a treatment goes before one with a wild
 * type, words before doses, and times last. */
function rank({values, factor}: Difference): number {
  const control = controlOf(values), kinds = new Set(factor.columns.flatMap(({marks}) => marks.flatMap(mark => mark ? [mark.says === "amount" ? mark.name : mark.name === "t" ? "time" : "word"] : [])));
  return control !== null ? born([values[control]]) ? 1 : 0 : kinds.size === 1 && kinds.has("time") ? 5 : kinds.has("word") ? 3 : 2;
}

/* ---- Images that do not belong to the others ---- */

/** The fields that are set aside, each with the words that only it has. */
type Odd = Map<number, string>;
/** A few among many: one, or less than a tenth. */
const few = (count: number, size: number) => count > 0 && size > 2 && (count < 2 || count < size / 10);
/** Whether a word is a condition also where only one image has it: a dose, a time, a control. */
const condition = (mark: Mark) => mark.says === "amount" || isControl(mark.text);
const texts = (marks: readonly Mark[]) => marks.map(({text}) => text).join(" ");
/** Fields that have no word in common with any other, where nearly all others have (an overview among the images of an
 * experiment, `scale bar.tif`), or a word where nearly all others have none. */
function outsiders(columns: readonly Column[], size: number): Odd {
  const own = Array.from({length: size}, (_, field) => columns.flatMap(({kind, marks}) => kind !== "number" && marks[field] && isWord(marks[field]) ? [marks[field]] : [])), users = new Map<string, number>();
  for (const marks of own) for (const key of new Set(marks.map(mark => mark.key))) users.set(key, (users.get(key) ?? 0) + 1);
  // One word alone may be a group of one image, unless the name leaves out most of what the others have (readme).
  const usual = columns.filter(({marks}) => {const without = marks.filter(mark => !mark).length;return !without || few(without, size);}), short = (field: number) => usual.filter(({marks}) => !marks[field]).length > usual.length / 2;
  const alone = few(own.filter(marks => marks.length).length, size) ? (field: number) => own[field].length > 0 : (field: number) => (own[field].length !== 1 || short(field)) && own[field].every(mark => /^(?:of|the|and|in|on|at|for|from|by|to|an?)$/.test(mark.key) || users.get(mark.key) === 1 && !condition(mark));
  const found = [...own.keys()].filter(alone);
  return new Map(few(found.length, size) ? found.map(field => [field, texts(own[field])]) : []);
}
/** Fields that are alone with a word: a remark beside a group that has more images (WT_3_new), or a name of another form
 * among groups of several. Also one without the word that all others have. */
function strangers(words: readonly Column[], cells: Values): Odd {
  const held = holders(cells), said = (field: number) => words.flatMap(({marks}) => marks[field] ? [marks[field]] : []), form = (field: number) => words.map(({marks}) => marks[field] ? 1 : 0).join("");
  const keys = new Map([...held.values()].map(([field]) => [field, said(field).map(({key}) => key)])), users = new Map<string, number>(), found: Odd = new Map();
  for (const own of keys.values()) for (const key of new Set(own)) users.set(key, (users.get(key) ?? 0) + 1);
  const large = [...held.values()].filter(own => own.length > 2).map(([field]) => field), most = large.length > 1 && held.size - large.length <= Math.max(1, large.length / 4), written = (own: readonly string[]) => own.join("|");
  for (const [field, ...more] of held.values()) {
    if (more.length) continue;
    const own = keys.get(field)!, lonely = said(field).filter(({key}) => users.get(key) === 1), rest = own.filter(key => users.get(key) !== 1), usual = (key: string) => users.get(key) === held.size - 1 && !own.includes(key);
    const remark = rest.length > 0 && large.some(other => written(keys.get(other)!) === written(rest)), otherwise = most && !large.some(other => form(other) === form(field));
    const without = large.length > 1 && large.some(other => keys.get(other)!.length === own.length + 1 && written(keys.get(other)!.filter(key => !usual(key))) === written(own));
    if (lonely.length ? !lonely.some(condition) && (remark || otherwise) : without) found.set(field, texts(lonely));
  }
  return found;
}
/** Fields whose names differ from the most of their folder's group by a word that no other group has: whether it makes
 * another group is not known (RBPMS in some names of the folder 10mmHg). */
function remarks(words: readonly Column[], folders: Values): Odd {
  const found: Odd = new Map(), groups = holders(folders);
  if (groups.size > 1) for (const {level, ids, marks} of words) {
    if (level !== STEM || follows(ids, folders) || [...holders(ids)].some(([id, fields]) => id && new Set(fields.map(field => folders[field])).size > 1)) continue;
    for (const own of groups.values()) {
      const [[most]] = [...holders(own.map(field => ids[field]))].sort((a, b) => b[1].length - a[1].length || a[0] - b[0]);
      for (const field of own) if (ids[field] !== most) found.set(field, marks[field]?.text ?? "");
    }
  }
  return found;
}

/* ---- Runs, animals and what stays open ---- */

interface Known {names: Names; columns: readonly Column[]; groups: Difference | null; group: Values; second: Values; beside: (field: number) => string; notes: boolean; sides: boolean}
interface Units {kind: "run" | "animal" | "single"; told: Array<Told | null>; ids: number[]; column: Column | null}
const before = (a: Told, b: {level: number; start: number}) => a.level < b.level || a.level === b.level && a.start < b.start;
/** What tells two animals of the same number apart: nothing where one animal holds several groups, because they are
 * written inside it (mouse1/left, Patient 1_before) and it is not born with them (WT, KO), else its group. */
function individuals(marks: ReadonlyArray<Told | null>, {groups, group, beside, sides}: Known): string[] {
  const several = [...holders(keysOf(marks))].some(([id, fields]) => id && new Set(fields.map(field => group[field])).size > 1), inside = (mark: Told, field: number) => (groups?.factor.columns ?? []).every(({level, marks}) => !marks[field] || before(mark, {level, start: marks[field].start}));
  const one = sides || !several || !born(groups?.values ?? []) && marks.every((mark, field) => !mark || inside(mark, field));
  return marks.map((_, field) => one ? "" : beside(field));
}
/** The runs or the animals that the names tell without doubt. */
function unitsOf(known: Known): Units {
  const {names, columns, groups, group, second, notes} = known, {size} = names;
  // What a tenth of the names leave out may be an oversight; what more leave out does not tell the units.
  const most = (told: Array<Told | null>) => size > 0 && told.filter(Boolean).length >= 0.9 * size ? told : null;
  const made = (kind: Units["kind"], told: ReadonlyArray<Told | null>, key: (own: Told, field: number) => string = own => own.key): Units => {const own = told.map((value, field) => value && {...value, key: key(value, field).trim()});return {kind, told: own, ids: keysOf(own), column: null};};
  const animal = most(names.outermost("animal")), rep = most(names.outermost("run", "rep")), date = most(names.outermost("date")), exp = most(names.outermost("run", "exp"));
  // Zeiss names pictures Experiment-12, a count of its own for every image; exp100 and exp200 are times of exposure.
  const pictures = exp?.every(own => !own || own.level === STEM) && distinct(keysOf(exp)) > size / 2, exposures = exp?.every(own => !own || /\d0$/.test(own.key)) && distinct(keysOf(exp)) > 1;
  const runs = !exp || pictures || exposures ? rep : !rep || !varies(keysOf(rep)) ? exp : follows(keysOf(rep), keysOf(exp)) ? rep : exp;
  // Without the groups nobody knows whether two animals of one number are the same.
  if (animal && !notes) {
    const own = individuals(animal, known), within = runs?.every((run, field) => !run || !animal[field] || before(run, animal[field]));
    return made("animal", animal, (told, field) => [told.key, own[field], within && runs![field]?.key].filter(Boolean).join(" "));
  }
  if (runs) return made("run", runs);
  // A day is a run when at least two groups were taken on it, the same ones on several days.
  const days = date && [...holders(keysOf(date))].filter(([id]) => id).map(([, fields]) => new Set(fields.map(field => group[field])).size);
  if (date && crossed(keysOf(date), group) && days!.filter(count => count > 1).length > days!.length / 2) return made("run", date);
  // So is a numbered folder that holds the same groups as the next (1/WT, 1/KO, 2/WT, 2/KO), but not one in the folder
  // of a group (WT/1, KO/1).
  for (const column of columns) {
    const {level, kind, marks, ids} = column;
    if (level === STEM || kind !== "number" || !groups?.factor.columns.every(own => own.level > level) || !marks.every(mark => mark?.says === "number") || columns.some(other => other !== column && other.level === level) || !counting(marks.map(mark => mark!.value)) || !crossed(ids, joint(size, group, second))) continue;
    return {...made("run", marks.map((mark, field): Told => ({key: mark!.key, text: names.at(level, field), level, start: mark!.start}))), column};
  }
  return {kind: "single", told: new Array(size).fill(null), ids: new Array(size).fill(0), column: null};
}

/** Whether letters in front of a number stand for several things (C1, C2, T1, T2) and are not the rows of a plate. */
const initials = (marks: ReadonlyArray<Mark | null>) => {const own = new Set(marks.flatMap(mark => mark?.says === "mark" ? [mark.name] : []));return own.size > 1 && [...own].some(name => !/^[a-h]$/.test(name));};
/** Whether the last number of the names is always one of the same few in every group, and counts nothing (8000, 20000). */
function steady({marks}: Column, base: Values): boolean {
  if (marks.some(mark => !mark)) return false;
  const values = marks.map(mark => mark!.value), all = new Set(values);
  return all.size > 1 && all.size < 7 && !counting(values) && [...holders(base).values()].every(own => own.length >= 2 * all.size && new Set(own.map(field => values[field])).size === all.size);
}
/** The numbers and letters that differ among the images of one group and one run, and do not count images. */
function openMarks(numbers: readonly Column[], base: Values, names: Names): {open: Column[]; /** Those of which nearly every image has one of its own. */ single: Set<Column>} {
  const {size} = names, open = numbers.filter(column => column.last && (steady(column, base) || initials(column.marks))), single = new Set<Column>();
  let known = joint(size, base, ...open.map(({ids}) => ids));
  for (const level of names.levels) for (const column of numbers) {
    if (column.level !== level || column.last || open.includes(column) || follows(column.ids, known)) continue;
    // Behind the count of an image (Pos0_GL10) the numbers are those of images.
    const given = [...column.marks.keys()].filter(field => column.marks[field]), start = (field: number) => column.marks[field]!.start;
    if (given.every(field => names.counts(level, field).some(({end}) => end <= start(field)) || numbers.some(other => other.last && other.level === level && other.marks[field] && other.marks[field].start < start(field)))) continue;
    open.push(column);
    if (given.length < 1.5 * new Set(given.map(field => known[field] * (size + 1) + column.ids[field])).size) single.add(column);else known = joint(size, known, column.ids);
  }
  return {open, single};
}

const unit = ({key, text, level}: Told): Unit => ({id: key, label: text, source: {place: level === STEM ? "name" : "folder", text}});
/** The texts of a mark in the order of their numbers. */
const inOrder = (marks: ReadonlyArray<Mark | null>) => [...new Map(marks.filter(mark => mark !== null).sort((a, b) => natural.compare(a.name, b.name) || a.value - b.value || natural.compare(a.text, b.text)).map(mark => [`${mark.name}${mark.key}`, mark.text])).values()];
/** The one reading of an open mark that is offered: the outermost that nearly all images have and that would give units of
 * several images each. */
function proposalOf(open: readonly Column[], known: Known, idOf: (field: number) => string): Proposal | null {
  const {names: {size}, groups, group} = known, labels = groups?.values ?? [];
  for (const {last, level, marks} of open) {
    const given = marks.filter(mark => mark !== null), letters = new Set(given.map(mark => mark.name)), several = letters.size > 1, [name] = letters, values = given.map(({value}) => value), lengths = given.map(({text}) => text.replace(/\D/g, "").length);
    // Four digits can be a day (0304); long numbers are those of animals and patients, unless they belong to a word (KD0035).
    const day = lengths.every(length => length === 4) && values.every(value => Math.floor(value / 100) < 13 && value % 100 > 0 && value % 100 < 32), long = !day && lengths.every(length => length > 2);
    if (given.length < 0.9 * size || (several ? !initials(marks) || letters.has("") : last || name && !/^(?:[emnpr#]|letter)$/.test(name) || long && given.some(({glued}) => glued) || labels.length && !long && !day && !counting(values))) continue;
    // Letters that differ stand for groups (C1, C2, T1, T2). Patients and mice (P1, m1, a long number), and what is counted
    // within a wild type and a knockout or in a tissue, are animals; other marks are groups where there are none yet, else runs.
    const animal = !several && !day && (long || /^[pm]$/.test(name) || !/^[ner]$/.test(name) && (born(labels) || known.names.living())), kind = animal ? "animal" as const : !several && (labels.length || day || /^[ner]$/.test(name)) ? "run" as const : "group" as const;
    const told = marks.map((mark): Told | null => mark && {key: several ? mark.name : `${mark.name} ${mark.key}`, text: several ? mark.text.replace(/\d+$/, "") : mark.text, level, start: mark.start}), own = animal ? individuals(told, known) : told.map(() => "");
    const units = new Map(told.flatMap((mark, field) => mark ? [[field, {...mark, key: `${mark.key} ${own[field]}`.trim()}] as const] : [])), holds = new Map<string, Set<number>>();
    for (const [field, {key}] of units) holds.set(key, (holds.get(key) ?? new Set()).add(group[field]));
    if (holds.size < 2 || given.length < 2 * holds.size) continue;
    return {kind, marks: several ? [...new Set([...units.values()].map(({text}) => text))].sort(natural.compare) : inOrder(marks), count: holds.size, matched: [...holds.values()].some(own => own.size > 1), units: new Map([...units].map(([field, mark]) => [idOf(field), unit(mark)]))};
  }
  return null;
}

/* ---- The reading ---- */

interface Named {id: string; path: string[]}
export function readExperiment(fields: readonly NamedField[]): ExperimentReading {
  return read(fields.map(({id, key, paths}) => ({id, path: written(key, paths)})).sort((a, b) => natural.compare(a.path.join("/"), b.path.join("/")) || (a.id < b.id ? -1 : 1)));
}
/** The reading of the fields without the odd ones: these have no group, and the words that only they have are said. */
function beside(all: readonly Named[], odd: Odd): ExperimentReading {
  const reading = read(all.filter((_, field) => !odd.has(field))), alone = [...odd].map(([field, text]) => [all[field].id, text] as const), marks = [...new Set(alone.map(([, text]) => text))].filter(Boolean);
  return {...reading, fields: new Map([...reading.fields, ...alone.map(([id]) => [id, {group: null, second: null, unit: null}] as const)]), unread: marks.length ? [...reading.unread, {why: "word", marks, of: new Map(alone)}] : reading.unread};
}
function read(all: readonly Named[]): ExperimentReading {
  const names = new Names(all.map(({path}) => path)), {size} = names, columns = names.levels.flatMap(level => columnsOf(names, level)), foreign = outsiders(columns, size);
  if (foreign.size) return beside(all, foreign);
  const varied = columns.filter(column => varies(column.ids) && !repeated(column, names)), said = varied.filter(({kind}) => kind === "word" || kind === "amount");
  // Where folders name the groups, words of the files that only go with one run are how it was written then.
  const folders = joint(size, ...said.filter(({level}) => level !== STEM).map(({ids}) => ids)), run = keysOf(names.outermost("run")), habits = varies(folders) ? said.filter(({level, ids}) => level === STEM && follows(ids, run)) : [];
  const words = said.filter(column => !habits.includes(column)), chosen = telling(words, size), odd = new Map([...strangers(words, joint(size, ...chosen.map(({ids}) => ids))), ...remarks(words, folders)]);
  if (odd.size) return beside(all, odd);

  let factors = factorsOf(words, chosen, size);
  // Names of which nearly every one says something else are notes, not conditions.
  const notes = factors.some(factor => factor.columns.length > 2 && distinct(factor.ids) > Math.max(12, size / 3)) || factors.length > 3 && distinct(joint(size, ...factors.map(({ids}) => ids))) > size / 2;
  if (notes) factors = [];
  // Right and left are two groups of one animal where the names tell no others; beside others they are taken together.
  const sides = factors.length || notes ? [] : varied.filter(({kind, marks}) => kind === "side" && marks.filter(Boolean).length >= 0.9 * size).slice(0, 1);
  if (sides.length) factors = [{columns: sides, ids: sides[0].ids}];
  const labels = (factor: Factor) => labelsOf(factor, factors.filter(other => other !== factor), columns, names);
  // A value without a word of its own (WT beside WT_dox) is only told together with another difference.
  const nameless = () => factors.length > 1 ? factors.find(factor => [...labels(factor).values()].some(text => !text)) : undefined;
  for (let own = nameless(); own; own = nameless()) {
    const bare = own, levels = new Set(bare.columns.map(({level}) => level)), others = factors.filter(factor => factor !== bare), near = others.find(factor => factor.columns.some(({level}) => levels.has(level))) ?? others.at(-1)!;
    factors = others.map(factor => factor === near ? together(size, near, bare) : factor);
  }
  const differences = factors.map(factor => differenceOf(factor, labels(factor), columns)), [first = null] = differences.map((difference, index) => ({difference, rank: rank(difference), index})).sort((a, b) => a.rank - b.rank || b.index - a.index).map(({difference}) => difference);
  // One word that some names have and the others have not is a remark as well as a group: nobody knows the other group.
  const groups = first && differences.length < 2 && first.values.length < 2 && first.at.includes(-1) ? null : first, further = [...differences.filter(difference => difference !== first), ...scaled(names)];
  const group = joint(size, ...groups ? [groups.at] : []), second = joint(size, ...further.map(({at}) => at)), cells = joint(size, group, second), seconds = holders(second), further_ = (field: number) => further.map(({values, at}) => values[at[field]]).filter(Boolean).join(" \u00b7 ");
  const known: Known = {names, columns: varied, groups, group, second, beside: field => [groups?.values[groups.at[field]], further_(field)].filter(Boolean).join(" "), notes, sides: sides.length > 0}, units = unitsOf(known);

  const base = joint(size, cells, units.ids), {open, single} = notes ? {open: [], single: new Set<Column>()} : openMarks(varied.filter(column => column.kind === "number" && column !== units.column), base, names);
  // Letters that differ (C1, P1, R1) look like the groups themselves: then nothing else is taken for them.
  const shown = open.some(({marks}) => initials(marks)) ? null : groups, order = [...seconds.keys()], held = holders(units.ids);
  held.delete(0);
  const of = (texts: ReadonlyArray<string | undefined>) => new Map(texts.flatMap((text, field): Array<[string, string]> => text === undefined ? [] : [[all[field].id, text]]));
  const inColumn = (why: Unread["why"], {marks}: Column): Unread => ({why, marks: inOrder(marks), of: of(marks.map(mark => mark?.text))});
  const toldOf = (why: Unread["why"], told: ReadonlyArray<Told | null>): Unread => ({why, marks: [...new Map(told.flatMap(own => own ? [[own.key, own.text] as const] : [])).values()].sort(natural.compare), of: of(told.map(own => own?.text))});
  // Runs, animals and days that differ and were not used; where no groups are told, the wells, dishes or slides that may hold them.
  const unused = (["run", "animal", "date"] as const).flatMap(says => names.every(says).filter(told => !follows(keysOf(told), says === "date" ? units.ids : base)));
  const places = groups ? [] : [names.outermost("image")].filter(told => {const ids = keysOf(told), count = distinct(ids.filter(Boolean));return count > 1 && size >= 2 * count && !follows(ids, base);});
  return {
    groups: shown?.values ?? [], control: shown && controlOf(shown.values),
    second: shown && further.length ? [...seconds.values()].map(([field]) => further_(field)) : [],
    units: {kind: units.kind, matched: [...held.values()].some(own => new Set(own.map(field => group[field])).size > 1), count: Math.max(1, held.size)},
    fields: new Map(all.map(({id}, field) => [id, {group: shown && shown.at[field] >= 0 ? shown.at[field] : null, second: shown && further.length ? order.indexOf(second[field]) : null, unit: units.told[field] && unit(units.told[field])}])),
    unread: [
      ...names.turned.map((turned): Unread => ({why: "order", marks: [...new Set(turned.values())], of: of(all.map((_, field) => turned.get(field)))})),
      ...habits.filter(({ids}) => !follows(ids, base)).map(column => inColumn("word", column)), ...first && !groups ? first.factor.columns.map(column => inColumn("word", column)) : [],
      ...unused.map(told => toldOf("unit", told)), ...places.map(told => toldOf("place", told)), ...open.map(column => inColumn("mark", column)),
    ],
    proposal: units.kind === "single" ? proposalOf(open.filter(column => !single.has(column)), known, field => all[field].id) : null,
  };
}
