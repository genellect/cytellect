import {beforeEach, describe, expect, it, vi} from "vitest";
const calls = vi.hoisted(() => ({request: vi.fn(), post: vi.fn(), preview: vi.fn(), revoke: vi.fn(), create: vi.fn(), demo: false}));
vi.mock("../showcase", () => ({showcaseActive: () => calls.demo}));
vi.mock("../api", () => ({API: "http://localhost:8000", CLOUD_MODE: false, get API_CONFIGURED() {return !calls.demo;}, request: calls.request, post: calls.post,
  fetchBlob: vi.fn(), fetchPrivateResponse: calls.preview, errorCodeMessage: (value: string) => value,
  ApiError: class extends Error {constructor(public code: string, public status: number) {super(code);}}}));
import {listChannel, loadReviewPreview, readListImage, releaseReviewPreview} from "./review-preview";

const nuclear = {id: "region-2d", version: "1.7.0", source: "stardist_nuclear", defining_channel_id: "c4", region_set_id: "nuclei", label: "Nuclei"};
const revisions = [
  {id: "n1", state: "succeeded", created: 1, config: {field_ids: ["f1"], recipe: nuclear}},
  {id: "bright", state: "succeeded", created: 2, config: {field_ids: ["f1"], recipe: {...nuclear, source: "fiji_positive_regions", region_set_id: "gfp_positive"}}},
  {id: "unadopted", state: "succeeded", created: 3, config: {field_ids: ["f1"], recipe: nuclear}},
];
const registered = {id: "f1", workspace_id: "latest", metadata: {}, image_info: {shape: [80, 120],
  channels: [{channel_id: "c4", label: "c4", stain: null}]}};
/** What `adopted-results` says of a revision's field, without its regions. */
const summary = (revision_id: string, recipe: object, field_id = "f1", regions = 1) => ({field_id, revision_id, recipe, measurement: null, protocol_version: "3.0.0", exclusions: [], backgrounds: {}, confirmed_channel_ids: [],
  mask_revision_id: "mask1", regions, channels: ["c4"], saturated: [], channel_provenance: [], stains: {c4: null}, failure: null});
/** The results the fields use, as the recorded demo reads them (the revisions) and as a workspace does (their summaries). */
function adopted(records: typeof revisions) {
  fixtures["/v1/workspaces/latest/revisions"] = records;
  fixtures["/v1/workspaces/latest/adopted-results"] = records.filter(record => record.id !== "unadopted").map(record => summary(record.id, record.config.recipe));
}
let fixtures: Record<string, unknown>;
beforeEach(() => {
  vi.clearAllMocks(); calls.demo = false;
  fixtures = {
    "/v1/session": {authenticated: true},
    "/v1/workspaces": [{id: "old", created: 1, expires: 9e10}, {id: "latest", created: 2, expires: 9e10}, {id: "deleted", created: 3, expires: 9e10, deleted: true}],
    "/v1/workspaces/latest": {id: "latest", title: "Saved workspace"},
    "/v1/workspaces/latest/region-fields": [registered],
    "/v1/workspaces/latest/selection": {version: 1, entries: [{id: "f1", field_id: "f1", revision_id: "bright", exclusion_reason: null, target_revisions: {nuclei: "n1", gfp: "bright"}}]},
    "/v1/workspaces/latest/channel-assignments": {version: 0, assignments: []},
    "/v1/revisions/n1/region-result?field_id=f1": {report: {revision_id: "n1", field_tables: {f1: {rows: [{region_id: 17, channel_id: "c4", mean: 20, area_px: 4}]}}, field_failures: [], exclusions: []},
      masks: {regions: [{id: 17, points: [[2, 2], [4, 2], [4, 4]]}], metadata: {mask_revision_id: "mask1"}}, config: {recipe: nuclear, measurement: null, backgrounds: {}, confirmed_channel_ids: []}},
  };
  adopted(revisions);
  calls.request.mockImplementation(async (path: string, options?: RequestInit) => {
    if (options?.method && options.method !== "GET") throw new Error("mutation forbidden");
    if (!(path in fixtures)) throw new Error("unregistered fixture");
    return structuredClone(fixtures[path]);
  });
  calls.preview.mockResolvedValue(new Response(new Blob(["synthetic fixture"]), {status: 200}));
  calls.create.mockReturnValue("blob:test-preview");
  vi.stubGlobal("URL", Object.assign(URL, {createObjectURL: calls.create, revokeObjectURL: calls.revoke}));
});

describe.each([["the recorded demo", true], ["a workspace", false]])("stage-one read-only review loader: %s", (_, demo) => {
  beforeEach(() => {calls.demo = demo;});
  it("asks for the reads its data has", async () => {
    await loadReviewPreview("latest");
    const asked = calls.request.mock.calls.map(([path]) => String(path));
    expect(asked.includes("/v1/workspaces/latest/revisions")).toBe(demo);
    expect(asked.includes("/v1/workspaces/latest/adopted-results")).toBe(!demo);
  });
  it("says that an image has adopted results also when one could not be read, and that unread roles are not none",async () => {
    expect(await loadReviewPreview("latest")).not.toHaveProperty("rolesUnread");
    delete fixtures["/v1/revisions/n1/region-result?field_id=f1"];delete fixtures["/v1/workspaces/latest/channel-assignments"];
    const data = await loadReviewPreview("latest", undefined, {shown: new Set(["f1"])});
    expect(data.rolesUnread).toBe(true);expect(data.source).toBeUndefined();expect(data.fields[0]).toMatchObject({adopted: true, restsOn: ["c4"]});expect(data.fields[0].results.nuclei).toBeUndefined();
    fixtures["/v1/workspaces/latest/selection"] = {version: 1, entries: []};
    expect((await loadReviewPreview("latest")).fields[0].adopted).toBeUndefined();
  });
  it("labels a field with its saved registration name, and numbers older unnamed fields", async () => {
    fixtures["/v1/workspaces/latest/region-fields"] = [{...registered, display_name: "A01"}, {...registered, id: "f2", display_name: null}];
    const data = await loadReviewPreview("latest");
    expect(data.fields.map(field => field.label)).toEqual(["A01", "視野 2"]);
  });
  it("reads the image of the requested field alone, and a workspace no image: the runtime reads those on the screen", async () => {
    fixtures["/v1/workspaces/latest/region-fields"] = [registered, {...registered,id:"f2"}];
    const data = await loadReviewPreview("latest",["f2"]);
    expect(data.fields.map(field=>field.id)).toEqual(demo ? ["f2"] : ["f1", "f2"]);
    expect(calls.preview.mock.calls.map(([path])=>path)).toEqual(demo ? ["/v1/region-fields/f2/preview?channel_id=c4&gain=1"] : []);
    expect(calls.request.mock.calls.some(([path])=>String(path).includes("/n1/region-"))).toBe(false);
  });
  it("asks for the small image of a list, which the recording does not have", async () => {
    expect(await readListImage("f 1", "c4")).toEqual({url: "blob:test-preview", blank: false});
    expect(calls.preview.mock.calls).toEqual([[`/v1/region-fields/f%201/preview?channel_id=c4&gain=1${demo ? "" : "&size=small"}`]]);
  });
  it("loads newest live workspace and only adopted biological masks without inferring a cell or c4 stain", async () => {
    const data = await loadReviewPreview(undefined, undefined, {shown: new Set(["f1"])});
    expect(data.workspaceId).toBe("latest");
    expect(data.fields[0]).toMatchObject({width: 120, height: 80, channels: [{id: "c4", stain: null, role: null}]});
    expect(data.fields[0].results.nuclei?.masks.regions[0].id).toBe(17);
    expect(data.fields[0].nuclearChannelId).toBe("c4");
    expect(Object.keys(data.fields[0].results)).toEqual(["nuclei"]);
    expect(calls.request.mock.calls.some(([path]) => String(path).includes("bright/region-") || String(path).includes("unadopted/region-"))).toBe(false);
    expect(calls.post).not.toHaveBeenCalled();
    if (!demo) return;
    expect(data.fields[0].previewDisplay?.c4.status).toBe("missing");
    releaseReviewPreview(data);
    expect(calls.revoke).toHaveBeenCalledWith("blob:test-preview");
  });
  it("keeps where a stain name came from, so a name read from the file name can be checked", async () => {
    fixtures["/v1/workspaces/latest/region-fields"] = [{...registered, image_info: {...registered.image_info,
      channels: [{channel_id: "dapi", label: "dapi", stain: "DAPI", identity_source: "filename"}]}}];
    const data = await loadReviewPreview("latest");
    expect(data.fields[0].channels[0]).toMatchObject({id: "dapi", stain: "DAPI", stainSource: "filename"});
  });
  it("calls a channel without a stain as its file calls it once its role is saved, and does not show a stain taken away again", async () => {
    fixtures["/v1/workspaces/latest/region-fields"] = [{...registered, image_info: {...registered.image_info,
      channels: [{channel_id: "c1", label: "AF647", stain: null, identity_source: "unresolved"}, {channel_id: "c2", label: "DAPI", stain: "DAPI", identity_source: "ome_metadata"}]}}];
    fixtures["/v1/workspaces/latest/channel-assignments"] = {version: 2, assignments: [{channel_id: "c1", stain: null, role: "measure"}, {channel_id: "c2", stain: null, role: "measure"}]};
    expect((await loadReviewPreview("latest")).fields[0].channels.map(({label}) => label)).toEqual(["AF647", "c2"]);
  });
  it("retains the field with explicit failures and applies only persisted channel assignments", async () => {
    fixtures["/v1/workspaces/latest/channel-assignments"] = {version: 2, assignments: [{channel_id: "c4", stain: "GFP", role: "measure"}]};
    (fixtures["/v1/revisions/n1/region-result?field_id=f1"] as {masks: unknown}).masks = null;
    calls.preview.mockRejectedValue(new Error("private details must not propagate"));
    const data = await loadReviewPreview("latest", undefined, {shown: new Set(["f1"])});
    expect(data.channels[0]).toMatchObject({id: "c4", stain: "GFP", role: "measure", stainSource: "assignment"});
    expect(data.fields[0].results).toEqual({});
    expect(data.fields[0].nuclearChannelId).toBeUndefined();
    expect(data.fields[0].error).toContain("採用した領域または測定値を読み込めません");
    if (demo) expect(data.fields[0].error).toContain("画像プレビューを読み込めません");
    expect(data.fields[0].error).not.toContain("private");
    expect(calls.post).not.toHaveBeenCalled();
  });
  it("does not resurrect a historical mask when no revision is adopted", async () => {
    fixtures["/v1/workspaces/latest/selection"] = {version: 2, entries: [{id: "f1", field_id: "f1", revision_id: null, target_revisions: {}}]};
    const data = await loadReviewPreview("latest");
    expect(data.fields[0].results).toEqual({});
    expect(data.fields[0].nuclearChannelId).toBeUndefined();
    expect(calls.request.mock.calls.some(([path]) => String(path).startsWith("/v1/revisions/"))).toBe(false);
  });
  it("loads only drawn or found cells as cells", async () => {
    adopted([{id:"n1",state:"succeeded",created:1,config:{field_ids:["f1"],recipe:{...nuclear,version:"1.0.0",source:"manual",region_set_id:"cell"}}}]);
    fixtures["/v1/workspaces/latest/selection"] = {version:2,entries:[{id:"f1",field_id:"f1",revision_id:"n1",target_revisions:{cell:"n1"}}]};
    const data=await loadReviewPreview("latest");expect(Object.keys(data.fields[0].results)).toEqual(["cell"]);expect(data.fields[0].nuclearChannelId).toBeUndefined();
    adopted([{id:"n1",state:"succeeded",created:1,config:{field_ids:["f1"],recipe:{...nuclear,source:"fiji_positive_regions",region_set_id:"cell"}}}]);
    expect((await loadReviewPreview("latest")).fields[0].results).toEqual({});
  });
  it("keeps the cells that Cellpose found beside the nuclei in use, also where an earlier version saved them without their name", async () => {
    const at={field_ids:["f1"]};calls.preview.mockImplementation(async()=>new Response(new Blob(["synthetic fixture"]),{status:200}));
    adopted([{id:"n1",state:"succeeded",created:1,config:{...at,recipe:nuclear}},
      {id:"cells",state:"succeeded",created:2,config:{...at,recipe:{...nuclear,version:"1.8.0",source:"cellpose_cell",region_set_id:"cell",defining_channel_id:"c5"}}}]);
    const saved=structuredClone(fixtures["/v1/revisions/n1/region-result?field_id=f1"]) as {report:{revision_id:string}};
    fixtures["/v1/revisions/cells/region-result?field_id=f1"]={...saved,report:{...saved.report,revision_id:"cells"}};
    for(const [revision_id,target_revisions] of [["n1",{nuclei:"n1",cell:"cells"}],["cells",{nuclei:"n1",cell:"cells"}],["cells",{nuclei:"n1"}]] as const){
      fixtures["/v1/workspaces/latest/selection"]={version:2,entries:[{id:"f1",field_id:"f1",revision_id,target_revisions}]};
      const {fields:[field]}=await loadReviewPreview("latest");
      expect([field.results.nuclei?.revision,field.results.cell?.revision,field.nuclearChannelId,field.error]).toEqual(["n1","cells","c4",undefined]);
    }
  });
  it("reports an empty account without creating a workspace", async () => {
    fixtures["/v1/workspaces"] = [];
    await expect(loadReviewPreview()).rejects.toThrow("no_saved_workspace");
    expect(calls.post).not.toHaveBeenCalled();
  });
});
describe("a workspace of many fields", () => {
  const ids = Array.from({length: 150}, (_, index) => `f${index + 1}`);
  beforeEach(() => {
    fixtures["/v1/workspaces/latest/region-fields"] = ids.map((id, index) => ({...registered, id, display_name: `A${String(ids.length - index).padStart(3, "0")}`}));
    fixtures["/v1/workspaces/latest/adopted-results"] = ids.map((id, index) => summary(`n-${id}`, nuclear, id, index));
    fixtures["/v1/workspaces/latest/selection"] = {version: 1, entries: ids.map(id => ({id, field_id: id, revision_id: `n-${id}`, exclusion_reason: null, target_revisions: {nuclei: `n-${id}`}}))};
    for (const id of ids) fixtures[`/v1/revisions/n-${id}/region-result?field_id=${id}`] = {report: {revision_id: `n-${id}`, field_tables: {[id]: {rows: [{region_id: 17, channel_id: "c4", mean: 20, area_px: 4}]}}, field_failures: [], exclusions: []},
      masks: {regions: [{id: 17, points: [[2, 2], [4, 2], [4, 4]]}], metadata: {mask_revision_id: "mask1"}}, config: {recipe: nuclear, measurement: null, backgrounds: {}, confirmed_channel_ids: []}};
  });
  const read = () => calls.request.mock.calls.map(([path]) => String(path)).filter(path => path.includes("/region-result"));
  it("lists every field at once and reads the regions of the one on screen, and no image", async () => {
    const data = await loadReviewPreview("latest", undefined, {shown: new Set(["f7"])});
    expect(data.fields).toHaveLength(150);
    expect(read()).toEqual(["/v1/revisions/n-f7/region-result?field_id=f7"]);
    expect(calls.preview).not.toHaveBeenCalled();
    const [shown, other] = ["f7", "f99"].map(id => data.fields.find(field => field.id === id)!);
    expect(shown.results.nuclei?.masks.regions).toHaveLength(1);expect(shown.results.nuclei?.summary).toBeUndefined();
    // Of the others the list knows how many regions they have, and their images are read when they come on the screen.
    expect(other.results.nuclei).toMatchObject({revision: "n-f99", rows: [], masks: {regions: [], metadata: {mask_revision_id: "mask1"}}, summary: {regions: 98, channels: ["c4"], saturated: []}});
    expect(other.previews).toEqual({});expect(other.nuclearChannelId).toBe("c4");expect(other.error).toBeUndefined();
    // However many fields there are, the workspace is read with the same requests.
    expect(calls.request).toHaveBeenCalledTimes(8);
  });
  it("reads no regions while nothing is on the screen", async () => {
    await loadReviewPreview("latest");
    expect(read()).toEqual([]);
  });
  it("keeps the images it has when it is read again", async () => {
    const first = await loadReviewPreview("latest"), field = first.fields.find(({id}) => id === "f7")!;
    field.previews = {c4: "blob:held"};field.previewDisplay = {c4: {status: "missing"} as never};
    const again = await loadReviewPreview("latest", undefined, {shown: new Set(["f8"]), reuse: first});
    expect(again.fields.find(({id}) => id === "f7")!.previews).toEqual({c4: "blob:held"});
  });
  it("says so when a field's summary has no result to show", async () => {
    (fixtures["/v1/workspaces/latest/adopted-results"] as Array<{failure: string | null}>)[3].failure = "region_field_analysis_failed";
    const data = await loadReviewPreview("latest", undefined, {shown: new Set(["f7"])});
    expect(data.fields.find(field => field.id === "f4")).toMatchObject({results: {}, error: "採用した領域または測定値を読み込めません。"});
  });
});

describe("the channel that a list shows", () => {
  const channel = (id: string, role: "nuclear" | "measure" | null = null) => ({id, label: id, stain: null, role}), three = ["red", "green", "blue"].map(id => channel(id));
  const read = (more: object) => ({lines: [], note: null, how: {colours: [], ...more} as never});
  it("is the nuclei, wherever they are known from", () => {
    expect(listChannel({channels: three, nuclearChannelId: "blue"})).toBe("blue");
    expect(listChannel({channels: [channel("edu", "measure"), channel("dapi", "nuclear")]})).toBe("dapi");
    expect(listChannel({channels: three, read: read({nuclei: "green"})})).toBe("green");
  });
  it("is else the first stain that shows anything, and no light through the sample", () => {
    expect(listChannel({channels: three, blank: ["red", "green"]})).toBe("blue");expect(listChannel({channels: three, blank: ["red", "green", "blue"]})).toBe("red");
    expect(listChannel({channels: three, read: read({colours: [{channel_id: "red", transmitted: true}]})})).toBe("green");
    expect(listChannel({channels: [channel("td")], read: read({colours: [{channel_id: "td", transmitted: true}]})})).toBe("td");
  });
});
