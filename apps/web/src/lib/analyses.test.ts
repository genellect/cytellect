import {afterEach, expect, it, vi} from "vitest";
import {keepIntakePath} from "./workspace/dropped-files";

const api = vi.hoisted(() => ({request: vi.fn(), fetchBlob: vi.fn()}));
vi.mock("./api", () => api);
const {dayText, factsText, listAnalyses, newTitle, readFacts} = await import("./analyses");
afterEach(() => vi.resetAllMocks());

it("lists the newest analysis first, without the deleted ones", async () => {
  const row = (id: string, created: number, deleted = false) => ({id, title: id, created, deleted, bytes: 1});
  api.request.mockResolvedValue([row("old", 1), row("gone", 9, true), row("new", 5)]);
  expect(await listAnalyses()).toEqual([{id: "new", title: "new", created: 5}, {id: "old", title: "old", created: 1}]);
});

const FIELD = {id: "f", image_info: {channels: [{channel_id: "C 1"}]}};
const answers = (jobs: object[], spec: object | null = null) => api.request.mockImplementation(async (path: string) =>
  path.endsWith("/region-fields") ? [FIELD, {...FIELD, id: "g"}] : path.endsWith("/jobs") ? jobs : {version: 1, spec});
const job = (id: string, kind: string, state: string, created: number) => ({id, kind, state, created});

it("shows the newest finished figure, and counts the groups that hold images", async () => {
  answers([job("a", "statistics", "succeeded", 1), job("b", "figure-render", "succeeded", 2), job("c", "statistics", "failed", 3), job("d", "analysis", "succeeded", 4)],
    {experiment: {groups: [{id: "1"}, {id: "2"}, {id: "3"}], fields: {f: {group_id: "1"}, g: {group_id: "2"}}}});
  api.fetchBlob.mockResolvedValue("svg");
  expect(await readFacts("w")).toEqual({groups: 2, images: 2, picture: {kind: "figure", blob: "svg"}});
  expect(api.fetchBlob.mock.calls).toEqual([["/v1/jobs/b/files/figure.svg"]]);
});

it("shows the first image before there is a figure, and nothing where neither can be read", async () => {
  answers([]);
  api.fetchBlob.mockResolvedValue("png");
  expect(await readFacts("w")).toEqual({groups: 0, images: 2, picture: {kind: "image", blob: "png"}});
  expect(api.fetchBlob.mock.calls).toEqual([["/v1/region-fields/f/preview?channel_id=C%201&gain=1"]]);
  for (const status of [404, 422]) {
    api.fetchBlob.mockRejectedValue({status});
    expect((await readFacts("w")).picture).toBeNull();
  }
});

it("says of a picture that did not come that it is unread, never that there is none, and shows no other in its place", async () => {
  answers([job("a", "statistics", "succeeded", 1)]);
  for (const failure of [{status: 0}, {status: 401}, {status: 429}, {status: 503}, new TypeError("lost")]) {
    api.fetchBlob.mockReset().mockRejectedValue(failure);
    expect(await readFacts("w")).toEqual({groups: 0, images: 2, picture: "unread"});
    expect(api.fetchBlob).toHaveBeenCalledTimes(1);
  }
});

it("writes the day and the facts as a card shows them", () => {
  const now = new Date(2026, 11, 26, 9), at = (...day: [number, number, number, number?]) => new Date(...day).getTime() / 1000;
  expect([dayText(at(2026, 11, 26, 1), now), dayText(at(2026, 11, 24), now), dayText(at(2025, 0, 3), now)]).toEqual(["今日", "12 月 24 日", "2025 年 1 月 3 日"]);
  expect([factsText({groups: 4, images: 24}), factsText({groups: 0, images: 1})]).toEqual(["4 群、画像 24 枚", "画像 1 枚"]);
});

it("names a new analysis after the one folder of its images, else after the day", () => {
  const now = new Date(2026, 0, 5), file = (path: string) => {const value = new File([], path.split("/").at(-1)!); keepIntakePath(value, path); return value;};
  expect(newTitle([file("EdU_inhibitor/a/1.tif"), file("EdU_inhibitor/2.tif")], now)).toBe("EdU_inhibitor");
  for (const files of [["1.tif"], ["A/1.tif", "B/1.tif"], ["A/1.tif", "2.tif"], [" /1.tif"]]) expect(newTitle(files.map(file), now)).toBe("2026-01-05 の解析");
  expect([...newTitle([file(`${"𠮷".repeat(120)}/1.tif`)], now)].length).toBe(100);
});
