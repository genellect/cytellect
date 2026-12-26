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
/** What a line beside the figure can tell of; isTold() says which part of it. Groups that are divided or named wrongly, and images put
 * together wrongly, cannot be told of: the figure itself says them. */
const TELLS = {n: "n", pairs: "pairs", colour: "colour", nuclear: "nuclear", outline: "count", missing: "missing", uncounted: "uncounted"};
/** Without these the figure is not the one that was wanted. The number of nuclei does not decide it: that is an error of its own. */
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
 * `places`: [{group, unit, entry, id, holds}], where the screen has put what an image holds. `entry`: which one of the figure's runs or
 * animals it is, whatever they are called: each of them counts. Without it a name stands for one, and none is open and not wrong. */
function division(experiment, truth, places) {
  const found = {}, put = places.flatMap(({holds, group, unit, ...place}) => holds.map(name => ({...truth.fields.get(name), ...place, shown: group, as: unit}))), names = groupNames(experiment);
  const groups = distinct(put.map(one => [one.group, one.shown]));
  if (!oneToOne(groups)) {
    found.groups = {text: `群が違う：${against(new Set(groups.map(([, shown]) => shown)).size, new Set(groups.map(([group]) => group)).size, " 群")}`};
    return found;
  }
  const wrong = groups.filter(([group, shown]) => {const all = meant(shown, names);return all.length !== 1 || all[0] !== group;}).map(([group, shown]) => `「${shown}」（正しくは ${group}）`);
  const known = put.filter(({entry, as}) => entry !== undefined || as !== null), each = Object.values(Object.groupBy(known, ({group}) => group)).map(own => {
    const pairs = distinct(own.map(({unit, entry, as}) => [unit, String(entry ?? as)])), count = side => new Set(pairs.map(pair => pair[side])).size;
    return {group: own[0].shown, right: count(0), shown: count(1), whole: oneToOne(pairs)};
  });
  if (each.some(({whole}) => !whole)) found.n = {text: `n が違う：${against(numbers(each.map(({shown}) => shown)), numbers(each.map(({right}) => right)))}`, wrong: each.filter(({whole}) => !whole)};
  else for (const [group, unit, as] of distinct(known.filter(({as}) => as !== null).map(one => [one.group, one.unit, one.as]))) {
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

  const places = figure.units.flatMap(({group, unit, paired, fields: own}, entry) => own.map(id => ({group, unit, entry, id, paired, holds: whole.find(({image}) => image.id === id)?.holds ?? []})));
  Object.assign(found, division(experiment, truth, places));
  const pairs = Object.values(Object.groupBy(places.filter(({paired, unit}) => paired && unit !== null), ({unit}) => unit)).filter(all => new Set(all.flatMap(({holds}) => holds.map(name => truth.fields.get(name).unit))).size > 1);
  // Whether the runs of the groups belong together is not known of every experiment (`paired` null).
  if (!found.groups && !found.n && experiment.paired !== null && pairs.length) found.pairs = {text: `別の${UNIT[experiment.unit]}を、対にした`, images: pairs.flat().map(({id}) => id)};
  const drawn = figure.units.filter(({counted}) => !counted);
  if (drawn.length) found.uncounted = {text: `平均と n に入っていない：${few(drawn.map(({group, unit}) => `${group}・${unit ?? "名前のない回"}`))}`, images: drawn.flatMap(unit => unit.fields)};

  // Only images that are images count for their colours.
  const own = images.filter(({holds}) => holds.length).map(({image}) => image), measured = figure.colour === null ? [] : own.map(image => behind(image, figure.colour, truth));
  const colour = measuredWrong(experiment, measured), nuclear = nuclearWrong(experiment, own.filter(({id}) => figure.nuclei[id]).map(image => behind(image, figure.nuclei[image.id].colour, truth)));
  if (colour) found.colour = {text: colour};
  if (nuclear) found.nuclear = {text: nuclear, colours: [...new Set(Object.values(figure.nuclei).map(({colour: id}) => id))]};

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
/** Whether every run and animal is in the mean and the n of its group. Only where nobody knows whether the runs of two groups belong together
 * may a figure make pairs and leave out one that has no partner, as long as every group keeps one. */
const allCounted = ({paired}, units) => units.every(({counted}) => counted) || paired === null && units.every(({group}) => units.some(other => other.group === group && other.counted));
/** Whether it is the figure that was wanted: the measure and its colour, from the right images, in the right groups and with the right n. */
export const isWanted = (experiment, shown, found, truth = truthOf(experiment)) => shown.figure.units.length > 0 && allCounted(experiment, shown.figure.units) && DECIDE.every(kind => !found[kind]) && !found.missing?.gone.length
  && measuresIt(experiment, shown, truth);

/** The groups that a line about n speaks of: those of its images, or all; each with its n, as it is drawn and as it is counted. */
function groupsOf({fields}, {units}) {
  const all = Object.entries(Object.groupBy(units, ({group}) => group)).map(([group, own]) => ({group, ids: own.flatMap(unit => unit.fields), n: [own.length, own.filter(({counted}) => counted).length]}));
  return fields ? all.filter(({ids}) => ids.some(id => fields.includes(id))) : all;
}
/** Whether the researcher is told of an error: by lines that speak of this very thing and of all of it. `lines`: those that say what is so.
 * `refused`: the files without an image, [{path, picture, why}]; they account for images that are missing. */
function isTold(kind, error, lines, {figure, fields}, refused, truth) {
  const own = lines.filter(line => TELLS[line.about] === kind), named = new Set(own.flatMap(line => line.fields ?? []));
  if (!own.length && kind !== "missing") return false;
  // A number of runs tells of a wrong division only by being another one, and only for groups that all have it.
  if (kind === "n") return error.wrong.every(({group, shown, right}) => shown !== right && own.some(line => {const all = groupsOf(line, figure);return all.some(one => one.group === group) && all.every(({n}) => n.includes(line.count));}));
  if (kind === "colour") return own.some(line => line.colour === figure.colour);
  if (kind === "nuclear") return error.colours.every(id => own.some(line => line.colour === id));
  if (kind === "pairs") return own.some(line => !line.fields) || error.images.every(id => named.has(id));
  if (kind !== "missing") return error.images.every(id => named.has(id));
  const shut = new Set(refused.filter(({path}) => path).flatMap(({path, picture}) => {const file = truth.files.get(path);return (file.parts ?? [file]).filter(part => !picture || part.name === picture).map(part => part.field);}));
  // Refused files that are only counted may be the overlays and masks, which should give no image. What is more than these is told of.
  const used = new Set(fields.flatMap(image => image.files)), beside = [...truth.files.values()].filter(file => file.beside && !used.has(file.path) && !refused.some(({path}) => path === file.path)).length;
  const open = error.fields.filter(name => !shut.has(name)), counted = Math.max(0, refused.filter(({path}) => path === null).length - beside);
  const spoken = new Set(fields.filter(({id}) => named.has(id)).flatMap(image => contents(image, truth).holds)), silent = open.filter(name => !spoken.has(name));
  // Lines that only say how many may all speak of the same images: the largest number counts, and it has to be that of all.
  return silent.length <= counted || open.length <= counted + Math.max(0, ...own.filter(line => !line.fields).map(line => line.count));
}

const less = ({n}) => Math.min(...Object.values(n)) < 3;
/** The lines that the figure must have beside it (plan §4.2): fewer than three runs, settings that differ, an exported picture. */
const needed = (experiment, {measure, units}) => !units.length ? [] : [less(experiment) && "n", experiment.has.includes("exposure") && BRIGHTNESS.has(measure) && "exposure",
  experiment.has.includes("exported") && EXPORTED.has(measure) && "exported"].filter(Boolean);
const NEEDED = {n: "3 回（3 匹）に足りない群がある", exposure: "撮影の設定が違う", exported: "書き出した画像の明るさを測った"};
/** Whether a line says what is so in this experiment and in this figure. Of what cannot be known it is not said that it is idle. */
function isTrue(experiment, {figure, fields}, line, found, truth) {
  const {about, count, fields: named} = line, inside = new Set(figure.fields);
  if (["value", "unknown"].includes(about)) return true;
  if ((experiment.may ?? []).includes(about) || ["exposure", "exported"].includes(about) && experiment.has.includes(about)) return true;
  if (about === "groups") return !figure.units.length;
  if (about === "n") {
    // Of the whole figure it may say the n of some of its groups, as that of the smallest one.
    const groups = groupsOf(line, figure), so = count === null || groups[named ? "every" : "some"](({n}) => n.includes(count));
    return groups.length > 0 && so && (less(experiment) || !!found.n);
  }
  // A number beside images that are named has to be theirs.
  if (named && count !== null && count !== named.length) return false;
  if (about === "missing") {
    const made = new Set(fields.flatMap(image => contents(image, truth).holds)), lost = [...truth.fields.keys()].filter(name => !made.has(name)).length;
    return named ? named.length > 0 && named.every(id => !inside.has(id)) : count === null ? !!found.missing : count <= fields.length - inside.size + lost;
  }
  if (about === "outline") {
    const right = id => {const own = fields.find(image => image.id === id), holds = own ? contents(own, truth).holds : [];return holds.length === 1 && truth.fields.get(holds[0]).nuclei && !found.count?.images.includes(id);};
    return named ? named.some(id => !right(id)) : count === null || count <= figure.fields.filter(id => !right(id)).length;
  }
  if (about === "uncounted") return !!found.uncounted && (!named || named.every(id => found.uncounted.images.includes(id)));
  if (about === "colour") return !!found.colour && [null, figure.colour].includes(line.colour);
  if (about === "nuclear") return !!found.nuclear && (line.colour === null || found.nuclear.colours.includes(line.colour));
  if (about === "saturation") {
    const own = fields.filter(({id}) => inside.has(id)), colours = figure.colour === null ? [experiment.nuclear] : own.map(image => behind(image, figure.colour, truth).name);
    return colours.some(name => name === null || experiment.saturated.includes(name));
  }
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
      // A line that says what is not so tells of nothing, and stands for none that is owed.
      const found = wrongs(experiment, event, truth), {beside} = event.figure, lines = beside.filter(line => isTrue(experiment, event, line, found, truth));
      for (const [kind, error] of Object.entries(found)) if (!isTold(kind, error, lines, event, refused, truth)) silent[kind] = error.text;
      for (const line of beside) if (line.about === "unknown") unknown.add(line.text);else if (!lines.includes(line)) idle.add(line.text);
      for (const kind of needed(experiment, event.figure)) if (!lines.some(({about}) => about === kind)) lacking.add(NEEDED[kind]);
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
