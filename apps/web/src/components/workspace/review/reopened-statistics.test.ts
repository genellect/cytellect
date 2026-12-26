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

let host: HTMLDivElement, root: Root, posts: string[], saves: Array<{statistics?: {runs?: string; field_metadata?: unknown}}>;
beforeEach(() => {
  posts = [];saves = [];host = document.createElement("div");document.body.append(host);root = createRoot(host);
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
/** Opens the analysis on 統計 with its saved settings, and what was said of its runs last. */
async function open(runs?: "separate" | "unknown") {
  const items = FIELDS.map(id => ({fieldId: id, label: id.toUpperCase(), result: {regionSet: "nuclei", revision: `r-${id}`, field: id, rows: [{region_id: 1, channel_id: "c1", area_px: 10, mean: 5, median: 5, integrated: 50, storage_limit_fraction: 0}],
    masks: {regions: [], metadata: {mask_revision_id: `r-${id}`}}, exclusions: [], protocol: "3.0.0", measurement: {version: "1.1.0", mode: "raw_intensity"}}}));
  const initialSpec = {statistics: {method: {kind: "comparison", test: "welch-t", omnibus: null, association: null, x: null, y: null}, metric: "mean", channel_id: "c1", design: "independent", unit_definition: "", pairing_basis: "", conditions: ["A", "B"], comparisons: [["A", "B"]],
    field_metadata: Object.fromEntries(FIELDS.map(id => [id, metadata(PLACES[id])])), ...(runs ? {runs} : {})}};
  await act(async () => {root.render(createElement(ConnectedResults, {adapter: {selectRevisions: async () => ({version: 1, entries: []}), comparisonSelection: async () => null}, workspace: "w", selection: {version: 1, entries: []}, target: "nuclei", metric: "mean", channel: "c1",
    mode: "statistics", shown: true, onSource: () => undefined, onSaveDraft: async (draft: typeof saves[number]) => {saves.push(draft);}, items, initialSpec} as never));});
  await wait(900);
}
const button = (name: string) => [...host.querySelectorAll("button")].find(value => value.textContent === name)!;
const said = () => ["別々に用意した", "同じ細胞を分けた", "分からない"].filter(name => button(name).getAttribute("aria-pressed") === "true");
/** The saved comparison is on screen (with its p value or without), and nothing waits for 「計算」. */
const shown = () => ({figure: !!host.querySelector("[data-calculate]") ? "none" : "saved", p: host.textContent!.includes("Welch t-test")});

describe("an analysis that is opened again", () => {
  it("shows the comparison that was seen last, with its p value", async () => {
    await open("separate");
    expect(shown()).toEqual({figure: "saved", p: true});expect(said()).toEqual(["別々に用意した"]);expect(posts).toEqual([]);
  });
  it("shows the saved description of settings that hold no answer about the runs", async () => {
    await open();
    expect(shown()).toEqual({figure: "saved", p: false});expect(said()).toEqual([]);expect(posts).toEqual([]);
  });
  it("does not bring back an answer that was changed, although a result was calculated with it", async () => {
    await open("unknown");
    expect(shown()).toEqual({figure: "saved", p: false});expect(said()).toEqual(["分からない"]);expect(posts).toEqual([]);
  });
  it("keeps an answer that needs no calculation, once", async () => {
    await open("separate");expect(saves).toEqual([]);
    await act(async () => button("分からない").click());await wait(900);
    expect(shown()).toEqual({figure: "saved", p: false});expect(posts).toEqual([]);
    expect(saves.map(draft => draft.statistics?.runs)).toEqual(["unknown"]);expect(Object.keys(saves[0].statistics!.field_metadata as object)).toEqual(FIELDS);
  });
});
