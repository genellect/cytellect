// @vitest-environment jsdom
/** The statistics of an analysis that is opened again: the real view, with a small API in memory that has the saved results. */
import {act, createElement} from "react";
import {createRoot, type Root} from "react-dom/client";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
const api = vi.hoisted(() => ({request: vi.fn(), post: vi.fn(), fetchBlob: vi.fn()}));
vi.mock("@/lib/api", async original => ({...await original<typeof import("@/lib/api")>(), API_CONFIGURED: true, request: api.request, post: api.post, fetchBlob: api.fetchBlob}));
import {ConnectedResults} from "./ConnectedResults";
// React reports state updates outside act() unless the environment says it is a test.
(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;

const FIELDS = ["f1", "f2", "f3", "f4"];
type Place = {condition: string; experimental_unit: string};
const PLACES: Record<string, Place> = {f1: {condition: "A", experimental_unit: "1"}, f2: {condition: "A", experimental_unit: "2"}, f3: {condition: "B", experimental_unit: "3"}, f4: {condition: "B", experimental_unit: "4"}};
/** As the requests and the saved settings hold it: a sample that nobody named is the run itself. */
const metadata = (place: Place) => ({...place, sample: place.experimental_unit, pair: null, acquisition_date: null, repeat_length: null});
const selection = {source: "region", region_set_id: "nuclei", metric: "mean", channel_id: "c1"};
/** A saved comparison: described, or tested because the runs were said to be separate. */
const comparison = (job: string, runs: "separate" | "not_stated") => ({
  revision_id: "cohort", analysis_kind: "region-comparison", source_kind: "region-2d", metric: "mean", unit: "", source_job_id: job, channel: {channel_id: "c1", label: "GFP", stain: "GFP"}, warnings: [], counts: [], field_summary: [], summary: [],
  spec: {version: "2.1.0", test: runs === "separate" ? "welch-t" : "none", conditions: ["A", "B"], selection, design: {kind: "independent", runs}, contrasts: [["A", "B"]], comparison_family: {contrasts: [["A", "B"]]}},
  comparisons: runs === "separate" ? [{group_a: "A", group_b: "B", method: "Welch t-test", p_value: .0123, adjusted_p: .0123, estimate: 1, ci_low: .5, ci_high: 1.5, effect: 1}] : [],
  figure: {source_files: ["figure.svg"], forms: []}, source_fields: FIELDS.map(field_id => ({field_id, region_set: {region_set_id: "nuclei", mask_revision_id: `r-${field_id}`}, metadata: metadata(PLACES[field_id])}))});

let host: HTMLDivElement, root: Root, posts: string[];
beforeEach(() => {
  posts = [];host = document.createElement("div");document.body.append(host);root = createRoot(host);
  const results: Record<string, unknown> = {described: comparison("described", "not_stated"), tested: comparison("tested", "separate")};
  api.fetchBlob.mockImplementation(async () => new Blob(["<svg xmlns='http://www.w3.org/2000/svg'/>"], {type: "image/svg+xml"}));
  api.request.mockImplementation(async (path: string) => {
    if (path === "/v1/workspaces/w/jobs") return ["described", "tested"].map((id, index) => ({id, kind: "statistics", state: "succeeded", created: index + 1, calculated_at: index + 1, analysis_mode: "region-experimental-unit", analysis_version: "2.1.0"}));
    if (path === "/v1/workspaces/w") return {id: "w", active_revision: null};
    const result = /^\/v1\/jobs\/([^/]+)\/result/.exec(path);if (result) return structuredClone(results[result[1]]);
    throw new Error(`not in this API: ${path}`);
  });
  api.post.mockImplementation(async (path: string) => {posts.push(path);throw new Error("nothing is calculated here");});
});
afterEach(() => {act(() => root.unmount());host.remove();});

const wait = (ms: number) => act(async () => {await new Promise(resolve => setTimeout(resolve, ms));});
/** Opens the analysis on 統計 with its saved settings; `change` makes its present images other than those of the result. */
type Item = {fieldId: string; label: string; excluded?: boolean; result?: object};
async function open(change: (items: Item[]) => Item[] = value => value, rest: object = {}) {
  const items: Item[] = FIELDS.map(id => ({fieldId: id, label: id.toUpperCase(), result: {regionSet: "nuclei", revision: `r-${id}`, field: id, rows: [{region_id: 1, channel_id: "c1", area_px: 10, mean: 5, median: 5, integrated: 50, storage_limit_fraction: 0}],
    masks: {regions: [], metadata: {mask_revision_id: `r-${id}`}}, exclusions: [], protocol: "3.0.0", measurement: {version: "1.1.0", mode: "raw_intensity"}}}));
  const initialSpec = {statistics: {method: {kind: "comparison", test: "welch-t", omnibus: null, association: null, x: null, y: null}, metric: "mean", channel_id: "c1", design: "independent", unit_definition: "", pairing_basis: "", conditions: ["A", "B"], comparisons: [["A", "B"]],
    field_metadata: Object.fromEntries(FIELDS.map(id => [id, metadata(PLACES[id])]))}};
  await act(async () => {root.render(createElement(ConnectedResults, {adapter: {selectRevisions: async () => ({version: 1, entries: []}), comparisonSelection: async () => null}, workspace: "w", selection: {version: 1, entries: []}, target: "nuclei", metric: "mean", channel: "c1",
    mode: "statistics", shown: true, onSource: () => undefined, onSaveDraft: async () => undefined, items: change(items), initialSpec, ...rest} as never));});
  await wait(900);
}
/** The saved comparison is on screen (with its p value or without), and nothing waits for 「計算」. */
const EARLIER = "変更する前の結果です";
const shown = () => ({figure: host.querySelector("[data-calculate]") ? "none" : "saved", p: host.textContent!.includes("Welch t-test")});

// Each opening waits as long as the view itself does before it calculates: some tests wait for seconds, also on a quiet computer.
describe("an analysis that is opened again", {timeout: 30_000}, () => {
  // The saved results arrive in the commit of the opening steps, and nothing changes after it that would look for them again.
  it("shows its saved comparison, not a button to calculate it", async () => {
    await open();
    expect(shown()).toEqual({figure: "saved", p: false});expect(posts).toEqual([]);
  });
  it("shows the saved test as soon as the runs are said to be separate, and calculates nothing", async () => {
    await open();
    await act(async () => [...host.querySelectorAll("button")].find(value => value.textContent === "別々に用意した")!.click());await wait(900);
    expect(shown()).toEqual({figure: "saved", p: true});expect(posts).toEqual([]);
  });
  it("says of the images it belongs to when one was added, and calculates that of the present ones as soon as they are measured", async () => {
    await open(items => [...items, {fieldId: "f5", label: "F5"}]);
    expect(host.textContent).toContain(EARLIER);expect(shown().figure).toBe("saved");expect(posts).toEqual([]);
    expect([...host.querySelectorAll("details")].at(-1)!.textContent).toBe("元の視野（保存時の解析版）F1F2F3F4");
  });
  it("calculates again without an image that was left out; the earlier result stays, and says so, until then and when that fails", async () => {
    await open(items => items.map(item => item.fieldId === "f2" ? {...item, excluded: true} : item));
    expect(posts).toHaveLength(1);
    expect(host.textContent).toContain(EARLIER);expect(shown().figure).toBe("saved");
    // The next thing to do is offered beside it: to calculate again.
    expect([...host.querySelectorAll("button")].some(value => value.textContent === "計算" && !value.disabled)).toBe(true);
  });
  it("shows no result while the images are still being read: whose it is, is not known yet", async () => {
    await open(items => items.slice(0, 1), {loading: true});
    expect(host.textContent).toContain("読み込み中…");expect(host.textContent).not.toContain(EARLIER);
    expect(host.querySelector("img")).toBeNull();expect(posts).toEqual([]);
    await open();
    expect(host.textContent).not.toContain(EARLIER);expect(shown().figure).toBe("saved");
  });
  it.each([["while its images were still being read", true], ["after its images were read", false]])("shows the saved result of the images that are left, when it came %s", async (_when, loading) => {
    // The newest result is that of all images; an earlier one is that of the images that are left.
    const all = comparison("all", "not_stated"), left = {...comparison("left", "not_stated"), source_fields: all.source_fields.filter(field => field.field_id !== "f4")};
    api.request.mockImplementation(async (path: string) => {
      if (path === "/v1/workspaces/w/jobs") return ["left", "all"].map((id, index) => ({id, kind: "statistics", state: "succeeded", created: index + 1, calculated_at: index + 1, analysis_mode: "region-experimental-unit", analysis_version: "2.1.0"}));
      if (path === "/v1/workspaces/w") return {id: "w", active_revision: null};
      const result = /^\/v1\/jobs\/([^/]+)\/result/.exec(path);if (result) return structuredClone(result[1] === "all" ? all : left);
      throw new Error(`not in this API: ${path}`);
    });
    const without = (items: Item[]) => items.map(item => item.fieldId === "f4" ? {...item, excluded: true} : item);
    await open(without, {loading});
    await open(without);
    expect([...host.querySelectorAll("details")].at(-1)!.textContent).toBe("元の視野（保存時の解析版）F1F2F3");
    expect(host.textContent).not.toContain(EARLIER);expect(shown().figure).toBe("saved");expect(posts).toEqual([]);
  });
  it("follows a change of another part that is drawn together with its own save", async () => {
    // Nothing saved yet: leaving the settings saves them.
    api.request.mockImplementation(async (path: string) => {if (path === "/v1/workspaces/w/jobs") return [];throw new Error(`not in this API: ${path}`);});
    const saved: unknown[] = [];
    const design = (value: string) => ({statistics: {method: {kind: "comparison", test: null, omnibus: null, association: null, x: null, y: null}, metric: "mean", channel_id: "c1", design: value, conditions: ["A", "B"], comparisons: [["A", "B"]]}});
    const pairing = () => [...host.querySelectorAll("label")].find(value => value.textContent!.startsWith("対応対応なし"))!.querySelector("select")!;
    const save = {onSaveDraft: async (draft: object) => {saved.push(draft);return {...draft};}};
    await open(items => items.slice(0, 2), {...save, initialSpec: design("independent")});
    expect(pairing().value).toBe("independent");
    await act(async () => {pairing().focus();pairing().blur();});
    expect(saved).toHaveLength(1);
    // The screen never drew the specification it saved: the next one it gets is already that of the other part.
    await open(items => items.slice(0, 2), {...save, initialSpec: design("paired")});
    expect(pairing().value).toBe("paired");
  });
  describe("with a design that says the runs are separate", () => {
    const experiment = (left: string[] = []) => ({version: "1.0.0", layout: "pair", groups: [{id: "a", label: "A"}, {id: "b", label: "B"}], control_group_id: "a", runs: [1, 2].map(run => ({id: `r${run}`, label: `Run${run}`, performed_on: null, acquired_on: null})),
      run_preparation: "separate", independence_confirmed: true, acquisition_confirmed: false, fields: Object.fromEntries(FIELDS.filter(id => !left.includes(id)).map((id, index) => [id, {group_id: PLACES[id].condition.toLowerCase(), run_id: `r${index % 2 + 1}`, sample: null, acquired_on: null}]))});
    const placed = Object.fromEntries(FIELDS.map((id, index) => {const run = `Run${index % 2 + 1}`, unit = `${run} · ${PLACES[id].condition}`;return [id, {condition: PLACES[id].condition, experimental_unit: unit, sample: unit, pair: run, acquisition_date: null, repeat_length: null}];}));
    /** The answer of the service: the paired test of these images. */
    const tested = () => {const value = comparison("made", "separate");
      return {...value, spec: {...value.spec, test: "paired-t", design: {kind: "paired", runs: "separate"}, conditions: ["A", "B"], contrasts: [["B", "A"]], comparison_family: {contrasts: [["B", "A"]]}},
        comparisons: [{...value.comparisons[0], group_a: "B", group_b: "A", method: "Paired t-test"}], source_fields: value.source_fields.map(field => ({...field, metadata: placed[field.field_id]}))};};
    const settings = {statistics: {method: {kind: "comparison", test: "paired-t", omnibus: null, association: null, x: null, y: null}, metric: "mean", channel_id: "c1", design: "paired", unit_definition: "", pairing_basis: "", conditions: ["A", "B"], comparisons: [["B", "A"]], field_metadata: placed}};
    /** `jobs`: what is saved when the analysis is opened; a calculation makes `made`, or fails with `failure`. */
    function service(jobs: string[], failure = "") {
      const list = [...jobs], job = (id: string) => ({id, kind: "statistics", state: "succeeded", created: 1, calculated_at: 1, analysis_mode: "region-experimental-unit", analysis_version: "2.1.0"});
      api.request.mockImplementation(async (path: string) => {
        if (path === "/v1/workspaces/w/jobs") return list.map(job);
        if (path === "/v1/workspaces/w") return {id: "w", active_revision: null};
        if (/\/result/.test(path)) return tested();
        const one = /\/jobs\/([^/?]+)$/.exec(path);if (one) return job(one[1]);
        if (/\/current$|\/review$/.test(path)) return {};
        throw new Error(`not in this API: ${path}`);
      });
      api.post.mockImplementation(async (path: string) => {posts.push(path);if (failure) throw new Error(failure);
        if (path.endsWith("/region-cohorts")) return {job_id: "cohortjob", revision_id: "cohort"};
        if (path.includes("/common-statistics")) {list.push("made");return {job_id: "made"};}
        return {};});
    }
    const calculated = () => posts.filter(path => path.includes("/common-statistics")).length;
    const line = () => host.querySelector("[data-shown] [role=status]")?.textContent ?? "";
    const images = () => [...host.querySelectorAll("details")].find(value => value.textContent!.startsWith("元の視野"))?.textContent ?? "";
    const p = () => host.textContent!.includes("Paired t-test");

    it("says so when an image was taken out of its group, and no more what stopped the calculation once it is back", async () => {
      service(["saved"], "視野の群と実験回を入力してください。");
      await open(value => value, {initialSpec: settings, experiment: experiment()});
      expect([line(), p(), posts.length]).toEqual(["", true, 0]);
      await open(value => value, {initialSpec: settings, experiment: experiment(["f4"])});
      expect([line(), p()]).toEqual([EARLIER, true]);expect(host.textContent).toContain("視野の群と実験回を入力してください。");
      // The image has no group in the table: not the one that was saved with the statistics.
      expect(host.querySelector<HTMLInputElement>("input[aria-label='F4 condition']")!.value).toBe("");
      await open(value => value, {initialSpec: settings, experiment: experiment()});
      expect([line(), p()]).toEqual(["", true]);expect(host.textContent).not.toContain("視野の群と実験回を入力してください。");
    });
    it("says so of a result calculated in this session when an image is added, and calculates again without being asked", async () => {
      service([]);
      const status = () => host.querySelector("[class*=output] [role=status]");
      await open(value => value, {initialSpec: settings, experiment: experiment()});await wait(600);
      expect([line(), p(), calculated()]).toEqual(["", true, 1]);
      const place = status();expect(place?.textContent).toBe("");
      await open(items => [...items, {fieldId: "f5", label: "F5"}], {initialSpec: settings, experiment: experiment()});
      expect([line(), p(), calculated()]).toEqual([EARLIER, true, 1]);expect(images()).toBe("元の視野（保存時の解析版）F1F2F3F4");
      // The same place says it: what appears in it is read out.
      expect(status()).toBe(place);
      // One left out: the rest is measured, so that the comparison is made again at once.
      await open(items => items.map(item => item.fieldId === "f4" ? {...item, excluded: true} : item), {initialSpec: settings, experiment: experiment()});await wait(600);
      expect(calculated()).toBe(2);
    });
  });
});
