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
