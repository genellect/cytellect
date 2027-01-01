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
  // The nuclei are looked for by themselves. Nothing finds them on this computer, unless its stack does the analyses.
  await expect(page.getByRole("complementary", { name: "視野一覧" })).toContainText(/検出待ち|（候補）/, { timeout: 60_000 }); if (await button(page, "実行を中止").isVisible()) await button(page, "実行を中止").click();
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
    await expect(sent(page)).toBeVisible(); await expect(page.getByRole("complementary", { name: "視野一覧" })).toContainText("細胞ROI 1更新中");
    go(); await expect(outlines(page)).toHaveCount(2);
  });
  expect(requests).toEqual(["POST /v1/revisions/*/region-corrections"]);
  await expect(sent(page)).toHaveCount(0); await expect(page.getByText("更新中").filter({ visible: true })).toHaveCount(0); await expect(button(page, "領域を描画")).toBeFocused();
  // Back and forth, one request each, and as it was saved after a reload.
  expect(await asked(page, () => button(page, "元に戻す").click())).toEqual(["POST /v1/workspaces/*/selection"]); await expect(outlines(page)).toHaveCount(1);
  expect(await asked(page, () => button(page, "やり直す").click())).toEqual(["POST /v1/workspaces/*/selection"]); await expect(outlines(page)).toHaveCount(2);
  const places = () => outlines(page).evaluateAll(paths => paths.map(path => path.getAttribute("d"))), before = await places();
  // What is read then comes in the small form, and draws the same.
  const read = page.waitForResponse(/\/region-result\?/);
  await page.reload(); expect(Object.keys((await (await read).json()).masks.regions)).toEqual(["ids", "steps"]);
  await expect(outlines(page)).toHaveCount(2); expect(await places()).toEqual(before);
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
  // Why stands at the drawing, with what helps, and nowhere else.
  const why = page.getByRole("alert").filter({ hasText: /./ });
  await expect(why).toHaveCount(1); await expect(why).toContainText("保存できませんでした。保存されている内容が、画面と違います。"); await expect(sent(page)).toHaveCount(0);
  await why.getByRole("button", { name: "再読み込み" }).click(); await expect(why).toHaveCount(0); await expect(button(page, "描画を保存")).toBeEnabled(); await expect(outlines(page)).toHaveCount(2);
  await save(page); await expect(outlines(page)).toHaveCount(3); await page.reload(); await expect(outlines(page)).toHaveCount(3);
});

test("the next one is drawn while one is saved, and saved after it", async ({ page }) => {
  const go = await hold(page, "**/region-corrections"); let sentNow = 0;
  page.on("request", request => { if (request.url().endsWith("/region-corrections")) sentNow++; });
  await draw(page, 200, 200); await save(page); await expect(sent(page)).toHaveCount(1);
  // The rest of the page is free as well.
  for (const name of ["統計", "画像"]) await page.getByRole("navigation", { name: "作業の切替" }).getByRole("button", { name, exact: true }).click();
  await expect(sent(page)).toHaveCount(1); await draw(page, 320, 200); await save(page); await expect(sent(page)).toHaveCount(2); await expect(button(page, "元に戻す")).toBeDisabled();
  await draw(page, 440, 200); expect(sentNow).toBe(1);
  go(); await expect(outlines(page)).toHaveCount(3); await expect(sent(page)).toHaveCount(0); expect(sentNow).toBe(2);
  // What was being drawn when the answers came goes on.
  await save(page); await expect(outlines(page)).toHaveCount(4); await page.reload(); await expect(outlines(page)).toHaveCount(4);
});

test("a drawing over another region comes back with the reason, the keys work, and nothing moves", async ({ page }) => {
  const image = page.locator("[data-review-frame]").filter({ visible: true }), place = async () => { const { x, y, width } = (await image.boundingBox())!; return [x, y, width]; }, before = await place(), why = page.getByRole("alert").filter({ hasText: /./ });
  await draw(page, 60, 60); await save(page); await expect(why).toHaveCount(1);
  await expect(why).toHaveText("保存できませんでした。ほかの領域と重なっています。"); expect(await place()).toEqual(before);
  const points = () => page.locator("svg polygon").filter({ visible: true }).last().getAttribute("points"), four = (await points())!.split(" ").length;
  // The reason lies on the image, and lets the presses through; the first moment takes none.
  await page.waitForTimeout(600); const line = (await why.boundingBox())!; await page.mouse.click(line.x + line.width - 20, line.y + line.height / 2); expect((await points())!.split(" ")).toHaveLength(four + 1); await page.keyboard.press("Backspace");
  await page.keyboard.press("Backspace"); expect((await points())!.split(" ")).toHaveLength(four - 1); await page.keyboard.press("Escape");
  await expect(why).toHaveCount(0); await expect(button(page, "領域を描画")).toBeEnabled(); await expect(outlines(page)).toHaveCount(1);
  // Refused while another screen is open, it is said there, and one press leads to it.
  const go = await hold(page, "**/region-corrections"); await draw(page, 60, 60); await save(page); await page.getByRole("navigation", { name: "作業の切替" }).getByRole("button", { name: "統計", exact: true }).click(); go();
  await expect(why).toContainText("輪郭を保存できませんでした。描画は保持しています。"); await why.getByRole("button", { name: "開く" }).click();
  await expect(why).toContainText("ほかの領域と重なっています。"); await expect(button(page, "描画を保存")).toBeEnabled();
  // It can be given up from there as well.
  await button(page, "描画の取り消し").click(); await draw(page, 60, 60); const once = await hold(page, "**/region-corrections"); await save(page); await page.getByRole("navigation", { name: "作業の切替" }).getByRole("button", { name: "統計", exact: true }).click(); once();
  await why.getByRole("button", { name: "描画を破棄" }).click(); await expect(why).toHaveCount(0); await page.getByRole("navigation", { name: "作業の切替" }).getByRole("button", { name: "画像", exact: true }).click(); await expect(button(page, "領域を描画")).toBeEnabled(); await expect(outlines(page)).toHaveCount(1);
});

test("a correction goes on while another analysis is opened, and is there on the way back", async ({ page }) => {
  const go = await hold(page, "**/region-corrections");
  await draw(page, 200, 200); await save(page); await expect(sent(page)).toBeVisible(); const before = page.url();
  await button(page, "新しいワークスペース").click(); await expect(page).not.toHaveURL(before); await expect(outlines(page)).toHaveCount(0);
  go(); await page.waitForTimeout(1500); await expect(page.getByRole("alert").filter({ hasText: /./ })).toHaveCount(0); await expect(page.getByText("更新中").filter({ visible: true })).toHaveCount(0);
  await page.goBack(); await expect(page).toHaveURL(before); await expect(outlines(page)).toHaveCount(2); await expect(sent(page)).toHaveCount(0);
  await draw(page, 320, 200); await save(page); await expect(outlines(page)).toHaveCount(3); await button(page, "元に戻す").click(); await expect(outlines(page)).toHaveCount(2);
  await page.reload(); await expect(outlines(page)).toHaveCount(2);
});

test("a drawing that is refused while its analysis is left is there again on the way back", async ({ page }) => {
  const go = await hold(page, "**/region-corrections"), left = page.url(), points = () => page.locator("svg polygon").filter({ visible: true }).last().getAttribute("points"), why = page.getByRole("alert").filter({ hasText: /./ });
  // The first lies over the outline that is there, the second does not and waits behind it.
  await draw(page, 60, 60); const drawn = await points(); await save(page); await draw(page, 200, 200); await save(page); await expect(sent(page)).toHaveCount(2);
  await button(page, "新しいワークスペース").click(); await expect(page).not.toHaveURL(left); await expect(outlines(page)).toHaveCount(0);
  go(); await page.waitForTimeout(2000); await expect(why).toHaveCount(0);
  await page.goBack(); await expect(page).toHaveURL(left); await expect(outlines(page)).toHaveCount(2); await expect(why).toHaveText("保存できませんでした。ほかの領域と重なっています。");
  expect(await points()).toBe(drawn); await expect(button(page, "描画を保存")).toBeEnabled();
  await button(page, "描画の取り消し").click(); await expect(why).toHaveCount(0); await expect(outlines(page)).toHaveCount(2); await expect(button(page, "領域を描画")).toBeEnabled();
});

test("the browser asks before a page is closed on which something is not saved yet, and only then", async ({ page }) => {
  const asked: string[] = []; page.on("dialog", async dialog => { asked.push(dialog.type()); await dialog.dismiss(); });
  const go = await hold(page, "**/region-corrections"); await draw(page, 200, 200); await save(page); await expect(sent(page)).toHaveCount(1);
  await page.close({ runBeforeUnload: true }); await expect.poll(() => asked).toEqual(["beforeunload"]); expect(page.isClosed()).toBe(false);
  go(); await expect(outlines(page)).toHaveCount(2); await expect(sent(page)).toHaveCount(0);
  await page.close({ runBeforeUnload: true }); await expect.poll(() => page.isClosed()).toBe(true); expect(asked).toHaveLength(1);
});

test("an undo and a redo show on the image what they change while they are saved", async ({ page }) => {
  await draw(page, 200, 200); await save(page); await expect(outlines(page)).toHaveCount(2);
  const go = await hold(page, /\/v1\/workspaces\/[^/]+\/selection$/), leaving = page.locator("[data-leaving]").filter({ visible: true });
  await button(page, "元に戻す").click(); await expect(leaving).toHaveCount(1); await expect(leaving).toHaveAttribute("data-region", "2"); await expect(sent(page)).toHaveCount(0);
  go(); await expect(outlines(page)).toHaveCount(1); await expect(leaving).toHaveCount(0);
  await button(page, "やり直す").click(); await expect(outlines(page)).toHaveCount(2); await expect(sent(page)).toHaveCount(0);
  // Every press counts, however quick.
  await draw(page, 320, 200); await save(page); await expect(outlines(page)).toHaveCount(3); await page.locator("[data-review-frame] > [tabindex]").filter({ visible: true }).focus();
  await page.evaluate(() => { for (let more = 3; more--;) document.activeElement!.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true })); });
  await expect(outlines(page)).toHaveCount(0); await expect(button(page, "元に戻す")).toBeDisabled();
});

test("a region is left alone until its own correction is saved", async ({ page }) => {
  const go = await hold(page, "**/region-corrections"), redraw = button(page, "輪郭を再描画"), why = page.getByRole("alert").filter({ hasText: /./ });
  await outlines(page).first().dispatchEvent("click"); await redraw.click(); const image = (await page.locator('[data-drawing="true"]').boundingBox())!, scale = image.width / 640;
  for (const [x, y] of [[40, 40], [100, 40], [100, 100]]) await page.mouse.click(image.x + x * scale, image.y + y * scale);
  await save(page); await expect(sent(page)).toHaveCount(1); await expect(redraw).toHaveAttribute("aria-disabled", "true"); await redraw.click({ force: true });
  await expect(why).toHaveText("この領域は保存中です。"); await expect(button(page, "描画を保存")).toHaveCount(0);
  go(); await expect(sent(page)).toHaveCount(0); await expect(why).toHaveCount(0); await redraw.click(); await expect(button(page, "描画を保存")).toBeVisible();
});

test("a correction whose answer is lost is not made twice", async ({ page }) => {
  let times = 0;
  // The service saves it; the answer does not arrive.
  await page.route("**/region-corrections", async route => { if (times++) return route.continue(); await route.fetch(); await route.abort("connectionreset"); });
  await draw(page, 200, 200); await save(page);
  await expect(outlines(page)).toHaveCount(2); expect(times).toBe(2);
  await page.reload(); await expect(outlines(page)).toHaveCount(2);
});

test("nothing moves under a press when a correction begins or ends to be saved", async ({ page }) => {
  // Place and size of what is around the image, by what it says without its numbers.
  const places = () => page.evaluate(() => Object.fromEntries([...document.querySelectorAll<HTMLElement>("header button, aside button, [class*=measureToggle] button, [class*=tableHeading] button, h3, table")]
    .filter(own => own.checkVisibility({ visibilityProperty: true })).map(own => {const box = own.getBoundingClientRect();
      return [own.tagName === "TABLE" ? "table" : (own.getAttribute("title") || own.textContent!).replace(/更新中( · )?|( · )?\d+/g, ""), [box.x, box.y, ...(own.tagName === "BUTTON" ? [box.width, box.height] : [])].map(Math.round)];})));
  type Places = Awaited<ReturnType<typeof places>>;
  const moved = (before: Places, now: Places) => Object.keys(before).filter(name => now[name] && String(now[name]) !== String(before[name])).map(name => `${name} ${before[name]} -> ${now[name]}`);
  let go = () => {}, held = Promise.resolve();
  await page.route("**/region-corrections", async route => { await held; await route.continue(); });
  const image = page.getByLabel(/の画像操作$/), bar = page.locator("[class*=measureToggle]"), values = bar.getByRole("button", { name: /測定値/ });
  for (const [width, height, table] of [[1440, 900, false], [1100, 800, true], [390, 844, false], [390, 844, true]] as const) {
    await page.setViewportSize({ width, height }); if ((await values.getAttribute("aria-expanded")) !== String(table)) await values.click();
    // The last region goes, and one comes: the number beside 測定値 goes and comes as well.
    for (const change of ["選択領域を削除", "元に戻す"]) {
      if (change === "選択領域を削除") { await outlines(page).first().focus(); await page.keyboard.press("Enter"); await expect(button(page, change)).toBeEnabled(); }
      const undo = change === "元に戻す"; if (undo) await page.route("**/selection", async route => { if (route.request().method() === "POST") await held; await route.fallback(); });
      held = new Promise<void>(resolve => { go = resolve; }); await image.hover(); await page.waitForTimeout(300);
      const before = await places(); expect(Object.keys(before)).toEqual(expect.arrayContaining(["この視野を除外"]));
      await button(page, change).click(); await page.waitForTimeout(400); expect.soft(moved(before, await places()), `${change} ${width}, table ${table}: while it is saved`).toEqual([]);
      go(); await expect(outlines(page)).toHaveCount(undo ? 1 : 0); await expect(page.getByText("更新中").filter({ visible: true })).toHaveCount(0); await page.waitForTimeout(400);
      // A table under the image is higher with a row more, and goes to the chosen row, also sideways: there the buttons count.
      const after = await places(); if (table) for (const own of [before, after]) for (const [name, place] of Object.entries(own)) { if (place.length < 4) delete own[name]; place[1] = 0; }
      expect.soft(moved(before, after), `${change} ${width}, table ${table}: saved`).toEqual([]);
    }
  }
});
