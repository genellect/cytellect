/** What the tests of the entry screens share: people, images, the way in, and what holds for every screen. */
import { readFileSync } from "node:fs";
import { expect, type Page } from "@playwright/test";
import axe from "axe-core";

/** Two people of one laboratory, one of another, and one who has a Google account and no laboratory. */
export const YAMADA = "yamada@example.ac.jp", SATO = "sato@example.ac.jp", SUZUKI = "suzuki@example.ac.jp", TANAKA = "tanaka@example.ac.jp";
/** One field of BBBC013 in two stains, as a folder. */
export const read = (name: string) => ({ name, bytes: readFileSync(`../../fixtures/public/bbbc013/${name}`).toString("base64") });
export const IMAGES = ["A01-dapi.tif", "A01-gfp.tif"].map(read), TWO_FIELDS = [...IMAGES, ...["A12-dapi.tif", "A12-gfp.tif"].map(read)], SECOND_FIELD = TWO_FIELDS.slice(2);

export const button = (page: Page) => page.getByRole("link", { name: "Google でログイン" });
/** Chooses an account on the page that stands in for Google. */
export async function choose(page: Page, who: string) {
  await page.bringToFront();
  await page.getByRole("link", { name: who }).click();
}
/** From the sign-in through Google as `who`. */
export async function enter(page: Page, who: string) {
  // The browser draws only the tab in front, and nothing is pressed in one that is not drawn.
  await page.bringToFront();
  await button(page).click();
  await choose(page, who);
}
export async function signIn(page: Page, who: string, path = "/") {
  await page.goto(`/login/?next=${encodeURIComponent(path)}`);
  await enter(page, who);
  await expect(page).not.toHaveURL(/\/login\//);
}
export async function signOut(page: Page) {
  await page.bringToFront();
  await page.goto("/account/");
  await page.getByRole("button", { name: "ログアウト" }).click();
  await expect(page).toHaveURL(/\/login\/$/);
}
/** The home is there: with analyses the button in the bar, without any the first of the two in the middle. */
export const start = (page: Page) => page.getByRole("button", { name: /^(新しい解析|フォルダーを選ぶ)$/ }).first();
/** The frame stands before its scripts have come: from here on it answers. */
export const answers = (page: Page) => page.waitForFunction(() => Object.keys(document.querySelector("header") ?? {}).some(key => key.startsWith("__react")));
export const drop = (page: Page, given = IMAGES) => answers(page).then(() => page.evaluate(images => {
  const files = images.map(({ name, bytes }) => new File([Uint8Array.from(atob(bytes), char => char.charCodeAt(0))], name));
  const entry = { isDirectory: true, isFile: false, createReader: () => { const rest = [files.map(file => ({ isDirectory: false, isFile: true, fullPath: `/EdU_inhibitor/${file.name}`, file: (done: (file: File) => void) => done(file) })), []]; return { readEntries: (done: (entries: unknown[]) => void) => done(rest.shift()!) }; } };
  const event = new DragEvent("drop", { bubbles: true, cancelable: true });
  Object.defineProperty(event, "dataTransfer", { value: { types: ["Files"], files: [], items: [{ kind: "file", getAsFile: () => null, webkitGetAsEntry: () => entry }] } });
  // On the bar: the whole page takes files.
  [...document.querySelectorAll("header")].find(bar => bar.checkVisibility())!.dispatchEvent(event);
  // What the page does not take, the browser opens in its place.
  return event.defaultPrevented;
}, given));
/** Answers to `path` wait until the function that this returns is called. */
export async function hold(page: Page, path: string | RegExp) {
  let go!: () => void;
  const free = new Promise<void>(done => { go = done; });
  await page.route(path, async route => { await free; await route.continue().catch(() => undefined); });
  return go;
}
/** WCAG 2.2 AA as far as a program can tell; and at each width nothing moves sideways and all is large enough to press: 44 px, and 40 in the
 * bar where there is a pointer. */
export async function expectAccessible(page: Page) {
  const size = page.viewportSize()!;
  for (const [width, height] of [[1920, 1080], [1440, 900], [1100, 800], [720, 450], [390, 844], [320, 568]]) { // 720 × 450: 1440 × 900 at a zoom of 200 %.
    await page.setViewportSize({ width, height });
    // Given from outside: the policy of the screens lets no other script in.
    await page.evaluate(axe.source);
    const found = await page.evaluate(async least => {
      const { violations } = await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] });
      const low = [...document.querySelectorAll<HTMLElement>("a, button, summary, input:not([hidden])")].filter(element => element.checkVisibility())
        .filter(element => (element.closest("label") ?? element).getBoundingClientRect().height < least).map(element => element.textContent || element.id);
      const { scrollWidth, clientWidth } = document.documentElement;
      return { violations: violations.flatMap(({ id, nodes }) => nodes.map(node => `${id}: ${node.target}`)), low, sideways: scrollWidth - clientWidth };
    }, width > 620 ? 40 : 44);
    expect({ width, ...found }).toEqual({ width, violations: [], low: [], sideways: 0 });
  }
  await expectApart(page);
  await page.setViewportSize(size);
}
/** No control of the bar or of the page lies over another one, at the widths between the usual ones too. */
export async function expectApart(page: Page) {
  for (const width of [320, 360, 390, 480, 620, 621, 660, 720, 768, 844, 1000, 1100, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    const over = await page.evaluate(() => ["header", "main"].flatMap(part => {
      const controls = [...document.querySelectorAll<HTMLElement>(`${part} :is(a, button, summary, input:not([hidden]))`)].filter(element => element.checkVisibility() && !element.closest("[role=menu]")).map(element => ({ element, box: element.getBoundingClientRect() }));
      return controls.flatMap(({ element, box: a }, index) => controls.slice(index + 1).filter(({ element: other, box: b }) => !element.contains(other)
        && Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1).map(({ element: other }) => [element, other].map(one => one.getAttribute("aria-label") ?? one.textContent).join(" / ")));
    }));
    expect({ width, over }).toEqual({ width, over: [] });
  }
}
