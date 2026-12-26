/** The sign-in and the account of the Web service on the real screens, entry, relay and API (scripts/cloud_stack.py). */
import { expect, test, type Page } from "@playwright/test";
import axe from "axe-core";

const YAMADA = "yamada@example.ac.jp";

/** What the relay has mailed to `email`, oldest first. The stack keeps it two ports above the screens. */
async function mailsTo(page: Page, email: string): Promise<string[]> {
  const mails = await (await page.request.get(`http://127.0.0.1:${Number(new URL(page.url()).port) + 2}/`)).json() as Array<{ to: string[]; text: string }>;
  return mails.filter(mail => mail.to[0] === email).map(mail => mail.text);
}
/** Answers one route of the sign-in with what the stack gives only after a wait, or once the owner has decided. */
const answerWith = (page: Page, name: "code" | "verify", status: number, body: object) =>
  page.route(`**/v1/auth/web/${name}`, route => route.fulfill({ status, json: body }));

/** WCAG 2.2 AA as far as a program can tell; and on a width of 320 px all is large enough to press and nothing moves sideways. */
async function expectAccessible(page: Page) {
  const size = page.viewportSize()!;
  for (const width of [size.width, 320]) {
    await page.setViewportSize({ width, height: size.height });
    // Given from outside: the policy of the screens lets no other script in.
    await page.evaluate(axe.source);
    const found = await page.evaluate(async () => {
      const { violations } = await (window as unknown as { axe: typeof axe }).axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] });
      const low = [...document.querySelectorAll<HTMLElement>("a, button, summary, input")].filter(element => element.checkVisibility())
        .filter(element => (element.closest("label") ?? element).getBoundingClientRect().height < 44).map(element => element.textContent || element.id);
      const { scrollWidth, clientWidth } = document.documentElement;
      return { violations: violations.flatMap(({ id, nodes }) => nodes.map(node => `${id}: ${node.target}`)), low, sideways: scrollWidth - clientWidth };
    });
    expect({ width, ...found }).toEqual({ width, violations: [], low: [], sideways: 0 });
  }
  await page.setViewportSize(size);
}

test("a researcher signs in with the number of the mail, by keyboard alone, and signs out", async ({ page, context }) => {
  const refused: string[] = [];
  page.on("console", message => { if (/Content Security Policy/.test(message.text())) refused.push(message.text()); });
  await page.goto("/workspace/?id=abc");
  await expect(page).toHaveURL(/\/login\/\?next=%2Fworkspace%2F%3Fid%3Dabc$/);
  await expect(page.getByLabel("メールアドレス")).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.type(YAMADA);
  await page.keyboard.press("Enter");

  const field = page.getByLabel("6 桁の番号");
  await expect(field).toBeFocused();
  await expectAccessible(page);
  const number = /番号: (\d{6})/.exec((await mailsTo(page, YAMADA)).at(-1)!)![1];
  await page.keyboard.type(number === "123456" ? "654321" : "123456");
  await expect(field).toHaveAccessibleDescription(/番号が違います。 ?あと \d 回試せます。/);
  await expect(field).toHaveAttribute("aria-invalid", "true");
  await expect(field).toHaveValue("");
  await expect(field).toBeFocused();
  await expectAccessible(page);
  // A phone may load the page anew on the way back from the mail.
  await page.reload();
  await expect(field).toBeFocused();
  await page.keyboard.type(number);
  await expect(page).toHaveURL(/\/workspace\/\?id=abc$/);

  await page.getByRole("link", { name: "アカウント" }).press("Enter");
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

test("someone new applies with the name of a laboratory, and the owner hears of it", async ({ page }) => {
  const newcomer = `newcomer-${Date.now()}@example.ac.jp`;
  await page.goto("/login/");
  await page.getByLabel("メールアドレス").fill(newcomer);
  await page.getByRole("button", { name: "次へ" }).click();
  await expect(page.getByText(`${newcomer} は、はじめての利用です。`)).toBeVisible();
  await expect(page.getByLabel("研究室の名前")).toBeFocused();
  await expectAccessible(page);
  await page.getByLabel("研究室の名前").fill("田中研究室");
  await page.getByRole("button", { name: "申請" }).click();
  await expect(page.getByRole("heading", { name: "申請を受け付けました" })).toBeFocused();
  await expectAccessible(page);
  const [mail] = (await mailsTo(page, "owner@example.ac.jp")).filter(text => text.includes(newcomer));
  expect(mail).toContain("田中研究室");
});

test("the number is read from a Japanese keyboard, and from the pasted line of the mail", async ({ page, context }) => {
  const sent: string[] = [];
  await answerWith(page, "code", 200, { state: "code_sent", email: YAMADA, retry_after_seconds: 60 });
  await page.route("**/v1/auth/web/verify", route => {
    sent.push(route.request().postDataJSON().code);
    return route.fulfill({ status: 400, json: { detail: "account_code_invalid", attempts_left: 4 } });
  });
  await page.goto("/login/");
  await page.getByLabel("メールアドレス").fill("ｙａｍａｄａ＠ｅｘａｍｐｌｅ．ａｃ．ｊｐ");
  await page.keyboard.press("Enter");
  const field = page.getByLabel("6 桁の番号"), keyboard = await context.newCDPSession(page);
  await expect(field).toBeFocused();
  const compose = (text: string) => keyboard.send("Input.imeSetComposition", { text, selectionStart: text.length, selectionEnd: text.length });
  // Text that is still being composed is left alone until its sixth digit.
  await compose("０１２３４");
  await expect(field).toHaveValue("０１２３４");
  await compose("０１２３４５");
  await expect.poll(() => sent).toEqual(["012345"]);
  await expect(field).toHaveValue("");
  await page.keyboard.insertText("ログイン番号: 615053");
  await expect.poll(() => sent).toEqual(["012345", "615053"]);
});

test("a fault leads on with one button: no connection, then a number that is used up", async ({ page }) => {
  await page.clock.install();
  await answerWith(page, "code", 200, { state: "code_sent", email: YAMADA, retry_after_seconds: 60 });
  await page.route("**/v1/auth/web/verify", route => route.abort());
  await page.goto("/login/");
  await page.getByLabel("メールアドレス").fill(YAMADA);
  await page.keyboard.press("Enter");
  const field = page.getByLabel("6 桁の番号");
  await expect(field).toBeFocused();
  await page.keyboard.type("123456");
  await expect(page.getByText("サーバーに接続できません。通信の状態を確認してください。")).toBeVisible();
  // The number stays, and all six digits can be seen.
  await expect(field).toHaveValue("123456");
  expect(await field.evaluate(element => element.scrollLeft)).toBe(0);

  await answerWith(page, "verify", 400, { detail: "account_code_expired" });
  await page.getByRole("button", { name: "ログイン" }).click();
  await expect(page.getByText("番号の期限が切れました。もう一度送ってください。")).toBeVisible();
  await expect(field).toHaveCount(0);
  // Another number can be sent a minute after the last one.
  const again = page.getByRole("button", { name: "もう一度送る" });
  await expect(again).toBeFocused();
  await expect(again).toHaveAttribute("aria-disabled", "true");
  await expect(again).toHaveText(/（\d+ 秒後）/);
  await expectAccessible(page);
  await page.clock.fastForward(61_000);
  await expect(again).toHaveText("もう一度送る");
  await page.keyboard.press("Enter");
  await expect(page.getByText(`${YAMADA} に、新しい番号を送りました。`)).toBeVisible();
  await expect(field).toBeFocused();
});

test("an address that may not use the service leads to the contact form", async ({ page }) => {
  await answerWith(page, "code", 200, { state: "revoked" });
  await page.goto("/login/");
  await page.getByLabel("メールアドレス").fill(YAMADA);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "利用できません" })).toBeFocused();
  await expect(page.getByRole("link", { name: "お問い合わせ" })).toHaveAttribute("href", "https://yuto-matsui.com/contact/");
  await expectAccessible(page);
});
