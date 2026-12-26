/** The entry screens of the Web service on the real entry, relay and API (scripts/cloud_stack.py), with a stand-in for Google. */
import { readFileSync } from "node:fs";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import axe from "axe-core";

/** Two people of one laboratory, one of another, and one who has a Google account and no laboratory. */
const YAMADA = "yamada@example.ac.jp", SATO = "sato@example.ac.jp", SUZUKI = "suzuki@example.ac.jp", TANAKA = "tanaka@example.ac.jp";
/** One field of BBBC013 in two stains, as a folder. */
const IMAGES = ["A01-dapi.tif", "A01-gfp.tif"].map(name => ({ name, bytes: readFileSync(`../../fixtures/public/bbbc013/${name}`).toString("base64") }));

/** From now on, whoever goes to Google in this browser comes back as `who`. */
async function googleIs(context: BrowserContext, who: string) {
  await context.unroute("**/v1/auth/web/google/start**");
  await context.route("**/v1/auth/web/google/start**", route => {
    const asked = new URL(route.request().url()), next = asked.searchParams.get("next")!;
    return route.fulfill({ status: 302, headers: { location: `http://localhost:${Number(asked.port) + 2}/?${new URLSearchParams({ as: who, next })}` } });
  });
}
const button = (page: Page) => page.getByRole("link", { name: "Google でログイン" });
async function signIn(page: Page, who: string, path = "/") {
  await googleIs(page.context(), who);
  await page.goto(`/login/?next=${encodeURIComponent(path)}`);
  await button(page).click();
  await expect(page).not.toHaveURL(/\/login\//);
}
async function signOut(page: Page) {
  await page.goto("/account/");
  await page.getByRole("button", { name: "ログアウト" }).click();
  await expect(page).toHaveURL(/\/login\/$/);
}
const START = "画像をここに入れる";
/** The two images in the list of the analysis screen, not yet added. */
const chosen = (page: Page) => page.getByText("受け取り：2");
/** Drops the folder EdU_inhibitor with the images on the start, and waits for the analysis screen to have them. */
async function dropFolder(page: Page) {
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
  await drop(page);
  await expect(chosen(page)).toBeVisible();
}
const drop = (page: Page) => page.evaluate(images => {
  const files = images.map(({ name, bytes }) => new File([Uint8Array.from(atob(bytes), char => char.charCodeAt(0))], name));
  const entry = { isDirectory: true, isFile: false, createReader: () => { const rest = [files.map(file => ({ isDirectory: false, isFile: true, fullPath: `/EdU_inhibitor/${file.name}`, file: (done: (file: File) => void) => done(file) })), []]; return { readEntries: (done: (entries: unknown[]) => void) => done(rest.shift()!) }; } };
  const event = new DragEvent("drop", { bubbles: true, cancelable: true });
  Object.defineProperty(event, "dataTransfer", { value: { types: ["Files"], files: [], items: [{ kind: "file", getAsFile: () => null, webkitGetAsEntry: () => entry }] } });
  // Beside the frame: the whole page takes files.
  document.querySelector("header")!.dispatchEvent(event);
}, IMAGES);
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
  await googleIs(context, YAMADA);
  await page.keyboard.press("Tab");
  await expect(button(page)).toBeFocused();
  await page.keyboard.press("Enter");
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
  await googleIs(context, TANAKA);
  await page.goto("/login/?next=%2Faccount%2F");
  await button(page).click();
  await expect(page.getByRole("heading", { name: "ログインできません" })).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: TANAKA })).toHaveText(`${TANAKA}このアカウントは登録されていません。`);
  await expect(page).toHaveURL(/\/login\/\?next=%2Faccount%2F$/);
  await expect(page.getByRole("link", { name: "お問い合わせ" })).toBeVisible();
  expect(await context.cookies()).toEqual([]);
  await expectAccessible(page);
  // With another account it goes on to where they were going.
  await googleIs(context, SUZUKI);
  await button(page).click();
  await expect(page).toHaveURL(/\/account\/$/);
  await expect(page.getByText("鈴木研究室")).toBeVisible();
});

test("the first start takes a folder anywhere on the page; from then on the analyses are cards", async ({ page }) => {
  await signIn(page, SUZUKI);
  await expect(page.getByRole("heading", { name: START })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "できあがりの例を開く" }).click();
  await expect(page.getByRole("dialog", { name: "画像 1 枚あたりの核の数" })).toBeVisible();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "できあがりの例を開く" })).toBeFocused();

  await dropFolder(page);
  await expect(page).toHaveURL(/\/workspace\/$/);
  await page.getByRole("button", { name: "追加", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace\/\?id=[\w-]+$/);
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

test("a sign-out empties every open tab, and the names of chosen images are gone", async ({ page, context }) => {
  await signIn(page, YAMADA, "/workspace/");
  const other = await context.newPage();
  await other.goto("/workspace/");
  await dropFolder(other);
  await expect.poll(() => keptNames(other)).toContain("A01-dapi.tif");
  await signOut(page);
  await expect(other).toHaveURL(/\/login\/$/);
  await expect(chosen(other)).toHaveCount(0);
  expect(await keptNames(other)).not.toContain("A01");
});

test("a tab of the person before neither shows nor sends anything once somebody else is signed in", async ({ page, context }) => {
  // This tab hears nothing of the others, as one that the browser has put to sleep.
  const asleep = await context.newPage();
  await asleep.addInitScript(() => { delete (window as { BroadcastChannel?: unknown }).BroadcastChannel; });
  await signIn(page, YAMADA, "/workspace/");
  await asleep.goto("/workspace/");
  await dropFolder(asleep);
  await signOut(page);
  await signIn(page, SUZUKI);
  const analyses = async () => (await (await context.request.get("/v1/workspaces")).json() as unknown[]).length;
  const before = await analyses();
  const answer = asleep.waitForResponse(response => /\/v1\/(?!auth)/.test(response.url()));
  await asleep.getByRole("button", { name: "追加", exact: true }).click();
  expect((await answer).status()).toBe(409);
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

test("a session that ends during the work leaves it on the screen, with one button that leads back in", async ({ page, context }) => {
  await signIn(page, SATO, "/workspace/");
  await dropFolder(page);
  await context.clearCookies();
  await page.getByRole("button", { name: "追加", exact: true }).click();
  await expect(page.getByText("ログインの期限が切れました。").first()).toBeVisible();
  await page.getByRole("link", { name: "ログイン", exact: true }).click();
  await expect(page).toHaveURL(/\/login\/\?next=%2Fworkspace%2F$/);
});
