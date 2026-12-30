/** The reading of an import that the Web service holds back, as when the budget of the month is used up. */
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";

async function opened(mode: string) {
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", mode);
  const {createWorld} = await import("./import-world.fixture"), {heldImport, underWay} = await import("./imports"), world = createWorld(), window = world.window();
  void window.imports.open("w");await world.rest();
  const until = async (now: () => boolean) => {for (let turn = 0; !now(); turn++) {expect(turn).toBeLessThan(500);await world.next();}};
  return {world, window, until, line: () => underWay(window.state()), whole: () => heldImport(window.state().under, {whole: true})};
}
describe("an import whose reading is held back", () => {
  beforeEach(() => {vi.useFakeTimers({toFake: ["Date"], now: new Date("2026-12-30T03:00:00Z")});});
  afterEach(() => {vi.useRealTimers();vi.unstubAllEnvs();vi.resetModules();});
  it("says so in the words of every other job, and until when; it is asked for seldom, and read once that is over", async () => {
    const {world, window, until, line, whole} = await opened("cloud");
    world.service.hold("budget");void window.imports.add([world.file("a.tif", "image 1"), world.file("b.tif", "image 2")]);
    await until(() => !!window.state().under?.waiting);
    expect(line()).toBe("待機中：今月の計算枠 · 画像の読み取り：0 / 2");
    expect(whole()).toBe("待機中：今月の計算枠（全利用者の合計）を使い切りました。枠が戻ると、自動で始まります（遅くとも 1月1日）。画像の読み取り：0 / 2");
    const asked = () => world.log.filter(entry => entry.includes("request GET")).length, before = asked(), since = world.time();
    while (world.time() < since + 60_000) await world.next();
    expect(asked() - before).toBeLessThanOrEqual(13);
    world.service.hold(null);await world.rest();
    expect(line()).toBe("");expect(whole()).toBe("");expect(window.state().views[0].fields).toHaveLength(2);
  });
  it("can be stopped meanwhile, and another window says the same", async () => {
    const {world, window, until} = await opened("cloud"), {heldImport} = await import("./imports");
    world.service.hold("workers");void window.imports.add([world.file("a.tif", "image 1")]);await until(() => !!window.state().under?.waiting);
    const other = world.window();void other.imports.open("w");await until(() => !!other.state().elsewhere?.waiting);
    expect(heldImport(other.state().elsewhere, {what: "ほかの画面の画像の読み取り"})).toBe("待機中：解析の計算機に接続できません · ほかの画面の画像の読み取り：0 / 1");
    void window.imports.cancel();await until(() => !window.state().items.length);
    expect(world.service.imports()).toEqual([]);
  });
  const plane = {heights: {mode: "plane" as const, first: 1, last: null}}, asked = (world: {log: string[]}, of: string) => world.log.filter(line => line.includes(`request ${of}`));
  /** An import that is read, and one that is held back. */
  async function besideHeld(why: "budget" | null = "budget") {
    const own = await opened("cloud"), {world, window} = own;
    void window.imports.add([world.file("a.tif", "stack 1"), world.file("label.jpg", "label")]);await world.rest();
    world.service.hold(why);void window.imports.add([world.file("b.tif", "stack 2")]);
    if (why) await own.until(() => !!window.state().under?.waiting);
    return {...own, aside: window.state().items[0].view!.aside[0]?.id};
  }
  it("holds up no change of the images that are there: the service hears of it at once, and it waits in the same line", async () => {
    const {world, window, until, line, whole, aside} = await besideHeld();
    void window.imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await until(() => asked(world, "PUT").some(entry => entry.includes("/reading")));
    void window.imports.use(window.state().items[0].key, [aside]);await until(() => asked(world, "PUT").some(entry => entry.includes("/arrangement")));
    await until(() => window.state().items.every(({stage, view}) => stage === "reading" && view!.waiting === "budget"));
    // Only what is still to be read is counted.
    expect(line()).toBe("待機中：今月の計算枠 · 画像の読み取り：0 / 1");expect(whole()).toContain("。画像の読み取り：0 / 1");
    world.service.hold(null);await world.rest();
    expect(window.state().views.map(({fields}) => fields.length)).toEqual([2, 1]);expect(world.service.readings()).toEqual(new Map([["stack", plane]]));expect(line()).toBe("");
  });
  it("holds up no change either that waited for its end already when it was held back", async () => {
    const {world, window, until} = await besideHeld(null);
    await until(() => window.state().items[1]?.stage === "reading");world.service.hold(null);
    const changed = window.imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await world.settle();
    expect(asked(world, "PUT").filter(entry => entry.includes("/reading"))).toEqual([]);
    world.service.hold("budget");await until(() => asked(world, "PUT").some(entry => entry.includes("/reading")));
    // And whoever asked for it is not kept waiting.
    let over = false;void changed.then(() => {over = true;});await until(() => over);
    expect(window.state().items.map(({view}) => view!.waiting)).toEqual(["budget", "budget"]);
  });
  it.each(["read", "use"] as const)("is over with one press where only a change waits (%s), and nothing is read for it later", async kind => {
    const {world, window, until, line, whole} = await opened("cloud");
    void window.imports.add([world.file("a.tif", "stack 1"), world.file("label.jpg", "label")]);await world.rest();
    const [item] = window.state().items, fields = item.view!.fields.map(({field_id}) => field_id);
    world.service.hold("budget");
    void (kind === "read" ? window.imports.read({field_id: "field-1", scope: "form", reading: plane}, null) : window.imports.use(item.key, [item.view!.aside[0].id]));
    await until(() => !!window.state().under?.waiting);
    expect(line()).toBe("待機中：今月の計算枠 · 画像の読み取り");expect(whole()).toMatch(/（遅くとも 1月1日）。画像の読み取り$/);
    let over = false;void window.imports.cancel().then(() => {over = true;});await until(() => over);
    expect(line()).toBe("");expect(window.state().items[0]).toMatchObject({stage: "done", error: ""});
    expect(world.service.readings().size).toBe(0);expect(window.state().items[0].view!.aside[0].used).toBe(false);expect(world.service.busy()).toBe(false);
    world.service.hold(null);await world.rest();
    expect(window.state().views[0].fields.map(({field_id}) => field_id)).toEqual(fields);
    // Nor does a page that is opened later take it for one that broke off.
    const later = world.window();void later.imports.open("w");await world.rest();
    expect(later.state().items.map(({stage}) => stage)).toEqual(["done"]);
    // Another change is read as ever.
    void window.imports.read({field_id: "field-1", scope: "form", reading: plane}, null);await world.rest();
    expect(window.state().views[0].fields.map(({replaces}) => replaces)).toEqual([[fields[0]]]);
  });
  it("is over with one press where several changes wait: they are taken back one after the other", async () => {
    const {world, window, until, line} = await opened("cloud"), other = {heights: {mode: "plane" as const, first: 0, last: null}};
    void window.imports.add([world.file("a.tif", "stack 1"), world.file("label.jpg", "label")]);await world.rest();
    world.service.hold("budget");const [item] = window.state().items;
    for (const [at, ask] of [() => window.imports.read({field_id: "field-1", scope: "form", reading: plane}, null), () => window.imports.use(item.key, [item.view!.aside[0].id]),
      () => window.imports.read({field_id: "field-1", scope: "form", reading: other}, plane)].entries()) {
      void ask();await until(() => asked(world, "PUT").filter(entry => /arrangement|reading/.test(entry)).length > at && !!window.state().under?.waiting);await world.next();await world.next();
    }
    let over = false;void window.imports.cancel().then(() => {over = true;});await until(() => over);
    expect(line()).toBe("");expect(window.state().items).toMatchObject([{stage: "done", view: {aside: [{used: false}], fields: [{field_id: "field-1"}]}}]);
    expect(world.service.readings().size).toBe(0);expect(world.service.busy()).toBe(false);
  });
  it("says the same after the page was loaded again, and is read and shown there", async () => {
    const {world, window, until} = await opened("cloud"), {heldImport} = await import("./imports");
    world.service.hold("budget");void window.imports.add([world.file("a.tif", "image 1"), world.file("b.tif", "image 2")]);await until(() => !!window.state().under?.waiting);
    const again = world.reload(window), stages = new Set<string>();again.imports.subscribe(() => {for (const {stage} of again.state().items) stages.add(stage);});
    void again.imports.open("w");await until(() => !!again.state().under?.waiting);
    expect(heldImport(again.state().under, {whole: true})).toBe("待機中：今月の計算枠（全利用者の合計）を使い切りました。枠が戻ると、自動で始まります（遅くとも 1月1日）。画像の読み取り：0 / 2");
    world.service.hold(null);await world.rest();
    expect(again.state().views[0].fields).toHaveLength(2);expect([...stages].filter(stage => stage === "elsewhere" || stage === "waiting")).toEqual([]);
  });
  it("is none that runs already: that one goes on to its end", async () => {
    const {world, window, until, line} = await opened("cloud");
    void window.imports.add([world.file("a.tif", "image 1"), world.file("b.tif", "image 2")]);await until(() => window.state().under?.phase === "reading" && world.service.next() === "read");
    world.service.hold("budget");await world.rest();
    expect(line()).toBe("");expect(window.state().views[0].fields).toHaveLength(2);
  });
  it("is said to be read while another one of the workspace is", async () => {
    const {heldImport} = (await opened("cloud"), await import("./imports"));
    expect(heldImport({phase: "reading", done: 1, of: 2, now: null})).toBe("");
  });
  it("is none on a PC", async () => {
    const {world, window, line, whole} = await opened("");
    void window.imports.add([world.file("a.tif", "image 1")]);while (window.state().under?.phase !== "reading") await world.next();
    expect(line()).toBe("画像を読み取り中：0 / 1");expect(whole()).toBe("");
  });
});
