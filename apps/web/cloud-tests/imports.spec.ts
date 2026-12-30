/** The chosen files on their way to the storage, in the browser (docs/drafts/cloud-migration/units-web.md, W14-2). */
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import axe from "axe-core";
import { expect, test, type Page } from "@playwright/test";
import { storageOf, type Storage } from "./imports";
import { start } from "./screens";

/** Three public fields of BBBC013 in two stains, three times each. A byte behind the end of a TIFF makes it another file with the same image.
 * They lie on the disk, as those of a researcher: chosen again they have the same time of their last change. */
const FOLDER = mkdtempSync(join(tmpdir(), "cytellect-images-"));
const FILES = [1, 2, 3].flatMap(set => ["A01", "A06", "A12"].flatMap(well => ["dapi", "gfp"].map(stain => {
  const path = join(FOLDER, `set${set}_${well}-${stain}.tif`);
  writeFileSync(path, Buffer.concat([readFileSync(`../../fixtures/public/bbbc013/${well}-${stain}.tif`), Buffer.from([set])]));
  return path;
})));
test.afterAll(() => rmSync(FOLDER, { recursive: true, force: true }));
let storage: Storage;
/** What the API was sent of images: nothing but their names and sizes. */
let largest: number, asked: string[];
test.beforeEach(async ({ context, page }) => {
  storage = storageOf(context); largest = 0; asked = [];
  page.on("request", request => {
    const { pathname } = new URL(request.url());
    if (!pathname.startsWith("/v1/") || request.method() === "GET") return;
    largest = Math.max(largest, request.postDataBuffer()?.length ?? 0);
    asked.push(`${request.method()} ${pathname.split("/").at(-1)}`);
  });
  await page.goto("/login/?next=%2Fworkspace%2F");
  await page.getByRole("link", { name: "Google でログイン" }).click();
  await page.getByRole("link", { name: "suzuki@example.ac.jp" }).click();
  await expect(start(page).or(page.getByRole("heading", { name: "画像を追加" }))).toBeVisible();
});
const images = (page: Page) => page.getByRole("complementary", { name: "視野一覧" }).getByRole("img");
const add = (page: Page, files = FILES) => page.locator("input[type=file]:not([webkitdirectory]):not([accept*=csv])").first().setInputFiles(files);
const names = FILES.map(path => basename(path));

test("18 files go straight to the storage, each once, and none of their bytes to the API", async ({ page }) => {
  const refused: string[] = [];
  page.on("console", message => { if (/Content Security Policy|CORS/.test(message.text())) refused.push(message.text()); });
  await add(page);
  await expect(images(page)).toHaveCount(9, { timeout: 60_000 });
  expect([...storage.puts].sort()).toEqual([...names].sort()); expect(refused).toEqual([]);
  expect(largest).toBeLessThan(10_000);
  expect(asked.filter(line => line.endsWith("addresses")).length).toBeLessThanOrEqual(6);
});

// The page is gone before the service has heard of what it sent last: that may be noted before the new page looks, or only after.
for (const late of [false, true]) test(`after a lost connection and a new page, the same files go on: what has come is not sent again${late ? ", also when it is noted late" : ""}`, async ({ page, context }) => {
  let on = 0;
  const notes: Array<{ url: string; numbers: number[] }> = [];
  if (late) await context.route(/\/imports\/[^/]+\/arrived$/, async route => { notes.push({ url: route.request().url(), numbers: (route.request().postDataJSON() as { numbers: number[] }).numbers }); });
  await storage.meanwhile(route => ++on <= 7 ? route.continue() : route.abort("connectionreset"));
  await add(page);
  await expect.poll(() => on).toBeGreaterThan(10);
  // Nothing is said of a connection that may come back at once: the line counts on.
  await expect(page.getByText(/ファイルを取り込み中：\d+ \/ 18/).first()).toBeVisible();
  await expect.poll(() => storage.puts.length).toBe(7);
  const before = [...storage.puts];
  const looked = page.waitForResponse(answer => /\/imports\/[^/]+\/files$/.test(answer.url()) && answer.request().method() === "GET");
  await page.reload();
  await looked;
  if (late) {
    await context.unroute(/\/imports\/[^/]+\/arrived$/); expect(notes.length).toBeGreaterThan(0);
    for (const { url, numbers } of notes) expect(await page.evaluate(async ([url, numbers]) => (await fetch(url, { method: "POST", credentials: "include", headers: { "Content-Type": "application/json", "X-Cytellect-Request": "1" }, body: JSON.stringify({ numbers }) })).status, [url, numbers] as const)).toBe(200);
  }
  await storage.free();
  await expect(page.getByText("同じファイルをもう一度選ぶと、続きから始まる。")).toBeVisible();
  await add(page);
  await expect(images(page)).toHaveCount(9, { timeout: 60_000 });
  expect([...storage.puts].sort()).toEqual([...names].sort()); expect(storage.puts.slice(0, 7)).toEqual(before);
});

test("when the storage stays out of reach, the screen says so, and one press goes on", async ({ page }) => {
  await storage.meanwhile(route => route.abort("connectionreset"));
  await page.clock.install();
  await add(page, FILES.slice(0, 6));
  const told = page.getByText("画像の保管先に接続できません。通信の状態を確認してください。").first();
  await expect(async () => { await page.clock.runFor(4000); await expect(told).toBeVisible({ timeout: 500 }); }).toPass({ timeout: 60_000 });
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(axe.source);
    expect(await page.evaluate(async () => (await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] })).violations.map(({ id, nodes }) => `${id}: ${nodes.map(({ target }) => target)}`))).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await storage.free();
  const on = page.getByRole("button", { name: "続ける" }).first();
  await on.focus(); await page.keyboard.press("Enter");
  await expect(async () => { await page.clock.runFor(1000); await expect(images(page)).toHaveCount(3, { timeout: 500 }); }).toPass({ timeout: 60_000 });
  expect(storage.puts).toHaveLength(6);
});

test("images whose reading waits for the budget say so and until when, at the start and beside the work, which goes on", async ({ page }) => {
  // The budget is not used up here: these answers say so of the import that is held.
  let held = "";
  await page.route(/\/v1\/workspaces\/[^/]+\/imports(?:\/[^/]+(?:\/start)?)?(?:\?.*)?$/, async route => {
    const answer = await route.fetch(), body = await answer.json() as unknown;
    const hold = (view: { client_import_id?: string; state: string; progress: object }) => view.client_import_id === held && view.state !== "receiving"
      ? { ...view, state: "queued", waiting: "budget", fields: [], progress: { ...view.progress, read: 0, fields: 0, now: null } } : view;
    await route.fulfill({ response: answer, json: Array.isArray(body) ? body.map(hold) : answer.ok() ? hold(body as Parameters<typeof hold>[0]) : body });
  });
  const holdNext = () => page.waitForRequest(request => request.method() === "POST" && /\/imports$/.test(request.url())).then(request => { held = (request.postDataJSON() as { client_import_id: string }).client_import_id; });
  const why = /待機中：今月の計算枠（全利用者の合計）を使い切りました。枠が戻ると、自動で始まります（遅くとも \d+月1日）。画像の読み取り：0 \/ 2/;
  const looked = async () => {
    for (const [width, height] of [[1440, 900], [390, 844]]) {
      await page.setViewportSize({ width, height });
      await expect(page.getByText(why)).toBeVisible();
      await page.evaluate(axe.source);
      expect(await page.evaluate(async () => (await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] })).violations.map(({ id, nodes }) => `${id}: ${nodes.map(({ target }) => target)}`))).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
  };
  let named = holdNext();
  await add(page, FILES.slice(0, 2)); await named;
  await looked();
  held = "";
  await expect(images(page)).toHaveCount(1, { timeout: 60_000 });
  named = holdNext();
  await add(page, FILES.slice(2, 4)); await named;
  await looked();
  // Nobody has to wait for it: once the detection has let go of the image that is there, all can be done with it. Nothing runs
  // the detection here (scripts/cloud_stack.py), so it goes on until it is stopped. What is saved before it can be stopped, too, and does not end it.
  await expect(page.getByText(/核(?:を検出中|の検出を開始中)/).first()).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "実行を中止" }).click();
  await expect(page.getByRole("button", { name: "入力" }).first()).toBeEnabled();
  await expect(page.getByText(why)).toBeVisible();
  held = "";
  await expect(images(page)).toHaveCount(2, { timeout: 60_000 });
  await expect(page.getByText(why)).toHaveCount(0);
});

test("a detection that is stopped before the service has made it ends", async ({ page }) => {
  let make = () => {}, asked = () => {};
  const making = new Promise<void>(resolve => { make = resolve; }), request = new Promise<void>(resolve => { asked = resolve; });
  await page.route(/\/v1\/workspaces\/[^/]+\/runs$/, async route => {
    if (route.request().method() === "POST") { asked(); await making; }
    await route.continue();
  });
  await add(page, FILES.slice(0, 2));
  await request;
  const stop = page.getByRole("button", { name: "実行を中止" });
  await stop.click();
  make();
  await expect(stop).toHaveCount(0);
  await expect(page.getByRole("button", { name: "入力" }).first()).toBeEnabled();
});
