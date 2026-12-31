/** A researcher who knows the experiment and not the product: chooses the files, answers what the screen asks, corrects
 * what is visibly wrong, until the figure of the measure wanted is shown or no way leads on. Started by
 * scripts/flow_yardsticks.py with a task (the truth of one experiment and its files); writes what happened: every
 * operation in order, every figure shown with what it stands on, and where it stopped. What is wrong is said by
 * flow-judge.mjs. Only the side of a screen (SCREENS; `"view"` of the task) knows the screen, and it answers as
 * flow-shape.mjs says.
 *
 *     node apps/web/scripts/flow-researcher.mjs <task.json> <record.json>
 */
import {existsSync, readFileSync, renameSync, writeFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {coloursIn, groupNames, levelsOf, meant, unitNames} from "./flow-names.mjs";
import {behind, contents, isWanted, measuresIt, reading, truthOf, wrongs} from "./flow-judge.mjs";
import {HeldBack, NeverAtRest, checked, together} from "./flow-shape.mjs";

/** The screens that can be measured, by the names that scripts/flow_yardsticks.py gives them. */
const SCREENS = {workspace: () => import("./flow-screen.mjs")};
/** No way leads on. */
export class Stop extends Error {constructor(why, says) {super(says);this.why = why;}}
const stem = path => path.replaceAll("\\", "/").split("/").at(-1).replace(/\.ome\.tiff?$|\.[^.]+$/i, "");

/** For a record: an address of the storage names the account and is signed, and that of the service is not for everybody. */
export const withoutAddresses = text => text.replace(/\bhttps?:\/*[^\s"'<>\\）」]+/g, "（住所）");

/** How the browser goes out: to a service elsewhere through the proxy of this environment, which may add the session on the way. */
export const wayOut = (origin, {HTTPS_PROXY: server}) => server && !["localhost", "127.0.0.1"].includes(new URL(origin).hostname) ? {proxy: {server}} : {};

/** What signs the browser in to the Web service. A `__Host-` cookie goes to no other host, and Secure to none without https but this computer. */
export function sessionCookie(value, origin) {
  const {protocol, hostname} = new URL(origin);
  if (protocol !== "https:" && !["localhost", "127.0.0.1"].includes(hostname)) throw new Error("A session goes over https, or to this computer");
  // The browser takes such a cookie from an address with https alone, and gives it to this computer without, too.
  return {name: "__Host-cytellect-session", value, url: origin.replace(/^http:/, "https:"), httpOnly: true, secure: true, sameSite: "Strict"};
}

/** One experiment on one screen. `open` gives the side of the screen, `note` is called after every event, `picture` when a figure
 * is shown; `late` says whether the time for the experiment is over, `gone` what has become of the page when something breaks: null while
 * it answers. Gives the record: {events, reached | stopped and says | broken}. */
export async function research(task, open, {note = () => {}, picture = async () => {}, late = () => false, gone = async () => null} = {}) {
  const {experiment} = task, {files} = experiment, truth = truthOf(experiment), record = {id: experiment.id, events: []}, done = new Set();
  const say = event => {record.events.push(event);note(record);}, act = async (kind, what, work) => {await work();say({op: kind, what});};
  const first = step => !done.has(step) && !!done.add(step);
  let screen;

  /** A file by its hash. No two files of an experiment have the same bytes. */
  const byHash = new Map(files.map(file => [file.sha256, file])), byValues = Map.groupBy(files.flatMap(file => (file.values ?? []).map((values, at) => ({values, at, path: file.path}))), one => one.values);
  /** The product's images with the paths of the list. A colour is the one whose values it keeps; only where no file holds these very
   * values (a stack put together, a compressed picture) it is the one that the side says. */
  async function images() {
    return (await screen.fields()).map(({files: own, colours, ...image}) => {
      const from = own.map(hash => byHash.get(hash)?.path);
      if (from.includes(undefined)) throw new Error("an image was read from a file that nobody chose");
      return {...image, files: from, colours: colours.map(({id, label, file, at, values}) => {
        const same = (byValues.get(values) ?? []).filter(one => from.includes(one.path));
        return {id, label, ...same.length === 1 ? {path: same[0].path, at: same[0].at} : {path: byHash.get(file).path, at}};
      })};
    });
  }
  /** Where the screen names files that gave no image: the files of the list that it means. Several of one name are known when all of
   * them are named. */
  function refusedFiles(left) {
    const same = (path, name) => name.includes("/") ? path.endsWith(name) || name.endsWith(`/${path}`) : [path.split("/").at(-1), stem(path)].includes(name) || stem(path) === stem(name);
    const taken = new Set(), key = (path, picture) => `${path}\n${picture ?? ""}`;
    return left.map(({name, picture, why}) => {
      const all = name === null ? [] : files.filter(({path}) => same(path, name.replaceAll("\\", "/"))), alike = left.filter(other => other.name === name && other.picture === picture);
      const own = all.length === 1 || all.length === alike.length ? all.find(({path}) => !taken.has(key(path, picture))) : null;
      if (own) taken.add(key(own.path, picture));
      return {path: own?.path ?? null, picture, why};
    });
  }
  const reasons = left => Object.entries(Object.groupBy(left, ({why}) => why)).map(([why, some]) => `${why}（${some.length}）`).join("、");
  function refuse(step, left) {
    const before = record.events.flatMap(event => event.refused ?? []), all = refusedFiles(left), known = ({path, picture}) => before.some(one => one.path === path && one.picture === picture), named = all.filter(({path}) => path);
    // Those that are only counted may be the ones that were seen before.
    const more = [...named.filter(one => !known(one)), ...all.filter(({path}) => !path).slice(before.length - named.filter(known).length)];
    if (more.length && first(step)) say({refused: more});
  }

  /** The colour of the product's images that is the experiment's colour `name`. */
  const colourOf = (all, name) => all.flatMap(image => image.colours.filter(({id}) => behind(image, id, truth).name === name))[0] ?? null;

  /** The list of the chosen files: takes off what is no image of its own (an overlay, a mask), and adds the rest. */
  async function add({rows, left}) {
    refuse("refused", left);
    const beside = new Set(files.filter(file => file.beside).map(file => stem(file.path)));
    for (let at = 0; at < rows.length;) {
      if (!beside.has(rows[at].name)) {at += 1;continue;}
      await screen.leaveOut(rows[at].name, rows.slice(0, at).filter(row => row.name === rows[at].name).length);rows.splice(at, 1);
    }
    if (!rows.length) throw new Stop("refused", reasons(left) || "画像がない");
    await screen.add();
  }

  /** Puts the images into their groups and runs, by the way with the fewest operations that the side knows. */
  async function correct(all) {
    if (!first("corrected")) throw new Stop("groups", "群と実験回を直しても、合わない");
    const own = all.map(image => contents(image, truth)).filter(({holds}) => holds.length), names = groupNames(experiment), runs = reading(experiment, all, truth).runs === "right";
    if (own.some(({holds, joined}) => holds.length > 1 && !joined)) throw new Stop("groups", "1 枚の画像に何匹も入っていて、分ける操作がない");
    // One that was put together from the colours of two animals has no right place. It goes where its first colour belongs, and the figure is judged.
    const wanted = own.map(({image, holds}, index) => {
      const {group, unit} = truth.fields.get(holds[0]), called = meant(image.run ?? "", unitNames(experiment, group));
      return {id: image.id, name: image.name, group, levels: levelsOf(experiment, group), unit, nth: own.slice(0, index).filter(other => other.image.name === image.name).length,
        // Runs that are divided rightly may be called what they like, but not by the name of another one.
        right: {group: image.group === group || meant(image.group ?? "", names).join("\n") === group, unit: image.run === unit || (runs ? called.length !== 1 || called[0] === unit : called.join("\n") === unit)}};
    });
    const alike = wanted.some(one => wanted.some(other => other.name === one.name && (other.group !== one.group || other.unit !== one.unit)));
    if (alike && !screen.tellsApart) await startOver();
    else if (!await screen.place(wanted, experiment.groups)) throw new Stop("groups", `${experiment.groups.length} 群に分ける操作がない`);
  }

  /** Images with the same name cannot be told apart on the screen: begins again and gives every group and run its folder. */
  async function startOver() {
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
    for (const {row, column, folder} of cells) {await screen.chooseCell(row, column, folder);const now = await screen.look();if (now.now === "list") await add(now);else refuse("left", now.left);}
    await screen.toImages();
  }

  /** Reads the figure. True when it is the one wanted; otherwise corrects what is wrong, or stops. */
  async function judge() {
    const figure = await screen.figure(), all = await images(), shown = {figure, fields: all};
    together(figure, all);say(shown);await picture(record);
    const found = wrongs(experiment, shown, truth), {measure, of, limit} = experiment.want;
    if (found.images) {
      // A mask or an overlay among the images is seen, and taken out where the screen lets one.
      if (!found.images.only || !screen.takeOut || !first("taken out")) throw new Stop("images", found.images.text);
      await screen.takeOut(found.images.extra);return false;
    }
    // Images that stand by themselves wait for their groups. Where the screen knows these and draws them so all the same, it does not compare them.
    const alone = figure.units.length === 0;
    if (found.groups || found.names || found.n || alone && reading(experiment, all, truth).read !== "right") {await correct(all);return false;}
    if (isWanted(experiment, shown, found, truth)) return true;
    // Outlines around something else than nuclei are seen as well.
    const nuclear = found.nuclear && experiment.nuclear && screen.nucleiIn && first("recoloured") ? colourOf(all, experiment.nuclear) : null;
    if (nuclear) {await screen.nucleiIn(nuclear);return false;}
    if (!screen.offers(measure)) throw new Stop("measure", "測りたいものが、画面にない");
    const colour = of ? colourOf(all, of) : null;
    if (of && !colour) throw new Stop("colour", `${of} だけを測れない（色が 1 つに混ざっている）`);
    if (measuresIt(experiment, shown, truth)) {
      const said = figure.beside.filter(({about}) => !["value", "caution"].includes(about)).map(({text}) => text).join("");
      throw alone ? new Stop("alone", `群を比べる図が出ない${said && `：${said}`}`) : new Stop("wrong", Object.values(found).map(({text}) => text).join("。"));
    }
    if (!first("measured")) throw new Stop("measure", "測るものを選んでも、図が変わらない");
    if (!await screen.measure(measure, colour && {...colour, limit})) throw new Stop("measure", "測りたいものを、選べない");
    return false;
  }

  /** The images of every field that is in several of them: its colours were saved apart, and the product did not put them together. */
  const divided = all => Object.values(Object.groupBy(all.flatMap(image => contents(image, truth).holds.map(name => ({name, id: image.id}))), ({name}) => name)).filter(own => own.length > 1).map(own => own.map(({id}) => id));

  async function play() {
    let apart = Infinity;
    await screen.choose(files.map(file => file.at), task.folder);
    for (let turn = 0; turn < 40; turn++) {
      const now = await screen.look();
      if (now.now === "list") {await add(now);continue;}
      const all = await images();
      refuse("left", now.left);
      if (!all.length) throw new Stop("refused", reasons(now.left) || "登録できた画像がない");
      const homes = divided(all);
      if (homes.length) {
        // One field is put together, and the screen does the same with those that are named alike. It is done again as long as it helps.
        if (screen.join && homes.length < apart && await screen.join(homes[0])) {apart = homes.length;continue;}
        throw new Stop("divided", `1 視野が、色ごとの別の視野になる（${homes.length} 視野が ${all.length} 視野に）。${apart < Infinity ? "まとめても、残る" : "まとめる操作がない"}`);
      }
      // How the product has read the groups and runs by itself, before anything is put right.
      if (now.now !== "nuclear" && first("read")) say({reading: all.map(({id, files: own, position, group, run}) => ({id, files: own, position, group, run}))});
      if (now.now === "nuclear") {
        // Nuclei are also to be seen in a picture that holds several colours: it is what the screen asks for.
        const {nuclear} = experiment, mixture = all.flatMap(image => image.colours).find(({path, at}) => at === null && coloursIn(truth.files.get(path)).some(({name}) => name === nuclear));
        const colour = nuclear && (colourOf(all, nuclear) ?? mixture);
        if (nuclear && !colour) throw new Stop("nuclear", "核の色を選べない");
        await screen.nuclear(colour?.label ?? null);
      } else if (now.now === "outlines") await screen.goOn();
      else if (now.now === "figure") {if (await judge()) return;}
      else if (now.now === "statistics") {
        // The groups and runs the product has read stand beside the button: what is wrong is put right before it is pressed.
        if (now.asks || reading(experiment, all, truth).read !== "right") await correct(all);
        else {const why = await screen.calculate(experiment.control);if (why) throw new Stop("stuck", why);}
      } else if (now.says) throw new Stop("stuck", now.says);
      else await screen.toStatistics();
    }
    throw new Stop("stuck", "同じ画面が続く");
  }

  try {
    screen = checked(await open(act));
    await play();record.reached = "wanted";
  } catch (error) {
    const message = withoutAddresses(String(error)).replace(/\u001b\[\d+m/g, "").split("\n").slice(0, 3).join(" ").slice(0, 600);
    // A product that never comes to rest, or whose page is gone, has failed. While the page answers, what breaks is the tool's own fault, and
    // nothing is measured.
    const failed = error instanceof Stop || error instanceof HeldBack ? null : error instanceof NeverAtRest || late() ? ["hangs", "いつまでも終わらない"] : await gone().then(why => why && ["crashes", why]);
    Object.assign(record, error instanceof Stop ? {stopped: error.why, says: error.message} : failed ? {stopped: failed[0], says: failed[1], error: message} : {broken: message});
  }
  return {record, screen};
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [, , taskFile, recordFile] = process.argv, task = JSON.parse(readFileSync(taskFile, "utf8")), began = Date.now();
  // The record is on the disk after every event. Until the end it says that it is not complete: whatever ends this program, what was seen stays.
  const save = (record, more) => {
    writeFileSync(`${recordFile}.part`, withoutAddresses(JSON.stringify({...record, ...more, seconds: Math.round((Date.now() - began) / 1000)}, null, 1)));renameSync(`${recordFile}.part`, recordFile);
  };
  const {chromium} = await import("@playwright/test"), {openScreen} = await SCREENS[task.view](), {CYTELLECT_CHROMIUM_EXECUTABLE: executablePath} = process.env;
  // The session of the Web service comes in the environment, goes to its own address alone, and is not kept with the state of the browser.
  const {CYTELLECT_WEB_SESSION: session, CYTELLECT_WEB_SESSION_ADDED: added} = process.env, own = !session && !added;delete process.env.CYTELLECT_WEB_SESSION;
  const browser = await chromium.launch({...(executablePath ? {executablePath} : {}), ...wayOut(task.origin, process.env)}), context = await browser.newContext({viewport: {width: 1440, height: 900}, ...(own && existsSync(task.state) ? {storageState: task.state} : {})});
  if (session) await context.addCookies([sessionCookie(session, task.origin)]);
  const page = await context.newPage();
  page.setDefaultTimeout(60_000);
  let crashed = false;
  page.on("crash", () => {crashed = true;});
  /** What has become of the page: it crashed, it answers nothing for half a minute, or null. */
  const gone = async () => crashed || page.isClosed() ? "ページが落ちた" : Promise.race([page.evaluate(() => null).catch(() => "ページが落ちた"), new Promise(done => {setTimeout(done, 30_000, "ページが固まった");})]);
  const picture = name => task.picture ? page.screenshot({path: `${task.picture}-${name}.png`}) : null;
  const until = began + task.minutes * 60_000, {record, screen} = await research(task, async act => {
    const side = await openScreen(page, {origin: task.origin, invitation: task.invitation, account: task.account, act, until});
    if (own) await context.storageState({path: task.state});
    return side;
  }, {note: own => save(own, {broken: "途中で終わった"}), picture: async own => picture(own.events.filter(event => event.figure).length)?.catch(() => {}), late: () => Date.now() > until, gone});
  await picture("end")?.catch(() => {});
  save(record);
  const stayed = task.keep ? [] : await screen?.leave() ?? [];
  if (stayed.length) console.error(`${task.experiment.id}: ${stayed.length} analyses could not be deleted and are still in the service: ${stayed.join(", ")}`);
  await browser.close();
}
