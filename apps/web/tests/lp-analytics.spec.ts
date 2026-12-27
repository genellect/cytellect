import { expect, test, type Page } from "@playwright/test";

const origin = "https://cytellect.app";
test.beforeEach(() => test.skip(process.env.CYTELLECT_EXPECT_UNCONFIGURED !== "1", "Public build only"));
test.afterEach(async ({ page }) => { await page.waitForLoadState("networkidle"); await page.unrouteAll({ behavior: "wait" }); });

async function isolatedSite(page: Page, baseURL: string, { blocked = false, automated = false } = {}) {
  const tags: string[] = [];
  // Automated browsers are never measured; the other tests stand in for a person's browser.
  if (!automated) await page.addInitScript(() => Object.defineProperty(Navigator.prototype, "webdriver", { get: () => false }));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route(`${origin}/**`, async route => {
    const response = await route.fetch({ url: route.request().url().replace(origin, baseURL.replace(/\/$/, "")) });
    await route.fulfill({ response });
  });
  await page.route("https://www.googletagmanager.com/**", async route => {
    tags.push(route.request().url());
    if (blocked) return route.abort();
    // No events reach Google in automated CI. Retain the actual tag queue contract.
    await route.fulfill({ contentType: "text/javascript", body: `
      window.testEvents=[];
      function accept(args) { window.testEvents.push(Array.from(args)); if(args[2]?.event_callback) args[2].event_callback(); }
      window.dataLayer.forEach(accept); window.dataLayer.push=accept;
    ` });
  });
  return tags;
}
async function commands(page: Page) {
  const frame = page.frames().find(frame => frame.url() === `${origin}/lp-metrics.html`);
  return frame?.evaluate(() => (window as Window & { testEvents?: unknown[][] }).testEvents || []) || [];
}

test("LP sends only fixed page identity and allowlisted actions; exit destroys the tag", async ({page, baseURL}) => {
  const tags = await isolatedSite(page, baseURL!);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(`${origin}/?private_name=DO_NOT_SEND#private-result`);
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  expect(tags).toHaveLength(1);
  expect(tags[0]).toContain("id=G-EHKJ8B8N0Y");
  const initial = await commands(page);
  expect(JSON.stringify(initial)).not.toMatch(/DO_NOT_SEND|private-result|private_name/);
  const config = initial.find(row => row[0] === "config")?.[2] as Record<string, unknown>;
  expect(config).toMatchObject({ page_location: `${origin}/`, page_title: "Cytellect", send_page_view: false, allow_google_signals: false });
  await page.locator('[data-lp-event="download_section"]').first().click();
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"download_section_click"');
  expect((await commands(page)).filter(row => row[1] === "page_view")).toHaveLength(1);
  // Unknown messages and content never become events.
  await page.evaluate(() => document.querySelector("iframe")?.contentWindow?.postMessage({ type:"cytellect-lp-event", id:"private-file.tif", sequence:8 }, location.origin));
  expect(JSON.stringify(await commands(page))).not.toContain("private-file");
  // The public example is measured with its own fixed identity; the LP's frame is gone.
  await page.locator('[data-lp-event="example"]').first().click();
  await expect(page).toHaveURL(`${origin}/demo`);
  await expect(page.locator('iframe[src="/lp-metrics.html"]')).toHaveCount(1);
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  const demoConfig = (await commands(page)).find(row => row[0] === "config")?.[2] as Record<string, unknown>;
  expect(demoConfig).toMatchObject({ page_location: `${origin}/demo`, page_title: "Cytellect — Example analysis" });
  expect(await page.evaluate(() => "dataLayer" in window)).toBe(false);
  expect(tags).toHaveLength(2);
  expect(errors).toEqual([]);
});

test("the demo's experiment tab and guide button send fixed events without the scene ID", async ({page, baseURL}) => {
  await isolatedSite(page, baseURL!);
  await page.goto(origin + "/demo");
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  const header = page.locator("header");
  await header.getByRole("navigation", { name: "作業の切替" }).getByRole("button", { name: "実験", exact: true }).click();
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"demo_experiment"');
  await header.getByRole("button", { name: "使い方", exact: true }).click();
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"demo_guide_click"');
  // The app replaces the address with /demo?id=<workspace> once the scene opens; only the fixed page identity is measured.
  await expect(page).toHaveURL(/[?&]id=[0-9a-f-]{36}/);
  const id = new URL(page.url()).searchParams.get("id")!;
  const events = await commands(page);
  expect(events.find(row => row[1] === "demo_step_click" && (row[2] as Record<string, unknown>)?.content_id === "demo_experiment")).toBeTruthy();
  expect(JSON.stringify(events)).not.toContain(id);
});

for (const [event, selector] of [["download_click", "download"], ["store_click", "store"]]) {
  test(`${selector} click records only the fixed event`, async ({page, baseURL}) => {
    await isolatedSite(page, baseURL!);
    await page.goto(origin + "/");
    await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
    // A normal Ctrl-click preserves browser behavior and leaves the LP available for inspection.
    await page.locator(`[data-lp-event="${selector}"]`).evaluate((anchor: HTMLAnchorElement) => {
      anchor.addEventListener("click", event => event.preventDefault());
      anchor.dispatchEvent(new MouseEvent("click", { bubbles:true, ctrlKey:true }));
    });
    await expect.poll(async () => JSON.stringify(await commands(page))).toContain(JSON.stringify(event));
    const events = await commands(page);
    expect(JSON.stringify(events)).not.toContain("releases/download");
    expect(JSON.stringify(events)).not.toContain("apps.microsoft.com");
  });
}

test("a plain download click is measured and still opens the next-steps guide", async ({page, baseURL}) => {
  await isolatedSite(page, baseURL!);
  // The release file itself is replaced by a tiny attachment so the test never fetches the installer.
  await page.route("https://github.com/**", route => route.fulfill({ body: "x", headers: { "content-disposition": "attachment; filename=test.bin" } }));
  await page.goto(origin + "/");
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  await page.locator("#download").getByRole("link", { name: /Windows版をダウンロード/ }).click();
  await expect(page.getByRole("dialog", { name: "ダウンロードを始めました" })).toBeVisible();
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"download_click"');
  await expect(page).toHaveURL(`${origin}/`);
});

test("the lab cloud, questions and the install guide send fixed events; the guide is measured as its own page", async ({page, baseURL}) => {
  await isolatedSite(page, baseURL!);
  await page.goto(origin + "/");
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  // The contact form opens in a new tab; the LP stays and records the choice.
  for (const id of ["consult", "contact"]) {
    await page.locator(`#download [data-lp-event="${id}"]`).first().evaluate((anchor: HTMLAnchorElement) => {
      anchor.addEventListener("click", event => event.preventDefault());
      anchor.dispatchEvent(new MouseEvent("click", { bubbles:true }));
    });
    await expect.poll(async () => JSON.stringify(await commands(page))).toContain(`"${id}_click"`);
  }
  expect(JSON.stringify(await commands(page))).not.toContain("yuto-matsui.com/contact");
  await page.locator('#download a[data-lp-event="install_guide"]').first().click();
  await expect(page).toHaveURL(`${origin}/download`);
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  const guide = (await commands(page)).find(row => row[0] === "config")?.[2] as Record<string, unknown>;
  expect(guide).toMatchObject({ page_location: `${origin}/download`, page_title: "Cytellect — Windows installation" });
});

test("the analysis workspace and other routes, standalone frame, localhost and privacy opt-out never load Google", async ({page, baseURL}) => {
  const tags = await isolatedSite(page, baseURL!);
  for (const path of ["/workspace", "/legacy", "/product", "/lp-metrics.html"]) {
    await page.goto(origin + path);
    await page.waitForLoadState("networkidle");
    await expect(page.locator('iframe[src="/lp-metrics.html"]')).toHaveCount(0);
  }
  await page.goto(baseURL!);
  await page.waitForLoadState("networkidle");
  await expect(page.locator('iframe[src="/lp-metrics.html"]')).toHaveCount(0);
  await page.addInitScript(() => Object.defineProperty(navigator, "globalPrivacyControl", { value:true }));
  await page.goto(origin + "/");
  await expect(page.locator('[data-cytellect-public-page="/"]')).toBeVisible();
  await expect(page.locator('iframe[src="/lp-metrics.html"]')).toHaveCount(0);
  expect(tags).toEqual([]);
});

test("an automated browser never loads Google", async ({page, baseURL}) => {
  const tags = await isolatedSite(page, baseURL!, { automated: true });
  for (const path of ["/", "/demo", "/plan", "/download"]) {
    await page.goto(origin + path);
    await expect(page.locator(`[data-cytellect-public-page="${path}"]`)).toHaveCount(1);
    await page.waitForLoadState("networkidle");
    await expect(page.locator('iframe[src="/lp-metrics.html"]')).toHaveCount(0);
  }
  expect(tags).toEqual([]);
});

test("?measure=off leaves this browser out of the count until ?measure=on", async ({page, baseURL}) => {
  const tags = await isolatedSite(page, baseURL!);
  const notices: string[] = [];
  page.on("dialog", dialog => { notices.push(dialog.message()); void dialog.accept(); });
  await page.goto(origin + "/?measure=off");
  await expect.poll(() => notices).toEqual(["このブラウザーを計測から外しました。"]);
  for (const path of ["/", "/demo", "/download"]) {
    await page.goto(origin + path);
    await page.waitForLoadState("networkidle");
    await expect(page.locator('iframe[src="/lp-metrics.html"]')).toHaveCount(0);
  }
  expect(tags).toEqual([]);
  await page.goto(origin + "/?measure=on");
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  expect(notices).toEqual(["このブラウザーを計測から外しました。", "このブラウザーを計測に戻しました。"]);
  expect(JSON.stringify(await commands(page))).not.toContain("measure=");
});

test("reading the LP to 90% is sent once; the demo sends no scroll", async ({page, baseURL}) => {
  await isolatedSite(page, baseURL!);
  const scrolls = async () => (await commands(page)).filter(row => row[1] === "scroll");
  await page.goto(origin + "/");
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  const to = (share: number) => page.evaluate(value => window.scrollTo({ top: document.documentElement.scrollHeight * value - innerHeight, behavior: "instant" }), share);
  await to(0.5);
  await page.waitForTimeout(500);
  expect(await scrolls()).toEqual([]);
  // Lazy content can lengthen the page, so keep going to the current end.
  await expect.poll(async () => { await to(1); return (await scrolls()).length; }).toBe(1);
  await to(0.2);
  await to(1);
  await page.waitForTimeout(500);
  expect(await scrolls()).toHaveLength(1);
  await page.goto(origin + "/demo");
  await expect.poll(async () => JSON.stringify(await commands(page))).toContain('"page_view"');
  await page.mouse.wheel(0, 5000);
  await page.waitForTimeout(500);
  expect(await scrolls()).toEqual([]);
});

test("blocking Google leaves navigation usable", async ({page, baseURL}) => {
  await isolatedSite(page, baseURL!, { blocked: true });
  await page.goto(origin + "/");
  await page.locator('[data-lp-event="demo_image"]').click();
  await expect(page).toHaveURL(url => url.origin === origin && url.pathname === "/demo" && url.searchParams.get("step") === "image" && /^[0-9a-f-]{36}$/.test(url.searchParams.get("id") ?? ""));
  await expect(page.getByRole("link", { name: "cytellect" }).first()).toBeVisible();
  // Leaving the LP removes its measurement frame; read whichever frame is attached once it settles.
  await expect.poll(async () => { try { return await commands(page); } catch { return null; } }).toEqual([]);
});

test("the LP and the analysis screen are separate, and /product moves to the LP", async ({page, baseURL}) => {
  const moved = await page.request.get(baseURL!.replace(/\/$/, "") + "/product", { maxRedirects: 0 });
  expect(moved.status()).toBe(308);
  expect(moved.headers().location).toBe("/");
  await isolatedSite(page, baseURL!);
  await page.goto(origin + "/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("publication-ready");
  // The LP no longer links to the analysis screen; an installation opens its own.
  await expect(page.locator('a[href="/workspace"]')).toHaveCount(0);
  await page.goto(origin + "/workspace");
  await expect(page.locator('iframe[src="/lp-metrics.html"]')).toHaveCount(0);
});


test("installed-user guidance is visible without contacting a local service", async ({page, baseURL}) => {
  await isolatedSite(page, baseURL!);
  const localRequests: string[] = [];
  page.on("request", request => { if (/^http:\/\/(127\.0\.0\.1|localhost):8765/.test(request.url())) localRequests.push(request.url()); });
  await page.goto(origin + "/");
  await page.getByRole("navigation", { name:"メインナビゲーション" }).getByRole("link", {name:"ダウンロード"}).click();
  await page.locator("#launch").scrollIntoViewIfNeeded();
  await expect(page.locator("#launch")).toBeInViewport();
  await page.locator("#launch summary").click();
  await expect(page.locator("#launch")).toContainText("「作業画面を開く」");
  await expect(page.locator("#launch")).toContainText("デスクトップの「Cytellect」から開けます。");
  expect(localRequests).toEqual([]);
});

