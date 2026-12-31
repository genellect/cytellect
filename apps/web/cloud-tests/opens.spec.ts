/** How an analysis opens: what is asked for together, and what stands before the rest is there. The answers are fixed records that wait
 * until the test gives them; its regions and its figure are made up, and are no measurement. */
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { nucleusTableFixture } from "../tests/nucleus-table-fixture";
import { signIn } from "./screens";

const YAMADA = "yamada@example.ac.jp", ID = "99999999-9999-4999-8999-999999999999";
const estimates = (JSON.parse(readFileSync(path.join(__dirname, "../../../fixtures/result-summary-cases.json"), "utf8")) as { cases: { estimates: unknown }[] }).cases[0].estimates;
const channels = ["dapi", "gfp", "npm1"].map(id => ({ channel_id: id, label: id.toUpperCase(), stain: id.toUpperCase() })), fields = ["a", "b"];
const recipe = { id: "region-2d", version: "1.7.0", source: "stardist_nuclear", region_set_id: "nuclei", label: "核", detection_scale: "nuclear-size/1.1.0", defining_channel_id: "dapi", nuclear_role_source: "user_selected_role",
  detector: { engine: "fiji-stardist-2d", model: "Versatile (fluorescent nuclei)", probability: 0.5, nms: 0.3, percentile_low: 1, percentile_high: 99.8 } };
const regions = [1, 2, 3].map(id => ({ id, points: [[id * 8, 8], [id * 8 + 5, 8], [id * 8 + 5, 14]] }));
const measurement = { version: "1.1.0", mode: "raw_intensity" };
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAAAAACPAi4CAAAAHElEQVR42u3BAQEAAAgCoOz/aB+4AMg9AAAAwFQPOiB+0xK4rQAAAABJRU5ErkJggg==", "base64");
const records: Record<string, unknown> = {
  "": { id: ID, title: "EdU", created: 1, expires: 9e9, deleted: false },
  "/region-fields": fields.map(id => ({ id, workspace_id: ID, display_name: `field ${id}`, metadata: {}, image_info: { shape: [64, 64], channels } })),
  "/adopted-results": fields.map(id => ({ field_id: id, revision_id: `r-${id}`, recipe, measurement, protocol_version: "3.0.0", exclusions: [], backgrounds: {}, confirmed_channel_ids: [], mask_revision_id: `r-${id}`, regions: 3,
    channels: channels.map(one => one.channel_id), saturated: [], channel_provenance: [], stains: Object.fromEntries(channels.map(one => [one.channel_id, one.stain])), failure: null })),
  "/selection": { version: 1, entries: fields.map(id => ({ id, field_id: id, revision_id: `r-${id}`, target_revisions: { nuclei: `r-${id}` }, exclusion_reason: null })) },
  "/channel-assignments": { version: 1, assignments: channels.map(one => ({ channel_id: one.channel_id, stain: one.stain, role: one.channel_id === "dapi" ? "nuclear" : "measure" })), global_field_ids: fields, groups: [] },
  "/field-links": { version: 0, entries: [] }, "/analysis-spec": { version: 0, spec: null }, "/assistant-messages": { messages: [] }, "/runs/current": null, "/runs": [], "/waiting-edits": [], "/colours": [],
  "/imports": { items: [], under: null, elsewhere: null, apart: null },
  "/acquisition": { settings: { state: "absent", field_count: 2, recorded_field_ids: [], differences: [] }, channels: {}, pixel_sizes: { state: "absent", field_count: 2, known_field_ids: [] }, dates: {} },
  "/jobs": [{ id: "drawn", kind: "statistics", state: "succeeded", revision_id: "cohort", created: 2 }],
};
/** What the image says of its range: each field has another one. */
const range = (field: string, channel: string) => ({ version: "1.0.0", field_id: field, requested_channel: channel, composite: false, gain: 1, scope: "whole-plane", mode: "per-plane-percentile", low_percentile: 0.5, high_percentile: 99.5, planes: [{ channel_id: channel, dtype: "uint8", value_basis: "native-grayscale", constant_plane: false,
  source_min: 0, source_max: 200, percentile_low_value: 0, percentile_high_value: field === "a" ? 100 : 200, normalization_span: field === "a" ? 100 : 200, display_black_value: 0, display_white_value: field === "a" ? 100 : 200 }] });
const settings = {nuclearMaxSide:null,nuclearProbability:.5,nuclearNms:.3,nucleolarDefinition:{source:"dapi_poor",marker:"",pixelUm:null,relative:.7,algorithm:null},cellDefinition:{source:"manual",channel:""},nucleolarSigma:null,nucleolarRim:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null,background:"raw"};
/** Two groups side by side, one image each. */
const pair = { version: 1, spec: { schema_version: "1.0.0", channel_assignment_version: 1, target: "nuclei", settings, processing: null, measurement, experiment: { version: "1.0.0", layout: "pair", control_group_id: "c", independence_confirmed: false,
  groups: [{ id: "c", label: "Control" }, { id: "t", label: "Treated" }], runs: [{ id: "r1", label: "Run1", performed_on: null, acquired_on: null }],
  fields: { a: { group_id: "c", run_id: "r1", sample: null, acquired_on: null }, b: { group_id: "t", run_id: "r1", sample: null, acquired_on: null } } } } };
/** The analysis of these records. `asked`: what was asked for, in this order. `hold(part)`: that waits until the function that it returns is called.
 * `lost`: what cannot be read, `once`: only the first time, `over`: as the session is over, and from then on everything. `written`: what the page has written or started. */
async function analysis(page: Page, more: Record<string, unknown> = {}) {
  const answers = { ...records, ...more };
  await signIn(page, YAMADA, "/account/");
  await expect(page.getByText("山田研究室")).toBeVisible();
  const { user, lab } = await (await page.request.get("/v1/auth/web/me")).json(), headers = { "X-Cytellect-Account": `${user}.${lab.id}` };
  const asked: string[] = [], held = new Map<string, Promise<void>>(), lost = new Set<string>(), over = new Set<string>(), once = new Set<string>(), written: string[] = [];
  const ended = { status: 401, headers, json: { detail: "session_required" } }, gone = (name: string) => over.has("*") || over.has(name) && !!over.add("*"), failed = (name: string) => once.delete(name) || lost.has(name), busy = { status: 503, headers, json: { detail: "busy_try_again" } };
  page.on("request", request => { const part = new URL(request.url()).pathname; if (request.method() !== "GET" && /^\/v1\/(workspaces|revisions|jobs|region)/.test(part)) written.push(`${request.method()} ${part}`); });
  const hold = (part: string) => { let go!: () => void; held.set(part, new Promise<void>(done => { go = done; })); return () => { held.delete(part); go(); }; };
  const note = async (name: string) => { asked.push(name); for (const [part, free] of held) if (name.includes(part)) await free; };
  await page.route("**/v1/auth/web/me", async route => { await note("me"); await route.continue(); });
  await page.route(url => url.pathname.startsWith(`/v1/workspaces/${ID}`), async route => {
    const part = new URL(route.request().url()).pathname.replace(`/v1/workspaces/${ID}`, "");
    await note(part || "analysis");
    if (gone(part)) { await route.fulfill(ended); return; }
    if (failed(part)) { await route.fulfill(busy); return; }
    await (route.request().method() !== "GET" ? route.fulfill({ status: 204, headers }) : part in answers ? route.fulfill({ headers, json: answers[part] }) : route.fulfill({ status: 404, headers, json: { detail: "not_found" } }));
  });
  await page.route("**/v1/region-fields/*/preview?*", async route => {
    const url = new URL(route.request().url());
    const field = url.pathname.split("/")[3], channel = url.searchParams.get("channel_id")!;
    const name = `${url.searchParams.get("size") ?? "image"} ${field} ${channel}`;
    await note(name);
    if (once.has(name)) { once.delete(name); await route.fulfill(busy); return; }
    if (lost.has(name)) { await route.fulfill({ status: 404, headers, json: { detail: "artifact_unavailable" } }); return; }
    await route.fulfill({ headers: { ...headers, "X-Cytellect-Preview-Display": JSON.stringify(range(field, channel)) }, contentType: "image/png", body: PNG });
  });
  await page.route("**/v1/revisions/**", async route => {
    const url = new URL(route.request().url()), field = url.searchParams.get("field_id") ?? "a", what = url.pathname.split("/").pop()!;
    await note(`${what} ${field}`);
    await route.fulfill(what === "region-result" ? { headers, json: { report: { revision_id: `r-${field}`, protocol_version: "3.0.0", field_failures: [], exclusions: [],
      field_tables: { [field]: { rows: regions.map(({ id }) => ({ region_id: id, channel_id: "dapi", area_px: 9, area_um2: null, mean: 5, median: 5, integrated: 45 })) } } },
      masks: { regions, metadata: { mask_revision_id: `r-${field}` } }, config: { recipe, measurement, backgrounds: {}, confirmed_channel_ids: [] } } }
      : what === "nucleus-table" ? { headers, json: nucleusTableFixture({ fieldId: field, revision: `r-${field}`, channels, nuclei: [1, 2, 3] }) } : { headers, json: { entries: [] } });
  });
  await page.route("**/v1/jobs/drawn*/**", async route => {
    const file = new URL(route.request().url()).pathname.split("/").pop()!;
    await note(file);
    if (gone(file)) { await route.fulfill(ended); return; }
    if (failed(file)) { await route.fulfill(busy); return; }
    await route.fulfill(file === "result" ? { headers, json: { revision_id: "cohort", source_kind: "region-2d", analysis_kind: "region-comparison", region_comparison_version: "2.0.0", spec: {}, estimates, comparisons: [], counts: [], warnings: [], source_fields: [],
      figure: { source_files: ["figure.svg"], forms: [], compositions: ["quantification"], style: { width_mm: 89 } } } }
      : { headers, contentType: "image/svg+xml", body: "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"300\" height=\"200\"><text x=\"9\" y=\"90\">Saved figure</text></svg>" });
  });
  return { asked, hold, lost, over, once, written };
}

test("all that opens an analysis is asked for at once, and its names and its first picture do not wait for the rest", async ({ page }) => {
  const { asked, hold } = await analysis(page), me = hold("me"), picture = hold("image a dapi"), others = hold("image a npm1");
  await page.goto(`/workspace/?id=${ID}`, { waitUntil: "commit" });
  await expect.poll(() => [...new Set(asked)].sort()).toEqual(["/adopted-results", "/analysis-spec", "/assistant-messages", "/channel-assignments", "/field-links", "/region-fields", "/selection", "analysis", "me"]);
  // Nothing of it before it is known who is there.
  await expect(page.getByText("field a")).toHaveCount(0);
  me();
  const list = page.getByRole("complementary", { name: "視野一覧" });
  await expect(list.getByRole("button", { name: /^field a .*核 3$/ })).toBeVisible();
  // Whoever hears the screen is told that it goes on.
  await expect(page.getByRole("status").filter({ hasText: "画像を読み込み中…" })).toBeVisible();
  // The places of the small images do not look like fields without a signal.
  expect(await list.locator("img").first().evaluate(image => getComputedStyle(image).backgroundColor)).toBe("rgb(238, 240, 243)");
  // The outlines are there: they wait for the image. So do the pictures of the list, and the stains that are not shown.
  expect(asked.filter(name => /^(small|image a npm1|nucleus-table)/.test(name))).toEqual([]);
  picture();
  const image = page.locator("main svg[aria-label^='field a']");
  await expect(image.locator("image").first()).toBeVisible();
  await expect(image.locator("polygon, path").first()).toBeAttached();
  await expect.poll(() => asked.filter(name => name.startsWith("image a")).sort()).toEqual(["image a dapi", "image a gfp", "image a npm1"]);
  // A stain that is still on its way says so, and is left for another one.
  const stains = page.getByRole("group", { name: "染色" });
  await stains.getByRole("button", { name: "NPM1" }).click();
  await expect(page.getByText("画像を読み込み中…")).toBeVisible();
  await stains.getByRole("button", { name: "GFP" }).click();
  await expect(page.locator("main svg[aria-label='field a GFP']")).toBeVisible();
  others();
  await page.waitForTimeout(300);
  await expect(page.locator("main svg[aria-label='field a GFP']")).toBeVisible();
  // Each once.
  expect([...asked].filter(name => /^(image|region-result|analysis$|\/region-fields|\/adopted|\/channel|\/field|\/analysis-spec)/.test(name)).filter((name, at, all) => all.indexOf(name) !== at)).toEqual([]);
});

test("a link to the saved figure shows it before any image is asked for", async ({ page }) => {
  const { asked, hold } = await analysis(page), me = hold("me"), saved = hold("/jobs"), figure = hold("figure.svg");
  await page.goto(`/workspace/?id=${ID}&step=figure`, { waitUntil: "commit" });
  await expect.poll(() => asked).toContain("/jobs");
  me();
  // Until it is known what is saved, nothing is said of it, and nothing can be pressed that would make it again.
  const results = page.getByRole("region", { name: "図の作成・保存" });
  await expect(results.getByRole("status").filter({ hasText: "読み込み中…" })).toBeVisible();
  await page.waitForTimeout(500);
  await expect(results.getByRole("button", { name: /計算/ })).toHaveCount(0);
  await expect(results.getByText(/\d 視野/)).toHaveCount(0);
  await expect(results.getByRole("region", { name: "選択中の条件" })).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "指標", exact: true })).toHaveCount(0);
  await expect(results.getByText(/輝度|面積/)).toHaveCount(0);
  saved();
  await expect.poll(() => asked).toContain("figure.svg");
  await page.waitForTimeout(500);
  expect(asked.filter(name => /^(image|region-result)/.test(name))).toEqual([]);
  figure();
  await expect(page.getByText("Saved figure")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "指標", exact: true })).toBeVisible();
  await expect.poll(() => asked.some(name => name.startsWith("image a"))).toBe(true);
});

test("two groups open side by side in one step, on the range that they share", async ({ page }) => {
  const { asked, hold } = await analysis(page, { "/analysis-spec": pair }), second = hold("image b dapi");
  // Every picture that a pane has shown.
  await page.addInitScript(() => {
    const seen = (window as unknown as { seen: Set<string> }).seen = new Set<string>(), tops = (window as unknown as { tops: Set<number> }).tops = new Set<number>();
    const look = () => { const table = document.querySelector("section[aria-label^=Control] [role=region]"); if (table) tops.add(Math.round(table.getBoundingClientRect().top)); for (const image of document.querySelectorAll("section[aria-label^=Control] svg image")) seen.add(image.getAttribute("href") ?? ""); requestAnimationFrame(look); };
    look();
  });
  await page.goto(`/workspace/?id=${ID}`);
  const panes = page.locator("section[aria-label^=Control], section[aria-label^=Treated]"), pictures = panes.locator("svg image");
  await expect.poll(() => asked).toEqual(expect.arrayContaining(["image a dapi", "image b dapi", "region-result a"]));
  await page.waitForTimeout(500);
  await expect(panes.getByText("画像を読み込み中…")).toHaveCount(2);
  // The tables stand where they stay.
  const tables = () => page.getByRole("region", { name: /の測定値$/ }).evaluateAll(all => all.map(one => Math.round(one.getBoundingClientRect().top))), before = await tables();
  await expect(pictures).toHaveCount(0);
  await expect(page.getByText("表示範囲：画像ごと")).toHaveCount(0);
  second();
  await expect(pictures).toHaveCount(2);
  await expect(page.locator("summary", { hasText: "共通の表示範囲" })).toBeVisible();
  // Never first on a range of its own.
  await page.waitForTimeout(1500);
  expect(await page.evaluate(() => (window as unknown as { seen: Set<string> }).seen.size)).toBe(1);
  expect(await tables()).toEqual(before);
  // Never without the room of the images; only the line of the AI comes in under them.
  const tops = await page.evaluate(() => [...(window as unknown as { tops: Set<number> }).tops]);
  expect(Math.max(...tops) - Math.min(...tops)).toBeLessThan(60);
});

test("a stain that cannot be read leaves the other one on the screen, says so where it is asked for, and is read again", async ({ page }) => {
  const { lost } = await analysis(page, { "/region-fields": (records["/region-fields"] as { image_info: { channels: unknown[] } }[]).map(field => ({ ...field, image_info: { ...field.image_info, channels: channels.slice(0, 2) } })),
    "/channel-assignments": { ...(records["/channel-assignments"] as object), assignments: (records["/channel-assignments"] as { assignments: unknown[] }).assignments.slice(0, 2) } });
  lost.add("image a gfp");
  await page.goto(`/workspace/?id=${ID}`);
  const picture = (stain: string) => page.locator(`main svg[aria-label='field a ${stain}']`), stains = page.getByRole("group", { name: "染色" });
  await expect(picture("DAPI")).toBeVisible();
  await expect(stains.getByRole("button", { name: "重ねて表示" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("status").filter({ hasText: "GFP：画像を読み込めません。" })).toBeVisible();
  await stains.getByRole("button", { name: "GFP" }).click();
  const said = page.getByRole("status").filter({ hasText: "画像を読み込めません。" });
  await expect(said).toBeVisible();
  await expect(page.getByText("画像を読み込み中…")).toHaveCount(0);
  lost.clear();
  await said.getByRole("button", { name: "再読み込み" }).click();
  await expect(picture("GFP")).toBeVisible();
  await expect(page.locator("[aria-label='field a GFPの画像操作']")).toBeFocused();
  await expect(said).toHaveCount(0);
});

test("on a phone nothing below the list moves when the names come", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { hold } = await analysis(page), fields = hold("/region-fields");
  await page.goto(`/workspace/?id=${ID}`);
  const list = page.getByRole("complementary", { name: "視野一覧" }), height = () => list.evaluate(element => element.getBoundingClientRect().height);
  await expect(list).toBeVisible();
  const before = await height();
  fields();
  await expect(list.getByRole("button", { name: /^field a / })).toBeVisible();
  expect(await height()).toBe(before);
});

const statistics = { name: "測定結果の統計解析" }, figure = { name: "図の作成・保存" };
for (const [part, step] of [["/jobs", "statistics"], ["/jobs", "figure"], ["result", "statistics"], ["result", "figure"]])
  test(`saved results that cannot be read are not taken for none: nothing is written or calculated (${part}, ${step})`, async ({ page }) => {
    const { lost, written } = await analysis(page, { "/analysis-spec": pair });
    lost.add(part);
    await page.goto(`/workspace/?id=${ID}&step=${step}`);
    const results = page.getByRole("region", step === "figure" ? figure : statistics), again = results.getByRole("button", { name: "再読み込み" });
    await expect(results.getByRole("status").filter({ hasText: "保存した結果を読み込めません。" })).toBeVisible();
    // Longer than the screen takes to calculate a choice that has no result.
    await page.waitForTimeout(3000);
    expect(written).toEqual([]);
    await expect(results.getByRole("button", { name: "計算", exact: true })).toHaveCount(0);
    await expect(page.getByRole("status").filter({ hasText: "読み込めません。" })).toHaveCount(1);
    // The button stays under the keyboard while it is asked again.
    await again.focus();
    await page.keyboard.press("Enter");
    await expect(again).toHaveAttribute("aria-disabled", "true");
    await expect(again).toBeFocused();
    await expect(again).not.toHaveAttribute("aria-disabled");
    await expect(again).toBeFocused();
    // What cannot be read for good does not keep the researcher from calculating; still nothing is calculated by itself.
    if (step === "statistics") await expect(results.getByRole("button", { name: "計算", exact: true }).first()).toBeVisible();
    await page.waitForTimeout(1500);
    expect(written).toEqual([]);
    lost.clear();
    await page.keyboard.press("Enter");
    await expect(again).toHaveCount(0);
    await expect.poll(() => page.evaluate(() => document.activeElement === document.body)).toBe(false);
    await expect(step === "figure" ? results.getByText("Saved figure") : results.getByRole("region", { name: "結果のまとめ" })).toBeVisible();
  });

test("what fails once is asked for once more by itself", async ({ page }) => {
  const { asked, once, written } = await analysis(page, { "/analysis-spec": pair });
  for (const name of ["/jobs", "result", "figure.svg", "image a dapi"]) once.add(name);
  await page.goto(`/workspace/?id=${ID}&step=figure`);
  await expect(page.getByText("Saved figure")).toBeVisible();
  const times = (name: string) => asked.filter(one => one === name).length;
  expect(["/jobs", "result", "figure.svg"].map(times)).toEqual([2, 2, 2]);
  await page.getByRole("navigation", { name: "作業の切替" }).getByRole("button", { name: "画像" }).click();
  await expect(page.locator("section[aria-label^=Control] svg image")).toBeVisible();
  expect(times("image a dapi")).toBe(2);
  expect(written).toEqual([]);
});

test("a figure that cannot be read says so and is read again", async ({ page }) => {
  const { lost } = await analysis(page);
  lost.add("figure.svg");
  await page.goto(`/workspace/?id=${ID}&step=figure`);
  const said = page.getByRole("status").filter({ hasText: "図を読み込めません。" });
  await expect(said).toBeVisible();
  await expect(page.getByText("図を読み込み中…")).toHaveCount(0);
  lost.clear();
  await said.getByRole("button", { name: "再読み込み" }).click();
  await expect(page.getByText("Saved figure")).toBeVisible();
  await expect(page.getByRole("button", { name: /^グラフを選択/ })).toBeFocused();
});

test("the results that somebody opens are asked for at once, though the picture hangs", async ({ page }) => {
  const { asked, hold } = await analysis(page);
  hold("image a");
  await page.goto(`/workspace/?id=${ID}`);
  await expect.poll(() => asked).toContain("image a dapi");
  expect(asked).not.toContain("/jobs");
  await page.getByRole("navigation", { name: "作業の切替" }).getByRole("button", { name: "グラフ" }).click();
  await expect.poll(() => asked, { timeout: 1000 }).toContain("/jobs");
});

test("beside an image that hangs the other one is shown after a moment, also while the screen is drawn again and again", async ({ page }) => {
  const { hold } = await analysis(page, { "/analysis-spec": pair });
  hold("image b dapi");
  await page.goto(`/workspace/?id=${ID}`);
  const picture = page.locator("section[aria-label^=Control] svg image");
  await expect(page.getByText("画像を読み込み中…")).toHaveCount(2);
  for (let turn = 0; turn < 9; turn++) { await page.setViewportSize({ width: 1440, height: 900 - turn % 2 * 20 }); await page.waitForTimeout(400); }
  await expect(picture).toHaveCount(1, { timeout: 500 });
  await expect(page.locator("summary", { hasText: "表示範囲：画像ごと" })).toBeVisible();
});

test("an image that hangs is asked for again after a while", async ({ page }) => {
  const { asked, hold } = await analysis(page), free = hold("image a dapi");
  await page.goto(`/workspace/?id=${ID}`);
  const said = page.getByRole("status").filter({ hasText: "画像を読み込み中…" }), again = said.getByRole("button", { name: "再読み込み" });
  await expect(said).toBeVisible();
  await page.waitForTimeout(5000);
  await expect(again).toHaveCount(0);
  await expect(again).toBeVisible({ timeout: 12_000 });
  // The first asking hangs on.
  hold("nothing");
  const before = asked.length;
  await again.click();
  await expect(again).toHaveAttribute("aria-disabled", "true");
  await expect.poll(() => asked.slice(before)).toContain("image a dapi");
  free();
  await expect(page.locator("main svg[aria-label='field a DAPI']")).toBeVisible();
});

test("a merge without a stain that cannot be read names it, and stays the choice", async ({ page }) => {
  const { lost } = await analysis(page);
  lost.add("image a npm1");
  await page.goto(`/workspace/?id=${ID}`);
  const merge = page.getByRole("button", { name: "重ねて表示" }), said = page.getByRole("status").filter({ hasText: "NPM1：画像を読み込めません。" });
  await merge.click();
  await page.locator("summary[aria-label=重ねる染色]").click();
  await page.getByRole("group", { name: "重ねる染色" }).getByRole("checkbox", { name: "GFP" }).check();
  await expect(said).toBeVisible();
  await expect(page.locator("main svg[aria-label='field a DAPI'] image")).toHaveCount(2);
  lost.add("image a gfp");
  await page.reload();
  await merge.click();
  await expect(merge).toHaveAttribute("aria-pressed", "true");
  const both = page.getByRole("status").filter({ hasText: "GFP、NPM1：画像を読み込めません。" }), again = both.getByRole("button", { name: "再読み込み" });
  await expect(page.locator("main svg[aria-label='field a DAPI']")).toBeVisible();
  await again.focus();
  await page.keyboard.press("Enter");
  await expect(again).toBeFocused();
  lost.clear();
  await expect(again).not.toHaveAttribute("aria-disabled");
  await again.click();
  await expect(both).toHaveCount(0);
  await expect(merge).toHaveAttribute("aria-pressed", "true");
});

test("what a value belongs to is not guessed: without the list of the stains nothing is calculated, and it says so", async ({ page }) => {
  const { lost, written } = await analysis(page, { "/analysis-spec": pair, "/jobs": [] });
  lost.add("/colours");
  await page.goto(`/workspace/?id=${ID}&step=statistics`);
  const results = page.getByRole("region", statistics), said = results.getByRole("status").filter({ hasText: "どの染色がどれかを読み込めません。" });
  await expect(said).toBeVisible();
  await expect(results.getByRole("button", { name: "計算", exact: true }).first()).toBeDisabled();
  await page.waitForTimeout(2000);
  expect(written).toEqual([]);
  lost.clear();
  await said.getByRole("button", { name: "再読み込み" }).click();
  await expect(said).toHaveCount(0);
  // Now the choice is calculated, as always.
  await expect.poll(() => written.length).toBeGreaterThan(0);
});

for (const part of ["/colours", "result"])
  test(`the end of a session is no empty answer, and what it kept away is read after the next sign-in (${part})`, async ({ page }) => {
    const { asked, over, written } = await analysis(page, { "/analysis-spec": pair, ...(part === "/colours" ? { "/jobs": [] } : {}) });
    over.add(part);
    await page.goto(`/workspace/?id=${ID}&step=statistics`);
    await expect.poll(() => asked).toContain(part);
    await page.waitForTimeout(3000);
    expect(written).toEqual([]);
    over.clear();
    const before = asked.length;
    // The next answer says that somebody is signed in again.
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect.poll(() => asked.slice(before)).toContain(part);
    await expect(page.getByRole("region", statistics).getByRole("button", { name: "再読み込み" })).toHaveCount(0);
  });

test("where no result can be read, only the first of them are asked for", async ({ page }) => {
  const { asked, lost } = await analysis(page, { "/jobs": Array.from({ length: 60 }, (_, at) => ({ id: `drawn${at}`, kind: "statistics", state: "succeeded", revision_id: `cohort${at}`, created: at })) });
  lost.add("result");
  await page.goto(`/workspace/?id=${ID}&step=statistics`);
  await expect(page.getByRole("region", statistics).getByRole("button", { name: "再読み込み" })).toBeVisible();
  await page.waitForTimeout(1500);
  // Twenty at a time, each once more by itself.
  expect(asked.filter(name => name === "result")).toHaveLength(40);
});

test("a list of the stains that hangs says that it is waited for, and is asked for again after a while", async ({ page }) => {
  const { asked, hold, written } = await analysis(page, { "/analysis-spec": pair, "/jobs": [] }), free = hold("/colours");
  await page.goto(`/workspace/?id=${ID}&step=statistics`);
  const results = page.getByRole("region", statistics), said = results.getByRole("status").filter({ hasText: "読み込み中…" }), again = said.getByRole("button", { name: "再読み込み" });
  await expect(results.getByRole("button", { name: "計算", exact: true }).first()).toBeDisabled();
  await expect(said).toHaveCount(1);
  await expect(again).toHaveCount(0);
  await expect(again).toBeVisible({ timeout: 18_000 });
  expect(written).toEqual([]);
  free();
  await expect(said).toHaveCount(0);
  expect(asked.filter(name => name === "/colours").length).toBeGreaterThan(0);
});
