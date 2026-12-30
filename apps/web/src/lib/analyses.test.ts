import {afterEach, expect, it, vi} from "vitest";

const api = vi.hoisted(() => ({request: vi.fn(), fetchBlob: vi.fn()}));
vi.mock("./api", async original => ({...await original<typeof import("./api")>(), ...api}));
const {dayText, factsText, listAnalyses, newTitle, readFacts} = await import("./analyses");
afterEach(() => {vi.resetAllMocks(); vi.unstubAllGlobals();});

it("lists the newest analysis first, without the deleted ones", async () => {
  const row = (id: string, created: number, deleted = false) => ({id, title: id, created, deleted, bytes: 1});
  api.request.mockResolvedValue([row("old", 1), row("gone", 9, true), row("new", 5)]);
  expect(await listAnalyses()).toEqual([{id: "new", title: "new", created: 5}, {id: "old", title: "old", created: 1}]);
});

const channels = [{channel_id: "C 1", label: "c1", stain: "GFP"}, {channel_id: "C 2", label: "c2", stain: "DAPI"}, {channel_id: "C 3", label: "c3", stain: null}];
const fields = (count: number, own = channels) => Array.from({length: count}, (_, index) => ({id: `f${index}`, image_info: {shape: [9, 9], channels: own}}));
const NUCLEAR = {assignments: [{channel_id: "C 2", stain: "DAPI", role: "nuclear"}]};
function answers({jobs = [], images = fields(1), spec = null, stains = NUCLEAR, run = null}: {jobs?: object[]; images?: object[]; spec?: object | null; stains?: object; run?: object | null}) {
  const given: Record<string, unknown> = {"region-fields": images, jobs, "analysis-spec": {version: 1, spec}, "channel-assignments": stains, "runs/current": run};
  api.request.mockImplementation(async (path: string) => given[path.replace("/v1/workspaces/w/", "")]);
  // The address of a picture is the path that it was asked for with.
  api.fetchBlob.mockImplementation(async (path: string) => path);
  vi.stubGlobal("URL", {createObjectURL: (path: string) => path});
}
const job = (id: string, kind: string, state: string, created: number) => ({id, kind, state, created});
const asked = () => api.fetchBlob.mock.calls.map(([path]) => path);

it("shows the newest finished figure beside the first image, and counts the groups and runs that hold images", async () => {
  answers({images: fields(3), jobs: [job("a", "statistics", "succeeded", 1), job("b", "figure-render", "succeeded", 2), job("c", "statistics", "failed", 3), job("d", "analysis", "succeeded", 4)],
    spec: {experiment: {groups: [{id: "1"}, {id: "2"}, {id: "3"}], fields: {f0: {group_id: "1", run_id: "r"}, f1: {group_id: "2", run_id: "r"}}}}});
  expect(await readFacts("w")).toMatchObject({groups: 2, runs: 1, images: 3, running: "", figure: "/v1/jobs/b/files/figure.svg", pictures: [[{}, {}]], unread: false});
  expect(asked()).toHaveLength(3);
  // Nothing runs, so nothing is asked about a run.
  expect(api.request).toHaveBeenCalledTimes(4);
});

it("shows images from one end to the other before there is a figure, in the two colours with which they open", async () => {
  answers({images: fields(9)});
  const {pictures} = await readFacts("w");
  const at = (field: string, channel: string) => `/v1/region-fields/${field}/preview?channel_id=C%20${channel}&gain=1&size=small`;
  // The nuclear stain is blue; the other one keeps the colour of its place.
  expect(pictures).toEqual(["f0", "f4", "f8"].map(field => [{url: at(field, "1"), color: "#ff4fb3"}, {url: at(field, "2"), color: "#3f86ff"}]));
  // The same before the stains are settled, by the name.
  answers({images: fields(3), stains: {assignments: []}});
  expect((await readFacts("w")).pictures[0].map(layer => layer.color)).toEqual(["#ff4fb3", "#3f86ff"]);
  // One or two images are shown large. A single stain is grey, as in the analysis.
  answers({images: fields(1, channels.slice(0, 1)), stains: {assignments: []}});
  expect((await readFacts("w")).pictures).toEqual([[{url: expect.stringContaining("size=reduced"), color: "#fff"}]]);
  answers({images: []});
  expect(await readFacts("w")).toMatchObject({images: 0, figure: "", pictures: [], unread: false});
});

it("says of a picture that did not come that it is unread, and of one that there is not, nothing", async () => {
  for (const [failure, unread] of [[{status: 0}, true], [{status: 401}, true], [{status: 429}, true], [{status: 503}, true], [new TypeError("lost"), true], [{status: 404}, false], [{status: 422}, false]] as const) {
    answers({images: fields(2)});
    api.fetchBlob.mockRejectedValue(failure);
    expect(await readFacts("w")).toMatchObject({images: 2, figure: "", pictures: [], unread});
  }
});

it("says how far the detection is, in the words of the analysis screen", async () => {
  const step = (field_id: string, state: string) => ({field_id, target: "nuclei", state});
  answers({jobs: [job("a", "analysis", "running", 1)], run: {state: "running", steps: [step("f0", "succeeded"), step("f1", "running"), step("f2", "queued")]}});
  expect((await readFacts("w")).running).toBe("核を検出中 · 1/3 視野");
  answers({jobs: [job("a", "analysis", "queued", 1)], run: {state: "cancelled", steps: []}});
  expect((await readFacts("w")).running).toBe("");
});

it("writes the day and the facts as a sheet shows them", () => {
  const now = new Date(2026, 11, 26, 9), at = (...day: [number, number, number, number?]) => new Date(...day).getTime() / 1000;
  expect([dayText(at(2026, 11, 26, 1), now), dayText(at(2026, 11, 24), now), dayText(at(2025, 0, 3), now)]).toEqual(["今日", "12 月 24 日", "2025 年 1 月 3 日"]);
  expect([factsText({groups: 4, runs: 3, images: 24}), factsText({groups: 0, runs: 0, images: 1})]).toEqual(["4 群、実験 3 回、画像 24 枚", "画像 1 枚"]);
});

it("names a new analysis after the one folder of its images, else after the day", () => {
  const now = new Date(2026, 0, 5), file = (path: string) => Object.defineProperty(new File([], path.split("/").at(-1)!), "webkitRelativePath", {value: path});
  expect(newTitle([file("EdU_inhibitor/a/1.tif"), file("EdU_inhibitor/2.tif")], now)).toBe("EdU_inhibitor");
  for (const files of [["1.tif"], ["A/1.tif", "B/1.tif"], ["A/1.tif", "2.tif"], [" /1.tif"]]) expect(newTitle(files.map(file), now)).toBe("2026-01-05 の解析");
  expect([...newTitle([file(`${"𠮷".repeat(120)}/1.tif`)], now)].length).toBe(100);
});
