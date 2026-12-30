/** The entry screens of the Web service on the real entry, relay and API (scripts/cloud_stack.py), with a stand-in for Google. */
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import axe from "axe-core";

/** Two people of one laboratory, one of another, and one who has a Google account and no laboratory. */
const YAMADA = "yamada@example.ac.jp", SATO = "sato@example.ac.jp", SUZUKI = "suzuki@example.ac.jp", TANAKA = "tanaka@example.ac.jp";
/** One field of BBBC013 in two stains, as a folder. */
const read = (name: string) => ({ name, bytes: readFileSync(`../../fixtures/public/bbbc013/${name}`).toString("base64") });
const IMAGES = ["A01-dapi.tif", "A01-gfp.tif"].map(read), TWO_FIELDS = [...IMAGES, ...["A12-dapi.tif", "A12-gfp.tif"].map(read)], SECOND_FIELD = TWO_FIELDS.slice(2);

const button = (page: Page) => page.getByRole("link", { name: "Google でログイン" });
/** Chooses an account on the page that stands in for Google. */
async function choose(page: Page, who: string) {
  await page.bringToFront();
  await page.getByRole("link", { name: who }).click();
}
/** From the sign-in through Google as `who`. */
async function enter(page: Page, who: string) {
  // The browser draws only the tab in front, and nothing is pressed in one that is not drawn.
  await page.bringToFront();
  await button(page).click();
  await choose(page, who);
}
/** The tab of a sign-in beside a waiting screen has done its work and is gone. When it stays, the failure says what it shows. */
async function closes(tab: Page) {
  const answers: string[] = [];
  tab.on("response", answer => { if (answer.url().includes("/auth/")) answers.push(`${answer.status()} ${new URL(answer.url()).pathname}`); });
  const gone = await tab.waitForEvent("close").then(() => true, () => tab.isClosed());
  if (!gone) throw new Error(`The tab stays open at ${tab.url()} with "${await tab.locator("body").innerText()}" after ${answers.join(", ")}`);
}
async function signIn(page: Page, who: string, path = "/") {
  await page.goto(`/login/?next=${encodeURIComponent(path)}`);
  await enter(page, who);
  await expect(page).not.toHaveURL(/\/login\//);
}
async function signOut(page: Page) {
  await page.bringToFront();
  await page.goto("/account/");
  await page.getByRole("button", { name: "ログアウト" }).click();
  await expect(page).toHaveURL(/\/login\/$/);
}
const START = "画像をここに入れる";
/** The image of the analysis that has come from the two files. */
const added = (page: Page) => page.getByRole("complementary", { name: "視野一覧" }).getByRole("img");
/** Drops the folder EdU_inhibitor with the images on the start, and waits for the analysis screen to send them. */
async function dropFolder(page: Page) {
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
  const sent = page.waitForRequest(request => request.method() === "POST" && /\/imports$/.test(request.url()));
  await drop(page);
  expect((await sent).postDataJSON().files.map(({ path }: { path: string }) => path)).toEqual(["EdU_inhibitor/A01-dapi.tif", "EdU_inhibitor/A01-gfp.tif"]);
}
const drop = (page: Page, given = IMAGES) => page.evaluate(images => {
  const files = images.map(({ name, bytes }) => new File([Uint8Array.from(atob(bytes), char => char.charCodeAt(0))], name));
  const entry = { isDirectory: true, isFile: false, createReader: () => { const rest = [files.map(file => ({ isDirectory: false, isFile: true, fullPath: `/EdU_inhibitor/${file.name}`, file: (done: (file: File) => void) => done(file) })), []]; return { readEntries: (done: (entries: unknown[]) => void) => done(rest.shift()!) }; } };
  const event = new DragEvent("drop", { bubbles: true, cancelable: true });
  Object.defineProperty(event, "dataTransfer", { value: { types: ["Files"], files: [], items: [{ kind: "file", getAsFile: () => null, webkitGetAsEntry: () => entry }] } });
  // Beside the frame: the whole page takes files.
  document.querySelector("header")!.dispatchEvent(event);
  // What the page does not take, the browser opens in its place.
  return event.defaultPrevented;
}, given);
/** Answers to `path` wait until the function that this returns is called. */
async function hold(page: Page, path: string | RegExp) {
  let go!: () => void;
  const free = new Promise<void>(done => { go = done; });
  await page.route(path, async route => { await free; await route.continue().catch(() => undefined); });
  return go;
}
const keptNames = (page: Page) => page.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]));

/** WCAG 2.2 AA as far as a program can tell; and at each width all is large enough to press and nothing moves sideways. */
async function expectAccessible(page: Page) {
  const size = page.viewportSize()!;
  for (const [width, height] of [[1920, 1080], [1440, 900], [1100, 800], [720, 450], [390, 844], [320, 568]]) { // 720 × 450: 1440 × 900 at a zoom of 200 %.
    await page.setViewportSize({ width, height });
    // Given from outside: the policy of the screens lets no other script in.
    await page.evaluate(axe.source);
    const found = await page.evaluate(async () => {
      const { violations } = await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] });
      const low = [...document.querySelectorAll<HTMLElement>("a, button, summary, input:not([hidden])")].filter(element => element.checkVisibility())
        .filter(element => (element.closest("label") ?? element).getBoundingClientRect().height < 44).map(element => element.textContent || element.id);
      const { scrollWidth, clientWidth } = document.documentElement;
      return { violations: violations.flatMap(({ id, nodes }) => nodes.map(node => `${id}: ${node.target}`)), low, sideways: scrollWidth - clientWidth };
    });
    expect({ width, ...found }).toEqual({ width, violations: [], low: [], sideways: 0 });
  }
  await page.setViewportSize(size);
}

test("a researcher signs in with Google by keyboard alone, comes back to where they were going, and signs out", async ({ page, context }) => {
  const refused: string[] = [];
  page.on("console", message => { if (/Content Security Policy/.test(message.text())) refused.push(message.text()); });
  await page.goto("/workspace/?id=abc");
  await expect(page).toHaveURL(/\/login\/\?next=%2Fworkspace%2F%3Fid%3Dabc$/);
  await expect(page.getByRole("heading", { name: "ログイン" })).toBeVisible();
  // One button, and the way in for someone new. Nothing to type.
  await expect(page.locator("input")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "お問い合わせ" })).toHaveAttribute("href", "https://yuto-matsui.com/contact/");
  await expectAccessible(page);
  await page.keyboard.press("Tab");
  await expect(button(page)).toBeFocused();
  await page.keyboard.press("Enter");
  await page.getByRole("link", { name: YAMADA }).press("Enter");
  await expect(page).toHaveURL(/\/workspace\/\?id=abc$/);

  await page.goto("/account/?next=%2Fworkspace%2F");
  await expect(page.getByText("山田研究室")).toBeVisible();
  await expect(page.getByText("代表", { exact: true })).toBeVisible();
  await page.getByText("送信内容").first().press("Enter");
  await expectAccessible(page);
  await page.getByRole("button", { name: "ログアウト" }).press("Enter");
  await expect(page).toHaveURL(/\/login\/$/);
  expect(await context.cookies()).toEqual([]);
  await page.goto("/account/");
  await expect(page).toHaveURL(/\/login\/\?next=%2Faccount%2F$/);
  expect(refused).toEqual([]);
});

test("the light stays below the text and its names apart, also in a low or a narrow window", async ({ page }) => {
  await page.goto("/login/");
  for (const [width, height] of [[1920, 1080], [1440, 900], [1100, 800], [720, 450], [390, 844], [320, 568], [844, 390]]) {
    await page.setViewportSize({ width, height });
    const { text, light, names } = await page.evaluate(() => {
      const names = [...document.querySelectorAll("[data-dye]")].map(name => name.getBoundingClientRect());
      return { text: document.querySelector("main")!.getBoundingClientRect().bottom, light: names[0] && document.querySelector("[data-dye]")!.parentElement!.getBoundingClientRect().top,
        names: names.map(({ left, right }) => [left, right]) };
    });
    expect(light, `${width}`).toBeGreaterThanOrEqual(text);
    expect(names).toHaveLength(4);
    expect(names[0][0]).toBeGreaterThanOrEqual(0);
    for (let i = 1; i < 4; i++) expect(names[i][0] - names[i - 1][1], `${width}: ${i}`).toBeGreaterThan(2);
  }
});

test("an account without a laboratory is told so, and leaves no address behind", async ({ page, context }) => {
  await page.goto("/login/?next=%2Faccount%2F");
  await button(page).click();
  await choose(page, TANAKA);
  await expect(page.getByRole("heading", { name: "ログインできません" })).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: TANAKA })).toHaveText(`${TANAKA}このアカウントは登録されていません。`);
  await expect(page).toHaveURL(/\/login\/\?next=%2Faccount%2F$/);
  await expect(page.getByRole("link", { name: "お問い合わせ" })).toBeVisible();
  expect(await context.cookies()).toEqual([]);
  await expectAccessible(page);
  // With another account it goes on to where they were going.
  await button(page).click();
  await choose(page, SUZUKI);
  await expect(page).toHaveURL(/\/account\/$/);
  await expect(page.getByText("鈴木研究室")).toBeVisible();
});

test("the first start takes a folder anywhere on the page; from then on the analyses are cards", async ({ page }) => {
  await signIn(page, SUZUKI);
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "できあがりの例を開く" }).click();
  await expect(page.getByRole("dialog", { name: "画像 1 枚あたりの核の数" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "画像 1 枚あたりの核の数" })).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "できあがりの例を開く" })).toBeFocused();

  await dropFolder(page);
  await expect(page).toHaveURL(/\/workspace\/\?id=[\w-]+$/);
  await expect(added(page)).toBeVisible();
  const id = new URL(page.url()).searchParams.get("id");

  await page.goto("/");
  const card = page.getByRole("link", { name: "EdU_inhibitor" });
  await expect(card).toContainText("画像 1 枚、今日");
  await expect(card).toHaveAttribute("href", `/workspace/?id=${id}`);
  // Until there is a figure, the card shows the image.
  await expect(card.locator("img")).toHaveJSProperty("complete", true);
  await expectAccessible(page);
  // A new analysis begins with its images, not with the last analysis.
  await page.getByRole("link", { name: "新しい解析" }).click();
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
  // Another laboratory has its own.
  await signOut(page);
  await signIn(page, YAMADA);
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
});

test("a sign-out empties every open tab, and nothing of the images stays behind", async ({ page, context }) => {
  await signIn(page, YAMADA, "/workspace/");
  const other = await context.newPage();
  await other.goto("/workspace/");
  await dropFolder(other);
  await expect(added(other)).toBeVisible();
  await signOut(page);
  await expect(other).toHaveURL(/\/login\/$/);
  await expect(added(other)).toHaveCount(0);
  expect(await keptNames(other)).not.toContain("A01");
});

test("a tab of the person before neither shows nor sends anything once somebody else is signed in", async ({ page, context }) => {
  // This tab hears nothing of the others, as one that the browser has put to sleep.
  const asleep = await context.newPage();
  await asleep.addInitScript(() => { delete (window as { BroadcastChannel?: unknown }).BroadcastChannel; });
  await signIn(page, YAMADA, "/workspace/");
  await asleep.goto("/workspace/");
  await dropFolder(asleep);
  await expect(added(asleep)).toBeVisible();
  // Nor does it ask how its analysis goes on: the images are the first that it sends.
  const wake = await hold(asleep, /\/v1\/(?!workspaces\/[^/]+\/imports)/);
  await signOut(page);
  await signIn(page, SUZUKI);
  const analyses = async () => (await (await context.request.get("/v1/workspaces")).json() as unknown[]).length;
  const before = await analyses();
  const answer = asleep.waitForResponse(response => /\/imports$/.test(response.url()) && response.request().method() === "POST");
  // Brought to the front, the tab would hear of it before.
  await drop(asleep, SECOND_FIELD);
  expect((await answer).status()).toBe(409);
  wake();
  await asleep.bringToFront();
  // It becomes the new person's tab, with nothing of the one before.
  await expect(asleep).toHaveURL(/:\d+\/$/);
  await expect(asleep.getByRole("heading", { name: before ? "解析" : START, exact: true })).toBeVisible();
  expect(await keptNames(asleep)).not.toContain("A01");
  expect(await analyses()).toBe(before);
});

test("「戻る」 brings back an empty screen until the service has said who is there", async ({ page }) => {
  await signIn(page, SATO, "/account/");
  await expect(page.getByText(SATO)).toBeVisible();
  await page.route("**/v1/auth/web/me", route => route.abort());
  // What a browser does with a page that it puts away as it is, and brings back.
  const move = (name: string) => page.evaluate(event => { window.dispatchEvent(new PageTransitionEvent(event, { persisted: true })); return document.documentElement.style.visibility; }, name);
  expect(await move("pagehide")).toBe("hidden");
  expect(await move("pageshow")).toBe("");
  await expect(page.getByText("サーバーに接続できません。")).toBeVisible();
  await expect(page.getByText(SATO)).toHaveCount(0);
  await page.unroute("**/v1/auth/web/me");
  await page.getByRole("button", { name: "再接続" }).click();
  await expect(page.getByText(SATO)).toBeVisible();
});

test("images dropped after the session has ended are kept, and come once the person has signed in beside them", async ({ page, context }) => {
  await signIn(page, SATO, "/workspace/");
  await dropFolder(page);
  await expect(added(page)).toHaveCount(1);
  await context.clearCookies();
  // The tab comes back into view, and hears that the session is over.
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  const notice = page.getByText("ログインの期限が切れました。");
  await expect(notice).toBeVisible();
  await drop(page, SECOND_FIELD);
  await expect(page.getByText("取り込みが、途中で止まっている。")).toBeVisible();
  await expect(added(page)).toHaveCount(1);
  // The end of the session is said once.
  await expect(notice).toHaveCount(1);
  const [tab] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: "ログイン", exact: true }).click()]);
  await expect(tab).toHaveURL(/\/login\/\?next=%2Flogin%2F%3Fdone$/);
  // It closes itself.
  await Promise.all([closes(tab), enter(tab, SATO)]);
  await expect(notice).toHaveCount(0);
  // By themselves.
  await expect(added(page)).toHaveCount(2);
  await expect(page.getByText("取り込みが、途中で止まっている。")).toHaveCount(0);
  // The same while an analysis is being read: it opens by itself after the sign-in.
  const go = await hold(page, "**/v1/workspaces/*/region-fields");
  await page.reload();
  await expect(page.getByText("読み込み中…").first()).toBeVisible();
  await context.clearCookies();
  go();
  await expect(notice).toHaveCount(1);
  // A browser that does not let a page close its tab: the page says what to do.
  await context.addInitScript(() => { window.close = () => undefined; });
  const [kept] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: "ログイン", exact: true }).click()]);
  await enter(kept, SATO);
  await expect(kept.getByRole("heading", { name: "ログインしました" })).toBeVisible();
  await expect(kept.getByText("このタブを閉じると、元の画面で続けられます。")).toBeVisible();
  await expect(kept.getByRole("link", { name: "解析の一覧" })).toHaveAttribute("href", "/");
  await expectAccessible(kept);
  await expect(added(page)).toHaveCount(2);
  await expect(notice).toHaveCount(0);
});

test("somebody else who signs in from the line gets their own screen, and the one that waited is emptied", async ({ page, context }) => {
  await signIn(page, SATO, "/workspace/");
  await dropFolder(page);
  await expect(added(page)).toBeVisible();
  await context.clearCookies();
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  const [tab] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: "ログイン", exact: true }).click()]);
  await enter(tab, SUZUKI);
  await expect(tab).toHaveURL(/:\d+\/$/);
  await expect(page).toHaveURL(/:\d+\/$/);
  await expect(page.getByRole("link", { name: "アカウント" })).toBeVisible();
  await expect(added(page)).toHaveCount(0);
  expect(await keptNames(page)).not.toContain("A01");
});

test("a region that is drawn and not yet saved outlasts the end of the session, a save that fails and the sign-in", async ({ page, context }) => {
  await signIn(page, SATO, "/workspace/");
  await dropFolder(page);
  await expect(added(page)).toBeVisible();
  // Nothing on this computer runs the detection that follows.
  await expect(page.getByText("核の検出を開始中")).toBeVisible();
  await page.getByRole("button", { name: "実行を中止" }).click();
  await page.getByRole("button", { name: "設定パネル" }).click();
  await page.locator("select", { has: page.locator("option[value=confirmed_roi]") }).last().selectOption("confirmed_roi");
  await page.getByRole("button", { name: "背景ROIを描画" }).click();
  // A point is there when the image shows it. The page can move meanwhile, as when it says that the detection was stopped.
  for (const [at, [x, y]] of [[0.4, 0.4], [0.6, 0.4], [0.6, 0.6]].entries()) await expect(async () => {
    const image = page.getByRole("group", { name: /^A01 / }), place = (await image.boundingBox())!;
    await page.mouse.click(place.x + place.width * x, place.y + place.height * y);
    await expect.poll(async () => new Set((await image.locator("polyline, polygon").evaluateAll(all => all.map(one => one.getAttribute("points")).join(" "))).split(/\s+/).filter(Boolean)).size, { timeout: 1000 }).toBeGreaterThan(at);
  }).toPass();
  const save = page.getByRole("button", { name: "描画を保存" }), notice = page.getByText("ログインの期限が切れました。");
  await expect(save).toBeEnabled();
  await context.clearCookies();
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(notice).toHaveCount(1);
  await save.click();
  await expect(page.getByText("保存できませんでした。描画は保持しています。")).toBeVisible();
  await expect(notice).toHaveCount(1);
  const [tab] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: "ログイン", exact: true }).click()]);
  await enter(tab, SATO);
  await expect(notice).toHaveCount(0);
  await expect(save).toBeEnabled();
  await save.click();
  await expect(save).toHaveCount(0);
  await expect(page.getByText("保存済み")).toHaveCount(2);
});

test("images dropped while a screen still waits, or on the analyses, begin the analysis; no screen lets the browser open them", async ({ page }) => {
  await page.goto("/login/");
  await expect.poll(() => drop(page)).toBe(true);
  await signIn(page, SUZUKI, "/account/");
  await expect(page.getByText("鈴木研究室")).toBeVisible();
  expect(await drop(page)).toBe(true);
  await expect(page).toHaveURL(/\/account\/$/);
  for (const [path, held, text] of [["/workspace/", "**/v1/auth/web/me", "接続を確認中…"], ["/", "**/v1/workspaces", "読み込み中…"]]) {
    const go = await hold(page, held);
    await page.goto(path);
    await expect(page.getByText(text)).toBeVisible();
    expect(await drop(page)).toBe(true);
    go();
    await expect(added(page)).toBeVisible();
    await expect(page).toHaveURL(/\/workspace\/\?id=[\w-]+$/);
    await page.unroute(held);
  }
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "解析", exact: true })).toBeVisible();
  expect(await drop(page)).toBe(true);
  await expect(added(page)).toBeVisible();
  await expect(page).toHaveURL(/\/workspace\/\?id=[\w-]+$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("画像解析");
});

test("an analysis takes images while it is opened, and also while its detection is under way", async ({ page }) => {
  await signIn(page, SUZUKI, "/workspace/");
  const runs = /\/v1\/workspaces\/[^/]+\/runs$/, asked = page.waitForRequest(request => runs.test(request.url()) && request.method() === "POST");
  await dropFolder(page);
  await (await asked).response();
  const go = await hold(page, "**/v1/workspaces/*/region-fields");
  await page.reload();
  await expect(page.getByText("読み込み中…").first()).toBeVisible();
  expect(await drop(page, SECOND_FIELD)).toBe(true);
  // It says that it has them.
  await expect(page.getByText("受け取り：2")).toBeVisible();
  go();
  await expect(added(page)).toHaveCount(2);
  // The run is picked up again, and can be stopped. The nuclei of the image that came are looked for next: that is another run.
  const stop = page.getByRole("button", { name: "実行を中止" }), state = page.locator("header").getByRole("status").first();
  await expect(state).toContainText("保存した処理を再開中");
  await stop.click();
  await expect(state).toContainText("0/2 視野");
  await stop.click();
  await expect(stop).toHaveCount(0);
  await expect(added(page)).toHaveCount(2);
});

test("an image that did not come while the session was over is read after the sign-in", async ({ page, context }) => {
  await signIn(page, SUZUKI, "/workspace/");
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
  await drop(page, TWO_FIELDS);
  await expect(added(page)).toHaveCount(2);
  const line = page.getByRole("link", { name: "ログイン", exact: true });
  const shown = (field: string) => page.getByRole("group", { name: new RegExp(`^${field} `) });
  // The one that was read first is shown and stays, and which of the two that is, the order in which their files arrived decides.
  const image = page.getByRole("group", { name: /^A(?:01|12) / }).first();
  await expect(image).toBeVisible();
  const other = (await image.getAttribute("aria-label"))!.startsWith("A01") ? "A12" : "A01";
  // The session ends before another field is opened: its image does not come.
  await context.clearCookies();
  await page.getByRole("complementary", { name: "視野一覧" }).getByRole("button", { name: new RegExp(other) }).click();
  await expect(line).toBeVisible();
  await expect(page.getByText("画像を読み込み中…").first()).toBeVisible();
  const [tab] = await Promise.all([context.waitForEvent("page"), line.click()]);
  await Promise.all([closes(tab), enter(tab, SUZUKI)]);
  await page.bringToFront();
  await expect(shown(other).first()).toBeVisible();
  await expect(page.getByText("画像を読み込み中…")).toHaveCount(0);
});

test("a folder that cannot be read is named as such while an analysis is still being opened", async ({ page }) => {
  await signIn(page, SUZUKI, "/account/");
  const go = await hold(page, "**/v1/workspaces/*/region-fields");
  await page.goto("/workspace/?id=11111111-1111-4111-8111-111111111111");
  const broken = () => page.evaluate(() => {
    const event = new DragEvent("drop", { bubbles: true, cancelable: true });
    const entry = { isDirectory: true, fullPath: "/EdU", createReader: () => ({ readEntries: (_: unknown, refuse: (error: Error) => void) => refuse(new Error("gone")) }) };
    Object.defineProperty(event, "dataTransfer", { value: { types: ["Files"], files: [], items: [{ kind: "file", getAsFile: () => null, webkitGetAsEntry: () => entry }] } });
    document.querySelector("header")!.dispatchEvent(event);
  });
  const said = page.getByText("フォルダーを読み込めません。もう一度入れてください。");
  await expect(page.getByText("読み込み中…").first()).toBeVisible();
  await broken();
  await expect(said).toBeVisible();
  go();
  // An analysis that is open names it in its list, with what to do.
  await page.goto("/workspace/");
  await dropFolder(page);
  await expect(added(page)).toBeVisible();
  await broken();
  const list = page.getByRole("region", { name: "取り込んだファイル" });
  await expect(list.getByText("EdU", { exact: true })).toBeVisible();
  await expect(list.getByRole("button", { name: "フォルダーを選ぶ" })).toBeVisible();
});

test("the button leads to where the sign-in was opened for, or it cannot be pressed yet", async ({ page }) => {
  // The page as it is before its programs run.
  await page.route("**/_next/static/chunks/**", route => route.abort());
  await page.goto("/login/?next=%2Fworkspace%2F");
  await expect(page.getByText("Google でログイン")).toBeVisible();
  await expect(button(page)).toHaveCount(0);
  await page.unroute("**/_next/static/chunks/**");
  await page.reload();
  await expect(button(page)).toHaveAttribute("href", /next=%2Fworkspace%2F$/);
});

test("the analysis screen that cannot be fetched keeps the images, and opens with them once the connection is back", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  // Everything but what the entry screens themselves need.
  const entry = new Set<string>();
  let cut = false;
  await page.route("**/_next/static/chunks/**", route => {
    const url = route.request().url();
    if (cut && !entry.has(url)) return route.abort();
    entry.add(url);
    return route.continue();
  });
  const go = await hold(page, "**/v1/auth/web/me");
  await page.goto("/workspace/");
  await expect(page.getByText("接続を確認中…")).toBeVisible();
  cut = true; go();
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
  await drop(page);
  await expect(page.getByText("サーバーに接続できません。")).toBeVisible();
  await page.getByRole("button", { name: "再接続" }).click();
  await expect(page.getByText("サーバーに接続できません。")).toBeVisible();
  cut = false;
  await page.getByRole("button", { name: "再接続" }).click();
  await expect(added(page)).toBeVisible();
});

test("a card that could not be read says nothing untrue and is read again; a wide figure takes two columns", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  const figure = (width: number) => `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="200" viewBox="0 0 ${width} 200"><rect width="${width}" height="200" fill="#ccc"/></svg>`;
  let lost = true;
  await page.route("**/v1/workspaces", route => route.fulfill({ json: ["wide", "usual", "empty"].map((id, i) => ({ id, title: id, created: 1e9 - i, deleted: false })) }));
  await page.route("**/v1/workspaces/*/*", route => {
    const [id, what] = route.request().url().split("/").slice(-2);
    if (lost) return route.abort();
    return route.fulfill({ json: what === "analysis-spec" ? { spec: null } : what === "jobs" && id !== "empty" ? [{ id, kind: "statistics", state: "succeeded", created: 1 }] : [] });
  });
  await page.route("**/v1/jobs/*/files/figure.svg", route => route.fulfill({ contentType: "image/svg+xml", body: figure(route.request().url().includes("wide") ? 800 : 270) }));
  const failed = page.waitForEvent("requestfailed");
  await page.goto("/");
  await failed;
  await expect(page.getByRole("link", { name: "usual" })).toBeVisible();
  await page.waitForTimeout(500);
  await expect(page.getByText("図：なし")).toHaveCount(0);
  lost = false;
  await expect(page.getByRole("listitem").locator("img")).toHaveCount(2);
  const none = page.getByText("図：なし");
  await expect(none).toHaveCount(1);
  const size = async (id: string) => (await page.getByRole("listitem").filter({ hasText: id }).boundingBox())!;
  await expect.poll(async () => Math.round((await size("wide")).width - 2 * (await size("usual")).width)).toBe(16);
  expect(Math.abs((await size("wide")).height - (await size("usual")).height)).toBeLessThan(2);
  // In the middle of its place.
  const off = await none.evaluate(place => { const words = document.createRange(); words.selectNodeContents(place); const a = words.getBoundingClientRect(), b = place.getBoundingClientRect(); return [a.x + a.width / 2 - b.x - b.width / 2, a.y + a.height / 2 - b.y - b.height / 2].map(Math.abs); });
  expect(Math.max(...off)).toBeLessThan(2);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(async () => (await size("wide")).width).toBe((await size("usual")).width);
});

test("a sign-in over another one ends the session before it, also when both were begun side by side", async ({ page, context }) => {
  // Google is on another site: on the way back the browser keeps the session's own cookie to itself.
  const session = async () => (await context.cookies()).find(cookie => cookie.name.endsWith("-session"))!.value;
  const opens = async (value: string) => (await fetch(new URL("/v1/auth/web/me", page.url()), { headers: { cookie: `__Host-cytellect-session=${value}` } })).status;
  const other = await context.newPage();
  for (const tab of [page, other]) {
    await tab.bringToFront();
    await tab.goto("/login/?next=%2Faccount%2F");
    await button(tab).click();
    await expect(tab.getByRole("link", { name: YAMADA })).toBeVisible();
  }
  expect(new URL(page.url()).hostname).toBe("127.0.0.1");
  await choose(page, YAMADA);
  await expect(page.getByText("山田研究室")).toBeVisible();
  const first = await session();
  expect(await opens(first)).toBe(200);
  // The one begun beside it works too, and takes the place of the first.
  await choose(other, SUZUKI);
  await expect(other.getByText("鈴木研究室")).toBeVisible();
  await expect.poll(() => opens(first)).toBe(401);
  const second = await session();
  expect(await opens(second)).toBe(200);
  // Whoever is turned away signs nobody out.
  await other.goto("/v1/auth/web/google/start?next=%2Faccount%2F");
  await choose(other, TANAKA);
  await expect(other).toHaveURL(/:\d+\/(login|account)\//);
  expect([await session(), await opens(second)]).toEqual([second, 200]);
});
