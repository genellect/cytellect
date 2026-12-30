// @vitest-environment jsdom
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {closeForAll, noteTime, openFor} from "./web-session";

const api = vi.hoisted(() => ({request: vi.fn(), fetchBlob: vi.fn()}));
vi.mock("./api", async original => ({...await original<typeof import("./api")>(), ...api}));
const {axisNames, byTime, factsText, isNew, listAnalyses, lookAt, newTitle, placeInTime, readFacts, readProgress, searched} = await import("./analyses");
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

function answers({jobs = [], images = 1, spec = null, run = null}: {jobs?: object[]; images?: number; spec?: object | null; run?: object | null}) {
  const given: Record<string, unknown> = {"region-fields": Array(images).fill({}), jobs, "analysis-spec": {version: 1, spec}, "runs/current": run};
  api.request.mockImplementation(async (path: string) => given[path.replace("/v1/workspaces/w/", "")]);
  api.fetchBlob.mockImplementation(async (path: string) => path);
}
const job = (id: string, kind: string, state: string, created: number) => ({id, kind, state, created});

it("shows the newest finished figure, and names the groups that hold images in the order of the design", async () => {
  answers({images: 3, jobs: [job("a", "statistics", "succeeded", 1), job("b", "figure-render", "succeeded", 2), job("c", "statistics", "failed", 3), job("d", "analysis", "succeeded", 4)],
    spec: {experiment: {groups: [{id: "1", label: "DMSO"}, {id: "2", label: "none"}, {id: "3", label: "10 uM"}], fields: {f: {group_id: "3", run_id: "r"}, g: {group_id: "1", run_id: "r"}}}}});
  expect(await readFacts("w")).toEqual({groups: ["DMSO", "10 uM"], runs: 1, animals: false, images: 3, running: null, figure: {url: "blob:/v1/jobs/b/files/figure.svg", drawn: 2}, unread: false});
  // Nothing runs, so nothing is asked about a run.
  expect(api.request).toHaveBeenCalledTimes(3);
});

it("counts the groups that were named in 「統計」 too, in the order that was chosen there", async () => {
  const of = (condition: string | null, experimental_unit: string | null) => ({condition, experimental_unit});
  const field_metadata = {a: of("10 uM", "0512 · 10 uM"), b: of("10 uM", "0519 · 10 uM"), c: of("1 uM", "0512 · 1 uM"), d: of("DMSO", "0512 · DMSO"), e: of("DMSO", "0512 · DMSO"), f: of(null, null)};
  answers({spec: {experiment: null, statistics: {conditions: ["DMSO", "1 uM"], field_metadata}}});
  expect(await readFacts("w")).toMatchObject({groups: ["DMSO", "1 uM", "10 uM"], runs: 2});
  // Experiment design 2.0.0: animals, and an image of which nothing is known.
  const place = (group_id: string | null, unit_id: string | null) => ({group_id, level_id: null, unit_id});
  answers({spec: {experiment: {version: "2.0.0", unit: "animal", groups: [{id: "r", label: "右"}, {id: "l", label: "左"}], fields: {a: place("r", "1"), b: place("l", "1"), c: place("l", "2"), d: place(null, null)}}}});
  expect(await readFacts("w")).toMatchObject({groups: ["右", "左"], runs: 2, animals: true});
  answers({spec: {experiment: null, statistics: null}});
  expect(await readFacts("w")).toMatchObject({groups: [], runs: 0});
});

it("says of a figure that did not come that it is unread, and of one that there is not, nothing", async () => {
  for (const [failure, unread] of [[{status: 0}, true], [{status: 401}, true], [{status: 429}, true], [{status: 503}, true], [new TypeError("lost"), true], [{status: 404}, false], [{status: 422}, false]] as const) {
    answers({jobs: [job("a", "statistics", "succeeded", 1)]});
    api.fetchBlob.mockRejectedValue(failure);
    expect(await readFacts("w")).toMatchObject({images: 1, figure: null, unread});
  }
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

it("writes what an analysis holds, a single run without its number", () => {
  const groups = (count: number) => Array<string>(count).fill("");
  expect([factsText({groups: groups(4), runs: 3, animals: false, images: 24}), factsText({groups: groups(2), runs: 6, animals: true, images: 12}),
    factsText({groups: groups(10), runs: 1, animals: false, images: 60}), factsText({groups: [], runs: 0, animals: false, images: 1})])
    .toEqual(["4 群・実験 3 回・画像 24 枚", "2 群・6 匹・画像 12 枚", "10 群・画像 60 枚", "画像 1 枚"]);
});

it("calls a figure new that was begun after this person last looked, by the clock of the service", () => {
  vi.useFakeTimers({now: 1_000_000_000});
  openFor("a.lab");
  expect(isNew("w", 9e9)).toBe(false); // Nothing is remembered.
  // This computer is ten minutes behind the service.
  noteTime(new Date(1_000_600_000).toUTCString());
  lookAt("w");
  expect([isNew("w", 1_000_600), isNew("w", 1_000_602), isNew("w", 1_000_604), isNew("other", 9e9)]).toEqual([false, false, true, false]);
  // It is each person's own, and goes with their sign-out.
  openFor("b.lab");
  expect(isNew("w", 9e9)).toBe(false);
  lookAt("w"); closeForAll(); lookAt("w");
  expect(Object.keys(localStorage).filter(key => key.includes("seen"))).toEqual([]);
  noteTime(new Date(1_000_000_000).toUTCString());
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
