/**
 * The entry of the Web service: its screens and /v1 on one address (docs/drafts/cloud-migration/contracts.md, §7 and §8.2). It
 * checks the browser's session at the relay, attaches the identity statement and the ID token of Cloud Run, and passes the
 * request on to the API. It logs nothing. Statements and the token stay in memory until shortly before they end.
 *
 * Only the handler is exported: every export of the main module is a way into a Worker.
 */
import type { WebSessions } from "../../proposal-worker/src/web-entrypoint";
import { forgetToken, idToken, serviceAccount, type ServiceAccount } from "./google-token";
import { Kept, type Answer, type Context } from "./kept";
import { route, type SignIn } from "./route";

type Relay = Pick<WebSessions, "code" | "verify" | "me" | "logout" | "identity">;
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
const refuse = (status: number, detail: string) => json(status, { detail });
const busy = () => refuse(503, "busy_try_again");

const SESSION = /(?:^|; *)__Host-cytellect-session=([A-Za-z0-9_-]{43})(?: *;|$)/;
const session = (request: Request) => SESSION.exec(request.headers.get("cookie") ?? "")?.[1] ?? null;
const cookie = (value: string, seconds: number) => ({
  "set-cookie": `__Host-cytellect-session=${value}; Max-Age=${seconds}; Path=/; Secure; HttpOnly; SameSite=Strict`,
});
/**
 * Written once, at the sign-in, for the 400 days that browsers allow at most. The relay ends the session 90 days after its last
 * use. A renewal could arrive after the answer to a sign-in in another tab and put the previous session in place of the new one.
 */
const signedIn = (value: string) => cookie(value, 400 * 24 * 60 * 60);
const signedOut = () => cookie("", 0);

/** Identity statements by the whole value of the session cookie, each used until a minute before it ends. */
const statements = new Kept<string | null>(500);

/** The statement for the API, or null when the session has ended. That answer is not kept. */
const identity = (relay: Relay, value: string, ctx: Context) => statements.get(value, async () => {
  const answer = await relay.identity(value);
  if ("statement" in answer) return { value: answer.statement, until: (answer.expires_at - 60) * 1000 };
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

const SIGN_IN_BYTES = 4096;

/** The text of a body of at most `limit` bytes, whatever its Content-Length says, or null. */
async function boundedText(body: Request["body"], limit: number): Promise<string | null> {
  const decoder = new TextDecoder();
  let text = "", bytes = 0;
  for await (const part of body ?? []) {
    bytes += part.byteLength;
    if (bytes > limit) return null;
    text += decoder.decode(part, { stream: true });
  }
  return text + decoder.decode();
}

function parseObject(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

/** The sign-in, which the relay answers. The cookie changes only as written here; while the relay does not answer, it stays. */
async function signIn(name: SignIn, request: Request, origin: string, relay: Relay, ctx: Context): Promise<Response> {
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
  if (request.headers.get("origin") !== origin || request.headers.get("x-cytellect-request") !== "1") {
    return refuse(403, "origin_or_csrf_invalid");
  }
  if (name === "logout") {
    if (!value) return json(204, null, signedOut());
    const { status, body } = await end(relay, value);
    return json(status, body, status === 204 ? signedOut() : {});
  }
  const text = await boundedText(request.body, SIGN_IN_BYTES);
  if (text === null) return refuse(413, "upload_body_limit");
  const input = parseObject(text);
  if (!input) return refuse(422, "invalid_request_parameters");
  const client = { ip: request.headers.get("cf-connecting-ip") ?? "" };
  if (name === "code") {
    // The name of the lab comes with a request for access.
    const asked = { email: input.email, lab: input.lab };
    const { status, body } = await relay.code(asked, client);
    return json(status, body);
  }
  // A right code brings no session to someone who has lost access since it was sent.
  const { status, body, session: created } = await relay.verify({ email: input.email, code: input.code }, client);
  // Whoever was signed in here before is so no longer. Their cookie is gone, so nobody could end that session later.
  if (created && value) ctx.waitUntil(end(relay, value).catch(() => undefined));
  return json(status, body, created ? signedIn(created) : {});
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
 * and changes nothing: its work would end up in the wrong laboratory.
 */
async function forwardAs(value: string, request: Request, path: string, relay: Relay, target: Api, ctx: Context): Promise<Response> {
  /** Null when the API has refused the statement. */
  const send = async (statement: string): Promise<Response | null> => {
    const answer = await forward(request, path, { "x-cytellect-identity": statement }, target, ctx);
    if (answer.status !== 401) return answer;
    await answer.body?.cancel();
    // A newer one that another request has fetched meanwhile stays.
    statements.forget(value, statement);
    return null;
  };
  const statement = await identity(relay, value, ctx);
  if (!statement) return refuse(401, "session_required");
  const meant = request.headers.get("x-cytellect-account");
  if (meant !== null && meant !== accountOf(statement)) return refuse(409, "account_changed");
  const answer = await send(statement);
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

async function handle(request: Request, env: Env, ctx: Context): Promise<Response> {
  const url = new URL(request.url), path = `${url.pathname}${url.search}`;
  const chosen = route(request.method, url.pathname, request.headers);
  if (chosen.to === "files") return env.ASSETS.fetch(request);
  if (chosen.to === "sign-in") return signIn(chosen.name, request, url.origin, env.RELAY, ctx);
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
  fetch: (request: Request, env: Env, ctx: Context) => handle(request, env, ctx).catch(busy),
};
