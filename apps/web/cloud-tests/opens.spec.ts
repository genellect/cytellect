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
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg==", "base64");
const answers: Record<string, unknown> = {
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
/** The analysis of these records. `asked`: what was asked for, in this order. `hold(part)`: that waits until the function that it returns is called. */
async function analysis(page: Page) {
  await signIn(page, YAMADA, "/account/");
  await expect(page.getByText("山田研究室")).toBeVisible();
  const { user, lab } = await (await page.request.get("/v1/auth/web/me")).json(), headers = { "X-Cytellect-Account": `${user}.${lab.id}` };
  const asked: string[] = [], held = new Map<string, Promise<void>>();
  const hold = (part: string) => { let go!: () => void; held.set(part, new Promise<void>(done => { go = done; })); return () => { held.delete(part); go(); }; };
  const note = async (name: string) => { asked.push(name); for (const [part, free] of held) if (name.includes(part)) await free; };
  await page.route("**/v1/auth/web/me", async route => { await note("me"); await route.continue(); });
  await page.route(url => url.pathname.startsWith(`/v1/workspaces/${ID}`), async route => {
    const part = new URL(route.request().url()).pathname.replace(`/v1/workspaces/${ID}`, "");
    await note(part || "analysis");
    await (route.request().method() !== "GET" ? route.fulfill({ status: 204, headers }) : part in answers ? route.fulfill({ headers, json: answers[part] }) : route.fulfill({ status: 404, headers, json: { detail: "not_found" } }));
  });
  await page.route("**/v1/region-fields/*/preview?*", async route => {
    const url = new URL(route.request().url());
    await note(`${url.searchParams.get("size") ?? "image"} ${url.pathname.split("/")[3]} ${url.searchParams.get("channel_id")}`);
    await route.fulfill({ headers, contentType: "image/png", body: PNG });
  });
  await page.route("**/v1/revisions/**", async route => {
    const url = new URL(route.request().url()), field = url.searchParams.get("field_id") ?? "a", what = url.pathname.split("/").pop()!;
    await note(`${what} ${field}`);
    await route.fulfill(what === "region-result" ? { headers, json: { report: { revision_id: `r-${field}`, protocol_version: "3.0.0", field_failures: [], exclusions: [],
      field_tables: { [field]: { rows: regions.map(({ id }) => ({ region_id: id, channel_id: "dapi", area_px: 9, area_um2: null, mean: 5, median: 5, integrated: 45 })) } } },
      masks: { regions, metadata: { mask_revision_id: `r-${field}` } }, config: { recipe, measurement, backgrounds: {}, confirmed_channel_ids: [] } } }
      : what === "nucleus-table" ? { headers, json: nucleusTableFixture({ fieldId: field, revision: `r-${field}`, channels, nuclei: [1, 2, 3] }) } : { headers, json: { entries: [] } });
  });
  await page.route("**/v1/jobs/drawn/**", async route => {
    const file = new URL(route.request().url()).pathname.split("/").pop()!;
    await note(file);
    await route.fulfill(file === "result" ? { headers, json: { revision_id: "cohort", source_kind: "region-2d", analysis_kind: "region-comparison", region_comparison_version: "2.0.0", spec: {}, estimates, comparisons: [], counts: [], warnings: [], source_fields: [],
      figure: { source_files: ["figure.svg"], forms: [], compositions: ["quantification"], style: { width_mm: 89 } } } }
      : { headers, contentType: "image/svg+xml", body: "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"300\" height=\"200\"><text x=\"9\" y=\"90\">Saved figure</text></svg>" });
  });
  return { asked, hold };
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
  await expect(page.getByText("画像を読み込み中…")).toBeVisible();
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
  const { asked, hold } = await analysis(page), me = hold("me"), figure = hold("figure.svg");
  await page.goto(`/workspace/?id=${ID}&step=figure`, { waitUntil: "commit" });
  await expect.poll(() => asked).toContain("/jobs");
  me();
  await expect.poll(() => asked).toContain("figure.svg");
  await page.waitForTimeout(500);
  expect(asked.filter(name => /^(image|region-result)/.test(name))).toEqual([]);
  figure();
  await expect(page.getByText("Saved figure")).toBeVisible();
  await expect.poll(() => asked.some(name => name.startsWith("image a"))).toBe(true);
});
