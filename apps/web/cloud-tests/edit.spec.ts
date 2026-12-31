/** Corrections of outlines on the real entry and API (scripts/cloud_stack.py), as one request each (K13-3). The outlines are drawn by
 * hand on one field of BBBC013, so no detection is needed; the numbers are what the service measures in them. */
import { readFileSync } from "node:fs";
import { expect, test, type Page, type Request } from "@playwright/test";
import { hold, start } from "./screens";

const IMAGES = ["A01-dapi.tif", "A01-gfp.tif"].map(name => ({ name, mimeType: "image/tiff", buffer: readFileSync(`../../fixtures/public/bbbc013/${name}`) }));
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
/** On the screen: an analysis that was left stays in the page, hidden. */
const outlines = (page: Page) => page.locator("[data-region]").filter({ visible: true }), sent = (page: Page) => page.locator("[data-sent]").filter({ visible: true });
/** Draws a square, by its place on the 640 pixels of the image. */
async function draw(page: Page, left: number, top: number) {
  await button(page, "領域を描画").click();
  const image = (await page.locator('[data-drawing="true"]').boundingBox())!, scale = image.width / 640;
  for (const [x, y] of [[left, top], [left + 40, top], [left + 40, top + 40], [left, top + 40]]) await page.mouse.click(image.x + x * scale, image.y + y * scale);
}
const save = (page: Page) => button(page, "描画を保存").click();
/** What the screen asks of the service while `act` is done and until nothing more is asked. */
async function asked(page: Page, act: () => Promise<unknown>) {
  const requests: string[] = [], note = (request: Request) => { const { pathname } = new URL(request.url()); if (pathname.startsWith("/v1/")) requests.push(`${request.method()} ${pathname.replace(/[0-9a-f-]{36}/g, "*")}`); };
  page.on("request", note);
  await act(); await page.waitForTimeout(1500);
  page.off("request", note);
  return requests;
}
/** Signed in, with the field open and one outline drawn, measured and adopted. */
test.beforeEach(async ({ page }) => {
  // A laboratory of its own: the entry tests begin with those that have no analysis yet.
  await page.goto("/login/?next=%2Fworkspace%2F"); await page.getByRole("link", { name: "Google でログイン" }).click(); await page.getByRole("link", { name: "takahashi@example.ac.jp" }).click();
  await expect(start(page).or(page.getByRole("heading", { name: "画像を追加" }))).toBeVisible();
  await page.locator('input[type="file"]:not([webkitdirectory]):not([accept*=csv])').first().setInputFiles(IMAGES);
  // The nuclei are looked for by themselves, and nothing finds them here.
  await expect(page.getByRole("complementary", { name: "視野一覧" })).toContainText("検出待ち", { timeout: 60_000 }); await button(page, "実行を中止").click();
  const region = page.getByRole("toolbar", { name: "画像の表示" }).getByRole("combobox", { name: "領域" });
  await region.selectOption({ label: "細胞ROI" });
  await button(page, "測定").click();
  await expect(button(page, "領域を描画")).toBeEnabled({ timeout: 60_000 });
  await draw(page, 40, 40); await save(page); await expect(outlines(page)).toHaveCount(1);
});

test("a correction is one request: the drawing is an outline at once, and its numbers follow", async ({ page }) => {
  await draw(page, 200, 200);
  // The answer waits, so that what is on screen before it can be looked at.
  let go = () => {};
  const held = new Promise<void>(resolve => { go = resolve; });
  await page.route("**/region-corrections", async route => { await held; await route.continue(); });
  const requests = await asked(page, async () => {
    await save(page);
    await expect(sent(page)).toBeVisible(); await expect(page.getByRole("complementary", { name: "視野一覧" })).toContainText("更新中 · 細胞ROI 1");
    go(); await expect(outlines(page)).toHaveCount(2);
  });
  expect(requests).toEqual(["POST /v1/revisions/*/region-corrections"]);
  await expect(sent(page)).toHaveCount(0); await expect(page.getByText("更新中")).toHaveCount(0); await expect(button(page, "領域を描画")).toBeFocused();
  // Back and forth, one request each, and as it was saved after a reload.
  expect(await asked(page, () => button(page, "元に戻す").click())).toEqual(["POST /v1/workspaces/*/selection"]); await expect(outlines(page)).toHaveCount(1);
  expect(await asked(page, () => button(page, "やり直す").click())).toEqual(["POST /v1/workspaces/*/selection"]); await expect(outlines(page)).toHaveCount(2);
  const places = () => outlines(page).evaluateAll(paths => paths.map(path => path.getAttribute("d"))), before = await places();
  await page.reload(); await expect(outlines(page)).toHaveCount(2); expect(await places()).toEqual(before);
});

test("the drawing is seen within 0.1 seconds and its outline within one", async ({ page }) => {
  const times: number[][] = [];
  for (let number = 0; number < 20; number++) {
    await draw(page, 20 + number % 5 * 120, 120 + Math.floor(number / 5) * 100);
    times.push(await page.evaluate(() => new Promise<number[]>(resolve => {
      const start = performance.now(), before = document.querySelectorAll("[data-region]").length; let seen = 0;
      const look = () => {
        if (!seen && document.querySelector("[data-sent]")) seen = performance.now() - start;
        if (document.querySelectorAll("[data-region]").length > before) resolve([seen, performance.now() - start]); else requestAnimationFrame(look);
      };
      document.querySelector<HTMLButtonElement>('button[aria-label="描画を保存"]')!.click(); requestAnimationFrame(look);
    })));
    await expect(button(page, "領域を描画")).toBeEnabled();
  }
  const [drawn, measured] = [0, 1].map(kind => times.map(value => value[kind]).sort((one, other) => one - other)[18]); // 95 % of 20
  console.log(`95 %: the drawing ${Math.round(drawn)} ms, the measured outline ${Math.round(measured)} ms`);
  test.skip(!process.env.CYTELLECT_WEB_URL, "The limits are for the service (PF-05); a shared test computer only says its times");
  expect(drawn).toBeLessThan(100); expect(measured).toBeLessThan(1000);
});

test("a refusal says what happened and keeps the drawing, which is saved once the page is read again", async ({ page, context }) => {
  const other = await context.newPage(); await other.goto(page.url()); await expect(outlines(other)).toHaveCount(1);
  await page.bringToFront(); await draw(page, 200, 200);
  // Another tab corrects the same outlines meanwhile.
  await other.bringToFront(); await draw(other, 320, 320); await save(other); await expect(outlines(other)).toHaveCount(2);
  await page.bringToFront(); await save(page);
  await expect(page.getByRole("alert").filter({ hasText: "保存されている内容が、画面に出ているものと違います。再読み込みしてください。" })).toBeVisible();
  await expect(page.getByText("保存できませんでした。描画は保持しています。")).toBeVisible(); await expect(sent(page)).toHaveCount(0);
  await button(page, "保存状態を再読み込み").click(); await expect(button(page, "描画を保存")).toBeEnabled(); await expect(outlines(page)).toHaveCount(2);
  await save(page); await expect(outlines(page)).toHaveCount(3); await page.reload(); await expect(outlines(page)).toHaveCount(3);
});

test("the next correction waits for the one before, and goes on from it", async ({ page }) => {
  const go = await hold(page, "**/region-corrections"); let sentNow = 0;
  page.on("request", request => { if (request.url().endsWith("/region-corrections")) sentNow++; });
  await draw(page, 200, 200); await save(page); await expect(sent(page)).toBeVisible();
  // Nothing can be drawn, deleted or undone over outlines that are about to change.
  await expect(button(page, "領域を描画")).toHaveCount(0); await outlines(page).first().click({ force: true }); await page.keyboard.press("Delete"); await page.waitForTimeout(300); expect(sentNow).toBe(1);
  go(); await expect(outlines(page)).toHaveCount(2); await draw(page, 320, 200); await save(page); await expect(outlines(page)).toHaveCount(3);
  expect(sentNow).toBe(2); await page.reload(); await expect(outlines(page)).toHaveCount(3);
});

test("a correction goes on while another analysis is opened, and is there on the way back", async ({ page }) => {
  const go = await hold(page, "**/region-corrections");
  await draw(page, 200, 200); await save(page); await expect(sent(page)).toBeVisible(); const before = page.url();
  await button(page, "新しいワークスペース").click(); await expect(page).not.toHaveURL(before); await expect(outlines(page)).toHaveCount(0);
  go(); await page.waitForTimeout(1500); await expect(page.getByRole("alert").filter({ hasText: /./ })).toHaveCount(0); await expect(page.getByText("更新中")).toHaveCount(0);
  await page.goBack(); await expect(page).toHaveURL(before); await expect(outlines(page)).toHaveCount(2); await expect(sent(page)).toHaveCount(0);
  await draw(page, 320, 200); await save(page); await expect(outlines(page)).toHaveCount(3); await button(page, "元に戻す").click(); await expect(outlines(page)).toHaveCount(2);
  await page.reload(); await expect(outlines(page)).toHaveCount(2);
});

test("a correction whose answer is lost is not made twice", async ({ page }) => {
  let times = 0;
  // The service saves it; the answer does not arrive.
  await page.route("**/region-corrections", async route => { if (times++) return route.continue(); await route.fetch(); await route.abort("connectionreset"); });
  await draw(page, 200, 200); await save(page);
  await expect(outlines(page)).toHaveCount(2); expect(times).toBe(2);
  await page.reload(); await expect(outlines(page)).toHaveCount(2);
});
