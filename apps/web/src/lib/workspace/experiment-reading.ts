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
 *  - Whatever differs among images that are put together and was not used is said (`unread`), so that a mean never hides
 *    a difference that the names tell.
 *
 * The result depends neither on the order of the fields nor on anything but their names.
 */
import {controlGroup, isNuclei, wildOf, wordKind} from "./channel-words";
import {columnsOf, crossed, distinct, follows, holders, isNumber, isWord, joint, Names, numbered, repeated, STEM, varies, type Column, type Told, type Values} from "./experiment-columns";
import {counting, isColour, isControl, marksOf, ORIGINAL, REPEATED, SEVERAL, wordsOf, type Mark} from "./experiment-marks";
import {restOf} from "./import-plan";
import {forgetNames, splitPath} from "./name-parts";

/** A field as the list has it: one entry with the paths of all its files. */
export interface NamedField {id: string; paths: readonly string[]}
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
  /** `mark`: it can mean several things (P3, #1, a number, a minus sign that may be a hyphen). `unit`: a run, an animal or a
   * day that was not used, because only some names have it or each group has a day of its own. `place`: wells, dishes or
   * slides. `word`: a word on some images that makes no group; the images that only this word sets apart, and those that
   * show another one again (`crop`, `mask`, `.tif` beside the `.nd2` of the same name), have none. `order`: two words the other way round, taken for the same. */
  why: "mark" | "unit" | "place" | "word" | "order";
  /** The marks as they are written, in order, and which of them each field has. */
  marks: string[]; of: ReadonlyMap<string, string>;
  /** Where the marks stand, in the name or the folder of one image, with □ in their place (WT_□_2): two counts of one name are told apart by it. */
  where?: string;
}
/** What a name says at a place: `key` is the same for all that say the same, `text` is how it is written. */
export interface Said {key: string; text: string}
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
  /** A further difference between the fields (a cell line, a genotype, a time), empty when there is none. It is never averaged
   * over. No two names of groups or of its levels are the same, and none is longer than the screen shows. */
  second: string[];
  /** `single`: nothing says that there was more than one run. `matched`: a run or an animal holds several groups. */
  units: {kind: "run" | "animal" | "single"; matched: boolean; count: number};
  /** Numbered folders that hold the same groups each, of which the names do not say whether they are runs (Lot1/WT, Lot1/KO, Lot2/WT, Lot2/KO). */
  maybeRuns: boolean;
  /** Numbers of what is compared, of which the names say nothing more and that count nothing, each in several runs (the strains Y1286, Y1288, Y1319). */
  maybeGroups: boolean;
  fields: ReadonlyMap<string, FieldReading>;
  unread: Unread[];
  /** Whatever the names of each field say but the count of the image, used or not: what stands at each place where they can differ (its `group`,
   * `second` and `unit` as they are read, a day, a mark, a word, and the `place` that the image lies in). */
  said: ReadonlyMap<string, ReadonlyMap<string, Said>>;
  /** At most one, where the names tell no runs and no animals, or one run for all the images. */
  proposal: Proposal | null;
}

/** As many groups, levels and characters of a name as an experiment can have (experiment design 2.0.0, docs/methods.md). */
const GROUPS = 100, LEVELS = 50, LIMIT = 80;
const natural = new Intl.Collator("en", {numeric: true, sensitivity: "base"});
const keysOf = (told: ReadonlyArray<Told | null>) => numbered(told.map(own => own?.key));

/* ---- The control and the order of groups ---- */

/** The place of the one label that means a control; none where another one may (NT, NC). */
function controlOf(labels: readonly string[]): number | null {
  const words = labels.map(wordsOf), whole = controlGroup(labels), told = whole === null ? words.indexOf(controlGroup(words) ?? "\u0000") : labels.indexOf(whole);
  if (told >= 0 && !wildOf(labels, told)) return null;
  if (told >= 0) return whole === null && words.some((label, index) => index !== told && /(?:^| )n[tc](?: |$)/i.test(label)) ? null : told;
  // Of the genotypes +/+, +/- and -/- the first is the wild type; the signs of two words (Edu+_RFP+) are none. The dose of nothing
  // is no control by itself: cells without serum, glucose or an inducer are the treated ones.
  const signs = labels.map(label => /[+-][^\p{L}\p{Nd}+-]*[+-]/u.test(label) ? label.replace(/[^+-]/g, "") : ""), both = signs.indexOf("++");
  return both >= 0 && signs.lastIndexOf("++") === both && signs.some(own => own === "+-" || own === "--") ? both : null;
}
/** Groups that an animal is born with: the same number in two of them is never the same animal. */
const BORN = /^(?:wt|wildtype|ko|dko|tko|cko|het|hets|hom|homo|mut|mutant|tg|transgenic|floxed|flox|fl|cre|null|\u91ce\u751f\u578b|\u6b20\u640d)$/;
const born = (labels: readonly string[]) => labels.some(label => wordsOf(label).toLowerCase().split(" ").some(word => BORN.test(word)));
/** What was there before the treatment, or without it, stands first. */
const EARLY = /^(?:before|pre|baseline|minus|without|no)$|(?:\u524d|\u306a\u3057|\u7121\u3057?)$/;
/** The order of two values by what they have at one place: amounts by their size, +/+ before +/- and -/-. */
function order(a: Mark | null, b: Mark | null): number {
  // A name without the word is the plain one (WT beside WT dox), but `no virus` stands before `virus`.
  if (!a || !b) return (EARLY.test((a ?? b)?.key ?? "") ? -1 : 1) * (Number(!!a) - Number(!!b));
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

/** Two labels with the same letters and digits are one name: a blank, a hyphen or an underscore between two words says
 * nothing, but between two numbers it does. */
const alias = (label: string) => label.normalize("NFKC").toLowerCase().replace(/(?<=[\p{L}\p{N}])[\s_.-](?=[\p{L}\p{N}])/gu, (sign, at: number, text: string) => /\d/.test(text[at - 1]) && /\d/.test(text[at + 1]) ? "_" : "");
/** Words that say nothing without the one that they stand beside (no DMSO, collagen IV). */
const SIGN = /^(?:[+-]+|plus|minus|with|without|no|I{1,3}|IV|VI{0,3}|IX|X|\u3042\u308a|\u306a\u3057)$/i;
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
  const written = (field: number, level: number, whole: "" | "sign" | "all"): string => {
    const name = names.at(level, field), marks = names.marks(name), at = (from: readonly Column[]) => new Set(from.flatMap(column => column.level === level && column.marks[field] ? [column.marks[field].start] : []));
    const mine = at(own), other = at(foreign), same = (mark: Mark) => sharedBy(factor.ids[field], level).has(saying(mark)), several = level !== STEM || groups.get(factor.ids[field])!.length > 1;
    const isSign = (mark: Mark | undefined) => !!mark && mine.has(mark.start) && /^[+-]+$/.test(mark.key), beside = new Set(marks.filter((mark, at) => mark.says === "word" && (isSign(marks[at - 1]) && mark.glued || isSign(marks[at + 1]) && marks[at + 1].glued)).map(({start}) => start));
    let fits = (mark: Mark) => mine.has(mark.start) || whole && !other.has(mark.start) && (whole === "all" ? isWord(mark) || mark.says === "side" : beside.has(mark.start));
    // A value without any word is told by a mark that all of its fields have, and not those of the others (N2 beside pdl-1, 1G beside uG).
    if (!marks.some(fits)) fits = mark => (mark.says === "mark" ? mark.name.length < 2 : mark.says === "number" && /^\d+[a-z]$/.test(mark.key)) && !other.has(mark.start) && same(mark) && !names.constant(level, mark);
    let from = marks.findIndex(fits), to = marks.findLastIndex(fits);
    if (from < 0) return "";
    // A number written on to a word goes with it where all fields of the value have it (MKL1, IL-18, SRRM2_FL).
    const onto = (at: number) => marks[at].glued || several && (marks[at].name === "letter" ? /^[-_ ]$/ : level === STEM ? /^-$/ : /^[-_]$/).test(name.slice(marks[at - 1].end, marks[at].start));
    while (from > 0 && marks[from].glued && !other.has(marks[from - 1].start) && (marks[from - 1].says === "word" || marks[from - 1].says === "number")) from--;
    while (to + 1 < marks.length && isNumber(marks[to + 1]) && !other.has(marks[to + 1].start) && onto(to + 1) && same(marks[to + 1])) to++;
    const shown = marks.slice(from, to + 1), left = shown.filter(mark => mark.says !== "none" && !other.has(mark.start) && (isWord(mark) || mark.says === "side" || isNumber(mark) && same(mark)));
    return left.length === shown.length ? name.slice(shown[0].start, shown.at(-1)!.end) : left.map((mark, at) => `${at && left[at - 1].end < mark.start ? " " : ""}${mark.text}`).join("");
  };
  /** The writing that most fields of a value have; a long list is judged by its first names. `whole`: with the word that a sign is written on
   * to (+Dox), or with all that every field has there, when a value has no word of its own (Macro beside LA_Macro). */
  const labels = (whole: "" | "sign" | "all") => new Map([...groups].map(([id, fields]) => {
    const found = new Map<string, number>();
    for (const field of fields.slice(0, 24)) {
      // What a folder says already is not written again for the file (10uM/10uM_1).
      const texts = used.map(level => written(field, level, whole)).filter(Boolean), text = texts.filter((own, at) => !texts.slice(0, at).some(before => alias(before) === alias(own))).join(" ");
      found.set(text, (found.get(text) ?? 0) + 1);
    }
    return [id, [...found].sort((a, b) => Number(controlGroup([b[0]]) !== null) - Number(controlGroup([a[0]]) !== null) || b[1] - a[1] || natural.compare(a[0], b[0]))[0][0]];
  }));
  const told = (own: Map<number, string>) => [...own.values()].every(text => text && !SIGN.test(text)), short = labels("");
  if (told(short)) return short;
  const signed = labels("sign");
  return told(signed) ? signed : labels("all");
}
/** The labels in at most as many characters as the screen shows, without making two of them the same. */
function fitted(labels: readonly string[]): string[] {
  const long = labels.map(label => [...label].length > LIMIT), cuts: Array<(text: string[]) => string[]> = [text => [...text.slice(0, LIMIT - 1), "\u2026"], text => [...text.slice(0, LIMIT / 2 - 1), "\u2026", ...text.slice(-LIMIT / 2)], text => ["\u2026", ...text.slice(1 - LIMIT)]];
  const tried = cuts.map(cut => labels.map((label, index) => long[index] ? cut([...label]).join("") : label));
  return long.includes(true) ? tried.find(own => new Set(own).size === new Set(labels).size) ?? labels.map((label, index) => long[index] ? `${[...label].slice(0, LIMIT - 8).join("")}\u2026 ${index + 1}` : label) : [...labels];
}
function differenceOf(factor: Factor, labels: ReadonlyMap<number, string>, columns: readonly Column[]): Difference {
  const first = new Map([...holders(factor.ids)].map(([id, [field]]) => [id, field])), own = columns.filter(({kind, ids, last}) => kind !== "number" && !last && varies(ids) && follows(ids, factor.ids));
  const ids = [...labels.keys()].sort((a, b) => own.reduce((by, {marks}) => by || order(marks[first.get(a)!], marks[first.get(b)!]), 0) || natural.compare(labels.get(a)!, labels.get(b)!));
  const control = controlOf(ids.map(id => labels.get(id)!));
  if (control !== null) ids.unshift(...ids.splice(control, 1));
  // Fields without a word of their own say no group. Names that say the same are one, however they are written.
  const size = holders(factor.ids), told = new Map<string, number[]>();
  for (const id of ids.filter(id => labels.get(id))) {const key = alias(labels.get(id)!);told.set(key, [...told.get(key) ?? [], id]);}
  const same = [...told.values()];
  return {factor, values: fitted(same.map(own => labels.get([...own].sort((a, b) => size.get(b)!.length - size.get(a)!.length)[0])!)), at: factor.ids.map(id => same.findIndex(own => own.includes(id)))};
}
/** Images at several magnifications are not averaged either. A name that leaves it out says nothing about it. */
function scaled(names: Names): Difference[] {
  const lens = names.outermost("lens"), ids = keysOf(lens), texts = new Map(lens.flatMap((own, field) => own ? [[ids[field], own.text] as const] : [])), order = [...texts.keys()].sort((a, b) => natural.compare(texts.get(a)!, texts.get(b)!));
  return texts.size < 2 ? [] : [{factor: {columns: [], ids}, values: order.map(id => texts.get(id)!), at: ids.map(id => order.indexOf(id))}];
}
const COLOUR = 6, says = ({columns}: Factor, test: (mark: Mark | null) => boolean) => columns.length > 0 && columns.every(({marks}) => marks.every(test));
/** Whether every image has one of several colours there. One word that only some have (UV) was done to them. */
const isChannel = ({factor}: Difference) => says(factor, mark => !!mark && isColour(mark.text)) || isSeen(factor);
/** Nuclei beside what else is seen of a cell (nuclei, actin). */
const isSeen = (factor: Factor) => says(factor, mark => !!mark && (isColour(mark.text) || wordKind(mark.text) === "structure")) && factor.columns.some(({marks}) => marks.some(mark => mark && isNuclei(mark.text)));
/** The groups are what was done to the cells: a difference with the control of a treatment goes before one with a wild
 * type, words before doses, and times last. */
function rank({values, factor}: Difference): number {
  // A word that the plan knows for a colour stays one also where it leaves the pictures apart: no group beside anything else, and no
  // further difference. What the images of a group show is compared colour by colour, and the word is said (`unsaid`).
  // Of two the proteins that cells express are the sample, and nuclei and actin what is seen of it.
  if (isSeen(factor) || says(factor, mark => !mark || isColour(mark.text))) return says(factor, mark => !mark || wordKind(mark.text) === "protein") ? COLOUR : COLOUR + 1;
  const control = controlOf(values), kinds = new Set(factor.columns.flatMap(({marks}) => marks.flatMap(mark => mark ? [mark.says === "amount" ? mark.name : mark.name === "t" ? "time" : "word"] : [])));
  return control !== null ? born([values[control]]) ? 1 : 0 : kinds.size === 1 && kinds.has("time") ? 5 : kinds.has("word") ? 3 : 2;
}

/* ---- Images that do not belong to the others ---- */

/** The fields that are set aside, each with the words that only it has. */
type Odd = Map<number, string>;
/** A name without its case and its separators; what stands between two numbers stays. */
const bareOf = (text: string) => text.toLowerCase().replace(/[\s_.()-]+/g, " ").trim();
/** Entries with the folders and the name of another one, which show the same field once more: the file of a microscope that was saved
 * as a picture too (ant.nd2, ant.tif, or ant/ant.tif in a folder of its own), and the picture of all colours beside the colours
 * (4x_ch00.tif, 4x_ch01.tif, 4x.tif). The one that holds the most stays. */
function twins(all: readonly Named[]): Odd {
  const found: Odd = new Map(), place = ({path}: Named) => {const own = path.map(bareOf);return (own.length > 1 && own.at(-2) === own.at(-1) ? own.slice(0, -1) : own).join("/");};
  for (const fields of holders(numbered(all.map(place))).values()) {
    const best = all[fields.reduce((a, b) => all[b].holds > all[a].holds ? b : a)];
    for (const field of fields) if (all[field].holds < best.holds) found.set(field, all[field].taken ?? (all[field].ending === best.ending ? all[field].file : all[field].ending));
  }
  return found;
}
/** Pictures that show another one of the list again, as a mask, edited or enlarged (WT_3_mask, WT_3_crop beside WT_3):
 * counted as well, an image would weigh twice. An enlarged one need not have the number of its original. */
function copies(names: Names): Odd {
  // The three-dimensional view of a picture has its name with 3D behind it.
  const again = (mark: Mark) => mark.says === "none" ? mark.name !== "" : mark.says === "number" && mark.key === "3d";
  if (!names.paths.some(path => path.some(name => names.marks(name).some(again)))) return new Map();
  const cut = new Map<string, {bare: string; said: string[]; words: string[]; enlarged: boolean}>(), parts = (name: string) => {
    const known = cut.get(name), marks = names.marks(name);
    if (known) return known;
    let text = "", end = 0;
    for (const mark of marks) if (again(mark) || mark.says === "none" || ORIGINAL.test(mark.key)) {text += `${name.slice(end, mark.start)} `;({end} = mark);}
    const own = {bare: bareOf(text + name.slice(end)), words: marks.filter(again).map(({text}) => text), enlarged: marks.some(({says, name}) => says === "none" && name === "enlarged"),
      said: marks.filter(mark => !again(mark) && !isNumber(mark) && !/^(?:none|image|lens)$/.test(mark.says) && !ORIGINAL.test(mark.key)).map(({key}) => key)};
    cut.set(name, own);return own;
  };
  const all = names.paths.map(path => {
    const own = path.map(parts);
    return {words: own.flatMap(({words}) => words), enlarged: own.some(({enlarged}) => enlarged), bare: own.map(({bare}) => bare).filter(Boolean).join("/"), said: own.flatMap(({said}) => said).join(" ")};
  });
  // Of pictures with the same name otherwise the one with the fewest of these words is the original.
  const fewest = (of: (field: number) => string) => {const found = new Map<string, number>();all.forEach(({words}, field) => {const key = of(field);found.set(key, Math.min(words.length, found.get(key) ?? Infinity));});return found;}, whole = fewest(field => all[field].bare), groups = fewest(field => all[field].said);
  return new Map(all.flatMap(({words, enlarged, bare, said}, field) => words.length > whole.get(bare)! || enlarged && words.length > groups.get(said)! ? [[field, words.join(" ")] as const] : []));
}
/** A few among many: one, or less than a tenth. */
const few = (count: number, size: number) => count > 0 && size > 2 && (count < 2 || count < size / 10);
/** Whether a word is a condition also where only one image has it: a dose, a time, a control. */
const condition = (mark: Mark) => mark.says === "amount" || isControl(mark.text);
const texts = (marks: readonly Mark[]) => marks.map(({text}) => text).join(" ");
/** Fields that have no word in common with any other, where nearly all others have (an overview among the images of an
 * experiment, `scale bar.tif`), or a word where nearly all others have none. */
function outsiders(columns: readonly Column[], size: number): Odd {
  const said = (test: (mark: Mark) => boolean) => Array.from({length: size}, (_, field) => columns.flatMap(({marks}) => marks[field] && test(marks[field]) ? [marks[field]] : [])), words = said(isWord), marked = said(mark => mark.says === "mark" && /^[a-z]$/.test(mark.name));
  // A name without a word may be told by a letter with its number (c8-1 beside WT).
  const own = words.map((marks, field) => marks.length ? marks : marked[field]), users = new Map<string, number>();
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
  const found: Odd = new Map(), groups = holders(folders), named = [...groups.values()].filter(([field]) => words.some(({level, marks}) => level !== STEM && marks[field]));
  if (named.length > 1) for (const {level, ids, marks} of words) {
    if (level !== STEM || follows(ids, folders) || [...holders(ids)].some(([id, fields]) => id && new Set(fields.map(field => folders[field])).size > 1)) continue;
    for (const own of named) {
      const [[most, usual]] = [...holders(own.map(field => ids[field]))].sort((a, b) => b[1].length - a[1].length || a[0] - b[0]);
      // Where the most of the images of a folder would be set aside, its words are samples or conditions of their own.
      if (usual.length > own.length / 2) for (const field of own) if (ids[field] !== most) found.set(field, marks[field]?.text ?? "");
    }
  }
  return found;
}

/* ---- Runs, animals and what stays open ---- */

/** Two groups of one body: its sides, or before and after something, which a dish or a place in it has as well. */
type Opposite = "sides" | "times" | null;
const OPPOSITE: ReadonlyArray<[NonNullable<Opposite>, one: string, other: string]> = [
  ["sides", "left", "right"], ["sides", "lt", "rt"], ["sides", "l(?![a-z])", "r(?![a-z])"], ["sides", "links", "rechts"], ["sides", "gauche", "droite?"], ["sides", "ipsi", "contra"], ["sides", "\u5de6", "\u53f3"],
  ["sides", "\u60a3\u5074", "\u5065\u5074"], ["sides", "\u540c\u5074", "\u5bfe\u5074"], ["times", "before", "after"], ["times", "pre", "post"], ["times", "(?<!\u5348)\u524d", "(?<!\u5348)\u5f8c"],
];
/** What two groups are to each other whose names differ only by such a word (left leg, right leg). */
function oppositeOf(labels: readonly string[]): Opposite {
  const without = (label: string, word: string) => {const text = label.normalize("NFKC").toLowerCase(), found = new RegExp(`(?<![a-z])${word}`);return found.test(text) ? text.replace(found, "\u0000") : null;};
  return labels.length === 2 ? OPPOSITE.find(([, one, other]) => [labels, [labels[1], labels[0]]].some(([a, b]) => {const own = without(a, one);return own !== null && own === without(b, other);}))?.[0] ?? null : null;
}
/** Whether nearly every value of a mark has images in both of two groups, as many in the one as in the other. `all`: every one. */
function balanced(ids: Values, group: Values, all: boolean): boolean {
  const values = [...holders(ids)].filter(([id]) => id).map(([, fields]) => [...holders(fields.map(field => group[field])).values()].map(own => own.length)), rest = values.filter(held => held.length !== 2 || held[0] !== held[1]).length;
  return values.length - rest > 1 && (!rest || !all && values.length - rest > 2 && few(rest, values.length));
}
/** A number in a circle is what a person calls a thing by. Any other may count the pictures, also in front of a side (4KI1B1L, 4KI1B2L). */
const CIRCLED = /^[\u2460-\u2473\u3251-\u325f\u32b1-\u32bf]$/;

interface Known {names: Names; columns: readonly Column[]; groups: Difference | null; group: Values; second: Values; beside: (field: number) => string; notes: boolean; opposite: Opposite;
  /** In how many colours the plan left the pictures of one image apart, as far as their names tell; else 1. */
  colours: number}
interface Units {kind: "run" | "animal" | "single"; told: Array<Told | null>; ids: number[]; column: Column | null}
const before = (a: Told, b: {level: number; start: number}) => a.level < b.level || a.level === b.level && a.start < b.start;
/** What tells two animals of the same number apart: nothing where one animal holds several groups, because they are
 * written inside it (mouse1/left, Patient 1_before) and it is not born with them (WT, KO), else its group. */
function individuals(marks: ReadonlyArray<Told | null>, {groups, group, beside, opposite}: Known): string[] {
  const several = [...holders(keysOf(marks))].some(([id, fields]) => id && new Set(fields.map(field => group[field])).size > 1), inside = (mark: Told, field: number) => (groups?.factor.columns ?? []).every(({level, marks}) => !marks[field] || before(mark, {level, start: marks[field].start}));
  const one = opposite === "sides" || !several || !born(groups?.values ?? []) && marks.every((mark, field) => !mark || inside(mark, field));
  return marks.map((_, field) => one ? "" : beside(field));
}
/** Words with a number written on to them that count samples or people, as the names of folders. \u691c\u4f531/WT, \u691c\u4f531/KO, \u691c\u4f532/WT, \u691c\u4f532/KO and KO1/DMSO, KO1/drug, KO2/DMSO,
 * KO2/drug have the same form: that the first are repeats and the others two lines, only the word can tell. A word that is not here is taken for a name
 * (`named`), and so is TR, a technical repeat. BR, a biological one, is a run wherever it stands, as Rep is (experiment-marks.ts). */
const COUNTS_REPEATS = /^(?:ex|tests?|bio|biol|pt|pat|hd|ms|\u691c\u4f53|\u57f9\u990a|\u8a66\u884c|\u56de|\u6a19\u672c|\u8a66\u6599|\u30b5\u30f3\u30d7\u30eb)$/i;
/** Steps of the work (a transfection, a staining). They count the repeats only where the names say nothing else of these: within a day or an n they are parts of it. */
const COUNTS_STEPS = /^(?:tx|if|ip|chip|stain(?:ing)?)$/i;
/** The word in front of the number of a column, and whether the number is written on to it. */
const wordAt = (names: Names, level: number, field: number, {start}: Mark) => {const [text = "", word = ""] = /(\p{L}+)[ _.-]?$/u.exec(names.at(level, field).slice(0, start)) ?? [];return {word, on: text === word};};
/** Whether the number belongs to the name of something (KO1, KO 2, sg1). */
const inName = (names: Names, level: number, field: number, mark: Mark) => {const {word, on} = wordAt(names, level, field, mark);return !!word && (on ? !COUNTS_REPEATS.test(word) && !COUNTS_STEPS.test(word) : BORN.test(word.toLowerCase()));};
/** A numbered folder that holds the same groups as the next is a run (1/WT, 1/KO, 2/WT, 2/KO; Dataset I, Dataset II), but
 * not one in the folder of a group (WT/1, KO/1), nor one whose number belongs to its name (KO1/DMSO, KO2/DMSO). Letters are the panels of a figure (Fig 4/C, 2A). `groups`: the places
 * that tell the groups; `cells`: what they say. What the names state (a day, a run, an n) goes before it: only where every one of these lies within one
 * such folder is the folder the run (\u691c\u4f531/20250310, \u691c\u4f532/20250317). */
function numberedFolder(columns: readonly Column[], groups: readonly Column[], cells: Values, names: Names): Column | undefined {
  const counts = ({level, marks}: Column, words: RegExp) => level !== STEM && marks.some((mark, field) => mark && words.test(wordAt(names, level, field, mark).word));
  const stated = [names.outermost("run"), names.outermost("date"), names.outermost("mark", "n")].filter(told => told.some(Boolean)), samples = columns.some(column => counts(column, COUNTS_REPEATS));
  // An n that is counted anew in every folder counts within it, where the folder is a sample itself (Pt1/n1, Pt1/n2, Pt2/n1, Pt2/n2).
  const free = (column: Column) => counts(column, COUNTS_STEPS) ? !stated.length && !samples
    : stated.every(told => !varies(keysOf(told)) || follows(column.ids, keysOf(told)) || told.every(own => !own || own.key.startsWith("n ") && own.level > column.level));
  return groups.length ? columns.find(column => {
    const {level, kind, marks, ids} = column, told = marks.every(mark => mark?.says === "mark" && REPEATED.test(mark.name)), plain = marks.every(mark => mark?.says === "number" && /^\d+$/.test(mark.key)) && !marks.some((mark, field) => inName(names, level, field, mark!)) && counting(marks.map(mark => mark!.value));
    return level !== STEM && (told || plain) && free(column) && kind === "number" && groups.every(own => own.level > level) && !columns.some(other => other !== column && other.level === level) && crossed(ids, cells);
  }) : undefined;
}
/** Whether a number belongs to the name of what is compared, and every group has the same few (KO1_DMSO, KO1_drug, KO2_DMSO, KO2_drug): two lines,
 * guides or clones are never one group. Not a number behind the name of the group itself (WT1, WT2, KO1, KO2). A word that is not known counts what it
 * likes in the folder of a group (WT/WF1, KO/WF1), and beside its name when it is written small (N2_pl1, N2_pl2); elsewhere it is a name as well (MKL1_DMSO, Lot1/WT). */
function named(names: Names, {level, kind, marks, ids, last}: Column, group: Values, groups: readonly Column[]): boolean {
  const given = [...marks.keys()].filter(field => marks[field]), words = given.map(field => wordAt(names, level, field, marks[field]!)), [{word, on} = {word: "", on: false}] = words;
  if (kind !== "number" || given.length < 0.9 * marks.length || words.some(own => own.word !== word || own.on !== on) || !crossed(ids, group)) return false;
  // At the end of a name a number counts the images, but for a few that are written on to such a word (DMSO_KO1, DMSO_KO2).
  if (last && (!on || distinct(ids) > 4)) return false;
  if (BORN.test(word.toLowerCase()) || on && LINES.test(word)) return given.every(field => marks[field]!.says === "number" || marks[field]!.name === "#");
  return !last && given.every(field => marks[field]!.says === "number" && inName(names, level, field, marks[field]!)) && distinct(ids) < 5 && word !== "TR" && word.length > 1
    && (groups.every(own => own.level > level) || groups.some(own => own.level === level) && /^\P{Ll}/u.test(word));
}
/** Words that a cell line, a guide or an RNA is numbered behind. */
const LINES = /^(?:sg|sh|si|sgRNA|gRNA|shRNA|siRNA|guide|[Ll]ine|[Cc]lone|cl)$/;
/** The n of a paper (N=1, N=2; n1, n2, n3): an independent run where every one holds the same groups. Not where it may be an animal, which
 * the groups of a run would wrongly be matched by: within a wild type and a knockout, or in a tissue. Without the sign of equality it may
 * count the images, unless it holds several. */
function numberedSample({names, columns, groups, group, second}: Known): Column | undefined {
  const cells = joint(names.size, group, second), of = groups?.factor.columns ?? [];
  // Of two (N1_n3) the first is the experiment, and the other what was counted in it.
  return columns.filter(({marks}) => marks.some(mark => mark?.name === "n" || mark?.name === "r")).slice(0, 1).find(({kind, level, marks, ids, last}) => {
    const given = marks.filter(mark => mark !== null), inside = of.some(own => own.level < level || own.level === level && own.marks.some((mark, field) => mark && marks[field] && mark.start < marks[field].start));
    // R1, R2, R3 are repeats, whatever they are of.
    const repeat = given.length > 0 && given.every(({name, text}) => name === "r" && !/0\d/.test(text));
    return kind === "number" && given.length >= 0.9 * names.size && (repeat || given.every(({name, text}) => name === "n" && (text.includes("=") || !last))) && Math.min(...given.map(({value}) => value)) === 1 && counting(given.map(({value}) => value))
      && crossed(ids, cells) && !(inside && (!repeat && born(groups?.values ?? []) || names.living()));
  });
}
/** Patients and mice by a letter (P1, M12), or by # in groups that an animal is born with, that are operated on, or of which the control has several:
 * where each of them is in one group alone, and every group has several. */
function numberedAnimal({names, columns, groups, group}: Known): Column | undefined {
  const several = ({ids}: Column, which: readonly number[]) => which.every(own => new Set(ids.filter((_, field) => groups!.at[field] === own)).size > 1);
  return !groups ? undefined : columns.find(column => {
    const {kind, marks, ids} = column, given = marks.filter(mark => mark !== null);
    if (kind !== "number" || given.length < 0.9 * names.size || !follows(group, ids) || !several(column, groups.values.map((_, at) => at))) return false;
    const control = controlOf(groups.values);
    return given.every(({name}) => name === "p") || given.every(({name}) => name === "m") || given.every(({name}) => name === "#") && (control !== null || born(groups.values) || names.living());
  });
}
/** The runs or the animals that the names tell without doubt. */
function unitsOf(known: Known): Units {
  const {names, columns, groups, group, second, notes, opposite} = known, {size} = names;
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
  // Names that all say Experiment 1 tell nothing about the runs in it.
  if (runs && (runs !== exp || varies(keysOf(runs)))) return made("run", runs);
  // A day is a run when at least two groups were taken on it, the same ones on several days.
  const days = date && [...holders(keysOf(date))].filter(([id]) => id).map(([, fields]) => new Set(fields.map(field => group[field])).size);
  if (date && crossed(keysOf(date), group) && days!.filter(count => count > 1).length > days!.length / 2) return made("run", date);
  const folder = numberedFolder(columns, groups?.factor.columns ?? [], joint(size, group, second), names);
  const sample = numberedSample(known);
  // The n that the names state goes before a folder that says no more than a number (1/n1, 1/n2, 2/n1, 2/n2).
  const says = folder && wordAt(names, folder.level, 0, folder.marks[0]!).word;
  if (folder && (!sample || says && COUNTS_REPEATS.test(says))) return {...made(opposite === "sides" ? "animal" : "run", folder.marks.map((mark, field): Told => ({key: mark!.key, text: names.at(folder.level, field), level: folder.level, start: mark!.start}))), column: folder};
  if (sample) return {...made("run", sample.marks.map((mark): Told | null => mark && {key: mark.key, text: mark.text, level: sample.level, start: mark.start})), column: sample};
  const own = numberedAnimal(known);
  if (own) return {...made("animal", own.marks.map((mark): Told | null => mark && {key: mark.key, text: mark.text, level: own.level, start: mark.start})), column: own};
  // The two sides are of one body, and a number in a circle in front of them says which.
  const body = opposite === "sides" && !varies(second) ? columns.find(({kind, last, marks, ids}) => kind === "number" && !last && marks.filter(mark => mark && CIRCLED.test(mark.text)).length >= 0.9 * size && balanced(ids, group, false)) : undefined;
  if (body) return {...made("animal", body.marks.map((mark): Told | null => mark && {key: mark.key, text: mark.text, level: body.level, start: mark.start})), column: body};
  return runs ? made("run", runs) : {kind: "single", told: new Array(size).fill(null), ids: new Array(size).fill(0), column: null};
}

/** Whether a mark that is not explained parts the groups: every one, in the same two to four (P7, P14, P28; H1, H2, H3; 1000 and 3000), or in the
 * times that begin with T0. Not the letters of what is counted: sites, channels, sections, wells, repeats, mice, patients and passages (P1, P2). */
function parts({kind, marks, ids, last}: Column, group: Values): boolean {
  const given = marks.filter(mark => mark !== null), [name] = given.map(mark => mark.name), values = [...new Set(given.map(({value}) => value))], least = Math.min(...values);
  if (kind !== "number" || given.length < 0.9 * marks.length || given.some(mark => mark.name !== name) || values.length < 2 || !crossed(ids, group)) return false;
  if (name === "t") return !last && least === 0 && values.length < 13;
  if (values.length > 4) return false;
  if (name === "") return least > 99 && values.every(value => value % 50 === 0) && !counting(values);
  return !last && name.length < 2 && /^[a-z]$/.test(name) && !/[cfimnrsvwxyz]/.test(name) && (!/[a-hp]/.test(name) || (name === "p") !== counting(values));
}
/** Whether letters in front of a number stand for several things (C1, C2, T1, T2) and are not the rows of a plate. */
const initials = (marks: ReadonlyArray<Mark | null>) => {const own = new Set(marks.flatMap(mark => mark?.says === "mark" ? [mark.name] : []));return own.size > 1 && [...own].every(name => name.length < 2) && [...own].some(name => !/^[a-h]$/.test(name));};
/** Whether the last number of the names is always one of the same few in every group, and counts nothing (8000, 20000). */
function steady({marks}: Column, base: Values): boolean {
  if (marks.some(mark => !mark)) return false;
  const values = marks.map(mark => mark!.value), all = new Set(values);
  return all.size > 1 && all.size < 7 && !counting(values) && [...holders(base).values()].every(own => own.length >= 2 * all.size && new Set(own.map(field => values[field])).size === all.size);
}
/** The numbers and letters that differ among the images of one group and one run, and do not count images. */
function openMarks(numbers: readonly Column[], base: Values, names: Names, bodies: ReadonlySet<Column>): {open: Column[]; /** Those of which nearly every image has one of its own. */ single: Set<Column>} {
  const {size} = names, open = numbers.filter(column => column.last && (steady(column, base) || initials(column.marks) || bodies.has(column))), single = new Set<Column>();
  let known = joint(size, base, ...open.map(({ids}) => ids));
  for (const level of names.levels) for (const column of numbers) {
    // A number of the folder that the file name says again is told once.
    if (column.level !== level || column.last || open.some(({ids}) => follows(ids, column.ids) && follows(column.ids, ids)) || follows(column.ids, known)) continue;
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
/** The one reading of an open mark that is offered, unless it only counts the images: the outermost that nearly all images have and that would give units of
 * several images each. `bodies`: the marks that stand with both sides, or with before and after. */
function proposalOf(open: readonly Column[], known: Known, bodies: ReadonlySet<Column>, idOf: (field: number) => string): Proposal | null {
  const {names: {size}, groups, group, opposite, colours} = known, labels = groups?.values ?? [];
  for (const column of open) {
    const {level, marks} = column, last = (column.last || colours > 1 && [...holders(joint(size, column.ids, group)).values()].every(own => own.length <= colours)) && !bodies.has(column);
    const given = marks.filter(mark => mark !== null), letters = new Set(given.map(mark => mark.name)), several = letters.size > 1, [name] = letters, count = SEVERAL.test(name), values = given.map(({value}) => value), lengths = given.map(({text}) => text.replace(/\D/g, "").length);
    // Four digits can be a day (0304); long numbers are those of animals and patients, unless they belong to a word (KD0035).
    const day = lengths.every(length => length === 4) && values.every(value => Math.floor(value / 100) < 13 && value % 100 > 0 && value % 100 < 32), long = !day && lengths.every(length => length > 2);
    if (given.length < 0.9 * size || (several ? !initials(marks) || letters.has("") || follows(numbered(marks.map(mark => mark?.name)), group) : last || name && !count && !/^(?:[emnpr#]|letter)$/.test(name) || long && given.some(({glued}) => glued) || labels.length && !count && !long && !day && !counting(values))) continue;
    // Letters that differ stand for groups (C1, C2, T1, T2). Patients and mice (P1, m1, a long number), and what is counted
    // within a wild type and a knockout or in a tissue, are animals; other marks are groups where there are none yet, else runs.
    const animal = !several && !day && !count && (long || /^[pm]$/.test(name) || opposite === "sides" || !/^[ner]$/.test(name) && (opposite !== null || born(labels) || known.names.living())), kind = animal ? "animal" as const : !several && (labels.length || day || count || /^[ner]$/.test(name)) ? "run" as const : "group" as const;
    const told = marks.map((mark): Told | null => mark && {key: several ? mark.name : `${mark.name} ${mark.key}`, text: several ? mark.name.toUpperCase() : mark.text, level, start: mark.start}), own = animal ? individuals(told, known) : told.map(() => "");
    const units = new Map(told.flatMap((mark, field) => mark ? [[field, {...mark, key: `${mark.key} ${own[field]}`.trim()}] as const] : [])), holds = new Map<string, Set<number>>();
    for (const [field, {key}] of units) holds.set(key, (holds.get(key) ?? new Set()).add(group[field]));
    if (holds.size < 2 || given.length < 2 * holds.size) continue;
    return {kind, marks: several ? [...new Set([...units.values()].map(({text}) => text))].sort(natural.compare) : inOrder(marks), count: holds.size, matched: [...holds.values()].some(own => own.size > 1), units: new Map([...units].map(([field, mark]) => [idOf(field), unit(mark)]))};
  }
  return null;
}

/* ---- What is put together ---- */

/** What the pictures lie in: it may hold a run or an animal of its own, or only images. */
const PLACE = /^(?:well|dish|chamber|lane|slide|coverslip|cs|section|slice|r|c)$/;
/** What can only be the position or the count of a picture (XY01, Position 3, Series003); it need not be said. */
const POSITION = /^(?:im|image|img|pic|picture|photo|snap|snapshot|capture|acquisition|series|scene|fo?v|fld|field|view|pos|position|site|xy|f|tile|file|copy|part|\u8996\u91ce|\u4f4d\u7f6e|\u753b\u50cf|\u5199\u771f|)$/;
/** What was not used, in every field that has it, as it is written. `marks`: the marks themselves, where they are ordered by their numbers. */
interface Rest {why: Unread["why"]; of: ReadonlyArray<string | null>; marks: ReadonlyArray<Mark | null> | null; where?: string}
/** The name of the first field that has a mark there, with □ in its place. */
function whereOf(names: Names, at: ReadonlyArray<{level: number; start: number; text: string} | null>): string {
  const field = at.findIndex(own => own !== null);
  if (field < 0) return "";
  const {level, start, text} = at[field]!, name = names.at(level, field), before = [...name.slice(0, start)], behind = [...name.slice(start + text.length)];
  return `${before.length > 12 ? "\u2026" : ""}${before.slice(-12).join("")}□${behind.slice(0, 12).join("")}${behind.length > 12 ? "\u2026" : ""}${level === STEM ? "" : "/"}`;
}
/** Whatever still differs among images that are put together, and was not named yet, so that nothing is averaged without
 * a word. Only the count of the images goes without saying: the number at the end of a name, and what names call one
 * (Pos0, field 3). `cells`: what is taken for the same group and the same run or animal; 0 where there is no group.
 * `tell`: is given all that a field says there instead, also where something else says it already. */
function unsaid(names: Names, columns: readonly Column[], cells: Values, named: readonly Values[], taken: ReadonlyArray<string | null>, tell?: (field: number, place: string, key: string, text: string) => void): Rest[] {
  const {size} = names, found: Rest[] = [];
  let known = joint(size, cells, ...named), turn = 0;
  const look = (why: Unread["why"], keys: ReadonlyArray<string | null>, of: ReadonlyArray<string | null>, marks: Rest["marks"] = null, at: Parameters<typeof whereOf>[1] = []) => {
    turn++;
    if (tell) return keys.forEach((key, field) => {if (key !== null) tell(field, `${why === "place" ? "place" : "mark"} ${turn}`, why === "place" ? of[field]! : key, of[field] ?? key);});
    const ids = numbered(keys.map((key, field) => cells[field] ? key : null));
    if (!follows(ids, known) && !follows(numbered(of), known)) {found.push({why, of, marks, where: whereOf(names, at)});known = joint(size, known, numbered(of));}
  };
  /** Of several things that a path says, those that not all images put together have. */
  const lookAll = (why: Unread["why"], said: ReadonlyArray<ReadonlyMap<string, string>>) => {
    if (tell) return said.forEach((all, field) => {for (const [key, text] of all) tell(field, `word ${key}`, "", text);});
    const shared = new Map([...holders(cells)].map(([cell, fields]) => [cell, new Set([...said[fields[0]].keys()].filter(key => fields.every(field => said[field].has(key))))])), own = said.map((all, field) => [...all].filter(([key]) => !shared.get(cells[field])!.has(key)));
    look(why, own.map(all => all.map(([key]) => key).sort().join("|") || null), own.map(all => all.map(([, text]) => text).join(" ") || null));
  };
  // The words of a folder or a name, whatever their places, that not all images put together have there. A name need not
  // say what its folder is called (WT/WT_1, WT/2), but BEFORE says more in the folder `before and after`.
  const small = /^(?:of|the|and|in|on|at|for|from|by|to|an?)$/;
  /** Marks of a field with the level where they stand, one that stands twice counted twice. */
  const placed = (marks: ReadonlyArray<{level: number; mark: Mark}>) => {
    const own = new Map<string, string>();
    for (const {level, mark} of marks) {let count = 1;while (own.has(`${level} ${mark.key} ${count}`)) count++;own.set(`${level} ${mark.key} ${count}`, mark.text);}
    return own;
  };
  const words = names.paths.map((_, field) => placed(columns.flatMap(({level, marks}) => {const mark = marks[field];return mark && (isWord(mark) || mark.says === "side") && !small.test(mark.key) && !(level === STEM && names.echoes(field, level, mark.key)) ? [{level, mark}] : [];})));
  lookAll("word", words);
  for (const texts of names.hyphens) look("mark", texts, texts);
  for (const {level, marks} of columns) {
    if (!marks.some(isNumber)) continue;
    // A letter with a number (WT_m1, WT#1) may be more than the count of the images, and so is a number behind which letters count (1a, 1b, 2a),
    // or one that may be a time or an amount (3h, 4d).
    const parts = marks.map(mark => /^(\d+)[a-z]$/.exec(mark?.key ?? "")?.[1]), several = new Set([...holders(numbered(parts))].filter(([id, fields]) => id && new Set(fields.map(field => marks[field]!.key)).size > 1).map(([, [field]]) => parts[field]));
    look("mark", marks.map((mark, field) => !mark || !isNumber(mark) ? null : mark.says === "mark" || level !== STEM || mark.start < names.tail(field) || /\d[hdwmsgl]$/.test(mark.key) ? `${mark.name} ${mark.key}` : several.has(parts[field]) ? parts[field]! : null), marks.map(mark => isNumber(mark) ? mark!.text : null), marks.map(mark => isNumber(mark) ? mark : null), marks.map(mark => isNumber(mark) ? {level, start: mark!.start, text: mark!.text} : null));
  }
  // How a picture was made says no group, but some may be a part or a mask of another one.
  lookAll("word", names.paths.map((_, field) => placed(names.levels.flatMap(level => names.marks(names.at(level, field)).filter(({says}) => says === "none").map(mark => ({level, mark}))))));
  for (const told of names.every("lens")) look("mark", told.map(own => own && own.key), told.map(own => own && own.text), null, told);
  // The letter behind the count of an image says something of its own (region 14M, region 7C).
  for (const told of names.every("image")) look("mark", told.map(own => / \d+([a-z])$/.exec(own?.key ?? "")?.[1] ?? null), told.map(own => own && own.text), null, told);
  // Wells and slides may hold a run or an animal each, and other counts more than a position (cell 5_2, point 3, t01).
  for (const told of names.every("image")) for (const why of ["place", "mark"] as const) {
    const own = told.map((mark, field) => {const word = mark?.key.split(" ")[0] ?? "";return mark && (why === "place" ? PLACE.test(word) : !PLACE.test(word) && !POSITION.test(word) && !(/^(?:cell|nucleus|nuclei|roi|spot|\u7d30\u80de)$/.test(word) && mark.level === STEM && mark.start >= names.tail(field))) ? mark : null;});
    look(why, own.map(mark => mark && mark.key), own.map(mark => mark && mark.text), null, own);
  }
  // A picture alone has no other place where its colour is told: two colours are not averaged either.
  look("word", taken.map(text => text && alias(text)), taken);
  return found;
}

/* ---- The reading ---- */
/* ---- The reading ---- */

/** `path`: the folders and the name, as they are written. `taken`: what the plan took out of a picture that is a field alone.
 * `holds`: how much its files hold of what was seen. `joined`: whether it lies in several files. */
interface Named {id: string; path: readonly string[]; taken: string | null; file: string; ending: string; holds: number; joined: boolean}
const ENDING = /\.[a-z][a-z0-9]{1,4}$/i;
/** The files in which microscopes save a whole recording, and those of single pictures. */
const RECORDED = /\.(?:czi|zvi|lsm|nd2|lif|lof|oib|oif|oir|vsi|ims|dv|r3d|sld|scn|svs|ndpi|mrxs|qptiff|dm[34])$/i, SINGLE = /\.(?:tiff?|btf|tf[28]|stk|c01)$/i;
/** A recording holds everything, a photograph (JPEG, PNG) and what is no picture (.nd) the least; colours in files of their own hold
 * more than one picture of all, and that more than one colour alone. */
const holdsOf = (ending: string, files: number, taken: string | null) => (RECORDED.test(ending) ? 6 : SINGLE.test(ending) ? 3 : 0) + (files > 1 ? 2 : taken === null ? 1 : 0);
/** What the plan reads as the colour, the height or the time of a picture (import-plan.ts) is left out: it tells no group and
 * no run. A file of a microscope is called by its whole name. */
function namesOf(fields: readonly NamedField[]): Named[] {
  const rest = restOf(new Set(fields.flatMap(({paths}) => paths)));
  return fields.map(({id, paths}) => {
    const [first = ""] = [...paths].sort(), {folders, stem, ending: known} = splitPath(first), ending = known || (ENDING.exec(stem)?.[0] ?? ""), own = rest.get(first), taken = paths.length < 2 && own?.taken || null;
    return {id, path: own?.names ?? [...folders, stem.replace(ENDING, "")], taken, file: stem + known, ending, holds: holdsOf(ending, paths.length, taken), joined: paths.length > 1};
  });
}
export function readExperiment(fields: readonly NamedField[]): ExperimentReading {
  const all = namesOf(fields).sort((a, b) => natural.compare(a.path.join("/"), b.path.join("/")) || (a.id < b.id ? -1 : 1)), again = twins(all), reading = again.size ? beside(all, again) : read(all);
  forgetNames();
  return reading;
}
/** What the folders say that hold all of the images, where their names tell no groups: the group that all are of (Rep1/WT/1, Rep1/WT/2), and
 * what their one run is called. */
export function sharedPlace(fields: readonly NamedField[]): {run: string | null; group: string | null; stated: boolean} {
  const all = namesOf(fields).map(({path}) => path.slice(0, -1)), [first = []] = all, shared = first.filter((folder, at) => all.every(path => path[at] === folder)), whole = all.every(path => path.length === shared.length);
  forgetNames();
  const marks = shared.map(folder => marksOf(folder)), says = (at: number, kinds: readonly string[]) => marks[at]?.some(({says}) => kinds.includes(says)) ?? false;
  const inner = shared.length - 1, isGroup = whole && inner >= 0 && says(inner, ["word", "amount"]) && !says(inner, ["run", "date", "image"]) && !isColour(shared[inner]) ? inner : -1;
  const run = shared.findLastIndex((_, at) => at !== isGroup && says(at, ["run", "date"])), above = run >= 0 ? run : isGroup >= 0 ? isGroup - 1 : inner;
  return {run: shared[above] ?? null, group: shared[isGroup] ?? null, stated: run >= 0};
}
/** The reading of the fields without the odd ones: these have no group, and the words that only they have are said. */
function beside(all: readonly Named[], odd: Odd): ExperimentReading {
  const reading = read(all.filter((_, field) => !odd.has(field))), alone = [...odd].map(([field, text]) => [all[field].id, text] as const), marks = [...new Set(alone.map(([, text]) => text))].filter(Boolean);
  return {...reading, fields: new Map([...reading.fields, ...alone.map(([id]) => [id, {group: null, second: null, unit: null}] as const)]), said: new Map([...reading.said, ...alone.map(([id, text]) => [id, new Map([["alone", {key: text, text}]])] as const)]), unread: marks.length ? [...reading.unread, {why: "word", marks, of: new Map(alone)}] : reading.unread};
}
function read(all: readonly Named[]): ExperimentReading {
  const names = new Names(all.map(({path}) => path)), {size} = names, again = copies(names);
  if (again.size) return beside(all, again);
  const columns = names.levels.flatMap(level => columnsOf(names, level)), foreign = outsiders(columns, size);
  if (foreign.size) return beside(all, foreign);
  const varied = columns.filter(column => varies(column.ids) && !repeated(column, names)), said = varied.filter(({kind}) => kind === "word" || kind === "amount");
  // Where folders name the groups, words of the files that only go with one run are how it was written then.
  const outer = said.filter(({level}) => level !== STEM), folders = joint(size, ...outer.map(({ids}) => ids)), run = joint(size, keysOf(names.outermost("run")), numberedFolder(varied, outer, folders, names)?.ids ?? joint(size)), habits = varies(folders) ? said.filter(({level, ids}) => level === STEM && follows(ids, run)) : [];
  const words = said.filter(column => !habits.includes(column)), chosen = telling(words, size), odd = new Map([...strangers(words, joint(size, ...chosen.map(({ids}) => ids))), ...remarks(words, folders)]);
  if (odd.size) return beside(all, odd);

  // Free sentences differ in dozens of words, and which of them belong together is not worth the search: they are notes in any case.
  const free = chosen.length > 12 && distinct(joint(size, ...chosen.map(({ids}) => ids))) > size / 2;
  let factors = free ? [] : factorsOf(words, chosen, size);
  // Names of which nearly every one says something else are notes, not conditions.
  const notes = free || factors.some(factor => factor.columns.length > 2 && distinct(factor.ids) > Math.max(12, size / 3)) || factors.length > 3 && distinct(joint(size, ...factors.map(({ids}) => ids))) > size / 2;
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
  // One word that some names have and the others have not is a remark as well as a group: nobody knows the other group. So
  // are words that most names have none of.
  // Where the colours of every image are known already, such a word says what its cells express (WT_GFP_1_DAPI, WT_mCherry_1_DAPI).
  const joined = all.every(({joined}) => joined);
  const bare = first ? first.at.filter(at => at < 0).length : 0, groups = first && differences.length < 2 && (first.values.length < 2 && bare > 0 || bare > size / 2) ? null : first, further = [...differences.filter(difference => difference !== first && (joined || !isChannel(difference))), ...scaled(names)];
  const group = joint(size, ...groups ? [groups.at] : []), further_ = (field: number) => further.map(({values, at}) => values[at[field]]).filter(Boolean).join(" \u00b7 ");
  const placed = () => {
    const second = numbered(all.map((_, field) => alias(further_(field)) || null)), cells = joint(size, group, second);
    const known: Known = {names, columns: varied, groups, group, second, beside: field => [groups?.values[groups.at[field]], further_(field)].filter(Boolean).join(" "), notes, opposite: oppositeOf(groups?.values ?? []), colours: Math.max(1, ...differences.filter(isChannel).map(({values}) => values.length))}, units = unitsOf(known);
    return {second, cells, known, units};
  };
  // A mark of which nobody knows what it is, and that parts every group in the same few, is a further difference: images that differ in it are
  // not put together. What it counts (runs, animals, images) is none.
  const before_ = placed(), parting = groups && !notes ? varied.filter(column => column !== before_.units.column && (parts(column, group) || named(names, column, group, groups.factor.columns))).filter(({ids}, at, all) => !all.slice(0, at).some(other => follows(ids, other.ids))) : [];
  for (const {marks, ids} of parting) {
    const keys = [...new Map(marks.flatMap(mark => mark ? [[mark.key, mark] as const] : [])).values()].sort((a, b) => a.value - b.value).map(({key}) => key);
    further.push({factor: {columns: [], ids: [...ids]}, values: keys.map(key => marks.find(mark => mark?.key === key)!.text), at: marks.map(mark => mark ? keys.indexOf(mark.key) : -1)});
  }
  const {second, cells, known, units} = parting.length ? placed() : before_;

  // A mark that stands with both sides, or with before and after, may be the body, also within one run (exp3/2R_left). The number at the
  // end counts the images; where there is no other, and both sides have the same numbers, it may be the body as well.
  const numbers = varied.filter(column => column.kind === "number" && column !== units.column && !parting.includes(column)), end = known.opposite === "sides" && numbers.every(({last}) => last), alone = units.kind === "single" || units.kind === "run" && !varies(units.ids);
  const bodies = new Set(known.opposite && alone && !varies(second) ? numbers.filter(({ids, last}) => last ? end && balanced(ids, group, true) : balanced(ids, group, false)) : []);
  const base = joint(size, cells, units.ids), {open, single} = notes ? {open: [], single: new Set<Column>()} : openMarks(numbers, base, names, bodies);
  // Letters that differ (C1, P1, R1) look like the groups themselves: then nothing else is taken for them.
  // More groups than a figure holds are no experiment that was chosen as one.
  const levels = [...holders(second)].filter(([id]) => id), many = groups !== null && groups.values.length > GROUPS || levels.length > LEVELS;
  const shown = many || open.some(({marks}) => initials(marks) && !follows(numbered(marks.map(mark => mark?.name)), group)) ? null : groups, two = shown !== null && levels.length > 1, order = new Map(levels.map(([id], at) => [id, at])), held = holders(units.ids);
  held.delete(0);
  const of = (texts: ReadonlyArray<string | undefined>) => new Map(texts.flatMap((text, field): Array<[string, string]> => text === undefined ? [] : [[all[field].id, text]]));
  const inColumn = (why: Unread["why"], {marks, level}: Column): Unread => ({why, marks: inOrder(marks), of: of(marks.map(mark => mark?.text)), where: whereOf(names, marks.map(mark => mark && {level, start: mark.start, text: mark.text}))});
  const toldOf = (why: Unread["why"], told: ReadonlyArray<Told | null>): Unread => ({why, marks: [...new Map(told.flatMap(own => own ? [[own.key, own.text] as const] : [])).values()].sort(natural.compare), of: of(told.map(own => own?.text)), where: whereOf(names, told)});
  /** Of several levels that say the same, the outermost. */
  const once = <Item>(items: readonly Item[], ids: (item: Item) => Values, base: Values = joint(size)) => {let known = base;return items.filter(item => {const own = ids(item), more = !follows(own, known);if (more) known = joint(size, known, own);return more;});};
  // Runs, animals and days that differ and were not used; where no groups are told, the wells, dishes or slides that may hold them.
  const unused = (["run", "animal", "date"] as const).flatMap(says => once(names.every(says), keysOf, says === "date" ? units.ids : base));
  const places = groups ? [] : names.every("image").map(told => told.map(own => own && PLACE.test(own.key.split(" ")[0]) ? own : null)).slice(0, 1).filter(told => {const ids = keysOf(told), count = distinct(ids.filter(Boolean));return count > 1 && size >= 2 * count && !follows(ids, base);});
  const unread = [
    ...once(names.turned, turned => numbered(all.map((_, field) => {const text = turned.get(field);return text === undefined ? null : alias(text);}))).map((turned): Unread => ({why: "order", marks: [...new Set(turned.values())], of: of(all.map((_, field) => turned.get(field)))})),
    ...habits.filter(({ids}) => !follows(ids, base)).map(column => inColumn("word", column)), ...first && !groups ? first.factor.columns.map(column => inColumn("word", column)) : [],
    ...unused.map(told => toldOf("unit", told)), ...places.map(told => toldOf("place", told)), ...open.map(column => inColumn("mark", column)),
  ];
  // Of images without a group nothing is put together. Where no groups are told at all, what differs may tell them.
  const put = shown ? shown.at.map((at, field) => at < 0 ? null : `${at} ${second[field]} ${units.ids[field]}`) : all.map(() => "");
  const rest = unsaid(names, columns, numbered(put), unread.map(({of}) => numbered(all.map(({id}) => of.get(id)))), all.map(({taken}) => taken)).slice(0, notes || many ? 1 : undefined);
  const fields = new Map(all.map(({id}, field) => [id, {group: shown && shown.at[field] >= 0 ? shown.at[field] : null, second: two ? order.get(second[field]) ?? null : null, unit: units.told[field] && unit(units.told[field])}]));
  const said_ = all.map(({id}) => {const {group, second, unit} = fields.get(id)!;return new Map([["group", group], ["second", second], ["unit", unit?.id]].flatMap(([place, own]) => own == null ? [] : [[`${place}`, {key: `${own}`, text: `${own}`}] as const]));});
  // The run by which the images are told is said once, also where the name of the file says it again (N=1/WT_N=1_1).
  const itsRun = ({marks}: Column) => !!units.column && marks.every((mark, field) => mark?.name === units.column!.marks[field]?.name && mark?.key === units.column!.marks[field]?.key);
  const grouping = new Set([...groups?.factor.columns ?? [], ...further.flatMap(({factor}) => factor.columns)]);
  for (const says of ["run", "animal", "date"] as const) names.every(says).forEach((told, at) => told.forEach((own, field) => {if (own) said_[field].set(`${says} ${at}`, {key: own.key, text: own.text});}));
  names.outermost("lens").forEach((own, field) => {if (own) said_[field].set("lens", {key: own.text.toLowerCase(), text: own.text});});
  unsaid(names, varied.filter(column => !grouping.has(column) && !itsRun(column)), joint(size), [], all.map(({taken}) => taken), (field, place, key, text) => said_[field].set(place, {key, text}));
  unread.forEach(({why, of}, at) => {if (why === "mark" || why === "word") all.forEach(({id}, field) => {const text = of.get(id);if (text !== undefined) said_[field].set(`unread ${at}`, {key: text, text});});});
  return {
    groups: shown?.values ?? [], control: shown && controlOf(shown.values),
    second: two ? fitted(levels.map(([, [field]]) => further_(field))) : [],
    units: {kind: units.kind, matched: [...held.values()].some(own => new Set(own.map(field => group[field])).size > 1), count: Math.max(1, held.size)},
    maybeRuns: units.kind === "single" && shown !== null && open.some(({level, ids}) => level !== STEM && shown.factor.columns.every(own => own.level > level) && crossed(ids, cells)),
    maybeGroups: shown === null && !notes && open.some(({ids, marks}) => marks.every(Boolean) && !counting(marks.map(mark => mark!.value)) && varies(units.ids) && crossed(ids, units.ids)),
    fields,
    unread: [...unread, ...rest.map(({why, of: texts, marks, where}): Unread => ({why, ...where ? {where} : {}, marks: marks ? inOrder(marks) : [...new Set(texts.filter(text => text !== null))].sort(natural.compare), of: of(texts.map(text => text ?? undefined))}))],
    said: new Map(all.map(({id}, field) => [id, said_[field]])),
    proposal: alone ? proposalOf(open.filter(column => bodies.has(column) || units.kind === "single" && !single.has(column)), known, bodies, field => all[field].id) : null,
  };
}
