/** A correction of the outlines, as one request (K13-3) and as before. The API is a small one in memory with one image that is corrected and
 * one that is not: it knows both ways, answers as the real one does (region_corrections.py), and keeps what was asked. Its outlines are
 * made-up triangles: what is tested is which requests are sent and what is on screen after them, not a measurement. */
import {beforeEach, describe, expect, it, vi} from "vitest";
const api = vi.hoisted(() => ({request: vi.fn(), post: vi.fn(), preview: vi.fn()}));
vi.mock("../api", async original => ({...await original<typeof import("../api")>(), API_CONFIGURED: true, request: api.request, post: api.post, fetchPrivateResponse: api.preview}));
import {ApiError} from "../api";
import type {Point} from "../types";
import {createApiAdapter, type Recipe, type SavedResult, type SelectionEntry} from "./api-adapter";
import {outlinesOf} from "./corrections";
import type {ReviewTarget} from "./review-preview";
import {createWorkspaceRuntime, defaultRuntimeSettings, runtimeRecipe} from "./use-workspace-runtime";

type Outline = {id: number; points: Point[]};
type Revision = {id: string; field: string; target: ReviewTarget; recipe: Recipe; outlines: Outline[]; excluded: Array<{field_id: string; region_id: number; reason: string}>};
type Change = {field_id: string; operation: string; ids: number[]; polygon: Point[]; reason?: string; selection_version: number; channel_assignment_version: number; expected_mask_revision_id: string};
const triangle = (x: number): Point[] => [[x, 1], [x + 3, 1], [x + 3, 4]];
const drawn = triangle(40), channels = [{channel_id: "c1", label: "DAPI", stain: "DAPI"}, {channel_id: "c2", label: "NCL", stain: "NCL"}];
const stain = {token: "c1", stain: "DAPI", role: "nuclear", evidence: "user"} as const, settings = defaultRuntimeSettings();
/** The recipes that the settings make, so that the results are those that the screen looks for. */
const nuclei = runtimeRecipe("nuclei", stain, settings, {}, null), cells = runtimeRecipe("cell", stain, settings, {}, null);
const used = (revision: string, recipe: Recipe) => ({result: {revision} as SavedResult, recipe});
const compartment = (target: "nucleoli" | "nucleoplasm", nuclear: string, nucleoli?: string) => {
  const inside = runtimeRecipe("nucleoli", stain, settings, {nuclei: used(nuclear, nuclei)}, null);
  return target === "nucleoli" ? inside : runtimeRecipe("nucleoplasm", stain, settings, {nuclei: used(nuclear, nuclei), nucleoli: used(nucleoli!, inside)}, null);
};

/** `corrections`: what the session says; undefined as an API that does not know the way. */
function service(corrections?: boolean) {
  const revisions = new Map<string, Revision>(), jobs = new Map<string, string>(), log: string[] = [];
  let serial = 0, selection: {version: number; entries: SelectionEntry[]}, stains = 1;
  const outlines = (...ids: number[]): Outline[] => ids.map(id => ({id, points: triangle(id * 4)}));
  const save = (value: Omit<Revision, "id">, id = `made-${++serial}`) => {revisions.set(id, {...value, id});return revisions.get(id)!;};
  for (const [field, of] of [["f1", "a"], ["f2", "b"]]) {
    const own = {field, excluded: []};
    save({...own, target: "nuclei", recipe: nuclei, outlines: outlines(1, 2, 3)}, `${of}-nuclei`);
    save({...own, target: "nucleoli", recipe: compartment("nucleoli", `${of}-nuclei`), outlines: outlines(1, 2, 3)}, `${of}-nucleoli`);
    save({...own, target: "nucleoplasm", recipe: compartment("nucleoplasm", `${of}-nuclei`, `${of}-nucleoli`), outlines: outlines(1, 2, 3)}, `${of}-nucleoplasm`);
    save({...own, target: "cell", recipe: cells, outlines: outlines(1, 2, 3)}, `${of}-cell`);
  }
  selection = {version: 5, entries: [["f1", "a"], ["f2", "b"]].map(([id, of]) => ({id, field_id: id, revision_id: `${of}-nuclei`, exclusion_reason: null,
    target_revisions: {nuclei: `${of}-nuclei`, nucleoli: `${of}-nucleoli`, nucleoplasm: `${of}-nucleoplasm`, cell: `${of}-cell`}}))};
  const report = (one: Revision) => ({revision_id: one.id, protocol_version: "3.0.0", field_failures: [], exclusions: one.excluded,
    field_tables: {[one.field]: {rows: [...new Set(one.outlines.map(({id}) => id))].flatMap(region_id => channels.map(({channel_id}) => ({region_id, channel_id, area_px: one.outlines.filter(({id}) => id === region_id).length * 5, area_um2: null, mean: region_id, median: 1, integrated: 3}))),
      channel_provenance: [{channel: {channel_id: "c1"}}]}}});
  const config = ({recipe}: Revision) => ({recipe, measurement: {version: "1.1.0", mode: "raw_intensity"}, backgrounds: {}, confirmed_channel_ids: []});
  const mask = (one: Revision) => ({mask_revision_id: `mask-${one.id}`});
  function changed(before: Revision, {operation, ids, polygon, reason}: Change): Revision {
    const rest = before.outlines.filter(({id}) => !ids.includes(id)), next = Math.max(...before.outlines.map(({id}) => id)) + 1;
    const made: Record<string, Outline[]> = {add: [...before.outlines, {id: next, points: polygon}], replace: [...rest, {id: ids[0], points: polygon}], split: [...rest, {id: ids[0], points: triangle(60)}, {id: next, points: polygon}],
      // A region can have several outlines.
      merge: [...rest, ...before.outlines.filter(({id}) => ids.includes(id)).map(({points}) => ({id: Math.min(...ids), points}))], delete: rest, exclude: before.outlines};
    return save({...before, outlines: made[operation].sort((one, other) => one.id - other.id), excluded: operation === "exclude" ? [...before.excluded, {field_id: before.field, region_id: ids[0], reason: reason!}] : before.excluded});
  }
  /** What else is adopted once this is (update_target_adoption). */
  function adopt(entry: SelectionEntry, one: Revision, plasm?: Revision) {
    const used = {...entry.target_revisions};
    if (one.target === "nuclei") delete used.nucleoli;
    if (one.target === "nuclei" || one.target === "nucleoli") delete used.nucleoplasm;
    used[one.target] = one.id;if (plasm) used.nucleoplasm = plasm.id;
    entry.target_revisions = used;entry.revision_id = one.id;
  }
  const refuse = (code: string, status = 409) => {throw new ApiError(code, status);};
  function correct(rid: string, change: Change) {
    const before = revisions.get(rid)!, entry = selection.entries.find(({field_id}) => field_id === before.field)!;
    if (change.selection_version !== selection.version || !Object.values(entry.target_revisions!).includes(rid)) refuse("workspace_selection_changed");
    if (change.channel_assignment_version !== stains) refuse("channel_assignments_changed");
    expect(change.expected_mask_revision_id).toBe(mask(before).mask_revision_id);
    const one = changed(before, change), was = {...entry.target_revisions}, old = one.target === "nucleoli" ? revisions.get(was.nucleoplasm ?? "") : undefined;
    const plasm = old && save({...old, recipe: compartment("nucleoplasm", was.nuclei!, one.id), outlines: old.outlines.map(outline => outline.id === 1 ? {id: 1, points: triangle(70)} : outline)});
    adopt(entry, one, plasm);selection = {...selection, version: selection.version + 1};
    const said = (from: Revision, to: Revision) => {const same = (id: number) => JSON.stringify(from.outlines.filter(value => value.id === id)) === JSON.stringify(to.outlines.filter(value => value.id === id)), there = new Set(to.outlines.map(({id}) => id));
      return {target: to.target, revision_id: to.id, report: report(to), config: config(to), masks: {changed: to.outlines.filter(({id}) => !same(id)), removed_ids: [...new Set(from.outlines.map(({id}) => id))].filter(id => !there.has(id)), metadata: mask(to)}};};
    return {results: [said(before, one), ...(plasm ? [said(old!, plasm)] : [])], selection, dropped: Object.entries(was).filter(([target]) => !(target in entry.target_revisions!)).map(([target, revision_id]) => ({target, revision_id}))};
  }
  const read = (path: string): unknown => {
    const {pathname, searchParams} = new URL(path, "http://api"), at = pathname.replace("/v1/workspaces/w", "");
    if (pathname === "/v1/session") return {authenticated: true, ...(corrections === undefined ? {} : {corrections})};
    if (at === "") return {id: "w", title: "one"};
    if (at === "/region-fields") return ["f1", "f2"].map(id => ({id, workspace_id: "w", display_name: id, metadata: {}, image_info: {shape: [80, 80], channels, inputs: {}}}));
    if (at === "/selection") return selection;
    if (at === "/adopted-results") return selection.entries.flatMap(entry => Object.values(entry.target_revisions!).map(id => {const one = revisions.get(id)!;
      return {field_id: one.field, revision_id: id, protocol_version: "3.0.0", exclusions: one.excluded, ...config(one), mask_revision_id: mask(one).mask_revision_id, regions: new Set(one.outlines.map(outline => outline.id)).size, channels: ["c1", "c2"], saturated: [], channel_provenance: [], stains: {c1: "DAPI", c2: "NCL"}, failure: null};}));
    if (at === "/channel-assignments") return {version: stains, assignments: [{channel_id: "c1", stain: "DAPI", role: "nuclear"}, {channel_id: "c2", stain: "NCL", role: "measure"}]};
    if (at === "/field-links") return {version: 0, entries: []};
    if (at === "/analysis-spec") return {version: 1, spec: null};
    if (at === "/messages" || at === "/assistant-messages") return {messages: []};
    if (at === "/runs/current") return null;
    const job = /^\/v1\/jobs\/([^/]+)$/.exec(pathname);if (job) return {id: job[1], state: "succeeded", revision_id: jobs.get(job[1])};
    const result = /^\/v1\/revisions\/([^/]+)\/region-result$/.exec(pathname);
    if (result) {const one = revisions.get(result[1])!;expect(searchParams.get("field_id")).toBe(one.field);return {report: report(one), masks: {regions: one.outlines, metadata: mask(one)}, config: config(one)};}
    throw new Error(`not in this API: ${path}`);
  };
  const write = (path: string, body: unknown): unknown => {
    const revision = /^\/v1\/revisions\/([^/]+)\/([a-z-]+)$/.exec(path);
    if (path === "/v1/workspaces/w/current") return {};
    if (path === "/v1/workspaces/w/selection") {
      const wanted = body as typeof selection;if (wanted.version !== selection.version) refuse("workspace_selection_changed");
      for (const entry of wanted.entries) {
        const own = selection.entries.find(({id}) => id === entry.id)!, target = revisions.get(entry.revision_id!)!.target, used: Record<string, string> = {...entry.target_revisions, [target]: entry.revision_id!};
        // What was made from another nucleus or nucleolus is let go (update_target_adoption).
        const from = (child: string) => used[child] ? revisions.get(used[child])!.recipe as Recipe & {nuclear_revision_id?: string; nucleolar_revision_id?: string} : undefined;
        for (const child of ["nucleoli", "nucleoplasm"]) if (from(child) && from(child)!.nuclear_revision_id !== used.nuclei) delete used[child];
        if (from("nucleoplasm") && from("nucleoplasm")!.nucleolar_revision_id !== used.nucleoli) delete used.nucleoplasm;
        own.target_revisions = used;own.revision_id = entry.revision_id;own.exclusion_reason = entry.exclusion_reason;
      }
      return selection = {...selection, version: selection.version + 1};
    }
    if (revision?.[2] === "region-corrections") return correct(revision[1], body as Change);
    const before = revisions.get(revision![1])!, asked = body as Change & {exclusions: Array<{region_id: number; reason: string}>};
    const one = changed(before, revision![2] === "region-edits" ? asked : {...asked, operation: "exclude", ids: [asked.exclusions.at(-1)!.region_id], polygon: [], reason: asked.exclusions.at(-1)!.reason});
    jobs.set(`job-${one.id}`, one.id);return {job_id: `job-${one.id}`, revision_id: one.id};
  };
  api.request.mockImplementation(async (path: string) => {log.push(`GET ${path}`);return structuredClone(read(path));});
  api.post.mockImplementation(async (path: string, body: unknown) => {log.push(`POST ${path}`);return structuredClone(write(path, structuredClone(body)));});
  return {log, revisions, selection: () => selection, elsewhere: () => {selection = {...selection, version: selection.version + 1};}, stained: () => {stains++;}};
}
let made = 0;
beforeEach(() => {
  vi.clearAllMocks();made = 0;
  vi.stubGlobal("URL", Object.assign(URL, {createObjectURL: () => `blob:${made++}`, revokeObjectURL: vi.fn()}));
  api.preview.mockImplementation(async () => new Response(new Blob(["png"]), {status: 200}));
});
const waits = vi.fn(async () => {});
const open = async () => {const runtime = createWorkspaceRuntime({adapter: createApiAdapter({wait: waits})});runtime.showFields(["f1"]);await runtime.load("w");await quiet();return runtime;};
/** Lets what was started in the background finish. */
const quiet = () => vi.waitFor(async () => {const count = api.request.mock.calls.length + api.preview.mock.calls.length;await new Promise(resolve => setTimeout(resolve, 3));expect(api.request.mock.calls.length + api.preview.mock.calls.length).toBe(count);});
type Runtime = Awaited<ReturnType<typeof open>>;
const revisionOf = (runtime: Runtime, target: ReviewTarget) => runtime.currentResult("f1", target)!.revision;
const edit = {
  add: (runtime: Runtime, target: ReviewTarget) => runtime.editMask("f1", target, revisionOf(runtime, target), "add", drawn),
  replace: (runtime: Runtime, target: ReviewTarget) => runtime.editMask("f1", target, revisionOf(runtime, target), "replace", drawn, 2),
  split: (runtime: Runtime, target: ReviewTarget) => runtime.editMask("f1", target, revisionOf(runtime, target), "split", drawn, 2),
  merge: (runtime: Runtime, target: ReviewTarget) => runtime.editMask("f1", target, revisionOf(runtime, target), "merge", [], 2, [2, 3]),
  delete: (runtime: Runtime, target: ReviewTarget) => runtime.correct("f1", target, revisionOf(runtime, target), "delete", 2),
  exclude: (runtime: Runtime, target: ReviewTarget) => runtime.correct("f1", target, revisionOf(runtime, target), "exclude", 2),
};
type Operation = keyof typeof edit;
/** What the screen draws of the images: everything but the addresses of the pictures, which a reading keeps. */
const shown = (runtime: Runtime) => structuredClone(runtime.getSnapshot().data!.fields);
/** The outlines and numbers of the field, without the names of the revisions, which differ between two services. */
const numbers = (runtime: Runtime) => Object.fromEntries((["nuclei", "nucleoli", "nucleoplasm", "cell"] as const).map(target => {const one = runtime.currentResult("f1", target);return [target, one && {rows: one.rows, regions: one.masks.regions, excluded: one.exclusions}];}));

describe("a correction as one request (K13-3)", () => {
  for (const target of ["nuclei", "nucleoli", "nucleoplasm", "cell"] as const) for (const operation of Object.keys(edit) as Operation[]) {
    if (target === "nucleoplasm" && operation !== "exclude") continue;
    it(`shows ${operation} of ${target} as a new reading of the workspace shows it`, async () => {
      const {log} = service(true), runtime = await open();log.length = 0;
      await edit[operation](runtime, target);await quiet();
      expect(log).toHaveLength(1);expect(log[0]).toMatch(/^POST \/v1\/revisions\/a-\w+\/region-corrections$/);
      const now = shown(runtime);
      expect(runtime.getSnapshot()).toMatchObject({busy: false, error: "", correcting: "", operation: ""});
      const fresh = createWorkspaceRuntime({adapter: createApiAdapter()});fresh.showFields(["f1"]);await fresh.load("w");await quiet();
      const pictures = ({previews: _own, listImages: _list, ...field}: (typeof now)[number]) => {void _own;void _list;return field;};
      expect(now.map(pictures)).toEqual(shown(fresh).map(pictures));
      expect(now[0].previews).toMatchObject({c1: expect.stringMatching(/^blob:/), c2: expect.stringMatching(/^blob:/)});
    });
    it(`gives the same outlines and numbers for ${operation} of ${target} as the way before`, async () => {
      service(true);const one = await open();await edit[operation](one, target);const now = numbers(one);
      service(false);const other = await open();await edit[operation](other, target);await quiet();const before = numbers(other);
      // Before, corrected nucleoli left the nucleoplasm unmeasured; now it is made again from them.
      if (target === "nucleoli") {expect(before.nucleoplasm).toBeUndefined();expect(now.nucleoplasm).toBeDefined();delete now.nucleoplasm;delete before.nucleoplasm;}
      expect(now).toEqual(before);
    });
  }
  it("keeps the outlines that did not change as the same objects", async () => {
    service(true);const runtime = await open(), before = runtime.currentResult("f1", "nuclei")!.masks.regions;
    await edit.replace(runtime, "nuclei");const after = runtime.currentResult("f1", "nuclei")!.masks.regions;
    expect(after.map(({id}) => id)).toEqual([1, 2, 3]);expect(after[0]).toBe(before[0]);expect(after[2]).toBe(before[2]);expect(after[1].points).toEqual(drawn);
  });
  it("says while it is sent which image has numbers of the outlines before", async () => {
    service(true);const runtime = await open(), said: string[] = [];
    runtime.subscribe(() => {const {busy, correcting} = runtime.getSnapshot();said.push(`${busy} ${correcting}`);});
    await edit.add(runtime, "nuclei");expect([...new Set(said)]).toEqual(["false ", "true f1"]);expect(said.at(-1)).toBe("false ");
  });
  it("goes back and forth with one request each, in the order of the corrections", async () => {
    const {log} = service(true), runtime = await open();
    await edit.add(runtime, "nuclei");const first = numbers(runtime);await edit.delete(runtime, "nuclei");const second = numbers(runtime);log.length = 0;
    await runtime.undo("f1", "nuclei");expect(numbers(runtime)).toEqual(first);
    await runtime.undo("f1", "nuclei");expect(revisionOf(runtime, "nuclei")).toBe("a-nuclei");expect(runtime.canUndo("f1", "nuclei")).toBe(false);
    // The nucleoli and nucleoplasm of these nuclei were let go by the correction, and come back with them.
    expect((["nucleoli", "nucleoplasm", "cell"] as const).map(target => runtime.currentResult("f1", target)?.revision)).toEqual(["a-nucleoli", "a-nucleoplasm", "a-cell"]);
    await runtime.redo("f1", "nuclei");await runtime.redo("f1", "nuclei");expect(numbers(runtime)).toEqual(second);expect(runtime.canRedo("f1", "nuclei")).toBe(false);
    await quiet();expect(log).toEqual(Array(4).fill("POST /v1/workspaces/w/selection"));
    const now = shown(runtime);await runtime.reload();expect(shown(runtime)).toEqual(now);
  });
  it.each(["nuclei", "nucleoli", "nucleoplasm", "cell"] as const)("gives back with an undo, and again with a redo, all that was there: %s", async target => {
    const {log} = service(true), runtime = await open(), all = ["nuclei", "nucleoli", "nucleoplasm", "cell"] as const, there = () => all.map(one => runtime.currentResult("f1", one)?.revision);
    const before = there(), first = numbers(runtime);await edit.exclude(runtime, target);const after = there(), second = numbers(runtime);expect(after).not.toEqual(before);log.length = 0;
    await runtime.undo("f1", target);expect(there()).toEqual(before);expect(numbers(runtime)).toEqual(first);
    await runtime.redo("f1", target);expect(there()).toEqual(after);expect(numbers(runtime)).toEqual(second);
    await runtime.undo("f1", target);await quiet();expect(log).toEqual(Array(3).fill("POST /v1/workspaces/w/selection"));
    // As it is saved.
    const now = shown(runtime);await runtime.reload();expect(there()).toEqual(before);expect(shown(runtime)).toEqual(now);
  });
  it("names the regions that change, and their new outlines, while a correction, an undo or a redo is saved", async () => {
    service(true);const runtime = await open(), seen: unknown[] = [];
    runtime.subscribe(() => {const {changing} = runtime.getSnapshot();if (changing && seen.at(-1) !== changing) seen.push(changing);});
    const was = triangle(8);
    await edit.replace(runtime, "nuclei");await runtime.undo("f1", "nuclei");await runtime.redo("f1", "nuclei");await edit.delete(runtime, "nuclei");await runtime.undo("f1", "nuclei");
    expect(seen).toEqual([{target: "nuclei", ids: [2], outlines: [drawn]}, {target: "nuclei", ids: [2], outlines: [was]}, {target: "nuclei", ids: [2], outlines: [drawn]}, {target: "nuclei", ids: [2], outlines: []}, {target: "nuclei", ids: [], outlines: [drawn]}]);
    expect(runtime.getSnapshot().changing).toBeNull();
  });
  it("does not take its own correction for a change of another tab when the look at what is saved is late", async () => {
    const saved = service(true), runtime = await open(), answered = api.request.getMockImplementation()!;
    let go = () => {};const held = new Promise<void>(resolve => {go = resolve;});
    // Read before the correction was saved, and there after it.
    api.request.mockImplementation(async (path: string) => {const value = await answered(path);if (path.endsWith("/selection")) await held;return value;});
    const looked = runtime.lookAgain();await edit.add(runtime, "nuclei");go();expect(await looked).toBe(false);
    expect(runtime.canUndo("f1", "nuclei")).toBe(true);
    api.request.mockImplementation(answered);saved.elsewhere();expect(await runtime.lookAgain()).toBe(true);
  });
  it("takes one at a time: a second one that starts meanwhile is refused, and nothing of it is sent", async () => {
    const {log} = service(true), runtime = await open();log.length = 0;
    const first = edit.add(runtime, "nuclei");await expect(edit.delete(runtime, "nuclei")).rejects.toThrow("現在の処理");await first;
    expect(log).toHaveLength(1);expect(runtime.currentResult("f1", "nuclei")!.masks.regions.map(({id}) => id)).toEqual([1, 2, 3, 4]);
  });
  it.each([["no answer comes", new TypeError("Failed to fetch")], ["the service is busy", new ApiError("busy_try_again", 503)]])("sends the very same request once more when %s", async (_when, failure) => {
    const {log} = service(true), runtime = await open(), answered = api.post.getMockImplementation()!;log.length = 0;waits.mockClear();
    api.post.mockImplementationOnce(async () => {throw failure;});
    await edit.add(runtime, "nuclei");
    const sent = api.post.mock.calls;expect(sent).toHaveLength(2);expect(sent[1]).toEqual(sent[0]);expect(waits).toHaveBeenCalledTimes(1);expect(runtime.getSnapshot().error).toBe("");
    // Twice without an answer: it is said, and what was on screen stays.
    const before = shown(runtime);api.post.mockImplementation(async () => {throw failure;});
    await expect(edit.add(runtime, "nuclei")).rejects.toBe(failure);
    expect(shown(runtime)).toEqual(before);expect(runtime.getSnapshot()).toMatchObject({busy: false, correcting: ""});expect(runtime.getSnapshot().error).toBeTruthy();
    if (failure instanceof ApiError) expect(runtime.getSnapshot().error).toBe("混み合っています。少し待ってから、もう一度試してください。");
    api.post.mockImplementation(answered);await edit.add(runtime, "nuclei");expect(runtime.currentResult("f1", "nuclei")!.masks.regions).toHaveLength(5);
  });
  it.each(["the outlines", "the stains"])("asks to read again where %s were changed elsewhere, and shows nothing of the correction", async what => {
    const saved = service(true), runtime = await open(), before = shown(runtime);
    if (what === "the outlines") saved.elsewhere();else saved.stained();
    await expect(edit.add(runtime, "nuclei")).rejects.toThrow("保存されている内容が、画面に出ているものと違います。再読み込みしてください。");
    expect(shown(runtime)).toEqual(before);expect(runtime.canUndo("f1", "nuclei")).toBe(false);
    await runtime.reload();await edit.add(runtime, "nuclei");expect(runtime.currentResult("f1", "nuclei")!.masks.regions).toHaveLength(4);
  });
  const drawing = (runtime: Runtime, more: object = {}, target: ReviewTarget = "nuclei") => {const {ids, ...own} = {operation: "add" as const, polygon: drawn, merged: [], ids: [] as number[], ...more};
    return {...own, on: outlinesOf(runtime.currentResult("f1", target)!.masks.regions, ids)};};
  const list = (runtime: Runtime) => runtime.getSnapshot().drawings.map(({operation, state, reason}) => [operation, state, reason]);
  it("saves what is drawn while another one is saved in its turn, over the outlines that are there then", async () => {
    const {log} = service(true), runtime = await open();log.length = 0;
    runtime.saveDrawing("f1", "nuclei", drawing(runtime));runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "replace", region: 2, ids: [2], polygon: triangle(50)}));runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "delete", region: 3, ids: [3], polygon: []}));
    expect(list(runtime).map(([operation]) => operation)).toEqual(["add", "replace", "delete"]);expect(runtime.updating("f1")).toBe(true);expect(runtime.unfinished()).toBe(true);
    await vi.waitFor(() => expect(list(runtime)).toEqual([]));await quiet();
    expect(log).toHaveLength(3);expect(runtime.currentResult("f1", "nuclei")!.masks.regions).toEqual([{id: 1, points: triangle(4)}, {id: 2, points: triangle(50)}, {id: 4, points: drawn}]);
    expect(runtime.unfinished()).toBe(false);for (let left = 3; left--;) await runtime.undo("f1", "nuclei");expect(revisionOf(runtime, "nuclei")).toBe("a-nuclei");
  });
  it("keeps a refused drawing with its reason and nowhere else, and saves the next one all the same", async () => {
    service(true);const runtime = await open(), answered = api.post.getMockImplementation()!;
    api.post.mockImplementationOnce(async () => {throw new ApiError("region_background_overlaps_measured_regions", 422);});
    runtime.saveDrawing("f1", "nuclei", drawing(runtime));runtime.saveDrawing("f1", "nuclei", drawing(runtime, {polygon: triangle(50)}));
    await vi.waitFor(() => expect(list(runtime)).toEqual([["add", "refused", expect.stringContaining("重なります")]]));
    expect(runtime.getSnapshot()).toMatchObject({error: "", busy: false});expect(runtime.currentResult("f1", "nuclei")!.masks.regions.at(-1)!.points).toEqual(triangle(50));
    expect(runtime.getSnapshot().drawings[0]).toMatchObject({polygon: drawn, reload: false, field: "f1", target: "nuclei"});expect(runtime.unfinished()).toBe(true);expect(runtime.updating("f1")).toBe(false);
    runtime.dropDrawing(runtime.getSnapshot().drawings[0].id);expect(list(runtime)).toEqual([]);expect(runtime.unfinished()).toBe(false);void answered;
  });
  it("offers to read again only where something was changed elsewhere, and the drawing is there after it", async () => {
    const saved = service(true), runtime = await open();saved.elsewhere();
    runtime.saveDrawing("f1", "nuclei", drawing(runtime));await vi.waitFor(() => expect(list(runtime)[0]?.[1]).toBe("refused"));
    expect(runtime.getSnapshot().drawings[0]).toMatchObject({reload: true, reason: "保存されている内容が、画面と違います。"});
    await runtime.reload();expect(runtime.getSnapshot().drawings).toEqual([expect.objectContaining({state: "refused", reload: false, reason: "", polygon: drawn})]);
  });
  it("does every undo and redo that was pressed, in turn, and no more than there are", async () => {
    const {log} = service(true), runtime = await open(), all = [revisionOf(runtime, "nuclei")];
    for (let more = 3; more--;) {await edit.add(runtime, "nuclei");all.push(revisionOf(runtime, "nuclei"));}
    log.length = 0;const undone = [1, 2, 3].map(() => runtime.undo("f1", "nuclei"));expect(runtime.stepsLeft("f1", "nuclei")).toEqual({undo: 0, redo: 3});
    const redone = runtime.redo("f1", "nuclei");expect(runtime.stepsLeft("f1", "nuclei")).toEqual({undo: 1, redo: 2});
    await Promise.all([...undone, redone]);await quiet();expect(revisionOf(runtime, "nuclei")).toBe(all[1]);expect(log).toHaveLength(4);expect(runtime.stepsLeft("f1", "nuclei")).toEqual({undo: 1, redo: 2});
  });
  it("gives up the steps that wait when one is refused, says why, and keeps nothing of them", async () => {
    const saved = service(true), runtime = await open();await edit.add(runtime, "nuclei");await edit.add(runtime, "nuclei");saved.elsewhere();const before = shown(runtime);
    const steps = [runtime.undo("f1", "nuclei"), runtime.undo("f1", "nuclei")].map(one => one.then(() => "done", () => "refused"));
    expect(await Promise.all(steps)).toEqual(["refused", "refused"]);expect(runtime.getSnapshot()).toMatchObject({busy: false, drawings: [], error: "保存されている内容が、画面に出ているものと違います。再読み込みしてください。"});
    expect(shown(runtime)).toEqual(before);expect(runtime.stepsLeft("f1", "nuclei")).toEqual({undo: 2, redo: 0});
  });
  it("keeps nothing of a drawing whose image is not in the analysis any more", async () => {
    const saved = service(true), runtime = await open(), answered = api.request.getMockImplementation()!;saved.elsewhere();
    runtime.saveDrawing("f1", "nuclei", drawing(runtime));await vi.waitFor(() => expect(list(runtime)[0]?.[1]).toBe("refused"));
    api.request.mockImplementation(async (path: string) => {const value = await answered(path);return path.endsWith("/region-fields") ? value.filter(({id}: {id: string}) => id !== "f1") : value;});
    await runtime.reload();expect(runtime.getSnapshot().data!.fields.map(({id}) => id)).toEqual(["f2"]);expect(list(runtime)).toEqual([]);expect(runtime.unfinished()).toBe(false);
  });
  it("leaves an image out after what is being saved of it, and takes it back with its corrections and its history", async () => {
    const {selection} = service(true), runtime = await open(), out = () => runtime.getSnapshot().data!.fields[0].exclusionReason, row = () => selection().entries[0];
    runtime.saveDrawing("f1", "nuclei", drawing(runtime));runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "delete", region: 1, ids: [1], polygon: []}));
    // Pressed while both are saved, and for another image as well.
    const left = runtime.excludeField(["f1", "f2"], "blurred");expect(out()).toBeUndefined();await left;
    expect(list(runtime)).toEqual([]);expect([out(), row().exclusion_reason, runtime.getSnapshot().error]).toEqual(["blurred", "blurred", ""]);
    const ids = () => runtime.currentResult("f1", "nuclei")!.masks.regions.map(({id}) => id);expect(ids()).toEqual([2, 3, 4]);
    // Left out, it can still be corrected and gone back on, and stays out.
    await runtime.undo("f1", "nuclei");expect(ids()).toEqual([1, 2, 3, 4]);runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "delete", region: 2, ids: [2], polygon: []}));await vi.waitFor(() => expect(list(runtime)).toEqual([]));await quiet();
    expect([out(), row().exclusion_reason, ids()]).toEqual(["blurred", "blurred", [1, 3, 4]]);
    await runtime.excludeField("f1", null);expect([out(), row().exclusion_reason, ids(), row().revision_id]).toEqual([undefined, null, [1, 3, 4], revisionOf(runtime, "nuclei")]);
    for (let steps = 2; steps--;) await runtime.undo("f1", "nuclei");expect(revisionOf(runtime, "nuclei")).toBe("a-nuclei");expect(runtime.getSnapshot().error).toBe("");
  });
  it("keeps a refused drawing of an image that is left out, and saves it when it is taken back", async () => {
    service(true);const runtime = await open();api.post.mockImplementationOnce(async () => {throw new ApiError("overlap_requires_explicit_merge", 422);});
    runtime.saveDrawing("f1", "nuclei", drawing(runtime));await vi.waitFor(() => expect(list(runtime)).toEqual([["add", "refused", "ほかの領域と重なっています。"]]));
    await runtime.excludeField("f1", "blurred");expect(list(runtime)).toHaveLength(1);await runtime.excludeField("f1", null);expect(list(runtime)).toHaveLength(1);
    const {id, ...again} = runtime.getSnapshot().drawings[0];runtime.dropDrawing(id);runtime.saveDrawing("f1", "nuclei", again as never);await vi.waitFor(() => expect(list(runtime)).toEqual([]));await quiet();
    expect(runtime.currentResult("f1", "nuclei")!.masks.regions.map(({id}) => id)).toEqual([1, 2, 3, 4]);
  });
  it("drops a refused deletion when the analysis is read again: there is nothing of it to be kept", async () => {
    const saved = service(true), runtime = await open();saved.elsewhere();
    runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "delete", region: 2, ids: [2], polygon: []}));runtime.saveDrawing("f1", "nuclei", drawing(runtime));
    await vi.waitFor(() => expect(list(runtime).map(([operation, state]) => [operation, state])).toEqual([["delete", "refused"], ["add", "refused"]]));
    await runtime.reload();expect(list(runtime)).toEqual([["add", "refused", ""]]);
  });
  it("is at work without a gap from the first to the last that waits: nothing starts on the outlines between them", async () => {
    service(true);const runtime = await open(), seen: string[] = [];
    runtime.saveDrawing("f1", "nuclei", drawing(runtime));runtime.saveDrawing("f1", "cell", drawing(runtime, {}, "cell"));runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "delete", region: 1, ids: [1], polygon: []}));
    runtime.subscribe(() => {const {busy, correcting, drawings} = runtime.getSnapshot();if (busy || seen.length) seen.push(`${busy} ${correcting} ${drawings.length > 0}`);});
    await vi.waitFor(() => expect(list(runtime)).toEqual([]));await quiet();
    expect([...new Set(seen)].filter(one => one.endsWith("true"))).toEqual(["true f1 true"]);expect(runtime.getSnapshot().busy).toBe(false);
  });
  it("reads the outlines of an image that were given back meanwhile before it compares them", async () => {
    service(true);const runtime = await open(), wanted = drawing(runtime, {operation: "replace", region: 2, ids: [2]});
    runtime.showFields(["f2"]);await runtime.reload();await quiet();expect(runtime.currentResult("f1", "nuclei")!.summary).toBeDefined();
    runtime.saveDrawing("f1", "nuclei", wanted);await vi.waitFor(() => expect(list(runtime)).toEqual([]));await quiet();
    expect(runtime.currentResult("f1", "nuclei")!.masks.regions.find(({id}) => id === 2)!.points).toEqual(drawn);
  });
  it("does not correct a region that has become another one meanwhile", async () => {
    const {log} = service(true), runtime = await open();log.length = 0;
    runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "delete", region: 2, ids: [2], polygon: []}));runtime.saveDrawing("f1", "nuclei", drawing(runtime, {operation: "replace", region: 2, ids: [2]}));
    await vi.waitFor(() => expect(list(runtime)).toEqual([["replace", "refused", "直す領域が、別の輪郭に変わっています。"]]));expect(log).toHaveLength(1);
  });
  it("says a refusal of the measurement from the side of the edit", async () => {
    service(true);const runtime = await open();
    api.post.mockImplementationOnce(async () => {throw new ApiError("region_background_overlaps_measured_regions", 422);});
    await expect(edit.add(runtime, "nuclei")).rejects.toThrow("指定した背景の範囲と重なります");expect(api.post).toHaveBeenCalledTimes(1);
  });
});

describe("a correction as before, while the service does not offer the one request", () => {
  const reading = ["GET /v1/session", "GET /v1/workspaces/w", "GET /v1/workspaces/w/region-fields", "GET /v1/workspaces/w/adopted-results", "GET /v1/workspaces/w/selection", "GET /v1/workspaces/w/channel-assignments", "GET /v1/workspaces/w/field-links", "GET /v1/workspaces/w/analysis-spec"];
  const checked = ["GET /v1/workspaces/w/selection", "GET /v1/workspaces/w/channel-assignments", "GET /v1/workspaces/w/selection"];
  it.each([false, undefined])("sends the same requests in the same order (corrections: %s)", async corrections => {
    const {log} = service(corrections), runtime = await open();
    const sent = async (act: () => Promise<unknown>) => {log.length = 0;await act();await quiet();return [...log];};
    const saving = (from: string, route: string, to: string) => [...checked, "POST /v1/workspaces/w/current", `POST /v1/revisions/${from}/${route}`, `GET /v1/jobs/job-${to}`, `GET /v1/revisions/${to}/region-result?field_id=f1`, "POST /v1/workspaces/w/selection", ...reading];
    // The reading after it reads the new revision once more, for the screen.
    const again = (requests: string[], to: string) => [...requests, `GET /v1/revisions/${to}/region-result?field_id=f1`].sort();
    expect((await sent(() => edit.add(runtime, "nuclei"))).sort()).toEqual(again(saving("a-nuclei", "region-edits", "made-1"), "made-1"));
    expect((await sent(() => edit.delete(runtime, "nuclei"))).sort()).toEqual(again(saving("made-1", "region-edits", "made-2"), "made-2"));
    expect((await sent(() => edit.exclude(runtime, "nuclei"))).sort()).toEqual(again(saving("made-2", "region-reconfigure", "made-3"), "made-3"));
    expect((await sent(() => runtime.undo("f1", "nuclei"))).sort()).toEqual([...checked, "GET /v1/revisions/made-2/region-result?field_id=f1", "POST /v1/workspaces/w/selection", ...reading].sort());
  });
});
