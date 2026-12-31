import {ApiError} from "../api";
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it, vi} from "vitest";
import {ConnectedChannelGate} from "@/components/workspace/review/ConnectedChannelGate";
import type {createApiAdapter, ChannelAssignment, Recipe, SavedResult, SelectionEntry} from "./api-adapter";
import {automaticSetup, type SetupField} from "./automatic-setup";
import {nclCellposeDetector} from "./cellpose-settings";
import type {ReviewData} from "./review-preview";
import {createWorkspaceRuntime, defaultRuntimeSettings, runtimeRecipe, type RuntimeSpecification} from "./use-workspace-runtime";

const result = (id: string, field: string): SavedResult => ({revision: id, field, rows: [], masks: {regions: [{id: 1, points: [[1, 1], [3, 1], [3, 3]]}], metadata: {mask_revision_id: id}}, exclusions: []}) as never;
const nuclear = {token: "c4", stain: "DAPI", role: "nuclear" as const, evidence: "user" as const}, stains = (nuclearName = "DAPI"): ChannelAssignment[] => [{channel_id: "c4", stain: nuclearName, role: "nuclear"}, {channel_id: "c5", stain: "NPM1", role: "measure"}];

/** A workspace whose service keeps the stains by groups of images, as the real one does. One image is there: measured, with nucleoli that were
 * found with the researcher's own settings (`measured`), or with candidates that wait to be used. `target`: what is looked for. */
function workspace(measured: boolean, target: "nuclei" | "nucleoli" = "nucleoli") {
  const usual = defaultRuntimeSettings(), settings = {...usual, nucleolarDefinition: {...usual.nucleolarDefinition, marker: "c5", ...(measured ? {source: "ncl" as const, algorithm: "cellpose" as const} : {source: "marker" as const})}};
  const processing = measured ? {version: "1.0.0" as const, nuclei: null, nucleoli: {channel: "c5", detector: {...nclCellposeDetector(), diameter_px: 12, cellprob_threshold: -1}}, signal: null, cells: null} : null;
  const nuclei = runtimeRecipe("nuclei", nuclear, settings, {}, processing), parent = result("rev-nuclei", "f1"), nucleoli = runtimeRecipe("nucleoli", nuclear, settings, {nuclei: {result: parent, recipe: nuclei}}, processing);
  const recipes: Record<string, Recipe> = measured ? {"rev-nuclei": nuclei, "rev-nucleoli": nucleoli} : {}, edited: string[] = [], written: RuntimeSpecification[] = [];
  const names = new Map([["f1", "NPM1"]]);
  let ids = ["f1"], version = 1, groups = [{id: "g1", field_ids: ["f1"], channel_ids: ["c4", "c5"], assignments: stains()}], entries: SelectionEntry[] = [{id: "f1", field_id: "f1", revision_id: null, exclusion_reason: null} as never], records = 1;
  let spec: RuntimeSpecification = {version: 3, spec: {channel_assignment_version: 1, target, settings, processing, measurement: {version: "1.1.0", mode: "raw_intensity"}} as never};
  const runOf = (...of: string[]) => ({id: of.join() === "f1" ? "run-1" : `run-of-${of.join("+")}`, workspace_id: "w", spec_version: 3, target, state: "succeeded", created: 1, updated: 1, steps: of.flatMap(id => ([["nuclei", nuclei], ...(target === "nuclei" ? [] : [["nucleoli", nucleoli]])] as Array<[string, Recipe]>)
    .map(([region, recipe]) => ({field_id: id, target: region, state: "succeeded", revision_id: `cand-${region}${id === "f1" ? "" : `-${id}`}`, job_id: "j", recipe, error: null, background_pending: false})))});
  const adapter = {
    restore: vi.fn(async () => ({record: {id: "w"}, fields: ids.map(id => ({id, workspace_id: "w", metadata: {}, image_info: {shape: [10, 10], channels: [{channel_id: "c4", label: "DAPI", stain: "DAPI"}, {channel_id: "c5", label: names.get(id), stain: names.get(id)}]}})),
      revisions: Object.entries(recipes).map(([id, recipe]) => ({id, state: "succeeded", created: 1, config: {recipe, field_ids: ["f1"]}})), jobs: [], selection: {version: records, entries}})),
    getChannelAssignments: vi.fn(async () => ({version, assignments: [], global_field_ids: [], groups})), isSelectionCurrent: vi.fn(async () => true), selection: () => ({version: records, entries}), warmEngine: vi.fn(async () => undefined), listMessages: vi.fn(async () => []),
    saveChannelAssignments: vi.fn(async (_workspace: string, body: {assignments: ChannelAssignment[]; field_ids: string[]}) => {
      version++;groups = [...groups.map(group => ({...group, field_ids: group.field_ids.filter(id => !body.field_ids.includes(id))})).filter(group => group.field_ids.length), {id: `g${version}`, field_ids: body.field_ids, channel_ids: ["c4", "c5"], assignments: body.assignments}];}),
    editMask: vi.fn(async (_workspace: string, source: SavedResult) => {const own = result(`${source.revision}+edit`, "f1");recipes[own.revision] = nuclei;edited.push(own.revision);return own;}),
    startWorkspaceRun: vi.fn(async (_workspace: string, body: {field_ids: string[]}) => runOf(...body.field_ids)), waitWorkspaceRun: vi.fn(async (_workspace: string, id: string) => runOf(...(id === "run-1" ? ["f1"] : id.slice(7).split("+")))), currentRun: vi.fn(async () => undefined), readResult: vi.fn(async (revision: string, field: string) => result(revision, field)), acceptWorkspaceRun: vi.fn(async () => {}),
  };
  const own = (id: string, channel: string) => groups.find(group => group.field_ids.includes(id))?.assignments.find(value => value.channel_id === channel);
  const loadPreview = vi.fn(async (): Promise<ReviewData> => ({workspaceId: "w", title: "t", channels: [], fields: ids.map(id => ({id, label: id, width: 10, height: 10, channels: [["c4", "DAPI"], ["c5", names.get(id)!]].map(([channel, name]) => ({id: channel, label: own(id, channel)?.stain ?? name, stain: own(id, channel)?.stain ?? name, role: own(id, channel)?.role ?? null})),
    previews: {}, results: id === "f1" && measured ? {nuclei: edited.length ? result(edited.at(-1)!, "f1") : parent, ...(edited.length ? {} : {nucleoli: result("rev-nucleoli", "f1")})} : {}, nuclearChannelId: id === "f1" && measured ? "c4" : undefined}))}) as never);
  const runtime = createWorkspaceRuntime({adapter: adapter as unknown as ReturnType<typeof createApiAdapter>, loadPreview: loadPreview as never, releasePreview: vi.fn(), readSpecification: async () => spec, writeSpecification: async (_id, value) => {written.push(value);spec = {...value, version: spec.version + 1};return spec;}});
  return {runtime, adapter, written, groups: () => groups,
    /** One more image comes, and the screen saves what its names settle (ConnectedWorkspace: setupFields, automaticSetup, applySetup). */
    async come(id: string, {paths = [`${id}.czi`], name = "NPM1"} = {}) {
      ids = [...ids, id];names.set(id, name);entries = [...entries, {id, field_id: id, revision_id: null, exclusion_reason: null} as never];
      await runtime.takeFields();
      const fields = runtime.getSnapshot().data!.fields.map((field): SetupField => ({id: field.id, label: field.label, channels: field.channels as never, paths: field.id === id ? paths : ["Rep1/WT/f1.czi"], nuclearChannelId: field.nuclearChannelId, added: field.id === id}));
      const setup = automaticSetup(fields, runtime.experiment());
      expect(setup).not.toBeNull();await runtime.applySetup(setup!);
      return setup!;
    },
    /** An image is read in another way: a new one stands in its place, with its stains. */
    async read(id: string, next: string) {
      ids = ids.map(one => one === id ? next : one);names.set(next, names.get(id)!);entries = entries.map(entry => entry.field_id === id ? {...entry, id: next, field_id: next} : entry);
      groups = groups.map(group => ({...group, field_ids: group.field_ids.map(one => one === id ? next : one)}));
      await runtime.takeFields();
    },
    /** The service found that the values of an image cannot be compared any more (replacement.py `comparable`). */
    reset(note: string) {spec = {...spec, version: spec.version + 1, threshold_note: note, spec: {...spec.spec, selection: {channel_gate: {method: "batch_otsu"}}, threshold_reset: "values_not_comparable"} as never};},
    /** Something is adopted, or excluded, elsewhere. */
    record(id: string, change: Partial<SelectionEntry>) {records++;entries = entries.map(entry => entry.field_id === id ? {...entry, ...change} : entry);}};
}

describe("an image that comes later", () => {
  it("changes nothing of the others: their results, and the settings that the researcher gave", async () => {
    const {runtime, adapter, come, groups, written} = workspace(true);await runtime.load("w");
    const detector = () => runtime.cellposeSettings("f1", "nucleoli") as {diameter_px: number | null; cellprob_threshold: number};
    expect(runtime.currentResult("f1", "nucleoli")?.revision).toBe("rev-nucleoli");
    await come("f2");
    // Its own stains are saved, and no other image's.
    expect(adapter.saveChannelAssignments.mock.calls.map(([, body]) => body.field_ids)).toEqual([["f2"]]);expect(groups().map(group => group.field_ids)).toEqual([["f1"], ["f2"]]);
    expect(runtime.currentResult("f1", "nucleoli")?.revision).toBe("rev-nucleoli");expect(detector()).toMatchObject({diameter_px: 12, cellprob_threshold: -1});
    await runtime.saveSettings("nucleoli");expect(written.at(-1)!.spec!.processing).toMatchObject({nucleoli: {channel: "c5", detector: {diameter_px: 12}}});
  });
  it("writes no empty settings by itself when its folder is that of a group", async () => {
    const {runtime, come, written} = workspace(true);await runtime.load("w");
    const design = {version: "1.0.0", layout: "pair", control_group_id: "g1", independence_confirmed: false, groups: [{id: "g1", label: "WT"}, {id: "g2", label: "KO"}], runs: [{id: "r1", label: "Rep1", performed_on: null, acquired_on: null}], fields: {f1: {group_id: "g1", run_id: "r1", sample: null, acquired_on: null}}};
    await runtime.saveExperiment(design as never);written.length = 0;
    const setup = await come("f2", {paths: ["Rep1/KO/f2.czi"]});
    expect(setup.design?.fields).toHaveProperty("f2");expect(written.map(value => value.spec!.processing)).toEqual([expect.objectContaining({nucleoli: expect.objectContaining({channel: "c5"})})]);
  });
  it("leaves the outline that was corrected to be taken back", async () => {
    const {runtime, come} = workspace(true);await runtime.load("w");
    await runtime.editMask("f1", "nuclei", "rev-nuclei", "add", [[1, 1], [2, 1], [2, 2]]);expect(runtime.canUndo("f1", "nuclei")).toBe(true);
    await come("f2");expect(runtime.canUndo("f1", "nuclei")).toBe(true);
  });
  it("leaves the outlines that wait to be used, and they are still used in one step", async () => {
    const {runtime, adapter, come} = workspace(false);await runtime.load("w");await runtime.preview("f1", "nucleoli");
    const waiting = () => [runtime.candidateResult("f1", "nuclei")?.revision, runtime.candidateResult("f1", "nucleoli")?.revision, runtime.adoption("nucleoli")];
    const before = [...waiting()];expect(before).toEqual(["cand-nuclei", "cand-nucleoli", {fields: ["f1"], state: "ready", blocking: []}]);
    await come("f2");await runtime.saveExperiment({version: "1.0.0", layout: "single", groups: [{id: "g", label: "A"}], control_group_id: null, independence_confirmed: false} as never);
    expect(waiting()).toEqual(before);
    // Its own outlines are found in a run of their own, and one step uses those of both.
    await runtime.preview("f2", "nucleoli");expect(waiting().slice(0, 2)).toEqual(before.slice(0, 2));
    expect(runtime.adoption("nucleoli")).toEqual({fields: ["f1", "f2"], state: "ready", blocking: []});
    await runtime.acceptRun("nucleoli");expect(adapter.acceptWorkspaceRun.mock.calls).toEqual([["w", "run-1"], ["w", "run-of-f2"]]);
  });
});
describe("a threshold that was put back to automatic", () => {
  const note = "画像の読み方が変わって明るさを比べられないため、入力したしきい値を自動に戻しました。";
  it("is read once the images are exchanged, and why it was stays with the settings that are saved next", async () => {
    const {runtime, come, read, written, reset} = workspace(true);await runtime.load("w");await come("f2");
    expect(runtime.specification().threshold_note).toBeUndefined();
    reset(note);await read("f2", "f2-again");expect(runtime.specification().threshold_note).toBe(note);
    written.length = 0;await runtime.saveExperiment({version: "1.0.0", layout: "single", groups: [{id: "g", label: "A"}], control_group_id: null, independence_confirmed: false} as never);
    expect(written.map(({spec}) => spec)).toEqual([expect.objectContaining({threshold_reset: "values_not_comparable", selection: {channel_gate: {method: "batch_otsu"}}})]);
  });
  it("says so beside the threshold", () => {
    const shown = (own?: string) => renderToStaticMarkup(createElement(ConnectedChannelGate, {adapter: {} as never, workspace: "w", fields: [], channels: [], onClassified: () => {}, note: own}));
    expect(shown(note)).toContain(`<p role="status">${note}</p>`);expect(shown()).not.toContain(note);
  });
});
describe("outlines that wait to be used", () => {
  it("stay when something is adopted of another image, and are out of date when it is of their own", async () => {
    const {runtime, come, record} = workspace(false);await runtime.load("w");await runtime.preview("f1", "nucleoli");await come("f2");
    record("f2", {exclusion_reason: "out of focus"});expect(runtime.adoption("nucleoli")?.state).toBe("ready");
    record("f1", {revision_id: "adopted elsewhere"});expect(runtime.adoption("nucleoli")?.state).toBe("changed");
  });
  it("are used without those that are out of date", async () => {
    const {runtime, adapter, come, record} = workspace(false);await runtime.load("w");await runtime.preview("f1", "nucleoli");await come("f2");await runtime.preview("f2", "nucleoli");
    record("f2", {revision_id: "adopted elsewhere"});expect(runtime.adoption("nucleoli")).toEqual({fields: ["f1"], state: "ready", blocking: []});
    await runtime.acceptRun("nucleoli");expect(adapter.acceptWorkspaceRun.mock.calls).toEqual([["w", "run-1"]]);
  });
  it("are looked for again with an image of their run that was read in another way: the service adopts a run whole", async () => {
    const {runtime, adapter, come, read} = workspace(false, "nuclei");await runtime.load("w");await come("f2");await runtime.detectNuclei(["f1", "f2"]);
    expect(runtime.adoption("nuclei")).toMatchObject({fields: ["f1", "f2"], state: "ready"});
    await read("f2", "f2-again");expect(runtime.candidateResult("f1", "nuclei")).toBeDefined();expect(runtime.adoption("nuclei")).toMatchObject({fields: ["f1"], state: "changed"});
    // Only the new image is asked for; the other one of the run goes with it, and nothing is left behind.
    await runtime.detectNuclei(["f2-again"]);expect(adapter.startWorkspaceRun.mock.calls.map(([, body]) => body.field_ids)).toEqual([["f1", "f2"], ["f1", "f2-again"]]);
    expect(runtime.adoption("nuclei")).toEqual({fields: ["f1", "f2-again"], state: "ready", blocking: []});
    await runtime.acceptRun("nuclei");expect(adapter.acceptWorkspaceRun.mock.calls).toEqual([["w", "run-of-f1+f2-again"]]);
  });
  it("are used after what was changed elsewhere is read: once, by itself, and without a code on the screen", async () => {
    const {runtime, adapter} = workspace(false);await runtime.load("w");await runtime.preview("f1", "nucleoli");
    const reads = adapter.restore.mock.calls.length;
    adapter.acceptWorkspaceRun.mockRejectedValueOnce(new ApiError("channel_assignments_changed", 409) as never);
    await runtime.acceptRun("nucleoli");
    expect(adapter.acceptWorkspaceRun).toHaveBeenCalledTimes(2);expect(adapter.restore.mock.calls.length).toBeGreaterThan(reads);expect(runtime.getSnapshot().error).toBe("");
    await runtime.preview("f1", "nucleoli");adapter.acceptWorkspaceRun.mockReset();
    adapter.acceptWorkspaceRun.mockRejectedValue(new ApiError("channel_assignments_changed", 409) as never);
    await expect(runtime.acceptRun("nucleoli")).rejects.toThrow("もう一度操作してください");
    expect(adapter.acceptWorkspaceRun).toHaveBeenCalledTimes(2);expect(runtime.getSnapshot().error).not.toContain("channel_assignments");
  });
  it("are not used when what is found now is not what the screen showed: that is shown first", async () => {
    const {runtime, adapter} = workspace(false);await runtime.load("w");await runtime.preview("f1", "nucleoli");
    adapter.acceptWorkspaceRun.mockRejectedValueOnce(new ApiError("channel_assignments_changed", 409) as never);
    const run = await adapter.startWorkspaceRun("w", {field_ids: ["f1"]}), again = {...run, id: "run-again", steps: run.steps.map(step => ({...step, revision_id: `${step.revision_id}-again`}))};
    adapter.startWorkspaceRun.mockResolvedValue(again);adapter.waitWorkspaceRun.mockResolvedValue(again);
    adapter.readResult.mockImplementation(async (revision: string, field: string) => ({...result(revision, field), masks: {regions: [{id: 1, points: [[0, 0], [9, 0], [9, 9]]}], metadata: {mask_revision_id: "another"}}}) as never);
    await expect(runtime.acceptRun("nucleoli")).rejects.toThrow("いまの輪郭を確かめてください");
    expect(adapter.acceptWorkspaceRun).toHaveBeenCalledTimes(1);expect(runtime.candidateResult("f1", "nucleoli")?.masks.metadata.mask_revision_id).toBe("another");
    // What the researcher sees now is used at the next press.
    await runtime.acceptRun("nucleoli");expect(adapter.acceptWorkspaceRun).toHaveBeenCalledTimes(2);
  });
  it("go when the stains of their own image become others", async () => {
    const {runtime} = workspace(false);await runtime.load("w");await runtime.preview("f1", "nucleoli");
    await runtime.saveAssignments(stains("Hoechst"), "f1");
    expect(runtime.candidateResult("f1", "nucleoli")).toBeUndefined();expect(runtime.adoption("nucleoli")).toBeNull();
  });
});
describe("stains that the researcher changes", () => {
  it("are those of the images that were stained alike, and cost no other image anything", async () => {
    const {runtime, adapter, come} = workspace(true);await runtime.load("w");await come("f2", {name: "FBL"});await come("f3", {name: "FBL"});
    await runtime.editMask("f1", "nuclei", "rev-nuclei", "add", [[1, 1], [2, 1], [2, 2]]);adapter.saveChannelAssignments.mockClear();
    await runtime.saveAssignments(stains("Hoechst"), "f2");
    expect(adapter.saveChannelAssignments.mock.calls[0][1].field_ids).toEqual(["f2", "f3"]);
    expect(runtime.canUndo("f1", "nuclei")).toBe(true);expect(runtime.getSnapshot().processing?.nucleoli?.channel).toBe("c5");
    // Of the image itself, nothing that was made with the old stains is taken for current: also not the settings, once no image keeps them.
    await runtime.saveAssignments(stains("Hoechst"), "f1");
    expect(runtime.canUndo("f1", "nuclei")).toBe(false);
  });
  it("are saved for the images that an answer was given for, and for no other", async () => {
    const {runtime, adapter, come} = workspace(true);await runtime.load("w");await come("f2", {name: "FBL"});await come("f3", {name: "FBL"});await come("f4", {name: "FBL"});adapter.saveChannelAssignments.mockClear();
    await runtime.saveAssignments(stains("Hoechst"), ["f2", "f4"]);
    expect(adapter.saveChannelAssignments.mock.calls.map(([, body]) => body.field_ids)).toEqual([["f2", "f4"]]);
  });
  it("are not those of an image that was left out, which is not counted either", async () => {
    const {runtime, adapter, come} = workspace(true);await runtime.load("w");await come("f2", {name: "FBL"});await come("f3", {name: "FBL"});await come("f4", {name: "FBL"});
    Object.assign(adapter, {excludeField: async () => undefined});await runtime.excludeField("f4", "ピントが合わない");adapter.saveChannelAssignments.mockClear();
    expect([runtime.stainedAlike("f2"), runtime.stainedAlike("f3")]).toEqual([2, 2]);
    await runtime.saveAssignments(stains("Hoechst"), "f2");
    expect(adapter.saveChannelAssignments.mock.calls.map(([, body]) => body.field_ids)).toEqual([["f2", "f3"]]);
    // Its own stains can be named all the same, for when it is taken back.
    await runtime.saveAssignments(stains("DRAQ5"), "f4");
    expect(adapter.saveChannelAssignments.mock.calls.at(-1)![1].field_ids).toEqual(["f4"]);
  });
  it("can be those of one image alone", async () => {
    const {runtime, adapter, come} = workspace(true);await runtime.load("w");await come("f2", {name: "FBL"});await come("f3", {name: "FBL"});adapter.saveChannelAssignments.mockClear();
    expect([runtime.stainedAlike("f1"), runtime.stainedAlike("f2")]).toEqual([1, 2]);
    await runtime.saveAssignments(stains("Hoechst"), "f2", true);
    expect(adapter.saveChannelAssignments.mock.calls.map(([, body]) => body.field_ids)).toEqual([["f2"]]);
    expect([runtime.stainedAlike("f2"), runtime.stainedAlike("f3")]).toEqual([1, 1]);
  });
  it("are shown beside a run that is picked up again after the page was opened", async () => {
    const {runtime, adapter, read} = workspace(false, "nuclei"), run = await adapter.startWorkspaceRun("w", {field_ids: ["f1"]}), underWay = {...run, state: "running"};
    let end!: () => void;
    const ended = new Promise<void>(done => {end = done;});
    Object.assign(adapter, {currentRun: async () => underWay, waitWorkspaceRun: async (_workspace: string, _id: string, tell: (run: unknown) => void) => {tell(underWay);await ended;return run;}});
    const opened = runtime.load("w");
    await vi.waitFor(() => expect(runtime.getSnapshot().operation).toContain("再開中"));
    await read("f1", "f9");
    expect(runtime.getSnapshot().data!.fields.map(({id}) => id)).toEqual(["f9"]);
    expect(runtime.getSnapshot().operation).toContain("再開中");
    end();await opened;
  });
  it("reset the settings of the detection when every image is stained otherwise", async () => {
    const {runtime} = workspace(true);await runtime.load("w");
    await runtime.saveAssignments(stains("Hoechst"), "f1");expect(runtime.getSnapshot().processing).toBeNull();
  });
});
