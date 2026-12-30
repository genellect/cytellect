/** The list of the analyses with answers put in for the service: every time of the year, everything that can be under way, and a laboratory
 * of years. The figures stand in for those of the product. */
import { expect, test, type Page } from "@playwright/test";
import { drop, expectAccessible, signIn, start, SUZUKI, YAMADA } from "./screens";

interface Given { title: string; used: number; groups?: string[]; images?: number; figure?: number; step?: string; /** Of the figure. */ status?: number }
const FIGURE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 165"><rect width="300" height="165" fill="#ccc"/></svg>';
const at = (text: string) => new Date(`${text}+09:00`).getTime() / 1000;
test.use({ timezoneId: "Asia/Tokyo" });

/** The answers of the service about these analyses; what is changed in `given` afterwards is answered from then on. */
async function answer(page: Page, given: Given[]) {
  const asked: string[] = [];
  await page.route("**/v1/workspaces", route => route.request().method() === "GET"
    ? route.fulfill({ json: given.map(({ title, used }, id) => ({ id: `w${id}`, title, created: 1, updated: used, deleted: false })) }) : route.continue());
  await page.route(/\/v1\/workspaces\/w\d+\//, route => {
    const [, id, what] = /\/w(\d+)\/(.+)$/.exec(route.request().url())!, { groups = [], images = 3, figure, step } = given[Number(id)];
    asked.push(what);
    const places = Array.from({ length: images }, (_, image) => image);
    return route.fulfill({ json: what === "region-fields" ? places.map(() => ({}))
      : what === "jobs" ? [...(figure ? [{ id: `j${id}`, kind: "statistics", state: "succeeded", created: figure }] : []), ...(step ? [{ id: "a", kind: "analysis", state: "running", created: 1 }] : [])]
        : what === "analysis-spec" ? { spec: groups.length ? { statistics: { conditions: groups, field_metadata: Object.fromEntries(places.map(image => [image, { condition: groups[image % groups.length], experimental_unit: "1" }])) } } : null }
          : !step ? null : { state: "running", steps: places.map(image => ({ field_id: String(image), target: step, state: image ? "queued" : "succeeded" })) } });
  });
  await page.route("**/v1/jobs/j*/files/figure.svg", route => {
    const { status = 200 } = given[Number(/\/j(\d+)\//.exec(route.request().url())![1])];
    asked.push("figure.svg");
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
  const before = asked.length;
  await search.fill("analysis 45");
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await search.fill("");
  await page.evaluate(place => scrollTo(0, place), place);
  await expect(card(page, "analysis 45").locator("img")).toBeVisible();
  await page.evaluate(async () => { for (let y = scrollY; y > 0; y -= 700) { scrollTo(0, y); await new Promise(requestAnimationFrame); } });
  await page.waitForTimeout(400);
  expect(asked.length - before).toBeLessThan(4 * 25);
});

test("the bar and the progress stay visible in forced colours, and a gone analysis is asked for once", async ({ page }) => {
  await signIn(page, YAMADA, "/account/");
  await page.emulateMedia({ forcedColors: "active" });
  await answer(page, [{ title: "running", used: 1e9, step: "nuclei" }, { title: "gone", used: 1 }]);
  let times = 0;
  await page.route("**/v1/workspaces/w1/*", route => { times++; return route.fulfill({ status: 404, json: { detail: "workspace_not_found" } }); });
  await page.goto("/");
  await expect(page.getByText("1 / 3")).toBeVisible();
  expect(await page.getByRole("searchbox").evaluate(field => getComputedStyle(field).borderTopColor)).not.toMatch(/^rgba\(.+, 0\)$|transparent/);
  expect(await card(page, "running").locator("span > i").evaluate(bar => getComputedStyle(bar).backgroundImage)).toMatch(/gradient/);
  await page.waitForTimeout(5000);
  expect(times).toBe(3);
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
  // Three requests and the figure for each of the cards that are near.
  expect(asked.length).toBeLessThan(100);
  // Nothing moves when the figures come.
  const last = card(page, "analysis 199"), before = await last.evaluate(link => link.getBoundingClientRect().top + scrollY);
  await last.scrollIntoViewIfNeeded();
  await expect(last.locator("img")).toBeVisible();
  expect(await last.evaluate(link => link.getBoundingClientRect().top + scrollY)).toBe(before);
});

test("without images a drop is answered on the page, which stays", async ({ page }) => {
  await signIn(page, SUZUKI);
  await expect(start(page)).toBeVisible();
  expect(await drop(page, [])).toBe(true);
  await expect(page.getByRole("alert").filter({ hasText: /./ })).toBeVisible();
  await expect(start(page)).toBeVisible();
});
