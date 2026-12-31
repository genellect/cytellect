/** The list of the analyses with answers put in for the service: every time of the year, everything that can be under way, and a laboratory
 * of years. The figures stand in for those of the product. */
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answers, drop, expectAccessible, signIn, signOut, start, SUZUKI, YAMADA } from "./screens";

interface Given { title: string; used: number; groups?: string[]; images?: number; figure?: number; step?: string; /** Of the figure. */ status?: number }
const FIGURE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 165"><rect width="300" height="165" fill="#ccc"/></svg>';
const at = (text: string) => new Date(`${text}+09:00`).getTime() / 1000;
test.use({ timezoneId: "Asia/Tokyo" });

/** The answers of the service about these analyses; what is changed in `given` afterwards is answered from then on. `cards`: which
 * were asked for, one entry for each request; `figures`: the number of figures. */
async function answer(page: Page, given: Given[]) {
  const asked = { cards: [] as string[][], figures: 0 };
  // The entry names the person of each answer.
  const { user, lab } = await (await page.request.get("/v1/auth/web/me")).json(), headers = { "X-Cytellect-Account": `${user}.${lab.id}` };
  await page.route("**/v1/workspaces", route => route.request().method() === "GET"
    ? route.fulfill({ headers, json: given.map(({ title, used }, id) => ({ id: `w${id}`, title, created: 1, updated: used, deleted: false })) }) : route.continue());
  await page.route("**/v1/workspace-cards?*", route => {
    const query = new URL(route.request().url()).searchParams, newest = Number(query.get("newest"));
    const ids = newest ? given.map(({ used }, id) => ({ used, id })).sort((a, b) => b.used - a.used).slice(0, newest).map(({ id }) => `w${id}`) : query.getAll("ids");
    asked.cards.push(ids);
    return route.fulfill({ headers, json: ids.filter(id => given[Number(id.slice(1))].title !== "gone from the service").map(id => {
      const { groups = [], images = 3, figure, step } = given[Number(id.slice(1))], places = Array.from({ length: images }, (_, image) => image);
      return { id, groups: groups.slice(0, images), runs: groups.length && 1, animals: false, images, receiving: false,
        jobs: [...(figure ? [{ id: `j${id.slice(1)}`, kind: "statistics", state: "succeeded", created: figure }] : []), ...(step ? [{ id: "a", kind: "analysis", state: "running", created: 1 }] : [])],
        run: step ? { state: "running", steps: places.map(image => ({ field_id: String(image), target: step, state: image ? "queued" : "succeeded", waiting: null })) } : null };
    }) });
  });
  await page.route("**/v1/jobs/j*/files/figure.svg", route => {
    const { status = 200 } = given[Number(/\/j(\d+)\//.exec(route.request().url())![1])];
    asked.figures++;
    return status ? route.fulfill({ status, contentType: "image/svg+xml", body: FIGURE }) : route.abort();
  });
  return asked;
}
const card = (page: Page, name: string) => page.getByRole("link", { name, exact: true });
const outline = (page: Page) => page.getByRole("region").evaluateAll(sections => sections.map(section => [section.querySelector("h2")!.textContent, ...[...section.querySelectorAll("a")].map(link => `${link.querySelector("strong")!.textContent} ${link.querySelector("small")!.lastElementChild!.textContent}`)]));

test("the last used analysis is first, under today, this week and the months, also around midnight and the new year", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  const given = [["november", "2025-11-04T12:00"], ["minute", "2026-12-31T23:59"], ["sunday", "2026-12-27T00:00"], ["saturday", "2026-12-26T23:59"], ["midnight", "2027-01-01T00:00"]].map(([title, when]) => ({ title, used: at(when) }));
  await answer(page, given);
  await page.clock.setFixedTime(new Date("2026-12-31T23:59:30+09:00"));
  given.pop();
  await page.goto("/");
  await expect(card(page, "sunday")).toBeVisible();
  expect(await outline(page)).toEqual([["今日", "minute 23:59"], ["今週", "sunday 日曜日"], ["12 月", "saturday 12 月 26 日"], ["2025 年 11 月", "november 11 月 4 日"]]);
  // Whoever comes back to it finds the day that it is now, and what others did meanwhile.
  given.push({ title: "midnight", used: at("2027-01-01T00:00") });
  await page.clock.setFixedTime(new Date("2027-01-01T00:01:00+09:00"));
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(card(page, "midnight")).toBeVisible();
  expect(await outline(page)).toEqual([["今日", "midnight 0:00"], ["今週", "minute 木曜日", "sunday 日曜日"], ["2026 年 12 月", "saturday 12 月 26 日"], ["2025 年 11 月", "november 11 月 4 日"]]);
});

test("a card shows the figure, what is under way, or the axis with its groups; a new figure has its mark, and what did not come is read again", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  const now = Date.now() / 1000, long = "非常に長い名前の解析_".repeat(9);
  const given: Given[] = [
    { title: "figure", used: now, figure: now - 60, groups: ["DMSO", "10 uM"], images: 4 }, { title: "seen", used: now - 1, figure: now - 9000 }, { title: "lost", used: now - 2, figure: now, status: 0 },
    { title: "gone", used: now - 3, figure: now, status: 404, groups: ["WT", "KO"] }, { title: "running", used: now - 4, step: "nuclei", groups: ["Mock", "Infected"] },
    { title: "many", used: now - 5, groups: Array.from({ length: 24 }, (_, dose) => `Compound ${dose} · 0.${dose} uM`), images: 24 }, { title: long, used: now - 6 }, { title: "never opened", used: now - 7, figure: now },
    { title: "both", used: now - 8, figure: now - 9000, step: "nuclei" }];
  await answer(page, given);
  // This person has looked at all but one: at most of them when they had an older figure, or none.
  await expect(page.getByText("メールアドレス")).toBeVisible();
  await page.evaluate(seen => localStorage.setItem(`cytellect.seen@${localStorage.getItem("cytellect.account")}`, seen), JSON.stringify({ w0: { id: "", created: 0 }, w1: { id: "j1", created: now - 9000 }, w3: { id: "", created: 0 } }));
  await page.goto("/");
  await expect(card(page, "figure").locator("img")).toBeVisible();
  await expect(card(page, "figure")).toHaveAccessibleDescription(/^新しい図 2 群・画像 4 枚 \d+:\d\d$/);
  await expect(page.getByRole("img", { name: "新しい図" })).toHaveCount(1);
  await expect(card(page, "seen").locator("img")).toBeVisible();
  await expect(card(page, "running")).toHaveAccessibleDescription(/^核を検出中 ?1 \/ 3 2 群/);
  await expect(card(page, "gone").locator("text")).toHaveText(["WT", "KO"]);
  await expect(card(page, "gone").locator("img")).toHaveCount(0);
  // Without a figure it says why; with one, what runs stands in the line below, which stays as high.
  await expect(card(page, "gone")).toHaveAccessibleDescription(/^図：なし 2 群/);
  await expect(card(page, "many")).toHaveAccessibleDescription(/^核の検出：未実行 24 群/);
  await expect(card(page, "both").locator("img")).toBeVisible();
  await expect(card(page, "both")).toHaveAccessibleDescription(/^核を検出中 1 \/ 3 \d+:\d\d$/);
  const line = async (name: string) => (await card(page, name).locator("small").boundingBox())!.height;
  expect(await line("both")).toBe(await line("seen"));
  // Not said to have none: its place stays empty until it comes.
  await expect(card(page, "lost").locator("svg")).toHaveCount(0);
  given[2].status = 200;
  await expect(card(page, "lost").locator("img")).toBeVisible();
  // No name lies over another, and none leaves its card.
  await card(page, "many").scrollIntoViewIfNeeded();
  const names = await card(page, "many").locator("text").evaluateAll(all => all.map(name => (name as SVGGraphicsElement).getCTM()!.e));
  expect(names.length).toBeGreaterThan(8);
  for (let i = 1; i < names.length; i++) expect(names[i] - names[i - 1]).toBeGreaterThan(14);
  const box = (await card(page, long).boundingBox())!, usual = (await card(page, "many").boundingBox())!;
  expect([box.width, box.height].map(Math.round)).toEqual([usual.width, usual.height].map(Math.round));
  await expectAccessible(page);
  // Another window that has it in sight says so to this one.
  const other = await page.context().newPage();
  await other.goto("/account/");
  await other.evaluate(figure => { const key = `cytellect.seen@${localStorage.getItem("cytellect.account")}`; localStorage.setItem(key, JSON.stringify({ ...JSON.parse(localStorage.getItem(key)!), w0: figure })); }, { id: "j0", created: now - 60 });
  await expect(page.getByRole("img", { name: "新しい図" })).toHaveCount(0);
});

test("a search and the place in the list are found again after 「戻る」 and after a reload", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  const asked = await answer(page, Array.from({ length: 60 }, (_, i) => ({ title: `analysis ${i}`, used: 1.79e9 - i * 86400, figure: 1 })));
  await page.goto("/");
  const search = page.getByRole("searchbox"), top = () => page.evaluate(() => Math.round(scrollY));
  await search.fill("analysis 5");
  await expect(page.getByRole("listitem")).toHaveCount(11);
  await card(page, "analysis 52").click();
  await expect(page).toHaveURL(/id=w52$/);
  await page.goBack();
  await expect(search).toHaveValue("analysis 5");
  await expect(page.getByRole("listitem")).toHaveCount(11);
  await search.fill("");
  await card(page, "analysis 45").scrollIntoViewIfNeeded();
  const place = await top();
  expect(place).toBeGreaterThan(1500);
  await card(page, "analysis 45").click();
  await expect(page).toHaveURL(/id=w45$/);
  await page.goBack();
  await expect(card(page, "analysis 45").locator("img")).toBeVisible();
  expect(await top()).toBe(place);
  await page.reload();
  await expect(card(page, "analysis 45").locator("img")).toBeVisible();
  expect(await top()).toBe(place);
  // Another search begins at the top.
  await search.fill("analysis");
  expect(await top()).toBe(0);
  await search.fill("");
  await page.evaluate(place => scrollTo(0, place), place);
  await expect(card(page, "analysis 45").locator("img")).toBeVisible();
  await page.waitForTimeout(400);
  // What was read is not read again for a search, and cards that only pass by are not read at all.
  const before = asked.cards.flat().length;
  await search.fill("analysis 45");
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await search.fill("");
  await page.evaluate(place => scrollTo(0, place), place);
  await expect(card(page, "analysis 45").locator("img")).toBeVisible();
  await page.evaluate(async () => { for (let y = scrollY; y > 0; y -= 700) { scrollTo(0, y); await new Promise(requestAnimationFrame); } });
  await page.waitForTimeout(400);
  expect(asked.cards.flat().length - before).toBeLessThan(25);
});

test("the bar and the progress stay visible in forced colours, and a gone analysis is asked for once", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  await page.emulateMedia({ forcedColors: "active" });
  const asked = await answer(page, [{ title: "running", used: 1e9, step: "nuclei" }, { title: "gone from the service", used: 1 }]);
  await page.goto("/");
  await expect(page.getByText("1 / 3")).toBeVisible();
  expect(await page.getByRole("searchbox").evaluate(field => getComputedStyle(field).borderTopColor)).not.toMatch(/^rgba\(.+, 0\)$|transparent/);
  expect(await card(page, "running").locator("span > i").evaluate(bar => getComputedStyle(bar).backgroundImage)).toMatch(/gradient/);
  await page.waitForTimeout(5000);
  // With those that were asked for before the list was there, and then by itself.
  expect(asked.cards).toEqual([["w0", "w1"], ["w1"]]);
});

test("the search looks at names, says how many it finds, and says when there is none", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  await answer(page, ["阻害剤_EdU", "FigureS1_HCO", "cFos"].map((title, i) => ({ title, used: 1e9 - i })));
  await page.goto("/");
  const search = page.getByRole("searchbox", { name: "解析を検索" });
  await search.fill("ｅｄｕ");
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await expect(card(page, "阻害剤_EdU")).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("1 件");
  await search.fill("Western");
  await expect(page.getByRole("status")).toHaveText("一致する解析：なし");
  await expect(page.getByRole("listitem")).toHaveCount(0);
  await expectAccessible(page);
  await search.fill("");
  await expect(page.getByRole("listitem")).toHaveCount(3);
});

test("the menu of a new analysis works with the keyboard, and gives the focus back", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  await answer(page, [{ title: "one", used: 1e9 }]);
  await page.goto("/");
  const button = page.getByRole("button", { name: "新しい解析" }), item = (name: string) => page.getByRole("menuitem", { name });
  await answers(page);
  await button.press("Enter");
  await expect(button).toHaveAttribute("aria-expanded", "true");
  await expect(item("フォルダーを選ぶ")).toBeFocused();
  await expectAccessible(page);
  for (const [key, name] of [["ArrowDown", "画像を選ぶ"], ["ArrowDown", "フォルダーを選ぶ"], ["ArrowUp", "画像を選ぶ"], ["Home", "フォルダーを選ぶ"], ["End", "画像を選ぶ"]]) {
    await page.keyboard.press(key);
    await expect(item(name)).toBeFocused();
  }
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(button).toBeFocused();
  // Closed by Tab, which goes on, and by a press beside it.
  await page.keyboard.press("ArrowDown");
  await expect(item("フォルダーを選ぶ")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await button.click();
  await page.getByRole("heading", { level: 2 }).click();
  await expect(page.getByRole("menu")).toHaveCount(0);
  // It opens what the browser has to choose with.
  await button.click();
  const chooser = page.waitForEvent("filechooser");
  await item("フォルダーを選ぶ").press("Enter");
  expect((await chooser).isMultiple()).toBe(true);
  await expect(button).toBeFocused();
  // Asked for inside another analysis, it is open already.
  await page.goto("/workspace/?new");
  await expect(item("フォルダーを選ぶ")).toBeFocused();
  await expect(page).toHaveURL(/\/workspace\/$/);
});

test("a laboratory of years has its names at once and asks for no card that is not near", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  const asked = await answer(page, Array.from({ length: 200 }, (_, i) => ({ title: `analysis ${i}`, used: 1.79e9 - i * 86400, figure: 1, groups: ["a", "b"] })));
  await page.goto("/");
  await expect(card(page, "analysis 0").locator("img")).toBeVisible();
  await expect(page.getByRole("listitem")).toHaveCount(200);
  // One request with the list, at most one more for the others that are near, and their figures.
  expect(asked.cards.length).toBeLessThan(3);
  expect(asked.figures).toBeLessThan(25);
  // Nothing moves when the figures come.
  const last = card(page, "analysis 199"), before = await last.evaluate(link => link.getBoundingClientRect().top + scrollY);
  await last.scrollIntoViewIfNeeded();
  await expect(last.locator("img")).toBeVisible();
  expect(await last.evaluate(link => link.getBoundingClientRect().top + scrollY)).toBe(before);
});

test("the frame stands and can be used before the service has answered, says so only after some seconds, and nothing moves when the analyses come", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  await answer(page, Array.from({ length: 9 }, (_, i) => ({ title: `analysis ${i}`, used: 1.79e9 - i, figure: 1 })));
  await expect(page.getByText("山田研究室")).toBeVisible();
  // All that the first screen shows is asked for at once: none of it waits for another.
  const waiting: string[] = [], goes: (() => void)[] = [];
  for (const path of ["**/v1/auth/web/me", "**/v1/workspaces", "**/v1/workspace-cards?*"]) {
    const free = new Promise<void>(done => { goes.push(done); });
    await page.route(path, async route => { waiting.push(new URL(route.request().url()).pathname); await free; await route.fallback(); });
  }
  const places = () => page.locator("main :is(h2, li strong, li small)").evaluateAll(all => all.slice(0, 10).map(one => { const { top, left, height } = one.getBoundingClientRect(); return [one.tagName, top, left, height]; }));
  await page.goto("/", { waitUntil: "commit" });
  await expect.poll(() => [...waiting].sort()).toEqual(["/v1/auth/web/me", "/v1/workspace-cards", "/v1/workspaces"]);
  await expect(page.locator("main li")).toHaveCount(6);
  await answers(page);
  const status = page.getByRole("status");
  await expect(status).toHaveText("読み込み中…");
  expect((await status.boundingBox())!.width).toBeLessThan(2);
  const button = page.getByRole("button", { name: "新しい解析" }), item = page.getByRole("menuitem", { name: "フォルダーを選ぶ" });
  await button.click();
  await expect(item).toBeFocused();
  await expect(status).toHaveText("サービスに接続中…");
  await expectAccessible(page);
  const before = await places();
  goes.splice(1).forEach(go => go());
  // Nothing of a laboratory shows before it is known who is there.
  await page.waitForTimeout(300);
  await expect(page.getByText("analysis 0")).toHaveCount(0);
  goes.splice(0).forEach(go => go());
  await expect(card(page, "analysis 0").locator("img")).toBeVisible();
  expect(await places()).toEqual(before);
  // The menu that was opened meanwhile stays open.
  await expect(item).toBeFocused();
});

test("without images a drop is answered on the page, which stays", async ({ page }) => {
  await signIn(page, SUZUKI);
  await expect(start(page)).toBeVisible();
  expect(await drop(page, [])).toBe(true);
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toBeVisible();
  await expect(start(page)).toBeVisible();
});

test("without a session the sign-in opens before any script of the list, and a second opening fetches no file again", async ({ page, context }) => {
  // What came over the network, and not from the browser's own store.
  const network = await context.newCDPSession(page), kept = new Set<string>(), asked: string[] = [];
  await network.send("Network.enable");
  network.on("Network.requestServedFromCache", ({ requestId }) => { kept.add(requestId); });
  const note = (id: string, url: string, status: number) => { if (!kept.has(id) && url.startsWith("http")) asked.push(`${status} ${new URL(url).pathname}${new URL(url).search}`); };
  network.on("Network.requestWillBeSent", ({ requestId, redirectResponse }) => { if (redirectResponse) note(requestId, redirectResponse.url, redirectResponse.status); });
  network.on("Network.responseReceived", ({ requestId, response }) => { if (!response.fromDiskCache) note(requestId, response.url, response.status); });
  await page.goto("/workspace/?id=a");
  await expect(page).toHaveURL(/\/login\/\?next=%2Fworkspace%2F%3Fid%3Da$/);
  await page.waitForLoadState("networkidle");
  expect(asked.slice(0, 2)).toEqual(["302 /workspace/?id=a", "200 /login/?next=%2Fworkspace%2F%3Fid%3Da"]);
  await signIn(page, SUZUKI);
  await answers(page);
  await page.waitForLoadState("networkidle");
  asked.length = 0;
  await page.goto("/");
  await answers(page);
  await page.waitForLoadState("networkidle");
  expect(asked.filter(one => /_next\/static|\/fonts\//.test(one))).toEqual([]);
  expect(asked).toContain("200 /v1/workspaces");
});

test("a list that came before it was known who is there is never shown to somebody else, also when theirs does not come", async ({ page, context }) => {
  await page.goto("/login/");
  await signIn(page, YAMADA, "/account/");
  await expect(page.getByText("山田研究室")).toBeVisible();
  // The list of the service itself, with an analysis of this laboratory in it.
  await page.evaluate(() => fetch("/v1/workspaces", { method: "POST", headers: { "Content-Type": "application/json", "X-Cytellect-Request": "1" }, body: JSON.stringify({ title: "of Yamada" }) }));
  const other = await context.newPage(), shown = () => other.evaluate(() => document.body.innerText.includes("of Yamada"));
  await other.addInitScript(() => { delete (window as { BroadcastChannel?: unknown }).BroadcastChannel; });
  await other.route("**/v1/auth/web/me", route => route.abort());
  const list = other.waitForResponse("**/v1/workspaces");
  await other.goto("/");
  expect((await list).status()).toBe(200);
  await expect(other.getByText("サーバーに接続できません。")).toBeVisible();
  expect(await shown()).toBe(false);
  // Somebody else signs in beside it, without a sign-out.
  await page.bringToFront();
  await page.goto("/v1/auth/web/google/start?next=%2Faccount%2F");
  await page.getByRole("link", { name: SUZUKI }).click();
  await expect(page.getByText("鈴木研究室")).toBeVisible();
  await other.bringToFront();
  await other.unroute("**/v1/auth/web/me");
  await other.route("**/v1/workspaces", route => route.fulfill({ status: 503, json: { detail: "busy_try_again" } }));
  await other.getByRole("button", { name: "再接続" }).click();
  await expect(other.getByRole("link", { name: `アカウント ${SUZUKI}` })).toBeVisible();
  await expect(other.getByRole("button", { name: "再接続" })).toBeVisible();
  expect(await shown()).toBe(false);
  await other.unroute("**/v1/workspaces");
  await other.getByRole("button", { name: "再接続" }).click();
  await expect(start(other)).toBeVisible();
  await expect(other.getByRole("button", { name: "再接続" })).toHaveCount(0);
  expect(await shown()).toBe(false);
  // The same after 「戻る」 has brought back a page that the browser had put away.
  await other.route("**/v1/auth/web/me", route => route.abort());
  const again = other.waitForResponse("**/v1/workspaces");
  await other.evaluate(() => { for (const name of ["pagehide", "pageshow"]) window.dispatchEvent(new PageTransitionEvent(name, { persisted: true })); });
  await again;
  await page.bringToFront();
  await signOut(page);
  await signIn(page, YAMADA, "/account/");
  await other.bringToFront();
  await other.unroute("**/v1/auth/web/me");
  await other.getByRole("button", { name: "再接続" }).click();
  await expect(card(other, "of Yamada").first()).toBeVisible();
});

test("what was typed before the scripts came stays, with the focus", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  await answer(page, ["EdU", "cFos"].map((title, i) => ({ title, used: 1e9 - i })));
  let go!: () => void;
  const free = new Promise<void>(done => { go = done; });
  await page.route("**/_next/static/chunks/*.js", async route => { await free; await route.continue(); });
  // Fetched anew: what the browser has kept it would not ask for.
  const network = await page.context().newCDPSession(page);
  await network.send("Network.setCacheDisabled", { cacheDisabled: true });
  await page.goto("/", { waitUntil: "commit" });
  const search = page.getByRole("searchbox");
  await search.pressSequentially("ed");
  go();
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await expect(card(page, "EdU")).toBeVisible();
  await expect(search).toBeFocused();
  await page.keyboard.type("u");
  await expect(search).toHaveValue("edu");
});

/** Opens the list, whose answers wait until `go`. */
async function held(page: Page, given: Given[]) {
  await signIn(page, YAMADA, "/account/");
  await expect(page.getByText("山田研究室")).toBeVisible();
  await answer(page, given);
  let go!: () => void;
  const free = new Promise<void>(done => { go = done; });
  await page.route("**/v1/workspaces", async route => { await free; await route.fallback(); });
  await page.goto("/", { waitUntil: "commit" });
  await answers(page);
  return go;
}
const many = (length: number): Given[] => Array.from({ length }, (_, i) => ({ title: `analysis ${i}`, used: 1.79e9 - i }));

for (const way of ["フォルダーを選ぶ", "画像を選ぶ"]) {
  test(`images that are chosen while the empty list comes are taken: ${way}`, async ({ page }) => {
    const go = await held(page, []);
    await page.getByRole("button", { name: "新しい解析" }).click();
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.getByRole("menuitem", { name: way }).click()]);
    go();
    await expect(page.getByRole("heading", { name: "新しい解析" })).toBeVisible();
    await chooser.setFiles(way === "画像を選ぶ" ? [{ name: "a.tif", mimeType: "image/tiff", buffer: Buffer.from("II*\0") }] : path.join(__dirname, "../src/lib/workspace"));
    // Whether an image is among them is said there.
    await expect(page).toHaveURL(/\/workspace\/\?id=/);
  });
}

test("in a laboratory without an analysis an open menu stays, the bar has no empty line after it, and whoever was in it goes on at the first choice", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const go = await held(page, []), height = () => page.locator("header").evaluate(bar => bar.getBoundingClientRect().height), before = await height();
  await page.getByRole("button", { name: "新しい解析" }).click();
  const item = page.getByRole("menuitem", { name: "フォルダーを選ぶ" });
  await expect(item).toBeFocused();
  go();
  await expect(page.getByRole("heading", { name: "新しい解析" })).toBeVisible();
  await expect(item).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(page.getByRole("main").getByRole("button", { name: "フォルダーを選ぶ" })).toBeFocused();
  await expect(page.getByRole("searchbox")).toHaveCount(0);
  expect([before, await height()]).toEqual([113, 57]);
});

test("the page stays where it was moved to while the list comes, and says after a long wait how many there are", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 500 });
  const go = await held(page, many(200)), status = page.getByRole("status");
  await expect(status).toHaveText("サービスに接続中…");
  const line = (await status.boundingBox())!, bar = (await page.locator("header").boundingBox())!;
  expect(line.y).toBeGreaterThan(bar.y + bar.height);
  await page.evaluate(() => window.scrollTo(0, 700));
  go();
  await expect(status).toHaveText("200 件");
  await expect(page.getByRole("listitem")).toHaveCount(200);
  expect(await page.evaluate(() => window.scrollY)).toBe(700);
});

test("「再接続」 stays with the focus while it is asked again, also when that fails, and the list has it afterwards", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  await expect(page.getByText("山田研究室")).toBeVisible();
  await answer(page, many(1));
  let asked = 0, busy = true, free = Promise.resolve();
  await page.route("**/v1/workspaces", async route => {
    asked++;
    await free;
    await (busy ? route.fulfill({ status: 503, json: { detail: "busy_try_again" } }) : route.fallback());
  });
  await page.goto("/");
  const again = page.getByRole("button", { name: "再接続" });
  await again.focus();
  // A failure that was there at once has been asked for once more.
  expect(asked).toBe(2);
  for (const fails of [true, false]) {
    let go = () => {};
    const before = asked;
    free = new Promise<void>(done => { go = done; });
    await page.keyboard.press("Enter");
    await expect.poll(() => asked).toBe(before + 1);
    await expect(again).toHaveAttribute("aria-disabled", "true");
    await expect(again).toBeFocused();
    await page.keyboard.press("Enter");
    expect(asked).toBe(before + 1);
    busy = fails;
    go();
    if (fails) await expect(again).not.toHaveAttribute("aria-disabled");
  }
  await expect(card(page, "analysis 0")).toBeVisible();
  // The next key goes to the first analysis, not to one further down.
  await expect(page.getByRole("main")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(card(page, "analysis 0")).toBeFocused();
});
