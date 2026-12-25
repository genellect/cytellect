/** A researcher who knows the experiment and not the product: chooses the files, answers what the screen asks, corrects
 * what is visibly wrong, until the figure of the measure wanted is shown or no way leads on. Started by
 * scripts/flow_yardsticks.py with a task (the truth of one experiment and its files); writes what happened: every
 * operation in order, every figure shown with what it stands on, and where it stopped. Only flow-screen.mjs knows the
 * screen.
 *
 *     node apps/web/scripts/flow-researcher.mjs <task.json> <record.json>
 */
import {chromium} from "@playwright/test";
import {existsSync, readFileSync, writeFileSync} from "node:fs";
import {openScreen} from "./flow-screen.mjs";

const [, , taskFile, recordFile] = process.argv, task = JSON.parse(readFileSync(taskFile, "utf8")), {experiment, files} = task;
const events = [], began = Date.now(), byHash = new Map(files.map(file => [file.sha256, file])), done = new Set();
const act = async (kind, what, work) => {await work();events.push({op: kind, what});};
const first = step => !done.has(step) && !!done.add(step);
const stem = path => path.split("/").at(-1).replace(/\.ome\.tiff?$|\.[^.]+$/i, "");
class Stop extends Error {constructor(why, says) {super(says);this.why = why;}}

/** The colour of the product's field that is the experiment's colour `name`: the file of that colour, or, in a file with
 * several, the one the file calls so (or the one in its place). */
function colourOf(field, name) {
  const own = field.colours.find(colour => byHash.get(colour.file)?.colour === name);if (own || field.mixed) return own ?? null;
  for (const colour of field.colours) {
    const inside = byHash.get(colour.file)?.colours;if (!inside) continue;
    const at = inside.findIndex(item => item.name === name), called = inside[at]?.label.toLowerCase(), same = field.colours.filter(item => item.file === colour.file);
    if (at >= 0) return (called && same.find(item => item.label.toLowerCase() === called)) || same[at] || null;
  }
  return null;
}

/** The experiment's fields that a field of the product holds: one, or all animals of a slide that is taken as one image. A
 * file with several positions is divided by the names of the positions, or by their order. */
function held(field, fields) {
  const file = field.files.map(hash => byHash.get(hash)).find(item => item && !item.beside);if (!file?.parts) return file ? [file] : [];
  const called = file.parts.filter(part => field.name.split(/[^\p{L}\p{N}]+/u).includes(part.name)), same = fields.filter(other => other.files.includes(field.files[0]));
  return called.length === 1 ? called : same.length === file.parts.length ? [file.parts[same.indexOf(field)]] : file.parts;
}
const known = fields => fields.flatMap(field => held(field, fields).map(truth => ({field, truth})));
/** Whether fields are divided as they should be; `place` says where the product has put one. Its names may differ. */
function rightly(fields, place) {
  const all = known(fields).map(({field, truth}) => [place(field), `${truth.group}\n${truth.unit}`]), count = part => new Set(all.map(part)).size;
  return all.length > 0 && all.every(([put]) => put) && count(([put]) => put) === count(([, truth]) => truth) && count(pair => pair.join("\t")) === count(([put]) => put);
}
/** The experiment's fields that became several fields of the product. */
const divided = fields => Object.values(Object.groupBy(known(fields), ({truth}) => truth.field)).filter(homes => homes.length > 1).length;

/** The reasons for which images were left out, each with its number. */
const reasons = all => Object.entries(Object.groupBy(all, why => why)).map(([why, some]) => `${why}（${some.length}）`).join("、");
/** The list of the chosen files: takes off what is no image of its own (an overlay, a mask), and adds the rest. */
async function add(screen, {rows, refused}) {
  const why = reasons(refused.map(row => row.state));
  if (why && first("refused")) events.push({refused: refused.length, says: why});
  const beside = new Set(files.filter(file => file.beside).map(file => stem(file.path)));
  for (let at = 0; at < rows.length;) {
    if (!beside.has(rows[at].name)) {at += 1;continue;}
    await screen.leaveOut(rows[at].name, rows.slice(0, at).filter(row => row.name === rows[at].name).length);rows.splice(at, 1);
  }
  if (!rows.length) throw new Stop("refused", why || "画像がない");
  await screen.add();
}

/** Puts the fields into their groups and runs, by the way with the fewest operations the screen offers. */
async function correct(screen, fields) {
  if (!first("corrected")) throw new Stop("groups", "群と実験回を直しても、合わない");
  if (fields.some(field => held(field, fields).length > 1)) throw new Stop("groups", "1 枚の画像に何匹も入っていて、分ける操作がない");
  const wanted = known(fields).map(({field, truth}, index, all) => ({id: field.id, name: field.name, group: truth.group, unit: truth.unit, nth: all.slice(0, index).filter(other => other.field.name === field.name).length}));
  const alike = wanted.some(one => wanted.some(other => other.name === one.name && (other.group !== one.group || other.unit !== one.unit)));
  if (alike) await startOver(screen);
  else if (!await screen.place(wanted, experiment.groups)) throw new Stop("groups", `${experiment.groups.length} 群に分ける操作がない`);
}

/** Fields with the same name cannot be told apart on the screen: begins again and gives every group and run its folder. */
async function startOver(screen) {
  const units = [...new Set(files.filter(file => file.unit).map(file => file.unit))], cells = [];
  const stop = () => new Stop("groups", "同じ名前の視野が並び、どれがどの群か分からない");
  for (const [row, unit] of units.entries()) for (const [column, group] of experiment.groups.entries()) {
    const mine = file => file.unit === unit && file.group === group, some = files.filter(mine);if (!some.length) continue;
    const parts = some.map(file => file.at.split("/").slice(0, -1)), depth = parts[0].findIndex((part, at) => parts.some(other => other[at] !== part));
    const folder = parts[0].slice(0, depth < 0 ? undefined : depth).join("/");
    if (files.some(file => file.group && !mine(file) && file.at.startsWith(`${folder}/`))) throw stop();
    cells.push({row, column, folder});
  }
  if (experiment.groups.length > 2) throw stop();
  await screen.fresh();await screen.grid(experiment.groups, units);
  for (const {row, column, folder} of cells) {await screen.chooseCell(row, column, folder);await add(screen, await screen.look());}
  await screen.toImages();
}

/** Reads the figure. True when it is the one wanted; otherwise corrects what is wrong, or stops. */
async function judge(screen, fields, page) {
  const shown = await screen.figure(), put = new Map(shown.units.flatMap(unit => unit.fields.map(id => [id, `${unit.group}\n${unit.unit}`])));
  events.push({figure: shown, fields: fields.map(field => ({id: field.id, name: field.name, mixed: field.mixed, holds: held(field, fields).map(truth => truth.field),
    colours: field.colours.map(({file, ...colour}) => ({...colour, path: byHash.get(file)?.path}))}))});
  if (task.picture) await page.screenshot({path: `${task.picture}-${events.filter(event => event.figure).length}.png`});
  if (!rightly(fields, field => put.get(field.id))) {await correct(screen, fields);return false;}
  const {measure, of, limit} = experiment.want, colour = of ? fields.map(field => colourOf(field, of)).find(Boolean) : null;
  if (shown.measure === measure && (!of || shown.colour === colour?.id)) return true;
  if (!screen.offers(measure)) throw new Stop("measure", "測りたいものが、画面にない");
  if (of && !colour) throw new Stop("colour", `${of} だけを測れない（色が 1 つに混ざっている）`);
  if (!first("measured")) throw new Stop("measure", "測るものを選んでも、図が変わらない");
  if (!await screen.measure(measure, colour && {...colour, limit})) throw new Stop("measure", "測りたいものを、選べない");
  return false;
}

async function play(screen, page) {
  await screen.choose(files.map(file => file.at), task.folder);
  for (let turn = 0; turn < 40; turn++) {
    const now = await screen.look();
    if (now.now === "list") {await add(screen, now);continue;}
    const fields = await screen.fields(), {nuclear} = experiment, design = field => field.group && `${field.group}\n${field.run}`;
    if (now.left.length && first("left")) events.push({refused: now.left.length, says: reasons(now.left)});
    if (!fields.length) throw new Stop("refused", reasons(now.left) || "登録できた画像がない");
    const apart = divided(fields);if (apart) throw new Stop("divided", `1 視野が、色ごとの別の視野になる（${apart} 視野が ${fields.length} 視野に）。まとめる操作がない`);
    // How the product has read the groups and runs by itself, before anything is put right.
    if (now.now !== "nuclear" && first("read")) events.push({read: !fields.some(design) ? "none" : rightly(fields, design) ? "right" : "wrong", groups: [...new Set(fields.map(field => field.group))], runs: [...new Set(fields.map(field => field.run))]});
    if (now.now === "nuclear") {
      // Nuclei are also to be seen in a picture that holds several colours: it is what the screen asks for.
      const mixture = field => field.mixed && byHash.get(field.files[0])?.colours?.some(item => item.name === nuclear);
      const colour = nuclear && (fields.map(field => colourOf(field, nuclear)).find(Boolean) ?? fields.find(mixture)?.colours[0]);
      if (nuclear && !colour) throw new Stop("nuclear", "核の色を選べない");
      await screen.nuclear(colour?.label ?? null);
    } else if (now.now === "outlines") await screen.goOn();
    else if (now.now === "figure") {if (await judge(screen, fields, page)) return "wanted";}
    else if (now.now === "statistics") {
      // The groups and runs the product has read stand beside the button: what is wrong is put right before it is pressed.
      if (now.asks || !rightly(fields, design)) await correct(screen, fields);
      else {const why = await screen.calculate(experiment.groups[0]);if (why) throw new Stop("stuck", why);}
    } else await screen.toStatistics();
  }
  throw new Stop("stuck", "同じ画面が続く");
}

const {CYTELLECT_CHROMIUM_EXECUTABLE: executablePath} = process.env, browser = await chromium.launch(executablePath ? {executablePath} : {});
const context = await browser.newContext({viewport: {width: 1440, height: 900}, ...(existsSync(task.state) ? {storageState: task.state} : {})}), page = await context.newPage();
page.setDefaultTimeout(60_000);
let end, screen;
try {
  screen = await openScreen(page, {origin: task.origin, invitation: task.invitation, act});
  await context.storageState({path: task.state});
  end = {reached: await play(screen, page)};
} catch (error) {
  end = error instanceof Stop ? {stopped: error.why, says: error.message} : {broken: String(error).replace(/\u001b\[\d+m/g, "").split("\n").slice(0, 3).join(" ").slice(0, 600)};
}
if (task.picture) await page.screenshot({path: `${task.picture}-end.png`}).catch(() => {});
writeFileSync(recordFile, JSON.stringify({id: experiment.id, events, ...end, seconds: Math.round((Date.now() - began) / 1000)}, null, 1));
if (!task.keep) await screen?.leave().catch(() => {});
await browser.close();
