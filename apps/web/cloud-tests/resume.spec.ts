/** Sending that was cut off goes on with the files that are chosen again (docs/drafts/cloud-migration/units-web.md, W14-3; OS-02). */
import { createHash } from "node:crypto";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, statSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { storageOf, type Storage } from "./imports";
import { start } from "./screens";

/** Three public fields of BBBC013 in two stains, six times each: 18 fields. A byte behind the end of a TIFF makes it another file with the same
 * image, and leaves all files of one size. */
const HOME = mkdtempSync(join(tmpdir(), "cytellect-resume-")), DAY = join(HOME, "2026-12-01 EdU");
/** Whole seconds, which every copy keeps. */
const WHEN = 1796083200;
mkdirSync(DAY);
const NAMES = [1, 2, 3, 4, 5, 6].flatMap(set => ["A01", "A06", "A12"].flatMap(well => ["dapi", "gfp"].map(stain => {
  const name = `set${set}_${well}-${stain}.tif`;
  writeFileSync(join(DAY, name), Buffer.concat([readFileSync(`../../fixtures/public/bbbc013/${well}-${stain}.tif`), Buffer.from([set])]));
  utimesSync(join(DAY, name), WHEN, WHEN);
  return name;
})));
test.afterAll(() => rmSync(HOME, { recursive: true, force: true }));
const hashOf = (path: string) => createHash("sha256").update(readFileSync(path)).digest("hex"), hashes = NAMES.map(name => hashOf(join(DAY, name)));

let storage: Storage;
test.beforeEach(async ({ context, page }) => {
  storage = storageOf(context);
  await page.goto("/login/?next=%2Fworkspace%2F");
  await page.getByRole("link", { name: "Google でログイン" }).click();
  await page.getByRole("link", { name: "suzuki@example.ac.jp" }).click();
  await expect(start(page).or(page.getByRole("heading", { name: "画像を追加" }))).toBeVisible();
});
const images = (page: Page) => page.getByRole("complementary", { name: "視野一覧" }).getByRole("img");
const chooseFolder = (page: Page, folder: string) => page.locator("input[type=file][webkitdirectory]").first().setInputFiles(folder);
const chooseFiles = (page: Page, files: string[]) => page.locator("input[type=file]:not([webkitdirectory]):not([accept*=csv])").first().setInputFiles(files);
const goOn = (page: Page) => page.getByText("同じファイルをもう一度選ぶと、続きから始まる。");
const missing = (page: Page) => page.waitForResponse(answer => /\/imports\/[^/]+\/files$/.test(answer.url()) && answer.request().method() === "GET", { timeout: 60_000 });
/** The line is cut after `count` files, and the page is opened anew. Answers what the storage has. */
async function cutOff(page: Page, count: number): Promise<string[]> {
  let on = 0;
  await storage.meanwhile(route => ++on <= count ? route.continue() : route.abort("connectionreset"));
  await chooseFolder(page, DAY);
  await expect.poll(() => storage.puts.length, { timeout: 60_000 }).toBe(count);
  await expect.poll(() => on).toBeGreaterThan(count);
  const looked = missing(page);
  await page.reload(); await looked;
  await storage.free();
  await expect(goOn(page)).toBeVisible();
  return [...storage.puts];
}
const sorted = (all: string[]) => [...all].sort();

test("18 fields that were cut off after the 20th file go on when the folder is chosen again: nothing is sent twice, and all arrives as it is", async ({ page }) => {
  const before = await cutOff(page, 20);
  await chooseFolder(page, DAY);
  await expect(images(page)).toHaveCount(18, { timeout: 120_000 });
  expect(storage.puts.slice(0, 20)).toEqual(before);
  expect(sorted(storage.puts.map(path => basename(path)))).toEqual(sorted(NAMES)); expect(sorted(storage.hashes)).toEqual(sorted(hashes));
  await expect(goOn(page)).toHaveCount(0);
});

test("the files are known by what they hold: a copy of the folder goes on, though it and one file are called something else", async ({ page }) => {
  const before = await cutOff(page, 20), copy = join(HOME, "backup");
  cpSync(DAY, copy, { recursive: true }); // copied just now: no time of change is that of before
  expect(statSync(join(copy, NAMES[0])).mtimeMs).not.toBe(statSync(join(DAY, NAMES[0])).mtimeMs);
  renameSync(join(copy, basename(before[0])), join(copy, "first.tif"));
  await chooseFolder(page, copy);
  await expect(images(page)).toHaveCount(18, { timeout: 120_000 });
  expect(sorted(storage.puts.map(path => basename(path)))).toEqual(sorted(NAMES)); expect(sorted(storage.hashes)).toEqual(sorted(hashes));
});

test("a file with one other byte is another one, though its name, its size and its time are the same", async ({ page }) => {
  const before = await cutOff(page, 20), changed = join(HOME, "changed", basename(DAY)), name = basename(before[0]);
  cpSync(DAY, changed, { recursive: true, preserveTimestamps: true });
  const content = readFileSync(join(changed, name)); content[content.length - 1] = 99;
  writeFileSync(join(changed, name), content); utimesSync(join(changed, name), WHEN, WHEN);
  expect(statSync(join(changed, name)).mtimeMs).toBe(statSync(join(DAY, name)).mtimeMs);
  await chooseFolder(page, changed);
  await expect(images(page)).toHaveCount(19, { timeout: 120_000 });
  // It is an image of its own, and that of before stays as it was sent.
  expect(sorted(storage.hashes)).toEqual(sorted([...hashes, hashOf(join(changed, name))]));
});

test("when all files had arrived before the page was closed, they are read without a question", async ({ page, context }) => {
  await context.route(/\/imports\/[^/]+\/start$/, route => route.abort("connectionreset"));
  const files = NAMES.slice(0, 6).map(name => join(DAY, name)), asked = page.waitForRequest(/\/imports\/[^/]+\/start$/);
  await chooseFiles(page, files); await asked;
  expect(storage.puts).toHaveLength(6);
  await context.unroute(/\/imports\/[^/]+\/start$/); await page.reload();
  await expect(images(page)).toHaveCount(3, { timeout: 60_000 });
  expect(storage.puts).toHaveLength(6); await expect(goOn(page)).toHaveCount(0);
});

test("a second tab sends nothing while the first one does, and goes on once that is closed", async ({ page, context }: { page: Page; context: BrowserContext }) => {
  let on = 0, free = () => {};
  const held = new Promise<void>(done => { free = done; });
  await storage.meanwhile(async route => { if (++on <= 4) return route.continue(); await held; await route.abort().catch(() => undefined); });
  await chooseFiles(page, NAMES.slice(0, 12).map(name => join(DAY, name)));
  await expect.poll(() => storage.puts.length, { timeout: 60_000 }).toBe(4);
  await expect.poll(() => on).toBe(8);
  const other = await context.newPage();
  await other.goto(page.url());
  await expect(other.getByText(/ほかの画面で取り込み中：\d+ \/ 12/).first()).toBeVisible();
  expect(on).toBe(8);
  await page.close(); free(); await storage.free();
  await expect(goOn(other)).toBeVisible({ timeout: 60_000 });
  // (What the first one was sending when it was closed may have come.)
  const before = [...storage.puts];
  await chooseFiles(other, NAMES.slice(0, 12).map(name => join(DAY, name)));
  await expect(images(other)).toHaveCount(6, { timeout: 60_000 });
  expect(storage.puts.slice(0, before.length)).toEqual(before); expect(new Set(storage.puts).size).toBe(storage.puts.length); await expect(goOn(other)).toHaveCount(0);
});

test("files that belong to nothing that is missing are images of their own, and the missing ones are still asked for", async ({ page }) => {
  // The two files of the first field come.
  await storage.meanwhile(route => /\/[01]\?/.test(route.request().url()) ? route.continue() : route.abort("connectionreset"));
  await chooseFiles(page, NAMES.slice(0, 6).map(name => join(DAY, name)));
  await expect.poll(() => storage.puts.length, { timeout: 60_000 }).toBe(2);
  const looked = missing(page);
  await page.reload(); await looked; await storage.free();
  await expect(goOn(page)).toBeVisible();
  await chooseFiles(page, NAMES.slice(6, 8).map(name => join(DAY, name)));
  // The two that had come are a field, too.
  await expect(images(page)).toHaveCount(2, { timeout: 60_000 });
  expect(storage.puts).toHaveLength(4); await expect(page.getByRole("button", { name: "取込 4件" })).toBeVisible();
  await chooseFiles(page, NAMES.slice(0, 6).map(name => join(DAY, name)));
  await expect(images(page)).toHaveCount(4, { timeout: 60_000 });
  expect(storage.puts).toHaveLength(8); await expect(page.getByRole("button", { name: /^取込 \d+件/ })).toHaveCount(0);
});
