// @vitest-environment jsdom
import {afterEach, beforeAll, expect, it, vi} from "vitest";

let library: typeof import("./web-account");
beforeAll(async () => {
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "cloud");
  library = await import("./web-account");
});
afterEach(() => vi.unstubAllGlobals());

const answering = (status: number, body: unknown) => vi.stubGlobal("fetch", vi.fn(async () => new Response(typeof body === "string" ? body : JSON.stringify(body), {status})));
const failure = async () => library.webAccount.me().then(() => null, error => [error.code, error.status]);

it("takes only an answer of the service for one", async () => {
  answering(401, {detail: "session_required"});
  expect(await failure()).toEqual(["session_required", 401]);
  for (const page of ["<html>Wi-Fi のログイン</html>", "{}", "null"]) {
    answering(200, page);
    expect([page, (await failure())?.[0]]).toEqual([page, "api_unreachable"]);
  }
  vi.stubGlobal("fetch", vi.fn(async () => {throw new TypeError("offline");}));
  expect(await failure()).toEqual(["api_unreachable", 0]);
});

it("does not wait for an answer without end", async () => {
  const get = vi.fn((_: string, init: RequestInit) => new Promise((_, refuse) => init.signal!.addEventListener("abort", () => refuse(init.signal!.reason))));
  vi.stubGlobal("fetch", get);
  const timeout = vi.spyOn(AbortSignal, "timeout").mockImplementation(() => AbortSignal.abort());
  void failure();
  expect(timeout).toHaveBeenCalledWith(15_000);
  timeout.mockRestore();
});

it("reads how the sign-in came back, and shows only what can be an address of a mailbox", () => {
  const {readReturn} = library;
  expect(readReturn("#unknown=tanaka%40example.ac.jp")).toEqual({unknown: "tanaka@example.ac.jp"});
  for (const other of ["", "電話 03-0000-0000 へ連絡してください", "a@b<script>", `${"a".repeat(65)}@example.org`]) {
    expect([other, readReturn(`#unknown=${encodeURIComponent(other)}`)]).toEqual([other, {unknown: ""}]);
  }
  expect(readReturn("#failed=sign_in_failed")).toEqual({failed: "sign_in_failed"});
  // Whoever gives up at Google knows it.
  for (const none of ["", "#", "#top", "#failed=sign_in_cancelled"]) expect([none, readReturn(none)]).toEqual([none, null]);
});

it("has a text for each failure, and one for all that it does not know", () => {
  const {signInMessage, SignInError} = library, OTHER = "ログインできませんでした。もう一度試してください。";
  const texts = ["account_rate_limited", "account_cloud_unavailable", "cookies_blocked", "busy_try_again", "api_unreachable"].map(signInMessage);
  expect(new Set(texts).size).toBe(texts.length);
  expect(texts).not.toContain(OTHER);
  for (const code of ["x", "constructor", "toString", "__proto__", "sign_in_failed"]) expect([code, signInMessage(code)]).toEqual([code, OTHER]);
  expect(signInMessage(new SignInError("busy_try_again", 503))).toBe(signInMessage("busy_try_again"));
});

it("leads to the screens that ask for it alone", () => {
  const {nextPath, signInAddress} = library;
  for (const path of ["/", "/workspace/", "/workspace/?id=abc", "/account/?next=%2F", "/login/?done"]) expect(nextPath(path)).toBe(path);
  for (const other of [null, "", "workspace", "//example.org", "//example.org/workspace/", "/\\example.org/workspace/", "https://example.org/workspace/", "javascript:alert(1)", "http://[", "/workspace/more", "/v1/auth/web/logout", "/\t/example.org/workspace/", "/\n/example.org/workspace/", "/a b", "/login/", "/login/?next=/login/", "/login/?done&next=/", "https://example.org/login/?done"]) {
    expect([other, nextPath(other)]).toEqual([other, "/"]);
  }
  expect(signInAddress("/workspace/?id=a&b")).toBe("/v1/auth/web/google/start?next=%2Fworkspace%2F%3Fid%3Da%26b");
});
