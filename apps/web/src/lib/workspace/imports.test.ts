import {describe, expect, it, vi} from "vitest";
import {UNREACHABLE_CODE} from "../api";
import {planOf} from "./import-plan";
import {createWorld, sending, type Window} from "./import-world.fixture";
import {createImports, folderOf, underWay} from "./imports";

/** What only the way to the API does; that to the storage has its own in file-ways.test.ts. */
const itAtTheApi = it.runIf(sending.by === "api");
/** A window with the workspace open. */
async function opened(world = createWorld()) {
  const window = world.window();
  void window.imports.open("w");await world.rest();
  return {world, window, imports: window.imports, item: (at = 0) => window.state().items[at], line: () => underWay(window.state()),
    /** What was asked of the service, in its order. */
    asked: (of = "") => world.log.filter(line => line.startsWith(`${window.number}: request `)).map(line => line.slice(11)).filter(line => line.startsWith(of)),
    choose: (...files: Array<[string, string, number?]>) => files.map(([path, content, modified]) => world.file(path, content, modified))};
}
/** The same numbers for the same seed. */
const random = (seed: number) => () => {seed = seed + 0x6d2b79f5 | 0;let t = Math.imul(seed ^ seed >>> 15, 1 | seed);t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;return ((t ^ t >>> 14) >>> 0) / 4294967296;};
/** Lets things happen until this holds. */
async function until(world: ReturnType<typeof createWorld>, now: () => boolean) {
  for (let turn = 0; !now(); turn++) {
    expect(turn).toBeLessThan(2000);
    if (!await world.next() && !now()) throw new Error("Nothing is left to happen.");
  }
}
const paths = (window: Window) => window.state().views.flatMap(({fields}) => fields.map(({path}) => path));
const whys = (window: Window, at = 0) => window.state().items[at].view!.without_picture.map(({why, files}) => [why, ...files]);

describe("images on their way", () => {
  it("are sent whatever they are, and shown one by one; what surely is no image stays on the computer and is named", async () => {
    const {world, window, imports, item, asked, choose} = await opened(), seen: string[][] = [];
    imports.subscribe(() => {if (seen.at(-1)?.join() !== window.state().arrived.join()) seen.push([...window.state().arrived]);});
    void imports.add(choose(["day 1/a.tif", "image 1"], ["day 1/b.czi", "image 2"], ["day 1/notes.txt", "text"], ["day 1/memo.docx", "names of patients"], ["day 1/Thumbs.db", "x"]));
    await world.rest();
    expect(paths(window)).toEqual(["day 1/a.tif", "day 1/b.czi"]);expect(seen).toEqual([[], ["field-1"], ["field-1", "field-2"]]);
    expect(item()).toMatchObject({stage: "done", error: "", failed: [], left: ["day 1/memo.docx", "day 1/Thumbs.db"], holds: false});
    expect(whys(window)).toEqual([["not_an_image", "day 1/notes.txt"]]);
    expect(world.service.imports()[0].files.map(({path}) => path)).toEqual(["day 1/a.tif", "day 1/b.czi", "day 1/notes.txt"]);
    // In pieces, each file from its beginning, and nothing twice.
    expect(asked("PUT").sort()).toEqual(["PUT /imports/i1/files/0?offset=0", "PUT /imports/i1/files/0?offset=4", "PUT /imports/i1/files/1?offset=0", "PUT /imports/i1/files/1?offset=4", "PUT /imports/i1/files/2?offset=0"]);
  });
  it("travel in the order of their sizes: many small ones are there before a large one ends", async () => {
    const {world, imports, asked, choose} = await opened();
    void imports.add(choose(...Array.from({length: 9}, (_, at): [string, string] => [`${at}.tif`, `image ${at}${"x".repeat(at === 0 ? 40 : 0)}`])));await world.rest();
    const first = asked("PUT").filter(line => line.endsWith("offset=0"));
    expect(first).toHaveLength(9);expect(first.at(-1)).toContain("/files/0?");
  });
  it("go with what their names say, and with what the names leave open", async () => {
    const world = createWorld(), window = world.window(), sent: string[] = [], plan = {fields: [{name: "WT", files: [{path: "WT_c1.tif", colour: "c1"}, {path: "WT_c2.tif", colour: "c2"}], sure: false}]};
    const imports = createImports({workspace: async () => "w", onFields: () => {}, plan: () => plan,
      send: async <T,>(path: string, options: RequestInit = {}) => {if (options.method === "POST" && path.endsWith("/imports")) sent.push(String(options.body));return world.service.answer(options.method ?? "GET", path.replace("/v1/workspaces/w", ""), typeof options.body === "string" ? JSON.parse(options.body) : options.body) as T;},
      wait: async () => {world.service.work();}, claims: {take: async () => true, leave: () => {}, others: async () => new Set(), before: () => false}});
    void imports.open("w");await imports.add(["WT_c1.tif", "WT_c2.tif"].map(name => new File([`image ${name}`], name)));
    expect(JSON.parse(sent[0]).plan).toEqual(plan);
    expect(imports.getSnapshot().items).toMatchObject([{stage: "done", view: {fields: [{name: "WT"}]}}]);window.imports.dispose();
  });
  it.each(["the screen", "the import"])("belong to the workspace that is just being opened, also when %s knows it first", async first => {
    const {world, choose, window: earlier} = await opened();
    void earlier.imports.add(choose(["broken.tif", "broken"]));await world.rest();world.close(earlier);
    let told!: (id: string) => void;
    const known = new Promise<string>(done => {told = done;}), {imports, state} = world.window(() => known), apart: unknown[] = [];
    imports.subscribe(() => apart.push(state().apart));
    void imports.open(null);void imports.add(choose(["a.tif", "image 1"]));await world.settle();
    if (first === "the screen") {void imports.open("w");await world.settle();told("w");} else {told("w");await world.settle();void imports.open("w");}
    await world.rest();
    expect(apart.filter(Boolean)).toEqual([]);
    // What was said of the earlier files is there too.
    expect(state().items.map(({view}) => [view!.fields.length, view!.without_picture.length])).toEqual([[0, 1], [1, 0]]);
  });
  it("are named when there is nothing to send at all", async () => {
    const {world, window, imports, item, asked, choose} = await opened(), named = vi.fn();
    void imports.add(choose(["memo.docx", "x"]), named);await world.rest();
    expect(item()).toMatchObject({stage: "done", view: null, left: ["memo.docx"]});expect(named).toHaveBeenCalledWith(item().key);
    expect(asked("POST")).toEqual([]);expect(world.service.imports()).toEqual([]);
    await imports.forget(item().key);expect(window.state().items).toEqual([]);
  });
  it("call a new analysis like the folder that was chosen", () => {
    expect(folderOf(["2026-11-02 Ki67/DMSO/1.czi", "2026-11-02 Ki67/notes.txt"])).toBe("2026-11-02 Ki67");
    expect(folderOf(["1.czi", "2.czi"])).toBeUndefined();
    expect(folderOf(["a/1.czi", "b/2.czi"])).toBeUndefined();
  });
  it("say how far they are, and of large files how much of them has arrived", async () => {
    const {world, window, imports, choose} = await opened(), seen: string[] = [];
    imports.subscribe(() => {const line = underWay(window.state());if (seen.at(-1) !== line) seen.push(line);});
    void imports.add(choose(["a.tif", "image 1"], ["b.tif", "image 2"]));await world.rest();
    expect(seen).toEqual(["ファイルを取り込み中：0 / 2", "ファイルを取り込み中：1 / 2", "ファイルを取り込み中：2 / 2", "画像を読み取り中：0 / 2", "画像を読み取り中：1 / 2", "画像を読み取り中：2 / 2", ""]);
    expect(underWay({under: {phase: "sending", done: 0, of: 1, now: null, bytes: {done: 3 * 1024 ** 3, of: 4 * 1024 ** 3}}})).toBe("ファイルを取り込み中：0 / 1（75%）");
  });
});

describe("a file that cannot be sent", () => {
  it.each([["internal_error", 500], ["disk_full", 413]])("ends alone (%s): the others go on, the import is read, and going on sends this one alone", async (code, status) => {
    const {world, window, imports, item, line, asked, choose} = await opened();
    world.faults.set("3.tif", {code, status});
    void imports.add(choose(...Array.from({length: 12}, (_, at): [string, string] => [`${at}.tif`, `image ${at}`])));await world.rest();
    expect(line()).toBe("");expect(item()).toMatchObject({stage: "done", error: "", failed: [{path: "3.tif", why: code}], holds: true});
    expect(paths(window)).toHaveLength(11);expect(whys(window)).toEqual([["not_received", "3.tif"]]);
    world.faults.clear();world.log.length = 0;
    void imports.resume(item().key);await until(world, () => line().startsWith("ファイルを取り込み中"));await until(world, () => asked("PUT").length === 1);
    expect(item().failed).toEqual([]);await world.rest();
    expect(new Set(asked("PUT").map(own => own.split("?")[0]))).toEqual(new Set(["PUT /imports/i1/files/3"]));
    expect(paths(window)).toHaveLength(12);expect(item()).toMatchObject({stage: "done", failed: [], holds: false});expect(whys(window)).toEqual([]);
  });
  it("may be one that the browser cannot open, or one that it reads only in part", async () => {
    const {world, window, imports, item, choose} = await opened(), short = choose(["short.tif", "image 12345"])[0], slice = short.slice.bind(short);
    world.unreadable.add("gone.tif");
    short.slice = (start, end) => {const part = slice(start, end);if (start) part.arrayBuffer = async () => new ArrayBuffer(1);return part;};
    void imports.add([...choose(["gone.tif", "image 1"], ["a.tif", "image 2"]), short]);await world.rest();
    expect(item()).toMatchObject({stage: "done", failed: [{path: "short.tif", why: "unreadable"}, {path: "gone.tif", why: "unreadable"}].sort(() => item().failed[0].path === "short.tif" ? 0 : -1)});
    expect(paths(window)).toEqual(["a.tif"]);expect(whys(window)).toEqual([["not_received", "gone.tif", "short.tif"]]);
  });
  it("is found by its name when it is chosen alone, and not with its folder", async () => {
    const {world, window, imports, item, choose} = await opened();
    world.unreadable.add("day 1/a.tif");
    void imports.add(choose(["day 1/a.tif", "image 1"], ["day 1/b.tif", "image 2"]));await world.rest();
    world.unreadable.clear();
    void imports.complete(item().key, choose(["a.tif", "image 1"]));await world.rest();
    expect(paths(window).sort()).toEqual(["day 1/a.tif", "day 1/b.tif"]);expect(item()).toMatchObject({failed: [], view: {without_picture: []}});
  });
});

describe("a connection that ends", () => {
  itAtTheApi("for a moment costs nothing: each file goes on from what the service has", async () => {
    const {world, window, imports, asked, choose} = await opened();
    void imports.add(choose(["a.tif", "image 123456"]));
    // The piece arrives, and its answer is lost.
    await until(world, () => world.pending().some(({what, kind}) => kind === "answer" && what.includes("offset=4")));
    world.offline = true;await until(world, () => world.timers().length > 0);world.offline = false;
    const start = world.time();await world.rest();
    expect(paths(window)).toEqual(["a.tif"]);expect(asked("PUT")).toEqual(["PUT /imports/i1/files/0?offset=0", "PUT /imports/i1/files/0?offset=4", "PUT /imports/i1/files/0?offset=4", "PUT /imports/i1/files/0?offset=8"]);
    expect(world.timers()).toEqual([]);expect(world.time()).toBeGreaterThanOrEqual(start + 1000);
  });
  it("for longer stops the import with what arrived, and it goes on when the service answers again", async () => {
    const {world, window, imports, item, line, asked, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"], ["b.tif", "image 2"]));
    await until(world, () => asked("PUT").length === 3);world.offline = true;await world.rest();
    expect(line()).toBe("");expect(item()).toMatchObject({stage: "stopped", error: UNREACHABLE_CODE, holds: true, failed: []});expect(window.state().error).toBe(UNREACHABLE_CODE);
    world.offline = false;world.log.length = 0;
    void imports.reconnected();await world.rest();
    expect(asked("PUT")).toHaveLength(1);expect(window.state()).toMatchObject({error: "", items: [{stage: "done"}]});expect(paths(window)).toEqual(["a.tif", "b.tif"]);
    expect(world.service.imports()).toHaveLength(1);
  });
  itAtTheApi("for a moment at the service, which says so, costs nothing either", async () => {
    const {world, window, imports, asked, choose} = await opened();
    world.faults.set("a.tif", {code: "service_unavailable", status: 503});
    void imports.add(choose(["a.tif", "image 1"]));await until(world, () => world.timers().length > 0);world.faults.clear();await world.rest();
    expect(paths(window)).toEqual(["a.tif"]);expect(asked("PUT").filter(line => line.endsWith("offset=0"))).toHaveLength(2);expect(asked("POST").filter(line => line.endsWith("/start"))).toHaveLength(1);
  });
  itAtTheApi("and a service that lost a part of a file: it is sent from what is there", async () => {
    const {world, window, imports, asked, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1234567890"]));await until(world, () => asked("PUT").length === 3);
    const [stored] = world.service.imports()[0].files;stored.content = stored.content.slice(0, 2);await world.rest();
    expect(new TextDecoder().decode(stored.content)).toBe("image 1234567890");expect(paths(window)).toEqual(["a.tif"]);expect(asked("PUT")).toContain("PUT /imports/i1/files/0?offset=2");
  });
  it("again when the researcher goes on: nothing is read before the files are sent", async () => {
    const {world, window, imports, item, asked, choose} = await opened();
    world.offline = true;
    void imports.add(choose(["a.tif", "image 1"]));await world.rest();
    expect(item()).toMatchObject({stage: "stopped", view: null, error: UNREACHABLE_CODE});
    world.offline = false;void imports.resume(item().key);await until(world, () => asked("PUT").length === 1);world.offline = true;await world.rest();
    world.log.length = 0;void imports.resume(item().key);await world.rest();
    expect(item()).toMatchObject({stage: "stopped", error: UNREACHABLE_CODE});expect(asked("POST")).toEqual([]);
    world.offline = false;void imports.resume(item().key);await world.rest();
    expect(item()).toMatchObject({stage: "done", error: "", failed: []});expect(paths(window)).toEqual(["a.tif"]);
  });
  it("before the first answer: the import is announced once more, and is the same", async () => {
    const {world, window, imports, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"]));await until(world, () => world.pending().some(({what, kind}) => kind === "answer" && what.startsWith("POST")));
    world.offline = true;await until(world, () => world.timers().length > 0);world.offline = false;await world.rest();
    expect(world.service.imports()).toHaveLength(1);expect(paths(window)).toEqual(["a.tif"]);
  });
});

describe("files that are chosen again", () => {
  it("go on where they stopped, in every import that lacks them; what is new among them is an import of its own, with all files of its images", async () => {
    const world = createWorld(), first = await opened(world), sets: Array<Array<[string, string, number?]>> = [[["a.tif", "image 1", 7], ["A06_c1.tif", "image 2", 7]], [["b.tif", "image 3", 8]]];
    for (const set of sets) {void first.imports.add(first.choose(...set));await until(world, () => first.asked("PUT").length === (set === sets[0] ? 1 : 3));}
    world.close(first.window);
    const {window, imports, asked, choose} = await opened(world);
    expect(window.state().items.map(({stage}) => stage)).toEqual(["waiting", "waiting"]);
    const named: string[] = [];
    void imports.add(choose(...sets[1]), key => named.push(key));await world.rest();
    void imports.add(choose(...sets[0], ["A06_c2.tif", "image 4", 7], ["memo.docx", "x"]), key => named.push(key));await world.rest();
    const {items} = window.state();
    expect(world.service.imports()).toHaveLength(3);expect(named).toEqual([items[1].key, items[0].key, items[2].key]);
    expect(items.map(({stage, left}) => [stage, left])).toEqual([["done", []], ["done", []], ["done", ["memo.docx"]]]);
    expect(paths(window)).toEqual(["a.tif", "b.tif", "A06_c1.tif"]);expect(world.service.fields().map(({name, files}) => [name, files.length]).sort()).toEqual([["A06", 2], ["a", 1], ["b", 1]]);
    expect(asked("PUT").filter(line => line.includes("/i2/"))).toEqual(["PUT /imports/i2/files/0?offset=0", "PUT /imports/i2/files/0?offset=4"]);
  });
  it("change nothing of the images that are there, whatever the new names would mean beside theirs", async () => {
    // The two days are called in two ways: read together, no name would say a colour any more.
    const pairs = (names: readonly string[], ends: readonly string[], day: number) => names.flatMap(name => ends.map((end): [string, string, number] => [`${name}-${end}.tif`, `image ${name} ${end}`, day]));
    const old = pairs(["WT_1", "WT_2", "KO_1", "KO_2"], ["ch1", "ch2"], 1), late = pairs(["WT_3", "KO_3"], ["c1", "c2"], 2);
    expect(planOf(old.map(([path]) => path)).fields).toHaveLength(4);expect(planOf([...old, ...late].map(([path]) => path)).fields).toEqual([]);
    const world = createWorld({plan: planOf}), {window, imports, item, choose} = await opened(world), there = () => world.service.fields().map(({id, name, files}) => [id, name, files.length]);
    world.faults.set("KO_2-ch2.tif", {code: "internal_error", status: 500});
    void imports.add(choose(...old));await world.rest();
    const before = there();expect(before.map(([, ...said]) => said)).toEqual([["WT_1", 2], ["WT_2", 2], ["KO_1", 2], ["KO_2", 1]]);
    world.faults.clear();void imports.add(choose(...old, ...late));await world.rest();
    expect(there().slice(0, 3)).toEqual(before.slice(0, 3));expect(there().slice(3).map(([, ...said]) => said)).toEqual([["KO_2", 2], ["WT_3", 2], ["KO_3", 2]]);
    // The same, given to the import itself.
    void imports.complete(item().key, choose(...pairs(["WT_4"], ["c1", "c2"], 3)));await world.rest();
    expect(there().slice(0, 3)).toEqual(before.slice(0, 3));expect(there().slice(3).map(([, ...said]) => said).sort()).toEqual([["KO_2", 2], ["KO_3", 2], ["WT_3", 2], ["WT_4", 2]]);
    expect(window.state().items.map(({stage}) => stage)).toEqual(["done", "done"]);
  });
  it("complete an image that lacks a colour, where the researcher gives them to its import", async () => {
    const {world, window, imports, item, choose} = await opened(createWorld({plan: planOf})), there = () => world.service.fields().map(({id, name, files}) => [id, name, files.length]);
    void imports.add(choose(["A05_DAPI.tif", "image 1"], ["A06_DAPI.tif", "image 2"], ["A06_GFP.tif", "image 3"]));await world.rest();
    const before = there();expect(before.map(([, ...said]) => said)).toEqual([["A05_DAPI", 1], ["A06", 2]]);
    void imports.complete(item().key, choose(["A05_GFP.tif", "image 4"], ["A07_GFP.tif", "image 5"]));await world.rest();
    expect(there().map(([, ...said]) => said)).toEqual([["A05", 2], ["A06", 2], ["A07_GFP", 1]]);expect(there()[1]).toEqual(before[1]);expect(window.state().items).toHaveLength(1);
    // The page is read again, and does not know what was said of the files before.
    const now = there();world.close(window);const again = await opened(world);
    void again.imports.complete(again.item().key, choose(["A08_DAPI.tif", "image 6"], ["A08_GFP.tif", "image 7"]));await world.rest();
    expect(there().slice(0, 3)).toEqual(now);expect(there().slice(3).map(([, ...said]) => said)).toEqual([["A08", 2]]);
  });
  it("have their image whole after the page was read again, also when others are chosen with them", async () => {
    const world = createWorld({plan: planOf}), first = await opened(world), there = () => world.service.fields().map(({name, files}) => [name, files.length]).sort();
    world.faults.set("A06_GFP.tif", {code: "internal_error", status: 500});
    void first.imports.add(first.choose(["A06_DAPI.tif", "image 1"], ["A06_GFP.tif", "image 2"]));await world.rest();expect(there()).toEqual([["A06", 1]]);
    world.close(first.window);world.faults.clear();
    // The new page does not know what the first one said of these two; the new files need a plan of their own.
    const {imports, item, choose} = await opened(world);
    void imports.complete(item().key, choose(["A06_GFP.tif", "image 2"], ["A07_DAPI.tif", "image 3"], ["A07_GFP.tif", "image 4"]));await world.rest();
    expect(there()).toEqual([["A06", 2], ["A07", 2]]);
  });
  it("and called like a file that is there are read by themselves: the plan would mean that one", async () => {
    const {world, window, imports, item, choose} = await opened(), there = () => world.service.fields().map(({id, name, files}) => [id, name, files.length]);
    void imports.add(choose(["A06_c1.tif", "image 1", 1], ["a.tif", "image 2", 1]));await world.rest();
    const before = there();expect(before.map(([, ...said]) => said)).toEqual([["A06_c1", 1], ["a", 1]]);
    void imports.complete(item().key, choose(["A06_c1.tif", "image 3", 2], ["A06_c2.tif", "image 4", 2]));await world.rest();
    expect(there().slice(0, 2)).toEqual(before);expect(paths(window)).toEqual(["A06_c1.tif", "a.tif", "A06_c1.tif", "A06_c2.tif"]);
  });
  it("go on in all imports that lack one of them, also when they are chosen together", async () => {
    const world = createWorld(), first = await opened(world), sets: Array<[string, string]> = ["a.tif", "b.tif"].map((name, at) => [name, `image ${at} ${"x".repeat(40)}`]);
    for (const set of sets) void first.imports.add(first.choose(set));
    await until(world, () => first.asked("PUT").length === 2);world.close(first.window);
    const {window, imports, choose} = await opened(world), named: string[] = [];
    void imports.add(choose(...sets), key => named.push(key));await world.rest();
    expect(window.state().items.map(({stage}) => stage)).toEqual(["done", "done"]);expect(paths(window)).toEqual(["a.tif", "b.tif"]);expect(named).toEqual(window.state().items.map(({key}) => key));
  });
  /** One colour of two images was chosen, and one of its files did not arrive; then the page was closed. */
  async function halfOfOneColour() {
    const world = createWorld({plan: planOf}), first = await opened(world), folder: Array<[string, string]> = [["A01_DAPI.tif", "image 1"], ["A01_GFP.tif", "image 3"], ["A02_DAPI.tif", "image 2"], ["A02_GFP.tif", "image 4"]];
    world.faults.set("A02_DAPI.tif", {code: "internal_error", status: 500});
    void first.imports.add(first.choose(folder[0], folder[2]));await world.rest();world.close(first.window);world.faults.clear();
    return {...await opened(world), folder, there: () => world.service.fields().map(({name, files}) => [name, files.length]).sort()};
  }
  it("are whole images when more colours are chosen now than an import that broke off has, and that one comes to its end, too", async () => {
    const {world, window, imports, choose, folder, there} = await halfOfOneColour();
    expect(there()).toEqual([["A01_DAPI", 1]]);
    void imports.add(choose(...folder));await world.rest();
    expect(there()).toEqual([["A01", 2], ["A02", 2]]);expect(window.state().items.map(({stage, failed}) => [stage, failed])).toEqual([["done", []], ["done", []]]);
    // The first import has no image any more: its files are in the larger ones.
    expect(window.state().items[0].view).toMatchObject({fields: [], aside: [{why: "copy", path: "A01_DAPI.tif"}, {why: "copy", path: "A02_DAPI.tif"}], without_picture: []});
  });
  it("go on first where most of them are known, and what lies whole in another import is not brought once more for the others", async () => {
    const {world, imports, choose, folder, there} = await halfOfOneColour(), lacking = () => world.service.imports().map(({files}) => files.filter(({content, bytes}) => content.length < bytes).map(({path}) => path));
    // The whole folder breaks off as well.
    world.faults.set("A02_GFP.tif", {code: "internal_error", status: 500});world.faults.set("A02_DAPI.tif", {code: "internal_error", status: 500});
    void imports.add(choose(...folder));await world.rest();world.faults.clear();
    expect(lacking()).toEqual([["A02_DAPI.tif"], ["A02_DAPI.tif", "A02_GFP.tif"]]);
    void imports.add(choose(...folder));await world.rest();
    expect(lacking()).toEqual([["A02_DAPI.tif"], []]);expect(there()).toEqual([["A01", 2], ["A02", 2]]);
    void imports.add(choose(...folder));await world.rest();
    expect(lacking()).toEqual([[], []]);expect(there()).toEqual([["A01", 2], ["A02", 2]]);
  });
  it("are others when they were changed at another time: images of one camera have one size, and two days one name", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1", 7]));await until(world, () => first.asked("PUT").length === 1);world.close(first.window);
    const {window, imports, choose} = await opened(world);
    void imports.add(choose(["a.tif", "image 2", 8]));await world.rest();
    expect(window.state().items.map(({stage}) => stage)).toEqual(["waiting", "done"]);expect(world.service.imports()).toHaveLength(2);
  });
  /** A folder of which the page had sent some files when it was closed, those of `there`. */
  async function broken(files: Array<[string, string, number]>, there: string[]) {
    const world = createWorld(), first = await opened(world), arrived = () => world.service.imports()[0]?.files.filter(({content, bytes}) => content.length === bytes).map(({path}) => path) ?? [];
    for (const [path] of files) if (!there.includes(path)) world.faults.set(path, {code: "internal_error", status: 500});
    void first.imports.add(first.choose(...files));await until(world, () => there.every(path => arrived().includes(path)));
    world.close(first.window);world.faults.clear();
    expect(arrived().sort()).toEqual([...there].sort());
    return {...await opened(world), content: () => world.service.imports().map(({files}) => files.map(({path, content}) => [path, new TextDecoder().decode(content)]))};
  }
  const day = (folder: string, time: number): Array<[string, string, number]> => ["a", "b", "c", "d"].map(name => [`${folder}/${name}.tif`, `image ${name}`, time]);
  it("are known by what they hold, whatever they are called now and whenever they were copied: nothing that is there is sent again", async () => {
    const {world, window, imports, asked, choose, content} = await broken(day("day 1", 7), ["day 1/a.tif", "day 1/b.tif"]), sent = asked("PUT").length;
    void imports.add(choose(...day("copy", 9).map(([path, own, time]): [string, string, number] => [path.replace("a.tif", "first.tif"), own, time])));await world.rest();
    expect(content()).toEqual([day("day 1", 7).map(([path, own]) => [path, own])]);
    expect(window.state().items.map(({stage}) => stage)).toEqual(["done"]);expect(paths(window).sort()).toEqual(day("day 1", 7).map(([path]) => path));
    expect(asked("PUT").slice(sent).every(line => /files\/[23]\?/.test(line))).toBe(true);
  });
  it("are others with one other byte, also under the same name, of the same size and time", async () => {
    const {world, window, imports, choose, content} = await broken(day("day 1", 7), ["day 1/a.tif", "day 1/b.tif"]);
    void imports.add(choose(...day("day 1", 7).map(([path, own, time]): [string, string, number] => [path, path.endsWith("a.tif") ? "image A" : own, time])));await world.rest();
    expect(content()).toEqual([day("day 1", 7).map(([path, own]) => [path, own]), [["day 1/a.tif", "image A"]]]);
    expect(window.state().items.map(({stage}) => stage)).toEqual(["done", "done"]);
  });
  it("are others with one other byte also where they are given to the import itself", async () => {
    const {world, window, imports, item, choose, content} = await broken(day("day 1", 7), ["day 1/a.tif", "day 1/b.tif"]), changed = day("day 1", 7).map(([path, own, time]): [string, string, number] => [path, path.endsWith("a.tif") ? "image A" : own, time]);
    for (let turn = 0; turn < 2; turn++) {
      void imports.complete(item().key, choose(...changed));await world.rest();
      expect(content()).toEqual([[...day("day 1", 7).map(([path, own]) => [path, own]), ["day 1/a.tif", "image A"]]]);expect(world.service.fields()).toHaveLength(5);
    }
    expect(window.state().items.map(({stage}) => stage)).toEqual(["done"]);
  });
  it("are not those of another folder because of one small file that every folder has", async () => {
    const folder = (name: string, time: number): Array<[string, string, number]> => [[`${name}/a.tif`, `image ${name} a`, time], [`${name}/b.tif`, `image ${name} b`, time], [`${name}/settings.xml`, "text", time]];
    const {world, window, imports, choose, content} = await broken(folder("WT", 7), ["WT/a.tif", "WT/settings.xml"]);
    void imports.add(choose(...folder("KO", 8)));await world.rest();
    expect(content()[1]).toEqual(folder("KO", 8).map(([path, own]) => [path, own]));expect(window.state().items.map(({stage}) => stage)).toEqual(["waiting", "done"]);
    // Nor when both are chosen together, as one folder.
    void imports.add(choose(...folder("WT", 7), ...folder("HET", 9)));await world.rest();
    expect(content()[0]).toEqual(folder("WT", 7).map(([path, own]) => [path, own]));expect(content()[2]).toEqual(folder("HET", 9).map(([path, own]) => [path, own]));
  });
  /** What the service holds of each file, by the place in the first import, and all that came beside them. */
  const held = (content: () => string[][][], files: Array<[string, string, number]>) => {const [first, ...more] = content();return {places: Object.fromEntries(first.slice(0, files.length)), beside: [...first.slice(files.length), ...more.flat()]};};
  /** Chooses `files` once more after all but `lacks` had come, for a new import or for the one that lacks some. */
  async function again(all: Array<[string, string, number]>, lacks: string[], files: Array<[string, string, number]>, way: "add" | "complete") {
    const own = await broken(all, all.map(([path]) => path).filter(path => !lacks.includes(path))), sent = own.asked("PUT").length;
    void (way === "add" ? own.imports.add(own.choose(...files)) : own.imports.complete(own.item().key, own.choose(...files)));await own.world.rest();
    return {...held(own.content, all), missing: own.window.state().items.flatMap(({view}) => view?.without_picture.filter(({why}) => why === "not_received").flatMap(({files}) => files) ?? []), waiting: own.window.state().items.flatMap(({missing}) => missing), sent: own.asked("PUT").slice(sent).filter(line => line.endsWith("offset=0")).length};
  }
  // (All of one size, as the images of one experiment are.)
  const WAYS = ["add", "complete"] as const, EMPTY = "image none";
  it.each(WAYS)("are sent when they are still missing, though another file that has come holds the same, as an empty channel does (%s)", async way => {
    const plate: Array<[string, string, number]> = [["A_c1.tif", "image A-c1", 7], ["A_c2.tif", EMPTY, 7], ["B_c1.tif", "image B-c1", 7], ["B_c2.tif", EMPTY, 7]];
    const lost = ["B_c2.tif"], whole = Object.fromEntries(plate);
    expect(await again(plate, lost, [["B_c2.tif", EMPTY, 7]], way)).toMatchObject({places: whole, beside: [], sent: 1});
    // Alone, with another time, nobody can tell what it is: it is an image of its own, and the place stays free.
    for (const path of ["B_c2.tif", "copy/B_c2.tif"]) expect(await again(plate, lost, [[path, EMPTY, 9]], way)).toMatchObject({places: {...whole, "B_c2.tif": ""}, beside: [[path, EMPTY]], sent: 1});
    // With the others of its folder it goes to its place, and nothing else is sent.
    for (const to of ["", "copy/"]) expect(await again(plate, lost, plate.map(([path, own]) => [`${to}${path}`, own, 9]), way)).toMatchObject({places: whole, beside: [], sent: 1});
  });
  it.each(WAYS.flatMap(way => ([[way, "the same", EMPTY], [way, "something else", "image KO-2"]] as const)))("are never left out for one of the same name in another folder, nor put into its place (%s, the missing one holds %s)", async (way, what, other) => {
    {
      const both: Array<[string, string, number]> = [["WT/1.tif", "image WT-1", 7], ["WT/2.tif", other === EMPTY ? EMPTY : "image WT-2", 7], ["KO/1.tif", "image KO-1", 7], ["KO/2.tif", other, 7]], [[, wt1], [, wt2], [, ko1], [, ko2]] = both;
      const whole = Object.fromEntries(both), free = {...whole, "KO/2.tif": ""}, lost = ["KO/2.tif"], choose = (...files: Array<[string, string, number]>) => again(both, lost, files, way);
      // One file without its folder: from either of the two.
      for (const own of [wt2, ko2]) expect([what, await choose(["2.tif", own, 9])]).toMatchObject([what, {places: free, beside: [["2.tif", own]], sent: 1}]);
      // Of the same time, too, as after unpacking an archive: only what no file holds that is there can be the missing one.
      expect([what, await choose(["2.tif", wt2, 7])]).toMatchObject([what, {places: free, beside: [["2.tif", wt2]]}]);
      // A folder with both files is known by the other one.
      for (const folder of ["KO copy", "backup/KO"]) expect([what, folder, await choose([`${folder}/1.tif`, ko1, 9], [`${folder}/2.tif`, ko2, 9])]).toMatchObject([what, folder, {places: whole, beside: [], sent: 1}]);
      expect([what, await choose(["WT copy/1.tif", wt1, 9], ["WT copy/2.tif", wt2, 9])]).toMatchObject([what, {places: free, sent: way === "add" ? 2 : 0}]);
      // Files that were gathered from several folders: what comes from WT is never shown as KO.
      const mixed = await choose(["selected/1.tif", ko1, 9], ["selected/2.tif", wt2, 9]);
      expect([what, mixed.places, mixed.beside.map(([, own]) => own).includes(wt2)]).toEqual([what, free, true]);
      // One that was given another name.
      const renamed = await choose(["x.tif", wt1, 9]);expect([what, renamed]).toMatchObject([what, {places: free, beside: [["x.tif", wt1]]}]);
    }
  });
  it.each(WAYS)("go to their places in a copy of folders of which each has the same empty channel (%s)", async way => {
    const wells = ["W1", "W2", "W3", "W4"], plate = wells.flatMap((well): Array<[string, string, number]> => [[`${well}/s_c1.tif`, `image ${well}-1`, 7], [`${well}/s_c2.tif`, EMPTY, 7]]), whole = Object.fromEntries(plate);
    for (const there of [[], ["W1"], ["W1", "W3"]]) {
      const lost = wells.filter(well => !there.includes(well)).map(well => `${well}/s_c2.tif`), copy = (of: string[]) => plate.filter(([path]) => of.includes(path.slice(0, 2))).map(([path, own]): [string, string, number] => [path.replace("/", " copy/"), own, 9]);
      expect([there, await again(plate, lost, copy(wells), way)]).toMatchObject([there, {places: whole, beside: [], sent: lost.length}]);
      expect([there, await again(plate, lost, copy(["W2"]), way)]).toMatchObject([there, {places: {...whole, ...Object.fromEntries(lost.map(path => [path, path === "W2/s_c2.tif" ? EMPTY : ""]))}, beside: [], sent: 1}]);
    }
    // Only one file had come, and it may be any of the empty ones.
    const pair: Array<[string, string, number]> = [["KO/1_c1.tif", "image KO-1", 7], ["KO/1_c2.tif", EMPTY, 7], ["WT/1_c1.tif", "image WT-1", 7], ["WT/1_c2.tif", EMPTY, 7]];
    for (const lost of [["KO/1_c2.tif", "WT/1_c1.tif", "WT/1_c2.tif"], ["KO/1_c2.tif", "WT/1_c1.tif"]]) {
      const {places, beside} = await again(pair, lost, [["KO copy/1_c1.tif", "image KO-1", 9], ["KO copy/1_c2.tif", EMPTY, 9]], way);
      expect([lost, [places["KO/1_c2.tif"], ...beside.map(([, own]) => own)].filter(own => own === EMPTY).length]).toEqual([lost, 1]);expect([undefined, "", "image WT-1"]).toContain(places["WT/1_c1.tif"]);
    }
  });
  it.each(WAYS)("are never shown in the place of another one, and never lost without a word, whatever is chosen (%s)", async way => {
    for (let seed = 1; seed <= Number(process.env.CHOICES ?? 150); seed++) {
      const next = random(seed), chance = (share: number) => next() < share, some = <T,>(all: readonly T[], share: number) => all.filter(() => chance(share));
      // Two or three folders with the same names; some channels are empty, and one file may be the same in all of them.
      const names = ["1_c1.tif", "1_c2.tif", "2_c1.tif", "2_c2.tif"].slice(0, chance(0.5) ? 2 : 4), folders = ["WT", "KO", "HET"].slice(0, chance(0.5) ? 2 : 3), time = chance(0.5) ? 7 : 9, empty = chance(0.7), shared = chance(0.4);
      const all = folders.flatMap(folder => [...names.map((name, at): [string, string, number] => [`${folder}/${name}`, empty && name.endsWith("c2.tif") && chance(0.7) ? EMPTY : `image ${folder[0]}-${at + 1}`, 7]), ...(shared ? [[`${folder}/settings.xml`, "text 12345", 7] as [string, string, number]] : [])]);
      const lost = some(all.map(([path]) => path), 0.4);
      if (!lost.length || lost.length === all.length) continue;
      // Copies of whole folders under names that say theirs or not, files gathered in one folder, and files without one.
      const kind = Math.floor(next() * 5), renamed = (folder: string) => [`${folder} copy`, `backup/${folder}`, `set ${folders.indexOf(folder) + 1}`, folder][kind] ?? "";
      const picked = kind < 4 ? some(all, 0.8) : some(all, 0.4), taken = new Set<string>(), chosen: Array<[string, string, number]> = [], from: string[] = [];
      for (const [path, own] of picked) {
        const [folder, name] = path.split("/"), to = kind < 4 ? `${renamed(folder)}/${name}` : seed % 2 ? `selected/${name}` : name;
        if (!taken.has(to)) {taken.add(to);chosen.push([to, own, time]);from.push(path);}
      }
      if (!chosen.length) continue;
      const {places, beside} = await again(all, lost, chosen, way), about = JSON.stringify({seed, lost, chosen, places, beside});
      for (const [path, own] of all) expect([about, path, places[path] || own]).toEqual([about, path, own]);
      // Of the chosen ones that were missing, each came: to its place, or as a new one.
      for (const own of new Set(chosen.map(([, own]) => own))) {
        const wanted = from.filter((path, at) => chosen[at][1] === own && lost.includes(path)).length, came = lost.filter(path => places[path] === own).length + beside.filter(([, one]) => one === own).length;
        expect([about, own, came >= wanted]).toEqual([about, own, true]);
      }
    }
  });
  it("are not left out for one of another import while one of their name is missing", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["WT/2.tif", EMPTY, 7]));await world.rest();
    for (const path of ["KO/2.tif", "KO/3.tif"]) world.faults.set(path, {code: "internal_error", status: 500});
    void first.imports.add(first.choose(["KO/1.tif", "image KO-1", 7], ["KO/3.tif", "image KO-3", 7], ["KO/2.tif", EMPTY, 7]));await until(world, () => (world.service.imports()[1]?.files.filter(({content, bytes}) => content.length === bytes).length ?? 0) === 1);
    world.close(first.window);world.faults.clear();
    const {imports, choose} = await opened(world);
    void imports.add(choose(["KO/3.tif", "image KO-3", 7], ["2.tif", EMPTY, 9]));await world.rest();
    expect(world.service.imports().flatMap(({files}) => files.filter(({content}) => new TextDecoder().decode(content) === EMPTY).map(({path}) => path))).toEqual(["WT/2.tif", "2.tif"]);
  });
  it("are known in a copy of several folders that hold one same file each, whatever the folders are called", async () => {
    for (const same of ["text settings", "image empty"]) for (const renamed of [(path: string) => path, (path: string) => `backup/${path}`, (path: string) => path.replace("/", " copy/")]) {
      const plate = ["WT", "KO", "HET"].flatMap((name): Array<[string, string, number]> => [[`${name}/1.tif`, `image ${name} 1`, 7], [`${name}/2.tif`, `image ${name} 2`, 7], [`${name}/same.xml`, same, 7]]);
      const {world, window, imports, asked, choose, content} = await broken(plate, plate.map(([path]) => path).filter(path => path !== "KO/2.tif")), sent = asked("PUT").length;
      void imports.add(choose(...plate.map(([path, own]): [string, string, number] => [renamed(path), own, 9])));await world.rest();
      expect(content()).toEqual([plate.map(([path, own]) => [path, own])]);expect(asked("PUT").slice(sent).every(line => line.includes("/files/4?"))).toBe(true);
      expect(window.state().items.map(({stage}) => stage)).toEqual(["done"]);
    }
  });
  it("are known in a browser without the newest functions of the language", async () => {
    const own = Map.groupBy;
    try {
      (Map as {groupBy?: unknown}).groupBy = undefined;
      const {world, imports, choose, content} = await broken(day("day 1", 7), ["day 1/a.tif", "day 1/b.tif"]);
      void imports.add(choose(...day("copy", 9)));await until(world, () => world.service.imports()[0].files.every(({content, bytes}) => content.length === bytes));
      expect(content()).toHaveLength(1);
    } finally {Map.groupBy = own;}
    await Promise.resolve();
  });
  it("say how far they are compared where that takes a while", async () => {
    expect(underWay({under: {phase: "comparing", done: 3, of: 36, now: null}})).toBe("届いたファイルと照合中：3 / 36");
  });
  it("are those of another day when only the names and the sizes are the same", async () => {
    const {world, window, imports, choose, content} = await broken(day("Ki67", 7), ["Ki67/a.tif", "Ki67/b.tif"]);
    const later = day("Ki67", 9).map(([path, own, time]): [string, string, number] => [path, own.toUpperCase().replace("IMAGE", "image"), time]);
    void imports.add(choose(...later));await world.rest();
    expect(window.state().items.map(({stage, missing}) => [stage, missing])).toEqual([["waiting", ["Ki67/c.tif", "Ki67/d.tif"]], ["done", []]]);
    expect(content()[1]).toEqual(later.map(([path, own]) => [path, own]));
  });
  it("are read when all of them had arrived already", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1"]));await until(world, () => world.pending().some(({what}) => what.endsWith("/start")));world.close(first.window);
    const {window} = await opened(world);
    expect(window.state().items).toMatchObject([{stage: "done"}]);expect(paths(window)).toEqual(["a.tif"]);
  });
});

describe("an import that waits for files", () => {
  /** One image is there, a second file was announced and never sent. */
  async function halved() {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "stack 1"], ["label.jpg", "label"]));await world.rest();
    void first.imports.complete(first.item().key, first.choose(["b.tif", "stack 2"]));await until(world, () => first.asked("PUT").some(line => line.includes("/files/2")));world.close(first.window);
    return opened(world);
  }
  it("is read when something of it is changed, and comes to its end", async () => {
    const {world, window, imports, item, line} = await halved();
    expect(item().stage).toBe("waiting");
    void imports.use(item().key, [item().view!.aside[0].id]);await world.rest();
    expect(line()).toBe("");expect(item().stage).toBe("done");expect(paths(window)).toEqual(["a.tif", "label.jpg"]);expect(whys(window)).toEqual([["not_received", "b.tif"]]);
  });
  it("takes files that are chosen at the moment when it comes to its end", async () => {
    const {world, window, imports, item, choose} = await opened();let asks = true;
    imports.subscribe(() => {if (asks && window.state().items[0]?.stage === "done") {asks = false;void imports.complete(item().key, choose(["b.tif", "image 2"]));}});
    void imports.add(choose(["a.tif", "image 1"]));await world.rest();
    expect(asks).toBe(false);expect(paths(window)).toEqual(["a.tif", "b.tif"]);expect(world.service.imports()).toHaveLength(1);
  });
  it("is read with what has arrived when the researcher wants it so", async () => {
    const {world, window, imports, item} = await halved();
    void imports.resume(item().key);await world.rest();
    expect(item().stage).toBe("done");expect(whys(window)).toEqual([["not_received", "b.tif"]]);
  });
  it("names what a drop could not open, until it is chosen again; alone it begins with what is chosen then", async () => {
    const {world, window, imports, item, choose} = await opened(), lost = () => window.state().items.map(({failed, left}) => [failed.map(({path, why}) => `${path} ${why}`), left]);
    void imports.add(choose(["plate/a.tif", "image 1"]), undefined, ["plate/b.tif", "plate/memo.docx"]);await world.rest();
    expect(paths(window)).toEqual(["plate/a.tif"]);expect(lost()).toEqual([[["plate/b.tif unreadable"], ["plate/memo.docx"]]]);
    void imports.complete(item().key, choose(["b.tif", "image 2"]));await world.rest();
    expect(paths(window)).toEqual(["plate/a.tif", "plate/b.tif"]);expect(lost()).toEqual([[[], ["plate/memo.docx"]]]);
    void imports.add([], undefined, ["c.tif"]);await world.rest();
    expect(window.state().items.map(({stage, view}) => [stage, !!view])).toEqual([["done", true], ["done", false]]);
    void imports.complete(window.state().items[1].key, choose(["c.tif", "image 3"]));await world.rest();
    expect(paths(window)).toEqual(["plate/a.tif", "plate/b.tif", "c.tif"]);expect(lost()[1]).toEqual([[], []]);
  });
  it("has the image whole when the one of its files that a drop could not open is chosen again", async () => {
    const {world, window, imports, item, choose, asked} = await opened(), there = () => world.service.fields().map(({name, files}) => [name, files.length]);
    void imports.add(choose(["plate/A01_c1.tif", "image 1"], ["plate/A02_c1.tif", "image 2"], ["plate/A02_c2.tif", "image 3"]), undefined, ["plate/A01_c2.tif", "plate/A03_c1.tif", "plate/A03_c2.tif"]);
    await until(world, () => window.state().under?.phase === "reading");
    // What cannot come is not promised.
    expect(window.state().promised.map(([path]) => path)).toEqual(["plate/A01_c1.tif", "plate/A02_c1.tif"]);
    await world.rest();expect(there()).toEqual([["plate/A01", 1], ["plate/A02", 2]]);
    const [, kept] = world.service.fields();
    void imports.complete(item().key, choose(["A01_c2.tif", "image 4"]));await world.rest();
    expect(there()).toEqual([["plate/A01", 2], ["plate/A02", 2]]);expect(world.service.fields()[1].id).toBe(kept.id);
    // The plan has named the file from the beginning; the service hears of it once more, now that it has the file.
    expect(asked("PUT /imports/i1/arrangement")).toHaveLength(1);
  });
  it("waits as before when it could not be given up", async () => {
    const world = createWorld(), first = await opened(world), told = vi.fn();
    void first.imports.add(first.choose(["a.tif", "image 1"]));await until(world, () => first.asked("PUT").length === 1);world.close(first.window);
    const {window, imports, item} = await opened(world);
    world.offline = true;void imports.forget(item().key).catch(({code}) => told(code));await world.rest();
    expect(told).toHaveBeenCalledWith(UNREACHABLE_CODE);expect(item().stage).toBe("waiting");
    world.offline = false;void imports.forget(item().key);await world.rest();expect(window.state().items).toEqual([]);
  });
  it("waits also when that was tried while it was not clear yet whether another window sends its files", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1"]));await until(world, () => first.asked("PUT").length === 1);world.close(first.window);
    const window = world.window();void window.imports.open("w");await until(world, () => window.state().items[0]?.stage === "unclear");
    world.offline = true;void window.imports.forget(window.state().items[0].key).catch(() => {});await world.rest();
    expect(window.state().items).toMatchObject([{stage: "waiting"}]);
  });
  it("can be given up while it has no image", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1"]));await until(world, () => first.asked("PUT").length === 1);world.close(first.window);
    const {window, imports, item, asked} = await opened(world);
    void imports.forget(item().key);await world.rest();
    expect(asked().at(-1)).toBe("DELETE /imports/i1");expect(window.state().items).toEqual([]);expect(world.service.imports()).toEqual([]);
  });
});

describe("stopping", () => {
  it("forgets an import without an image, whatever is still on its way", async () => {
    const {world, window, imports, line, choose} = await opened(), seen: string[] = [];
    void imports.add(choose(["cloud.tif", "image 1"], ["b.tif", "image 2"]));
    // One file is slow to open: it lies in the cloud only.
    const slow = () => world.pending().find(({what, kind}) => kind === "file" && what.startsWith("cloud.tif"));
    await until(world, () => !!slow());const late = slow()!;
    void imports.cancel();expect(line()).toBe("");imports.subscribe(() => seen.push(underWay(window.state())));
    world.unreadable.add("cloud.tif");late.go();await world.rest();
    expect(window.state()).toMatchObject({under: null, items: [], error: ""});expect(world.service.imports()).toEqual([]);expect(new Set(seen)).toEqual(new Set([""]));
  });
  it("forgets one that is being read and has no image yet, once the reading has let go of it", async () => {
    const {world, window, imports, line, asked, choose} = await opened();
    void imports.add(choose(...Array.from({length: 9}, (_, at): [string, string] => [`${at}.txt`, "text"])));await until(world, () => line() === "画像を読み取り中：2 / 9");
    void imports.cancel();await world.rest();
    expect(window.state().items).toEqual([]);expect(world.service.imports()).toEqual([]);expect(asked("DELETE")).toHaveLength(2);
  });
  it("forgets one whose announcement was not answered yet", async () => {
    const {world, window, imports, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"]));await until(world, () => world.pending().some(({what, kind}) => kind === "answer" && what.startsWith("POST")));
    void imports.cancel();await world.rest();
    expect(window.state().items).toEqual([]);expect(world.service.imports()).toEqual([]);
  });
  it("ends the reading, keeps its images, and lets the researcher go on", async () => {
    const {world, window, imports, item, line, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"], ["b.tif", "image 2"], ["c.tif", "image 3"]));await until(world, () => paths(window).length === 1);
    void imports.cancel();await world.rest();
    expect(line()).toBe("");expect(world.service.busy()).toBe(false);expect(item()).toMatchObject({stage: "stopped", error: "", view: {state: "cancelled"}});
    const there = paths(window).length;expect(there).toBeLessThan(3);
    void imports.resume(item().key);await world.rest();
    expect(paths(window)).toEqual(["a.tif", "b.tif", "c.tif"]);expect(item().stage).toBe("done");
  });
  it("leaves one alone that came to its end before the word arrived", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["notes.txt", "text"]));await until(world, () => window.state().under?.phase === "reading");
    while (world.service.work());void imports.cancel();await world.rest();
    expect(item()).toMatchObject({stage: "done", view: {state: "done"}});expect(whys(window)).toEqual([["not_an_image", "notes.txt"]]);
  });
  it.each([false, true])("comes to its end before files are read that were added meanwhile (without a connection at first: %s)", async lost => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"], ["b.tif", "image 2"]));await until(world, () => paths(window).length === 1);
    world.offline = lost;void imports.cancel();if (lost) await until(world, () => world.timers().length > 0 && !world.pending().length);
    void imports.complete(item().key, choose(["c.tif", "image 3"]));await world.settle();
    if (lost) {world.offline = false;void imports.reconnected();}
    await world.rest();expect(item()).toMatchObject({stage: "done", error: ""});expect(paths(window)).toEqual(["a.tif", "b.tif", "c.tif"]);
  });
  it.each([["is announced", "POST /imports"], ["is sent", "PUT /imports/i1/files/0?offset=4"]])("keeps an import that got other files meanwhile, though it had no image yet (while it %s)", async (_, at) => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"]));await until(world, () => world.pending().some(({what}) => what === at));
    void imports.cancel();void imports.complete(item().key, choose(["b.tif", "image 2"]));await world.rest();
    expect(window.state().items).toMatchObject([{stage: "done", error: ""}]);expect(paths(window)).toEqual(["a.tif", "b.tif"]);expect(world.service.imports()).toHaveLength(1);
  });
  it("holds: what was under way does not go on by itself when the window is looked at again", async () => {
    const {world, imports, item, asked, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"], ["b.tif", "broken"]));await world.rest();
    void imports.resume(item().key);await until(world, () => world.pending().some(({what}) => what.endsWith("/start")));
    void imports.cancel();await world.rest();const before = asked("POST").length;
    void imports.refresh();await world.rest();expect(asked("POST")).toHaveLength(before);
  });
  it("does not look like reading again when the list is looked at meanwhile", async () => {
    const {world, window, imports, item, choose, line} = await opened(), stages: string[] = [];
    void imports.add(choose(["a.tif", "image 1"], ["b.tif", "image 2"], ["c.tif", "image 3"]));await until(world, () => paths(window).length === 1 && line().startsWith("画像を読み取り中"));
    void imports.cancel();await world.settle();expect(item().stage).toBe("stopping");
    imports.subscribe(() => stages.push(item().stage));void imports.refresh();await world.rest();
    expect(new Set(stages)).toEqual(new Set(["stopping", "stopped"]));
  });
  it("leaves files behind that go on with those that are added later", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"]));await world.rest();
    void imports.complete(item().key, choose(["b.tif", "image 2"], ["c.tif", "image 3"]));await until(world, () => world.pending().some(({kind}) => kind === "file"));
    void imports.cancel();await world.rest();expect(item()).toMatchObject({stage: "stopped", holds: true, missing: ["b.tif", "c.tif"]});
    void imports.complete(item().key, choose(["d.tif", "image 4"]));await world.rest();
    expect(item()).toMatchObject({stage: "done", holds: false});expect(paths(window)).toEqual(["a.tif", "b.tif", "c.tif", "d.tif"]);
  });
  it("tells the service once it answers again", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(...Array.from({length: 20}, (_, at): [string, string] => [`${at}.tif`, `image ${at}`])));await until(world, () => paths(window).length === 1);
    world.offline = true;void imports.cancel();await until(world, () => !world.pending().length && !world.timers().length);
    expect(item()).toMatchObject({stage: "stopping", error: UNREACHABLE_CODE});
    world.offline = false;void imports.reconnected();await world.rest();
    expect(item()).toMatchObject({stage: "stopped", error: "", view: {state: "cancelled"}});expect(world.service.busy()).toBe(false);
  });
});

describe("another way of reading", () => {
  const plane = {heights: {mode: "plane" as const, first: 1, last: null}};
  async function stacks() {
    const own = await opened();
    void own.imports.add(own.choose(["a.tif", "stack 1"], ["b.tif", "stack 2"], ["label.jpg", "label"]));await own.world.rest();
    return own;
  }
  it("is followed to its end, and the new images take the places of the old", async () => {
    const {world, window, imports} = await stacks();
    void imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await world.rest();
    expect(window.state().views[0].fields.map(({field_id, replaces}) => [field_id, replaces])).toEqual([["field-3", ["field-1"]], ["field-4", ["field-2"]]]);
    expect([...window.seen]).toEqual(["field-3", "field-4"]);expect(window.state().arrived).toEqual(["field-1", "field-2", "field-3", "field-4"]);
  });
  it("is taken back when it is stopped: nothing read later follows it", async () => {
    const {world, window, imports, item, line, choose} = await stacks();
    void imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await until(world, () => line().startsWith("画像を読み取り中"));
    void imports.cancel();await world.rest();
    expect(item()).toMatchObject({stage: "done", error: ""});expect(world.service.readings().size).toBe(0);
    void imports.use(item().key, [item().view!.aside[0].id]);await world.rest();void imports.add(choose(["c.tif", "stack 3"]));await world.rest();
    // The images are the same ones as before, and the new one is read as they are.
    expect(window.state().views.flatMap(({fields}) => fields.map(({field_id}) => field_id))).toEqual(["field-1", "field-2", "field-3", "field-4"]);
    expect(world.service.fields().map(({way}) => JSON.parse(way)[1])).toEqual([null, null, null, null]);
  });
  it("is taken back to the one that was chosen before, also where some images were read already", async () => {
    const {world, window, imports, choose} = await stacks(), other = {heights: {mode: "plane" as const, first: 0, last: null}};
    void imports.add(choose(["c.tif", "stack 3"]));await world.rest();
    void imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await world.rest();
    const [first] = window.state().views[0].fields.map(({field_id}) => field_id);
    // The images of the first import are there in the new way, those of the second are not.
    void imports.read({field_id: first, scope: "form", reading: other}, plane);await until(world, () => window.state().views[0].fields[0].field_id !== first);
    void imports.cancel();await world.rest();
    expect(world.service.readings()).toEqual(new Map([["stack", plane]]));
    expect(world.service.fields().map(({way}) => JSON.parse(way)[1])).toEqual([plane, plane, plane]);expect(window.state().items.map(({stage}) => stage)).toEqual(["done", "done"]);
  });
  it("stays when it was read before the word to stop arrived", async () => {
    const {world, window, imports, line} = await stacks();
    void imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await until(world, () => line().startsWith("画像を読み取り中"));
    while (world.service.work());void imports.cancel();await world.rest();
    expect(world.service.readings()).toEqual(new Map([["stack", plane]]));expect(window.state().views[0].fields.map(({field_id}) => field_id)).toEqual(["field-3", "field-4"]);
  });
  it("of a picture that was set aside is taken back as well", async () => {
    const {world, window, imports, item} = await stacks();
    void imports.use(item().key, [item().view!.aside[0].id]);await until(world, () => window.state().under !== null);
    void imports.cancel();await world.rest();
    expect(item()).toMatchObject({stage: "done", view: {aside: [{used: false}]}});expect(world.service.imports()[0].use).toEqual([]);expect(paths(window)).toEqual(["a.tif", "b.tif"]);
  });
  it("that is asked for while another one is being stopped is read, and not stopped with it", async () => {
    const {world, window, imports, line} = await stacks(), other = {heights: {mode: "plane" as const, first: 0, last: null}};
    void imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await until(world, () => line().startsWith("画像を読み取り中"));
    void imports.cancel();void imports.read({field_id: "field-1", scope: "form", reading: other}, null);await world.rest();
    expect(world.service.readings()).toEqual(new Map([["stack", other]]));expect(window.state().items.map(({stage}) => stage)).toEqual(["done"]);
    expect(world.service.fields().map(({way}) => JSON.parse(way)[1])).toEqual([other, other]);
  });
  it("is not asked for any more when it waited for another one that was stopped", async () => {
    const {world, window, imports, item, line, asked} = await stacks(), id = item().view!.aside[0].id;
    void imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await until(world, () => line().startsWith("画像を読み取り中"));
    void imports.use(item().key, [id]);void imports.cancel();await world.rest();
    expect(asked("PUT /imports/i1/arrangement")).toEqual([]);expect(item()).toMatchObject({stage: "done", view: {aside: [{used: false}]}});expect(paths(window)).toEqual(["a.tif", "b.tif"]);
  });
  it("once more that is stopped deletes nothing: the import had come to its end", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["label.jpg", "label"], ["notes.txt", "text"]));await world.rest();
    void imports.resume(item().key);await until(world, () => world.service.busy());void imports.cancel();await world.rest();
    expect(world.service.imports()).toHaveLength(1);expect(item()).toMatchObject({stage: "stopped", error: ""});
    void imports.resume(item().key);await world.rest();expect(item()).toMatchObject({stage: "done", view: {aside: [{path: "label.jpg"}]}});expect(whys(window)).toEqual([["not_an_image", "notes.txt"]]);
  });
  it("that the service refuses changes nothing, and is told to the one who asked", async () => {
    const {world, imports, item} = await stacks(), told = vi.fn();
    void imports.read({field_id: "gone", scope: "form", reading: plane}, null).catch(({code}) => told(code));await world.rest();
    expect(told).toHaveBeenCalledWith("field_not_found");expect(item().stage).toBe("done");
  });
});

describe("another window", () => {
  it("shows what this one sends as under way, brings its images, and leaves them to it", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1"], ["b.tif", "image 2"]));await until(world, () => first.asked("PUT").length === 2);
    const other = world.window();void other.imports.open("w");await until(world, () => other.state().items[0]?.stage === "elsewhere");
    expect(other.state()).toMatchObject({under: null, elsewhere: {phase: "sending", of: 2}, error: ""});
    await world.rest();
    expect(other.state()).toMatchObject({elsewhere: null, arrived: [], items: [{stage: "done", theirs: true}]});expect([...other.seen]).toEqual(["field-1", "field-2"]);
    expect(first.window.state().arrived).toEqual(["field-1", "field-2"]);
  });
  it("offers to go on once the one that sent it is closed", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", `image ${"1".repeat(400)}`]));await until(world, () => first.asked("PUT").length === 1);
    const other = world.window();void other.imports.open("w");await until(world, () => other.state().items[0]?.stage === "elsewhere");
    world.close(first.window);const closed = world.time();await world.rest();
    expect(other.state().items[0]).toMatchObject({stage: "waiting", theirs: false});expect(world.time() - closed).toBeLessThan(10_000);
  });
  it("on another computer is known by what arrives", async () => {
    const world = createWorld(), {service} = world;
    service.answer("POST", "/imports", {client_import_id: "other", files: [{path: "a.tif", bytes: 8, modified: 1}], plan: null});
    const window = world.window();void window.imports.open("w");
    const bytes = new TextEncoder().encode("image 12");
    await until(world, () => window.state().items[0]?.stage === "unclear" && world.timers().length > 0);
    service.answer("PUT", "/imports/i1/files/0?offset=0", bytes.slice(0, 4));await until(world, () => window.state().items[0].stage === "elsewhere");
    // It is not given up while it is sent, however long the next piece takes.
    service.answer("PUT", "/imports/i1/files/0?offset=4", bytes.slice(4));service.answer("POST", "/imports/i1/start");await world.rest();
    expect(window.state().items[0].stage).toBe("done");expect(paths(window)).toEqual(["a.tif"]);
  });
  itAtTheApi("is not what this page sent before it was loaded again, though it arrives only now: the files can be chosen at once", async () => {
    const world = createWorld(), first = await opened(world), stages = new Set<string>();
    void first.imports.add(first.choose(["a.tif", "image 123456"]));await until(world, () => first.asked("PUT").length === 1);
    const window = world.reload(first.window);window.imports.subscribe(() => {for (const {stage} of window.state().items) stages.add(stage);});
    void window.imports.open("w");await until(world, () => window.state().items[0]?.stage === "unclear" && world.timers().length > 0);
    const since = world.time();world.service.answer("PUT", "/imports/i1/files/0?offset=4", new TextEncoder().encode("e 12"));
    await until(world, () => window.state().items[0].stage === "waiting");
    expect(stages).toEqual(new Set(["unclear", "waiting"]));expect(world.time() - since).toBeLessThanOrEqual(6000);
    void window.imports.add([world.file("a.tif", "image 123456")]);await world.rest();
    expect(paths(window)).toEqual(["a.tif"]);expect(world.service.imports()).toHaveLength(1);
  });
  itAtTheApi("is known by what arrives also where this page had sent the import before it was loaded again", async () => {
    const world = createWorld(), first = await opened(world), content = new TextEncoder().encode("image 1234567890");
    void first.imports.add(first.choose(["a.tif", "image 1234567890"]));await until(world, () => first.asked("PUT").length === 1);
    const window = world.reload(first.window), looks = () => world.log.filter(line => line.startsWith(`${window.number}: answer GET /imports/i1/files`)).length;
    void window.imports.open("w");
    for (const at of [4, 8]) {await until(world, () => looks() === at / 4);world.service.answer("PUT", `/imports/i1/files/0?offset=${at}`, content.slice(at, at + 4));}
    await until(world, () => window.state().items[0].stage === "elsewhere");
  });
  it("may have gone on with an import that this one gives up: then nothing is deleted", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1"]));await until(world, () => first.asked("PUT").length === 1);world.close(first.window);
    const one = await opened(world), two = await opened(world);
    void two.imports.add(two.choose(["a.tif", "image 1"]));await until(world, () => two.window.state().items[0].stage === "sending" && two.asked("PUT").length === 1);
    void one.imports.forget(one.item().key);await world.rest();
    expect(world.service.imports()).toHaveLength(1);expect(world.log.some(line => line.includes("DELETE"))).toBe(false);expect(one.item().stage).toBe("done");expect(paths(one.window)).toEqual(["a.tif"]);
  });
  it("has done something meanwhile: it is shown when this one is looked at again", async () => {
    const world = createWorld(), one = await opened(world), two = await opened(world);
    void two.imports.add(two.choose(["a.tif", "image 1"]));await world.rest();
    expect(one.window.state().items).toEqual([]);
    void one.imports.refresh();await world.rest();
    expect(one.window.state()).toMatchObject({arrived: [], items: [{stage: "done"}]});expect([...one.window.seen]).toEqual(["field-1"]);
    void two.imports.add(two.choose(["notes.txt", "text"]));await world.rest();void two.imports.forget(two.item(1).key);await world.rest();
    void one.imports.refresh();await world.rest();expect(one.window.state().items).toHaveLength(1);
  });
});

describe("another workspace", () => {
  it("does not end what is being sent, and hears nothing of it", async () => {
    let now = "w";
    const world = createWorld(), window = world.window(() => now), {imports} = window, told = vi.fn();
    void imports.open("w");await world.rest();
    void imports.add([world.file("a.tif", "image 1")]);await until(world, () => window.state().under !== null && world.pending().some(({what}) => what.includes("/files/0")));
    now = "v";void imports.open("v");imports.subscribe(() => told(window.state().items.length, underWay(window.state()), window.state().arrived.length));
    // Only that it goes on is said there.
    expect(window.state().apart).toMatchObject({phase: "sending", done: 0, of: 1});
    await world.rest();
    expect(new Set(told.mock.calls.map(call => call.join()))).toEqual(new Set(["0,,0"]));expect(world.service.fields()).toHaveLength(1);expect(window.state().apart).toBeNull();
    now = "w";void imports.open("w");await world.rest();
    expect(window.state()).toMatchObject({items: [{stage: "done", view: {fields: [{path: "a.tif"}]}}]});
  });
  it("is left and opened again: what is still being sent is seen there as before", async () => {
    let now = "w";
    const world = createWorld(), window = world.window(() => now), {imports} = window;
    void imports.open("w");await world.rest();void imports.add([world.file("a.tif", `image ${"x".repeat(200)}`)]);await until(world, () => world.service.imports()[0]?.files[0].content.length > 8);
    now = "v";void imports.open("v");await until(world, () => world.service.imports()[0].files[0].content.length > 40);
    now = "w";void imports.open("w");await until(world, () => world.service.imports()[0].files[0].content.length > 100);
    expect(window.state()).toMatchObject({items: [{stage: "sending"}], elsewhere: null, under: {phase: "sending", of: 1}});
    await world.rest();expect(window.state().items).toMatchObject([{stage: "done"}]);
  });
  it("that was left answers too late: nothing of the open one is lost by it", async () => {
    let now = "v";
    const world = createWorld(), window = world.window(() => now), {imports} = window;
    void imports.open("v");await world.rest();void imports.add([world.file("a.tif", "image 1")]);await world.rest();
    now = "w";void imports.open("w");await world.settle();const [late] = world.pending();expect(late.what).toContain("/imports");
    // The first one is opened again before the other has answered.
    now = "v";void imports.open("v");await world.settle();for (const one of world.pending().filter(own => own !== late)) await world.happen(one);
    for (const one of world.pending().filter(own => own !== late)) await world.happen(one);
    expect(window.state().items).toHaveLength(1);await world.happen(late);await world.rest();
    expect(window.state().items).toMatchObject([{stage: "done", view: {fields: [{path: "a.tif"}]}}]);
  });
  it("that cannot be read says so, and is read when it is opened again", async () => {
    const world = createWorld(), window = world.window();
    world.offline = true;void window.imports.open("w");await world.rest();
    expect(window.state()).toMatchObject({error: UNREACHABLE_CODE, items: []});
    world.offline = false;void window.imports.reconnected();await world.rest();expect(window.state().error).toBe("");
  });
  it("is made for the first images, which are shown in it at once", async () => {
    const world = createWorld(), window = world.window();
    void window.imports.open(null);void window.imports.add([world.file("a.tif", "image 1")]);
    expect(underWay(window.state())).toBe("ファイルを取り込み中：0 / 1");
    await world.settle();void window.imports.open("w");await world.rest();
    expect(window.state().items).toMatchObject([{stage: "done"}]);expect(paths(window)).toEqual(["a.tif"]);
    window.imports.dispose();expect(window.state().items).toEqual([]);
  });
});

it("names a file no longer that another window has sent, though it was not read", async () => {
  const one = await opened(), {world} = one;
  world.unreadable.add("b.tif");void one.imports.add(one.choose(["a.tif", "image 1"], ["b.tif", "image 2"]));await world.rest();
  expect(one.item().failed).toMatchObject([{path: "b.tif", why: "unreadable", number: 1}]);
  const other = await opened(world);world.unreadable.clear();
  void other.imports.complete(other.item().key, other.choose(["b.tif", "image 2"]));await until(world, () => world.service.imports()[0].files.every(({content, bytes}) => content.length === bytes));
  void other.imports.cancel();await world.rest();
  void one.imports.refresh();await world.rest();
  expect(one.item().failed).toEqual([]);expect(paths(one.window)).toEqual(["a.tif"]);
});

it("names a file no longer that another window has sent and had read, as soon as a change of its own shows it", async () => {
  const one = await opened(), {world} = one;
  world.unreadable.add("b.tif");void one.imports.add(one.choose(["a.tif", "image 1"], ["b.tif", "image 2"], ["x.jpg", "label x"]));await world.rest();
  const other = await opened(world);world.unreadable.clear();
  void other.imports.complete(other.item().key, other.choose(["b.tif", "image 2"]));await world.rest();
  expect(one.item().failed).toMatchObject([{path: "b.tif"}]);
  void one.imports.use(one.item().key, [one.item().view!.aside[0].id]);await world.rest();
  expect(one.item().failed).toEqual([]);expect(paths(one.window).sort()).toEqual(["a.tif", "b.tif", "x.jpg"]);
});

describe("a choice of pictures that lie aside", () => {
  /** Two windows on one import with two such pictures; the second one has not heard yet what the first one does. */
  async function both() {
    const one = await opened(), {world} = one;
    void one.imports.add(one.choose(["a.tif", "image 1"], ["x.jpg", "label x"], ["y.jpg", "label y"]));await world.rest();
    const other = await opened(world), aside = (at: number) => other.item().view!.aside[at].id;
    void one.imports.use(one.item().key, [aside(0)]);await world.rest();
    return {world, one, other, aside, used: () => world.service.view("i1").aside.filter(({used}) => used).map(({path}) => path)};
  }
  it("keeps what another window chose meanwhile", async () => {
    const {world, one, other, aside, used} = await both();
    expect(other.item().view!.aside.some(({used: own}) => own)).toBe(false);
    void other.imports.use(other.item().key, [aside(1)]);await world.rest();
    expect(used()).toEqual(["x.jpg", "y.jpg"]);expect(paths(other.window)).toEqual(["a.tif", "x.jpg", "y.jpg"]);
    void one.imports.use(one.item().key, [aside(0)], false);await world.rest();
    expect(used()).toEqual(["y.jpg"]);
  });
  it("that is stopped takes back only itself", async () => {
    const {world, other, aside, used} = await both();
    void other.imports.use(other.item().key, [aside(0), aside(1)]);await until(world, () => world.service.next() === "read");
    void other.imports.cancel();await world.rest();
    expect(used()).toEqual(["x.jpg"]);expect(other.item().stage).toBe("done");expect(paths(other.window)).toEqual(["a.tif", "x.jpg"]);
  });
  it("is taken back also when the answer to it was lost", async () => {
    const {world, window, imports, item, choose, line} = await opened();
    void imports.add(choose(["a.tif", "image 1"], ["x.jpg", "label x"]));await world.rest();
    void imports.use(item().key, [item().view!.aside[0].id]);await until(world, () => world.pending().some(({kind, what}) => kind === "answer" && what.includes("/arrangement")));
    // It has arrived; the connection ends before the answer comes, and is back at once.
    world.offline = true;await world.happen(world.pending()[0]);world.offline = false;
    await until(world, () => line().startsWith("画像を読み取り中"));expect(paths(window)).toEqual(["a.tif"]);void imports.cancel();await world.rest();
    expect(world.service.view("i1").aside.map(({used}) => used)).toEqual([false]);expect(paths(window)).toEqual(["a.tif"]);
  });
  it("is told of when the windows go on changing it", async () => {
    const {world, other, aside} = await both(), told = vi.fn(), service = world.service.answer;
    // Another window is always faster.
    vi.spyOn(world.service, "answer").mockImplementation((method, path, body) => {if (method === "PUT" && path.endsWith("/arrangement")) world.service.imports()[0].version++;return service(method, path, body);});
    other.imports.use(other.item().key, [aside(1)]).catch(({code}) => told(code));await world.rest();
    expect(told).toHaveBeenCalledWith("import_arrangement_changed");expect(other.item().stage).toBe("done");
  });
});

describe("a file that is taken out", () => {
  it("is forgotten by the service, and the images stay as they are", async () => {
    const {world, window, imports, item, choose, asked} = await opened();
    void imports.add(choose(["a.tif", "image 1"], ["patients.txt", "text"], ["b.tif", "image 2"], ["c.tif", "broken"]));await world.rest();
    const before = world.service.fields().map(({id}) => id), row = item().view!.without_picture.find(({why}) => why === "not_an_image")!;
    expect([row.files, row.numbers]).toEqual([["patients.txt"], [1]]);
    void imports.takeOut(item().key, row.numbers);await world.rest();
    expect(whys(window)).toEqual([["damaged", "c.tif"]]);expect(world.service.fields().map(({id}) => id)).toEqual(before);expect(world.service.imports()[0].files[1].content).toHaveLength(0);
    expect(item()).toMatchObject({stage: "done", view: {progress: {files: 3}}});expect(asked("DELETE")).toEqual(["DELETE /imports/i1/files/1"]);
    // Numbers have a gap now: what is given to the import is new all the same.
    void imports.complete(item().key, choose(["d_c1.tif", "image 3"], ["d_c2.tif", "image 4"]));await world.rest();
    expect(paths(window)).toEqual(["a.tif", "b.tif", "d_c1.tif"]);expect(world.service.fields()[2].files).toEqual([4, 5]);
  });
  it("leaves a gap in the numbers: one behind it that is chosen again is still the same image", async () => {
    const {world, window, imports, item, choose} = await opened();
    world.faults.set("c.tif", {code: "disk_full", status: 413});
    void imports.add(choose(["a.tif", "image 1"], ["notes.txt", "text"], ["c.tif", "image 3"]));await world.rest();
    void imports.takeOut(item().key, [1]);await world.rest();world.faults.clear();
    void imports.complete(item().key, choose(["c.tif", "image 3"]));await until(world, () => item().stage === "reading");
    expect(window.state().promised).toEqual([["c.tif"]]);
    await world.rest();expect(paths(window)).toEqual(["a.tif", "c.tif"]);expect(item().view!.progress.files).toBe(2);
  });
  it("is missed no more: what has arrived is read", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1"], ["b.tif", "image 2"]));await until(world, () => world.service.imports()[0]?.files.some(({content, bytes}) => content.length === bytes));world.close(first.window);
    const {window, imports, item} = await opened(world), lacking = world.service.imports()[0].files.findIndex(({content, bytes}) => content.length < bytes);
    expect(item().stage).toBe("waiting");
    void imports.takeOut(item().key, [lacking]);await world.rest();
    expect(item().stage).toBe("done");expect(paths(window)).toHaveLength(1);expect(whys(window)).toEqual([]);
  });
  it("and was the last one takes the import with it", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["notes.txt", "text"], ["more.txt", "text"]));await world.rest();
    void imports.takeOut(item().key, [0, 1]);await world.rest();
    expect(window.state().items).toEqual([]);expect(world.service.imports()).toEqual([]);
  });
  it("in another window ends nothing of what this one sends", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(...["a", "b", "c", "d", "e", "f"].map((name, at): [string, string] => [`${name}.tif`, `image ${at}${"x".repeat(20)}`])));
    await until(world, () => world.pending().some(({what}) => what.startsWith("PUT /imports/i1/files/1")));
    world.service.answer("DELETE", "/imports/i1/files/1");await world.rest();
    expect(item()).toMatchObject({stage: "done", failed: [], error: ""});expect(paths(window)).toEqual(["a.tif", "c.tif", "d.tif", "e.tif", "f.tif"]);
  });
  it("in another window is not named any more by the one that could not send it", async () => {
    const one = await opened(), {world} = one;
    world.faults.set("b.tif", {code: "disk_full", status: 413});void one.imports.add(one.choose(["a.tif", "image 1"], ["b.tif", "image 2"]));await world.rest();
    expect(one.item().failed).toMatchObject([{path: "b.tif"}]);
    const other = await opened(world);void other.imports.takeOut(other.item().key, [1]);await world.rest();
    void one.imports.resume(one.item().key);await world.rest();
    expect(one.item()).toMatchObject({stage: "done", failed: [], view: {progress: {files: 1}}});expect(whys(one.window)).toEqual([]);
  });
  it("in another window is no longer among those that an import waits for", async () => {
    const world = createWorld(), first = await opened(world);
    void first.imports.add(first.choose(["a.tif", "image 1"], ["b.tif", "image 2"], ["c.tif", "image 3"]));await until(world, () => first.asked("PUT").length === 1);world.close(first.window);
    const one = await opened(world), other = await opened(world), missing = [...one.item().missing];
    expect(missing.length).toBeGreaterThan(1);
    void other.imports.takeOut(other.item().key, [world.service.imports()[0].files.findIndex(({path}) => path === missing[0])]);await world.rest();
    void one.imports.refresh();await world.rest();
    expect(one.item()).toMatchObject({stage: "waiting", missing: missing.slice(1)});
  });
  it("while it is sent, or waits for its turn, is not missed", async () => {
    const {world, window, imports, item, choose, asked} = await opened();
    void imports.add(choose(...["a", "b", "c", "d", "e", "f"].map((name, at): [string, string] => [`${name}.tif`, `image ${at}${"x".repeat(20)}`])));
    await until(world, () => world.pending().some(({what}) => what.startsWith("PUT /imports/i1/files/1")));
    // The disk is full just when the file that is on its way leaves; the last one has not begun.
    void imports.takeOut(item().key, [1, 5]);await until(world, () => world.service.imports()[0].files.filter(({out}) => out).length === 2);
    world.faults.set("b.tif", {code: "disk_full", status: 413});await world.rest();
    expect(item()).toMatchObject({stage: "done", failed: [], error: ""});expect(paths(window)).toEqual(["a.tif", "c.tif", "d.tif", "e.tif"]);
    // (More files are under way at once on the way to the storage: there the last one had begun.)
    if (sending.by === "api") expect(asked("PUT /imports/i1/files/5")).toEqual([]);
  });
  it("is not, when there is an image of it, or is gone already", async () => {
    const {world, window, imports, item, choose} = await opened(), told = vi.fn();
    void imports.add(choose(["a.tif", "image 1"], ["notes.txt", "text"]));await world.rest();
    imports.takeOut(item().key, [0]).catch(({code}) => told(code));await world.rest();
    expect(told).toHaveBeenCalledWith("import_file_has_fields");expect(paths(window)).toEqual(["a.tif"]);expect(item().stage).toBe("done");
    world.service.answer("DELETE", "/imports/i1/files/1");void imports.takeOut(item().key, [1]);await world.rest();
    expect(whys(window)).toEqual([]);expect(item().stage).toBe("done");
  });
});

describe("a file that gave no image", () => {
  it("is taken anew when another copy of it is chosen in its place", async () => {
    const {world, window, imports, item, choose, asked} = await opened();
    void imports.add(choose(["plate/a.tif", "image 1", 1], ["plate/b.tif", "broken", 1]));await world.rest();
    expect(whys(window)).toEqual([["damaged", "plate/b.tif"]]);const before = asked("PUT").length;
    // Copied once more from the microscope, and chosen alone.
    void imports.complete(item().key, choose(["b.tif", "image 2, whole", 2]));await world.rest();
    expect(whys(window)).toEqual([]);expect(paths(window)).toEqual(["plate/a.tif", "plate/b.tif"]);expect(item().view!.progress.files).toBe(2);
    expect(asked("DELETE")).toEqual(["DELETE /imports/i1/files/1"]);expect(asked("PUT").slice(before).filter(line => line.includes("/files/")).every(line => line.startsWith("PUT /imports/i1/files/2"))).toBe(true);
  });
  it("is taken anew also when the other copy has its name and its length", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1", 1], ["b.tif", "broken 1", 1]));await world.rest();
    expect(whys(window)).toEqual([["damaged", "b.tif"]]);
    void imports.complete(item().key, choose(["b.tif", "image 22", 2]));await world.rest();
    expect(whys(window)).toEqual([]);expect(paths(window)).toEqual(["a.tif", "b.tif"]);
  });
  it("completes its image when another copy of it comes", async () => {
    const {world, window, imports, item, choose} = await opened(), there = () => world.service.fields().map(({name, files}) => [name, files.length]).sort();
    void imports.add(choose(["A01_c1.tif", "broken", 1], ["A01_c2.tif", "image 1", 1], ["A02_c1.tif", "image 2", 1], ["A02_c2.tif", "image 3", 1]));await world.rest();
    expect(there()).toEqual([["A02", 2]]);
    const [kept] = world.service.fields();
    void imports.complete(item().key, choose(["A01_c1.tif", "image 4", 2]));await world.rest();
    expect(there()).toEqual([["A01", 2], ["A02", 2]]);expect(world.service.fields().map(({id}) => id)).toContain(kept.id);expect(whys(window)).toEqual([]);
  });
  it("is not taken for one of another folder that is called the same", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["day1/3.tif", "broken 1", 1], ["day2/3.tif", "broken 2", 1], ["day2/4.tif", "image 1", 1]));await world.rest();
    void imports.complete(item().key, choose(["3.tif", "image 2", 3]));await world.rest();
    expect(whys(window)).toEqual([["damaged", "day1/3.tif", "day2/3.tif"]]);expect(paths(window)).toEqual(["day2/4.tif", "3.tif"]);
    void imports.complete(item().key, choose(["day2/3.tif", "image 3", 3]));await world.rest();
    expect(whys(window)).toEqual([["damaged", "day1/3.tif"]]);
  });
  it("for a reason that may have gone is tried again when the researcher asks for it, and not by the way", async () => {
    const {world, window, imports, item, choose} = await opened();
    void imports.add(choose(["a.tif", "image 1"], ["b.tif", "held"], ["x.jpg", "label x"]));await world.rest();
    expect(whys(window)).toEqual([["held", "b.tif"]]);world.held = false;
    void imports.use(item().key, [item().view!.aside[0].id]);await world.rest();expect(whys(window)).toEqual([["held", "b.tif"]]);
    void imports.resume(item().key);await world.rest();expect(whys(window)).toEqual([]);expect(paths(window)).toEqual(["a.tif", "x.jpg", "b.tif"]);
  });
});

it("gives up on a file whose pieces never arrive, and on nothing else", async () => {
  const own = createWorld(), send = vi.fn(async (path: string, options: RequestInit = {}) => {
    if (options.method === "PUT") return {received: 0};
    return own.service.answer(options.method ?? "GET", path.replace("/v1/workspaces/w", ""), options.body ? JSON.parse(options.body as string) : undefined);
  });
  const imports = createImports({workspace: async () => "w", onFields: () => {}, send: send as never, wait: async () => {own.service.work();}});
  await imports.add([new File(["image 1"], "a.tif")]);
  expect(imports.getSnapshot().items).toMatchObject([{stage: "done", failed: [{path: "a.tif", why: "import_piece_missing"}]}]);
  expect(send.mock.calls.filter(([, options]) => options?.method === "PUT")).toHaveLength(5);
});
