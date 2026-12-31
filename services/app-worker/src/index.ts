/**
 * The entry of the Web service: its screens and /v1 on one address (docs/drafts/cloud-migration/contracts.md, §7 and §8.2). It
 * checks the browser's session at the relay, attaches the identity statement and the ID token of Cloud Run, and passes the
 * request on to the API. It logs what failed or was refused (log.ts), and nothing of whom. Statements and the token stay in memory until shortly before they end.
 *
 * Only the handler is exported: every export of the main module is a way into a Worker.
 */
import { sha256 } from "../../proposal-worker/src/http";
import type { WebSessions } from "../../proposal-worker/src/web-entrypoint";
import { forgetToken, idToken, serviceAccount, type ServiceAccount } from "./google-token";
import { Kept, type Answer, type Context } from "./kept";
import { log } from "./log";
import { route, type SignIn } from "./route";

type Relay = Pick<WebSessions, "googleStart" | "googleFinish" | "me" | "logout" | "end" | "identity">;
interface Env {
  /** The files of the screens. */
  ASSETS: { fetch(request: Request): Promise<Response> };
  /** The relay's entrypoint WebSessions, over a Service Binding. */
  RELAY: Relay;
  /** The address of the Cloud Run service, also the audience of its ID token. */
  API_ORIGIN?: string;
  /** Secret. While it is empty or `{}` the way to the API is closed: /v1 answers 503, except the sign-in. */
  GOOGLE_SERVICE_ACCOUNT_KEY?: string;
}
interface Api { origin: string; account: ServiceAccount | null }

/** A stand-in for the API on this computer (wrangler dev, browser tests): it has no Cloud Run in front of it and gets no token. */
const LOCAL_API = /^http:\/\/(127\.0\.0\.1|localhost):\d{1,5}$/;

/** How to reach the API; null while that way is closed or not configured. */
function api({ API_ORIGIN: origin = "", GOOGLE_SERVICE_ACCOUNT_KEY: key }: Env): Api | null {
  if (LOCAL_API.test(origin)) return { origin, account: null };
  const account = /^https:\/\/[^/]+$/.test(origin) ? serviceAccount(key) : null;
  return account && { origin, account };
}

const HEADERS = { "content-type": "application/json", "cache-control": "no-store", "x-content-type-options": "nosniff" };
const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { ...HEADERS, ...headers } });
/** Why the entry refused, by its answer. An answer of the API has none: the API logs its own. */
const refused = new WeakMap<Response, string>();
const refuse = (status: number, detail: string) => { const answer = json(status, { detail }); refused.set(answer, detail); return answer; };
const busy = () => refuse(503, "busy_try_again");

const SESSION = /(?:^|; *)__Host-cytellect-session=([A-Za-z0-9_-]{43})(?: *;|$)/;
const session = (request: Request) => SESSION.exec(request.headers.get("cookie") ?? "")?.[1] ?? null;
const cookie = (value: string, seconds: number) => `__Host-cytellect-session=${value}; Max-Age=${seconds}; Path=/; Secure; HttpOnly; SameSite=Strict`;
/**
 * Written once, at the sign-in, for the 400 days that browsers allow at most. The relay ends the session 90 days after its last
 * use. A renewal could arrive after the answer to a sign-in in another tab and put the previous session in place of the new one.
 */
const LASTING = 400 * 24 * 60 * 60;
const lax = (name: string, value: string, seconds: number) => `__Host-cytellect-${name}=${value}; Max-Age=${seconds}; Path=/; Secure; HttpOnly; SameSite=Lax`;
/**
 * Beside the session goes its hash, which opens nothing: on the way back from Google the browser holds a `Strict` cookie back,
 * and the entry has to know which session a new sign-in takes the place of.
 */
const HERE = /(?:^|; *)__Host-cytellect-here=([0-9a-f]{64})(?: *;|$)/;
const signedOut = () => [cookie("", 0), lax("here", "", 0)];

/**
 * A sign-in under way: what the browser that began brings back from Google, and where it goes then. Unlike the session it has
 * to come along when another site leads here, so it is `Lax`; it is good for ten minutes and for one return. Its name holds the
 * `state`: sign-ins begun in two tabs do not disturb each other.
 */
const attemptCookie = (state: string, value: string, seconds: number) => lax(`google-${state}`, value, seconds);
function attemptOf(request: Request, state: string | null) {
  if (!state || !/^[\w-]{43}$/.test(state)) return null;
  const found = new RegExp(`(?:^|; *)__Host-cytellect-google-${state}=([\\w-]{43})\\.([\\w-]{43})\\.([\\w-]*)(?: *;|$)`).exec(request.headers.get("cookie") ?? "");
  return found && { state, nonce: found[1], verifier: found[2], next: found[3] };
}
const encode = (text: string) => btoa(String.fromCharCode(...new TextEncoder().encode(text))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const decode = (text: string) => new TextDecoder().decode(Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (char) => char.charCodeAt(0)));
/** Where a sign-in leads: one of the screens that ask for it (lib/web-account.ts, `nextPath`); anything else is the start. */
function nextPath(value: string | null, origin: string): string {
  if (!value || value.length > 1000 || !URL.canParse(value, origin)) return "/";
  const to = new URL(value, origin);
  // Measured as it goes into the cookie: a character can take nine there.
  if (to.origin !== origin || to.search.length > 1000) return "/";
  // Begun beside a screen whose session had ended: the page there closes its tab.
  if (to.pathname + to.search === "/login/?done") return "/login/?done";
  if (to.pathname === "/workspace/") return `/workspace/${to.search}`;
  return to.pathname === "/account/" ? `/account/${to.search}` : "/";
}
const escape = (text: string) => text.replace(/[&<>"']/g, (char) => `&#${char.charCodeAt(0)};`);

/** Identity statements by the whole value of the session cookie, each used until a minute before it ends. `of`: the hash of the session. */
interface Said { statement: string; of: string }
const statements = new Kept<Said | null>(500);

/** The statement for the API, or null when the session has ended. That answer is not kept. */
const identity = (relay: Relay, value: string, ctx: Context) => statements.get(value, async () => {
  const answer = await relay.identity(value);
  if ("statement" in answer) return { value: { statement: answer.statement, of: await sha256(value) }, until: (answer.expires_at - 60) * 1000 };
  if (answer.detail === "session_required") return { value: null, until: 0 };
  throw new Error(answer.detail);
}, ctx);

/** Ends a session, at the relay and in memory. */
async function end(relay: Relay, value: string) {
  try {
    return await relay.logout(value);
  } finally {
    // After the relay's answer: a statement it issued while it was ending the session must not be kept either.
    statements.forget(value);
  }
}
/** The same for the session that a new one takes the place of. */
async function endBefore(relay: Relay, hash: string) {
  await relay.end(hash).catch(() => undefined);
  statements.forgetThese((said) => said?.of === hash);
}

function parseObject(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

function withCookies(answer: Response, cookies: string[]) {
  for (const value of cookies) answer.headers.append("set-cookie", value);
  return answer;
}
const go = (location: string, cookies: string[]) =>
  withCookies(new Response(null, { status: 302, headers: { location, "cache-control": "no-store", "referrer-policy": "no-referrer" } }), cookies);
/** Back to the sign-in, with what happened behind a `#`: no server and no log sees it (contracts.md, 8.2). */
const backToLogin = (next: string, what: Record<string, string>, cookies: string[] = []) =>
  go(`/login/?${new URLSearchParams({ next })}#${new URLSearchParams(what)}`, cookies);

/** Sign-ins under way that a browser keeps beside a new one. */
const ATTEMPTS = 4;
/** The rest of them go: a browser sends its oldest cookies first. */
const outdated = (request: Request) =>
  [...(request.headers.get("cookie") ?? "").matchAll(/(?:^|; *)__Host-cytellect-google-([\w-]{43})=/g)].slice(0, -ATTEMPTS).map(([, state]) => attemptCookie(state, "", 0));

/** Sends the browser to Google. */
async function toGoogle(url: URL, request: Request, relay: Relay): Promise<Response> {
  const next = nextPath(url.searchParams.get("next"), url.origin);
  const begun = await relay.googleStart().catch(() => ({ failed: "account_cloud_unavailable" }));
  if ("failed" in begun) return backToLogin(next, { failed: begun.failed });
  const { state, nonce, verifier } = begun.attempt;
  return go(begun.address, [...outdated(request), attemptCookie(state, `${nonce}.${verifier}.${encode(next)}`, 600)]);
}

/**
 * Back from Google. Only the browser that began has the cookie with the same `state`: an address that somebody else made signs
 * nobody in. The answer to a sign-in is a page of its own that leads on. A redirect would still belong to the way from Google,
 * on which the browser does not send the session, a `Strict` cookie.
 */
async function fromGoogle(url: URL, request: Request, relay: Relay, ctx: Context): Promise<Response> {
  const given = url.searchParams, attempt = attemptOf(request, given.get("state"));
  // Too late, a second time, or in another browser: nobody can tell which.
  if (!attempt) return backToLogin("/", { failed: "sign_in_failed" });
  const { state, nonce, verifier } = attempt, next = nextPath(decode(attempt.next), url.origin), used = attemptCookie(state, "", 0);
  const back = (what: Record<string, string>) => backToLogin(next, what, [used]);
  const code = given.get("code");
  if (!code || code.length > 2048) return back({ failed: given.get("error") === "access_denied" ? "sign_in_cancelled" : "sign_in_failed" });
  const done = await relay.googleFinish({ code, nonce, verifier }, { ip: request.headers.get("cf-connecting-ip") ?? "" }).catch(() => ({ failed: "account_cloud_unavailable" }));
  if ("unknown" in done) return back({ unknown: done.unknown });
  if ("failed" in done) return back({ failed: done.failed });
  // Whoever was signed in here before is so no longer. Their cookie is gone, so nobody could end that session later.
  const before = HERE.exec(request.headers.get("cookie") ?? "")?.[1];
  if (before) ctx.waitUntil(endBefore(relay, before));
  const to = escape(next);
  const answer = new Response(`<!doctype html><html lang="ja"><meta charset="utf-8"><title>ログイン | Cytellect</title><meta http-equiv="refresh" content="0;url=${to}"><p><a href="${to}">Cytellect を開く</a></p></html>`, {
    headers: {
      "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "referrer-policy": "no-referrer", "x-content-type-options": "nosniff",
      "x-frame-options": "DENY", "content-security-policy": "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    },
  });
  return withCookies(answer, [cookie(done.session, LASTING), lax("here", await sha256(done.session), LASTING), used]);
}

/** The sign-in, which the relay answers. The cookie changes only as written here; while the relay does not answer, it stays. */
async function signIn(name: SignIn, request: Request, url: URL, relay: Relay, ctx: Context): Promise<Response> {
  if (name === "google/start") return toGoogle(url, request, relay);
  if (name === "google/callback") return fromGoogle(url, request, relay, ctx);
  const value = session(request);
  if (name === "me") {
    if (!value) return refuse(401, "session_required");
    const { status, body } = await relay.me(value);
    if (status === 401) statements.forget(value);
    // A session that has ended keeps its cookie, which opens nothing: this answer could arrive after that of a sign-in in
    // another tab, and a removal would take the new cookie away.
    return json(status, body);
  }
  // Sent by a page of this address: what the API, too, asks of every request that changes something.
  if (request.headers.get("origin") !== url.origin || request.headers.get("x-cytellect-request") !== "1") {
    return refuse(403, "origin_or_csrf_invalid");
  }
  if (!value) return withCookies(json(204, null), signedOut());
  const { status, body } = await end(relay, value);
  return withCookies(json(status, body), status === 204 ? signedOut() : []);
}

/** The only headers of a request that reach the API: not the cookie, and nothing that could pass for the entry's own. */
const PASSED = ["accept", "content-type", "content-length", "origin", "x-cytellect-request", "if-none-match", "range"];
/** What of an answer is not for the browser: a cookie of the API and the marks of the servers in front of it. */
const REMOVED = ["set-cookie", "server", "via", "alt-svc", "x-cloud-trace-context"];

/** The API's answer for the browser. No cache that people share may keep it, whatever the API says. */
function pass(answer: Response): Response {
  const headers = new Headers(answer.headers);
  for (const name of REMOVED) headers.delete(name);
  const rules = (headers.get("cache-control") ?? "").toLowerCase().split(",").map((rule) => rule.trim());
  if (rules.includes("public") || !(rules.includes("private") || rules.includes("no-store"))) headers.set("cache-control", "no-store");
  return new Response(answer.body, { status: answer.status, headers });
}

/** Only without a body can a request be sent again: a body goes through as it arrives, and is gone then. */
const isEmpty = ({ method, body, headers }: Request) =>
  method === "GET" || method === "HEAD" || body === null || headers.get("content-length") === "0";

/** Asks the API for `path`. `own` are the headers the entry adds to those it lets through. */
async function forward(request: Request, path: string, own: Record<string, string>, { origin, account }: Api, ctx: Context) {
  const { method, body } = request, empty = isEmpty(request);
  const headers = new Headers();
  for (const name of PASSED) {
    const value = request.headers.get(name);
    if (value !== null && !(empty && name === "content-length")) headers.set(name, value);
  }
  for (const [name, value] of Object.entries(own)) headers.set(name, value);
  headers.set("x-request-id", crypto.randomUUID());

  /** Null when Cloud Run has refused the token. */
  const send = async (): Promise<Response | null> => {
    const token = account && await idToken(account, origin, ctx);
    if (token) headers.set("x-serverless-authorization", `Bearer ${token}`);
    const answer = await fetch(`${origin}${path}`, {
      method, headers, body: empty ? null : body, redirect: "manual", cache: "no-store",
    });
    const refused = answer.status === 401 || answer.status === 403;
    // The API refuses with JSON. Another page with one of these states is Cloud Run's own, in place of an answer of the API.
    if (answer.headers.get("content-type")?.startsWith("application/json")
      || !(refused || answer.status === 429 || answer.status >= 500)) return pass(answer);
    await answer.body?.cancel();
    if (!refused) return busy();
    if (account && token) forgetToken(account, origin, token);
    return null;
  };
  return await send() ?? (empty ? await send() : null) ?? busy();
}

/** Whom a statement speaks for, person and laboratory, as the screens name them in `x-cytellect-account`. */
function accountOf(statement: string): string | null {
  try {
    const said = parseObject(atob(statement.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    return said && typeof said.sub === "string" && typeof said.lab === "string" ? `${said.sub}.${said.lab}` : null;
  } catch {
    return null;
  }
}

/**
 * Asks the API for someone with a session. When the API refuses the relay's statement, for example while the relay's key is
 * being replaced, the fault is the service's: only the relay says that a session has ended. The statement is dropped, and the
 * request sent once more with a new one. The API asks who it is before it does anything, so nothing is done twice.
 * A tab that was opened for one person or laboratory says so. Once somebody else is signed in, in another tab, it gets nothing
 * and changes nothing: its work would end up in the wrong laboratory. Each answer names the account that it is about, so that a page
 * that asked before it knew who is there can tell whose answer it has.
 */
async function forwardAs(value: string, request: Request, path: string, relay: Relay, target: Api, ctx: Context): Promise<Response> {
  /** Null when the API has refused the statement. */
  const send = async (said: Said): Promise<Response | null> => {
    const answer = await forward(request, path, { "x-cytellect-identity": said.statement }, target, ctx), account = accountOf(said.statement);
    if (account) answer.headers.set("x-cytellect-account", account);
    if (answer.status !== 401) return answer;
    await answer.body?.cancel();
    // A newer one that another request has fetched meanwhile stays.
    statements.forget(value, said);
    return null;
  };
  const said = await identity(relay, value, ctx);
  if (!said) return refuse(401, "session_required");
  const meant = request.headers.get("x-cytellect-account");
  if (meant !== null && meant !== accountOf(said.statement)) return refuse(409, "account_changed");
  const answer = await send(said);
  if (answer) return answer;
  const renewed = await identity(relay, value, ctx);
  if (!renewed) return refuse(401, "session_required");
  return (isEmpty(request) ? await send(renewed) : null) ?? busy();
}

interface Ready { status: number; body: string; headers: Record<string, string> }
/** The last answer of /v1/ready. Everyone may ask, so asking must not reach the API each time. */
const readiness = new Kept<Ready>();
const READY_MS = 10_000;

async function askReady(target: Api, ctx: Context): Promise<Answer<Ready>> {
  const answer = await forward(new Request(target.origin), "/v1/ready", {}, target, ctx).catch(busy);
  const headers: Record<string, string> = {};
  for (const name of ["content-type", "x-cytellect-version"]) {
    const value = answer.headers.get(name);
    if (value !== null) headers[name] = value;
  }
  return { value: { status: answer.status, body: await answer.text(), headers }, until: Date.now() + READY_MS };
}

async function ready(target: Api, ctx: Context): Promise<Response> {
  const { status, body, headers } = await readiness.get(target.origin, () => askReady(target, ctx), ctx);
  return new Response(body, { status, headers: { ...HEADERS, ...headers } });
}

/** The screens that ask who is signed in. Without a trace of a session the sign-in opens in their place, before any of their scripts has loaded. */
const SCREENS = ["/", "/workspace/", "/account/"];
/** Files whose names change with their content: a browser keeps them for good. The list of them and the names of a build without a
 * version say nothing of their content. */
const NAMED = /^\/_next\/static\/(?!kept\.json$|development\/)/;

/** A file of the screens. The settings (wrangler.toml.example) say which come through here; the others are served without this Worker. */
async function file(request: Request, { pathname, search }: URL, env: Env, ctx: Context): Promise<Response> {
  const isScreen = SCREENS.includes(pathname), cookies = request.headers.get("cookie") ?? "";
  // Where a link of another site leads here, the browser holds the session back, and only its hash comes along.
  if (isScreen && !session(request) && !HERE.test(cookies)) return go(`/login/?next=${encodeURIComponent(pathname + search)}`, []);
  // Whoever is here will need the API in a moment: one that is asleep starts now.
  const target = isScreen || pathname === "/login/" ? api(env) : null;
  if (target) ctx.waitUntil(ready(target, ctx).catch(() => undefined));
  const answer = await env.ASSETS.fetch(request);
  // A file that is missing while a release spreads is not kept: it would stay away for a year. This is why no `_headers` can say it.
  if (!NAMED.test(pathname) || ![200, 304].includes(answer.status)) return answer;
  const kept = new Response(answer.body, answer);
  kept.headers.set("cache-control", "public, max-age=31536000, immutable");
  return kept;
}

async function handle(request: Request, env: Env, ctx: Context, begun: { route: string }): Promise<Response> {
  const url = new URL(request.url), path = `${url.pathname}${url.search}`;
  const chosen = route(request.method, url.pathname, request.headers);
  begun.route = chosen.to;
  if (chosen.to === "files") return file(request, url, env, ctx);
  if (chosen.to === "sign-in") return signIn(chosen.name, request, url, env.RELAY, ctx);
  const target = api(env);
  // While it is closed, the rest of /v1 has this one answer, for a path that does not exist too.
  if (!target) return busy();
  switch (chosen.to) {
    case "refuse": return refuse(chosen.status, chosen.detail);
    case "ready": return ready(target, ctx);
    case "worker": return forward(request, path, { authorization: chosen.ticket }, target, ctx);
    case "api": {
      const value = session(request);
      return value ? forwardAs(value, request, path, env.RELAY, target, ctx) : refuse(401, "session_required");
    }
  }
}

export default {
  /** Whatever fails is a service that cannot answer now, never a session that has ended. */
  async fetch(request: Request, env: Env, ctx: Context): Promise<Response> {
    const at = Date.now(), begun = { route: "unmatched" };
    const answer = await handle(request, env, ctx, begun).catch(busy), { status } = answer, code = refused.get(answer);
    if (status >= 500 || code) {
      log("request", status >= 500 ? "ERROR" : "WARNING",
        { route: begun.route, method: request.method, status, code, ms: Date.now() - at, request_id: answer.headers.get("x-request-id") });
    }
    return answer;
  },
};
