// @vitest-environment jsdom
/** Results of the Web service while the month's budget is used up: the view says why they wait, and asks for the next step of
 * what was started as soon as the one before it is there. The real views, with a small API in memory. */
import {act, createElement, type ComponentType} from "react";
import {createRoot, type Root} from "react-dom/client";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
const api = vi.hoisted(() => {process.env.NEXT_PUBLIC_CYTELLECT_WEB_MODE = "cloud";return {request: vi.fn(), post: vi.fn(), fetchBlob: vi.fn(), download: vi.fn()};});
vi.mock("@/lib/api", async original => ({...await original<typeof import("@/lib/api")>(), request: api.request, post: api.post, fetchBlob: api.fetchBlob, download: api.download}));
import {ConnectedCsvResults} from "./ConnectedCsvResults";
import {ConnectedResults} from "./ConnectedResults";
import {WaitingEditLine} from "./WaitingEditLine";
(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;

const BUDGET = "待機中：今月の計算枠（全利用者の合計）を使い切りました。枠が戻ると、この画面で続けます（遅くとも ", FIELDS = ["f1", "f2"], figure = {source_files: ["figure.svg"], forms: []};
const metadata = (id: string) => ({condition: id === "f1" ? "A" : "B", experimental_unit: id, sample: id, pair: null, acquisition_date: null, repeat_length: null});
const comparison = {revision_id: "cohort", analysis_kind: "region-comparison", source_kind: "region-2d", metric: "mean", unit: "", source_job_id: "compared", channel: {channel_id: "c1", label: "GFP", stain: "GFP"}, warnings: [], counts: [], field_summary: [], summary: [], comparisons: [], figure,
  spec: {version: "2.1.0", test: "none", conditions: ["A", "B"], selection: {source: "region", region_set_id: "nuclei", metric: "mean", channel_id: "c1"}, design: {kind: "independent", runs: "not_stated"}, contrasts: [["A", "B"]], comparison_family: {contrasts: [["A", "B"]]}},
  source_fields: FIELDS.map(field_id => ({field_id, region_set: {region_set_id: "nuclei", mask_revision_id: `r-${field_id}`}, metadata: metadata(field_id)}))};
let host: HTMLDivElement, root: Root, posts: string[], held: Set<string>, cohorts: number, asked: string[], comparable: boolean;
const saved: object[] = [];
beforeEach(() => {
  vi.useFakeTimers();posts = [];asked = [];cohorts = 0;comparable = false;held = new Set();saved.length = 0;host = document.createElement("div");document.body.append(host);root = createRoot(host);
  api.download.mockReset();api.fetchBlob.mockImplementation(async () => new Blob(["<svg xmlns='http://www.w3.org/2000/svg'/>"], {type: "image/svg+xml"}));
  api.request.mockImplementation(async (path: string) => {
    if (path.endsWith("/jobs")) return saved;
    if (path === "/v1/workspaces/w") return {id: "w", active_revision: null};
    if (path.endsWith("/tables")) return comparable ? {table_id: "t", row_count: 6, metadata: {conditions: ["A", "B"], unit: "", assay: ""}, design: {comparable: true, paired: false, units: {A: ["1", "2", "3"], B: ["4", "5", "6"]}, runs: [], dates: [], undated_rows: 6}} : {table_id: "t", row_count: 4, metadata: {conditions: ["A"], unit: "", assay: ""}, design: {comparable: false, paired: false, units: {}, runs: [], dates: [], undated_rows: 4}};
    const job = /\/jobs\/([^/?]+)$/.exec(path)?.[1];
    if (job) return held.has(job) ? {id: job, state: "queued", waiting: "budget"} : {id: job, state: "succeeded", waiting: null};
    if (path.startsWith("/v1/jobs/described/")) return {table_id: "t", spec: {mode: "descriptive"}, field_summary: [{field_id: "A", selected_rows: 4, median: 1, q1: 1, q3: 1}], figure};
    if (path.startsWith("/v1/jobs/drawn/")) return {source_job_id: "compared", figure};
    const table = /\/jobs\/table(\d)\/result/.exec(path);
    if (table) return {table_id: "t", spec: {mode: "experimental-unit"}, comparisons: asked[Number(table[1])] === "separate" ? [{p_value: .0123, ci_low: 1, ci_high: 2}] : [], differences: [{group_a: "B", group_b: "A", mean_a: 2, mean_b: 1, difference: 1, runs: []}], figure};
    const later = /\/jobs\/compared2\/result/.test(path);
    if (later) return {...structuredClone(comparison), revision_id: "cohort2", source_job_id: "compared2", source_fields: comparison.source_fields.map(field => ({...field, region_set: {...field.region_set, mask_revision_id: `r-${field.field_id}x`}}))};
    if (path.startsWith("/v1/jobs/compared/result")) return structuredClone(comparison);
    throw new Error(`not in this API: ${path}`);
  });
  api.post.mockImplementation(async (path: string, body?: {runs: string}) => {
    posts.push(path.split("?")[0].split("/").at(-1)!);
    if (path.endsWith("/tables/t/statistics")) return {job_id: `table${asked.push(body!.runs) - 1}`};
    return path.endsWith("/region-cohorts") ? ++cohorts > 1 ? {job_id: "together2", revision_id: "cohort2"} : {job_id: "together", revision_id: "cohort"} : path.includes("cohort2/common-statistics") ? {job_id: "compared2"} : path.includes("/common-statistics") ? {job_id: "compared"} : path.endsWith("/descriptive") ? {job_id: "described"}
      : path.endsWith("/figure-render") ? {job_id: "drawn"} : path.includes("/export") ? {job_id: "exported"} : path.endsWith("/publication-package") ? {job_id: "packaged"} : {};
  });
});
afterEach(() => {act(() => root.unmount());host.remove();vi.useRealTimers();});
const pass = (ms: number) => act(async () => {await vi.advanceTimersByTimeAsync(ms);});
const show = (view: ComponentType<never>, props: object) => act(async () => {root.render(createElement(view as ComponentType<object>, props));});
const press = (name: string) => act(async () => {[...host.querySelectorAll("button")].find(value => value.textContent === name && !value.disabled)!.click();});
const DAY = 24 * 3600 * 1000;
async function openResults(mode: "statistics" | "figure", metric = "mean", outlines = "") {
  const items = FIELDS.map(id => ({fieldId: id, label: id.toUpperCase(), result: {regionSet: "nuclei", revision: `r-${id}${outlines}`, field: id, rows: [{region_id: 1, channel_id: "c1", area_px: 10, mean: 5, median: 5, integrated: 50, storage_limit_fraction: 0}],
    masks: {regions: [], metadata: {mask_revision_id: `r-${id}${outlines}`}}, exclusions: [], protocol: "3.0.0", measurement: {version: "1.1.0", mode: "raw_intensity"}}}));
  const initialSpec = {statistics: {method: {kind: "comparison", test: "welch-t", omnibus: null, association: null, x: null, y: null}, metric: "mean", channel_id: "c1", design: "independent", unit_definition: "", pairing_basis: "", conditions: ["A", "B"], comparisons: [["A", "B"]],
    field_metadata: Object.fromEntries(FIELDS.map(id => [id, metadata(id)]))}};
  await show(ConnectedResults as never, {adapter: {selectRevisions: async () => ({version: 1, entries: []}), comparisonSelection: async () => null}, workspace: "w", selection: {version: 1, entries: []}, target: "nuclei", metric, channel: metric === "mean" ? "c1" : null,
    mode, shown: true, onSource: () => undefined, onSaveDraft: async () => undefined, items, initialSpec});
  await pass(1500);
}

it("a comparison says why its fields wait, and is calculated when the budget is back", async () => {
  held.add("together");
  await openResults("statistics");
  expect(posts).toEqual(["region-cohorts"]);expect(host.textContent).toContain(BUDGET);expect(host.querySelector("[class*=pendingFrame]")).toBeNull();expect(host.querySelector("[role=alert]")).toBeNull();
  expect(host.querySelector<HTMLSelectElement>("select[disabled]")).toBeNull();
  await pass(3 * DAY / 100);
  expect(posts).toEqual(["region-cohorts"]);
  held.clear();held.add("compared");await pass(6000);
  expect(posts).toEqual(["region-cohorts", "review", "common-statistics"]);expect(host.textContent).toContain(BUDGET);
  held.clear();await pass(6000);
  expect(host.textContent).not.toContain(BUDGET);expect(host.querySelector("img")).not.toBeNull();
  expect(posts).toHaveLength(3);
}, 30_000);

it("another measure is calculated while one waits, and each is shown for its own choice", async () => {
  held.add("compared");
  await openResults("statistics");
  const asked = posts.length;expect(posts.at(-1)).toBe("common-statistics");
  await openResults("statistics", "area_px");
  expect(posts.slice(asked)).toEqual(["review", "common-statistics"]);expect(host.textContent).toContain(BUDGET);
  // Back to the first one: it still waits, and is not asked for again.
  await openResults("statistics");await pass(20_000);
  expect(posts).toHaveLength(asked + 2);expect(host.textContent).toContain(BUDGET);
  held.clear();await pass(12_000);
  expect(host.textContent).not.toContain(BUDGET);expect(host.querySelector("img")).not.toBeNull();expect(posts).toHaveLength(asked + 2);
}, 30_000);

it.each([["together", "together2"], ["together2", "together"]])("a result of earlier outlines never takes the place of the present one (%s ends first)", async (first, second) => {
  held.add("together");held.add("together2");
  await openResults("statistics");await openResults("statistics", "mean", "x");await pass(3000);
  expect(posts).toEqual(["region-cohorts", "region-cohorts"]);
  for (const job of [first, second]) {held.delete(job);await pass(8000);await pass(8000);}
  const drawn = () => api.fetchBlob.mock.calls.map(call => String(call[0])).filter(path => path.includes("figure.svg")).at(-1);
  expect(drawn()).toContain("compared2");expect(host.textContent).not.toContain("変更する前の結果です");expect(posts).toHaveLength(6);
}, 30_000);

it("a ZIP is put together and saved when the budget is back", async () => {
  saved.push({id: "compared", kind: "statistics", state: "succeeded", created: 1, calculated_at: 1, analysis_mode: "region-experimental-unit", analysis_version: "2.1.0"});
  await openResults("figure");held.add("exported");
  await press("保存");await pass(20_000);
  expect(posts).toEqual(["figure-render", "export"]);expect(host.textContent).toContain(BUDGET);
  // Only this ZIP waits: its button is closed, the settings of the figure are not, and a change is drawn meanwhile.
  const save = [...host.querySelectorAll("button")].find(value => value.textContent === "保存")!;expect([save.disabled, save.getAttribute("aria-disabled")]).toEqual([false, "true"]);
  await press("保存");expect(posts).toEqual(["figure-render", "export"]);expect(host.textContent).toContain(`保存ファイル · ${BUDGET}`);
  const font = [...host.querySelectorAll("label")].find(value => value.textContent!.startsWith("文字"))!.querySelector("input")!;
  await act(async () => {Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(font, "9");font.dispatchEvent(new Event("input", {bubbles: true}));});
  await pass(1500);expect(posts).toEqual(["figure-render", "export", "figure-render"]);
  held.clear();await pass(6000);
  expect(posts).toEqual(["figure-render", "export", "figure-render", "publication-package"]);
  expect(api.download).toHaveBeenCalledWith("/v1/jobs/packaged/files/publication.zip", "Cytellect-publication.zip");expect(host.textContent).not.toContain(BUDGET);
}, 30_000);

it("a figure that waits is drawn once at a time, with the last settings", async () => {
  saved.push({id: "compared", kind: "statistics", state: "succeeded", created: 1, calculated_at: 1, analysis_mode: "region-experimental-unit", analysis_version: "2.1.0"});
  await openResults("figure");held.add("drawn");
  const font = [...host.querySelectorAll("label")].find(value => value.textContent!.startsWith("文字"))!.querySelector("input")!;
  const type = async (value: string) => {await act(async () => {Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(font, value);font.dispatchEvent(new Event("input", {bubbles: true}));});await pass(6000);};
  await type("8");await type("9");await type("10");
  // Its PNG is made with the drawing: the button does not promise it before.
  expect([...host.querySelectorAll("button")].filter(value => ["PNG をコピー", "保存"].includes(value.textContent!)).map(value => value.disabled || value.getAttribute("aria-disabled") === "true")).toEqual([true, true]);
  expect(posts).toEqual(["figure-render"]);expect(host.textContent).toContain(BUDGET);
  held.clear();await pass(6000);await pass(6000);
  expect(posts).toEqual(["figure-render", "figure-render"]);expect(api.post.mock.calls.at(-1)![1].plot.font_size).toBe(10);expect(host.textContent).not.toContain(BUDGET);
}, 30_000);

it("a table says why its result waits, and shows it when the budget is back", async () => {
  held.add("described");
  await show(ConnectedCsvResults as never, {workspace: "w", mode: "statistics", onImages: () => undefined});
  const input = host.querySelector<HTMLInputElement>("input[type=file]")!;
  Object.defineProperty(input, "files", {value: [new File(["condition,value\nA,1"], "table.csv")]});
  await act(async () => {input.dispatchEvent(new Event("change", {bubbles: true}));});
  await pass(1000);
  expect(posts).toEqual(["descriptive"]);expect(host.textContent).toContain(BUDGET);expect(host.textContent).not.toContain("解析中…");expect(host.textContent).not.toContain("数値表の読み込み");
  expect(input.disabled).toBe(false);await pass(20_000);expect(posts).toEqual(["descriptive"]);
  held.clear();await pass(6000);
  expect(host.textContent).not.toContain(BUDGET);expect(host.querySelector("td")).not.toBeNull();expect(posts).toHaveLength(1);
});

it("a table goes on waiting while the results of the images are on screen, out of reach there", async () => {
  await openResults("statistics");await press("CSV の数値表を解析");held.add("described");
  const input = host.querySelector<HTMLInputElement>("input[type=file]")!;
  Object.defineProperty(input, "files", {value: [new File(["condition,value\nA,1"], "table.csv")]});
  await act(async () => {input.dispatchEvent(new Event("change", {bubbles: true}));});await pass(1000);
  const table = () => host.querySelector<HTMLElement>("section[aria-label='数値表の統計解析']")!, asked = posts.length;
  expect([table().hidden, table().textContent!.includes(BUDGET)]).toEqual([false, true]);
  await press("画像の測定値");
  expect([table().hidden, host.querySelector<HTMLElement>("section[aria-label='測定結果の統計解析']")!.hidden]).toEqual([true, false]);
  held.clear();await pass(6000);await press("CSV の数値表を解析");
  expect([table().hidden, table().querySelector("td") !== null, table().textContent!.includes(BUDGET)]).toEqual([false, true, false]);
  expect(posts.slice(asked)).toEqual([]);
});

it("a table shows the p value of its own choice of the runs alone, also after going back and forth", async () => {
  comparable = true;await show(ConnectedCsvResults as never, {workspace: "w", mode: "statistics", onImages: () => undefined});
  const input = host.querySelector<HTMLInputElement>("input[type=file]")!;
  Object.defineProperty(input, "files", {value: [new File(["x"], "table.csv")]});
  await act(async () => {input.dispatchEvent(new Event("change", {bubbles: true}));});await pass(3000);
  const card = () => host.querySelector("section[aria-label='結果のまとめ']")?.textContent ?? "", figures = () => host.querySelectorAll("img").length;
  const choose = async (name: string) => {const label = [...host.querySelectorAll<HTMLElement>("label,button")].find(value => value.textContent!.startsWith(name))!;await act(async () => {(label.querySelector("input") ?? label).click();});await pass(3000);};
  await choose("別々");expect([asked, card().includes("Welch")]).toEqual([["not_stated", "separate"], true]);
  held.add("table2");await choose("同じ");
  expect([asked.at(-1), card(), figures()]).toEqual(["shared", "", 0]);expect(host.textContent).toContain(BUDGET);
  await choose("別々");expect([card().includes("Welch"), asked.length]).toEqual([true, 3]);
  held.clear();await pass(9000);expect(card()).toContain("Welch");
  await choose("同じ");expect([card() !== "", card().includes("Welch"), asked.length]).toEqual([true, false, 3]);
});

it("the field says that its correction waits, with a way to withdraw it, or to adopt one that was kept", async () => {
  const edit = {job_id: "e", field_id: "f1", target: "nuclei", state: "queued", waiting: "budget"}, runtime = {busy: false, resultRecipe: (_field: string, target: string) => target === "nucleoli" ? {} : undefined, waitingEdit: () => edit as object | undefined, keptEdit: () => undefined as object | undefined, withdrawEdit: vi.fn(async () => true), adoptEdit: vi.fn(async () => undefined)};
  const onTarget = vi.fn();
  // Something to read out is there before it says anything.
  await show(WaitingEditLine as never, {runtime: {...runtime, waitingEdit: () => undefined}, field: "f1", target: "nuclei", onTarget});
  expect([host.querySelectorAll("[role=status]").length, host.textContent]).toEqual([1, ""]);
  await show(WaitingEditLine as never, {runtime, field: "f1", target: "nuclei", onTarget});
  expect(host.textContent).toEqual(expect.stringContaining("核の直しを保存しました（点線）。表の値は直す前のものです。今月の計算枠（全利用者の合計）を使い切ったため、枠が戻ると自動で測定します（遅くとも "));expect(host.textContent).toContain("この画面を閉じても進みます。");
  await press("直しを取り消す");expect(runtime.withdrawEdit).toHaveBeenCalledWith(edit);
  // The button is gone with the correction: the focus is on what was done.
  await show(WaitingEditLine as never, {runtime: {...runtime, waitingEdit: () => undefined}, field: "f1", target: "nuclei", onTarget});
  expect([host.textContent, document.activeElement?.textContent]).toEqual(["直しを取り消しました。", "直しを取り消しました。"]);
  // It goes with the next action.
  await act(async () => {document.body.click();});expect(host.textContent).toBe("");
  const kept = {...edit, state: "kept", waiting: null};
  await show(WaitingEditLine as never, {runtime: {...runtime, waitingEdit: () => undefined, keptEdit: () => kept}, field: "f1", target: "nuclei", onTarget});
  expect(host.textContent).toContain("待つ間に核小体を採用したため");await press("採用");expect(runtime.adoptEdit).toHaveBeenCalledWith(kept);
  await press("使わない");expect(runtime.withdrawEdit).toHaveBeenLastCalledWith(kept);
  // At another region of the field: nothing is drawn there, and the line leads to the one that was corrected.
  await show(WaitingEditLine as never, {runtime, field: "f1", target: "nucleoli", onTarget});
  expect(host.textContent).toContain("核の直しを保存しました。表の値は");
  await show(WaitingEditLine as never, {runtime: {...runtime, waitingEdit: () => undefined, keptEdit: () => kept}, field: "f1", target: "nucleoli", onTarget});
  expect([...host.querySelectorAll("button")].map(value => value.textContent)).toEqual(["核を表示"]);
  await press("核を表示");expect(onTarget).toHaveBeenCalledWith("nuclei");expect(document.activeElement?.getAttribute("role")).toBe("status");
});
