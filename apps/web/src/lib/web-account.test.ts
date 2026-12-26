// @vitest-environment jsdom
/** What the sign-in of the Web service asks of the entry, what it says to each failure, and where it leads. */
import {afterEach, beforeAll, describe, expect, it, vi} from "vitest";

type Library = typeof import("./web-account");
let library: Library;
beforeAll(async () => {
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "cloud");
  library = await import("./web-account");
  vi.unstubAllEnvs();
});
afterEach(() => {vi.unstubAllGlobals(); vi.restoreAllMocks(); window.sessionStorage.clear();});

const EMAIL = "yamada@example.ac.jp";
/** Answers the next requests in turn, and keeps what was asked. */
function answers(...given: Array<Response | Error>) {
  const asked = vi.fn(async (path: string, init: RequestInit): Promise<Response> => {
    void path; void init;
    const next = given.shift()!;
    if (next instanceof Error) throw next;
    return next;
  });
  vi.stubGlobal("fetch", asked);
  return asked;
}
const refusal = (status: number, detail: string, extra: object = {}) => Response.json({detail, ...extra}, {status});
const failure = (promise: Promise<unknown>) => promise.then(() => {throw new Error("no failure");}, (error: unknown) => error);

describe("a request of the sign-in", () => {
  it("goes to this address, and says that a page of it asks where it changes something", async () => {
    const {webAccount} = library, person = {state: "allowed", email: EMAIL, role: "owner", lab: {id: "1", name: "山田研究室"}, environment: "staging"};
    const sent = {state: "code_sent", email: EMAIL, retry_after_seconds: 60}, asked = answers(...[person, sent, sent, person].map(body => Response.json(body)), new Response(null, {status: 204}));
    expect(await webAccount.me()).toEqual(person);
    expect([await webAccount.code(EMAIL), await webAccount.apply(EMAIL, "山田研究室"), await webAccount.verify(EMAIL, "012345"), await webAccount.logout()]).toEqual([sent, sent, person, undefined]);
    const bodies = [["code", {email: EMAIL}], ["code", {email: EMAIL, lab: "山田研究室"}], ["verify", {email: EMAIL, code: "012345"}], ["logout", {}]] as const;
    expect(asked.mock.calls).toEqual([["/v1/auth/web/me", {cache: "no-store"}], ...bodies.map(([name, body]) => [`/v1/auth/web/${name}`,
      {cache: "no-store", method: "POST", headers: {"Content-Type": "application/json", "X-Cytellect-Request": "1"}, body: JSON.stringify(body)}])]);
  });
  it("without an answer of the service reads as no connection, whatever came in its place", async () => {
    const {webAccount, signInMessage} = library;
    // The last three: the page of a network that asks for its own sign-in first, and of a server in between.
    for (const given of [new TypeError("Failed to fetch"), new Response("<html>", {status: 200}), Response.json({}), new Response("<html>", {status: 502}), Response.json(null, {status: 500})]) {
      answers(given);
      expect(signInMessage(await failure(webAccount.me()))).toBe("サーバーに接続できません。通信の状態を確認してください。");
    }
  });
  it("for a number that was sent less than a minute ago goes on with that one", async () => {
    const {webAccount} = library, limited = (seconds: number) => refusal(429, "account_rate_limited", {retry_after_seconds: seconds});
    answers(limited(42));
    expect(await webAccount.code(EMAIL)).toEqual({state: "code_sent", email: EMAIL, retry_after_seconds: 42});
    // Longer is a limit; and who applies has been sent no number.
    answers(limited(61), limited(42));
    for (const refused of [await failure(webAccount.code(EMAIL)), await failure(webAccount.apply(EMAIL, "山田研究室"))]) expect(refused).toMatchObject({code: "account_rate_limited", status: 429});
  });
});

describe("the text for a failure", () => {
  it("is that of the plan for every code, and never the code itself", async () => {
    const {signInMessage, webAccount} = library;
    const said = async (status: number, detail: string, extra?: object) => {answers(refusal(status, detail, extra)); return signInMessage(await failure(webAccount.verify(EMAIL, "123456")));};
    const limit = (wait: string) => `続けて試した回数が上限に達しました。約 ${wait}に、もう一度試してください。`;
    const rows: Array<[number, string, string, object?]> = [
      [422, "account_email_invalid", "メールアドレスを確認してください。例：name@example.ac.jp"],
      [422, "account_lab_invalid", "研究室の名前を確認してください。80 文字までです。"],
      [429, "account_rate_limited", limit("90 秒後"), {retry_after_seconds: 90}],
      [429, "account_rate_limited", limit("35 分後"), {retry_after_seconds: 2061}],
      [429, "account_rate_limited", limit("24 時間後"), {retry_after_seconds: 86400}],
      [400, "account_code_invalid", "番号が違います。あと 4 回試せます。", {attempts_left: 4}],
      [400, "account_code_expired", "番号の期限が切れました。もう一度送ってください。"],
      [400, "account_code_attempts_exhausted", "まちがいが続いたため、この番号は使えません。もう一度送ってください。"],
      [502, "account_mail_failed", "メールを送れませんでした。少し待ってから、もう一度試してください。"],
      [503, "account_cloud_unavailable", "ログインを一時的に受け付けていません。少し待ってから、もう一度試してください。"],
      // The entry's own answers, in the words of the other screens.
      [503, "busy_try_again", "混み合っています。少し待ってから、もう一度試してください。"],
      [403, "origin_or_csrf_invalid", "依頼を確認できませんでした。画面を再読み込みしてください。"],
      [500, "a_code_of_a_later_version", "処理できませんでした。もう一度試してください。"],
    ];
    for (const [status, code, text, extra] of rows) expect([code, await said(status, code, extra)]).toEqual([code, text]);
  });
  it("tells a number that only a new one can replace from one that can be typed again", () => {
    const {SignInError, numberIsVoid} = library, codes = ["account_code_expired", "account_code_attempts_exhausted", "account_code_invalid", "account_rate_limited", "api_unreachable"];
    expect(codes.filter(code => numberIsVoid(new SignInError(code, 400)))).toEqual(codes.slice(0, 2));
  });
});

describe("what was typed", () => {
  it("is read as it was meant, with a Japanese keyboard and from a pasted mail too", () => {
    const {readEmail, readNumber} = library;
    for (const typed of [EMAIL, " Yamada@Example.AC.jp\n", "ｙａｍａｄａ＠ｅｘａｍｐｌｅ．ａｃ．ｊｐ", "　yamada@example.ac.jp　"]) expect(readEmail(typed)).toBe(EMAIL);
    const numbers = {"": "", "12": "12", "a1b2": "12", "１２３": "123", "012345": "012345", "０１２３４５": "012345", "123 456": "123456", "1234567": "123456",
      "ログイン番号: 615053\n\nこの番号は 10 分間有効です。": "615053", "12月26日 9:41 ログイン番号: 615053": "615053"};
    for (const [typed, number] of Object.entries(numbers)) expect([typed, readNumber(typed)]).toEqual([typed, number]);
  });
});

describe("where a sign-in leads", () => {
  it("is a path of this address; anything else is the start", () => {
    const {nextPath, withReturn} = library;
    for (const path of ["/", "/workspace/?id=abc&step=figure", "/account/", "/workspace/#a"]) {
      expect(nextPath(path)).toBe(path);
      expect(nextPath(new URL(withReturn("/login/", path), "https://app.example.org").searchParams.get("next"))).toBe(path);
    }
    for (const other of [null, "", "//example.org", "/\\example.org", "https://example.org/", "https:example.org", "javascript:alert(1)", "workspace/", "\\example.org",
      // A browser leaves these signs out of an address, and would read the second row as `//example.org`.
      " /workspace/", "/\t/example.org", "/\n/example.org", "/\r\\example.org", "/workspace/ x", "/　x", "/login", "/login/", "/login/?next=/login/"]) expect([other, nextPath(other)]).toEqual([other, "/"]);
  });
});

describe("the address that waits for its number", () => {
  it("is remembered in this tab for ten minutes after the number was sent", () => {
    const {recallSent, rememberSent} = library, now = Date.UTC(2027, 0, 5, 12), sent = {email: EMAIL, again: now + 60_000}, MINUTE = 60_000;
    expect(recallSent(now)).toBeNull();
    rememberSent(sent);
    expect([recallSent(now), recallSent(now + 10 * MINUTE - 1), recallSent(now + 10 * MINUTE)]).toEqual([sent, sent, null]);
    rememberSent(null);
    expect([recallSent(now), window.sessionStorage.length]).toEqual([null, 0]);
    for (const other of ["", "x", "null", "[]", "{}", '{"email":1,"again":9e15}', '{"email":"a@example.org"}']) {
      window.sessionStorage.setItem("cytellect.sign-in.v1", other);
      expect([other, recallSent(now)]).toEqual([other, null]);
    }
  });
  it("is not needed where the browser keeps nothing", () => {
    const {recallSent, rememberSent} = library, blocked = () => {throw new DOMException("blocked", "SecurityError");};
    for (const name of ["getItem", "setItem", "removeItem"] as const) vi.spyOn(Storage.prototype, name).mockImplementation(blocked);
    rememberSent({email: EMAIL, again: Date.now()}); rememberSent(null);
    expect(recallSent()).toBeNull();
  });
});
