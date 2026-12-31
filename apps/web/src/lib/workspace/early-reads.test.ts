import {beforeEach, expect, it, vi} from "vitest";
const api = vi.hoisted(() => ({request: vi.fn(), post: vi.fn(), preview: vi.fn()}));
vi.mock("../api", async original => ({...await original<typeof import("../api")>(), API_CONFIGURED: true, CLOUD_MODE: true, request: api.request, post: api.post, fetchPrivateResponse: api.preview}));
import {read, readEarly} from "./early-reads";
import {createWorkspaceRuntime} from "./use-workspace-runtime";

const FIRST = ["", "/region-fields", "/adopted-results", "/selection", "/channel-assignments", "/field-links", "/analysis-spec", "/assistant-messages"].map(part => `/v1/workspaces/w${part}`);
const answers: Record<string, unknown> = {"/v1/workspaces/w": {id: "w", title: "EdU"}, "/v1/workspaces/w/region-fields": [{id: "f1", workspace_id: "w", display_name: "A01", metadata: {}, image_info: {shape: [10, 10], channels: [{channel_id: "c1", label: "DAPI", stain: "DAPI"}]}}],
  "/v1/workspaces/w/adopted-results": [], "/v1/workspaces/w/selection": {version: 1, entries: []}, "/v1/workspaces/w/channel-assignments": {version: 0, assignments: []}, "/v1/workspaces/w/field-links": {version: 0, entries: []},
  "/v1/workspaces/w/analysis-spec": {version: 0, spec: null}, "/v1/workspaces/w/assistant-messages": {messages: []}, "/v1/workspaces/w/runs/current": null, "/v1/workspaces/w/waiting-edits": []};
/** As the service or the line refuses it. */
const refused = (status: number, code = "busy_try_again") => Object.assign(new Error(code), {status, code});
const asked = () => api.request.mock.calls.map(([path]) => String(path));
beforeEach(() => {vi.clearAllMocks();vi.useRealTimers();readEarly();api.request.mockImplementation(async (path: string) => structuredClone(answers[path]));});

it("asks for all that opens an analysis at once, and once: the screen takes the answers, and asks for what it needs after them", async () => {
  let go = () => {};const free = new Promise<void>(done => {go = done;});
  api.request.mockImplementation(async (path: string) => {await free;return structuredClone(answers[path]);});
  readEarly("w");
  expect(asked()).toEqual(FIRST);
  const runtime = createWorkspaceRuntime(), opening = runtime.load("w");
  await new Promise(done => setTimeout(done, 5));
  expect(asked()).toEqual(FIRST);
  go();await opening;
  expect(runtime.getSnapshot().data).toMatchObject({title: "EdU", fields: [{label: "A01"}]});
  expect(asked().slice(FIRST.length).map(path => path.replace("/v1/workspaces/w/", "")).sort()).toEqual(["runs/current", "selection", "waiting-edits"]);
  // Later it is read anew.
  await runtime.reload();
  expect(asked().filter(path => path === FIRST[1])).toHaveLength(2);
});

it("asks together also where nothing was asked early, as on a PC", async () => {
  let go = () => {};const free = new Promise<void>(done => {go = done;});
  api.request.mockImplementation(async (path: string) => {await free;return structuredClone(answers[path]);});
  const opening = createWorkspaceRuntime().load("w");
  await vi.waitFor(() => expect(asked().sort()).toEqual([...FIRST].sort()));
  go();await opening;
});

it("opens without what only adds to it, and reads the settings again before it gives up", async () => {
  let refused = 0;
  api.request.mockImplementation(async (path: string) => {
    if (/field-links|channel-assignments|assistant-messages/.test(path) || path.endsWith("/analysis-spec") && !refused++) throw new Error("busy_try_again");
    return structuredClone(answers[path]);
  });
  readEarly("w");const runtime = createWorkspaceRuntime();
  await runtime.load("w").catch(() => undefined);
  // The roles could not be read, and are asked for once more before anything rests on them (#498).
  expect(asked().filter(path => path.endsWith("/channel-assignments"))).toHaveLength(2);
  api.request.mockImplementation(async (path: string) => {if (/field-links|assistant-messages/.test(path)) throw new Error("busy_try_again");return structuredClone(answers[path]);});
  refused = 0;await runtime.load("w");
  expect(runtime.getSnapshot().data).toMatchObject({fields: [{label: "A01"}], warnings: ["補助画像の対応を取得できません。"]});
});

it("asks for the saved results with the rest where the analysis opens on them", () => {
  readEarly("w", true);
  expect(asked()).toEqual([...FIRST, "/v1/workspaces/w/jobs"]);
});

it("forgets what was asked for before, for whoever was here then, and what nobody took in time", async () => {
  readEarly("w");readEarly();api.request.mockClear();
  await read(FIRST[0]);expect(asked()).toEqual([FIRST[0]]);
  vi.useFakeTimers();readEarly("w");vi.advanceTimersByTime(20_001);api.request.mockClear();
  await read(FIRST[0]);expect(asked()).toEqual([FIRST[0]]);
});

it.each([["no connection", refused(0)], ["429", refused(429)], ["503", refused(503)]])("asks once more what could not be answered while nobody waited for it: %s", async (_, why) => {
  api.request.mockRejectedValue(why);readEarly("w");await new Promise(done => setTimeout(done, 5));
  api.request.mockClear();api.request.mockImplementation(async (path: string) => structuredClone(answers[path]));
  await expect(read(FIRST[0])).resolves.toMatchObject({title: "EdU"});expect(asked()).toEqual([FIRST[0]]);
  // What is refused for good is not.
  api.request.mockRejectedValue(refused(404, "workspace_not_found"));readEarly("w");api.request.mockClear();
  await expect(read(FIRST[0])).rejects.toMatchObject({status: 404});expect(asked()).toEqual([]);
});

/** Somebody else has adopted another result, and this page reads the analysis again without getting all of it. */
it.each(["/region-fields", "/adopted-results", "/analysis-spec"])("goes on comparing with what the screen shows when only the selection came: %s failed", async lost => {
  const selected = (revision_id: string, version: number) => ({version, entries: [{id: "f1", field_id: "f1", revision_id, exclusion_reason: null}]});
  let now = selected("r1", 1), down = false;
  api.request.mockImplementation(async (path: string) => {
    if (down && path.endsWith(lost)) {await new Promise(done => setTimeout(done, 5));throw refused(404, "gone");}
    return structuredClone(path.endsWith("/selection") ? now : answers[path]);
  });
  const runtime = createWorkspaceRuntime();await runtime.load("w");
  expect(runtime.adapter.selection()).toEqual(selected("r1", 1));
  now = selected("r2", 2);down = true;
  await expect(runtime.reload()).rejects.toThrow();
  // The screen is that of r1: the page still knows it, and what is decided on it is refused.
  expect(runtime.adapter.selection()).toEqual(selected("r1", 1));
  expect(await runtime.adapter.isSelectionCurrent("w")).toBe(false);
  await expect(runtime.excludeField("f1", "blurred")).rejects.toThrow();expect(api.post).not.toHaveBeenCalled();
  down = false;await runtime.reload();
  expect(runtime.adapter.selection()).toEqual(selected("r2", 2));
});

it("does not ask again for what fails while the screen waits for it", async () => {
  let fail = (_: unknown) => {};
  api.request.mockImplementation(() => new Promise((_, no) => {fail = no;}));readEarly("w");
  const taken = read(`${FIRST[0]}/assistant-messages`);api.request.mockClear();
  fail(refused(503));
  await expect(taken).rejects.toMatchObject({status: 503});expect(asked()).toEqual([]);
});
