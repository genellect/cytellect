/** A job that the Web service holds back (`waiting`, contracts.md 6.2) can wait for days. What the researcher asked for is
 * finished all the same: the screen says why it waits and follows it, and an analysis that is opened again takes up its corrections. */
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import type {SavedResult, SelectionEntry, WaitingEdit, WorkspaceSelection} from "./api-adapter";
import {editLine} from "./waiting-edits";
import type {ChannelDefinition} from "./grouping";
import type {ReviewData} from "./review-preview";

const BUDGET = "待機中：今月の計算枠", stain: ChannelDefinition = {token: "c1", stain: "DAPI", role: "nuclear", evidence: "user"};
const result = (revision: string) => ({revision, field: "f1", rows: [], masks: {regions: [{id: 7, points: [[1, 1], [3, 1], [3, 3]]}], metadata: {mask_revision_id: revision}}, exclusions: [], measurement: null, backgrounds: {}}) as unknown as SavedResult;
const square = [[1, 1], [3, 1], [3, 3]] as [number, number][];

/** A small service with the images f1 to f3. `readings`: what each reading of a job finds, in turn; the last one stays. `set`
 * says what became of a correction that waits: once it is measured it is adopted, unless something else was chosen. `corrections`: a new
 * correction is one request, which nothing holds back; those that wait were asked for before that. */
async function service(mode: "cloud" | "local", readings: Array<object | Error | {fails: number}>, corrections = false) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", mode);
  const [{createApiAdapter, nuclearRecipe}, {createComparisonAdapter}, runtimes, {ApiError}, {editsLine}] = await Promise.all([import("./api-adapter"), import("./comparison-adapter"), import("./use-workspace-runtime"), import("../api"), import("./waiting-edits")]);
  const recipe = nuclearRecipe(stain), ids = ["f1", "f2", "f3"], left = [...readings], posts: string[] = [], waits: Array<number | undefined> = [], ended = new Map<string, object>();
  let selection: WorkspaceSelection = {version: 1, entries: ids.map(id => ({id, field_id: id, revision_id: id === "f1" ? "r1" : `r1-${id}`, exclusion_reason: null}))}, made = 1, waiting: WaitingEdit[] = [];
  const adoptedOf = (id: string) => selection.entries.find(entry => entry.field_id === id)!.revision_id!;
  const change = (id: string, values: Partial<SelectionEntry>) => {selection = {version: selection.version + 1, entries: selection.entries.map(entry => entry.field_id === id ? {...entry, ...values} : entry)};};
  const wait_for = (job: string, field = "f1") => {waiting.push({job_id: job, revision_id: job.replace("edit", "r"), corrected_revision_id: adoptedOf(field), field_id: field, target: "nuclei", state: "queued", waiting: "budget", operation: "add", ids: [], polygon: square});};
  const set = (job: string, state: "running" | "succeeded" | "failed" | "cancelled" | "kept") => {
    const edit = waiting.find(value => value.job_id === job)!;
    if (state === "running" || state === "kept") {Object.assign(edit, {state, waiting: null});return;}
    waiting = waiting.filter(value => value !== edit);ended.set(job, {id: job, state, error: state === "failed" ? "worker_interrupted" : null});
    if (state === "succeeded" && adoptedOf(edit.field_id) === edit.corrected_revision_id) change(edit.field_id, {revision_id: edit.revision_id});
  };
  const request = vi.fn(async (path: string) => {
    if (path.endsWith("/selection")) return structuredClone(selection);
    if (path.endsWith("/waiting-edits")) return structuredClone(waiting);
    if (path.endsWith("/channel-assignments")) return {version: 1, assignments: [{channel_id: "c1", stain: "DAPI", role: "nuclear"}]};
    if (path.endsWith("/runs/current")) return null;
    if (path.endsWith("/assistant-messages")) return {messages: []};
    if (path.endsWith("/region-fields")) return ids.map(id => ({id, workspace_id: "w", metadata: {}, image_info: {shape: [10, 10], channels: [{channel_id: "c1", label: "DAPI", stain: "DAPI"}]}}));
    if (path.endsWith("/adopted-results")) return ids.filter(adoptedOf).map(id => ({revision_id: adoptedOf(id), field_id: id, recipe, stains: {c1: "DAPI"}}));
    if (path === "/v1/workspaces/w") return {id: "w", active_revision: null};
    const revision = /^\/v1\/revisions\/([^/]+)\/region-result\?field_id=(.+)$/.exec(path);
    if (revision) return {report: {revision_id: revision[1], field_failures: [], field_tables: {[revision[2]]: {rows: []}}, exclusions: []}, masks: result(revision[1]).masks, config: {recipe}};
    const job = /^\/v1\/jobs\/([^/]+)$/.exec(path)?.[1];
    if (!job) throw new Error(`not in this service: ${path}`);
    if (ended.has(job)) return ended.get(job);
    const now = left.length > 1 ? left.shift()! : left[0];
    if (now instanceof Error) throw now;
    if ("fails" in now) throw new ApiError("request_failed", now.fails as number);
    const read = {id: job, revision_id: job.replace("edit", "r"), ...now} as {id: string; revision_id: string; state?: string};
    if (mode === "cloud" && read.state === "succeeded" && waiting.some(edit => edit.job_id === job)) set(job, "succeeded");
    return read;
  });
  const post = vi.fn(async (path: string, body: unknown) => {
    posts.push(path);
    if (path.endsWith("/selection")) {selection = {...body as WorkspaceSelection, version: selection.version + 1};return structuredClone(selection);}
    if (path.endsWith("/region-corrections")) {const sent = body as {field_id: string; selection_version: number}, from = path.split("/")[3];
      if (sent.selection_version !== selection.version || adoptedOf(sent.field_id) !== from) throw new ApiError("workspace_selection_changed", 409);
      const revision = `now${++made}`;change(sent.field_id, {revision_id: revision});
      return {results: [{target: "nuclei", revision_id: revision, report: {revision_id: revision, field_failures: [], field_tables: {[sent.field_id]: {rows: []}}, exclusions: []}, config: {recipe}, masks: {changed: [], removed_ids: [], metadata: {mask_revision_id: revision}}}], selection: structuredClone(selection), dropped: []};}
    if (/region-(edits|reconfigure)/.test(path)) {const sent = body as {field_id?: string; field_ids?: string[]}, job = `edit${++made}`;wait_for(job, sent.field_id ?? sent.field_ids![0]);return {job_id: job, revision_id: `r${made}`};}
    if (path.endsWith("/region-cohorts")) return {job_id: "cohort", revision_id: "together"};
    if (path.endsWith("/cancel")) {const job = path.split("/").at(-2)!;if (waiting.some(edit => edit.job_id === job && edit.state === "kept")) {waiting = waiting.filter(edit => edit.job_id !== job);return {cancelled: true};}if (ended.has(job)) return {cancelled: false};set(job, "cancelled");return {cancelled: true};}
    return {};
  });
  const wait = async (ms?: number) => {waits.push(ms);await new Promise(resolve => setTimeout(resolve, 2));};
  const transport = {request, post, wait} as never, adapter = createApiAdapter(transport), channels = [{id: "c1", label: "DAPI", stain: "DAPI", role: "nuclear" as const}];
  const loadPreview = async () => ({workspaceId: "w", corrections, title: "", channels, fields: ids.map((id, index) => ({id, label: `A0${index + 1}`, width: 10, height: 10, channels, previews: {}, nuclearChannelId: "c1", exclusionReason: selection.entries[index].exclusion_reason, results: adoptedOf(id) ? {nuclei: {...result(adoptedOf(id)), field: id}} : {}}))}) as unknown as ReviewData;
  const runtime = runtimes.createWorkspaceRuntime({adapter, loadPreview, releasePreview: () => undefined, readSpecification: async () => ({version: 0, spec: null}), writeSpecification: async (_id, value) => ({...value, version: value.version + 1})});
  const now = () => runtime.getSnapshot(), adopted = (id = "f1") => runtime.currentResult(id, "nuclei")?.revision;
  return {adapter, comparison: createComparisonAdapter(transport), runtime, recipe, posts, waits, change, wait_for, set, now, adopted, selection: () => selection,
    /** The header while nothing else is under way. */
    line: (whole = false) => editsLine(now().edits, id => now().data!.fields.find(field => field.id === id)!.label, whole),
    edit: (id = "f1") => runtime.editMask(id, "nuclei", adopted(id)!, "add", square),
    idle: () => vi.waitFor(() => expect([now().busy, now().edits.filter(edit => edit.state !== "kept")]).toEqual([false, []]))};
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
    const {adapter, recipe} = await service("cloud", [HELD, new TypeError("Failed to fetch"), {fails: 503}, {fails: 429}, HELD, DONE]);
    expect((await adapter.editMask("w", result("r1"), recipe, "add", square)).revision).toBe("r2");
    const refused = await service("cloud", [HELD, {fails: 401}]);
    await expect(refused.adapter.editMask("w", result("r1"), recipe, "add", square)).rejects.toMatchObject({status: 401});
  });
  it("is adopted by the screen in the Windows edition, as before", async () => {
    const {adapter, recipe, posts, waits, selection} = await service("local", [HELD, DONE]);
    await adapter.editMask("w", result("r1"), recipe, "add", square);
    expect([posts.slice(1), waits, selection().entries[0].revision_id]).toEqual([["/v1/revisions/r1/region-edits", "/v1/workspaces/w/selection"], [undefined], "r2"]);
    const told = vi.fn(() => false);await adapter.followEdits("w", told);expect(told).not.toHaveBeenCalled();
  });
});

describe("the workspace while corrections wait", () => {
  it("is free: the correction is let go of, said in the header, and shown when it is there", async () => {
    const {runtime, now, line, edit, set, idle, adopted} = await service("cloud", [HELD]);
    await runtime.load("w");await edit();
    expect([now().busy, now().operation, line(), adopted()]).toEqual([false, "", `${BUDGET} · 直し：A01`, "r1"]);
    expect(line(true)).toMatch(/^待機中：今月の計算枠（全利用者の合計）を使い切りました。枠が戻ると、自動で始まります（遅くとも \d+月\d+日）。直し：A01$/);
    set("edit2", "running");await vi.waitFor(() => expect(line()).toBe("測定中 · 直し：A01"));
    set("edit2", "succeeded");await idle();
    expect([adopted(), runtime.canUndo("f1", "nuclei"), line(), now().error]).toEqual(["r2", true, "", ""]);
    await runtime.undo("f1", "nuclei");expect(adopted()).toBe("r1");
  });
  it("lets the researcher do everything else, also in the moment in which one is adopted", async () => {
    const {runtime, now, edit, set, idle, adopted, selection, posts} = await service("cloud", [HELD]);
    await runtime.load("w");await edit();
    await runtime.excludeField("f2", "blurred");await runtime.saveResultDraft({} as never);await runtime.reload();
    expect([now().error, selection().entries[1].exclusion_reason, now().edits]).toEqual(["", "blurred", [expect.objectContaining({job_id: "edit2"})]]);
    // It is adopted between two readings, and the next action does not know yet.
    set("edit2", "succeeded");await runtime.excludeField("f3", "blurred");
    expect([now().error, adopted(), selection().entries[2].exclusion_reason]).toEqual(["", "r2", "blurred"]);
    await idle();expect(posts.filter(path => path.endsWith("/cancel"))).toEqual([]);expect(runtime.canUndo("f1", "nuclei")).toBe(true);
  });
  it("says of several in one line; each is withdrawn at its own field, and the others go on", async () => {
    const {runtime, now, line, edit, set, idle, adopted, posts} = await service("cloud", [HELD]);
    await runtime.load("w");await edit("f1");await edit("f2");await edit("f3");
    expect(line()).toBe(`${BUDGET} · 直し：A01、A02 ほか 1 視野`);
    runtime.stop();expect(posts.some(path => path.endsWith("/cancel"))).toBe(false);
    await runtime.withdrawEdit(runtime.waitingEdit("f2", "nuclei")!);
    expect([posts.at(-1), line(), runtime.waitingEdit("f2", "nuclei")]).toEqual(["/v1/jobs/edit3/cancel", `${BUDGET} · 直し：A01、A03`, undefined]);
    set("edit2", "succeeded");set("edit4", "succeeded");await idle();
    expect([adopted("f1"), adopted("f2"), adopted("f3"), now().error]).toEqual(["r2", "r1-f2", "r4", ""]);
  });
  it("has one correction of the same outlines at a time, and says at the field that it waits", async () => {
    const {runtime, edit, posts, set, idle, adopted} = await service("cloud", [HELD]);
    await runtime.load("w");await edit();const before = posts.length;
    await expect(edit()).rejects.toThrow("この視野の前の直しが待機中です");await expect(runtime.undo("f1", "nuclei")).rejects.toThrow("待機中");
    expect(posts).toHaveLength(before);expect([runtime.waitingEdit("f1", "nucleoli")?.job_id, runtime.waitingEdit("f1", "cell")]).toEqual(["edit2", undefined]);
    await runtime.withdrawEdit(runtime.waitingEdit("f1", "nuclei")!);await edit();
    expect(runtime.waitingEdit("f1", "nuclei")?.job_id).toBe("edit3");
    // Withdrawn in the moment in which it was adopted: what is adopted is shown.
    const late = runtime.waitingEdit("f1", "nuclei")!;set("edit3", "succeeded");expect(await runtime.withdrawEdit(late)).toBe(false);
    await vi.waitFor(() => expect(adopted()).toBe("r3"));await idle();
  });
  it("lets a correction that is one request go on over one that waited and was just adopted, and over nothing else", async () => {
    const {runtime, now, edit, set, adopted, change, wait_for, posts, idle} = await service("cloud", [HELD], true);
    wait_for("edit9");await runtime.load("w");await vi.waitFor(() => expect(now().edits).toHaveLength(1));
    // The image that has one waits for it; the others do not.
    await expect(edit("f1")).rejects.toThrow("この視野の前の直しが待機中です");expect(posts).toEqual([]);
    set("edit9", "succeeded");await edit("f2");
    expect([adopted("f1"), adopted("f2"), now().error, posts]).toEqual(["r9", "now2", "", Array(2).fill("/v1/revisions/r1-f2/region-corrections")]);
    await idle();await runtime.undo("f2", "nuclei");expect([adopted("f2"), now().error]).toEqual(["r1-f2", ""]);
    wait_for("edit10");await runtime.reload();await vi.waitFor(() => expect(now().edits).toHaveLength(1));set("edit10", "succeeded");
    change("f3", {exclusion_reason: "blurred"});await expect(edit("f2")).rejects.toThrow("再読み込みしてください");expect(adopted("f2")).toBe("r1-f2");
  });
  it("shows one that was adopted while something else was under way, and lets the next action go on", async () => {
    const {runtime, adapter, now, edit, set, idle, adopted, change} = await service("cloud", [HELD]);
    change("f3", {revision_id: null});await runtime.load("w");await edit();
    // Another action takes a while.
    let end = () => undefined as void;Object.assign(adapter, {excludeField: () => new Promise<void>(resolve => {end = resolve as never;})});
    const slow = runtime.excludeField("f2", "blurred");
    await vi.waitFor(() => expect(now().busy).toBe(true));set("edit2", "succeeded");await vi.waitFor(() => expect(now().edits).toEqual([]));
    const next = slow.then(() => runtime.saveResultDraft({} as never));end();await next;await idle();
    await vi.waitFor(() => expect(adopted()).toBe("r2"));
    expect([now().error, runtime.canUndo("f1", "nuclei")]).toEqual(["", true]);
  });
  it("lets an action go on that waited for the detection of the nuclei while a correction was adopted", async () => {
    const {runtime, adapter, now, edit, set, adopted, change, selection} = await service("cloud", [HELD]);
    change("f3", {revision_id: null});await runtime.load("w");await edit();
    let end = () => undefined as void;const run = {id: "run", state: "running", steps: [{field_id: "f3", target: "nuclei", state: "running", revision_id: null}]};
    Object.assign(adapter, {startWorkspaceRun: async () => run, waitWorkspaceRun: async () => {await new Promise<void>(resolve => {end = resolve as never;});return {...run, state: "succeeded", steps: []};}});
    const detected = runtime.detectNuclei(["f3"]);await vi.waitFor(() => expect(now().busy).toBe(true));
    set("edit2", "succeeded");await vi.waitFor(() => expect(now().edits).toEqual([]));
    // Leaving an image out waits for nothing; what does wait goes on afterwards.
    await runtime.excludeField("f2", "blurred");expect(now().busy).toBe(true);
    const saved = runtime.saveResultDraft({} as never);await vi.waitFor(() => expect(now().waiting).not.toBe(""));
    end();await detected;await saved;
    await vi.waitFor(() => expect(adopted()).toBe("r2"));expect([now().error, selection().entries[1].exclusion_reason, runtime.canUndo("f1", "nuclei")]).toEqual(["", "blurred", true]);
  });
  it.each(["one of three", "the only one"])("adopts a run without the field whose correction came first, and says so (%s)", async fields => {
    const {runtime, adapter, now, edit, set, adopted, change} = await service("cloud", [HELD]);
    await runtime.load("w");await edit();
    const ids = fields === "the only one" ? ["f1"] : ["f1", "f2", "f3"], steps = ids.map(field_id => ({field_id, target: "nuclei", state: "succeeded", revision_id: `run-${field_id}`}));
    let end = () => undefined as void;const begun = vi.fn(async () => ({id: "run", state: "running", steps: steps.map(step => ({...step, state: "running", revision_id: null}))}));
    Object.assign(adapter, {startWorkspaceRun: begun, waitWorkspaceRun: async () => {await new Promise<void>(resolve => {end = resolve as never;});return {id: "run", state: "succeeded", steps: []};},
      // As accept_run (workspace_runs.py) does.
      acceptWorkspaceRun: async () => {for (const {field_id, revision_id} of steps) if (field_id !== "f1") change(field_id, {revision_id});return {id: "run", state: "adopted", steps, kept: ["f1"]};}});
    const run = runtime.run("nuclei", ids);await vi.waitFor(() => expect(now().busy).toBe(true));
    set("edit2", "succeeded");await vi.waitFor(() => expect(now().edits).toEqual([]));end();await run;
    await vi.waitFor(() => expect(adopted()).toBe("r2"));
    expect([adopted("f2"), begun.mock.calls.length, runtime.canUndo("f1", "nuclei")]).toEqual([fields === "the only one" ? "r1-f2" : "run-f2", 1, true]);
    expect(now().error).toBe(`A01：この解析の間に輪郭が新しくなったため、新しい方を残しました。${fields === "the only one" ? "" : "ほかの 2 視野には、解析の結果を採用しました。"}`);
  });
  it("says what is to be measured again where nucleoli were found in the nuclei of before a correction", async () => {
    const {runtime, adapter, now, edit, set, adopted} = await service("cloud", [HELD]);
    await runtime.load("w");await edit();
    const steps = ["nuclei", "nucleoli"].map(target => ({field_id: "f1", target, state: "succeeded", revision_id: `run-${target}`}));let end = () => undefined as void;
    Object.assign(adapter, {startWorkspaceRun: async () => ({id: "run", state: "running", steps: steps.map(step => ({...step, state: "running", revision_id: null}))}),
      waitWorkspaceRun: async () => {await new Promise<void>(resolve => {end = resolve as never;});return {id: "run", state: "succeeded", steps: []};}, acceptWorkspaceRun: async () => ({id: "run", state: "adopted", steps, kept: ["f1"]})});
    const run = runtime.run("nucleoli", "f1");await vi.waitFor(() => expect(now().busy).toBe(true));
    set("edit2", "succeeded");await vi.waitFor(() => expect(now().edits).toEqual([]));end();await run;
    await vi.waitFor(() => expect(adopted()).toBe("r2"));
    expect(now().error).toBe("A01：この解析の間に輪郭が新しくなったため、新しい方を残しました。核小体は、もう一度「測定」してください。");
  });
  it("gives up one that was kept", async () => {
    const {runtime, wait_for, set, adopted, now} = await service("cloud", [HELD]);
    wait_for("edit2");await runtime.load("w");set("edit2", "kept");await vi.waitFor(() => expect(runtime.keptEdit("f1", "nuclei")).toBeDefined());
    expect(await runtime.withdrawEdit(runtime.keptEdit("f1", "nuclei")!)).toBe(true);
    expect([runtime.keptEdit("f1", "nuclei"), adopted(), now().error]).toEqual([undefined, "r1", ""]);
  });
  it("goes on asking when the service says that it was asked too often", async () => {
    const {runtime, adapter, wait_for, set, adopted} = await service("cloud", [HELD]), {ApiError} = await import("../api"), {followEdits} = adapter;
    let asked = 0;adapter.followEdits = (id, told) => followEdits(id, edits => {if (asked++ === 1) throw new ApiError("rate_limited", 429);return told(edits);});
    wait_for("edit2");await runtime.load("w");await vi.waitFor(() => expect(asked).toBeGreaterThan(2));
    set("edit2", "succeeded");await vi.waitFor(() => expect(adopted()).toBe("r2"));
  });
  it("looks again for what was adopted when the service did not answer", async () => {
    const {runtime, adapter, change, adopted} = await service("cloud", [DONE]), ask = adapter.isSelectionCurrent, {ApiError} = await import("../api");
    // Once for the comparison, and once for the reading of the workspace.
    let failed = 0;adapter.isSelectionCurrent = async id => {if (!failed++) {change("f1", {revision_id: "r2"});throw new ApiError("busy_try_again", 503);}return ask(id);};
    await runtime.load("w");await vi.waitFor(() => expect(adopted()).toBe("r2"));expect(failed).toBeGreaterThan(1);
  });
  it("says what became of one that is not there", async () => {
    const {runtime, now, wait_for, set, change, idle} = await service("cloud", [HELD]);
    wait_for("edit2");wait_for("edit3", "f2");await runtime.load("w");await vi.waitFor(() => expect(now().edits).toHaveLength(2));
    change("f1", {revision_id: "chosen"});set("edit2", "succeeded");set("edit3", "failed");await idle();
    await vi.waitFor(() => expect(now().error).toContain("A01：待っていた直しは使っていません。"));expect(now().error).toContain("A02：");
  });
  it("offers one that was kept beside outlines that were adopted meanwhile, and adopts it when asked", async () => {
    const {runtime, now, wait_for, set, adopted, line} = await service("cloud", [HELD]);
    wait_for("edit2");await runtime.load("w");set("edit2", "kept");
    await vi.waitFor(() => expect(runtime.keptEdit("f1", "nuclei")).toBeDefined());
    expect([line(), runtime.waitingEdit("f1", "nuclei"), runtime.drawnEdit("f1", "nuclei")?.polygon]).toEqual(["未採用の直し：A01", undefined, square]);
    expect(editLine(runtime.keptEdit("f1", "nuclei")!, {derived: ["nucleoli"]})).toBe("核の直しは測定済みです。画像の輪郭と測定値は、直す前のものです（待つ間に核小体を採用したため）。「採用」で、直した核に替わります。核小体は採用から外れます。");
    // The page opens with the nucleoli that were adopted: it is said there, too, and nothing of it is drawn.
    expect([runtime.keptEdit("f1", "nucleoli")?.target, runtime.keptEdit("f1", "cell"), runtime.drawnEdit("f1", "nucleoli")]).toEqual(["nuclei", undefined, undefined]);
    expect(editLine(runtime.keptEdit("f1", "nucleoli")!, {derived: ["nucleoli"], here: false})).toBe("核の直しは測定済み、未採用です（待つ間に核小体を採用したため）。");
    await vi.waitFor(() => expect(now().busy).toBe(false));await runtime.adoptEdit(runtime.keptEdit("f1", "nuclei")!);
    expect([adopted(), runtime.keptEdit("f1", "nuclei"), runtime.canUndo("f1", "nuclei"), now().error]).toEqual(["r2", undefined, true, ""]);
  });
});

describe("an analysis that is opened again", () => {
  it("is free as well, says that a correction waits, and shows it when it is there", async () => {
    const {runtime, now, wait_for, set, line, idle, adopted, posts} = await service("cloud", [HELD]);
    wait_for("edit2");await runtime.load("w");
    await vi.waitFor(() => expect(line()).toBe(`${BUDGET} · 直し：A01`));
    expect([now().busy, now().loading, adopted()]).toEqual([false, false, "r1"]);
    await runtime.excludeField("f2", "blurred");
    set("edit2", "succeeded");await idle();
    expect([adopted(), now().error, posts]).toEqual(["r2", "", ["/v1/workspaces/w/selection"]]);
  });
  it("reads what the service adopted while it was being opened", async () => {
    const {runtime, adapter, change, adopted} = await service("cloud", [DONE]), ask = adapter.followEdits;
    adapter.followEdits = async (id, told) => {change("f1", {revision_id: "r2"});return ask(id, told);};
    await runtime.load("w");
    await vi.waitFor(() => expect(adopted()).toBe("r2"));
  });
  it("reads the corrections no longer once its screen is closed", async () => {
    const {runtime, wait_for, waits} = await service("cloud", [HELD]);
    wait_for("edit2");await runtime.load("w");await vi.waitFor(() => expect(waits.length).toBeGreaterThan(2));
    expect(new Set(waits)).toEqual(new Set([5000]));runtime.dispose();
    await new Promise(resolve => setTimeout(resolve, 20));const read = waits.length;
    await new Promise(resolve => setTimeout(resolve, 30));expect(waits).toHaveLength(read);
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
