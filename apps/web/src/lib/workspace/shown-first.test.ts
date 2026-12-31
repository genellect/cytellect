/** What a field on the screen shows is read first, and stands before the rest of it is there. */
import {beforeEach, expect, it, vi} from "vitest";
const api = vi.hoisted(() => ({request: vi.fn(), post: vi.fn(), preview: vi.fn()}));
vi.mock("../api", async original => ({...await original<typeof import("../api")>(), API_CONFIGURED: true, request: api.request, post: api.post, fetchPrivateResponse: api.preview}));
import {PREVIEW_FAILED} from "./review-preview";
import {createWorkspaceRuntime, defaultRuntimeSettings, runtimeRecipe} from "./use-workspace-runtime";

const recipe = runtimeRecipe("nuclei", {token: "dapi", stain: "DAPI", role: "nuclear", evidence: "user"}, defaultRuntimeSettings(), {}, null), stains = ["dapi", "npm1", "edu"];
const field = (id: string) => ({id, workspace_id: "w", display_name: id, metadata: {}, image_info: {shape: [10, 10], channels: stains.map(name => ({channel_id: name, label: name, stain: name.toUpperCase()}))}});
const answers: Record<string, unknown> = {
  "": {id: "w", title: "w"}, "/region-fields": ["a", "b"].map(field), "/field-links": {version: 0, entries: []}, "/analysis-spec": {version: 0, spec: null}, "/runs/current": null, "/waiting-edits": [], "/assistant-messages": {messages: []},
  "/channel-assignments": {version: 1, assignments: stains.map(name => ({channel_id: name, stain: name.toUpperCase(), role: name === "dapi" ? "nuclear" : "measure"}))},
  "/selection": {version: 1, entries: ["a", "b"].map(id => ({id, field_id: id, revision_id: `r-${id}`, exclusion_reason: null, target_revisions: {nuclei: `r-${id}`}}))},
  "/adopted-results": ["a", "b"].map(id => ({field_id: id, revision_id: `r-${id}`, recipe, measurement: null, protocol_version: "3.0.0", exclusions: [], backgrounds: {}, confirmed_channel_ids: [], mask_revision_id: `r-${id}`, regions: 1, channels: stains, saturated: [], channel_provenance: [], stains: {}, failure: null})),
};
/** What waits for an answer, by its name (`a dapi`, `a regions`), and how to give it. */
let waiting: Map<string, (failed?: boolean) => void>, asked: string[];
const hold = (name: string) => {asked.push(name);return new Promise<void>((done, fail) => waiting.set(name, failed => failed ? fail(new Error("private")) : done()));};
const give = async (name: string, failed?: boolean) => {await vi.waitFor(() => expect([...waiting.keys()]).toContain(name));waiting.get(name)!(failed);waiting.delete(name);await new Promise(done => setTimeout(done, 5));};
beforeEach(() => {
  waiting = new Map();asked = [];let made = 0;
  vi.stubGlobal("URL", Object.assign(URL, {createObjectURL: () => `blob:${made++}`, revokeObjectURL: vi.fn()}));
  api.request.mockImplementation(async (path: string) => {
    const of = /^\/v1\/revisions\/r-(\w)\/region-result/.exec(path)?.[1];
    if (path === "/v1/session") return {authenticated: true};
    if (!of) return structuredClone(answers[path.replace("/v1/workspaces/w", "")]);
    await hold(`${of} regions`);
    return {report: {revision_id: `r-${of}`, field_tables: {[of]: {rows: [{region_id: 1, channel_id: "dapi", area_px: 3}]}}, field_failures: [], exclusions: []},
      masks: {regions: [{id: 1, points: [[1, 1], [3, 1], [3, 3]]}], metadata: {mask_revision_id: `r-${of}`}}, config: {recipe, measurement: null, backgrounds: {}, confirmed_channel_ids: []}};
  });
  api.preview.mockImplementation(async (path: string) => {const [, id, channel] = /region-fields\/(\w)\/preview\?channel_id=(\w+)/.exec(path)!;await hold(`${id} ${channel}`);return new Response(new Blob(["png"]), {status: 200});});
});
const open = async () => {const runtime = createWorkspaceRuntime();await runtime.load("w");
  return {runtime, now: (id = "a") => runtime.getSnapshot().data!.fields.find(value => value.id === id)!, images: (id = "a") => Object.keys(runtime.getSnapshot().data!.fields.find(value => value.id === id)!.previews).sort(), outlines: (id = "a") => runtime.currentResult(id, "nuclei")!.masks.regions.length};};

it("shows the stain on the screen with its outlines, and only then asks for the other stains, each shown as it comes", async () => {
  const {runtime, images, outlines} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await give("a dapi");
  // Not without its outlines, which are still on their way.
  expect([images(), outlines(), asked]).toEqual([[], 0, ["a dapi", "a regions"]]);
  await give("a regions");
  expect([images(), outlines(), asked]).toEqual([["dapi"], 1, ["a dapi", "a regions", "a npm1", "a edu"]]);
  await give("a edu");expect(images()).toEqual(["dapi", "edu"]);
  await give("a npm1");expect(images()).toEqual(["dapi", "edu", "npm1"]);
});

it("reads a stain that is chosen meanwhile at once, and shows it before the one that was asked for first", async () => {
  const {runtime, images, outlines} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await vi.waitFor(() => expect(asked).toContain("a regions"));
  runtime.showFields(["a"], {a: ["edu"]});
  await vi.waitFor(() => expect(asked).toEqual(["a dapi", "a regions", "a edu"]));
  await give("a edu");expect(images()).toEqual([]);
  await give("a regions");expect([images(), outlines()]).toEqual([["edu"], 1]);
  await give("a dapi");await give("a npm1");
  expect(images()).toEqual(["dapi", "edu", "npm1"]);expect(asked).toHaveLength(4);
});

it("goes to another field without the rest of the one before, and reads that when it comes back", async () => {
  const {runtime, images} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await vi.waitFor(() => expect(asked).toHaveLength(2));
  runtime.showFields(["b"], {b: ["dapi"]});
  await give("b dapi");await give("b regions");await give("a dapi");await give("a regions");
  expect([images("b"), images("a"), asked.filter(name => /^a (npm1|edu)/.test(name))]).toEqual([["dapi"], ["dapi"], []]);
  runtime.showFields(["a"], {a: ["dapi"]});
  await give("a npm1");await give("a edu");expect(images("a")).toEqual(["dapi", "edu", "npm1"]);
});

it("says which stain could not be read, keeps the others, and reads it when the field comes back", async () => {
  const {runtime, now, images} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await give("a dapi", true);await give("a regions");await give("a edu");await give("a npm1");
  expect([images(), now().missing, now().error]).toEqual([["edu", "npm1"], ["dapi"], PREVIEW_FAILED]);
  runtime.showFields(["b"], {b: ["dapi"]});runtime.showFields(["a"], {a: ["dapi"]});await give("a dapi");
  expect([images(), now().missing, now().error]).toEqual([["dapi", "edu", "npm1"], undefined, undefined]);
});

it("reads the small images of the list behind the picture, also when that does not come", async () => {
  const {runtime} = await open(), cards = () => api.preview.mock.calls.filter(([path]) => String(path).includes("size=small")).length;
  runtime.showFields(["a"], {a: ["dapi"]});runtime.showCards(["a", "b"]);
  await give("a regions");expect(cards()).toBe(0);
  await give("a dapi", true);expect(cards()).toBe(2);
});

it("reads the table of the nuclei behind the picture", async () => {
  const {runtime} = await open(), table = vi.spyOn(runtime.adapter, "nucleusTable").mockResolvedValue({} as never);
  const read = runtime.nucleusTable("a", "r-a");runtime.showFields(["a"], {a: ["dapi"]});
  await give("a dapi");expect(table).not.toHaveBeenCalled();
  await give("a regions");await read;expect(table).toHaveBeenCalledWith("a", "r-a");
  await runtime.nucleusTable("b", "r-b");expect(table).toHaveBeenCalledTimes(2);
});

it("does not let a picture that never arrives hold up the list and the table of the next field", async () => {
  const {runtime} = await open(), table = vi.spyOn(runtime.adapter, "nucleusTable").mockResolvedValue({} as never);
  runtime.showFields(["a"], {a: ["dapi"]});void runtime.nucleusTable("a", "r-a");await vi.waitFor(() => expect(asked).toHaveLength(2));
  runtime.showFields(["b"], {b: ["dapi"]});const read = runtime.nucleusTable("b", "r-b");runtime.showCards(["b"]);
  await give("b dapi");await give("b regions");await read;
  expect(table).toHaveBeenLastCalledWith("b", "r-b");expect(api.preview.mock.calls.filter(([path]) => String(path).includes("size=small"))).toHaveLength(1);
});

it("lets the list and the table of a field go on after some seconds without its picture", async () => {
  const {runtime} = await open(), table = vi.spyOn(runtime.adapter, "nucleusTable").mockResolvedValue({} as never);
  vi.useFakeTimers();
  try {
    runtime.showFields(["a"], {a: ["dapi"]});void runtime.nucleusTable("a", "r-a");
    await vi.advanceTimersByTimeAsync(3900);expect(table).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(200);expect(table).toHaveBeenCalledTimes(1);
  } finally {vi.useRealTimers();}
});

it("asks for the run and the corrections behind the picture, and is busy until then", async () => {
  const runtime = createWorkspaceRuntime(), later = () => api.request.mock.calls.map(([path]) => String(path)).filter(path => /runs\/current/.test(path));
  // As the screen does once it has the names.
  const stop = runtime.subscribe(() => {if (runtime.getSnapshot().data) {stop();runtime.showFields(["a"], {a: ["dapi"]});}}), opening = runtime.load("w");
  await give("a dapi");expect(later()).toEqual([]);expect(runtime.getSnapshot().busy).toBe(true);
  await give("a regions");await opening;
  expect(later()).toHaveLength(1);expect(runtime.getSnapshot()).toMatchObject({busy: false, loading: false});
});

it("keeps the message of what is asked for again until the answer", async () => {
  const {runtime, now, images} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await give("a dapi", true);await give("a regions");
  runtime.readMissed();expect([now().missing, now().again]).toEqual([["dapi"], ["dapi"]]);
  await give("a dapi");expect([images(), now().missing, now().again]).toEqual([["dapi"], undefined, []]);
});

it("asks again for an image and outlines that hang", async () => {
  const {runtime, images, outlines} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await vi.waitFor(() => expect(asked).toEqual(["a dapi", "a regions"]));
  runtime.readMissed();expect(asked).toHaveLength(2);
  runtime.readMissed(true);await vi.waitFor(() => expect(asked).toEqual(["a dapi", "a regions", "a dapi", "a regions"]));
  await give("a dapi");await give("a regions");
  expect([images(), outlines()]).toEqual([["dapi"], 1]);
});

it("does not take a result that does not come now for none when the analysis is read again", async () => {
  const {runtime, now} = await open(), answer = api.request.getMockImplementation()!;
  runtime.showFields(["a"], {a: ["dapi"]});await give("a dapi");await give("a regions");
  let changed = false;
  const other = JSON.parse(JSON.stringify({selection: answers["/selection"], results: answers["/adopted-results"]}).replaceAll("r-a", "r-c"));
  api.request.mockImplementation(async (path: string) => {
    if (path.includes("/region-result") && changed) throw Object.assign(new Error("busy_try_again"), {status: 503});
    if (changed && path.endsWith("/selection")) return other.selection;
    if (changed && path.endsWith("/adopted-results")) return other.results;
    return answer(path);
  });
  changed = true;await runtime.reload();
  expect([runtime.hasAnalysis("a"), now().results.nuclei?.revision]).toEqual([true, "r-c"]);
});

it("keeps an image that came with the second asking when the first one fails after it", async () => {
  const {runtime, now, images} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await vi.waitFor(() => expect(asked).toHaveLength(2));
  const first = waiting.get("a dapi")!, outlines = waiting.get("a regions")!;
  waiting.clear();runtime.readMissed(true);await vi.waitFor(() => expect([...waiting.keys()].sort()).toEqual(["a dapi", "a regions"]));
  await give("a dapi");await give("a regions");expect(images()).toEqual(["dapi"]);
  first(true);outlines();await new Promise(done => setTimeout(done, 20));
  expect([images(), now().missing, now().error]).toEqual([["dapi"], undefined, undefined]);
});

it("does not call an image lost that is asked for anew when the older asking fails", async () => {
  const {runtime, now, images} = await open();
  runtime.showFields(["a"], {a: ["dapi"]});await vi.waitFor(() => expect(asked).toHaveLength(2));
  const first = waiting.get("a dapi")!, outlines = waiting.get("a regions")!;
  waiting.clear();runtime.readMissed(true);await vi.waitFor(() => expect(waiting.size).toBe(2));
  first(true);outlines();await new Promise(done => setTimeout(done, 20));
  expect(now().missing).toBeUndefined();
  await give("a dapi");await give("a regions");expect(images()).toEqual(["dapi"]);
});
