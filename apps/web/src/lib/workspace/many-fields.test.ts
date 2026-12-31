/** A workspace of as many fields as an experiment has (requirement I07): what is read, and when. The API is a small one
 * in memory that answers by path; its regions are one made-up triangle for each field. */
import {beforeEach, describe, expect, it, vi} from "vitest";
const api = vi.hoisted(() => ({request: vi.fn(), post: vi.fn(), preview: vi.fn()}));
vi.mock("../api", async original => ({...await original<typeof import("../api")>(), API_CONFIGURED: true, request: api.request, post: api.post, fetchPrivateResponse: api.preview}));
import {createApiAdapter, type SelectionEntry, type WorkspaceRun} from "./api-adapter";
import {applySuggestions, suggestAssignments} from "./assignment-suggestions";
import {emptyDesign} from "./experiment-design";
import {shortFieldNames} from "./field-names";
import {PREVIEW_FAILED, RESULTS_FAILED, listImage, unreadRows} from "./review-preview";
import {createWorkspaceRuntime, defaultRuntimeSettings, runtimeRecipe} from "./use-workspace-runtime";

const FIELDS = 300, ids = Array.from({length: FIELDS}, (_, index) => `f${String(index).padStart(3, "0")}`);
const recipe = runtimeRecipe("nuclei", {token: "c1", stain: "DAPI", role: "nuclear", evidence: "user"}, defaultRuntimeSettings(), {}, null);
const channel = {channel_id: "c1", label: "DAPI", stain: "DAPI"};
const summaryOf = (field: string, revision: string) => ({field_id: field, revision_id: revision, recipe, measurement: {version: "1.1.0", mode: "raw_intensity"}, protocol_version: "3.0.0", exclusions: [], backgrounds: {}, confirmed_channel_ids: [],
  mask_revision_id: revision, regions: ids.indexOf(field) + 1, channels: ["c1"], saturated: [], channel_provenance: [], stains: {c1: "DAPI"}, failure: null});
type Step = WorkspaceRun["steps"][number];
/** The API of one workspace. `adopted`: its fields have results; `perReading`: the steps a run finishes at each reading;
 * `stain`: the stain as it is named now; `lost`: a field with a report that cannot be read, of its cells where its nuclei
 * are adopted, else of the nuclei a run detects. */
function server({adopted = false, perReading = 90, stain = "DAPI", lost = ""} = {}) {
  const unavailable = {regions: 0, channels: [], failure: "revision_report_unavailable"};
  const selection = {version: 1, entries: ids.map((id): SelectionEntry => ({id, field_id: id, revision_id: adopted ? `r-${id}` : null, exclusion_reason: null, ...(adopted ? {target_revisions: {nuclei: `r-${id}`, ...(id === lost ? {cell: `x-${id}`} : {})}} : {})}))};
  let run: (WorkspaceRun & {sequence: number}) | null = null, changed = new Map<string, number>(), reading = 0;
  const answers = (path: string): unknown => {
    const {pathname, searchParams} = new URL(path, "http://api");
    if (pathname === "/v1/session") return {authenticated: true};
    if (pathname === "/v1/workspaces/w") return {id: "w", title: "many"};
    if (pathname === "/v1/workspaces/w/region-fields") return ids.map(id => ({id, workspace_id: "w", display_name: `${id}.tif`, metadata: {}, image_info: {shape: [10, 10], channels: [channel], inputs: {}}}));
    if (pathname === "/v1/workspaces/w/selection") return selection;
    if (pathname === "/v1/workspaces/w/adopted-results") return adopted ? [...ids.map(id => summaryOf(id, `r-${id}`)), ...(lost ? [{...summaryOf(lost, `x-${lost}`), recipe: {...recipe, source: "manual", region_set_id: "cell"}, ...unavailable}] : [])] : [];
    if (pathname === "/v1/workspaces/w/channel-assignments") return {version: 1, assignments: [{channel_id: "c1", stain, role: "nuclear"}]};
    if (pathname === "/v1/workspaces/w/field-links") return {version: 0, entries: []};
    if (pathname === "/v1/workspaces/w/analysis-spec") return {version: 1, spec: null};
    if (pathname === "/v1/workspaces/w/messages") return [];
    if (pathname === "/v1/workspaces/w/runs/current") return null;
    if (pathname === "/v1/workspaces/w/runs/run") {
      const since = searchParams.get("since"), next = run!.steps.filter(step => step.state === "pending").slice(0, perReading);reading++;
      for (const step of next) {Object.assign(step, {state: "succeeded", revision_id: `c-${step.field_id}`, recipe, result: {...summaryOf(step.field_id, `c-${step.field_id}`), ...(step.field_id === lost ? unavailable : {})}});changed.set(step.field_id, reading);}
      run!.sequence = reading;run!.state = run!.steps.some(step => step.state === "pending") ? "running" : "succeeded";
      return {...run, steps: run!.steps.filter(step => since === null || (changed.get(step.field_id) ?? 0) > Number(since))};
    }
    const result = /^\/v1\/revisions\/([^/]+)\/region-result$/.exec(pathname);
    if (result && result[1] === `c-${lost}`) throw new Error("revision_report_unavailable");
    if (result) {const field = searchParams.get("field_id")!;return {report: {revision_id: result[1], protocol_version: "3.0.0", field_tables: {[field]: {rows: [{region_id: 1, channel_id: "c1", area_px: 3, area_um2: null, mean: 1, median: 1, integrated: 3}]}}, field_failures: [], exclusions: []},
      masks: {regions: [{id: 1, points: [[1, 1], [3, 1], [3, 3]]}], metadata: {mask_revision_id: result[1]}}, config: {recipe, measurement: {version: "1.1.0", mode: "raw_intensity"}, backgrounds: {}, confirmed_channel_ids: []}};}
    throw new Error(`not in this API: ${path}`);
  };
  api.request.mockImplementation(async (path: string, options?: RequestInit) => options?.method === "PUT" ? {version: 2, spec: (JSON.parse(String(options.body)) as {spec: unknown}).spec} : structuredClone(answers(path)));
  api.post.mockImplementation(async (path: string, body: {field_ids: string[]}) => {
    if (path !== "/v1/workspaces/w/runs") throw new Error(`not in this API: ${path}`);
    changed = new Map();reading = 0;
    run = {id: "run", workspace_id: "w", spec_version: 2, target: "nuclei", state: "queued", created: 1, updated: 1, sequence: 0, steps: body.field_ids.map((field_id): Step => ({field_id, target: "nuclei", state: "pending", revision_id: null, job_id: null, recipe: null, error: null}))};
    return structuredClone(run);
  });
}
const asked = (part: string) => api.request.mock.calls.map(([path]) => String(path)).filter(path => path.includes(part));
const images = () => api.preview.mock.calls.map(([path]) => /region-fields\/([^/]+)/.exec(String(path))![1]);
const revoked = vi.fn();
let made = 0;
beforeEach(() => {
  vi.clearAllMocks();made = 0;
  vi.stubGlobal("URL", Object.assign(URL, {createObjectURL: () => `blob:${made++}`, revokeObjectURL: revoked}));
  api.preview.mockImplementation(async () => new Response(new Blob(["png"]), {status: 200}));
});
/** Opens it, and shows its first field as the screen does. */
const open = async () => {const runtime = createWorkspaceRuntime({adapter: createApiAdapter({wait: async () => {}})});await runtime.load("w");runtime.showFields(["f000"]);return runtime;};
/** Lets what was started in the background finish. */
const settled = () => vi.waitFor(async () => {const count = api.request.mock.calls.length + api.preview.mock.calls.length;await new Promise(resolve => setTimeout(resolve, 5));expect(api.request.mock.calls.length + api.preview.mock.calls.length).toBe(count);});

describe("a workspace of 300 fields (I07)", () => {
  it("opens with every field and its count, and reads the image and the regions of the one it shows", async () => {
    server({adopted: true});const runtime = await open();await settled();
    expect(runtime.getSnapshot().data!.fields).toHaveLength(FIELDS);
    expect(images()).toEqual(["f000"]);expect(asked("/region-result")).toEqual(["/v1/revisions/r-f000/region-result?field_id=f000"]);
    expect(runtime.currentResult("f000", "nuclei")!.masks.regions).toHaveLength(1);
    expect(runtime.currentResult("f299", "nuclei")).toMatchObject({revision: "r-f299", rows: [], summary: {regions: 300}});
    // The requests of an opening do not grow with the fields, and no list of all jobs or analyses is read.
    expect(asked("/v1/").length).toBeLessThan(20);expect(asked("/jobs")).toEqual([]);expect(asked("/revisions").filter(path => !path.includes("region-result"))).toEqual([]);
  });
  it("has the names and the counts before any image or region is there, and waits for none", async () => {
    server({adopted: true});let go = () => {};const answer = api.request.getMockImplementation()!, slow = new Promise<void>(done => {go = done;});
    api.request.mockImplementation(async (path: string, options?: RequestInit) => {if (path.includes("/region-result")) await slow;return answer(path, options);});
    api.preview.mockImplementation(async () => {await slow;return new Response(new Blob(["png"]), {status: 200});});
    const runtime = await open(), field = () => runtime.getSnapshot().data!.fields[0];
    expect(runtime.getSnapshot()).toMatchObject({busy: false, loading: false});expect(field().label).toBe("f000.tif");
    expect(field().previews).toEqual({});expect(runtime.currentResult("f000", "nuclei")).toMatchObject({rows: [], masks: {regions: []}, summary: {regions: 1}});
    // The image and its outlines come together: neither stands without the other.
    go();await vi.waitFor(() => expect(field().previews.c1).toMatch(/^blob:/));
    expect(runtime.currentResult("f000", "nuclei")!.masks.regions).toHaveLength(1);
  });
  it("reads a field when it comes on the screen, once", async () => {
    server({adopted: true});const runtime = await open();await settled();
    runtime.showFields(["f200"]);await settled();
    expect(images()).toEqual(["f000", "f200"]);
    await vi.waitFor(() => expect(runtime.currentResult("f200", "nuclei")).toMatchObject({rows: [{region_id: 1}], masks: {regions: [{id: 1}]}}));
    expect(runtime.currentResult("f200", "nuclei")!.summary).toBeUndefined();
    runtime.showFields(["f000"]);runtime.showFields(["f200"]);await settled();
    expect(asked("/region-result")).toHaveLength(2);expect(images()).toHaveLength(2);
  });
  it("reads the images of the cards in view alone, a few at a time, and of none that was scrolled past", async () => {
    server({adopted: true});const runtime = await open();await settled();let under = 0, most = 0;
    const gate: Array<() => void> = [];
    api.preview.mockImplementation(async () => {most = Math.max(most, ++under);await new Promise<void>(resolve => gate.push(resolve));under--;return new Response(new Blob(["png"]), {status: 200});});
    api.preview.mockClear();runtime.showCards(ids.slice(10, 22));runtime.showCards(ids.slice(250, 256));
    await vi.waitFor(() => {gate.splice(0).forEach(done => done());expect(images()).toEqual(expect.arrayContaining(ids.slice(250, 256)));expect(under).toBe(0);});
    expect(most).toBeLessThanOrEqual(4);
    // The four that were being read when the list was scrolled, and those in view now.
    expect(images().sort()).toEqual([...ids.slice(10, 14), ...ids.slice(250, 256)]);
    expect(asked("/region-result")).toHaveLength(1);
  });
  it("shows a card's small image, and reads the whole one when its field is opened", async () => {
    server({adopted: true});const runtime = await open();await settled();api.preview.mockClear();
    const field = (id: string) => runtime.getSnapshot().data!.fields.find(value => value.id === id)!;
    runtime.showCards(["f000", "f010"]);await settled();
    // Also of the field on screen: a list's image has a range of its own (docs/display.md).
    expect(api.preview.mock.calls).toEqual(["f000", "f010"].map(id => [`/v1/region-fields/${id}/preview?channel_id=c1&gain=1&size=small`]));
    const small = listImage(field("f010"), "c1")!;
    expect(small).toMatch(/^blob:/);expect(field("f010").previews).toEqual({});expect(listImage(field("f000"), "c1")).not.toBe(field("f000").previews.c1);
    runtime.showFields(["f010"]);await settled();
    expect(api.preview.mock.calls.at(-1)).toEqual(["/v1/region-fields/f010/preview?channel_id=c1&gain=1"]);
    // The list goes on with the image it has.
    expect(field("f010").previews.c1).not.toBe(small);expect(listImage(field("f010"), "c1")).toBe(small);
    // Read again after another change, the workspace keeps both.
    await runtime.load("w");await settled();
    expect(listImage(field("f010"), "c1")).toBe(small);expect(api.preview).toHaveBeenCalledTimes(3);expect(revoked).not.toHaveBeenCalled();
    for (const id of ids.slice(100, 240)) runtime.showFields([id]);
    runtime.showCards([]);await settled();
    expect(revoked).toHaveBeenCalledWith(small);expect(field("f010").listImages).toBeUndefined();
  });
  it("says that a card's image could not be read, and reads it when the card comes back", async () => {
    server({adopted: true});const runtime = await open();await settled();
    api.preview.mockRejectedValueOnce(new Error("private details"));runtime.showCards(["f010"]);await settled();
    const field = () => runtime.getSnapshot().data!.fields.find(value => value.id === "f010")!;
    expect(field()).toMatchObject({error: PREVIEW_FAILED, previews: {}});
    runtime.showCards([]);runtime.showCards(["f010"]);await settled();
    expect(listImage(field(), "c1")).toMatch(/^blob:/);expect(field().error).toBeUndefined();
  });
  it("says what of a field on the screen could not be read, until it is read", async () => {
    server({adopted: true});const runtime = await open();await settled();
    const field = () => runtime.getSnapshot().data!.fields.find(value => value.id === "f020")!, inPlaceOfRows = () => unreadRows(runtime.currentResult("f020", "nuclei"), field().error);
    const answer = api.request.getMockImplementation()!;let refused = true;
    api.request.mockImplementation(async (path: string, options?: RequestInit) => {if (refused && path.includes("field_id=f020")) throw new Error("private details");return answer(path, options);});
    api.preview.mockRejectedValueOnce(new Error("private details"));
    runtime.showFields(["f020"]);expect(inPlaceOfRows()).toBe("読み込み中…");await settled();
    expect(field().error?.split("\n").sort()).toEqual([RESULTS_FAILED, PREVIEW_FAILED].sort());expect(inPlaceOfRows()).toBe("測定値を読み込めません。");
    // The small image of its card is not the image that is missing.
    runtime.showCards(["f020"]);await settled();
    expect(listImage(field(), "c1")).toMatch(/^blob:/);expect(field().error).toContain(PREVIEW_FAILED);
    refused = false;runtime.showFields(["f000"]);runtime.showFields(["f020"]);await settled();
    expect(field().previews.c1).toMatch(/^blob:/);expect(field().error).toBeUndefined();expect(inPlaceOfRows()).toBeUndefined();
  });
  it("reads again what did not come while the session was over, and nothing else", async () => {
    server({adopted: true});const runtime = await open();await settled();
    const field = (id: string) => runtime.getSnapshot().data!.fields.find(value => value.id === id)!, answer = api.request.getMockImplementation()!;
    let over = true;const ended = () => {if (over) throw new Error("session_required");};
    api.request.mockImplementation(async (path: string, options?: RequestInit) => {ended();return answer(path, options);});
    api.preview.mockImplementation(async () => {ended();return new Response(new Blob(["png"]), {status: 200});});
    runtime.showFields(["f020"]);runtime.showCards(["f030"]);await settled();
    expect(field("f020").error).toContain(RESULTS_FAILED);expect(field("f030").error).toBe(PREVIEW_FAILED);
    over = false;api.request.mockClear();api.preview.mockClear();runtime.readMissed();await settled();
    expect([field("f020").error, field("f030").error]).toEqual([undefined, undefined]);
    expect(field("f020").previews.c1).toMatch(/^blob:/);expect(runtime.currentResult("f020", "nuclei")!.rows).toHaveLength(1);expect(listImage(field("f030"), "c1")).toMatch(/^blob:/);
    expect(api.request.mock.calls).toHaveLength(1);expect(images().sort()).toEqual(["f020", "f030"]);
  });
  describe("opened while a run is under way", () => {
    /** The answers about the run, each given when the test says so. */
    async function reopened(state: "running" | "none") {
      server();const answer = api.request.getMockImplementation()!, held = new Map<string, () => void>();
      const run = (at: string) => ({id: "run", workspace_id: "w", spec_version: 1, spec_current: true, target: "nuclei", state: at, created: 1, updated: 1, sequence: 1, steps: [{field_id: "f000", target: "nuclei", state: at, revision_id: null, job_id: null, recipe: null, error: null}]});
      const hold = (name: string) => new Promise<void>(go => held.set(name, go));
      let cancelled = false;
      api.request.mockImplementation(async (path: string, options?: RequestInit) => {
        if (path.includes("/runs/current")) {await hold("current");return state === "none" ? null : run("running");}
        if (/\/runs\/run(\?|$)/.test(path)) {await hold("run");return run(cancelled ? "cancelled" : "succeeded");}
        return answer(path, options);
      });
      api.post.mockImplementation(async (path: string) => {if (!path.endsWith("/cancel")) throw new Error(path);cancelled = true;return run("running");});
      const runtime = createWorkspaceRuntime({adapter: createApiAdapter({wait: async () => {}})}), opening = runtime.load("w");
      await vi.waitFor(() => expect(held.has("current")).toBe(true));
      const now = () => {const {loading, busy} = runtime.getSnapshot();return {loading, busy};};
      return {runtime, opening, now, cancelled: () => cancelled, give: (name: string) => {held.get(name)!();held.delete(name);}, asks: (name: string) => vi.waitFor(() => expect(held.has(name)).toBe(true))};
    }
    it("is open as soon as that is known, stays busy with the run, and its stop ends it", async () => {
      const t = await reopened("running");
      expect(t.now()).toEqual({loading: true, busy: true});
      t.give("current");await t.asks("run");
      expect(t.now()).toEqual({loading: false, busy: true});
      // Images can be added meanwhile.
      await expect(t.runtime.workspaceForImages()).resolves.toBe("w");
      t.runtime.stop();expect(t.cancelled()).toBe(true);
      t.give("run");await t.opening;
      expect(t.now()).toEqual({loading: false, busy: false});
    });
    it("is open once it is known that there is no run yet", async () => {
      const t = await reopened("none");
      expect(t.now()).toEqual({loading: true, busy: true});
      t.give("current");await t.opening;
      expect(t.now()).toEqual({loading: false, busy: false});
    });
  });
  it("goes on saying that a saved result is lost once the rest of its field is read", async () => {
    server({adopted: true, lost: "f020"});const runtime = await open();await settled();
    const field = () => runtime.getSnapshot().data!.fields.find(value => value.id === "f020")!;
    api.preview.mockRejectedValueOnce(new Error("private details"));runtime.showFields(["f020"]);await settled();
    expect(field().error).toContain(PREVIEW_FAILED);
    runtime.showFields(["f000"]);runtime.showFields(["f020"]);await settled();
    expect(runtime.currentResult("f020", "nuclei")!.rows).toHaveLength(1);expect(runtime.currentResult("f020", "cell")).toBeUndefined();
    expect(field().error).toBe(RESULTS_FAILED);
  });
  it("keeps the images of what is on the screen, however much was seen", async () => {
    server({adopted: true});const runtime = await open();runtime.showFields(["f000"]);await settled();
    const shown = ids.slice(100, 230);runtime.showCards(shown);await settled();
    const fields = new Map(runtime.getSnapshot().data!.fields.map(field => [field.id, field]));
    expect(shown.filter(id => !listImage(fields.get(id)!, "c1"))).toEqual([]);expect(fields.get("f000")!.previews.c1).toMatch(/^blob:/);
    expect(runtime.currentResult("f000", "nuclei")!.masks.regions).toHaveLength(1);expect(revoked).not.toHaveBeenCalled();
  });
  // Its outlines were corrected meanwhile, in another window. `first`: what ends first, the reading of the workspace or of the image.
  for (const first of ["workspace", "image"] as const)
    it(`shows a field that was opened while the workspace was read again, the ${first} first`, async () => {
      server({adopted: true});const runtime = await open();await settled();
      const answer = api.request.getMockImplementation()!, go = {workspace: () => {}, image: () => {}};
      const workspace = new Promise<void>(resolve => {go.workspace = resolve;}), image = new Promise<void>(resolve => {go.image = resolve;});
      api.request.mockImplementation(async (path: string, options?: RequestInit) => {
        if (path.endsWith("/adopted-results")) await workspace;
        const value: unknown = await answer(path, options);return /\/(adopted-results|selection)$/.test(path) ? JSON.parse(JSON.stringify(value).replaceAll("r-f200", "corrected")) : value;
      });
      api.preview.mockImplementation(async (path: string) => {if (path.includes("f200")) await image;return new Response(new Blob(["png"]), {status: 200});});
      const again = runtime.reload();runtime.showFields(["f200"]);await settled();
      go[first]();await settled();go[first === "image" ? "workspace" : "image"]();await again;await settled();
      const field = runtime.getSnapshot().data!.fields.find(value => value.id === "f200")!;
      expect(field.previews.c1).toMatch(/^blob:/);expect(revoked).not.toHaveBeenCalledWith(field.previews.c1);
      expect(runtime.currentResult("f200", "nuclei")).toMatchObject({revision: "corrected", masks: {regions: [{id: 1}]}});
    });
  it("does not show a result that was measured under another name of its stain", async () => {
    server({adopted: true, stain: "Hoechst"});const runtime = await open();await settled();
    expect(runtime.currentResult("f000", "nuclei")).toBeUndefined();expect(runtime.currentResult("f200", "nuclei")).toBeUndefined();
    expect(runtime.getSnapshot().data!.fields[200].error).toContain("染色設定が保存結果から変更されています");
  });
  // `during`: how often the size is changed while the values are being read; `fails`: what cannot be read the first time.
  for (const [during, fails] of [[0, ""], [1, ""], [2, ""], [1, "the image"], [1, "the values"]] as const)
    it(`shows the areas of the last pixel size, which was changed ${during} times while they were read${fails && `, once without ${fails}`}`, async () => {
      const adopted = fails === "the values";server({adopted});const answer = api.request.getMockImplementation()!;let size = 1;const held: Array<() => void> = [];
      let saved: unknown = {version: 1, spec: null};
      api.request.mockImplementation(async (path: string, options?: RequestInit) => {
        if (path.endsWith("/analysis-spec")) {if (options?.method === "PUT") saved = {version: 2, spec: (JSON.parse(String(options.body)) as {spec: unknown}).spec};return structuredClone(saved);}
        if (path.endsWith("/calibration")) {size = (JSON.parse(String(options!.body)) as {pixel_size_x_um: number}).pixel_size_x_um;return [];}
        const value = await answer(path, options) as {report?: {field_tables: Record<string, {rows: Array<{area_um2: number | null}>}>}};
        if (path.includes("/region-result?field_id=f010")) {value.report!.field_tables.f010.rows[0].area_um2 = 3 * size * size;if (held.length < during) {await new Promise<void>(resolve => held.push(resolve));if (fails === "the values") throw new Error("private details");}}
        return value;
      });
      const runtime = await open(), area = () => (adopted ? runtime.currentResult("f010", "nuclei") : runtime.candidateResult("f010", "nuclei"))!.rows[0]?.area_um2;
      if (!adopted) await runtime.detectNuclei(ids);await settled();if (fails === "the image") api.preview.mockRejectedValueOnce(new Error("private details"));runtime.showFields(["f010"]);
      if (!during) {await settled();expect(area()).toBe(3);await runtime.setPixelSize(["f010"], 2, 2);}
      for (let reading = 0; reading < during; reading++) {
        await vi.waitFor(() => expect(held).toHaveLength(reading + 1));
        await runtime.setPixelSize(["f010"], reading + 2, reading + 2);held[reading]();
      }
      await settled();
      expect(area()).toBe(3 * size * size);expect(size).toBe(Math.max(during, 1) + 1);
      const field = runtime.getSnapshot().data!.fields.find(value => value.id === "f010")!;expect(field.previews.c1).toMatch(/^blob:/);expect(field.error).toBeUndefined();
    });
  it("does not read a field again whose pixel size was changed after it left the screen", async () => {
    server({adopted: true});const runtime = await open();await settled();
    const answer = api.request.getMockImplementation()!;let go = () => {};const gate = new Promise<void>(resolve => {go = resolve;});
    api.request.mockImplementation(async (path: string, options?: RequestInit) => {if (path.endsWith("/calibration")) return [];if (path.includes("field_id=f010")) await gate;return answer(path, options);});
    runtime.showFields(["f010"]);runtime.showFields(["f020"]);await runtime.setPixelSize(["f010"], 2, 2);go();await settled();
    expect(asked("/region-result?field_id=f010")).toHaveLength(1);
    runtime.showFields(["f010"]);await settled();expect(asked("/region-result?field_id=f010")).toHaveLength(2);
  });
  it("gives back the images and regions of the fields seen longest ago", async () => {
    server({adopted: true});const runtime = await open();
    for (const id of ids.slice(0, 200)) {runtime.showFields([id]);await settled();}
    const held = runtime.getSnapshot().data!.fields.filter(field => Object.keys(field.previews).length);
    expect(held.length).toBeLessThanOrEqual(121);expect(revoked.mock.calls.length).toBe(200 - held.length);
    expect(runtime.currentResult("f000", "nuclei")).toMatchObject({rows: [], summary: {regions: 1, channels: ["c1"], saturated: []}});
    runtime.showFields(["f000"]);await settled();
    expect(runtime.currentResult("f000", "nuclei")!.masks.regions).toHaveLength(1);
  });
  it("follows a run by what changed, and holds every field's candidates without reading their regions", async () => {
    server();const runtime = await open();runtime.showFields(["f005"]);await settled();api.request.mockClear();
    await runtime.detectNuclei(ids);await settled();
    expect(asked("/runs/run")).toEqual(["?results=true", "?results=true&since=1", "?results=true&since=2", "?results=true&since=3"].map(query => `/v1/workspaces/w/runs/run${query}`));
    // The field on screen is read with its regions; of the others the run said how many nuclei they have.
    expect(asked("/region-result")).toEqual(["/v1/revisions/c-f005/region-result?field_id=f005"]);
    expect(runtime.candidateResult("f299", "nuclei")).toMatchObject({revision: "c-f299", summary: {regions: 300}});
    expect(runtime.adoption("nuclei")).toMatchObject({state: "ready", blocking: []});expect(runtime.adoption("nuclei")!.fields).toHaveLength(FIELDS);
    // One that comes on the screen later is read then.
    runtime.showFields(["f299"]);await settled();
    expect(runtime.candidateResult("f299", "nuclei")!.masks.regions).toHaveLength(1);
  });
  it("shows no result of a step whose report cannot be read", async () => {
    server({lost: "f120"});const runtime = await open();await settled();
    await runtime.detectNuclei(ids).catch(() => undefined);await settled();
    expect(runtime.candidateResult("f120", "nuclei")).toBeUndefined();expect(runtime.candidateResult("f121", "nuclei")).toMatchObject({summary: {regions: 122}});
  });
});

describe("the names and the design of a thousand fields", () => {
  const folders = Array.from({length: 1000}, (_, index) => ({id: `f${index}`, label: `plate_${String(index).padStart(4, "0")}_Hoechst.tif`, paths: [`plate/Rep${index % 3 + 1}/${index % 2 ? "ActD" : "DMSO"}/plate_${index}.tif`]}));
  it("shortens each name to the part that differs, compared once for all fields", () => {
    const names = shortFieldNames(folders);
    expect(names.size).toBe(1000);expect([names.get("f0"), names.get("f999")]).toEqual(["視野 0000", "視野 0999"]);
    // Every name is taken apart once: the parts are not compared again for each field.
    const replace = vi.spyOn(String.prototype, "replace");
    shortFieldNames(folders);const calls = replace.mock.calls.length;replace.mockRestore();
    expect(calls).toBeLessThan(1000 * 12);
  });
  it("places every field in the run and group of its folders, in one new design", () => {
    const design = emptyDesign("pair"), {design: placed, left} = applySuggestions(design, suggestAssignments(design, folders), "DMSO");
    expect(left).toEqual([]);expect(Object.keys(placed.fields!)).toEqual(folders.map(field => field.id));
    const label = (list: ReadonlyArray<{id: string; label: string}>, id: string) => list.find(value => value.id === id)!.label;
    expect(folders.every((field, index) => {const at = placed.fields![field.id];
      return label(placed.runs!, at.run_id) === `Rep${index % 3 + 1}` && label(placed.groups, at.group_id) === (index % 2 ? "ActD" : "DMSO");})).toBe(true);
    expect(design.fields).toEqual({});
  });
});
