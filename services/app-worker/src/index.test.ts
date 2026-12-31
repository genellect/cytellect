/**
 * The entry between a browser, the relay, Google and the API. The network and the relay are stand-ins, except in the last part,
 * where the relay's own entrypoint answers from real SQLite. `entry()` is one isolate: a copy of the Worker with an empty memory.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import example from "../../../fixtures/identity-statement.json";
import type { Env as RelayEnv } from "../../proposal-worker/src/index";
import { sha256 } from "../../proposal-worker/src/http";
import { CHECK_PERSON, checkPerson, fakeGoogle, sqliteDatabase, type GoogleAccount } from "../../proposal-worker/src/test-support";
import { WebSessions } from "../../proposal-worker/src/web-entrypoint";
import { BODY_LIMIT, route, type SignIn } from "./route";

// The runtime provides this module; it does not exist in Node.
vi.mock("cloudflare:workers", () => ({ WorkerEntrypoint: class { constructor(readonly ctx: unknown, readonly env: unknown) {} } }));

type Relay = Pick<WebSessions, "googleStart" | "googleFinish" | "me" | "logout" | "end" | "identity">;
interface Sent extends Pick<RequestInit, "cache" | "redirect"> { url: string; method: string; headers: Headers; body: string | null }

const APP = "https://app.example.org", API = "https://api.example.org", GOOGLE = "https://oauth2.googleapis.com/token";
const START = Date.UTC(2027, 0, 5, 12), SECOND = 1000, MINUTE = 60 * SECOND;
/** Sessions of two people. */
const A = "a".repeat(43), B = "B-_9".repeat(10) + "xyz";
const NAME = "__Host-cytellect-session";
const written = (value: string) => `${NAME}=${value}; Max-Age=34560000; Path=/; Secure; HttpOnly; SameSite=Strict`;
const REMOVED = `${NAME}=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Strict`;
/** A sign-in under way, and the cookie that keeps it. */
const AT_GOOGLE = "https://accounts.google.com/o/oauth2/v2/auth?state=s", ATTEMPT = { state: "s".repeat(43), nonce: "n".repeat(43), verifier: "v".repeat(43) };
const attempt = (value: string, seconds = 600, state = ATTEMPT.state) => `__Host-cytellect-google-${state}=${value}; Max-Age=${seconds}; Path=/; Secure; HttpOnly; SameSite=Lax`;
const base64 = (text: string) => btoa(String.fromCharCode(...new TextEncoder().encode(text))).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
const underWay = (next = "/") => `${ATTEMPT.nonce}.${ATTEMPT.verifier}.${base64(next)}`, FORGOTTEN = attempt("", 0);
/** The hash of the session, for the way back from Google, on which the session itself does not come along. */
const HERE = "__Host-cytellect-here", LEFT = `${HERE}=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Lax`;
const here = async (value: string) => `${HERE}=${await sha256(value)}; Max-Age=34560000; Path=/; Secure; HttpOnly; SameSite=Lax`;
const BUSY = { status: 503, body: { detail: "busy_try_again" } };

const pair = await crypto.subtle.generateKey(
  { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"],
) as CryptoKeyPair;
const der = btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.exportKey("pkcs8", pair.privateKey))));
const line = (word: string) => `-----${word} PRIVATE KEY-----`;
const ACCOUNT = {
  type: "service_account", client_email: "entry@example.org", private_key_id: "key-1",
  private_key: [line("BEGIN"), ...der.match(/.{1,64}/g)!, line("END"), ""].join("\n"),
};
const bytes = (part: string) => Uint8Array.from(atob(part.replaceAll("-", "+").replaceAll("_", "/")), (char) => char.charCodeAt(0));
const claims = (part: string) => JSON.parse(new TextDecoder().decode(bytes(part))) as Record<string, unknown>;
/** Google's answer to the nth exchange, for an hour. */
const googleToken = (n: number) => `h.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600, n })).replace(/=+$/, "")}.s`;
const in5Minutes = () => Date.now() / 1000 + 300;
const tokenOf = (sent: Sent) => claims(sent.headers.get("x-serverless-authorization")!.replace(/^Bearer /, "").split(".")[1]);

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date", "setTimeout", "clearTimeout"], now: START }); });
const pass = (milliseconds: number) => vi.advanceTimersByTimeAsync(milliseconds);
const logged = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name).mockImplementation(() => undefined));
afterEach(() => {
  vi.useRealTimers(); vi.unstubAllGlobals();
  // In all the situations below the entry writes lines of this form alone: nothing of an address, a cookie or a person.
  const [log, ...others] = logged;
  for (const spy of others) expect(spy).not.toHaveBeenCalled();
  for (const [line] of log.mock.calls) {
    expect(line).toMatch(/^\{"time":"[0-9TZ:.-]+","severity":"(WARNING|ERROR)","event":"request",("request_id":"[0-9a-f-]{36}",)?"route":"[a-z-]+","method":"[A-Z]+",("code":"[a-z_]+",)?"status":\d+,"ms":\d+\}$/);
  }
  log.mockClear();
});

type Answer = Response | Promise<Response>;
interface World { api?: (sent: Sent) => Answer; google?: (n: number) => Answer; relay?: Partial<Relay>; env?: Record<string, unknown> }

async function entry({ api = () => Response.json({ ok: true }), google = (n) => Response.json({ id_token: googleToken(n) }), relay = {}, env = {} }: World = {}) {
  /** What reached the API, what Google was asked, and what the entry handed to waitUntil. */
  const sent: Sent[] = [], exchanges: RequestInit[] = [], kept: Promise<unknown>[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    if (url === GOOGLE) return google(exchanges.push(init));
    const body = init.body ? await new Response(init.body).text() : null;
    sent.push({ url, method: init.method ?? "GET", headers: new Headers(init.headers), body, cache: init.cache, redirect: init.redirect });
    return api(sent.at(-1)!);
  });
  const answers = {
    googleStart: vi.fn<Relay["googleStart"]>(relay.googleStart ?? (async () => ({ address: AT_GOOGLE, attempt: ATTEMPT }))),
    googleFinish: vi.fn<Relay["googleFinish"]>(relay.googleFinish ?? (async () => ({ session: A }))),
    me: vi.fn<Relay["me"]>(relay.me ?? (async () => ({ status: 200, body: { state: "allowed" } }))),
    logout: vi.fn<Relay["logout"]>(relay.logout ?? (async () => ({ status: 204, body: {} }))),
    end: vi.fn<Relay["end"]>(relay.end ?? (async () => undefined)),
    identity: vi.fn<Relay["identity"]>(relay.identity ?? (async (value) => ({ statement: `statement of ${value}`, expires_at: in5Minutes() }))),
  };
  vi.resetModules();
  const { default: worker } = await import("./index");
  const bindings = {
    ASSETS: { fetch: async (request: Request) => new Response(`file ${new URL(request.url).pathname}`) },
    RELAY: answers, API_ORIGIN: API, GOOGLE_SERVICE_ACCOUNT_KEY: JSON.stringify(ACCOUNT), ...env,
  };
  const ctx = { waitUntil: (work: Promise<unknown>) => { kept.push(work); } };
  /** The browser comes back from Google. In `query`, S stands for the attempt's own state. `before`: the session it had; its
   * cookie is `Strict` and stays at home, only the one with the hash comes along. */
  const back = async (query = "?state=S&code=c", value: string | null = underWay(), before?: string) => ask(`/v1/auth/web/google/callback${query.replace("state=S", `state=${ATTEMPT.state}`)}`, {
    headers: { "cf-connecting-ip": "198.51.100.7", cookie: [...(value === null ? [] : [`__Host-cytellect-google-${ATTEMPT.state}=${value}`]), ...(before ? [`${HERE}=${await sha256(before)}`] : [])].join("; ") } });
  const ask = (path: string, init: RequestInit = {}) =>
    worker.fetch(new Request(`${APP}${path}`, init), bindings as Parameters<typeof worker.fetch>[1], ctx);
  /** A request with a person's cookie, as the screens send it. */
  const as = (value: string, path: string, { headers, ...init }: { method?: string; body?: string; headers?: Record<string, string> } = {}) =>
    ask(path, { ...init, headers: { cookie: `${NAME}=${value}`, ...headers } });
  /** A request that changes something, written by a page of this address. */
  const post = (path: string, body: unknown, value?: string, headers: Record<string, string> = {}) => ask(path, {
    method: "POST", body: JSON.stringify(body),
    headers: { origin: APP, "x-cytellect-request": "1", "content-type": "application/json", ...(value ? { cookie: `${NAME}=${value}` } : {}), ...headers },
  });
  return { sent, exchanges, kept, relay: answers, ask, as, post, back };
}
async function read(response: Response) {
  const text = await response.text();
  return { status: response.status, body: text ? JSON.parse(text) as unknown : null };
}
const html = (status: number) => new Response("<html>", { status, headers: { "content-type": "text/html; charset=UTF-8" } });

describe("the token of Cloud Run", () => {
  it("is exchanged once for 41 requests at once, like the identity check, and again only shortly before it ends", async () => {
    const t = await entry();
    const answers = await Promise.all(Array.from({ length: 41 }, (_, n) => t.as(A, `/v1/workspaces/${n}`)));
    expect(answers.map((answer) => answer.status)).toEqual(Array(41).fill(200));
    expect([t.sent.length, t.exchanges.length, t.relay.identity.mock.calls]).toEqual([41, 1, [[A]]]);
    expect(vi.getTimerCount()).toBe(0);
    expect(new Set(t.sent.map((item) => item.headers.get("x-serverless-authorization")))).toEqual(new Set([`Bearer ${googleToken(1)}`]));

    // A statement lasts five minutes and is used for four.
    await pass(4 * MINUTE - 1); await t.as(A, "/v1/session");
    expect(t.relay.identity).toHaveBeenCalledTimes(1);
    await pass(1); await t.as(A, "/v1/session");
    expect(t.relay.identity).toHaveBeenCalledTimes(2);
    // The token lasts an hour and is used for 55 minutes.
    await pass(51 * MINUTE - 1); await t.as(A, "/v1/session");
    expect(t.exchanges).toHaveLength(1);
    await pass(1); await t.as(A, "/v1/session");
    expect(t.exchanges).toHaveLength(2);
    expect(tokenOf(t.sent.at(-1)!).n).toBe(2);
  });

  it("is asked for with an assertion for this API, signed with the account's key", async () => {
    const t = await entry();
    await t.as(A, "/v1/session");
    const [{ method, redirect, body }] = t.exchanges, { assertion, ...form } = Object.fromEntries(body as URLSearchParams);
    expect([method, redirect, form]).toEqual(["POST", "manual", { grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer" }]);
    const [head, payload, signature] = assertion.split(".");
    expect(claims(head)).toEqual({ alg: "RS256", typ: "JWT", kid: "key-1" });
    expect(claims(payload)).toEqual({ iss: ACCOUNT.client_email, aud: GOOGLE, target_audience: API, iat: START / 1000, exp: START / 1000 + 3600 });
    const signed = new TextEncoder().encode(`${head}.${payload}`);
    expect(await crypto.subtle.verify("RSASSA-PKCS1-v1_5", pair.publicKey, bytes(signature), signed)).toBe(true);
  });

  it("is replaced once when Cloud Run refuses it; a body is not sent twice", async () => {
    // Cloud Run no longer accepts the first token.
    const cloudRun = (sent: Sent) => tokenOf(sent).n === 1 ? html(401) : Response.json({ ok: true });
    // Three requests hold the refused token. Those that hear of it later neither ask Google again nor throw the newer token away.
    const refusals: (() => void)[] = [];
    let issue!: () => void;
    const t = await entry({
      api: (sent) => {
        const answer = cloudRun(sent);
        return answer.ok ? answer : new Promise((done) => { refusals.push(() => done(answer)); });
      },
      google: (n) => {
        const answer = Response.json({ id_token: googleToken(n) });
        return n === 1 ? answer : new Promise((done) => { issue = () => done(answer); });
      },
    });
    const [first, second, third] = [1, 2, 3].map((n) => t.as(A, `/v1/workspaces/${n}`));
    await vi.waitFor(() => expect(refusals).toHaveLength(3));
    refusals[0]();
    await vi.waitFor(() => expect(issue).toBeTypeOf("function"));
    refusals[1]();
    await pass(SECOND);
    issue();
    expect([(await first).status, (await second).status]).toEqual([200, 200]);
    refusals[2]();
    expect([(await third).status, t.sent.length, t.exchanges.length]).toEqual([200, 6, 2]);
    // Without a body, a request that changes something is sent again too: Cloud Run refused it before the API saw it.
    const empty = await entry({ api: cloudRun });
    expect((await empty.as(A, "/v1/workspaces/w", { method: "DELETE" })).status).toBe(200);
    expect(empty.sent.map((item) => item.method)).toEqual(["DELETE", "DELETE"]);

    const body = await entry({ api: cloudRun });
    expect(await read(await body.post("/v1/workspaces", { title: "a" }, A))).toEqual(BUSY);
    expect([body.sent.length, body.exchanges.length]).toEqual([1, 1]);
    expect((await body.post("/v1/workspaces", { title: "a" }, A)).status).toBe(200);
    expect(body.exchanges).toHaveLength(2);
  });

  it("refused twice, or not issued, is a busy service", async () => {
    for (const status of [401, 403]) {
      const t = await entry({ api: () => html(status) });
      expect(await read(await t.as(A, "/v1/session"))).toEqual(BUSY);
      expect([t.sent.length, t.exchanges.length]).toEqual([2, 2]);
    }
    const refusal = () => Response.json({ error: "invalid_grant" }, { status: 400 });
    for (const google of [refusal, () => Response.json({}), () => html(502), () => { throw new TypeError("network"); }]) {
      const t = await entry({ google });
      expect(await read(await t.as(A, "/v1/session"))).toEqual(BUSY);
      expect(t.sent).toEqual([]);
    }
  });

  it("is not sent to a stand-in for the API on this computer, and to no other address without https", async () => {
    for (const origin of ["http://127.0.0.1:8971", "http://localhost:8000"]) {
      const t = await entry({ env: { API_ORIGIN: origin, GOOGLE_SERVICE_ACCOUNT_KEY: undefined } });
      expect((await t.as(A, "/v1/session")).status).toBe(200);
      expect([t.sent[0].url, t.sent[0].headers.has("x-serverless-authorization"), t.exchanges.length]).toEqual([`${origin}/v1/session`, false, 0]);
    }
    const others = [
      undefined, "", "http://localhost", "http://127.0.0.1", "http://127.0.0.2:80", "http://localhost:80.example.org", "http://api.example.org",
      `${API}/`, "api.example.org",
    ];
    for (const origin of others) {
      const t = await entry({ env: { API_ORIGIN: origin } });
      expect(await read(await t.as(A, "/v1/session"))).toEqual(BUSY);
      expect([t.sent.length, t.exchanges.length]).toEqual([0, 0]);
    }
  });
});

describe("a file of the screens", () => {
  const files = (status = 200) => ({ ASSETS: { fetch: async () => new Response(status === 304 ? null : "text", { status, headers: { "cache-control": "public, max-age=0, must-revalidate", etag: "1" } }) } });

  it("is the sign-in in place of a screen, before any script has loaded, where nothing speaks of a session", async () => {
    const t = await entry(), to = async (path: string, cookie?: string) => {
      const answer = await t.ask(path, cookie ? { headers: { cookie } } : {});
      return [answer.status, answer.headers.get("location"), answer.headers.get("cache-control")];
    };
    expect(await to("/")).toEqual([302, "/login/?next=%2F", "no-store"]);
    expect(await to("/workspace/?id=a&b=1")).toEqual([302, "/login/?next=%2Fworkspace%2F%3Fid%3Da%26b%3D1", "no-store"]);
    expect(await to("/account/", "other=1")).toEqual([302, "/login/?next=%2Faccount%2F", "no-store"]);
    expect([t.sent, t.relay.me.mock.calls, t.relay.identity.mock.calls]).toEqual([[], [], []]);
    // With a session, whether or not it still lasts, and by a link of another site, on which only its hash comes along.
    for (const cookie of [`${NAME}=${A}`, `${HERE}=${await sha256(A)}`]) {
      for (const path of ["/", "/workspace/?id=a", "/account/"]) expect((await to(path, cookie))[0]).toBe(200);
    }
    for (const path of ["/login/", "/login/?next=%2F", "/icon.svg", "/version.json", "/nothing"]) expect((await to(path))[0]).toBe(200);
    await Promise.all(t.kept);
  });

  it("wakes the API for whoever opens a screen, without waiting for it, and not while the way to it is closed", async () => {
    let answer!: (value: Response) => void;
    const t = await entry({ api: () => new Promise<Response>((done) => { answer = done; }) });
    for (const path of ["/login/", "/icon.svg", "/", "/version.json"]) expect((await t.as(A, path)).status).toBe(200);
    await vi.waitFor(() => expect(t.sent.map(({ url }) => url)).toEqual([`${API}/v1/ready`]));
    answer(Response.json({ status: "ready" }));
    await Promise.all(t.kept);
    const closed = await entry({ env: { GOOGLE_SERVICE_ACCOUNT_KEY: "{}" } });
    expect([(await closed.ask("/login/")).status, closed.sent, closed.kept]).toEqual([200, [], []]);
    const broken = await entry({ google: () => html(500) });
    expect((await broken.ask("/login/")).status).toBe(200);
    await Promise.all(broken.kept);
  });

  it("stays in the browser for good where its name changes with its content, unless it is missing", async () => {
    const kept = "public, max-age=31536000, immutable", asked = "public, max-age=0, must-revalidate";
    const said = async (path: string, status = 200) => {
      const t = await entry({ env: files(status) }), answer = await t.as(A, path);
      await Promise.all(t.kept);
      return [answer.status, answer.headers.get("cache-control"), answer.headers.get("etag"), status === 304 || await answer.text() === "text"];
    };
    for (const path of ["/_next/static/chunks/1a.js", "/_next/static/media/a.1b.woff2"]) {
      expect([path, await said(path)]).toEqual([path, [200, kept, "1", true]]);
      expect([path, await said(path, 404)]).toEqual([path, [404, asked, "1", true]]);
    }
    expect((await said("/_next/static/chunks/1a.js", 304))[1]).toBe(kept);
    for (const path of ["/", "/login/", "/version.json", "/_next/static/kept.json", "/_next/static/development/_buildManifest.js", "/fonts/Inter-LICENSE.txt"]) {
      expect([path, (await said(path))[1]]).toEqual([path, asked]);
    }
  });
});

describe("a request to the API", () => {
  it("is answered with the account that it is about, whatever the API says of one", async () => {
    const t = await entry({ relay: { identity: async (value) => ({ statement: `h.${btoa(JSON.stringify({ sub: value === A ? "p" : "q", lab: "l" }))}.s`, expires_at: in5Minutes() }) },
      api: () => Response.json([], { headers: { "x-cytellect-account": "of the API" } }) });
    expect((await t.as(A, "/v1/workspaces")).headers.get("x-cytellect-account")).toBe("p.l");
    expect((await t.as(B, "/v1/workspaces")).headers.get("x-cytellect-account")).toBe("q.l");
  });

  it("carries the statement of its own session: two people on one address in turn (TN-04)", async () => {
    const shared = { headers: { "cache-control": "public, max-age=600" } };
    const t = await entry({ api: (sent) => Response.json({ who: sent.headers.get("x-cytellect-identity") }, shared) });
    for (const value of [A, B, A, B]) {
      const answer = await t.as(value, "/v1/workspaces/w");
      expect(answer.headers.get("cache-control")).toBe("no-store");
      expect(await answer.json()).toEqual({ who: `statement of ${value}` });
    }
    expect(t.relay.identity.mock.calls).toEqual([[A], [B]]);
    // Neither does Cloudflare keep the API's answers for the entry's own requests.
    expect(t.sent.map((item) => [item.url, item.cache, item.redirect])).toEqual(Array(4).fill([`${API}/v1/workspaces/w`, "no-store", "manual"]));
  });

  it("carries the relay's statement as it is, under the name that the API's tests read too (fixtures/identity-statement.json)", async () => {
    const statement = example.statement.join(".");
    const t = await entry({ relay: { identity: async () => ({ statement, expires_at: example.expires_at }) } });
    await t.as(A, "/v1/workspaces");
    expect(t.sent[0].headers.get(example.header)).toBe(statement);
  });

  it("takes along nothing but the listed headers", async () => {
    const t = await entry();
    const passed = {
      accept: "text/csv", "content-type": "application/json", origin: APP, "x-cytellect-request": "1", "if-none-match": "\"v1\"", range: "bytes=0-9",
    };
    const hostile = {
      authorization: "Bearer v1.a.b", "x-cytellect-identity": "forged", "x-serverless-authorization": "Bearer forged", "x-request-id": "mine",
      "x-forwarded-for": "192.0.2.1", "x-forwarded-host": "evil.example", "x-forwarded-proto": "http", forwarded: "for=192.0.2.1",
      "x-cytellect-lab": "1", "cf-connecting-ip": "192.0.2.1", "x-goog-authenticated-user-email": "a@example.org", host: "evil.example",
    };
    const given = { path: "/v1/workspaces?state=trash&x=%2F", body: "{\"title\":\"é\"}" };
    await t.as(A, given.path, { method: "POST", body: given.body, headers: { ...passed, ...hostile, "content-length": "14" } });
    const [{ url, method, body, headers }] = t.sent;
    expect([url, method, body]).toEqual([`${API}${given.path}`, "POST", given.body]);
    const { "x-request-id": id, ...rest } = Object.fromEntries(headers);
    const own = { "x-cytellect-identity": `statement of ${A}`, "x-serverless-authorization": `Bearer ${googleToken(1)}` };
    expect(rest).toEqual({ ...passed, "content-length": "14", ...own });
    expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    await t.as(A, "/v1/workspaces", { headers: { "content-length": "5" } });
    expect(t.sent[1].headers.get("x-request-id")).not.toBe(id);
    // A length is announced only for a body that follows.
    expect(t.sent[1].headers.has("content-length")).toBe(false);
  });

  it("gets the API's answer unchanged, without the marks of the servers in between", async () => {
    const marks = { server: "Google Frontend", via: "1.1 google", "alt-svc": "h3=\":443\"", "x-cloud-trace-context": "1/2", "set-cookie": "a=1" };
    const file = {
      "content-type": "text/csv", "content-range": "bytes 0-2/9", etag: "\"v1\"", "cache-control": "Private, max-age=60", "x-cytellect-version": "0123",
    };
    const t = await entry({ api: () => new Response("a,b", { status: 206, headers: { ...marks, ...file } }) });
    const answer = await t.as(A, "/v1/jobs/j/files/t.csv");
    expect([answer.status, await answer.text(), Object.fromEntries(answer.headers)]).toEqual([206, "a,b", file]);
    // Only what forbids a shared cache stays as the API wrote it.
    for (const given of [null, "max-age=60", "no-cache", "s-maxage=9", "private, PUBLIC", "max-age=0, no-store"]) {
      const other = await entry({ api: () => new Response(null, { status: 304, headers: given ? { "cache-control": given } : {} }) });
      const { status, headers } = await other.as(A, "/v1/session");
      expect([given, status, headers.get("cache-control")]).toEqual([given, 304, given?.includes("no-store") ? given : "no-store"]);
    }
  });

  it("passes on every refusal of the API but that of a statement; a page of Cloud Run in its place reads as busy", async () => {
    for (const status of [403, 404, 409, 422, 429, 500, 503]) {
      const t = await entry({ api: () => Response.json({ detail: "of_the_api" }, { status }) });
      const answer = await t.as(A, "/v1/workspaces/w");
      expect([await read(answer), answer.headers.get("set-cookie"), t.sent.length]).toEqual([{ status, body: { detail: "of_the_api" } }, null, 1]);
    }
    for (const status of [429, 500, 502, 503, 504]) {
      const t = await entry({ api: () => html(status) });
      expect([await read(await t.as(A, "/v1/workspaces/w")), t.sent.length]).toEqual([BUSY, 1]);
    }
    const lost = await entry({ api: () => { throw new TypeError("connection lost"); } });
    expect([await read(await lost.post("/v1/workspaces", {}, A)), lost.sent.length]).toEqual([BUSY, 1]);
  });

  it("from a tab that was opened for somebody else is refused before it reaches the API", async () => {
    const said = (sub: string, lab: string) => `e30.${btoa(JSON.stringify({ sub, lab })).replace(/=+$/, "")}.c2ln`;
    const t = await entry({ relay: { identity: async () => ({ statement: said("person", "lab"), expires_at: in5Minutes() }) } });
    const CHANGED = { status: 409, body: { detail: "account_changed" } };
    for (const other of ["other.lab", "person.other", "", "person"]) for (const method of ["GET", "POST"]) {
      const answer = await t.as(A, "/v1/workspaces", { method, headers: { "x-cytellect-account": other } });
      expect([other, method, await read(answer), t.sent.length]).toEqual([other, method, CHANGED, 0]);
    }
    expect((await t.as(A, "/v1/workspaces", { headers: { "x-cytellect-account": "person.lab" } })).status).toBe(200);
    expect(t.sent[0].headers.has("x-cytellect-account")).toBe(false);
    // A statement that cannot be read speaks for nobody.
    const odd = await entry();
    expect(await read(await odd.as(A, "/v1/workspaces", { headers: { "x-cytellect-account": "person.lab" } }))).toEqual(CHANGED);
  });

  describe("whose statement the API refuses", () => {
    const NO_SESSION = { status: 401, body: { detail: "session_required" } }, statementOf = (sent: Sent) => sent.headers.get("x-cytellect-identity");
    /** The API knows the relay's new key only: the relay's first statement is refused, those after it hold. */
    const world = (): World => {
      let issued = 0;
      return {
        api: (sent) => statementOf(sent) === "1" ? Response.json(NO_SESSION.body, { status: 401 }) : Response.json({ ok: true }),
        relay: { identity: async () => ({ statement: String(issued += 1), expires_at: in5Minutes() }) },
      };
    };

    it("is sent once more with a new one, which the next requests use", async () => {
      for (const method of ["GET", "HEAD", "DELETE"]) {
        const t = await entry(world());
        expect([method, (await t.as(A, "/v1/workspaces/w", { method })).status]).toEqual([method, 200]);
        expect(t.sent.map((sent) => [sent.method, statementOf(sent)])).toEqual([[method, "1"], [method, "2"]]);
        await t.as(A, "/v1/workspaces");
        expect([statementOf(t.sent[2]), t.relay.identity.mock.calls]).toEqual(["2", [[A], [A]]]);
      }
    });

    it("is not sent again with its body, which is gone; the next one goes through", async () => {
      const t = await entry(world()), saved = { title: "a" };
      expect([await read(await t.post("/v1/workspaces", saved, A)), t.sent.length]).toEqual([BUSY, 1]);
      expect((await t.post("/v1/workspaces", saved, A)).status).toBe(200);
      expect([statementOf(t.sent[1]), t.sent[1].body, t.relay.identity.mock.calls]).toEqual(["2", JSON.stringify(saved), [[A], [A]]]);
    });

    it("is a busy service when it is refused again: the person is still signed in", async () => {
      const t = await entry({ api: () => Response.json(NO_SESSION.body, { status: 401 }) });
      for (let n = 1; n <= 2; n += 1) {
        const answer = await t.as(A, "/v1/session");
        expect([await read(answer), answer.headers.get("set-cookie"), t.sent.length]).toEqual([BUSY, null, 2 * n]);
      }
    });

    it("is refused 401 when the relay then says that the session has ended, and 503 when it cannot tell", async () => {
      for (const body of [undefined, { title: "a" }]) {
        const t = await entry(world()), ask = async () => read(await (body ? t.post("/v1/workspaces", body, A) : t.as(A, "/v1/workspaces")));
        t.relay.identity.mockResolvedValueOnce({ statement: "1", expires_at: in5Minutes() }).mockResolvedValueOnce({ detail: "session_required" });
        expect([await ask(), t.sent.length]).toEqual([NO_SESSION, 1]);
        t.relay.identity.mockResolvedValueOnce({ statement: "1", expires_at: in5Minutes() }).mockRejectedValueOnce(new Error("d1"));
        expect([await ask(), t.sent.length]).toEqual([BUSY, 2]);
      }
    });

    it("asks the relay once for all that hold it, and a late refusal does not throw the new one away", async () => {
      const { api, relay } = world(), late: (() => void)[] = [];
      const t = await entry({ relay, api: (sent) => statementOf(sent) === "1" ? new Promise((done) => { late.push(() => done(api!(sent))); }) : api!(sent) });
      const asked = Array.from({ length: 5 }, (_, n) => t.as(A, `/v1/workspaces/${n}`));
      await vi.waitFor(() => expect(late).toHaveLength(5));
      late.slice(0, 4).forEach((refuse) => refuse());
      expect((await Promise.all(asked.slice(0, 4))).map((answer) => answer.status)).toEqual([200, 200, 200, 200]);
      late[4]();
      expect([(await asked[4]).status, (await t.as(A, "/v1/session")).status]).toEqual([200, 200]);
      expect([t.sent.length, t.relay.identity.mock.calls]).toEqual([11, [[A], [A]]]);
    });
  });

  it("without one well-formed session cookie reaches neither the API nor the relay", async () => {
    const t = await entry(), NO_SESSION = { status: 401, body: { detail: "session_required" } };
    expect(await read(await t.ask("/v1/workspaces"))).toEqual(NO_SESSION);
    const none = [
      "", NAME, `${NAME}=`, `${NAME}=${A.slice(1)}`, `${NAME}=${A}a`, `${NAME}=${A.slice(1)}.`, `${NAME}="${A}"`, `${NAME}=${A}=b`,
      `x${NAME}=${A}`, `other=${NAME}=${A}`, `cytellect-session=${A}`,
    ];
    for (const cookie of none) expect([cookie, await read(await t.ask("/v1/workspaces", { headers: { cookie } }))]).toEqual([cookie, NO_SESSION]);
    expect([t.sent, t.exchanges, t.relay.identity.mock.calls]).toEqual([[], [], []]);
    expect((await t.ask("/v1/workspaces", { headers: { cookie: `a=1; ${NAME}=${B}; b=2` } })).status).toBe(200);
    expect(t.relay.identity.mock.calls).toEqual([[B]]);
  });

  it("is refused 401 when the session has ended and 503 when the relay cannot tell; neither is remembered", async () => {
    const t = await entry();
    t.relay.identity.mockResolvedValueOnce({ detail: "session_required" });
    const ended = await t.as(A, "/v1/session");
    // Only `me` takes the cookie away.
    expect([await read(ended), ended.headers.get("set-cookie")]).toEqual([{ status: 401, body: { detail: "session_required" } }, null]);
    t.relay.identity.mockResolvedValueOnce({ detail: "account_cloud_unavailable" });
    expect(await read(await t.as(A, "/v1/session"))).toEqual(BUSY);
    t.relay.identity.mockRejectedValueOnce(new Error("d1"));
    expect(await read(await t.as(A, "/v1/session"))).toEqual(BUSY);
    expect(t.sent).toEqual([]);
    expect((await t.as(A, "/v1/session")).status).toBe(200);
    // A statement that is about to end serves the request that asked for it and no later one.
    t.relay.identity.mockImplementation(async () => ({ statement: "short", expires_at: Date.now() / 1000 + 60 }));
    for (let n = 0; n < 2; n += 1) expect((await t.as(B, "/v1/session")).status).toBe(200);
    expect(t.relay.identity).toHaveBeenCalledTimes(6);
  });

  it("finds the statements of the last 500 sessions in memory", async () => {
    const t = await entry();
    /** Requests of the nth session, and how often the relay was asked for them. */
    const asked = async (...numbers: number[]) => {
      t.relay.identity.mockClear();
      for (const n of numbers) await t.as(String(n).padStart(43, "0"), "/v1/session");
      return t.relay.identity.mock.calls.length;
    };
    expect(await asked(...Array.from({ length: 501 }, (_, n) => n))).toBe(501);
    // Sessions that have ended take no place.
    const ended = { detail: "session_required" };
    t.relay.identity.mockResolvedValueOnce(ended).mockResolvedValueOnce(ended);
    expect(await asked(901, 902)).toBe(2);
    expect(await asked(1, 500)).toBe(0);
    expect(await asked(0)).toBe(1);
    // The oldest is the one whose statement is oldest: 2 has just got a new one, 3 has not.
    await pass(4 * MINUTE);
    expect(await asked(2, 600)).toBe(2);
    expect(await asked(2, 600)).toBe(0);
  });
});

describe("the ways without a session", () => {
  it("let an analysis worker through with its ticket, and nothing else of the caller", async () => {
    const t = await entry();
    for (const name of ["start", "claim", "heartbeat", "outputs", "reading", "finish"]) {
      const path = `/v1/internal/worker/${name}`, authorization = "Bearer v1.e30.c2ln";
      expect((await t.post(path, { files: [] }, A, { authorization, "x-cytellect-identity": "forged" })).status).toBe(200);
      const { url, headers, body } = t.sent.at(-1)!;
      expect([url, body, headers.get("authorization"), headers.get("x-serverless-authorization")])
        .toEqual([`${API}${path}`, "{\"files\":[]}", authorization, `Bearer ${googleToken(1)}`]);
      expect([headers.has("x-cytellect-identity"), headers.has("cookie")]).toEqual([false, false]);
    }
    expect(t.relay.identity).not.toHaveBeenCalled();
    await t.post("/v1/workspaces", {}, A, { authorization: "Bearer v1.e30.c2ln" });
    expect(t.sent.at(-1)!.headers.has("authorization")).toBe(false);
  });

  it("answer /v1/ready from memory for ten seconds, however many ask at the same time", async () => {
    const version = { "x-cytellect-version": "0123abc" };
    let answer = () => Response.json({ status: "ready" }, { headers: { ...version, "cache-control": "public", "x-request-id": "1" } });
    const t = await entry({ api: () => answer() });
    const ask = async () => {
      const got = await t.as(A, "/v1/ready?x=1", { headers: { authorization: "Bearer v1.a.b", range: "bytes=0-0" } });
      return [await read(got), Object.fromEntries(got.headers)];
    };
    const headers = { "content-type": "application/json", "cache-control": "no-store", "x-content-type-options": "nosniff", ...version };
    for (const got of await Promise.all(Array.from({ length: 20 }, ask))) expect(got).toEqual([{ status: 200, body: { status: "ready" } }, headers]);
    // Nothing of those who ask goes along.
    expect(t.sent.map((item) => [item.url, item.method, [...item.headers.keys()].sort()]))
      .toEqual([[`${API}/v1/ready`, "GET", ["x-request-id", "x-serverless-authorization"]]]);
    expect(t.relay.identity).not.toHaveBeenCalled();
    await pass(10 * SECOND - 1); await ask();
    expect(t.sent).toHaveLength(1);
    // A failure is remembered as long, so that asking again and again does not wake the API.
    const down = { status: 503, body: { detail: "database_unreachable" } };
    answer = () => Response.json(down.body, { status: 503, headers: version });
    await pass(1);
    for (let n = 0; n < 2; n += 1) expect(await ask()).toEqual([down, headers]);
    expect(t.sent).toHaveLength(2);
    answer = () => { throw new TypeError("network"); };
    await pass(10 * SECOND);
    for (let n = 0; n < 2; n += 1) expect((await ask())[0]).toEqual(BUSY);
    expect(t.sent).toHaveLength(3);
  });
});

describe("a key that cannot be used", () => {
  it("closes every way to the API and nothing else", async () => {
    const { private_key: _, ...incomplete } = ACCOUNT;
    for (const key of ["{}", "", undefined, "not json", "null", "[]", JSON.stringify(incomplete)]) {
      const t = await entry({ env: { GOOGLE_SERVICE_ACCOUNT_KEY: key } });
      // `cloud_check.py page --closed` asks for the second and the third.
      for (const path of ["/v1", "/v1/ready", "/v1/internal", "/v1/session", "/v1/workspaces", "/v1/internal/maintenance/tick", "/v1/a%2fb"]) {
        expect([path, await read(await t.as(A, path))]).toEqual([path, BUSY]);
        expect([path, await read(await t.ask(path))]).toEqual([path, BUSY]);
      }
      expect(await read(await t.post("/v1/internal/worker/start", {}, undefined, { authorization: "Bearer v1.a.b" }))).toEqual(BUSY);
      expect([t.sent, t.exchanges, t.relay.identity.mock.calls]).toEqual([[], [], []]);

      expect((await t.ask("/v1/auth/web/google/start")).headers.get("location")).toBe(AT_GOOGLE);
      expect((await t.back()).headers.getSetCookie()).toContain(written(A));
      expect((await t.as(A, "/v1/auth/web/me")).status).toBe(200);
      expect((await t.post("/v1/auth/web/logout", {}, A)).status).toBe(204);
      expect(await (await t.as(A, "/workspace/?id=1")).text()).toBe("file /workspace/");
    }
  });
});

describe("the sign-in", () => {
  it("writes and removes the cookie by the relay's answer, and leaves it alone otherwise", async () => {
    type Row = ["me" | "logout", { status: number; body: Record<string, unknown> } | "no answer", string[]];
    const refusal = (status: number, detail: string, extra = {}) => ({ status, body: { detail, ...extra } });
    const rows: Row[] = [
      // It could arrive after the answer to a sign-in in another tab: it must not bring the previous session back.
      ["me", { status: 200, body: { state: "allowed" } }, []],
      ["me", refusal(401, "session_required"), []],
      ["me", refusal(503, "account_cloud_unavailable"), []],
      ["me", "no answer", []],
      ["logout", { status: 204, body: {} }, [REMOVED, LEFT]],
      ["logout", refusal(503, "account_cloud_unavailable"), []],
      ["logout", "no answer", []],
    ];
    for (const [name, answer, cookie] of rows) {
      const relay = { [name]: async () => { if (answer === "no answer") throw new Error("d1"); return answer; } };
      const t = await entry({ relay }), path = `/v1/auth/web/${name}`;
      const got = await (name === "me" ? t.as(A, path) : t.post(path, { email: "a@example.org", code: "123456" }, A));
      const expected = answer === "no answer" ? BUSY : { status: answer.status, body: answer.status === 204 ? null : answer.body };
      expect([name, answer, got.headers.getSetCookie(), got.headers.get("cache-control")]).toEqual([name, answer, cookie, "no-store"]);
      // The value for the cookie is in no body.
      expect([name, answer, await read(got)]).toEqual([name, answer, expected]);
    }
  });

  it("sends the browser to Google, which keeps the attempt and the way back for ten minutes", async () => {
    const t = await entry();
    for (const [asked, next] of [["", "/"], ["?next=%2Fworkspace%2F%3Fid%3D1%26a%3D%E6%A0%B8", "/workspace/?id=1&a=%E6%A0%B8"],
      ["?next=%2Faccount%2F%3Fnext%3D%252Fworkspace%252F", "/account/?next=%2Fworkspace%2F"], ["?next=%2Flogin%2F%3Fdone", "/login/?done"],
      ...["https://evil.example", "https://evil.example/workspace/", "//evil.example", "//evil.example/workspace/", "/\\evil.example", "/\t/evil.example/workspace/", "/a b", "/login/", "/login/?done&next=x", "/workspace/more", "/v1/auth/web/google/start",
        "http://[", "javascript:alert(1)", `/workspace/?${"a".repeat(1000)}`, `/workspace/?${"核".repeat(300)}`].map((other) => [`?next=${encodeURIComponent(other)}`, "/"])]) {
      const answer = await t.ask(`/v1/auth/web/google/start${asked}`);
      expect([asked, answer.status, answer.headers.get("location"), answer.headers.getSetCookie()]).toEqual([asked, 302, AT_GOOGLE, [attempt(underWay(next))]]);
      expect(answer.headers.get("cache-control")).toBe("no-store");
    }
    for (const googleStart of [async () => ({ failed: "account_cloud_unavailable" }), async () => { throw new Error("d1"); }]) {
      const closed = await (await entry({ relay: { googleStart } })).ask("/v1/auth/web/google/start?next=%2Faccount%2F");
      expect([closed.status, closed.headers.get("location")]).toEqual([302, "/login/?next=%2Faccount%2F#failed=account_cloud_unavailable"]);
    }
  });

  it("keeps the newest few sign-ins under way, however many were begun", async () => {
    const t = await entry(), states = Array.from({ length: 9 }, (_, n) => String(n).repeat(43));
    const start = (given: string[]) => t.ask("/v1/auth/web/google/start", { headers: { cookie: ["other=1", ...given.map((state) => `__Host-cytellect-google-${state}=${underWay()}`)].join("; ") } });
    // A browser sends the oldest first.
    expect((await start(states)).headers.getSetCookie()).toEqual([...states.slice(0, 5).map((state) => attempt("", 0, state)), attempt(underWay())]);
    expect((await start(states.slice(5))).headers.getSetCookie()).toEqual([attempt(underWay())]);
  });

  it("signs in the browser that began, with a page that leads on", async () => {
    // The screens never ask for such a way back: the cookie is written here as nobody would.
    const t = await entry(), answer = await t.back("?state=S&code=4%2Fcode", underWay("/workspace/?a=\"><script>&b='"));
    expect(t.relay.googleFinish.mock.calls).toEqual([[{ code: "4/code", nonce: ATTEMPT.nonce, verifier: ATTEMPT.verifier }, { ip: "198.51.100.7" }]]);
    expect([answer.status, answer.headers.getSetCookie()]).toEqual([200, [written(A), await here(A), FORGOTTEN]]);
    const page = await answer.text();
    // The way back is text of the page, never a part of it.
    expect(page).toContain('content="0;url=/workspace/?a=%22%3E%3Cscript%3E&#38;b=%27"');
    expect(page).not.toContain("<script");
    expect([page.includes(A), page.includes("4/code"), answer.headers.get("referrer-policy"), answer.headers.get("cache-control")]).toEqual([false, false, "no-referrer", "no-store"]);
    expect(answer.headers.get("content-security-policy")).toContain("default-src 'none'");
  });

  it("signs nobody in for an address that this browser did not ask for", async () => {
    const t = await entry(), FAILED = "/login/?next=%2F#failed=sign_in_failed", OTHER = "o".repeat(43);
    for (const query of ["", "?code=c", `?state=${OTHER}&code=c`, "?state=&code=c", "?state=(.*)&code=c"]) {
      const answer = await t.back(query, underWay("/account/"));
      // The attempt that is under way in another tab stays.
      expect([query, answer.status, answer.headers.get("location"), answer.headers.getSetCookie()]).toEqual([query, 302, FAILED, []]);
    }
    // Without the cookie, or with half of one.
    for (const value of [null, "", ATTEMPT.nonce, `${ATTEMPT.nonce}.${ATTEMPT.verifier}`]) {
      expect([value, (await t.back("?state=S&code=c", value)).headers.get("location")]).toEqual([value, FAILED]);
    }
    expect(t.relay.googleFinish).not.toHaveBeenCalled();
  });

  it("returns to the sign-in with the reason behind a #, and leaves the session as it was", async () => {
    const reasons: [string, Relay["googleFinish"] | null, string][] = [
      ["?state=S&error=access_denied", null, "failed=sign_in_cancelled"], ["?state=S&error=server_error", null, "failed=sign_in_failed"], ["?state=S", null, "failed=sign_in_failed"],
      [`?state=S&code=${"c".repeat(2049)}`, null, "failed=sign_in_failed"],
      ["?state=S&code=c", async () => ({ unknown: "a+b@example.org" }), "unknown=a%2Bb%40example.org"], ["?state=S&code=c", async () => ({ unknown: "" }), "unknown="],
      ["?state=S&code=c", async () => ({ failed: "account_rate_limited" }), "failed=account_rate_limited"],
      ["?state=S&code=c", async () => { throw new Error("d1"); }, "failed=account_cloud_unavailable"],
    ];
    for (const [query, googleFinish, reason] of reasons) {
      const t = await entry({ relay: googleFinish ? { googleFinish } : {} }), answer = await t.back(query, underWay("/workspace/?id=b"), B);
      expect([query, answer.status, answer.headers.get("location"), answer.headers.getSetCookie()]).toEqual([query, 302, `/login/?next=%2Fworkspace%2F%3Fid%3Db#${reason}`, [FORGOTTEN]]);
      expect([t.relay.googleFinish.mock.calls.length, t.relay.end.mock.calls]).toEqual([googleFinish ? 1 : 0, []]);
    }
  });

  it("ends the session the browser had when someone signs in there again", async () => {
    const t = await entry({ relay: { googleFinish: async () => ({ session: B }) } });
    await t.as(A, "/v1/session");
    expect((await t.back(undefined, undefined, A)).headers.getSetCookie()).toContain(written(B));
    await Promise.all(t.kept);
    expect(t.relay.end.mock.calls).toEqual([[await sha256(A)]]);
    await t.as(A, "/v1/session");
    expect(t.relay.identity.mock.calls).toEqual([[A], [A]]);
    await t.back();
    expect(t.relay.end).toHaveBeenCalledTimes(1);
    // The code is used up and the new session is there: the answer waits for nothing that may fail or take long.
    for (const trouble of [Promise.reject(new Error("d1")), new Promise<never>(() => undefined)]) {
      trouble.catch(() => undefined);
      t.relay.end.mockReturnValueOnce(trouble);
      expect((await t.back(undefined, undefined, A)).headers.getSetCookie()).toContain(written(B));
    }
  });

  it("asks nothing of the relay for a browser without a session", async () => {
    const t = await entry();
    const me = await t.ask("/v1/auth/web/me");
    expect([await read(me), me.headers.get("set-cookie")]).toEqual([{ status: 401, body: { detail: "session_required" } }, null]);
    const logout = await t.post("/v1/auth/web/logout", {});
    expect([logout.status, logout.headers.getSetCookie()]).toEqual([204, [REMOVED, LEFT]]);
    expect([t.relay.me.mock.calls, t.relay.logout.mock.calls]).toEqual([[], []]);
  });

  it("takes requests that change something only from its own pages", async () => {
    const t = await entry();
    const foreign: Record<string, string>[] = [
      {}, { origin: APP }, { "x-cytellect-request": "1" }, { origin: APP, "x-cytellect-request": "2" },
      ...["null", "https://evil.example", `${APP}.evil.example`, "http://app.example.org"].map((origin) => ({ origin, "x-cytellect-request": "1" })),
    ];
    const refused = { status: 403, body: { detail: "origin_or_csrf_invalid" } };
    for (const headers of foreign) {
      const answer = await t.as(A, "/v1/auth/web/logout", { method: "POST", body: "{}", headers });
      expect([headers, await read(answer), answer.headers.get("set-cookie")]).toEqual([headers, refused, null]);
    }
    expect(t.relay.logout).not.toHaveBeenCalled();
  });

  it("ends what the entry remembers of a session at logout, also what it is asking for at that moment", async () => {
    const t = await entry();
    await t.as(A, "/v1/session"); await t.as(B, "/v1/session");
    await t.post("/v1/auth/web/logout", {}, A);
    t.relay.identity.mockImplementation(async (value) => value === A ? { detail: "session_required" } : { statement: "b", expires_at: in5Minutes() });
    expect((await t.as(A, "/v1/session")).status).toBe(401);
    expect((await t.as(B, "/v1/session")).status).toBe(200);
    expect(t.relay.identity.mock.calls).toEqual([[A], [B], [A]]);

    // The relay signs a statement for another request just before it ends the session. It reaches the entry after the logout,
    const after = await entry();
    let sign!: () => void;
    after.relay.identity.mockImplementationOnce(() => new Promise((done) => { sign = () => done({ statement: "late", expires_at: in5Minutes() }); }));
    const early = after.as(A, "/v1/session");
    await vi.waitFor(() => expect(sign).toBeTypeOf("function"));
    await after.post("/v1/auth/web/logout", {}, A);
    sign();
    expect((await early).status).toBe(200);
    // or before the relay has answered it.
    let end!: () => void;
    const before = await entry({ relay: { logout: () => new Promise((done) => { end = () => done({ status: 204, body: {} }); }) } });
    const leaving = before.post("/v1/auth/web/logout", {}, A);
    await vi.waitFor(() => expect(end).toBeTypeOf("function"));
    expect((await before.as(A, "/v1/session")).status).toBe(200);
    end();
    expect((await leaving).status).toBe(204);
    for (const race of [after, before]) {
      race.relay.identity.mockResolvedValue({ detail: "session_required" });
      expect((await race.as(A, "/v1/session")).status).toBe(401);
    }

    // The same when `me` learns that the session has ended, and when nobody knows whether the relay has ended it.
    const ended = await entry({ relay: { me: async () => ({ status: 401, body: { detail: "session_required" } }) } });
    const unknown = await entry({ relay: { logout: async () => { throw new Error("d1"); } } });
    for (const other of [ended, unknown]) {
      await other.as(A, "/v1/session");
      await (other === ended ? other.as(A, "/v1/auth/web/me") : other.post("/v1/auth/web/logout", {}, A));
      await other.as(A, "/v1/session");
      expect(other.relay.identity.mock.calls).toEqual([[A], [A]]);
    }
  });
});

describe("a browser that leaves", () => {
  it("does not take along what others wait for", async () => {
    // The runtime drops the work of a request that is over, except what waitUntil keeps.
    let issue!: () => void;
    const t = await entry({ google: () => new Promise((done) => { issue = () => done(Response.json({ id_token: googleToken(1) })); }) });
    const first = t.as(A, "/v1/workspaces"), second = t.as(A, "/v1/session");
    await vi.waitFor(() => expect(issue).toBeTypeOf("function"));
    expect(t.kept).toHaveLength(2);
    let settled = false;
    void t.kept[1].then(() => { settled = true; });
    await pass(0);
    expect(settled).toBe(false);
    issue();
    await t.kept[1];
    expect([(await first).status, (await second).status, t.exchanges.length]).toEqual([200, 200, 1]);
  });

  it("holds up the others for 30 seconds at most when its work is lost all the same", async () => {
    const lost = { google: (n: number) => n === 1 ? new Promise<Response>(() => undefined) : Response.json({ id_token: googleToken(n) }) };
    const t = await entry(lost), first = t.as(A, "/v1/session");
    await vi.waitFor(() => expect(t.exchanges).toHaveLength(1));
    await pass(20 * SECOND);
    const second = t.as(A, "/v1/session");
    await pass(10 * SECOND);
    expect([await read(await first), await read(await second)]).toEqual([BUSY, BUSY]);
    // The next one asks again instead of waiting for the lost answer,
    expect((await t.as(A, "/v1/session")).status).toBe(200);
    expect(t.exchanges).toHaveLength(2);

    // also when all who waited are gone, and nobody has noticed that the time is up.
    const other = await entry(lost);
    void other.as(A, "/v1/session");
    await vi.waitFor(() => expect(other.exchanges).toHaveLength(1));
    vi.setSystemTime(Date.now() + 30 * SECOND);
    expect((await other.as(A, "/v1/session")).status).toBe(200);
  });
});

describe("route", () => {
  const none = new Headers(), ticket = new Headers({ authorization: "Bearer v1.e30.c2ln" });
  const NOT_FOUND = { to: "refuse", status: 404, detail: "not_found" }, NOT_ALLOWED = { to: "refuse", status: 405, detail: "method_not_allowed" };

  it("follows the table of the contract", () => {
    const files = [
      "/", "/workspace/", "/_next/static/chunks/a.js", "/version.json", "/v1x", "/v10/session", "/V1/session", "//v1/session", "/%761/session", "/v1%2fsession",
    ];
    for (const path of files) expect([path, route("GET", path, none)]).toEqual([path, { to: "files" }]);
    for (const [name, method] of [["google/start", "GET"], ["google/callback", "GET"], ["logout", "POST"], ["me", "GET"]]) {
      for (const other of ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]) {
        expect([name, other, route(other, `/v1/auth/web/${name}`, none)]).toEqual([name, other, other === method ? { to: "sign-in", name } : NOT_ALLOWED]);
      }
    }
    for (const path of ["/v1/auth", "/v1/auth/web", "/v1/auth/web/code", "/v1/auth/web/verify", "/v1/auth/web/google", "/v1/auth/code", "/v1/auth/status", "/v1/auth/web/identity", "/v1/auth/web/me.json", "/v1/auth/web/constructor"]) {
      expect([path, route("GET", path, none)]).toEqual([path, NOT_FOUND]);
    }
    expect(route("GET", "/v1/ready", none)).toEqual({ to: "ready" });
    for (const path of ["/v1/ready.json", "/v1/health", "/v1/session", "/v1/workspaces/w", "/v1/internals", "/v1/jobs/j/files/%E6%A0%B8%20(1)+50%25.svg"]) {
      for (const method of ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]) {
        expect([method, path, route(method, path, ticket)]).toEqual([method, path, { to: "api" }]);
      }
    }
    for (const method of ["HEAD", "POST"]) expect([method, route(method, "/v1/ready", none)]).toEqual([method, { to: "api" }]);
    for (const method of ["TRACE", "CONNECT", "OPTIONS", "PROPFIND", "patch"]) {
      for (const path of ["/v1/session", "/v1/ready"]) expect([method, path, route(method, path, none)]).toEqual([method, path, NOT_ALLOWED]);
    }
  });

  it("opens the six routes of the analysis workers to a POST with a ticket, and no other internal one", () => {
    for (const name of ["start", "claim", "heartbeat", "outputs", "reading", "finish"]) {
      const path = `/v1/internal/worker/${name}`;
      expect(route("POST", path, ticket)).toEqual({ to: "worker", ticket: "Bearer v1.e30.c2ln" });
      expect(route("GET", path, ticket)).toEqual(NOT_FOUND);
      expect(route("POST", path, none)).toEqual(NOT_FOUND);
      for (const authorization of ["", "v1.e30.c2ln", "Bearer v2.e30.c2ln", "Bearer eyJhbGciOi.e30.c2ln", "Basic v1.", "Bearer  v1.a.b"]) {
        expect([authorization, route("POST", path, new Headers({ authorization }))]).toEqual([authorization, NOT_FOUND]);
      }
    }
    for (const path of ["", "/maintenance/tick", "/ai/run", "/worker", "/worker/start2", "/worker/start/x"]) {
      for (const method of ["GET", "POST"]) expect([path, route(method, `/v1/internal${path}`, ticket)]).toEqual([path, NOT_FOUND]);
    }
  });

  it("knows one spelling of a path", async () => {
    const others = [
      "/v1", "/v1/", "/v1//session", "/v1/session/", "/v1/./session", "/v1/a/../session", "/v1/..", "/v1/a/.", "/v1/a%2fb", "/v1/a%2Fb", "/v1/a%5cb", "/v1/a%5Cb",
      "/v1/a\\b", "/v1/%2e%2e/session",
      // An escape of a character that needs none: the API would read it as the character itself.
      ..."ABCXYZabcxyz0189-._~".split("").map((char) => `/v1/a%${char.charCodeAt(0).toString(16)}b`),
    ];
    for (const path of others) expect([path, route("GET", path, none)]).toEqual([path, NOT_FOUND]);
    // However the internal routes are written, they are closed. The runtime resolves dots and backslashes before the entry decides.
    const t = await entry(), TICK = "internal/maintenance/tick";
    const internal = [
      `/v1/${TICK}`, `/v1//${TICK}`, `//v1/${TICK}`, `/v1/./${TICK}`, `/v1/a/../${TICK}`, `/x/../v1/${TICK}`, `/x/%2e%2e/v1/${TICK}`, `/v1/%2E%2e/v1/${TICK}`,
      `/v1\\${TICK}`, `/\\v1/${TICK}`, `/v1/${TICK}/`, `/v1/${TICK}?x=1`, `/v1/${TICK}#x`, "/v1/%69nternal/maintenance/tick", "/v1/interna%6C/maintenance/tick",
      "/v1/internal/%6daintenance/tick", "/%76%31/internal/maintenance/tick", "/v1/internal%2fmaintenance%2ftick", "/v1%2finternal/maintenance/tick",
      "/v1/a%2f..%2finternal/maintenance/tick", "/v1/in\tternal/maintenance/tick",
    ];
    for (const path of internal) {
      const answer = await t.post(path, {}, A, { authorization: "Bearer v1.e30.c2ln" }), text = await answer.text();
      // A path that is not under /v1 is a file that does not exist.
      expect([path, text.startsWith("file ") || (answer.status === 404 && text === "{\"detail\":\"not_found\"}")]).toEqual([path, true]);
    }
    expect([t.sent, t.exchanges, t.relay.identity.mock.calls]).toEqual([[], [], []]);
  });

  it("refuses a body over 32 MiB before it is read", async () => {
    expect(BODY_LIMIT).toBe(33_554_432);
    const length = (value: string) => new Headers({ "content-length": value, authorization: "Bearer v1.a.b" });
    const TOO_LARGE = { to: "refuse", status: 413, detail: "upload_body_limit" };
    for (const path of ["/v1/workspaces", "/v1/internal/worker/start", "/v1/auth/web/logout"]) {
      expect(route("POST", path, length(String(BODY_LIMIT)))).not.toMatchObject({ to: "refuse" });
      for (const value of [String(BODY_LIMIT + 1), "1e99", "many"]) expect([path, value, route("POST", path, length(value))]).toEqual([path, value, TOO_LARGE]);
    }
  });
});

describe("with the relay's own entrypoint", () => {
  it.each(["--revoke", "a second check-person"])("the test-only person of staging reaches the API for less than four minutes after %s", async (how) => {
    const keys = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]) as CryptoKeyPair;
    const { kty, crv, x, d } = await crypto.subtle.exportKey("jwk", keys.privateKey);
    const db = await sqliteDatabase(), check = checkPerson(db), relay = new WebSessions({ waitUntil() {} }, {
      DB: db, OWNER_EMAIL: "owner@example.org", ADMIN_SIGNING_KEY: "s".repeat(48), WEB_ENVIRONMENT: "staging", IDENTITY_SIGNING_KEY: JSON.stringify({ kty, crv, kid: "test-1", x, d }),
    });
    const world = { relay: { me: relay.me.bind(relay), identity: relay.identity.bind(relay) } };
    const t = await entry(world), value = await check.begin();
    const open = async (session = value) => (await t.as(session, "/v1/workspaces")).status;
    expect(await open()).toBe(200);
    const said = claims(t.sent.at(-1)!.headers.get("x-cytellect-identity")!.split(".")[1]);
    expect(said).toMatchObject({ lab: CHECK_PERSON.lab, role: "owner", exp: START / SECOND + 300 });
    // At once: no statement can be younger when the command comes.
    const next = how === "--revoke" ? check.revoke() : await check.begin();
    await pass(4 * MINUTE - 1);
    expect(await open()).toBe(200);
    expect(claims(t.sent.at(-1)!.headers.get("x-cytellect-identity")!.split(".")[1])).toEqual(said);
    const asked = t.sent.length;
    await pass(1);
    for (const wait of [0, MINUTE, 60 * MINUTE]) {
      await pass(wait);
      expect([await open(), (await t.as(value, "/v1/auth/web/me")).status, t.sent.length]).toEqual([401, 401, asked]);
    }
    if (next) expect(await open(next)).toBe(200);
    // Where the entry remembers nothing of it, it is refused from the first request on.
    const elsewhere = await entry(world);
    expect([(await elsewhere.as(value, "/v1/workspaces")).status, elsewhere.sent]).toEqual([401, []]);
  });

  it("a Google account opens the API with a statement signed by the relay, until the logout", async () => {
    vi.useRealTimers();
    const LAB = "11111111-1111-4111-8111-111111111111", USER = "researcher@gmail.com", STRANGER = "new.person@gmail.com";
    const keys = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]) as CryptoKeyPair;
    const { kty, crv, x, d } = await crypto.subtle.exportKey("jwk", keys.privateKey);
    const db = await sqliteDatabase(), google = await fakeGoogle();
    const run = (sql: string, ...values: unknown[]) => db.prepare(sql).bind(...values).run();
    await run("INSERT INTO users (email, state, created_at) VALUES (?, 'pending', 1)", USER);
    await run("INSERT INTO labs (id, name, created_at) VALUES (?, '研究室 A', 1)", LAB);
    await run("INSERT INTO lab_members (lab_id, user_id, role, joined_at) SELECT ?, id, 'admin', 1 FROM users WHERE email = ?", LAB, USER);
    const settings: RelayEnv = {
      DB: db, OWNER_EMAIL: "owner@example.org", ADMIN_SIGNING_KEY: "s".repeat(48), ...google.env,
      WEB_ENVIRONMENT: "staging", IDENTITY_SIGNING_KEY: JSON.stringify({ kty, crv, kid: "test-1", x, d }),
    };
    const relay = new WebSessions({ waitUntil() {} }, settings);
    const names = ["googleStart", "googleFinish", "me", "logout", "end", "identity"] as const;
    const t = await entry({ relay: Object.fromEntries(names.map((name) => [name, relay[name].bind(relay)])) });
    const network = globalThis.fetch;
    // The entry asks the same address for the token of Cloud Run.
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) =>
      url.endsWith("/certs") || (url === GOOGLE && String(init.body).includes("authorization_code")) ? google.fetch(url, init) : network(url, init));
    /** Through the button to Google and back, in one browser. */
    const signIn = async (account: GoogleAccount) => {
      const start = await t.ask("/v1/auth/web/google/start?next=%2Fworkspace%2F"), address = start.headers.get("location")!;
      const query = new URLSearchParams({ state: new URL(address).searchParams.get("state")!, code: google.choose(address, account), scope: "openid email" });
      const answer = await t.ask(`/v1/auth/web/google/callback?${query}`, { headers: { cookie: [start.headers.get("set-cookie")!.split(";")[0], ...fromElsewhere].join("; ") } });
      fromElsewhere = answer.headers.getSetCookie().filter((cookie) => cookie.startsWith(HERE)).map((cookie) => cookie.split(";")[0]);
      return answer;
    };
    /** What this browser also sends when another site leads here. */
    let fromElsewhere: string[] = [];

    const refused = await signIn({ sub: "2", email: STRANGER });
    expect([refused.headers.get("location"), refused.headers.getSetCookie()]).toEqual([`/login/?next=%2Fworkspace%2F#unknown=${encodeURIComponent(STRANGER)}`, [expect.stringMatching(/^__Host-cytellect-google-[\w-]{43}=; Max-Age=0;/)]]);
    expect((await db.prepare("SELECT COUNT(*) AS n FROM users").bind().first<{ n: number }>())!.n).toBe(1);

    const answer = await signIn({ sub: "1", email: USER }), [written1] = answer.headers.getSetCookie(), [value] = /[\w-]{43}/.exec(written1)!;
    expect([answer.status, written1, (await answer.text()).includes('content="0;url=/workspace/"')]).toEqual([200, written(value), true]);
    const person = { state: "allowed", user: expect.stringMatching(/^[0-9a-f-]{36}$/), email: USER, role: "admin", lab: { id: LAB, name: "研究室 A" }, environment: "staging" };
    const me = await t.as(value, "/v1/auth/web/me");
    expect([await read(me), me.headers.get("set-cookie")]).toEqual([{ status: 200, body: person }, null]);

    expect((await t.as(value, "/v1/workspaces")).status).toBe(200);
    const [head, payload, signature] = t.sent[0].headers.get("x-cytellect-identity")!.split(".");
    const signed = new TextEncoder().encode(`${head}.${payload}`);
    expect(await crypto.subtle.verify("Ed25519", keys.publicKey, bytes(signature), signed)).toBe(true);
    expect(claims(payload)).toMatchObject({ iss: "cytellect-relay", aud: "cytellect-api:staging", lab: LAB, role: "admin" });
    // The name of the person and laboratory that the screens send is that of the statement.
    const { user } = (await (await t.as(value, "/v1/auth/web/me")).json()) as { user: string };
    for (const [name, status] of [[`${user}.${LAB}`, 200], [`${user}.other`, 409]] as const) {
      expect((await t.as(value, "/v1/workspaces", { headers: { "x-cytellect-account": name } })).status).toBe(status);
    }

    // Another sign-in in the same browser ends the one before, also what the entry remembers of it.
    const [again] = /[\w-]{43}/.exec((await signIn({ sub: "1", email: USER })).headers.getSetCookie()[0])!;
    await Promise.all(t.kept);
    for (const [session, status] of [[value, 401], [again, 200]] as const) {
      for (const path of ["/v1/workspaces", "/v1/auth/web/me"]) expect([path, (await t.as(session, path)).status]).toEqual([path, status]);
    }

    const logout = await t.post("/v1/auth/web/logout", {}, again);
    expect([logout.status, logout.headers.getSetCookie()]).toEqual([204, [REMOVED, LEFT]]);
    for (const path of ["/v1/workspaces", "/v1/auth/web/me"]) expect([path, (await t.as(again, path)).status]).toEqual([path, 401]);
  });
});
