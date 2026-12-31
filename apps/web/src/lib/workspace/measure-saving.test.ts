import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {ApiError} from "../api";
import type {createApiAdapter, ImportedField, Recipe, SavedResult} from "./api-adapter";
import type {ChannelDefinition} from "./grouping";
import type {ReviewData, ReviewTarget} from "./review-preview";
import {createWorkspaceRuntime, defaultRuntimeSettings, runtimeRecipe, type RuntimeSpecification} from "./use-workspace-runtime";

/** The measure on screen is saved behind the researcher's work. Here the network stalls, answers late or never, and the
 * server refuses settings of another version, as services/api/src/cytellect_api/analysis_spec.py does. */
const nuclear: ChannelDefinition = {token: "c4", stain: "DAPI", role: "nuclear", evidence: "user"};
const area = {version: "1.0.0" as const, metric: "area_px", region_set_id: "nuclei" as const, channel_id: null}, mean = {...area, metric: "mean", channel_id: "c4"};
const design = {version: "1.0.0", layout: "pair", control_group_id: "c", independence_confirmed: false, groups: [{id: "t", label: "KO"}, {id: "c", label: "NT"}], runs: [{id: "r1", label: "Run1"}],
  fields: {f1: {group_id: "t", run_id: "r1"}}} as never;
const result = (id: string) => ({revision: id, field: "f1", rows: [], masks: {regions: [{id: 17, points: [[1, 1], [3, 1], [3, 3]]}], metadata: {mask_revision_id: id}}, exclusions: []}) as unknown as SavedResult;
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms), sleep = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms));

/** What becomes of the next save of the settings: it never reaches the server, the server takes it and its answer is lost,
 * its answer comes late, or it reaches the server late. */
type Fate = {kind: "lost" | "taken"} | {kind: "answered_late" | "sent_late"; ms: number};
function world() {
  const waiting: Array<() => void> = [], net = {down: false, up() {net.down = false;for (const go of waiting.splice(0)) go();}};
  /** One way of a request. While the network is down, nothing passes. */
  const way = async () => {await sleep(30);while (net.down) await new Promise<void>(resolve => waiting.push(resolve));};
  const over = async <T,>(answer: () => T) => {await way();const value = answer();await way();return value;};
  const specs = new Map<string, RuntimeSpecification>(), saved = (id = "w") => specs.get(id) ?? {version: 0, spec: null}, fates: Fate[] = [];
  const recipe = runtimeRecipe("nuclei", nuclear, defaultRuntimeSettings(), {}, null), revisions = new Map<string, Recipe>([["corrected", recipe]]), adopted = new Map<ReviewTarget, SavedResult>([["nuclei", result("corrected")]]);
  let serial = 0, open = "w";
  const channels = [{id: "c4", label: "DAPI", stain: "DAPI", role: "nuclear"}];
  const loadPreview = async (id?: string) => {open = id ?? open;await way();return {workspaceId: open, title: "fixture", channels, fields: [{id: "f1", label: "View", width: 10, height: 10, channels, previews: {}, results: Object.fromEntries(adopted), nuclearChannelId: "c4"}]} as unknown as ReviewData;};
  const input = (workspace: string) => ({id: "f1", workspace_id: workspace, metadata: {}, image_info: {shape: [10, 10], channels: [{channel_id: "c4", label: "DAPI", stain: "DAPI"}]}}) as ImportedField;
  const answer = {id: "m1", field_id: null, created: 1, text: "", state: "answered", reply: null, applicable: true, reasons: [], stage: null, effect: "none"};
  const draft = {recipe: "nuclear-intensity", channels: [], metrics: [{metric: "area", channel: null, region: "nucleus"}], statistics: {kind: "comparison", test: "mann-whitney-u", omnibus: null, association: null},
    figures: [{kind: "superplot", metric: "area", channel: null, region: "nucleus"}], missing_information: [], reference_ids: [], rationale: "fixture", gfp_selection: {channel: "c4", unit: "nucleus", method: "manual", threshold: 120, values: "raw", keep: "positive", percentile: 99},
    processing: {version: "1.0.0", nuclei: {channel: "c4", detection_max_side_px: null, detector: {engine: "fiji-stardist-2d", model: "Versatile (fluorescent nuclei)", probability: .65, nms: .3, percentile_low: 1, percentile_high: 99.8}}, nucleoli: null, signal: null}};
  const adapter = {
    restore: async (id: string) => over(() => ({record: {id}, fields: [input(id)], revisions: [...revisions].map(([revision, value]) => ({id: revision, state: "succeeded", created: 1, config: {recipe: value, field_ids: ["f1"]}})), jobs: [],
      selection: {version: 1, entries: [{id: "f1", field_id: "f1", revision_id: adopted.get("nuclei")!.revision}]}})),
    show() {}, getChannelAssignments: async () => over(() => ({version: 1, assignments: [{channel_id: "c4", stain: "DAPI", role: "nuclear"}]})), isSelectionCurrent: async () => over(() => true),
    run: async (_workspace: string, _field: string, value: Recipe) => over(() => {const own = result(`run${++serial}`);revisions.set(own.revision, value);adopted.set("nuclei", own);return own;}),
    editMask: vi.fn(async (_workspace: string, _source: SavedResult, value: Recipe) => over(() => {const own = result(`edit${++serial}`);revisions.set(own.revision, value);adopted.set("nuclei", own);return own;})),
    draft: async () => over(() => ({proposal: {draft, needs_confirmation: []}, message: answer})), recordEffect: async () => null, listMessages: async () => [], selection: () => ({version: 1, entries: []}), warmEngine: async () => undefined};
  const writeSpecification = async (id: string, value: RuntimeSpecification) => {
    const fate = fates.shift(), sent = structuredClone(value), never = new Promise<RuntimeSpecification>(() => undefined);
    if (fate?.kind === "lost") return never;
    await way();
    if (fate?.kind === "sent_late") await sleep(fate.ms);
    if (saved(id).version !== sent.version) throw new ApiError("analysis_spec_changed", 409);
    const next = {...sent, version: sent.version + 1};
    specs.set(id, next);
    if (fate?.kind === "taken") return never;
    if (fate?.kind === "answered_late") await sleep(fate.ms);
    await way();
    return structuredClone(next);
  };
  const runtime = createWorkspaceRuntime({adapter: adapter as unknown as ReturnType<typeof createApiAdapter>, loadPreview, releasePreview: vi.fn(), writeSpecification, readSpecification: async id => over(() => structuredClone(saved(id)))});
  const start = async (id = "w") => {const loaded = runtime.load(id);await pass(2000);await loaded;};
  /** Everything stalls for so many seconds from the choice of a measure on; ``action`` is pressed one second after it. */
  const stalled = async <T,>(seconds: number, choice: typeof area | typeof mean, action: () => Promise<T>) => {
    net.down = true;void runtime.requestMetric(choice);await pass(1000);const pressed = follow(action());await pass((seconds - 1) * 1000);net.up();await pass(8000);return pressed;};
  const edit = () => runtime.editMask("f1", "nuclei", runtime.currentResult("f1", "nuclei")!.revision, "add", [[1, 1], [4, 1], [4, 4]]);
  return {runtime, adapter, specs, saved, fates, start, stalled, edit, measure: (id?: string) => saved(id).spec?.requested_metric?.metric ?? null};
}
/** An action that goes on by itself: whether it ended, and with which error. */
function follow<T>(promise: Promise<T>) {
  const state: {done: boolean; error?: string} = {done: false};
  promise.then(() => {state.done = true;}, error => {state.done = true;state.error = error instanceof ApiError ? error.code : (error as Error).message;});
  return state;
}

describe("the save of the measure on screen", () => {
  beforeEach(() => {vi.useFakeTimers();});
  afterEach(() => {vi.useRealTimers();});

  it("ends without an answer, and does not keep the results closed", async () => {
    const {runtime, start, fates} = world();
    await start();fates.push({kind: "lost"});void runtime.requestMetric(area);
    await pass(9000);expect(runtime.saving).toBe(true);
    await pass(2000);expect(runtime.saving).toBe(false);
    expect(runtime.getSnapshot()).toMatchObject({busy: false, operation: "", error: ""});
  });
  it("lets the action that waited save its own settings after a stall", async () => {
    const {runtime, start, stalled, saved, measure} = world();
    await start();
    expect(await stalled(12, area, () => runtime.saveExperiment(design))).toEqual({done: true});
    expect(saved().spec?.experiment).toBeTruthy();expect(measure()).toBe("area_px");
  });
  it("reads the saved settings again when the server took the save and the answer was lost", async () => {
    const {runtime, start, fates, saved} = world();
    await start();fates.push({kind: "taken"});void runtime.requestMetric(area);await pass(1000);
    const pressed = follow(runtime.saveExperiment(design));await pass(30_000);
    expect(pressed).toEqual({done: true});expect(saved()).toMatchObject({version: 2, spec: {requested_metric: area, experiment: design}});
  });
  it("applies an answer of the AI whole, also after a stall", async () => {
    const {runtime, start, stalled, saved} = world();
    await start();
    const asked = runtime.requestProposal("GFP 陽性の核だけで群を比べる", "f1");await pass(3000);
    const {message} = await asked, pressed = await stalled(12, mean, () => runtime.applyAnswer(message.id, true, "f1"));
    expect(pressed).toEqual({done: true});
    expect(saved().spec).toMatchObject({statistics: {method: {test: "mann-whitney-u"}}, selection: {gfp: expect.anything()}, figure_proposals: [expect.anything()]});
  });
  it("repeats a save that was given up after the next action", async () => {
    const {runtime, start, fates, edit, measure} = world();
    await start();fates.push({kind: "lost"});void runtime.requestMetric(area);await pass(500);
    const edited = edit();await pass(30_000);await edited;
    expect(measure()).toBe("area_px");
  });
  it("shows no error when the measure and the action were both saved", async () => {
    const {runtime, start, fates, measure} = world();
    await start();fates.push({kind: "sent_late", ms: 14_000});void runtime.requestMetric(area);await pass(1000);
    const pressed = follow(runtime.saveExperiment(design));await pass(30_000);
    expect({pressed, measure: measure(), error: runtime.getSnapshot().error}).toEqual({pressed: {done: true}, measure: "area_px", error: ""});
  });
  it("does not refuse every later action when a save that was given up reaches the server after the settings were read again", async () => {
    const {runtime, start, fates, saved, measure} = world();
    // The store lets reads pass while a write waits for its turn (db.py: WAL, busy_timeout 30 s).
    await start();fates.push({kind: "sent_late", ms: 10_000});void runtime.requestMetric(area);await pass(1000);
    const first = follow(runtime.saveExperiment(design));await pass(15_000);expect(first.done).toBe(true);
    const again = follow(runtime.saveExperiment(design));await pass(5000);
    expect(again).toEqual({done: true});expect(saved().spec?.experiment).toBeTruthy();expect(measure()).toBe("area_px");
  });
  it("tells the screen when the save ends, answered or given up", async () => {
    for (const fate of [undefined, {kind: "lost"}] as Array<Fate | undefined>) {
      const {runtime, start, fates} = world();
      // The screen is drawn a moment after a change, with what it reads then, and not again before the next change.
      let shown = false;await start();runtime.subscribe(() => queueMicrotask(() => {shown = runtime.saving;}));
      if (fate) fates.push(fate);
      void runtime.requestMetric(area);await pass(20);expect(shown).toBe(true);
      await pass(12_000);expect(shown).toBe(false);
    }
  });
  it("sends a message to the AI after a save that the server took without an answer", async () => {
    const {runtime, start, fates} = world();
    await start();fates.push({kind: "taken"});void runtime.requestMetric(area);await pass(1000);
    const sent = follow(runtime.requestProposal("GFP 陽性の核だけで群を比べる", "f1"));await pass(30_000);
    expect(sent).toEqual({done: true});
  });
  it("never carries an action out in the workspace that was opened after it", async () => {
    const {runtime, start, fates, specs, saved} = world(), other = {...design as object, groups: [{id: "t", label: "siRNA"}, {id: "c", label: "control"}]};
    specs.set("w2", {version: 4, spec: {channel_assignment_version: 1, target: "nuclei", settings: defaultRuntimeSettings(), processing: null, measurement: null, experiment: other as never}});
    await start();fates.push({kind: "answered_late", ms: 3000});void runtime.requestMetric(area);await pass(300);
    const pressed = follow(runtime.saveExperiment(design));await pass(300);const loaded = runtime.load("w2");await pass(30_000);await loaded;
    expect(saved("w2")).toMatchObject({version: 4, spec: {experiment: other}});expect(pressed.done).toBe(true);expect(pressed.error).toBeTruthy();
  });
  it("saves a measure chosen in the next workspace while the save of the one before is still out", async () => {
    const {runtime, start, fates, measure} = world();
    await start();fates.push({kind: "answered_late", ms: 8000});void runtime.requestMetric(area);await pass(500);const loaded = runtime.load("w2");await pass(3000);
    void runtime.requestMetric(mean);await pass(3000);await loaded;
    expect(measure("w2")).toBe("mean");
  });
});
