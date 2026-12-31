/**
 * The sending of images (imports.ts) in random orders: files finish, fail or cannot be opened, the connection ends, requests and
 * answers get lost, the researcher stops, goes on, changes the reading, takes files out, closes the window or opens another one. Whatever happens, this
 * must be true at the end: nothing runs any more, the screen shows what the service has, and every file is an image or is named with
 * a reason. And at any time: an image whose files had all come stays as it is until it is read in another way, whatever else is
 * chosen; only a file that its import is given can make a larger one of it, or a later choice that has all of its files and more. IMPORT_ORDERS=<count> tries more of them, IMPORT_ORDER=<number> a single one with all that happens in it.
 */
import {expect, it} from "vitest";
import {planOf} from "./import-plan";
import {createWorld, type Window, type World} from "./import-world.fixture";
import type {ImportItem} from "./imports";

const random = (seed: number) => () => {seed = seed + 0x6d2b79f5 | 0;let t = Math.imul(seed ^ seed >>> 15, 1 | seed);t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;return ((t ^ t >>> 14) >>> 0) / 4294967296;};
const RESTS = ["waiting", "stopped", "done"];
/** How the two colours of an image are called. Read together, some of them mean other things than each alone. */
const PAIRS = [["_c1", "_c2"], ["-ch1", "-ch2"], ["_DAPI", "_GFP"], ["_DAPI", "_KRAS"]];

/** What must be true once nothing is left to happen. */
function check(world: World, window: Window) {
  const {service} = world, state = window.state(), imports = service.imports();
  expect(state.under).toBeNull();expect(state.elsewhere).toBeNull();
  for (const item of state.items) expect(RESTS).toContain(item.stage);
  // The screen shows the imports, and the images, as the service has them.
  expect(state.items.flatMap(({view}) => view ?? [])).toEqual(imports.map(({id}) => service.view(id)));
  expect([...window.seen].sort()).toEqual(service.fields().map(({id}) => id).sort());
  for (const own of imports) {
    const item = state.items.find(({view}) => view?.id === own.id)!, view = item.view!;
    const files = own.files.filter(({out}) => !out), missing = files.filter(file => file.content.length < file.bytes);
    expect(view.progress.files).toBe(files.length);
    for (const {path, why} of item.failed) {expect(why).not.toBe("");expect(missing.map(file => file.path)).toContain(path);}
    if (view.state === "receiving" || view.state === "cancelled") {
      // It says itself that it did not come to its end, and offers to go on.
      expect(["waiting", "stopped"]).toContain(item.stage);
      if (item.stage === "waiting") expect(item.holds).toBe(false);
      continue;
    }
    // (Files that were given to it and that the service has not heard of, as a stop came first, wait here.)
    if (item.stage === "stopped") expect([item.holds, item.missing.length > missing.length]).toEqual([true, true]);else expect(item.stage).toBe("done");
    expect(view.state).toBe("done");
    // Every file is an image, or lies aside, or is named with a reason.
    // (Of files that are one image, the first one names what lies aside. One that cannot be opened now keeps the image that it gave before.)
    const without = view.without_picture.filter(({kept}) => !kept), old = new Set(view.without_picture.flatMap(({kept, numbers}) => kept ? numbers : []));
    const read = service.fields().filter(field => field.import === own.id), aside = own.found.aside.filter(({id}) => !own.use.includes(id)).flatMap(({set}) => JSON.parse(own.found.sets.get(set)!) as number[]);
    const named = [...read.flatMap(({files}) => files), ...aside].map(number => own.files[number].path);
    expect([...named, ...without.flatMap(({files}) => files)].sort()).toEqual(files.map(({path}) => path).sort());
    for (const {files: paths, numbers} of view.without_picture) expect(numbers.map(number => own.files[number].path).sort()).toEqual([...paths].sort());
    const unread = view.without_picture.filter(({why}) => why === "not_received").flatMap(({files}) => files);
    for (const {path} of missing) expect(unread).toContain(path);
    // What the service has saved for later images is how these are read: no change lies in wait for them.
    for (const field of read) if (!field.files.some(number => old.has(number))) expect([field.id, JSON.parse(field.way)[1]]).toEqual([field.id, service.readings().get(field.form) ?? null]);
    for (const {id, set} of own.found.aside) expect([id, own.use.includes(id)]).toEqual([id, read.some(({key}) => key === set)]);
  }
}
/** What was sent is what was chosen: one file of that name and size, and never parts of two. */
function checkContent(world: World, chosen: Map<string, string>) {
  for (const own of world.service.imports()) for (const file of own.files) if (file.content.length) {
    const sent = new TextDecoder().decode(file.content), meant = [...chosen].filter(([key, content]) => key.slice(0, key.lastIndexOf(" ")) === file.path && content.length === file.bytes).map(([, content]) => content.slice(0, sent.length));
    expect([file.path, sent, meant.includes(sent) || meant]).toEqual([file.path, sent, true]);
  }
}

async function play(seed: number, tell: (world: World) => void) {
  const next = random(seed), one = <T,>(all: readonly T[]) => all[Math.floor(next() * all.length)], chance = (share: number) => next() < share, world = createWorld({plan: planOf});
  tell(world);
  /** The images whose files had all come, by their ids, the forms that were read in another way since, and the imports that were given
   * files. */
  const whole = new Map<string, {import: string; key: string; name: string; files: number[]}>(), readAnew = new Set<string>(), given = new Set<string>();
  const stays = () => {
    const {service} = world, fields = service.fields(), there = new Set(fields.map(({id}) => id));
    for (const {id, import: own, key, name, form, files} of fields) if (readAnew.has(form)) whole.delete(id);else if (files.length === Number(/ of (\d+) colours$/.exec(form)?.[1] ?? 1)) whole.set(id, {import: own, key, name, files});
    for (const [id, {import: own, key, name, files}] of whole) {
      if (there.has(id)) continue;
      whole.delete(id);
      // One that was used only because the researcher asked for it leaves when that is taken back, and one whose files are all in a
      // larger image of another import when that one is there.
      const from = service.imports().find(stored => stored.id === own), left = from?.found.aside.find(({set}) => set === key);
      if (left) {
        const own = files.map(number => String(from!.files[number].content));
        if (left.why === "copy") expect([name, fields.some(field => own.every(one => field.files.some(number => String(service.imports().find(({id}) => id === field.import)!.files[number].content) === one)))]).toEqual([name, true]);
        continue;
      }
      const larger = given.has(own) && fields.some(field => field.import === own && field.files.length > files.length && files.every(number => field.files.includes(number)));
      expect([name, larger]).toEqual([name, true]);
    }
  };
  // In every other order there is one window alone. It has to be right by itself, and not only after it has asked for everything anew.
  const alone = chance(0.5), halted = new Set<string>(), stoppedOnce = new Set<string>(), goesOn = (key: string) => {halted.delete(key);};
  const kinds = ["image", "image", "image", "stack", "text", "label", "broken", "held"], chosen = new Map<string, string>(), sets: Array<Array<[string, string, number]>> = [], errors: unknown[] = [];
  world.late = () => chance(0.5);
  /** What the researcher asks for may be refused; the screen says so. */
  const asks = (work: Promise<unknown> | undefined) => {work?.catch(error => {if ((error as {code?: string}).code === undefined) errors.push(error);});};
  const open = async () => {const window = world.window();asks(window.imports.open("w", window.seen));await world.settle();return window;};
  const files = (set: Array<[string, string, number]>) => set.map(([path, content, modified]) => {chosen.set(`${path} ${modified}`, content);return world.file(path, content, modified);});
  let count = 0;
  const set = () => {
    const pair = one(PAIRS);
    return Array.from({length: 1 + Math.floor(next() * 6)}, (_, at): [string, string, number] => {
      const name = chance(0.5) ? `A0${1 + Math.floor(at / 2)}${pair[at % 2]}.tif` : `${one(["a", "b", "c", "d"])}${at}.tif`;
      return [name, `${one(kinds)} ${"x".repeat(Math.floor(next() * 12))}${chance(0.8) ? ++count : 0}`, sets.length + 1];});
  };
  await open();
  const windows = () => world.windows.filter(window => window.open), item = (window: Window, of: (item: ImportItem) => boolean = () => true) => one(window.state().items.filter(of));
  const acts: Array<[number, () => void | Promise<unknown>]> = [
    [3, () => {const own = set();sets.push(own);world.log.push(`chooses ${own.map(([path, content]) => `${path} (${content})`).join(", ")}`);asks(one(windows()).imports.add(files(own), goesOn));}],
    [2, () => {if (sets.length) {const own = one(sets);world.log.push(`chooses again ${own.map(([path]) => path).join(", ")}`);asks(one(windows()).imports.add(files(own), goesOn));}}],
    [2, () => {if (!sets.length) return;
      // The files of an earlier choice once more, now with the other colour of each.
      const first = one(sets), names = new Set(first.map(([path]) => path)), more = first.flatMap(([path]): Array<[string, string, number]> => {
        const pair = PAIRS.find(pair => pair.some(colour => path.endsWith(`${colour}.tif`))), at = pair?.findIndex(colour => path.endsWith(`${colour}.tif`)) ?? 0, other = pair && path.replace(`${pair[at]}.tif`, `${pair[1 - at]}.tif`);
        return other && !names.has(other) ? [[other, `image ${++count}`, sets.length + 1]] : [];});
      if (!more.length) return;
      const own = [...first, ...more];sets.push(own);world.log.push(`chooses more ${own.map(([path, content]) => `${path} (${content})`).join(", ")}`);asks(one(windows()).imports.add(files(own), goesOn));}],
    [2, () => {const window = one(windows());world.log.push("stops");for (const {key, stage} of window.state().items) if (stage === "sending" || stage === "reading") {halted.add(key);stoppedOnce.add(key);}asks(window.imports.cancel());}],
    [2, () => {const window = one(windows()), own = item(window, ({stage}) => RESTS.includes(stage));if (own) {world.log.push(`goes on with ${own.view?.id}`);goesOn(own.key);asks(window.imports.resume(own.key));}}],
    [1, () => {const window = one(windows()), own = item(window);if (own && sets.length) {world.log.push(`completes ${own.view?.id}`);goesOn(own.key);if (own.view) given.add(own.view.id);asks(window.imports.complete(own.key, files(one(sets))));}}],
    [2, () => {const window = one(windows()), own = item(window, ({view}) => !!view?.aside.length);if (own) {world.log.push(`uses ${own.view!.id}`);const was = halted.has(own.key), work = window.imports.use(own.key, own.view!.aside.filter(() => chance(0.5)).map(({id}) => id));
      // (What a stopped reading does not have any more is refused, and leaves the import as it was.)
      goesOn(own.key);work.catch(() => {if (was) halted.add(own.key);});asks(work);}}],
    [2, () => {const window = one(windows()), field = one(window.state().views.flatMap(({fields}) => fields)), stored = field && world.service.fields().find(({id}) => id === field.field_id);
      if (!stored) return;
      const before = JSON.parse(stored.way)[1], plane = {heights: {mode: "plane" as const, first: Math.floor(next() * 3), last: null}};
      for (const {id, form} of world.service.fields()) if (form === field.form) whole.delete(id);
      readAnew.add(field.form);
      world.log.push(`reads ${field.field_id} in another way`);const was = window.state().items.filter(({key, view}) => view?.fields.some(({form}) => form === field.form) && halted.has(key)).map(({key}) => key);
      // (Of an image that has just gone into a larger one it is refused.)
      was.forEach(goesOn);const work = window.imports.read({field_id: field.field_id, scope: "form", reading: chance(0.3) ? null : plane}, before);work.catch(() => {for (const key of was) halted.add(key);});asks(work);}],
    [1, () => {const window = one(windows()), own = item(window, ({view}) => !!view?.without_picture.length);if (own) {const number = one(own.view!.without_picture.flatMap(({numbers}) => numbers));
      world.log.push(`takes ${number} out of ${own.view!.id}`);asks(window.imports.takeOut(own.key, [number]));}}],
    [1, () => {world.held = !world.held;world.log.push(world.held ? "some files cannot be opened" : "all files can be opened");}],
    [1, () => {const window = one(windows()), own = item(window, ({view, stage}) => !view?.fields.length && stage !== "sending" && stage !== "reading");if (own) {world.log.push(`gives up ${own.view?.id}`);asks(window.imports.forget(own.key));}}],
    [1, async () => {if (!alone && windows().length < 2) {world.log.push("opens another window");await open();}}],
    [1, async () => {if (alone) return;const window = one(windows());world.log.push(`closes window ${window.number}`);world.close(window);if (!windows().length) await open();}],
    [1, () => {if (!alone) asks(one(windows()).imports.refresh());}],
    [2, () => {world.offline = !world.offline;world.log.push(world.offline ? "the connection ends" : "the connection is back");if (!world.offline) for (const window of windows()) asks(window.imports.reconnected());}],
    [1, () => {const path = sets.length ? one(one(sets))[0] : "";if (world.faults.has(path)) world.faults.delete(path);else if (path) world.faults.set(path, one([{code: "internal_error", status: 500}, {code: "disk_full", status: 413}]));world.log.push(`storing ${path} fails: ${world.faults.has(path)}`);}],
    [1, () => {const path = sets.length ? one(one(sets))[0] : "";if (world.unreadable.has(path)) world.unreadable.delete(path);else if (path) world.unreadable.add(path);world.log.push(`opening ${path} fails: ${world.unreadable.has(path)}`);}],
  ];
  // The Web service holds the readings back that wait: nothing else waits for them.
  let holding = false;
  acts.push([1, () => {holding = !holding;world.service.hold(holding ? "budget" : null);world.log.push(`readings are held back: ${holding}`);}]);
  const weight = acts.reduce((all, [own]) => all + own, 0);
  for (let turn = 0; turn < 160; turn++) {
    const kind = next();
    if (kind < 0.12) {let at = next() * weight;const act = acts.find(([own]) => (at -= own) < 0)![1];await act();await world.settle();}
    else if (kind < 0.8 && world.pending().length) await world.happen(one(world.pending()));
    else if (kind < 0.92) await world.work();
    else await world.pass();
    stays();
  }
  world.service.hold(null);
  if (alone) {
    // The connection is back, and the files that could not be sent still cannot be.
    const [window] = windows();
    world.log.push("the connection is there");world.offline = false;asks(window.imports.reconnected());expect(await world.rest()).toBe(true);
    check(world, window);checkContent(world, chosen);
    for (const {key, stage, view, failed, left, holds} of window.state().items) {
      const stored = world.service.imports().find(({client}) => client === key), missing = stored?.files.filter(file => !file.out && file.content.length < file.bytes).map(({path}) => path) ?? [];
      if (!stored) {expect(left.length + failed.length).toBeGreaterThan(0);continue;}
      // Nothing ends but by the researcher's word, and that word reaches the service. Without an image, nothing is left of it,
      // unless its image went into a larger one.
      // (It waits for files when the stop came before the answer to their announcement: this page has let go of them.)
      if (halted.has(key)) {expect(RESTS).toContain(stage);expect(view!.fields.length > 0 || view!.aside.some(({why}) => why === "copy") || world.service.finished(stored.id)).toBe(true);continue;}
      // (Read in another way since, it still keeps the files that it had been given just before the stop: `check`.)
      expect([stored.id, stage]).toEqual([stored.id, stage === "stopped" && stoppedOnce.has(key) && holds && view!.state === "done" ? "stopped" : "done"]);
      // Every file that did not arrive is named with the reason why. (Of one that was stopped, the service says that it did not.)
      if (!stoppedOnce.has(key)) expect(failed.map(({path}) => path).sort()).toEqual(missing.sort());
    }
  }
  // The computer is well again, and every window hears that the service answers.
  world.log.push("all is well again");
  world.offline = false;world.held = false;world.faults.clear();world.unreadable.clear();
  const calm = async () => {stays();expect(await world.rest()).toBe(true);stays();for (const window of windows()) asks(window.imports.refresh());expect(await world.rest()).toBe(true);};
  for (const window of windows()) asks(window.imports.reconnected());
  await calm();
  for (const window of windows()) check(world, window);
  checkContent(world, chosen);
  // Going on brings every import to its end: with the files of this page, or with those that are chosen again.
  const [window] = windows();
  for (const own of window.state().items.filter(({stage}) => stage === "stopped")) asks(window.imports.resume(own.key));
  await calm();
  // Files that several imports lack go on in one of them each time.
  const lacking = (own: Array<[string, string, number]>) => world.service.imports().filter(({files, found}) => files.some((file, _, stored) => {
    if (file.out) return false;
    // (A reason names a file by its path, which two files of one import may share.)
    const alone = stored.filter(({path}) => path === file.path).length === 1, unread = found.without.some(({why, path}) => why === "not_received" && path === file.path);
    return (file.content.length < file.bytes || alone && unread) && own.some(([path, , modified]) => path === file.path && modified === file.modified);})).length;
  /** Whether each image of a choice has all of its files in one import. (One that was given up, or taken out, is new when it is chosen again.) */
  const known = (own: Array<[string, string, number]>) => {
    const planned = planOf(own.map(([path]) => path)).fields?.map(({files}) => files.map(({path}) => path)) ?? [], alone = own.filter(([path]) => !planned.flat().includes(path)).map(([path]) => [path]);
    return [...planned, ...alone].every(paths => world.service.imports().some(({files}) => paths.every(path => files.some(file => !file.out && file.path === path && file.modified === own.find(([one]) => one === path)![2]))));
  };
  // (Or in an import that lacks the same file of the same folder, which was changed at another time.)
  const absent = () => world.service.imports().reduce((all, {files}) => all + files.filter(({out, content, bytes}) => !out && content.length < bytes).length, 0);
  for (const own of sets) for (let left = lacking(own), still = absent(); left > 0; left = lacking(own), still = absent()) {
    const before = known(own) ? world.service.imports().length : null;
    world.log.push(`chooses once more ${own.map(([path]) => path).join(", ")}`);asks(window.imports.add(files(own)));await calm();
    expect([lacking(own), lacking(own) < left || absent() < still]).toEqual([lacking(own), true]);if (before !== null) expect(world.service.imports().length).toBe(before);
  }
  world.log.push("the end");stays();
  for (const own of windows()) check(world, own);
  checkContent(world, chosen);
  expect(window.state().items.filter(({stage}) => stage !== "done").map(({key, stage}) => [key, stage])).toEqual([]);
  for (const {files: stored} of world.service.imports()) for (const file of stored) if (!file.out) expect([file.path, file.content.length]).toEqual([file.path, file.bytes]);
  expect(errors).toEqual([]);
}

const single = process.env.IMPORT_ORDER, count = single ? 1 : Number(process.env.IMPORT_ORDERS ?? 300);
/** Orders that failed once, beyond those that always run. */
const FAILED = [1224, 2371, 2801];
it(`holds what must be true in ${count} random orders`, async () => {
  for (const seed of single ? [Number(single)] : [...Array.from({length: count}, (_, at) => at + 1), ...FAILED]) {
    let story: readonly string[] = [];
    try {await play(seed, ({log}) => {story = log;});} catch (error) {
      if (single) console.log(story.join("\n"));
      throw new Error(`IMPORT_ORDER=${seed}: ${(error as Error).message}`, {cause: error});
    }
  }
}, 60_000 + count * 100);
