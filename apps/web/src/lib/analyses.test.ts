// @vitest-environment jsdom
import {afterEach, beforeEach, expect, it, vi} from "vitest";

const api = vi.hoisted(() => ({request: vi.fn(), fetchBlob: vi.fn()}));
vi.mock("./api", async original => ({...await original<typeof import("./api")>(), ...api}));
const {axisNames, byTime, factsText, listAnalyses, newTitle, placeInTime, readFacts, readFirstCards, readProgress, searched} = await import("./analyses");
beforeEach(() => {vi.spyOn(URL, "createObjectURL").mockImplementation(blob => `blob:${String(blob)}`);});
afterEach(() => {vi.resetAllMocks(); vi.restoreAllMocks(); vi.useRealTimers();});

it("lists the last used analysis first, without the deleted ones; without a time of use the one it was made at counts", async () => {
  const row = (id: string, created: number, updated?: number | null, deleted = false) => ({id, title: id, created, updated, deleted, bytes: 1});
  api.request.mockResolvedValue([row("old", 1, 8), row("gone", 9, 9, true), row("new", 5, null), row("newest", 6)]);
  expect(await listAnalyses()).toEqual([{id: "old", title: "old", used: 8}, {id: "newest", title: "newest", used: 6}, {id: "new", title: "new", used: 5}]);
});

const at = (...day: [number, number, number, number?, number?, number?]) => new Date(...day).getTime() / 1000;
it("puts an analysis under today, this week from Sunday on, or its month, with the time that is missing there", () => {
  const now = new Date(2026, 11, 30, 9), places = (days: number[], when = now) => days.map(day => Object.values(placeInTime(day, when)).join("/")); // A Wednesday.
  expect(places([at(2026, 11, 30, 9, 5), at(2026, 11, 30), at(2026, 11, 29, 23, 59, 59), at(2026, 11, 27), at(2026, 11, 26, 23, 59), at(2026, 0, 3), at(2025, 10, 4)]))
    .toEqual(["今日/9:05", "今日/0:00", "今週/火曜日", "今週/日曜日", "12 月/12 月 26 日", "1 月/1 月 3 日", "2025 年 11 月/11 月 4 日"]);
  // In the first days of a year this week still holds some of the last one.
  const newYear = new Date(2027, 0, 1, 0, 0, 1);
  expect(places([at(2027, 0, 1), at(2026, 11, 31, 23, 59), at(2026, 11, 27), at(2026, 11, 26)], newYear)).toEqual(["今日/0:00", "今週/木曜日", "今週/日曜日", "2026 年 12 月/12 月 26 日"]);
  // A clock that is a little behind that of the service.
  expect(places([at(2027, 0, 1, 0, 1)], newYear)).toEqual(["今日/0:01"]);
  const analyses = [at(2026, 11, 30, 8), at(2026, 11, 30, 7), at(2026, 11, 28), at(2026, 11, 2)].map((used, id) => ({id: String(id), title: "", used}));
  expect(byTime(analyses, now).map(({heading, analyses}) => [heading, analyses.map(({id}) => id).join("")])).toEqual([["今日", "01"], ["今週", "2"], ["12 月", "3"]]);
});

it("finds a name by a part of it, in capitals or not and in full or half width", () => {
  const all = ["阻害剤_EdU", "FigureS1", "ﾌｧｲﾙ"].map(title => ({id: title, title, used: 0})), found = (text: string) => searched(all, text).map(({id}) => id);
  expect([found(" edu "), found("ＦＩＧＵＲＥ"), found("ファイル"), found("x"), found("").length]).toEqual([["阻害剤_EdU"], ["FigureS1"], ["ﾌｧｲﾙ"], [], 3]);
});

const card = (given: object = {}) => ({id: "w", groups: [], runs: 0, animals: false, images: 1, jobs: [], run: null, receiving: false, ...given});
function answers(given: object) {
  api.request.mockImplementation(async () => [card(given)]);
  api.fetchBlob.mockImplementation(async (path: string) => path);
}
const job = (id: string, kind: string, state: string, created: number) => ({id, kind, state, created});

it("shows the newest finished figure, and what the analysis holds before that has come", async () => {
  const held = {groups: ["DMSO", "10 uM"], runs: 1, animals: false, images: 3};
  answers({...held, jobs: [job("a", "statistics", "succeeded", 1), job("b", "figure-render", "succeeded", 2), job("c", "statistics", "failed", 3), job("d", "analysis", "succeeded", 4)]});
  const before = vi.fn(), facts = {...held, running: null, state: "", figure: {url: "blob:/v1/jobs/b/files/figure.svg", id: "b", created: 2}, unread: false};
  expect(await readFacts("w", null, before)).toEqual(facts);
  expect(before.mock.calls).toEqual([[{...facts, figure: null, unread: true}]]);
  // The figure that is on the card already is not fetched again, and stays while a newer one is on its way.
  expect(await readFacts("w", facts.figure, before)).toEqual(facts);
  expect([before.mock.calls.length, api.fetchBlob.mock.calls.length]).toEqual([1, 1]);
  const old = {...facts.figure, id: "a"};
  await readFacts("w", old, before);
  expect(before.mock.lastCall![0].figure).toBe(old);
});

it("asks for the cards of one moment in one request, and in no more than the service takes", async () => {
  api.request.mockImplementation(async (path: string) => new URLSearchParams(path.split("?")[1]).getAll("ids").filter(id => id !== "gone").map(id => card({id, images: Number(id)})));
  const read = await Promise.allSettled([...Array.from({length: 30}, (_, id) => String(id)), "gone"].map(id => readFacts(id)));
  expect(read.slice(0, 30).map(one => one.status === "fulfilled" && one.value.images)).toEqual(Array.from({length: 30}, (_, id) => id));
  expect(read[30]).toMatchObject({status: "rejected", reason: {status: 404}});
  expect(api.request.mock.calls.map(([path]) => path.match(/ids=/g).length)).toEqual([24, 7]);
});

it("takes the first cards from the question that went out with that for the list, each once and soon", async () => {
  vi.useFakeTimers();
  const asked = async (images: number) => {const facts = readFacts("w"); await vi.advanceTimersByTimeAsync(20); expect((await facts).images).toBe(images);};
  api.request.mockImplementation(async (path: string) => [card({images: path.endsWith("newest=15") ? 1 : 2})]);
  readFirstCards();
  await asked(1); await asked(2);
  readFirstCards();
  await vi.advanceTimersByTimeAsync(10_001);
  await asked(2);
  // Without an answer to it the card asks for itself.
  api.request.mockImplementation(async (path: string) => {if (path.endsWith("newest=15")) throw {status: 503}; return [card({images: 3})];});
  readFirstCards();
  await asked(3);
});

it("says of a figure that did not come that it is unread, and of one that there is not, nothing", async () => {
  for (const [failure, unread] of [[{status: 0}, true], [{status: 401}, true], [{status: 429}, true], [{status: 503}, true], [new TypeError("lost"), true], [{status: 404}, false], [{status: 422}, false]] as const) {
    answers({jobs: [job("a", "statistics", "succeeded", 1)]});
    api.fetchBlob.mockRejectedValue(failure);
    expect(await readFacts("w")).toMatchObject({images: 1, figure: null, unread});
  }
});

it("does not ask for a figure that there is not", async () => {
  const drawn = [job("a", "statistics", "succeeded", 1)];
  answers({jobs: drawn, figure: false});
  expect(await readFacts("w")).toMatchObject({figure: null, state: "図：なし", unread: false});expect(api.fetchBlob).not.toHaveBeenCalled();
  // Nobody knows, as with a service of the version before.
  for (const figure of [true, null, undefined]) {answers({jobs: drawn, figure});expect((await readFacts("w")).figure?.id).toBe("a");}
});

it("says how far the stage is that a run is at, in the words of the analysis screen", async () => {
  const step = (field_id: string, target: string, state: string) => ({field_id, target, state}), running = [job("a", "analysis", "running", 1)];
  answers({jobs: running, run: {state: "running", steps: [step("f", "nuclei", "succeeded"), step("g", "nuclei", "running"), step("h", "nuclei", "queued")]}});
  expect((await readFacts("w")).running).toEqual({step: "核を検出中", done: 1, of: 3});
  answers({jobs: running, run: {state: "running", steps: [step("f", "nuclei", "reused"), step("g", "nuclei", "succeeded"), step("f", "nucleoli", "succeeded"), step("g", "nucleoli", "running")]}});
  expect(await readProgress("w")).toEqual({step: "核小体を検出中", done: 1, of: 2});
  answers({jobs: running, run: {state: "queued", steps: [step("f", "nuclei", "pending")]}});
  expect(await readProgress("w")).toEqual({step: "核の検出を開始中", done: 0, of: 1});
  answers({jobs: running, run: {state: "cancelled", steps: []}});
  expect(await readProgress("w")).toBeNull();
  answers({jobs: [job("a", "import", "queued", 1)]});
  expect(await readProgress("w")).toEqual({step: "画像を読み取り中"});
});

it("says why there is no figure, as far as the service knows it", async () => {
  const done = job("a", "analysis", "succeeded", 1), step = (field_id: string, target: string, state: string) => ({field_id, target, state});
  const state = async (given: object) => {answers({images: 3, ...given}); return (await readFacts("w")).state;};
  expect(await state({images: 0})).toBe("画像：なし");
  expect(await state({jobs: [job("i", "import", "succeeded", 1)]})).toBe("核の検出：未実行");
  expect(await state({jobs: [done], run: {state: "adopted", steps: [step("f", "nuclei", "succeeded")]}})).toBe("図：未作成");
  expect(await state({jobs: [done, job("b", "analysis", "failed", 1)], run: {state: "failed", steps: [step("f", "nuclei", "succeeded"), step("g", "nuclei", "failed"), step("g", "nucleoli", "blocked")]}})).toBe("核の検出：失敗 1 / 2 視野");
  expect(await state({jobs: [job("b", "analysis", "failed", 1)], run: {state: "failed", steps: [step("g", "nuclei", "failed")]}})).toBe("核の検出：失敗");
  expect(await state({jobs: [job("b", "analysis", "cancelled", 1)], run: {state: "cancelled", steps: [step("g", "nuclei", "queued")]}})).toBe("核の検出：中止");
  expect(await state({jobs: [done], run: {state: "succeeded", steps: [step("f", "nuclei", "reused")]}})).toBe("核：未採用");
  // A run that has put no job into the queue yet, and one that used what was found before.
  answers({images: 2, run: {state: "queued", steps: [step("f", "nuclei", "pending"), step("g", "nuclei", "pending")]}});
  expect((await readFacts("w")).running).toEqual({step: "核の検出を開始中", done: 0, of: 2});
  expect(await state({run: {state: "adopted", steps: [step("f", "nuclei", "reused")]}})).toBe("図：未作成");
  // A detection that belongs to no run of the settings as they are now.
  expect([await state({jobs: [done]}), await state({jobs: [job("b", "analysis", "failed", 1)]}), await state({jobs: [job("b", "analysis", "cancelled", 1)]})]).toEqual(["図：未作成", "検出：失敗", "検出：中止"]);
  expect(await state({jobs: [done, job("c", "statistics", "failed", 2)]})).toBe("図の作成：失敗");
  // Detected again since.
  expect(await state({jobs: [done, job("c", "statistics", "failed", 0)]})).toBe("図：未作成");
  answers({jobs: [done, job("c", "statistics", "running", 2)]});
  expect(await readFacts("w")).toMatchObject({running: {step: "図を作成中"}, state: ""});
  // Files that are still to come; whether anybody sends them now is not known.
  answers({images: 0, receiving: true});
  expect(await readFacts("w")).toMatchObject({running: {step: "画像の取り込み：途中"}, state: ""});
  // A detection that failed after the figure is said beside it; one before, or that was stopped, is not.
  const half = {state: "failed", steps: [step("f", "nuclei", "succeeded"), step("g", "nuclei", "failed")]}, figure = job("c", "statistics", "succeeded", 2);
  expect(await state({jobs: [figure, job("b", "analysis", "failed", 3)], run: half})).toBe("核の検出：失敗 1 / 2 視野");
  expect(await state({jobs: [figure, job("b", "analysis", "failed", 1)], run: half})).toBe("");
  expect(await state({jobs: [figure, job("b", "analysis", "cancelled", 3)], run: {...half, state: "cancelled"}})).toBe("");
  // Once there was one.
  answers({jobs: [done, job("c", "statistics", "succeeded", 2)]});
  api.fetchBlob.mockRejectedValue({status: 404});
  expect((await readFacts("w")).state).toBe("図：なし");
  api.fetchBlob.mockRejectedValue({status: 503});
  expect(await readFacts("w")).toMatchObject({state: "", unread: true});
});

it("writes what an analysis holds, a single run without its number", () => {
  const groups = (count: number) => Array<string>(count).fill("");
  expect([factsText({groups: groups(4), runs: 3, animals: false, images: 24}), factsText({groups: groups(2), runs: 6, animals: true, images: 12}),
    factsText({groups: groups(10), runs: 1, animals: false, images: 60}), factsText({groups: [], runs: 0, animals: false, images: 1}), factsText({groups: [], runs: 0, animals: false, images: 0})])
    .toEqual(["4 群・実験 3 回・画像 24 枚", "2 群・6 匹・画像 12 枚", "10 群・画像 60 枚", "画像 1 枚", ""]);
});

it("sets the names of the groups under the axis side by side, else slanted and short, and none over another", () => {
  const four = ["Mock 1日", "Infected 1日", "Mock 3日", "Infected 3日"];
  expect(axisNames(four)).toEqual({slanted: false, base: 170, names: [73.5, 148.5, 223.5, 298.5].map((at, index) => ({text: [four[index]], at}))});
  // Words may take two lines.
  const two = axisNames(["Control", "Nup133KO 24h later", "Mock", "Mock 3日"]);
  expect([two.slanted, two.base, two.names.map(({text}) => text)]).toEqual([false, 156, [["Control"], ["Nup133KO", "24h later"], ["Mock"], ["Mock 3日"]]]);
  const long = axisNames(["Control", "パクリタキセル処理のあと洗浄して固定"]);
  expect([long.slanted, long.names.map(({text}) => text)]).toEqual([true, [["Control"], ["パクリタキセ…"]]]);
  for (const count of [10, 24, 96]) {
    const {names} = axisNames(Array.from({length: count}, (_, index) => `Compound ${index}`));
    for (let index = 1; index < names.length; index++) expect(names[index].at - names[index - 1].at).toBeGreaterThan(16);
  }
  expect(axisNames([])).toEqual({slanted: false, base: 170, names: []});
});

it("names a new analysis after the one folder of its images, else after the day", () => {
  const now = new Date(2026, 0, 5), file = (path: string) => Object.defineProperty(new File([], path.split("/").at(-1)!), "webkitRelativePath", {value: path});
  expect(newTitle([file("EdU_inhibitor/a/1.tif"), file("EdU_inhibitor/2.tif")], now)).toBe("EdU_inhibitor");
  for (const files of [["1.tif"], ["A/1.tif", "B/1.tif"], ["A/1.tif", "2.tif"], [" /1.tif"]]) expect(newTitle(files.map(file), now)).toBe("2026-01-05 の解析");
  expect([...newTitle([file(`${"𠮷".repeat(120)}/1.tif`)], now)].length).toBe(100);
});
