/** A job that the Web service holds back (`waiting`, contracts.md 6.2) can wait for days. What the researcher asked for is
 * finished all the same: the screen says why it waits and follows it, and an analysis that is opened again takes up its corrections. */
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import type {SavedResult, WaitingEdit, WorkspaceSelection} from "./api-adapter";
import type {ChannelDefinition} from "./grouping";
import type {ReviewData} from "./review-preview";

const BUDGET = "待機中：サービス全体の今月の枠", stain: ChannelDefinition = {token: "c1", stain: "DAPI", role: "nuclear", evidence: "user"};
const result = (revision: string) => ({revision, field: "f1", rows: [], masks: {regions: [{id: 7, points: [[1, 1], [3, 1], [3, 3]]}], metadata: {mask_revision_id: revision}}, exclusions: [], measurement: null, backgrounds: {}}) as unknown as SavedResult;
const square = [[1, 1], [3, 1], [3, 3]] as [number, number][];

/** A small service. `readings`: what each reading of a job finds, in turn; the last one stays. A correction is adopted by
 * the service as its job ends, unless something else was chosen (`other`). */
async function service(mode: "cloud" | "local", readings: Array<object | Error | {fails: number}>, other?: string) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", mode);
  const [{createApiAdapter}, {createComparisonAdapter}, runtimes, {ApiError}] = await Promise.all([import("./api-adapter"), import("./comparison-adapter"), import("./use-workspace-runtime"), import("../api")]);
  const recipe = (await import("./api-adapter")).nuclearRecipe(stain), left = [...readings], posts: string[] = [], waits: Array<number | undefined> = [];
  let selection: WorkspaceSelection = {version: 1, entries: [{id: "f1", field_id: "f1", revision_id: "r1", exclusion_reason: null}]}, made = 1;
  const waiting: WaitingEdit[] = [], choose = (revision_id: string) => {selection = {version: selection.version + 1, entries: [{...selection.entries[0], revision_id}]};};
  const request = vi.fn(async (path: string) => {
    if (path.endsWith("/selection")) return structuredClone(selection);
    if (path.endsWith("/waiting-edits")) return structuredClone(waiting);
    if (path.endsWith("/channel-assignments")) return {version: 1, assignments: [{channel_id: "c1", stain: "DAPI", role: "nuclear"}]};
    if (path.endsWith("/runs/current")) return null;
    if (path.endsWith("/assistant-messages")) return {messages: []};
    if (path.endsWith("/region-fields")) return [{id: "f1", workspace_id: "w", metadata: {}, image_info: {shape: [10, 10], channels: [{channel_id: "c1", label: "DAPI", stain: "DAPI"}]}}];
    if (path.endsWith("/adopted-results")) return [{revision_id: selection.entries[0].revision_id, field_id: "f1", recipe, stains: {c1: "DAPI"}}];
    if (path === "/v1/workspaces/w") return {id: "w", active_revision: null};
    const revision = /^\/v1\/revisions\/([^/]+)\/region-result/.exec(path);
    if (revision) return {report: {revision_id: revision[1], field_failures: [], field_tables: {f1: {rows: []}}, exclusions: []}, masks: result(revision[1]).masks, config: {recipe}};
    const job = /^\/v1\/jobs\/([^/]+)$/.exec(path);
    if (!job) throw new Error(`not in this service: ${path}`);
    const now = left.length > 1 ? left.shift()! : left[0];
    if (now instanceof Error) throw now;
    if ("fails" in now) throw new ApiError("request_failed", now.fails as number);
    const read = {id: job[1], ...now} as {id: string; state: string};
    if (mode === "cloud" && read.state === "succeeded" && read.id.startsWith("edit") && waiting.some(edit => edit.job_id === read.id)) {waiting.length = 0;choose(other ?? read.id.replace("edit", "r"));}
    return read;
  });
  const post = vi.fn(async (path: string, body: unknown) => {
    posts.push(path);
    if (path.endsWith("/selection")) {selection = {...body as WorkspaceSelection, version: selection.version + 1};return structuredClone(selection);}
    if (/region-(edits|reconfigure)/.test(path)) {const accepted = {job_id: `edit${++made}`, revision_id: `r${made}`};waiting.push({...accepted, field_id: "f1"});return accepted;}
    if (path.endsWith("/region-cohorts")) return {job_id: "cohort", revision_id: "together"};
    if (path.endsWith("/cancel")) {left.splice(0, left.length, {state: "cancelled"});return {cancelled: true};}
    return {};
  });
  /** Set to hold the screen at its next wait. */
  const gate: {closed?: Promise<void>} = {};
  const wait = async (ms?: number) => {waits.push(ms);await gate.closed;};
  const transport = {request, post, wait} as never, adapter = createApiAdapter(transport);
  const field = {id: "f1", label: "A01", width: 10, height: 10, channels: [{id: "c1", label: "DAPI", stain: "DAPI", role: "nuclear" as const}], previews: {}, nuclearChannelId: "c1"};
  const loadPreview = async () => ({workspaceId: "w", title: "", channels: field.channels, fields: [{...field, results: {nuclei: result(selection.entries[0].revision_id!)}}]}) as unknown as ReviewData;
  const runtime = runtimes.createWorkspaceRuntime({adapter, loadPreview, releasePreview: () => undefined, readSpecification: async () => ({version: 0, spec: null}), writeSpecification: async (_id, value) => value});
  const lines: string[] = [];
  runtime.subscribe(() => {const line = runtime.getSnapshot().operation;if (line && lines.at(-1) !== line) lines.push(line);});
  return {adapter, comparison: createComparisonAdapter(transport), runtime, recipe, posts, waits, waiting, lines, gate, choose, selection: () => selection};
}
const HELD = {state: "queued", waiting: "budget"}, RUNNING = {state: "running", waiting: null}, DONE = {state: "succeeded", waiting: null};

beforeEach(() => {vi.stubGlobal("window", undefined);});
afterEach(() => {vi.unstubAllEnvs();vi.unstubAllGlobals();});

describe("a correction that waits for the budget", () => {
  it.each(["editMask", "correct", "exclude"])("is followed, and is the field's result once it is measured (%s)", async kind => {
    const {adapter, recipe, posts, waits, selection} = await service("cloud", [HELD, HELD, RUNNING, DONE]), told: unknown[] = [];
    const saved = await (kind === "editMask" ? adapter.editMask("w", result("r1"), recipe, "add", square, undefined, [], job => told.push(job.waiting))
      : adapter.correct("w", result("r1"), kind === "exclude" ? "exclude" : "delete", 7, recipe, job => told.push(job.waiting)));
    expect(saved.revision).toBe("r2");
    expect([told, waits]).toEqual([["budget", "budget", null, null], [5000, 5000, undefined]]);
    // The service adopts it, so that it needs no screen for that.
    expect(posts).toEqual(["/v1/workspaces/w/current", `/v1/revisions/r1/${kind === "exclude" ? "region-reconfigure" : "region-edits"}?adopt=true`]);
    expect([selection().entries[0].revision_id, adapter.selection()]).toEqual(["r2", selection()]);
  });
  it("is still followed after a night without a connection, and after the service was replaced", async () => {
    const {adapter, recipe} = await service("cloud", [HELD, new TypeError("Failed to fetch"), {fails: 503}, HELD, DONE]);
    expect((await adapter.editMask("w", result("r1"), recipe, "add", square)).revision).toBe("r2");
    const refused = await service("cloud", [HELD, {fails: 401}]);
    await expect(refused.adapter.editMask("w", result("r1"), recipe, "add", square)).rejects.toMatchObject({status: 401});
  });
  it("does not replace what was chosen meanwhile", async () => {
    const {adapter, recipe, posts, selection} = await service("cloud", [HELD, DONE], "chosen");
    await expect(adapter.editMask("w", result("r1"), recipe, "add", square)).rejects.toThrow("別のタブで採用状態が更新されました");
    expect(selection().entries[0].revision_id).toBe("chosen");expect(posts.some(path => path.endsWith("/selection"))).toBe(false);
  });
  it("is adopted by the screen in the Windows edition, as before", async () => {
    const {adapter, recipe, posts, waits, selection} = await service("local", [HELD, DONE]);
    await adapter.editMask("w", result("r1"), recipe, "add", square);
    expect([posts.slice(1), waits, selection().entries[0].revision_id]).toEqual([["/v1/revisions/r1/region-edits", "/v1/workspaces/w/selection"], [undefined], "r2"]);
    expect(await adapter.waitingEdits("w")).toBeNull();
  });
  it("says why in the header while it waits, and is shown when it is there", async () => {
    const {runtime, lines} = await service("cloud", [HELD, RUNNING, DONE]);
    await runtime.load("w");lines.length = 0;
    await runtime.editMask("f1", "nuclei", "r1", "add", square);
    expect(lines).toEqual(["領域を保存・再測定中", `${BUDGET} · 領域を保存・再測定中`, "領域を保存・再測定中"]);
    expect([runtime.currentResult("f1", "nuclei")?.revision, runtime.canUndo("f1", "nuclei"), runtime.getSnapshot().busy, runtime.getSnapshot().error]).toEqual(["r2", true, false, ""]);
  });
  it("is withdrawn with 実行を中止", async () => {
    const {runtime, posts, gate} = await service("cloud", [HELD]);let open = () => undefined as void;
    await runtime.load("w");gate.closed = new Promise(resolve => {open = resolve;});
    const edit = runtime.editMask("f1", "nuclei", "r1", "add", square).catch(error => (error as Error).message);
    await vi.waitFor(() => expect(runtime.getSnapshot().operation).toContain(BUDGET));
    runtime.stop();open();
    expect(await edit).toBe("処理を中止しました。");expect(posts.at(-1)).toBe("/v1/jobs/edit2/cancel");
    expect([runtime.currentResult("f1", "nuclei")?.revision, runtime.getSnapshot().busy]).toEqual(["r1", false]);
  });
});

describe("an analysis that is opened again", () => {
  it("takes up a correction that still waits, says why, and shows it when it is there", async () => {
    const {runtime, waiting, lines, gate, posts} = await service("cloud", [HELD, DONE]);let open = () => undefined as void;
    waiting.push({job_id: "edit2", revision_id: "r2", field_id: "f1"});gate.closed = new Promise(resolve => {open = resolve;});
    const loaded = runtime.load("w");
    await vi.waitFor(() => expect(runtime.getSnapshot().operation).toContain(BUDGET));
    // Its images and results are there to look at meanwhile.
    expect([runtime.getSnapshot().loading, runtime.currentResult("f1", "nuclei")?.revision]).toEqual([false, "r1"]);
    open();await loaded;
    expect(lines.slice(-2)).toEqual([`${BUDGET} · 保存した処理を再開中 · A01：領域を保存・再測定中`, "保存した処理を再開中 · A01：領域を保存・再測定中"]);
    expect([runtime.currentResult("f1", "nuclei")?.revision, runtime.getSnapshot().busy, posts]).toEqual(["r2", false, []]);
  });
  it("reads what the service adopted while it was being opened", async () => {
    const {runtime, adapter, choose} = await service("cloud", [DONE]), ask = adapter.waitingEdits;
    adapter.waitingEdits = async id => {choose("r2");return ask(id);};
    await runtime.load("w");
    expect(runtime.currentResult("f1", "nuclei")?.revision).toBe("r2");
  });
  it("follows a correction no longer once its screen is closed", async () => {
    const {runtime, waiting, waits, gate} = await service("cloud", [HELD]);let open = () => undefined as void;
    waiting.push({job_id: "edit2", revision_id: "r2", field_id: "f1"});gate.closed = new Promise(resolve => {open = resolve;});
    const loaded = runtime.load("w");
    await vi.waitFor(() => expect(waits).toHaveLength(1));
    runtime.dispose();open();await loaded;
    expect(waits).toHaveLength(1);
  });
});

describe("the fields of a comparison", () => {
  it("are put together when the budget is back, so that the comparison is asked for", async () => {
    const {comparison, waits} = await service("cloud", [HELD, RUNNING, DONE]), told: unknown[] = [];
    const sources = ["f1", "f2"].map(field => ({field, revision: `r-${field}`, metadata: {}, label: field, result: result("r1")}));
    expect(await comparison.cohort("w", sources as never, {}, null, null, false, null, job => told.push(job.waiting))).toBe("together");
    expect(told).toEqual(["budget", null, null]);expect(waits[0]).toBe(5000);
  });
});
