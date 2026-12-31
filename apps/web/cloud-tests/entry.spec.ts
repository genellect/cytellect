/** The entry screens of the Web service on the real entry, relay and API (scripts/cloud_stack.py), with a stand-in for Google. */
import { expect, test, type Page } from "@playwright/test";
import { answers, button, choose, drop, enter, expectAccessible, hold, IMAGES, SATO, SECOND_FIELD, signIn, signOut, start, SUZUKI, TANAKA, TWO_FIELDS, YAMADA } from "./screens";

/** The tab of a sign-in beside a waiting screen has done its work and is gone. When it stays, the failure says what it shows. */
async function closes(tab: Page) {
  const answers: string[] = [];
  tab.on("response", answer => { if (answer.url().includes("/auth/")) answers.push(`${answer.status()} ${new URL(answer.url()).pathname}`); });
  const gone = await tab.waitForEvent("close").then(() => true, () => tab.isClosed());
  if (!gone) throw new Error(`The tab stays open at ${tab.url()} with "${await tab.locator("body").innerText()}" after ${answers.join(", ")}`);
}
/** The image of the analysis that has come from the two files. */
const added = (page: Page) => page.getByRole("complementary", { name: "視野一覧" }).getByRole("img");
/** Drops the folder EdU_inhibitor with the images on the start, and waits for the analysis screen to send them. */
async function dropFolder(page: Page) {
  await expect(start(page)).toBeVisible();
  const sent = page.waitForRequest(request => request.method() === "POST" && /\/imports$/.test(request.url()));
  await drop(page);
  expect((await sent).postDataJSON().files.map(({ path }: { path: string }) => path)).toEqual(["EdU_inhibitor/A01-dapi.tif", "EdU_inhibitor/A01-gfp.tif"]);
}
const keptNames = (page: Page) => page.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]));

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

test("the first start takes a folder anywhere on the page; from then on the analysis is a card", async ({ page }) => {
  await signIn(page, SUZUKI);
  await expect(page.getByRole("heading", { name: "新しい解析" })).toBeVisible();
  // Nothing to look for yet.
  await expect(page.getByRole("searchbox")).toHaveCount(0);
  await expectAccessible(page);
  await dropFolder(page);
  await expect(page).toHaveURL(/\/workspace\/\?id=[\w-]+$/);
  await expect(added(page)).toBeVisible();
  const id = new URL(page.url()).searchParams.get("id");
  const place = async () => page.locator("header").getByRole("link", { name: "cytellect" }).boundingBox();
  const inAnalysis: unknown[] = [], atHome: unknown[] = [];
  for (const width of [1440, 1100, 390]) { await page.setViewportSize({ width, height: 844 }); inAnalysis.push(await place()); }

  for (const address of ["/", "/workspace/"]) {
    await page.goto(address);
    const card = page.getByRole("region", { name: "今日" }).getByRole("link", { name: "EdU_inhibitor" });
    await expect(card).toContainText("画像 1 枚");
    await expect(card).toHaveAttribute("href", `/workspace/?id=${id}`);
  }
  // The name of the product does not move when an analysis opens.
  for (const width of [1440, 1100, 390]) { await page.setViewportSize({ width, height: 844 }); atHome.push(await place()); }
  expect(atHome).toEqual(inAnalysis);
  await expectAccessible(page);
  // Another laboratory has its own.
  await signOut(page);
  await signIn(page, YAMADA);
  await expect(page.getByRole("heading", { name: "新しい解析" })).toBeVisible();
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
  await expect(start(asleep)).toBeVisible();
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

test("when the session ends while images that have all arrived are read, only the files that wait are called stopped, and all go on after the sign-in", async ({ page, context }) => {
  await signIn(page, SATO, "/workspace/");
  // The image is there, and its import has not been seen to end: for this page it is read on.
  let looks = 0;
  const views = /\/v1\/workspaces\/[^/]+\/imports\/[^/?]+(?:\?.*)?$/;
  await page.route(views, async route => {
    const answer = await route.fetch(), view = await answer.json() as { state?: string };
    if (answer.ok()) looks++;
    await route.fulfill({ response: answer, json: view.state === "done" ? { ...view, state: "reading" } : view });
  });
  await dropFolder(page);
  await expect(added(page)).toHaveCount(1);
  const before = looks; await expect.poll(() => looks).toBeGreaterThan(before);
  await context.clearCookies();
  await expect(page.getByText("ログインの期限が切れました。")).toBeVisible();
  // Nothing of it stopped: the service reads on. What is dropped now waits.
  await expect(page.getByText(/画像を読み取り中/)).toHaveCount(0);
  await expect(page.getByText("取り込みが、途中で止まっている。")).toHaveCount(0);
  await drop(page, SECOND_FIELD);
  await expect(page.getByText("取り込みが、途中で止まっている。")).toHaveCount(1);
  await page.unroute(views);
  const [tab] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: "ログイン", exact: true }).click()]);
  await Promise.all([closes(tab), enter(tab, SATO)]);
  await expect(added(page)).toHaveCount(2);
  await expect(page.getByText("取り込みが、途中で止まっている。")).toHaveCount(0);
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
  await expect(page.getByRole("link", { name: `アカウント ${SUZUKI}` })).toHaveText("S");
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
  for (const [path, held] of [["/workspace/", "**/v1/auth/web/me"], ["/", "**/v1/workspaces"]]) {
    const go = await hold(page, held);
    await page.goto(path);
    await expect(start(page)).toBeVisible();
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

test("「戻る」 in the moment in which the analysis behind the list is closed leads to it", async ({ page }) => {
  await signIn(page, SUZUKI);
  // The analysis stays behind the list until the service has answered that it detects the nuclei.
  const go = await hold(page, /\/v1\/workspaces\/[^/]+\/runs$/);
  await dropFolder(page);
  await expect(added(page)).toHaveCount(1);
  // The browser says 「戻る」 between the change on the screen and all that React does after it, which a slow computer leaves time for.
  await page.evaluate(() => {
    const address = location.href, state = history.state as unknown;
    const watch = new MutationObserver(changes => {
      if (location.pathname !== "/" || !changes.some(({ removedNodes }) => [...removedNodes].some(node => node instanceof HTMLElement && node.hidden && node.querySelector("aside")))) return;
      watch.disconnect(); history.pushState(state, "", address); dispatchEvent(new PopStateEvent("popstate", { state }));
      document.documentElement.dataset.back = "pressed";
    });
    watch.observe(document.body, { childList: true, subtree: true });
  });
  await page.getByRole("link", { name: "cytellect" }).click();
  await expect(start(page)).toBeVisible();
  go();
  await expect(page.locator("html[data-back=pressed]")).toHaveCount(1);
  await expect(added(page)).toHaveCount(1);
  await expect(start(page)).toHaveCount(0);
  await expect(page).toHaveTitle("EdU_inhibitor | Cytellect");
});

test("「戻る」 after a drop shows the list while the images go on, and nothing of them is lost on the way through the list", async ({ page, context }) => {
  await signIn(page, SUZUKI);
  await expect(start(page)).toBeVisible();
  let go!: () => void;
  const free = new Promise<void>(done => { go = done; });
  await context.route(/\/incoming\//, async route => { await free; await route.continue(); });
  await drop(page);
  await expect(page).toHaveURL(/\?id=[\w-]+$/);
  await expect(page).toHaveTitle("EdU_inhibitor | Cytellect");
  const first = page.url(), link = page.locator(`a[href="${new URL(first).pathname}${new URL(first).search}"]`);
  await page.goBack();
  await expect(page).toHaveURL(/:\d+\/$/);
  await expect(page).toHaveTitle("解析 | Cytellect");
  await expect(link).toBeVisible();
  // Others that are dropped on the list begin another analysis.
  await drop(page, SECOND_FIELD);
  await expect(page).toHaveURL(/\?id=[\w-]+$/);
  expect(page.url()).not.toBe(first);
  await page.goBack();
  await link.click();
  await expect(page).toHaveURL(first);
  await expect(added(page)).toHaveCount(0);
  go();
  await expect(added(page)).toHaveCount(1);
  // The name of the product leads to the list, 「戻る」 from there to the analysis, and the other one has its image too.
  await page.getByRole("link", { name: "cytellect" }).click();
  await expect(start(page)).toBeVisible();
  await page.goBack();
  await expect(added(page)).toHaveCount(1);
  await expect(page).toHaveTitle("EdU_inhibitor | Cytellect");
  await page.getByRole("link", { name: "cytellect" }).click();
  await page.getByRole("link", { name: "EdU_inhibitor" }).first().click();
  await expect(added(page)).toHaveCount(1);
});

test("after 「戻る」 and 「進む」 the keyboard goes on in the list, and at the heading of the images, whether something works or not", async ({ page }) => {
  await signIn(page, SUZUKI);
  await dropFolder(page);
  const list = page.getByRole("main", { name: "解析の一覧", exact: true }), images = page.getByRole("complementary", { name: "視野一覧" }).getByText(/^視野( \d+)?$/);
  for (const works of [true, false]) {
    if (!works) { await expect(added(page)).toBeVisible(); await expect(page.locator("header").getByRole("status").first()).toContainText("核の検出を開始中", { timeout: 60_000 }); await page.waitForTimeout(1000); }
    await page.goBack();
    await expect(list).toBeFocused();
    await page.goForward();
    await expect(images).toBeFocused();
  }
});

test("the + of an analysis leads to a new one also while its nuclei wait to be detected, and that goes on", async ({ page }) => {
  await signIn(page, SUZUKI);
  await dropFolder(page);
  await expect(page.locator("header").getByRole("status").first()).toContainText("核の検出を開始中", { timeout: 60_000 });
  const { pathname, search } = new URL(page.url());
  await page.getByRole("button", { name: "新しいワークスペース" }).click();
  await expect(page.getByRole("menuitem", { name: "フォルダーを選ぶ" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.locator(`a[href="${pathname}${search}"]`)).toHaveAccessibleDescription(/^核の検出を開始中 ?0 \/ 1 /, { timeout: 60_000 });
});

test("the + that is pressed during a save leads to the list at once; the save and the detection go on, and what is dropped then is for a new analysis", async ({ page, context }) => {
  await signIn(page, SUZUKI);
  let save!: () => void;
  const free = new Promise<void>(done => { save = done; }), sent: string[] = [];
  let held = 0;
  await context.route(/\/channel-assignments$/, async route => { if (route.request().method() === "PUT" && !held++) await free; await route.continue(); });
  await dropFolder(page);
  const { pathname, search } = new URL(page.url()), id = new URLSearchParams(search).get("id")!;
  page.on("request", request => { if (request.method() === "POST" && /\/imports$/.test(request.url())) sent.push(request.url()); });
  await expect.poll(() => held, { timeout: 60_000 }).toBeGreaterThan(0);
  await page.getByRole("button", { name: "新しいワークスペース" }).click();
  await expect(page.getByRole("menuitem", { name: "フォルダーを選ぶ" })).toBeFocused({ timeout: 2000 });
  await page.keyboard.press("Escape");
  save();
  await expect(page.locator(`a[href="${pathname}${search}"]`)).toHaveAccessibleDescription(/^核の検出を開始中 ?0 \/ 1 /, { timeout: 60_000 });
  expect(await drop(page)).toBe(true);
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0]).not.toContain(id);
});

test("the list follows the images that this page sends, and a new analysis inside another one ends no sending", async ({ page, context }) => {
  await signIn(page, SUZUKI);
  await expect(start(page)).toBeVisible();
  let go!: () => void;
  const free = new Promise<void>(done => { go = done; });
  await context.route(/\/incoming\//, async route => { await free; await route.continue(); });
  await drop(page);
  await expect(page).toHaveURL(/\?id=[\w-]+$/);
  const { pathname, search } = new URL(page.url()), link = page.locator(`a[href="${pathname}${search}"]`);
  // The + of the analysis leads to the list with the menu open, inside the page.
  await page.getByRole("button", { name: "新しいワークスペース" }).click();
  await expect(page.getByRole("menuitem", { name: "フォルダーを選ぶ" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(link).toHaveAccessibleDescription(/^ファイルを取り込み中 ?0 \/ 2 /);
  await expect(link).not.toContainText("画像 0 枚");
  // What was said of a drop on the list stays there.
  const said = page.getByText("画像が見つかりません", { exact: false });
  await drop(page, []);
  await expect(said).toBeVisible();
  await link.click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(said).toHaveCount(0);
  await page.goBack();
  await expect(said).toHaveCount(0);
  // They arrive and are read, and their nuclei are looked for, though nobody opens the analysis again. Then nothing is left behind the list.
  go();
  await expect(link).toContainText("画像 1 枚", { timeout: 60_000 });
  await expect(link).toHaveAccessibleDescription(/^核の検出を開始中 ?0 \/ 1 /);
  await expect.poll(() => page.locator("main").count()).toBe(1);
  expect(await runs(page, search)).toBe(1);
  // Nor does what was closed ask on: the card alone does, now and then.
  let asked = 0;
  page.on("request", request => { if (/\/runs\/[0-9a-f-]{36}/.test(request.url())) asked++; });
  await page.waitForTimeout(3500);
  expect(asked).toBe(0);
});

/** The runs of an analysis, as the service has them. */
const runs = (page: Page, search: string) => page.evaluate(async id => (await (await fetch(`/v1/workspaces/${id}/runs`)).json() as unknown[]).length, new URLSearchParams(search).get("id"));
test("two analyses behind the list both come to their detection; one without a nuclear stain is closed without", async ({ page, context }) => {
  await signIn(page, SUZUKI);
  await expect(start(page)).toBeVisible();
  let go!: () => void;
  const free = new Promise<void>(done => { go = done; });
  await context.route(/\/incoming\//, async route => { await free; await route.continue(); });
  const addresses: string[] = [];
  // The third one has one colour each of two images that stayed apart: nothing says which of the two colours shows nuclei.
  for (const images of [IMAGES, SECOND_FIELD, IMAGES.map(({ bytes }, index) => ({ name: ["A01_c1.tif", "B02_c2.tif"][index], bytes }))]) {
    await drop(page, images);
    await expect(page).toHaveURL(/\?id=[\w-]+$/);
    addresses.push(new URL(page.url()).search);
    await page.goBack();
    await expect(start(page)).toBeVisible();
  }
  const link = (address: string) => page.locator(`a[href="/workspace/${address}"]`);
  for (const address of addresses) await expect(link(address)).toHaveAccessibleDescription(/^ファイルを取り込み中 ?0 \/ 2 /);
  expect(await page.locator("main").count()).toBe(4);
  go();
  for (const address of addresses.slice(0, 2)) await expect(link(address)).toHaveAccessibleDescription(/^核の検出を開始中 ?0 \/ 1 /, { timeout: 60_000 });
  await expect(link(addresses[2])).toHaveAccessibleDescription(/^核の検出：未実行 画像 \d 枚/, { timeout: 60_000 });
  await expect.poll(() => page.locator("main").count()).toBe(1);
  expect(await Promise.all(addresses.map(address => runs(page, address)))).toEqual([1, 1, 0]);
  // Opened, it asks for what it needs.
  await link(addresses[2]).click();
  await expect(page.getByText("核の色を選択").first()).toBeVisible();
});

test("what one person searched is not there for the next one in the same tab", async ({ page }) => {
  await signIn(page, SUZUKI);
  const search = page.getByRole("searchbox");
  await answers(page);
  await search.fill("EdU");
  await expect(page.getByRole("status")).toHaveText(/件$/);
  expect(await page.evaluate(() => JSON.stringify(history.state))).not.toContain("EdU");
  await page.reload();
  await expect(search).toHaveValue("EdU");
  await signOut(page);
  await signIn(page, SATO);
  await expect(start(page)).toBeVisible();
  for (let back = 0; back < 3; back++) {
    await page.goBack();
    await page.waitForTimeout(700);
    expect(await search.count() ? await search.inputValue() : "").toBe("");
    expect(await keptNames(page)).not.toContain("EdU");
  }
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
  await expect(start(page)).toBeVisible();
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
  await answers(page);
  cut = true; go();
  await expect(start(page)).toBeVisible();
  await drop(page);
  await expect(page.getByText("サーバーに接続できません。")).toBeVisible();
  const again = page.getByRole("button", { name: "再接続" });
  await again.click();
  await expect(again).not.toHaveAttribute("aria-disabled");
  await expect(page.getByText("サーバーに接続できません。")).toBeVisible();
  cut = false;
  await again.click();
  await expect(added(page)).toBeVisible();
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
