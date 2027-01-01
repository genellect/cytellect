/** 「見本の画像で試す」 (docs/drafts/cloud-migration/units-images.md, W14-4): public images for whoever has none at hand. */
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { storageOf } from "./imports";
import { expectAccessible, signIn, YAMADA } from "./screens";

const { sets } = JSON.parse(readFileSync("public/samples/try/sets.json", "utf8")) as { sets: Array<{ id: string; folder: string; page: string; licence: string; files: Array<{ file: string }> }> };
/** The laboratory is left as it was found: other tests begin with an empty one. */
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const states = await page.evaluate(async () => {
    const all = await (await fetch("/v1/workspaces")).json() as Array<{ id: string; title: string }>;
    return Promise.all(all.filter(({ title }) => title.startsWith("見本：")).map(async ({ id }) => (await fetch(`/v1/workspaces/${id}`, { method: "DELETE", headers: { "X-Cytellect-Request": "1" } })).status));
  });
  expect(states.every(state => state === 200), `${states}`).toBe(true);
});
const link = (page: Page) => page.getByRole("button", { name: "見本の画像で試す" });
/** The first screen, whatever analyses the other tests have left in the laboratory. */
async function first(page: Page) {
  await page.route(/\/v1\/workspaces$/, route => route.request().method() === "GET" ? route.fulfill({ json: [] }) : route.continue());
  await signIn(page, YAMADA);
  await expect(link(page)).toBeVisible();
}

test("the first screen has one line for it, without a picture; the list opens, goes and is read by the keyboard", async ({ page }) => {
  const fetched: string[] = [];
  page.on("request", request => { if (request.url().includes("/samples/")) fetched.push(request.url()); });
  await first(page);
  await expect(page.getByRole("main").getByRole("img")).toHaveCount(0);
  await expect(page.getByRole("menu")).toHaveCount(0);
  await link(page).focus();
  await page.keyboard.press("Enter");
  const items = page.getByRole("menu", { name: "見本の画像" }).getByRole("menuitem");
  await expect(items).toHaveCount(3);
  await expect(items.first()).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.press("ArrowUp");
  await expect(items.last()).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(items).toHaveCount(0);
  await expect(link(page)).toBeFocused();
  // Nothing of it is fetched before a set is chosen.
  expect(fetched).toEqual([]);
});

for (const [at, set] of sets.entries()) test(`${set.folder}: two presses bring the images in, with their groups and runs, the name and whose they are`, async ({ page }) => {
  await first(page);
  const sent = page.waitForRequest(request => request.method() === "POST" && /\/imports$/.test(request.url()));
  await link(page).click();
  await page.getByRole("menuitem").nth(at).click();
  expect((await sent).postDataJSON().files.map(({ path }: { path: string }) => path).sort()).toEqual(set.files.map(({ file }) => `${set.folder}/${file}`).sort());
  const list = page.getByRole("complementary", { name: "視野一覧" });
  await expect(list.getByRole("img")).toHaveCount(6, { timeout: 60_000 });
  await expect(page).toHaveTitle(`${set.folder} | Cytellect`);
  await expect(list.getByText(/^見本の画像：.+/)).toBeVisible();
  await expect(list.getByRole("link", { name: set.licence })).toBeVisible();
  await expect(list.locator(`a[href="${set.page}"]`)).toBeVisible();
  await expect(page.getByText("群と実験回：ファイル名")).toBeVisible();
  await page.getByRole("navigation").getByRole("button", { name: "実験" }).click();
  // The names of the files say the groups, and the runs where there are some.
  for (const words of new Set(set.files.flatMap(({ file }) => file.replace(".ome.tif", "").split(/[_/]/)).filter(word => !/^\d$/.test(word)))) await expect(page.getByRole("main").getByText(words).or(page.getByRole("main").locator(`input[value="${words}"]`)).first()).toBeVisible();
});

test("a ZIP that is missing or damaged says what to do, and the next try goes on", async ({ page }) => {
  await first(page);
  const zip = /\/samples\/try\/.+\.zip$/, take = async () => { await link(page).click(); await page.getByRole("menuitem").first().click(); };
  await page.route(zip, route => route.fulfill({ status: 404 }));
  await take();
  await expect(page.getByRole("alert").filter({ hasText: "見本の画像を取得できません。もう一度押してください。" })).toBeVisible();
  await expect(link(page)).toBeFocused();
  await page.unroute(zip);
  await page.route(zip, route => route.fulfill({ body: readFileSync(`public/samples/try/${sets[0].id}.zip`).subarray(0, 100_000) }));
  await take();
  await expect(page.getByRole("alert").filter({ hasText: "見本の画像が壊れています。ページを再読み込みして、もう一度押してください。" })).toBeVisible();
  await page.unroute(zip);
  await take();
  await expect(page.getByRole("complementary", { name: "視野一覧" })).toBeVisible();
});

test("images that were cut off on their way are fetched again with one press, and only what is missing is sent", async ({ page, context }) => {
  const storage = storageOf(context), set = sets[1];
  await first(page);
  let on = 0;
  await storage.meanwhile(route => ++on <= 3 ? route.continue() : route.abort("connectionreset"));
  await link(page).click();
  await page.getByRole("menuitem").nth(1).click();
  await expect.poll(() => storage.puts.length, { timeout: 60_000 }).toBe(3);
  await expect.poll(() => on).toBeGreaterThan(3);
  await expect(page).toHaveURL(/\?id=/);
  await page.reload();
  const again = page.getByRole("button", { name: "見本の画像をもう一度取る" });
  await expect(again).toBeVisible({ timeout: 60_000 });
  // Nobody has these files: none are asked for.
  await expect(page.getByText("見本の画像をもう一度取ると、続きから始まる。")).toBeVisible();
  await storage.free();
  await page.route(/\/samples\/try\/.+\.zip$/, route => route.fulfill({ status: 404 }), { times: 1 });
  await again.click();
  await expect(page.getByRole("alert").filter({ hasText: "見本の画像を取得できません。" })).toBeVisible();
  await again.click();
  await expect(page.getByRole("complementary", { name: "視野一覧" }).getByRole("img")).toHaveCount(6, { timeout: 60_000 });
  expect([...storage.puts].sort()).toEqual(set.files.map(({ file }) => `${set.folder}/${file}`).sort());
  await expect(again).toHaveCount(0);
});
