import {afterEach, describe, expect, it, vi} from "vitest";
import {ApiError} from "../api";
import {comparisonPollDelay, assertWorkspaceConnection, automaticBackground, channelSpecification, createApiAdapter, displayNameOf, figureIdentity, nuclearRecipe, type SavedResult, type Transport} from "./api-adapter";
import {setIncludePreviews} from "./ai-settings";
import type {ChannelDefinition} from "./grouping";

const channel: ChannelDefinition = {token: "channel2", stain: null, role: "nuclear", evidence: "user"};
const result: SavedResult = {revision: "r1", field: "f1", rows: [], masks: {regions: [], metadata: {mask_revision_id: "m1"}}, exclusions: []};
function fake(handler: (path: string, options?: RequestInit) => Promise<unknown>, postHandler?: (path: string, body?: unknown) => Promise<unknown>) {
  let selection = {version: 0, entries: [{id: "f1", field_id: "f1", revision_id: "r1", exclusion_reason: null}]};
  // `region-result` answers what the three reads it replaces answer for the same revision and field (#317 A4).
  const combined = async (path: string) => {
    const [, revision, field] = /^\/v1\/revisions\/([^/]+)\/region-result\?field_id=(.+)$/.exec(path)!;
    const report = await handler(`/v1/revisions/${revision}/region-measurements`);
    const masks = await handler(`/v1/revisions/${revision}/region-masks?field_id=${field}`).catch(() => null);
    const record = await handler(`/v1/revisions/${revision}`).catch(() => null) as {config?: object} | null;
    return {report, masks, config: {recipe: null, ...(record?.config ?? {})}};
  };
  const request = vi.fn((path: string, options?: RequestInit) => path.endsWith("/selection") ? Promise.resolve(selection) : path.includes("/region-result?") ? combined(path) : handler(path, options)) as unknown as Transport["request"];
  const action = postHandler ?? (async () => ({job_id: "j1", revision_id: "r1"}));
  const post = vi.fn((path: string, body?: unknown) => {if (path.endsWith("/selection")) {const next = body as typeof selection; selection = {...next, version: next.version + 1}; return Promise.resolve(selection);} return action(path, body);}) as unknown as Transport["post"];
  return {adapter: createApiAdapter({request, post, wait: async () => {}}), request, post};
}
describe("real workspace transport boundaries", () => {
  it("reads again only the fields whose selected revision changes before a comparison (#347)",async()=>{
    const {adapter,request,post}=fake(async path=>path.endsWith("/region-measurements")
      ?{revision_id:"r2",protocol_version:"4.0.0",field_failures:[],exclusions:[],field_tables:{f1:{rows:[]}}}:path.includes("/region-masks?")?{metadata:{}}:{});
    const read=()=>vi.mocked(request).mock.calls.filter(([path])=>path.includes("/region-result?")).map(([path])=>path);
    await adapter.selectRevisions("w1",[{revision:"r1",field:"f1"}]);
    expect(read()).toEqual([]);expect(post).not.toHaveBeenCalled();
    const selection=await adapter.selectRevisions("w1",[{revision:"r2",field:"f1"}]);
    expect(read()).toEqual(["/v1/revisions/r2/region-result?field_id=f1"]);expect(selection!.entries[0].revision_id).toBe("r2");
  });
  it("checks a comparison's job often at first, then every half second (#347)",()=>{
    expect([0,5999,6000,60000].map(comparisonPollDelay)).toEqual([150,150,500,500]);
  });
  it("sends one file and its registration route to the inspection without a workspace or a selection write",async()=>{
    const file=new File([new Uint8Array([1,2,3])],"synthetic-bytes.tif");
    const answer={kind:"ome",role:"image",code:null,sha256:"a".repeat(64),bytes:3,shape:[2,2],dtype:"uint16",channel_names:["DAPI",null],thumbnail_png:null};
    const controller=new AbortController();
    const {adapter,request,post}=fake(async(path,options)=>{
      expect(path).toBe("/v1/intake/inspect");
      expect(options?.method).toBe("POST");expect(options?.signal).toBe(controller.signal);
      const form=options?.body as FormData;
      expect([...form.keys()].sort()).toEqual(["file","kind"]);
      expect(form.get("kind")).toBe("ome");
      expect(await (form.get("file") as File).arrayBuffer()).toEqual(await file.arrayBuffer());
      return answer;
    });
    await expect(adapter.inspect(file,"ome",controller.signal)).resolves.toEqual(answer);
    expect(request).toHaveBeenCalledTimes(1);expect(post).not.toHaveBeenCalled();
  });
  it("uploads OME bytes once with an import identity and keeps existing adoption on deduplication",async()=>{
    const file=new File([new Uint8Array([1,2,3])],"fixture.ome.tif");
    const {adapter}=fake(async(path,options)=>{
      expect(path).toBe("/v1/workspaces/w1/region-fields/ome");
      const form=options?.body as FormData;
      expect(form.get("client_upload_id")).toBe("ome-import");
      expect(form.get("display_name")).toBe("fixture.ome.tif");
      expect(await (form.get("ome") as File).arrayBuffer()).toEqual(await file.arrayBuffer());
      return {id:"f1",workspace_id:"w1",metadata:{},image_info:{shape:[2,2],channels:[{channel_id:"c1",label:"DAPI",stain:"DAPI"}]}};
    });
    await adapter.registerImports("w1", [{id: "ome-import"}]);
    const saved=await adapter.uploadOme("w1",file,"ome-import");
    expect(saved.image_info.channels[0].stain).toBe("DAPI");
    expect(adapter.selection()?.entries).toEqual([{id:"f1",field_id:"f1",revision_id:"r1",exclusion_reason:null}]);
  });
  it("retains confirmed ROI policy and coordinates when excluding a measured region",async()=>{
    const backgrounds={f1:{channel2:{polygon:[[0,0],[2,0],[2,2]] as Array<[number,number]>,confirmed:true as const}}};
    const provenance=[{channel:{channel_id:"channel2"},background_mask_sha256:"a".repeat(64),background_pixel_count:3,background_median:7}];
    const {adapter,post}=fake(async path=>path==="/v1/jobs/j1"?{id:"j1",state:"succeeded"}:path.includes("region-masks")?result.masks:path==="/v1/revisions/r1"?{config:{backgrounds,confirmed_channel_ids:["channel2"]}}:{revision_id:"r1",protocol_version:"1.0.0",field_tables:{f1:{rows:[],channel_provenance:provenance}},field_failures:[],exclusions:[]});
    const saved=await adapter.readResult("r1","f1",nuclearRecipe(channel));
    expect(saved.measurement).toBeNull();expect(saved.backgrounds).toEqual(backgrounds);
    // The background the values were corrected by, for the statistics to tell a redrawn ROI apart (#257 NS-04).
    expect(saved.channelProvenance).toEqual(provenance);
    await adapter.correct("w1",saved,"exclude",17,nuclearRecipe(channel));
    expect(post).toHaveBeenCalledWith("/v1/revisions/r1/region-reconfigure",expect.objectContaining({measurement:null,backgrounds,confirmed_channel_ids:["channel2"]}));
  });
  it("reads one field of a revision in one request, with the same result and refusals as before (#317 A4)", async () => {
    const report = {revision_id: "r1", protocol_version: "3.0.0", field_tables: {f1: {rows: [{region_id: 1, channel_id: "channel2", area_px: 4, area_um2: null, mean: 2, median: 2, integrated: 8}]}}, field_failures: [{field_id: "f2", reason: "no_nuclei"}], exclusions: []};
    const config = {recipe: {...nuclearRecipe(channel), region_set_id: "nucleoli"}, measurement: {version: "1.1.0", mode: "raw_intensity"}, backgrounds: {}, confirmed_channel_ids: []};
    const request = vi.fn(async (path: string) => path.includes("field_id=f1") ? {report, masks: result.masks, config} : {report, masks: null, config}) as unknown as Transport["request"];
    const adapter = createApiAdapter({request, wait: async () => {}});
    expect(await adapter.readResult("r1", "f1")).toEqual({regionSet: "nucleoli", revision: "r1", field: "f1", rows: report.field_tables.f1.rows, masks: result.masks,
      exclusions: [], protocol: "3.0.0", measurement: config.measurement, backgrounds: {}, confirmedChannelIds: []});
    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith("/v1/revisions/r1/region-result?field_id=f1", undefined);
    await expect(adapter.readResult("r1", "f2")).rejects.toThrow("この視野の解析に失敗しました（no_nuclei）");
    await expect(adapter.readResult("r1", "f3")).rejects.toThrow("この視野の測定値がありません");
    await expect(adapter.readResult("r2", "f1")).rejects.toThrow("解析版");
  });
  it("reads a followed run every half second, and waits longer only to retry a lost connection", async () => {
    const waits: Array<number | undefined> = [];let calls = 0;
    const request = vi.fn(async () => {calls++;if (calls === 2) throw new TypeError("Failed to fetch");return {id: "run", state: calls < 4 ? "running" : "succeeded", steps: []};}) as unknown as Transport["request"];
    const adapter = createApiAdapter({request, wait: async (ms?: number) => {waits.push(ms);}});
    await adapter.waitWorkspaceRun("w1", "run");
    expect(waits).toEqual([500, undefined, 500]);
  });
  it("reads a preview candidate without changing the adoption ledger", async () => {
    const {adapter,post}=fake(async path=>path==="/v1/jobs/j1"?{id:"j1",state:"succeeded"}:path.includes("region-masks")?result.masks:{revision_id:"r1",field_tables:{f1:{rows:[]}},field_failures:[],exclusions:[]});
    const candidate=await adapter.run("w1","f1",nuclearRecipe(channel),undefined,undefined,{adopt:false});
    expect(candidate.revision).toBe("r1");expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/v1/workspaces/w1/region-analyses",expect.anything());
    expect(post).not.toHaveBeenCalledWith("/v1/workspaces/w1/selection",expect.anything());
  });
  it("sizes detection from the nuclei by default and versions an explicitly selected detection scale", () => {
    // Without an explicit size, the detection copy follows the size of the nuclei.
    expect(nuclearRecipe(channel)).toMatchObject({version: "1.9.0", detection_scale: "nuclear-size/1.2.0"});
    expect(nuclearRecipe(channel)).not.toHaveProperty("detection_max_side_px");
    expect(nuclearRecipe(channel, 320)).toMatchObject({version: "1.5.0", detection_max_side_px: 320, defining_channel_id: "channel2"});
    for (const invalid of [0, 63, 2049, 320.5, NaN]) expect(() => nuclearRecipe(channel, invalid)).toThrow();
  });
  it("saves the listed field name with the upload, only as a valid label", async () => {
    let specification: Record<string, unknown> = {};
    const {adapter} = fake(async (_path, options) => {specification = JSON.parse(String((options?.body as FormData).get("specification"))); return {id: "f1", workspace_id: "w1", image_info: {shape: [2, 2], channels: []}, metadata: {}};});
    await adapter.registerImports("w1", [{id: "pending"}]);
    await adapter.upload("w1", {key: "import-batch/plate/A01", files: {channel2: {path: "plane.tif", size: 1}}, candidates: {}}, [channel], new Map([["plane.tif", new File(["x"], "plane.tif")]]), "pending");
    expect(specification.display_name).toBe("A01");
    expect(displayNameOf("import-batch/ B02 ")).toEqual({display_name: "B02"});
    expect(displayNameOf("import-batch/")).toEqual({});
    expect(displayNameOf("x".repeat(121))).toEqual({});
    expect(displayNameOf("bad\u0007name")).toEqual({});
  });
  it("merges a deduplicated upload without changing the existing adopted revision", async () => {
    const {adapter} = fake(async () => ({id: "f1", workspace_id: "w1", image_info: {shape: [2, 2], channels: []}, metadata: {}}));
    await adapter.registerImports("w1", [{id: "pending"}]);
    await adapter.upload("w1", {key: "incoming", files: {channel2: {path: "plane.tif", size: 1}}, candidates: {}}, [channel], new Map([["plane.tif", new File(["x"], "plane.tif")]]), "pending");
    expect(adapter.selection()!.entries).toEqual([{id: "f1", field_id: "f1", revision_id: "r1", exclusion_reason: null}]);
  });
  it("writes the rows of the next images together, and joins what was uploaded with the next write (I07)", async () => {
    let made = 0;const {adapter, post} = fake(async () => ({id: `new${++made}`, workspace_id: "w1", image_info: {shape: [2, 2], channels: []}, metadata: {}}));
    const file = new File(["x"], "plane.tif"), send = (id: string) => adapter.upload("w1", {key: id, files: {channel2: {path: "plane.tif", size: 1}}, candidates: {}}, [channel], new Map([["plane.tif", file]]), id);
    const rows = (names: string[]) => names.map(id => ({id, intake: {names: [`${id}.tif`], state: "pending" as const}}));
    await adapter.registerImports("w1", rows(["a", "b", "c"]));
    expect(post).toHaveBeenCalledTimes(1);expect(adapter.selection()!.entries).toHaveLength(4);
    await send("a");await send("b");
    // Held here at once, and not written for each image.
    expect(post).toHaveBeenCalledTimes(1);expect(adapter.selection()!.entries[1]).toMatchObject({id: "a", field_id: "new1", intake: {names: ["a.tif"], state: "registered"}});
    // c was not sent after all: its row goes with the write that joins the other two.
    await adapter.saveImports("w1", ["c"]);
    expect(post).toHaveBeenCalledTimes(2);expect(vi.mocked(post).mock.calls[1][1]).toMatchObject({version: 1, entries: [{id: "f1"}, {id: "a", field_id: "new1"}, {id: "b", field_id: "new2"}]});
    await adapter.saveImports("w1");await adapter.registerImports("w1", []);
    expect(post).toHaveBeenCalledTimes(2);
  });
  it("asks a followed run for what changed, and keeps the other steps as they were read", async () => {
    const step = (field_id: string, state: string) => ({field_id, target: "nuclei", state}), answers = [
      {id: "run", state: "running", sequence: 4, steps: [step("f1", "succeeded"), step("f2", "queued"), step("f3", "pending")]},
      {id: "run", state: "succeeded", sequence: 6, steps: [step("f3", "succeeded"), step("f2", "failed")]}];
    const paths: string[] = [], request = vi.fn(async (path: string) => {paths.push(path);return answers.shift();}) as unknown as Transport["request"];
    const run = await createApiAdapter({request, wait: async () => {}}).waitWorkspaceRun("w1", "run");
    expect(paths).toEqual(["/v1/workspaces/w1/runs/run?results=true", "/v1/workspaces/w1/runs/run?results=true&since=4"]);
    expect(run.steps.map(value => [value.field_id, value.state])).toEqual([["f1", "succeeded"], ["f2", "failed"], ["f3", "succeeded"]]);expect(run.state).toBe("succeeded");
  });
  it("explicitly recovers an orphan field without adopting old results or failed slots", async () => {
    const {adapter, post} = fake(async () => ({}));
    const entry = await adapter.recoverField("w1", "orphan-field");
    expect(entry).toMatchObject({field_id: "orphan-field", revision_id: null, exclusion_reason: null});
    expect(adapter.selection()!.entries).toHaveLength(2);
    expect(post).toHaveBeenCalledTimes(1);
    expect(await adapter.recoverField("w1", "orphan-field")).toEqual(entry);
    expect(post).toHaveBeenCalledTimes(1);
  });
  it("refuses a public page connecting to loopback even if an API origin was configured", () => {
    expect(() => assertWorkspaceConnection("example.vercel.app", "http://127.0.0.1:8000")).toThrow("公開サイト");
    expect(() => assertWorkspaceConnection("127.0.0.1", "http://127.0.0.1:8000")).not.toThrow();
    expect(() => assertWorkspaceConnection("app.example.org", "https://api.example.org")).not.toThrow();
  });
  it("records inference and an explicit nuclear-role choice without inventing confirmations or a stain", () => {
    expect(channelSpecification({...channel, role: null, evidence: "filename"})).toMatchObject({identity_source: "filename", stain: null});
    expect(channelSpecification(channel)).not.toHaveProperty("identity_confirmed");
    expect(nuclearRecipe(channel)).toMatchObject({version: "1.9.0", nuclear_role_source: "user_selected_role", defining_channel_id: "channel2"});
    expect(nuclearRecipe(channel)).not.toHaveProperty("nuclear_stain_confirmed");
    expect(() => nuclearRecipe({...channel, role: null})).toThrow();
  });
  it("does not substitute another revision's measurements or retry a failed run silently", async () => {
    const {adapter, post} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state: "succeeded"} : {revision_id: "other", field_failures: [], field_tables: {f1: {rows: []}}, exclusions: []});
    await expect(adapter.run("w1", "f1", nuclearRecipe(channel))).rejects.toThrow("解析版");
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith("/v1/workspaces/w1/region-analyses", expect.objectContaining({measurement: {version: "1.3.0", mode: "raw_intensity"}, backgrounds: {}}));
  });
  it("sends the automatic background policy only when asked and keeps it as a separate run", async () => {
    const {adapter, post} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state: "succeeded"} : {revision_id: "other", field_failures: [], field_tables: {f1: {rows: []}}, exclusions: []});
    await expect(adapter.run("w1", "f1", nuclearRecipe(channel), undefined, automaticBackground)).rejects.toThrow("解析版");
    expect(post).toHaveBeenCalledWith("/v1/workspaces/w1/region-analyses", expect.objectContaining({measurement: {version: "1.2.0", mode: "automatic_background"}, backgrounds: {}}));
  });
  it("sends split with one region and its polygon, and merge with the chosen regions and no polygon", async () => {
    const square: Array<[number, number]> = [[0, 0], [2, 0], [2, 2]];
    const recipe = nuclearRecipe(channel);
    for (const [operation, region, merged] of [["split", 4, []], ["merge", undefined, [3, 5]]] as const) {
      const {adapter, post} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state: "succeeded"} : {revision_id: "other", field_failures: [], field_tables: {}, exclusions: []});
      await expect(adapter.editMask("w1", result, recipe, operation, [...square], region, [...merged])).rejects.toThrow();
      expect(post).toHaveBeenCalledWith("/v1/revisions/r1/region-edits", expect.objectContaining(operation === "split" ? {operation, ids: [4], polygon: square} : {operation, ids: [3, 5], polygon: []}));
    }
    const {adapter, post} = fake(async () => ({}));
    await expect(adapter.editMask("w1", result, recipe, "merge", [], undefined, [3])).rejects.toThrow("修正する領域");
    expect(post).not.toHaveBeenCalledWith("/v1/revisions/r1/region-edits", expect.anything());
  });
  it("never resubmits after an uncertain POST or a polling connection failure", async () => {
    const uncertain = fake(async () => [], async () => {throw new TypeError("network");});
    await expect(uncertain.adapter.run("w1", "f1", nuclearRecipe(channel))).rejects.toThrow();
    await expect(uncertain.adapter.run("w1", "f1", nuclearRecipe(channel))).rejects.toThrow("受付状態");
    expect(uncertain.post).toHaveBeenCalledTimes(1);
    const polling = fake(async () => {throw new TypeError("network");});
    await expect(polling.adapter.run("w1", "f1", nuclearRecipe(channel))).rejects.toThrow();
    await expect(polling.adapter.run("w1", "f1", nuclearRecipe(channel))).rejects.toThrow();
    expect(polling.post).toHaveBeenCalledTimes(1);
  });
  it("creates a new job when the defining channel changes", async () => {
    const {adapter, post} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state: "succeeded"} : {revision_id: "different", field_failures: [], field_tables: {}});
    await expect(adapter.run("w1", "f1", nuclearRecipe(channel))).rejects.toThrow("解析版");
    await expect(adapter.run("w1", "f1", {...nuclearRecipe(channel), defining_channel_id: "channel3"})).rejects.toThrow("解析版");
    expect(post).toHaveBeenCalledTimes(2);
  });
  it("retains the exact mask version and parent for a delete", async () => {
    const {adapter, post} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state: "succeeded"} : path.includes("region-masks") ? result.masks : {revision_id: "r1", field_tables: {f1: {rows: []}}, field_failures: [], exclusions: []});
    await adapter.correct("w1", result, "delete", 7, nuclearRecipe(channel));
    expect(post).toHaveBeenNthCalledWith(1, "/v1/workspaces/w1/current", {revision_id: "r1"});
    expect(post).toHaveBeenNthCalledWith(2, "/v1/revisions/r1/region-edits", expect.objectContaining({ids: [7], expected_mask_revision_id: "m1"}));
  });
  it("sends several edits as one that outlives the page, under a number of its own, and the service uses it by itself", async () => {
    let state = "failed";
    const {adapter, post, request} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state, error: "overlap_requires_explicit_merge"}
      : path.endsWith("/adopt") ? {version: 3, entries: [{id: "f1", field_id: "f1", revision_id: "r0", exclusion_reason: null}]} : {job_id: "j1", revision_id: "n1"});
    const steps = [{operation: "delete" as const, ids: [7], polygon: []}, {operation: "add" as const, ids: [], polygon: [[1, 1], [2, 1], [2, 2]] as [number, number][]}], calls = () => vi.mocked(request).mock.calls as unknown as Array<[string, RequestInit | undefined]>;
    const plan = {from: "r1", steps, revision: "n1", over: ["r0", "r1"]}, sent = vi.fn(() => {expect(calls().some(([path]) => path.endsWith("region-edits"))).toBe(false);}), read = vi.fn(async (revision: string) => ({...result, revision}));
    await expect(adapter.saveOutlines("w1", "f1", nuclearRecipe(channel), plan, sent, read)).rejects.toThrow("ほかの領域と重なっています。");
    // Nothing is said about the result that is open: another image may be.
    expect(post).not.toHaveBeenCalled();expect(sent).toHaveBeenCalledOnce();
    const [, asked] = calls().find(([path]) => path === "/v1/revisions/r1/region-edits")!;
    expect(asked).toMatchObject({method: "POST", keepalive: true});expect(JSON.parse(asked!.body as string)).toEqual({field_id: "f1", region_set_id: "nuclei", ...steps[0], then: [steps[1]], revision_id: "n1", adopt_over: ["r0", "r1"]});
    state = "succeeded";
    expect(await adapter.saveOutlines("w1", "f1", nuclearRecipe(channel), plan, vi.fn(), read)).toMatchObject({used: false, result: {revision: "n1"}});
    await post("/v1/workspaces/w1/selection", {version: 1, entries: [{id: "f1", field_id: "f1", revision_id: "n1", exclusion_reason: null}]});
    expect(await adapter.saveOutlines("w1", "f1", nuclearRecipe(channel), {...plan, steps: steps.slice(0, 1)}, vi.fn(), read)).toMatchObject({used: true});
    expect(JSON.parse(calls().filter(([path]) => path.endsWith("region-edits")).at(-1)![1]!.body as string)).not.toHaveProperty("then");
    // An earlier one again, and one that is larger than what may outlive a page.
    expect(await adapter.saveOutlines("w1", "f1", nuclearRecipe(channel), {from: "r0", steps: [], revision: "r0", over: ["r1"]}, vi.fn(), read)).toMatchObject({used: true, result: {revision: "r0"}});
    expect(JSON.parse(calls().at(-1)![1]!.body as string)).toEqual({field_id: "f1", over: ["r1"]});
    await adapter.sendOutlines("f1", nuclearRecipe(channel), {...plan, steps: [{...steps[1], polygon: Array.from({length: 9000}, (_, at) => [at, at])}]});
    expect(calls().at(-1)![1]).toMatchObject({keepalive: false});
  });
  it("styles only the saved measurement revision and never marks it reviewed", async () => {
    const {adapter, post, request} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state: "succeeded"} : {revision_id: "r1"});
    const choice = {channel: "channel2", metric: "mean", width: 178, height: 76, label: "Raw intensity"};
    await adapter.figure("w1", result, choice);
    expect(post).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenLastCalledWith("/v1/jobs/j1/result", undefined);
    expect(post).toHaveBeenCalledWith("/v1/revisions/r1/descriptive-preview", expect.objectContaining({selection: {source: "region", region_set_id: "nuclei", metric: "mean", channel_id: "channel2"}, plot: expect.objectContaining({width_inches: 178/25.4, y_label: "Raw intensity"})}));
    expect(figureIdentity("r1", choice)).not.toBe(figureIdentity("r2", choice));
    for (const patch of [{xLabel: "Field"}, {fontSize: 9}, {language: "en" as const}, {yMin: 0}, {yMax: 100}, {yTickStep: 10}, {pointSize: 25}]) {
      expect(figureIdentity("r1", choice)).not.toBe(figureIdentity("r1", {...choice, ...patch}));
    }
    expect(figureIdentity("r1", choice)).not.toBe(figureIdentity("r1", {...choice, channel: "channel1"}));
  });
  it("keeps positive-region identity in graph and delete requests", async () => {
    const {adapter, post} = fake(async path => path === "/v1/jobs/j1" ? {id: "j1", state: "succeeded"} : path.includes("region-masks") ? result.masks : {revision_id: "r1", field_tables: {f1: {rows: []}}, field_failures: [], exclusions: []});
    const recipe = {...nuclearRecipe(channel), version: "1.3.0" as const, source: "fiji_positive_regions" as const, region_set_id: "gfp_positive", label: "GFP陽性領域"};
    await adapter.correct("w1", {...result, regionSet: "gfp_positive"}, "delete", 7, recipe);
    expect(post).toHaveBeenCalledWith("/v1/revisions/r1/region-edits", expect.objectContaining({region_set_id: "gfp_positive"}));
    await adapter.figure("w1", {...result, regionSet: "gfp_positive"}, {channel: "channel2", metric: "mean", width: 178, height: 76, label: "Intensity"});
    expect(post).toHaveBeenCalledWith("/v1/revisions/r1/descriptive-preview", expect.objectContaining({selection: expect.objectContaining({region_set_id: "gfp_positive"})}));
  });
  it("sends the goal, scope consent and the preview setting for optional proposals", async () => {
    const {adapter, post} = fake(async () => ({}), async () => ({proposal:{draft:{channels:[]},needs_confirmation:[]},channels:[]}));
    await adapter.draft("w1", "核面積を確認");
    expect(post).toHaveBeenCalledWith("/v1/workspaces/w1/proposal-drafts", {goal: "核面積を確認", transmission_confirmed: true});
    const stored = new Map<string, string>();
    vi.stubGlobal("localStorage", {getItem: (key: string) => stored.get(key) ?? null, setItem: (key: string, value: string) => void stored.set(key, value)});
    try {
      setIncludePreviews(false);
      await adapter.draft("w1", "核面積を確認", true);
      expect(post).toHaveBeenLastCalledWith("/v1/workspaces/w1/proposal-drafts", {goal: "核面積を確認", transmission_confirmed: true, include_previews: false, retry_failed: true});
    } finally {setIncludePreviews(true); vi.unstubAllGlobals();}
  });
});

describe("engine warm-up hint (#317 SP-10)", () => {
  afterEach(() => {vi.unstubAllEnvs(); vi.unstubAllGlobals(); vi.resetModules();});
  it("posts the hint once and swallows any refusal or lost connection", async () => {
    const {adapter, request} = fake(async () => {throw new ApiError("workspace_not_found", 404);});
    await expect(adapter.warmEngine("w")).resolves.toBeUndefined();
    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith("/v1/workspaces/w/engine/warm", {method: "POST"});
    await expect(adapter.warmEngine("")).resolves.toBeUndefined();
    expect(request).toHaveBeenCalledTimes(1);
  });
  it("reads a 204 answer without a body", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "http://localhost:8000");
    vi.resetModules();
    const fetcher = vi.fn(async () => new Response(null, {status: 204}));
    vi.stubGlobal("fetch", fetcher);
    const api = await import("../api");
    await expect(api.request("/v1/workspaces/w/engine/warm", {method: "POST"})).resolves.toBeUndefined();
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it("is not sent in the public demo, which answers recorded reads only", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "");
    vi.resetModules();
    const fetcher = vi.fn(async () => new Response("missing", {status: 404}));
    vi.stubGlobal("fetch", fetcher);
    const showcase = await import("../showcase");
    const adapters = await import("./api-adapter");
    showcase.activateShowcase();
    const request = vi.fn() as unknown as Transport["request"];
    await expect(adapters.createApiAdapter({request}).warmEngine("w")).resolves.toBeUndefined();
    expect(request).not.toHaveBeenCalled();
    expect(fetcher).not.toHaveBeenCalled();
  });
});
