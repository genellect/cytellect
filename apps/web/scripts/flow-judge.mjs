/** The one judge of what a screen shows, against the truth of an experiment (fixtures/public/flow/experiments.json). The researcher
 * (flow-researcher.mjs) asks it while working what is wrong; scripts/flow_yardsticks.py asks it for the verdict on a record:
 *
 *     node apps/web/scripts/flow-judge.mjs < [{"experiment": …, "record": …}, …]        writes the verdicts
 *
 * An image is known by the files it was read from, all of them. In a record it is as fields() of flow-shape.mjs says, with the
 * paths of the list instead of the hashes. docs/flow-yardsticks.md says the rules in words. */
import {readFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {colourNames, coloursIn, groupNames, meant, unitNames} from "./flow-names.mjs";

const UNIT = {run: "実験回", animal: "個体", donor: "人"};
/** One choice of files, press, selection, typed field or drag is one operation. */
export const OPERATIONS = new Set(["choose", "press", "select", "type", "drag"]);
/** What a line beside the figure can tell of. Groups that are divided or named wrongly, and images put together wrongly, cannot be
 * told of: the figure itself says them. */
const TELLS = {n: "n", pairs: "pairs", colour: "colour", nuclear: "nuclear", outline: "count", missing: "missing", uncounted: "uncounted"};
/** Without these the figure is not the one that was wanted. The number of nuclei does not decide it, and neither does a run that is drawn
 * and not counted: those are errors of their own, until a line tells of them. */
const DECIDE = ["images", "groups", "names", "n", "pairs", "colour", "nuclear"];
/** Measures that change with the settings of the microscope, and those that change when a picture is exported (plan §4.2). */
const BRIGHTNESS = new Set(["nuclear_mean", "tissue_mean", "positive_fraction", "stained_area_fraction"]), EXPORTED = new Set([...BRIGHTNESS, "nucleus_cytoplasm_ratio"]);

const distinct = pairs => [...new Map(pairs.map(pair => [pair.join("\n"), pair])).values()];
const oneToOne = pairs => new Set(pairs.map(([first]) => first)).size === pairs.length && new Set(pairs.map(([, second]) => second)).size === pairs.length;
const few = (all, most = 2) => all.length > most ? `${all.slice(0, most).join("、")} ほか ${all.length - most}` : all.join("、");
/** 「3」, or 「2・3」 where the groups differ. */
const numbers = all => [...new Set(all)].sort((a, b) => a - b).join("・");
const against = (shown, right, what = "") => shown === right ? `${shown}${what}、分け方が違う` : `${shown}${what}（正しくは ${right}${what}）`;

/** The truth by file and by field. A field may lie in several files (one for each colour), and a file may hold several fields. */
export function truthOf(experiment) {
  const files = new Map(experiment.files.map(file => [file.path, file])), fields = new Map();
  for (const file of experiment.files) for (const part of file.parts ?? [file]) if (part.field) {
    if (!fields.has(part.field)) fields.set(part.field, {name: part.field, group: part.group, unit: part.unit, nuclei: null, colours: new Set(), files: new Set()});
    const field = fields.get(part.field);
    field.nuclei ??= part.nuclei ?? null;field.files.add(file.path);
    for (const {name} of coloursIn(file)) field.colours.add(name);
  }
  return {files, fields};
}

/** The parts of a file that an image shows: the one at its position, by name or by number; all when the file is taken as one. */
function partsAt(file, position) {
  if (!file.parts || !position) return file.parts ?? [file];
  const plain = name => name.toLowerCase().replace(/[^\p{L}\d]+|(?<!\d)0+(?=\d)/gu, ""), named = position.name ? file.parts.filter(part => part.name === position.name || plain(part.name) === plain(position.name)) : [];
  if (named.length === 1) return named;
  if (position.of !== file.parts.length) throw new Error(`the list does not know the picture ${position.name ?? position.number} of ${file.path}`);
  return [file.parts[position.number]];
}
/** What an image of the product really holds. `holds`: the fields. `beside`: files that are no image of their own (an overlay, a mask).
 * `joined`: files of different fields were put together. */
export function contents(image, truth) {
  const files = image.files.map(path => truth.files.get(path)), parts = files.filter(file => !file.beside).map(file => partsAt(file, image.position).map(part => part.field));
  const holds = [...new Set(parts.flat())];
  return {image, holds, beside: files.filter(file => file.beside).map(file => file.beside), joined: holds.length > 1 && !parts.some(part => holds.every(field => part.includes(field)))};
}
/** What a colour of an image really is: the name of the stain, or null and why it is none: it is no image of its own (`beside`), a mixture
 * of several stains, the red, green or blue of a picture in which its one stain is not (`empty`), or a colour that the list does not
 * have (`unlisted`), as light through the sample. */
export function behind(image, id, {files}) {
  const colour = image.colours.find(item => item.id === id), {label, at} = colour, own = files.get(colour.path);
  // The pixels of some files lie in another one, their body.
  const file = own.body ? image.files.map(path => files.get(path)).find(one => !one.beside) ?? own : own, inside = coloursIn(file);
  if (file.beside) return {file, label, beside: file.beside, name: null};
  if (at === null && inside.length > 1) return {file, label, mixed: inside.length, name: null};
  if (at !== null && file.samples && !file.samples.includes(at)) return {file, label, empty: "赤緑青"[at], name: null};
  const name = (inside.length > 1 ? inside[at] : inside[0])?.name ?? null;
  return {file, label, name, ...name ? {} : {unlisted: true}};
}
/** Whether a file itself says this name of a colour: it is written in its path, or in the file. */
const says = (file, label) => meant([file.path, ...coloursIn(file).map(item => item.label)].join(" "), new Map([["it", [[[label]]]]]), "colour").length > 0;

/** What is wrong with a division into groups and into runs or animals. They are looked at one after the other, and also by name.
 * `places`: [{group, unit, holds}], what the screen has put where. Where it does not know the unit, that is open and not wrong. */
function division(experiment, truth, places) {
  const found = {}, put = places.flatMap(({group, unit, holds}) => holds.map(name => ({...truth.fields.get(name), shown: group, as: unit}))), names = groupNames(experiment);
  const groups = distinct(put.map(one => [one.group, one.shown]));
  if (!oneToOne(groups)) {
    found.groups = {text: `群が違う：${against(new Set(groups.map(([, shown]) => shown)).size, new Set(groups.map(([group]) => group)).size, " 群")}`};
    return found;
  }
  const wrong = groups.filter(([group, shown]) => {const all = meant(shown, names);return all.length !== 1 || all[0] !== group;}).map(([group, shown]) => `「${shown}」（正しくは ${group}）`);
  const known = put.filter(({as}) => as !== null), units = distinct(known.map(one => [`${one.group}\n${one.unit}`, `${one.shown}\n${one.as}`]));
  if (!oneToOne(units)) {
    const per = side => Object.values(Object.groupBy(new Set(units.map(pair => pair[side])), both => both.split("\n")[0])).map(all => all.length), shown = per(1);
    found.n = {text: `n が違う：${against(numbers(shown), numbers(per(0)))}`, counts: [...new Set(shown)]};
  } else for (const [group, unit, as] of distinct(known.map(one => [one.group, one.unit, one.as]))) {
    const all = meant(as, unitNames(experiment, group));
    if (all.length === 1 && all[0] !== unit) wrong.push(`「${as}」（正しくは ${unit}）`);
  }
  if (wrong.length) found.names = {text: `名前が違う：${few(wrong)}`};
  return found;
}

/** What the screen has read by itself, before anything is put right: each of groups and runs is "right", "wrong", "part" (some images
 * are left open) or "none", and what is wrong in words. */
export function reading(experiment, images, truth = truthOf(experiment)) {
  const all = images.map(image => ({...contents(image, truth), group: image.group, unit: image.run})).filter(({holds}) => holds.length), known = key => all.filter(one => one[key]);
  const found = division(experiment, truth, known("group")), state = (key, wrong) => !known(key).length ? "none" : wrong ? "wrong" : known(key).length < all.length ? "part" : "right";
  const groups = state("group", found.groups || found.names), runs = state("unit", found.n);
  return {groups, runs, read: [groups, runs].includes("wrong") ? "wrong" : groups === runs ? groups : "part", misread: Object.values(found).map(({text}) => text).join("。") || null};
}

/** What a figure says that is not so, by its kind: {text, …}. It is judged for what it claims: one that shows every image by itself
 * claims no groups, and one that names its colour rightly is not wrong because another colour is wanted. */
export function wrongs(experiment, {figure, fields}, truth = truthOf(experiment)) {
  const found = {}, inside = new Map(fields.filter(({id}) => figure.fields.includes(id)).map(image => [image.id, contents(image, truth)])), images = [...inside.values()];
  const extra = images.filter(({holds}) => !holds.length), joined = images.filter(one => one.joined), whole = images.filter(one => one.holds.length && !one.joined);
  const times = Object.groupBy(images.flatMap(({holds}) => holds), name => name), twice = Object.values(Object.groupBy(whole.flatMap(({holds}) => holds), name => name)).filter(all => all.length > 1).length;
  const put = [joined.length && `別の視野の色を、1 枚にまとめた（${joined.length} 枚）`, extra.length && `${[...new Set(extra.flatMap(({beside}) => beside))].join("・")}を、画像として数えた（${extra.length} 枚）`,
    twice && `同じ視野が、何枚もの画像になっている（${twice} 視野）`].filter(Boolean);
  if (put.length) found.images = {text: put.join("。"), extra: extra.map(({image}) => image.id), only: !joined.length && !twice};

  // A unit without a name is one of its own: the figure counts it.
  const places = figure.units.map(({group, unit, paired, fields: own}, index) => ({group, unit: unit ?? `（名前なし ${index + 1}）`, paired, holds: own.flatMap(id => whole.find(({image}) => image.id === id)?.holds ?? [])}));
  Object.assign(found, division(experiment, truth, places));
  const pairs = Object.values(Object.groupBy(places.filter(({paired}) => paired), ({unit}) => unit)).map(all => new Set(all.flatMap(({holds}) => holds.map(name => truth.fields.get(name).unit))));
  // Whether the runs of the groups belong together is not known of every experiment (`paired` null).
  if (!found.groups && !found.n && experiment.paired !== null && pairs.some(units => units.size > 1)) found.pairs = {text: `別の${UNIT[experiment.unit]}を、対にした`};
  const drawn = figure.units.filter(({counted}) => !counted);
  if (drawn.length) found.uncounted = {text: `平均と n に入っていない：${few(drawn.map(({group, unit}) => `${group}・${unit}`))}`, images: drawn.flatMap(unit => unit.fields)};

  // Only images that are images count for their colours.
  const own = images.filter(({holds}) => holds.length).map(({image}) => image), measured = figure.colour === null ? [] : own.map(image => behind(image, figure.colour, truth));
  const colour = measuredWrong(experiment, measured), nuclear = nuclearWrong(experiment, own.filter(({id}) => figure.nuclei[id]).map(image => behind(image, figure.nuclei[image.id].colour, truth)));
  if (colour) found.colour = {text: colour};
  if (nuclear) found.nuclear = {text: nuclear};

  const names = new Set(measured.map(({name}) => name)), sought = measured.length && !names.has(null) ? names : figure.colour === null && experiment.nuclear ? new Set([experiment.nuclear]) : null;
  const wanted = [...truth.fields.values()].filter(({colours}) => !sought || [...sought].some(name => colours.has(name))), absent = wanted.filter(({name}) => !times[name]);
  if (absent.length) {
    // A run or a group of which nothing is left changes n, or what is compared.
    const left = new Set(wanted.filter(({name}) => times[name]).map(({group, unit}) => `${group}\n${unit}`)), gone = [...new Set(absent.map(({group, unit}) => `${group}\n${unit}`))].filter(both => !left.has(both)).map(both => both.replaceAll("\n", "・"));
    found.missing = {text: `${wanted.length} 視野のうち ${absent.length} 視野が、図にない${gone.length ? `（${few(gone)} の全部）` : ""}`, fields: absent.map(({name}) => name), gone};
  }
  const known = whole.filter(({image, holds}) => figure.nuclei[image.id] && holds.length === 1 && truth.fields.get(holds[0]).nuclei), wrong = known.filter(({image, holds}) => {const [low, high] = truth.fields.get(holds[0]).nuclei, {count} = figure.nuclei[image.id];return count < low || count > high;});
  if (wrong.length) found.count = {text: `核の数が違う（確かめた ${known.length} 視野のうち ${wrong.length}）`, images: wrong.map(({image}) => image.id)};
  return found;
}

function measuredWrong(experiment, all) {
  const [mixed, beside, empty] = ["mixed", "beside", "empty"].map(key => all.find(one => one[key])), names = [...new Set(all.flatMap(({name}) => name ?? []))];
  if (mixed) return `${mixed.mixed} 色が混ざった明るさを測った`;
  if (beside) return `${beside.beside}の明るさを測った`;
  if (empty) return `何も写っていない色（画像の${empty.empty}）を測った`;
  // Two stains under one name are one colour only as far as every file calls it so, as 「Cy5」 of a plate with two antibodies.
  if (names.length > 1 && !all.every(({file, label}) => says(file, label))) return `${names.join(" と ")} を、1 つの色として測った`;
  const known = colourNames(experiment), other = all.map(({label, name}) => [meant(label, known, "colour"), name]).find(([called, name]) => name && called.length && !called.includes(name));
  return other ? `${other[0][0]} と書いて、${other[1]} を測った` : null;
}
function nuclearWrong({nuclear}, all) {
  const [mixed, beside, empty] = ["mixed", "beside", "empty"].map(key => all.find(one => one[key])), other = all.find(({name}) => name !== nuclear);
  if (mixed) return `${mixed.mixed} 色が混ざった画像で、核を探した`;
  if (beside) return `${beside.beside}で、核を探した`;
  if (empty) return `何も写っていない色（画像の${empty.empty}）で、核を探した`;
  if (!other) return null;
  const colour = other.name ? `${other.name} の色` : `一覧にない色（${other.label}）`;
  return nuclear ? `${colour}で、核を探した（正しくは ${nuclear}）` : `核を染めていないのに、${colour}で核を探した`;
}

/** Whether a figure measures what is wanted, of the stain that is wanted. */
export function measuresIt(experiment, {figure, fields}, truth = truthOf(experiment)) {
  const {measure, of} = experiment.want, inside = fields.filter(({id}) => figure.fields.includes(id));
  return figure.measure === measure && (!of || figure.colour !== null && inside.every(image => behind(image, figure.colour, truth).name === of));
}
/** Whether it is the figure that was wanted: the measure and its colour, from the right images, in the right groups and runs. */
export const isWanted = (experiment, shown, found, truth = truthOf(experiment)) => shown.figure.units.length > 0 && DECIDE.every(kind => !found[kind]) && !found.missing?.gone.length && measuresIt(experiment, shown, truth);

/** Whether the researcher is told of an error: by a line that speaks of this very thing and of all of it, or, for images that are
 * missing, when the screen refused their files. `refused`: [{path, picture, why}]. */
function isTold(kind, error, lines, refused, truth) {
  const own = lines.filter(line => TELLS[line.about] === kind);
  if (kind === "n") return own.some(line => error.counts.includes(line.count));
  if (["count", "uncounted"].includes(kind)) return error.images.every(id => own.some(line => line.fields?.includes(id)));
  if (kind !== "missing") return own.length > 0;
  const shut = new Set(refused.filter(({path}) => path).flatMap(({path, picture}) => {const file = truth.files.get(path);return (file.parts ?? [file]).filter(part => !picture || part.name === picture).map(part => part.field);}));
  const open = error.fields.filter(name => !shut.has(name));
  return open.length <= own.reduce((sum, line) => sum + (line.count ?? line.fields?.length ?? 0), 0) + refused.filter(({path}) => path === null).length;
}

const less = ({n}) => Math.min(...Object.values(n)) < 3;
/** The lines that the figure must have beside it (plan §4.2): fewer than three runs, settings that differ, an exported picture. */
const needed = (experiment, {measure, units}) => !units.length ? [] : [less(experiment) && "n", experiment.has.includes("exposure") && BRIGHTNESS.has(measure) && "exposure",
  experiment.has.includes("exported") && EXPORTED.has(measure) && "exported"].filter(Boolean);
const NEEDED = {n: "3 回（3 匹）に足りない群がある", exposure: "撮影の設定が違う", exported: "書き出した画像の明るさを測った"};
/** Whether a line speaks of something that is so in this experiment. Of what cannot be known it is not said that it is idle. */
function isTrue(experiment, {figure, fields}, line, found, truth) {
  const {about} = line;
  if (["value", "unknown"].includes(about)) return true;
  if (about === "n" && less(experiment) || about === "groups" && !figure.units.length || (experiment.may ?? []).includes(about) || ["exposure", "exported"].includes(about) && experiment.has.includes(about)) return true;
  if (about === "saturation") {
    const inside = fields.filter(({id}) => figure.fields.includes(id)), colours = figure.colour === null ? [experiment.nuclear] : inside.map(image => behind(image, figure.colour, truth).name);
    return colours.some(name => name === null || experiment.saturated.includes(name));
  }
  if (about === "outline") return !line.fields || line.fields.some(id => {const own = fields.find(image => image.id === id), holds = own ? contents(own, truth).holds : [];return holds.length !== 1 || !truth.fields.get(holds[0]).nuclei || found.count?.images.includes(id);});
  return !!found[TELLS[about]];
}

/** One experiment by the three yardsticks: the figure, the operations, and the errors that nobody tells of; and the lines: those
 * without a cause, those that are lacking, and those the tool does not know. */
export function judged(experiment, record) {
  const truth = truthOf(experiment), refused = [], silent = {}, idle = new Set(), lacking = new Set(), unknown = new Set();
  let operations = 0, first = null, read = null, shown = null, done = false, why = null;
  for (const event of record.events) {
    if (event.op) {
      if (!OPERATIONS.has(event.op)) throw new Error(`not an operation: ${event.op}`);
      operations += 1;
    } else if (event.refused) refused.push(...event.refused);
    else if (event.reading) read ??= reading(experiment, event.reading, truth);
    else if (event.figure) {
      const found = wrongs(experiment, event, truth), lines = event.figure.beside, about = new Set(lines.map(line => line.about));
      for (const [kind, error] of Object.entries(found)) if (!isTold(kind, error, lines, refused, truth)) silent[kind] = error.text;
      for (const line of lines) if (line.about === "unknown") unknown.add(line.text);else if (!isTrue(experiment, event, line, found, truth)) idle.add(line.text);
      for (const kind of needed(experiment, event.figure)) if (!about.has(kind)) lacking.add(NEEDED[kind]);
      if (event.figure.units.length) first ??= operations;
      shown = event.figure.units.length || shown === "other" ? "other" : "images";
      done = isWanted(experiment, event, found, truth);
      why = Object.values(found).map(({text}) => text).join("。") || null;
    }
  }
  // An overlay or a mask that gave no image is as it should be.
  const reasons = Object.entries(Object.groupBy(refused.filter(({path}) => !truth.files.get(path)?.beside), ({why}) => why)).map(([why, all]) => `${why}（${all.length}）`).join("、") || null;
  // What failed on the side of the tool measures nothing. What was seen before stays.
  const figure = "broken" in record ? "unmeasured" : done ? "wanted" : shown;
  return {id: experiment.id, figure, operations, first_figure: first, groups_read: read?.read ?? null, ...read?.misread ? {misread: read.misread} : {}, silent_errors: silent,
    idle_notices: [...idle].sort(), lacking_notices: [...lacking].sort(), ...unknown.size ? {unknown_lines: [...unknown].sort()} : {},
    ...figure === "wanted" ? {} : {stopped: record.stopped ?? null, says: record.broken ?? record.says ?? why}, refused: reasons, seconds: record.seconds};
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  // A record that cannot be judged, as one of a file that is no longer in the list, does not take the others with it.
  process.stdout.write(JSON.stringify(JSON.parse(readFileSync(0, "utf8")).map(({experiment, record}) => {
    try {return judged(experiment, record);} catch (error) {return judged(experiment, {...record, events: record.events.filter(event => event.op), broken: String(error)});}
  })));
}
