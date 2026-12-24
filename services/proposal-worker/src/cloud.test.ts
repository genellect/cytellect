/** Cloud access routes against real SQLite with every migration (requirements A1–A6, C1–C3, C5). */
import { afterEach, describe, expect, it, vi } from "vitest";
import { D1AuthStore } from "./auth-store";
import { ipBucket } from "./cloud";
import { handle, type Env } from "./index";
import { sha256 } from "./http";
import { configuredMailer, MailError, RESEND_ENDPOINT, type MailMessage, type Mailer } from "./mail";
import { D1Store, type D1Database } from "./store";
import { PageElement, openPage, sqliteDatabase } from "./test-support";
import { webCode, webMe } from "./web-sessions";

const ORIGIN = "https://api.example.test";
const OWNER = "owner@example.org";
const USER = "researcher@example.org";
const MODAL = "https://gpu.example.test";
const MODAL_TOKEN = "wk-test-proxy.ws-test-proxy";
const DRAFT = {
  recipe: "nuclear-intensity",
  channels: [{ token: "dapi", stain: "DAPI", role: "nuclear", reason: "核染色" }],
  metrics: [{ metric: "area", channel: null, region: "nucleus" }],
  statistics: { kind: "descriptive", test: null, omnibus: null, association: null, x: null, y: null },
  additional_analyses: [],
  figures: [{ kind: "field-distribution", metric: "area", channel: null, region: "nucleus", analysis_index: 0 }],
  missing_information: [],
  reference_ids: ["senft-2023"],
  rationale: "核面積の分布を視野ごとに示す。",
};
const CONTEXT = { protocol: "1.1.0", goal: "核面積", channels: [{ token: "dapi", stain: "DAPI", role: "nuclear" }], field_count: 2 };
const BASE_ENV: Env = {
  DB: undefined as never, OWNER_EMAIL: " Owner@Example.org ", ADMIN_SIGNING_KEY: "s".repeat(48),
  MODAL_URL: MODAL, MODAL_PROXY_TOKEN: MODAL_TOKEN, GPU_MONTHLY_SECONDS: "7200",
  OPENAI_API_KEY: "sk-test", OPENAI_MODEL: "gpt-6.1-sol", ADMIN_TOKEN: "admin-token-0123456789abcdef",
  MONTHLY_BUDGET_USD: "1", PRICE_INPUT_USD_PER_MTOK: "2", PRICE_OUTPUT_USD_PER_MTOK: "10",
  PRICE_CACHED_INPUT_USD_PER_MTOK: "0.10", PRICE_CACHE_WRITE_USD_PER_MTOK: "2.50",
};

class FakeMailer implements Mailer {
  sent: MailMessage[] = [];
  failing = false;
  async send(message: MailMessage) {
    if (this.failing) throw new MailError();
    this.sent.push(message);
  }
  to(address: string) { return this.sent.filter((message) => message.to === address); }
  code(address: string) { return /(\d{6})/.exec(this.to(address).at(-1)?.text ?? "")?.[1] ?? ""; }
  link() { return /(https:\/\/\S+\/v1\/admin\/approve\?t=\S+)/.exec(this.to(OWNER).at(-1)?.text ?? "")?.[1] ?? ""; }
}

type Upstream = (url: string, init: RequestInit) => Promise<Response>;

async function setup(env: Env = BASE_ENV, upstream?: Upstream) {
  const db = await sqliteDatabase();
  const auth = new D1AuthStore(db), store = new D1Store(db), mailer = new FakeMailer();
  const time = { now: Date.UTC(2026, 9, 15, 12), wall: 1_000_000 };
  const gpuCalls: { url: string; init: RequestInit; body: Uint8Array | null }[] = [];
  const gpuFetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const body = init?.body ? new Uint8Array(await new Response(init.body as BodyInit).arrayBuffer()) : null;
    gpuCalls.push({ url: String(input), init: init!, body });
    if (upstream) return upstream(String(input), init!);
    time.wall += 12_300;
    return new Response(body ? new Uint8Array([...body].reverse()) : "{\"status\":\"ok\"}", {
      status: 200, headers: { "content-type": body ? "application/octet-stream" : "application/json", "set-cookie": "upstream=1", "x-modal": "private" },
    });
  });
  const modelFetcher = vi.fn(async () => new Response(JSON.stringify({ status: "completed",
    output: [{ type: "message", content: [{ type: "output_text", text: JSON.stringify(DRAFT) }] }], usage: { input_tokens: 1000, output_tokens: 200 } })));
  let currentEnv = env;
  const call = (request: Request, mailerOverride: Mailer | null = mailer) => handle(request, currentEnv, store, {
    auth, mailer: mailerOverride, now: () => time.now, clock: () => time.wall, gpuFetcher, fetcher: modelFetcher,
  });
  const send = (method: string, path: string, body?: unknown, headers: Record<string, string> = {}) => call(new Request(`${ORIGIN}${path}`, {
    method, headers: { "cf-connecting-ip": "192.0.2.1", ...(body === undefined ? {} : { "content-type": "application/json" }), ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  }));
  const login = async (email: string, device_name = "lab-pc") => {
    expect(await (await send("POST", "/v1/auth/code", { email })).json()).toEqual({ state: "code_sent", retry_after_seconds: 60 });
    const response = await send("POST", "/v1/auth/verify", { email, code: mailer.code(email), device_name });
    expect(response.status).toBe(200);
    return (await response.json() as { device_token: string }).device_token;
  };
  const adminLogin = async () => {
    expect((await send("POST", "/v1/admin/session/code", { email: OWNER })).status).toBe(200);
    const response = await send("POST", "/v1/admin/session/verify", { email: OWNER, code: mailer.code(OWNER) });
    expect(response.status).toBe(204);
    return response.headers.get("set-cookie")!.split(";")[0];
  };
  const adminChange = async (cookie: string, body: unknown) =>
    send("POST", "/v1/admin/users", body, { cookie, origin: ORIGIN });
  const bearer = (value: string) => ({ authorization: `Bearer ${value}` });
  const requestState = async (request_token: unknown) =>
    (await (await send("POST", "/v1/auth/request", { request_token })).json() as { state: string }).state;
  const requestAccess = async (email: string) => {
    const body = await (await send("POST", "/v1/auth/code", { email })).json() as { state: string; request_token: string };
    expect(body.state).toBe("pending_approval");
    return body.request_token;
  };
  return {
    db, auth, store, mailer, time, gpuCalls, gpuFetcher, modelFetcher, call, send, login, adminLogin, adminChange, bearer,
    requestState, requestAccess,
    setEnv: (next: Env) => { currentEnv = next; },
  };
}

async function dump(db: D1Database) {
  const tables = ["users", "login_codes", "user_devices", "admin_sessions", "approval_links", "rate_limits", "user_usage",
    "reservations", "settlements", "proposal_requests", "device_usage", "devices", "invitations", "budget_notices"];
  const rows: Record<string, unknown> = {};
  for (const table of tables) rows[table] = (await db.prepare(`SELECT * FROM ${table}`).all()).results;
  return JSON.stringify(rows);
}

const proposal = (token: string) => new Request(`${ORIGIN}/v1/proposals`, {
  method: "POST", body: JSON.stringify({ context: CONTEXT }),
  headers: { "idempotency-key": crypto.randomUUID(), authorization: `Bearer ${token}` },
});

afterEach(() => vi.restoreAllMocks());

describe("e-mail code login", () => {
  it("issues a hashed 6-digit code to an allowed address and exchanges it once for a device token", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const sent = await t.send("POST", "/v1/auth/code", { email: "  Researcher@Example.ORG " });
    expect([sent.status, await sent.json()]).toEqual([200, { state: "code_sent", retry_after_seconds: 60 }]);
    const code = t.mailer.code(USER);
    expect(code).toMatch(/^\d{6}$/);
    expect(await dump(t.db)).not.toContain(code);
    const wrong = await t.send("POST", "/v1/auth/verify", { email: USER, code: code === "000000" ? "111111" : "000000" });
    expect([wrong.status, await wrong.json()]).toEqual([400, { error: "code_invalid", attempts_left: 4 }]);
    const verified = await t.send("POST", "/v1/auth/verify", { email: USER, code, device_name: "private-lab-pc-name" });
    expect(verified.status).toBe(200);
    const body = await verified.json() as { device_token: string; email: string; expires_at: string };
    expect(body.email).toBe(USER);
    expect(body.device_token).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(body.expires_at).toBe(new Date(t.time.now + 90 * 86_400_000).toISOString());
    const stored = await dump(t.db);
    expect(stored).not.toContain(body.device_token);
    expect(stored).not.toContain("private-lab-pc-name");
    const again = await t.send("POST", "/v1/auth/verify", { email: USER, code });
    expect([again.status, await again.json()]).toEqual([400, { error: "code_expired" }]);
    const status = await t.send("GET", "/v1/auth/status", undefined, t.bearer(body.device_token));
    expect([status.status, await status.json()]).toEqual([200, {
      state: "allowed", email: USER, limits: { gpu_seconds_month: 3600, proposal_usd_month: 5 },
      usage: { gpu_seconds: 0, proposal_usd: 0 }, resets_at: "2026-11-01T00:00:00.000Z",
    }]);
  });

  it("enforces the resend interval, the 10-minute expiry and five attempts", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    await t.send("POST", "/v1/auth/code", { email: USER });
    t.time.now += 30_000;
    const early = await t.send("POST", "/v1/auth/code", { email: USER });
    expect([early.status, await early.json()]).toEqual([429, { error: "rate_limited", retry_after_seconds: 30 }]);
    t.time.now += 10 * 60_000;
    const expired = await t.send("POST", "/v1/auth/verify", { email: USER, code: t.mailer.code(USER) });
    expect([expired.status, await expired.json()]).toEqual([400, { error: "code_expired" }]);

    await t.send("POST", "/v1/auth/code", { email: USER });
    const code = t.mailer.code(USER);
    const wrong = code === "123456" ? "654321" : "123456";
    const results = [];
    for (let index = 0; index < 5; index += 1) results.push(await (await t.send("POST", "/v1/auth/verify", { email: USER, code: wrong })).json());
    expect(results).toEqual([...[4, 3, 2, 1].map((left) => ({ error: "code_invalid", attempts_left: left })), { error: "too_many_attempts" }]);
    const voided = await t.send("POST", "/v1/auth/verify", { email: USER, code });
    expect([voided.status, await voided.json()]).toEqual([400, { error: "too_many_attempts" }]);
  });

  it("compares at most five candidates against one code when the requests arrive together", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    await t.send("POST", "/v1/auth/code", { email: USER });
    const code = t.mailer.code(USER);
    const wrong = code === "123456" ? "654321" : "123456";
    // Every request reads the code before any of them is counted: the read is held at a gate.
    const read = t.auth.code.bind(t.auth);
    const waiting: (() => void)[] = [];
    vi.spyOn(t.auth, "code").mockImplementation(async (email, purpose) => {
      const row = await read(email, purpose);
      // Only each request's first read is held; a later re-read passes.
      if (waiting.length < 6) await new Promise<void>((release) => waiting.push(release));
      return row;
    });
    const arrived = async (count: number) => { while (waiting.length < count) await new Promise((next) => setTimeout(next, 1)); };
    const guesses = Array.from({ length: 5 }, () => t.send("POST", "/v1/auth/verify", { email: USER, code: wrong }));
    await arrived(5);
    const correct = t.send("POST", "/v1/auth/verify", { email: USER, code });
    await arrived(6);
    for (const release of waiting.slice(0, 5)) release();
    const refused = await Promise.all(guesses.map(async (guess) => (await guess).status));
    expect(refused).toEqual([400, 400, 400, 400, 400]);
    waiting[5]();
    const late = await correct;
    expect([late.status, await late.json()]).toEqual([400, { error: "too_many_attempts" }]);
    expect((await read(USER, "device"))?.attempts).toBe(5);
  });

  it("accepts the right code on the fifth attempt and never a sixth", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    await t.send("POST", "/v1/auth/code", { email: USER });
    const code = t.mailer.code(USER);
    const wrong = code === "123456" ? "654321" : "123456";
    for (let index = 0; index < 4; index += 1) await t.send("POST", "/v1/auth/verify", { email: USER, code: wrong });
    expect((await t.send("POST", "/v1/auth/verify", { email: USER, code })).status).toBe(200);
  });

  it("never sends a code to an address the owner has not allowed, and asks the owner once", async () => {
    const t = await setup();
    const stranger = "new.person@example.org";
    const tokens: string[] = [];
    for (let index = 0; index < 2; index += 1) {
      const response = await t.send("POST", "/v1/auth/code", { email: stranger });
      const body = await response.json() as { state: string; request_token: string };
      expect([response.status, Object.keys(body).sort(), body.state]).toEqual([200, ["request_token", "state"], "pending_approval"]);
      expect(body.request_token).toMatch(/^[A-Za-z0-9_-]{43}$/);
      tokens.push(body.request_token);
      t.time.now += 61_000;
    }
    expect(tokens[0]).not.toBe(tokens[1]);
    const stored = await dump(t.db);
    for (const value of tokens) expect(stored).not.toContain(value);
    expect(t.mailer.to(stranger)).toEqual([]);
    expect(t.mailer.to(OWNER)).toHaveLength(1);
    expect(t.mailer.to(OWNER)[0].text).toContain(stranger);
    expect(t.mailer.link()).toContain(`${ORIGIN}/v1/admin/approve?t=`);
    expect((await t.db.prepare("SELECT COUNT(*) AS n FROM login_codes").first())).toEqual({ n: 0 });
    const verify = await t.send("POST", "/v1/auth/verify", { email: stranger, code: "123456" });
    expect([verify.status, await verify.json()]).toEqual([400, { error: "code_expired" }]);
    for (const value of tokens) expect(await t.requestState(value)).toBe("pending_approval");
    // Unknown, malformed and missing tokens reveal nothing.
    for (const value of ["x".repeat(43), "short", 42, undefined]) expect(await t.requestState(value)).toBe("none");
    // The address is no longer accepted in the URL.
    expect((await t.send("GET", `/v1/auth/request?email=${encodeURIComponent(stranger)}`)).status).toBe(405);
    // Tokens expire after 14 days.
    t.time.now += 14 * 86_400_000;
    expect(await t.requestState(tokens[1])).toBe("none");
  });

  it("approves through the signed one-time link, notifies the requester and then allows login", async () => {
    const t = await setup();
    const requestToken = await t.requestAccess(USER);
    const link = new URL(t.mailer.link());
    const page = await t.call(new Request(link));
    expect(page.status).toBe(200);
    expect(page.headers.get("content-security-policy")).toContain("default-src 'none'");
    expect(page.headers.get("referrer-policy")).toBe("no-referrer");
    const html = await page.text();
    expect(html).toContain(USER);
    expect(html.match(/<button[^>]*>[^<]*/g)).toEqual(['<button class="main">承認']);
    // Following the link (for example by a mail scanner) does not approve.
    expect(await t.requestState(requestToken)).toBe("pending_approval");
    const token = link.searchParams.get("t")!;
    const tampered = token.slice(0, -1) + (token.endsWith("0") ? "1" : "0");
    const form = (value: string) => t.call(new Request(`${ORIGIN}/v1/admin/approve`, {
      method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" }, body: new URLSearchParams({ t: value }).toString(),
    }));
    expect((await form(tampered)).status).toBe(400);
    const approved = await form(token);
    expect(approved.status).toBe(200);
    expect(await approved.text()).toContain("承認しました");
    expect(t.mailer.to(USER).at(-1)?.text).toContain("利用できるようになりました");
    expect((await form(token)).status).toBe(400);
    expect((await t.call(new Request(link))).status).toBe(400);
    expect(await t.requestState(requestToken)).toBe("allowed");
    expect(await t.login(USER)).toMatch(/^[A-Za-z0-9_-]{43}$/);
  });

  it("expires approval links after seven days and keeps a revoked user from being re-approved by an old link", async () => {
    const t = await setup();
    await t.send("POST", "/v1/auth/code", { email: USER });
    const first = t.mailer.link();
    t.time.now += 7 * 86_400_000;
    expect((await t.call(new Request(first))).status).toBe(400);
    t.time.now += 61_000;
    const requestToken = await t.requestAccess(USER);
    const second = new URL(t.mailer.link());
    expect(second.href).not.toBe(first);
    const cookie = await t.adminLogin();
    await t.adminChange(cookie, { email: USER, action: "revoke" });
    const response = await t.call(new Request(`${ORIGIN}/v1/admin/approve`, {
      method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ t: second.searchParams.get("t")! }).toString(),
    }));
    expect(response.status).toBe(409);
    expect(await t.requestState(requestToken)).toBe("revoked");
  });

  it("expires a device after 90 days unused, extends it on use and logs out", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    t.time.now += 80 * 86_400_000;
    expect((await t.send("GET", "/v1/auth/status", undefined, t.bearer(device))).status).toBe(200);
    t.time.now += 80 * 86_400_000;
    expect((await t.send("GET", "/v1/auth/status", undefined, t.bearer(device))).status).toBe(200);
    t.time.now += 91 * 86_400_000;
    const expired = await t.send("GET", "/v1/auth/status", undefined, t.bearer(device));
    expect([expired.status, await expired.json()]).toEqual([401, { error: "auth_required" }]);
    const fresh = await t.login(USER);
    expect((await t.send("POST", "/v1/auth/logout", undefined, t.bearer(fresh))).status).toBe(204);
    expect((await t.send("GET", "/v1/auth/status", undefined, t.bearer(fresh))).status).toBe(401);
    expect((await t.send("GET", "/v1/auth/status")).status).toBe(401);
  });

  it("fails closed without a mail sender or when sending fails, and never logs codes", async () => {
    const t = await setup();
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name));
    await t.auth.allow(USER, t.time.now);
    const unconfigured = await t.call(new Request(`${ORIGIN}/v1/auth/code`, { method: "POST", body: JSON.stringify({ email: USER }) }), null);
    expect([unconfigured.status, await unconfigured.json()]).toEqual([503, { error: "mail_unavailable" }]);
    t.mailer.failing = true;
    const failed = await t.send("POST", "/v1/auth/code", { email: USER });
    expect([failed.status, await failed.json()]).toEqual([502, { error: "mail_failed" }]);
    expect(await t.db.prepare("SELECT COUNT(*) AS n FROM login_codes").first()).toEqual({ n: 0 });
    t.mailer.failing = false;
    // A failed send does not start the resend interval.
    expect((await t.send("POST", "/v1/auth/code", { email: USER })).status).toBe(200);
    for (const spy of logs) expect(spy).not.toHaveBeenCalled();
    expect(configuredMailer({ MAIL_FROM: "Cytellect <noreply@mail.example.org>" })).toBeNull();
    expect(configuredMailer({ RESEND_API_KEY: "re_test", MAIL_FROM: "" })).toBeNull();
  });

  it("rate-limits code requests per IP and per address", async () => {
    const t = await setup();
    for (let index = 0; index < 6; index += 1) {
      expect((await t.send("POST", "/v1/auth/code", { email: USER }, { "cf-connecting-ip": "198.51.100.7" })).status).toBe(200);
    }
    const perEmail = await t.send("POST", "/v1/auth/code", { email: USER }, { "cf-connecting-ip": "198.51.100.8" });
    expect(perEmail.status).toBe(429);
    expect((await perEmail.json() as { error: string; retry_after_seconds: number })).toMatchObject({ error: "rate_limited" });
    for (let index = 0; index < 14; index += 1) {
      await t.send("POST", "/v1/auth/code", { email: `person${index}@example.org` }, { "cf-connecting-ip": "198.51.100.7" });
    }
    const perIp = await t.send("POST", "/v1/auth/code", { email: "late@example.org" }, { "cf-connecting-ip": "198.51.100.7" });
    expect(perIp.status).toBe(429);
    expect(await dump(t.db)).not.toContain("198.51.100");
    t.time.now += 3_600_000;
    expect((await t.send("POST", "/v1/auth/code", { email: "late@example.org" }, { "cf-connecting-ip": "198.51.100.7" })).status).toBe(200);
  });

  it("serves the admin page and its APIs only on ADMIN_ORIGIN and links approvals there", async () => {
    const other = "https://cytellect-proposal.example.workers.dev";
    const t = await setup({ ...BASE_ENV, ADMIN_ORIGIN: ORIGIN });
    const at = (origin: string, path: string, init?: RequestInit) => t.call(new Request(`${origin}${path}`, init));
    const post = (origin: string, path: string, body: unknown) => at(origin, path, {
      method: "POST", headers: { "content-type": "application/json", origin }, body: JSON.stringify(body),
    });
    // Another origin of the same Worker answers 404 for every admin path and sends nothing.
    expect((await at(other, "/admin")).status).toBe(404);
    expect((await post(other, "/v1/admin/session/code", { email: OWNER })).status).toBe(404);
    expect((await post(other, "/v1/admin/session/verify", { email: OWNER, code: "000000" })).status).toBe(404);
    expect((await at(other, "/v1/admin/users")).status).toBe(404);
    expect((await at(other, "/v1/admin/approve?t=x")).status).toBe(404);
    // The legacy invitation route, which index.ts serves, is closed the same way.
    const invite = (origin: string) => at(origin, "/v1/admin/invitations", { method: "POST", headers: { authorization: `Bearer ${BASE_ENV.ADMIN_TOKEN}` } });
    expect((await invite(other)).status).toBe(404);
    expect((await invite(ORIGIN)).status).toBe(201);
    expect(t.mailer.to(OWNER)).toEqual([]);
    // Login itself still works on any origin, and an access request made through the
    // other origin links the owner to the admin origin.
    const response = await post(other, "/v1/auth/code", { email: USER });
    expect((await response.json() as { state: string }).state).toBe("pending_approval");
    expect(t.mailer.link().startsWith(`${ORIGIN}/v1/admin/approve?t=`)).toBe(true);
    expect(t.mailer.to(OWNER)[0].text).toContain(`${ORIGIN}/admin`);
    expect(t.mailer.to(OWNER)[0].text).not.toContain(other);
    // The admin origin itself works as before.
    expect((await at(ORIGIN, "/admin")).status).toBe(200);
    expect(await t.adminLogin()).toBeTruthy();
  });

  it("closes the admin paths when ADMIN_ORIGIN is malformed", async () => {
    for (const value of ["api.example.test", "http://api.example.test", "https://api.example.test/admin"]) {
      const t = await setup({ ...BASE_ENV, ADMIN_ORIGIN: value });
      const response = await t.call(new Request(`${ORIGIN}/admin`));
      expect([value, response.status, await response.json()]).toEqual([value, 503, { error: "admin_origin_invalid" }]);
      expect((await t.send("POST", "/v1/auth/code", { email: OWNER })).status).toBe(200);
    }
  });

  it("closes login without the owner address or signing key", async () => {
    const t = await setup({ ...BASE_ENV, ADMIN_SIGNING_KEY: "short" });
    const response = await t.send("POST", "/v1/auth/code", { email: USER });
    expect([response.status, await response.json()]).toEqual([503, { error: "auth_unavailable" }]);
    expect((await t.send("POST", "/v1/auth/code", {})).status).toBe(503);
    expect(t.mailer.sent).toEqual([]);
  });
});

describe("revocation", () => {
  it("immediately blocks status, the GPU gateway and proposals on every device", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const first = await t.login(USER);
    t.time.now += 61_000;
    const second = await t.login(USER);
    expect((await t.call(proposal(first))).status).toBe(200);
    const cookie = await t.adminLogin();
    expect((await t.adminChange(cookie, { email: USER, action: "revoke" })).status).toBe(200);
    for (const device of [first, second]) {
      const status = await t.send("GET", "/v1/auth/status", undefined, t.bearer(device));
      expect([status.status, await status.json()]).toEqual([403, { error: "revoked" }]);
      const gpu = await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device));
      expect([gpu.status, await gpu.json()]).toEqual([403, { error: "revoked" }]);
      const denied = await t.call(proposal(device));
      expect([denied.status, await denied.json()]).toEqual([403, { code: "revoked" }]);
    }
    expect(t.gpuFetcher).not.toHaveBeenCalled();
    expect(t.modelFetcher).toHaveBeenCalledTimes(1);
    expect(await (await t.send("POST", "/v1/auth/code", { email: USER })).json()).toEqual({ state: "revoked" });
    expect((await t.auth.user(USER))?.state).toBe("revoked");
    // Re-allowing requires a new login: revoked devices stay revoked.
    await t.adminChange(cookie, { email: USER, action: "allow" });
    expect((await t.send("GET", "/v1/auth/status", undefined, t.bearer(first))).status).toBe(401);
  });
});

describe("GPU gateway", () => {
  it("streams the body to Modal with the Worker's key and returns the response unchanged", async () => {
    const t = await setup();
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name));
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    const payload = new TextEncoder().encode("PRIVATE-PIXELS-0123456789");
    const response = await t.call(new Request(`${ORIGIN}/v1/cellpose/v1/cellpose`, {
      method: "POST", body: payload,
      headers: { ...t.bearer(device), "content-type": "application/octet-stream", accept: "application/octet-stream",
        "content-length": String(payload.length), "x-cytellect-secret": "client-secret", cookie: "private=1" },
    }));
    expect(response.status).toBe(200);
    expect(new Uint8Array(await response.arrayBuffer())).toEqual(new Uint8Array([...payload].reverse()));
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(response.headers.get("x-modal")).toBeNull();
    expect(response.headers.get("cache-control")).toBe("no-store");
    const [forwarded] = t.gpuCalls;
    expect(forwarded.url).toBe(`${MODAL}/v1/cellpose`);
    expect(forwarded.body).toEqual(payload);
    const headers = new Headers(forwarded.init.headers);
    expect(headers.get("authorization")).toBe(`Bearer ${MODAL_TOKEN}`);
    expect(headers.get("content-length")).toBe(String(payload.length));
    expect(headers.get("content-type")).toBe("application/octet-stream");
    expect(headers.get("x-cytellect-secret")).toBeNull();
    expect(headers.get("cookie")).toBeNull();
    expect(forwarded.init.redirect).toBe("manual");
    // 12.3 s of wall time counts as 13 GPU seconds.
    const status = await (await t.send("GET", "/v1/auth/status", undefined, t.bearer(device))).json() as { usage: { gpu_seconds: number } };
    expect(status.usage.gpu_seconds).toBe(13);
    const health = await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device));
    expect([health.status, await health.json()]).toEqual([200, { status: "ok" }]);
    expect(t.gpuCalls[1].url).toBe(`${MODAL}/health`);
    expect(t.gpuCalls[1].init.method).toBe("GET");
    const stored = await dump(t.db);
    expect(stored).not.toContain("PRIVATE-PIXELS");
    expect(stored).not.toContain(MODAL_TOKEN);
    for (const spy of logs) expect(spy).not.toHaveBeenCalled();
  });

  it("passes an upstream 503 through unchanged so the client can retry", async () => {
    const t = await setup(BASE_ENV, async () => new Response("{\"error\":\"starting\"}", {
      status: 503, headers: { "content-type": "application/json", "retry-after": "5" },
    }));
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    const response = await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device));
    expect(response.status).toBe(503);
    expect(response.headers.get("retry-after")).toBe("5");
    expect(await response.text()).toBe("{\"error\":\"starting\"}");
  });

  it("requires a user token, a known route and a configured upstream before any GPU call", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    const legacy = await (await t.call(new Request(`${ORIGIN}/v1/admin/invitations`, { method: "POST", headers: t.bearer(BASE_ENV.ADMIN_TOKEN!) }))).json() as { invitation: string };
    const redeemed = await (await t.call(new Request(`${ORIGIN}/v1/devices`, { method: "POST", body: JSON.stringify(legacy) }))).json() as { device_token: string };
    expect((await t.send("GET", "/v1/cellpose/health")).status).toBe(401);
    expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(redeemed.device_token))).status).toBe(401);
    expect((await t.send("GET", "/v1/cellpose/other", undefined, t.bearer(device))).status).toBe(404);
    expect((await t.send("GET", "/v1/cellpose/v1/cellpose", undefined, t.bearer(device))).status).toBe(405);
    const noLength = await t.call(new Request(`${ORIGIN}/v1/cellpose/v1/cellpose`, {
      method: "POST", headers: t.bearer(device), body: new ReadableStream({ start(c) { c.enqueue(new Uint8Array([1])); c.close(); } }),
      duplex: "half",
    } as RequestInit));
    expect(noLength.status).toBe(411);
    t.setEnv({ ...BASE_ENV, MODAL_URL: "http://gpu.example.test" });
    expect(await (await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).json()).toEqual({ error: "gpu_service_disabled" });
    t.setEnv({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "" });
    expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(503);
    expect(t.gpuFetcher).not.toHaveBeenCalled();
  });

  it("stops at the user's monthly limit and at the global monthly cap", async () => {
    const t = await setup({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "320" });
    await t.auth.allow(USER, t.time.now);
    await t.auth.allow("second@example.org", t.time.now);
    const device = await t.login(USER);
    const other = await t.login("second@example.org");
    const cookie = await t.adminLogin();
    expect((await t.adminChange(cookie, { email: USER, action: "limits", gpu_seconds_month: 10, proposal_usd_month: null })).status).toBe(200);
    expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(200);
    const over = await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device));
    expect([over.status, await over.json()]).toEqual([429, { error: "quota_exceeded", resets_at: "2026-11-01T00:00:00.000Z", scope: "user" }]);
    expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(other))).status).toBe(200);
    const global = await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(other));
    expect([global.status, await global.json()]).toMatchObject([429, { error: "quota_exceeded", scope: "global" }]);
    expect(t.gpuFetcher).toHaveBeenCalledTimes(2);
    // Usage resets with the UTC calendar month.
    t.time.now = Date.UTC(2026, 10, 1);
    expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(200);
  });
});

describe("proposals with user-bound tokens", () => {
  it("accepts the login token, counts cost against the user and enforces the user's limit", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    const response = await t.call(proposal(device));
    expect(response.status).toBe(200);
    expect((await response.json() as { draft: unknown }).draft).toEqual(DRAFT);
    const status = await (await t.send("GET", "/v1/auth/status", undefined, t.bearer(device))).json() as { usage: { proposal_usd: number } };
    expect(status.usage.proposal_usd).toBeCloseTo((1000 * 2.5 + 200 * 10) / 1e6);
    const cookie = await t.adminLogin();
    await t.adminChange(cookie, { email: USER, action: "limits", gpu_seconds_month: null, proposal_usd_month: 0.001 });
    const limited = await t.call(proposal(device));
    expect([limited.status, await limited.json()]).toEqual([429, { code: "quota_exceeded", resets_at: "2026-11-01T00:00:00.000Z" }]);
    expect(t.modelFetcher).toHaveBeenCalledTimes(1);
    expect(await dump(t.db)).not.toContain("核面積");
  });

  it("limits invitation redemption per client address and stays closed without a limiter", async () => {
    const t = await setup();
    const redeem = (ip: string, invitation = "x".repeat(40)) => t.call(new Request(`${ORIGIN}/v1/devices`, {
      method: "POST", headers: { "cf-connecting-ip": ip }, body: JSON.stringify({ invitation }),
    }));
    for (let index = 0; index < 10; index += 1) expect((await redeem("192.0.2.1")).status).toBe(403);
    const invited = await (await t.call(new Request(`${ORIGIN}/v1/admin/invitations`, { method: "POST", headers: t.bearer(BASE_ENV.ADMIN_TOKEN!) }))).json() as { invitation: string };
    const blocked = await redeem("192.0.2.1", invited.invitation);
    expect([blocked.status, await blocked.json()]).toEqual([429, { error: "rate_limited", retry_after_seconds: 3600 }]);
    // The refused request did not use the invitation; another address is not affected.
    expect((await redeem("198.51.100.7", invited.invitation)).status).toBe(201);
    t.time.now += 3_600_000;
    expect((await redeem("192.0.2.1")).status).toBe(403);

    // An invitation-only installation (no e-mail login configured) keeps redeeming, under the same limit.
    t.setEnv({ ...BASE_ENV, OWNER_EMAIL: "", ADMIN_SIGNING_KEY: undefined });
    const issued = await (await t.call(new Request(`${ORIGIN}/v1/admin/invitations`, { method: "POST", headers: t.bearer(BASE_ENV.ADMIN_TOKEN!) }))).json() as { invitation: string };
    expect((await redeem("203.0.113.9", issued.invitation)).status).toBe(201);
    for (let index = 0; index < 9; index += 1) expect((await redeem("203.0.113.9")).status).toBe(403);
    expect((await redeem("203.0.113.9")).status).toBe(429);

    t.setEnv({ ...BASE_ENV, OWNER_EMAIL: "", ADMIN_SIGNING_KEY: undefined, ADMIN_TOKEN: undefined });
    const closed = await redeem("203.0.113.10");
    expect([closed.status, await closed.json()]).toEqual([503, { error: "auth_unavailable" }]);
    expect((await handle(new Request(`${ORIGIN}/v1/devices`, { method: "POST", body: "{}" }), BASE_ENV, t.store)).status).toBe(503);
  });

  it("closes the invitation flow and its tokens when the migration flag is off", async () => {
    const t = await setup();
    const invited = await (await t.call(new Request(`${ORIGIN}/v1/admin/invitations`, { method: "POST", headers: t.bearer(BASE_ENV.ADMIN_TOKEN!) }))).json() as { invitation: string };
    const { device_token } = await (await t.call(new Request(`${ORIGIN}/v1/devices`, { method: "POST", body: JSON.stringify(invited) }))).json() as { device_token: string };
    expect((await t.call(proposal(device_token))).status).toBe(200);
    t.setEnv({ ...BASE_ENV, LEGACY_INVITATIONS: "false" });
    expect((await t.call(proposal(device_token))).status).toBe(401);
    expect((await t.call(new Request(`${ORIGIN}/v1/admin/invitations`, { method: "POST", headers: t.bearer(BASE_ENV.ADMIN_TOKEN!) }))).status).toBe(404);
  });
});

describe("admin page", () => {
  it("serves a script-nonce page and authenticates only the owner address", async () => {
    const t = await setup();
    const page = await t.send("GET", "/admin");
    expect(page.status).toBe(200);
    const csp = page.headers.get("content-security-policy")!;
    const nonce = /script-src 'nonce-([^']+)'/.exec(csp)?.[1];
    expect(await page.text()).toContain(`<script nonce="${nonce}">`);
    expect((await t.send("GET", "/v1/admin/users")).status).toBe(401);
    await t.auth.allow(USER, t.time.now);
    const intruder = await t.send("POST", "/v1/admin/session/code", { email: USER });
    expect([intruder.status, await intruder.json()]).toEqual([200, { state: "code_sent", retry_after_seconds: 60 }]);
    expect(t.mailer.to(USER)).toEqual([]);
    const userCode = await t.send("POST", "/v1/admin/session/verify", { email: USER, code: "123456" });
    expect(userCode.status).toBe(400);
    // An installation token is not an admin credential.
    const device = await t.login(USER);
    expect((await t.send("GET", "/v1/admin/users", undefined, t.bearer(device))).status).toBe(401);
    // A device login code cannot open the admin page either.
    await t.send("POST", "/v1/auth/code", { email: OWNER });
    expect((await t.send("POST", "/v1/admin/session/verify", { email: OWNER, code: t.mailer.code(OWNER) })).status).toBe(400);
    t.time.now += 61_000;
    const cookie = await t.adminLogin();
    expect(cookie).toMatch(/^__Host-cytellect_admin=[A-Za-z0-9_-]{43}$/);
    const listing = await t.send("GET", "/v1/admin/users", undefined, { cookie });
    expect(listing.status).toBe(200);
    const data = await listing.json() as { owner: string; users: { email: string; state: string; limits: unknown; usage: unknown }[] };
    expect(data.owner).toBe(OWNER);
    expect(data.users.find((user) => user.email === USER)).toMatchObject({
      state: "allowed", limits: { gpu_seconds_month: 3600, proposal_usd_month: 5, custom: false }, usage: { gpu_seconds: 0, proposal_usd: 0 },
    });
    const owner = await t.adminChange(cookie, { email: OWNER, action: "revoke" });
    expect([owner.status, await owner.json()]).toEqual([400, { error: "owner_cannot_be_revoked" }]);
    // Changing the owner address invalidates existing admin sessions.
    t.setEnv({ ...BASE_ENV, OWNER_EMAIL: "next-owner@example.org" });
    expect((await t.send("GET", "/v1/admin/users", undefined, { cookie })).status).toBe(401);
  });

  it("shows the month's proposal spending against the budget, per model and per legacy device", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const bound = await t.login(USER);
    const invited = await (await t.call(new Request(`${ORIGIN}/v1/admin/invitations`, { method: "POST", headers: t.bearer(BASE_ENV.ADMIN_TOKEN!) }))).json() as { invitation: string };
    const { device_token: legacy } = await (await t.call(new Request(`${ORIGIN}/v1/devices`, { method: "POST", body: JSON.stringify(invited) }))).json() as { device_token: string };
    for (const token of [bound, legacy, legacy]) expect((await t.call(proposal(token))).status).toBe(200);
    await t.store.reserve("in-flight", "2026-10", 0.25, 1, t.time.now);
    const cookie = await t.adminLogin();
    const data = await (await t.send("GET", "/v1/admin/users", undefined, { cookie })).json() as { proposals: Record<string, unknown> };
    const spent = (1000 * 2.5 + 200 * 10) / 1e6;
    const legacyHash = await sha256(legacy);
    expect(data.proposals).toEqual({
      budget_usd: 1, spent_usd: expect.closeTo(3 * spent), held_usd: 0.25, percent: Math.round((3 * spent + 0.25) * 1000) / 10,
      settled_requests: 3, settled_calls: 3,
      models: [{ model: "gpt-6.1-sol", requests: 3, calls: 3, spent_usd: expect.closeTo(3 * spent) }],
      // Only legacy (invitation) devices, by the first 8 characters of their hash and their registration time.
      legacy_devices: [{ device: legacyHash.slice(0, 8), created_at: "2026-10-15T12:00:00.000Z", spent_usd: expect.closeTo(2 * spent), held_usd: 0, requests: 2 }],
      notices_configured: true,
    });
    expect(JSON.stringify(data.proposals)).not.toContain(legacyHash);
    expect(JSON.stringify(data.proposals)).not.toContain(await sha256(bound));
    const unconfigured = await (await t.call(new Request(`${ORIGIN}/v1/admin/users`, { headers: { cookie } }), null)).json() as { proposals: { notices_configured: boolean } };
    expect(unconfigured.proposals.notices_configured).toBe(false);
    // Without a valid budget the percentage is not given.
    t.setEnv({ ...BASE_ENV, MONTHLY_BUDGET_USD: "" });
    expect((await (await t.send("GET", "/v1/admin/users", undefined, { cookie })).json() as { proposals: unknown }).proposals)
      .toMatchObject({ budget_usd: 0, percent: null });
    const page = await (await t.send("GET", "/admin")).text();
    for (const id of ["cost-ai", "cost-notice", "models", "devices"]) expect(page).toContain(`id="${id}"`);
  });

  it("undoes a revocation: access as it was, or the request as it was, but no earlier login", async () => {
    const t = await setup(), cookie = await t.adminLogin();
    const change = async (body: unknown) => { const response = await t.adminChange(cookie, body); return [response.status, await response.json()]; };
    await t.auth.allow(USER, t.time.now);
    await t.auth.setLimits(USER, 600, 2);
    const device = await t.login(USER), before = await t.auth.user(USER);
    const refused = [409, { error: "not_revoked" }];
    for (const email of [USER, "unknown@example.org"]) expect(await change({ email, action: "restore" })).toEqual(refused);
    await change({ email: USER, action: "revoke" });
    expect(await change({ email: USER, action: "restore" })).toEqual([200, { email: USER, state: "allowed", notified: true }]);
    expect(await t.auth.user(USER)).toEqual(before);
    expect((await t.send("GET", "/v1/auth/status", undefined, t.bearer(device))).status).toBe(401);
    // A request that was declined waits again; being asked twice for an answer is not an approval.
    const requested = await t.requestAccess("asked@example.org"), mails = t.mailer.sent.length;
    await change({ email: "asked@example.org", action: "revoke" });
    expect(await change({ email: "asked@example.org", action: "restore" })).toEqual([200, { email: "asked@example.org", state: "pending" }]);
    expect([await t.requestState(requested), t.mailer.sent.length]).toEqual(["pending_approval", mails]);
  });

  it("refuses cross-site and form submissions, pre-registers and logs out", async () => {
    const t = await setup();
    const cookie = await t.adminLogin();
    const crossSite = await t.send("POST", "/v1/admin/users", { email: USER, action: "allow" }, { cookie, origin: "https://attacker.example" });
    expect(crossSite.status).toBe(403);
    const form = await t.call(new Request(`${ORIGIN}/v1/admin/users`, {
      method: "POST", headers: { cookie, "content-type": "application/x-www-form-urlencoded" }, body: "email=x%40example.org&action=allow",
    }));
    expect(form.status).toBe(403);
    expect(await t.auth.user(USER)).toBeNull();
    const allowed = await t.adminChange(cookie, { email: " Researcher@Example.org", action: "allow" });
    expect([allowed.status, await allowed.json()]).toEqual([200, { email: USER, state: "allowed", notified: true }]);
    expect(t.mailer.to(USER).at(-1)?.subject).toContain("利用できるようになりました");
    expect((await t.adminChange(cookie, { email: USER, action: "limits", gpu_seconds_month: -1 })).status).toBe(400);
    expect((await t.adminChange(cookie, { email: "unknown@example.org", action: "limits", gpu_seconds_month: 60 })).status).toBe(404);
    // Someone who may use it already is told nothing, and nothing says that a mail failed.
    expect(await (await t.adminChange(cookie, { email: USER, action: "allow" })).json()).toEqual({ email: USER, state: "allowed" });
    expect((await t.send("POST", "/v1/admin/session/logout", {}, { cookie, origin: ORIGIN })).status).toBe(204);
    expect((await t.send("GET", "/v1/admin/users", undefined, { cookie })).status).toBe(401);
  });
});

describe("labs on the admin page", () => {
  const PI = "pi@example.org", STUDENT = "student@example.org", APP = "https://app.example.test";
  const LAB_ENV: Env = { ...BASE_ENV, ADMIN_ORIGIN: ORIGIN, WEB_APP_ORIGIN: APP, WEB_ENVIRONMENT: "staging" };
  /** The value of a session cookie. */
  const sessionOf = (letter: string) => letter.repeat(43);
  interface Listing {
    month: string; waiting: { email: string; lab: string; same_labs: string[]; requested_at: string }[];
    labs: { id: string; name: string; state: string; created_at: string; limit_usd: number | null; usage_usd: number; requests: number; members: { email: string; role: string; joined_at: string }[] }[];
  }

  async function labSetup(env: Env = LAB_ENV) {
    const t = await setup(env), headers = { cookie: await t.adminLogin(), origin: ORIGIN };
    const change = async (body: unknown) => {
      const response = await t.send("POST", "/v1/admin/labs", body, headers);
      return { status: response.status, body: await response.json() as { lab?: string; notified?: boolean; error?: string } };
    };
    const list = async () => await (await t.send("GET", "/v1/admin/labs", undefined, headers)).json() as Listing;
    const rows = async (sql: string, ...values: unknown[]) => (await t.db.prepare(sql).bind(...values).all()).results;
    const create = async (name: string, email: string) => {
      const { status, body } = await change({ action: "create", name, email });
      expect(status).toBe(200);
      return body.lab!;
    };
    const add = (lab: string, email: string) => change({ action: "add_member", lab, email });
    const remove = (lab: string, email: string) => change({ action: "remove_member", lab, email });
    /** A role that this page does not give. */
    const setRole = (email: string, role: string) => rows("UPDATE lab_members SET role = ? WHERE user_id = (SELECT id FROM users WHERE email = ?) RETURNING role", role, email);
    // The Web app's sign-in on the same database.
    const web = () => ({ env, auth: t.auth, mailer: t.mailer, now: t.time.now, clock: () => t.time.wall, gpuFetcher: t.gpuFetcher, environment: "staging", signingKey: undefined });
    const ask = async (email: string, lab = "申請した研究室") => (await webCode(web(), { email, lab }, { ip: "198.51.100.1" })).body.state;
    /** A browser signed in as the person, whether or not they are in a lab at this moment. */
    const browser = async (email: string, letter: string) => {
      const [{ id }] = await rows("SELECT id FROM users WHERE email = ?", email);
      await t.auth.addWebSession(await sha256(sessionOf(letter)), id as string, t.time.now, t.time.now + 90 * 86_400_000);
    };
    const signedIn = async (letter: string) => (await webMe(web(), sessionOf(letter))).status === 200;
    const requests = () => t.mailer.to(OWNER).filter((mail) => mail.subject === "Cytellect の Web アプリの利用申請").map((mail) => mail.text.split(" ")[0]);
    /** Everything these actions may write. */
    const stored = async () => JSON.stringify([await rows("SELECT * FROM users ORDER BY email"), await rows("SELECT * FROM labs ORDER BY id"), await rows("SELECT * FROM lab_members ORDER BY lab_id, user_id"), await rows("SELECT * FROM web_sessions")]);
    return { ...t, headers, change, list, rows, create, add, remove, setRole, ask, browser, signedIn, requests, stored };
  }

  it("lists every lab with the month's AI use and its current members, and who waits for a lab", async () => {
    const t = await labSetup(), at = new Date(t.time.now).toISOString();
    expect(await t.list()).toEqual({ month: "2026-10", labs: [], waiting: [] });
    await t.ask("later@example.org", " 研究室 C ");
    const lab = await t.create("  研究室 A ", PI), closed = await t.create("研究室 B", "old@example.org");
    await t.add(lab, STUDENT);
    await t.add(lab, "manager@example.org");
    await t.setRole("manager@example.org", "admin");
    await t.change({ action: "close", lab: closed });
    await t.change({ action: "limits", lab, limit_usd: 2.5 });
    // Settled cost and what requests in flight still hold, of this month and this lab only.
    await t.rows("INSERT INTO lab_ai_usage (lab_id, month, proposal_usd, requests) VALUES (?1, '2026-10', 1.25, 7), (?1, '2026-09', 9, 9), ('another', '2026-10', 9, 9) RETURNING lab_id", lab);
    await t.rows("INSERT INTO reservations (id, month, amount_usd, created_at, lab_id) VALUES ('a', '2026-10', 0.5, 1, ?1), ('b', '2026-09', 9, 1, ?1), ('c', '2026-10', 9, 1, NULL) RETURNING id", lab);
    const member = (email: string, role: string) => ({ email, role, joined_at: at });
    expect(await t.list()).toEqual({
      month: "2026-10",
      labs: [
        { id: lab, name: "研究室 A", state: "active", created_at: at, limit_usd: 2.5, usage_usd: 1.75, requests: 7, members: [member(PI, "owner"), member("manager@example.org", "admin"), member(STUDENT, "member")] },
        { id: closed, name: "研究室 B", state: "closed", created_at: at, limit_usd: null, usage_usd: 0, requests: 0, members: [member("old@example.org", "owner")] },
      ],
      waiting: [{ email: "later@example.org", lab: "研究室 C", same_labs: [], requested_at: at }],
    });
    expect(lab).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });

  it("creates a lab for someone who asked, or whom nobody knew, and tells them", async () => {
    const t = await labSetup();
    expect(await t.ask(PI)).toBe("pending_approval");
    const { status, body } = await t.change({ action: "create", name: "研究室 A", email: " PI@Example.ORG " });
    expect([status, body]).toEqual([200, { lab: expect.any(String), notified: true }]);
    expect(t.mailer.to(PI)).toEqual([{
      to: PI, subject: "Cytellect を利用できるようになりました",
      text: `研究室「研究室 A」に登録されました。\n\n次のページで、このメールアドレスを使ってログインしてください。\n${APP}\n`,
    }]);
    expect((await t.list()).waiting).toEqual([]);
    expect(await t.ask(PI)).toBe("code_sent");
    await t.create("研究室 B", STUDENT);
    // Neither may use the cloud features of the PC edition by it, and neither is recorded as having asked for them.
    expect(await t.rows("SELECT email, state, requested_at, approved_at, web_requested_at FROM users WHERE email <> ? ORDER BY email", OWNER)).toEqual([
      { email: PI, state: "pending", requested_at: null, approved_at: null, web_requested_at: t.time.now },
      { email: STUDENT, state: "pending", requested_at: null, approved_at: null, web_requested_at: null },
    ]);
    // Nor does it take anything from someone who already uses them.
    await t.auth.allow(USER, t.time.now);
    await t.auth.setLimits(USER, 600, 2);
    const before = await t.rows("SELECT * FROM users WHERE email = ?", USER);
    await t.create("研究室 C", USER);
    expect(await t.rows("SELECT * FROM users WHERE email = ?", USER)).toEqual(before);
  });

  it.each(["labs", "lab_members"])("leaves nothing behind when creating fails at %s", async (table) => {
    const t = await labSetup(), before = await t.stored();
    await t.db.prepare(`CREATE TRIGGER fail_here BEFORE INSERT ON ${table} BEGIN SELECT RAISE(ABORT, 'stopped in the middle'); END`).run();
    await expect(t.change({ action: "create", name: "研究室 A", email: PI })).rejects.toThrow("stopped in the middle");
    expect(await t.stored()).toBe(before);
    expect(t.mailer.to(PI)).toEqual([]);
    await t.db.prepare("DROP TRIGGER fail_here").run();
    await t.create("研究室 A", PI);
    expect(await t.rows("SELECT (SELECT COUNT(*) FROM labs) AS labs, (SELECT COUNT(*) FROM lab_members) AS members, (SELECT COUNT(*) FROM users WHERE email = ?) AS people", PI))
      .toEqual([{ labs: 1, members: 1, people: 1 }]);
  });

  it("refuses a person who is in a lab already, whichever way they would join, and writes nothing", async () => {
    const t = await labSetup(), a = await t.create("研究室 A", PI), b = await t.create("研究室 B", "other@example.org");
    await t.add(a, STUDENT);
    await t.browser(STUDENT, "s");
    const before = await t.stored(), mails = t.mailer.sent.length;
    const refused = { status: 409, body: { error: "already_in_lab" } };
    expect(await t.change({ action: "create", name: "研究室 C", email: STUDENT })).toEqual(refused);
    expect(await t.add(b, STUDENT)).toEqual(refused);
    // The same lab again, for example by a second click: neither the role nor the sign-in changes.
    expect(await t.add(a, PI)).toEqual(refused);
    expect(await t.add(a, STUDENT)).toEqual(refused);
    // Nor out of a closed lab: it may open again.
    await t.change({ action: "close", lab: b });
    expect(await t.change({ action: "create", name: "研究室 C", email: "other@example.org" })).toEqual(refused);
    await t.change({ action: "reopen", lab: b });
    expect(await t.stored()).toBe(before);
    expect(t.mailer.sent).toHaveLength(mails);
    expect(await t.signedIn("s")).toBe(true);
  });

  it("puts a person in one lab when several requests arrive together", async () => {
    const t = await labSetup(), a = await t.create("研究室 A", PI);
    const answers = await Promise.all([
      t.change({ action: "create", name: "研究室 B", email: STUDENT }), t.change({ action: "create", name: "研究室 B", email: STUDENT }), t.add(a, STUDENT), t.add(a, STUDENT),
    ]);
    expect(answers.map((answer) => answer.status).sort()).toEqual([200, 409, 409, 409]);
    expect(t.mailer.to(STUDENT)).toHaveLength(1);
    expect(await t.rows("SELECT COUNT(*) AS n FROM lab_members JOIN users ON id = user_id WHERE email = ?", STUDENT)).toEqual([{ n: 1 }]);
    // No lab without a member is left of the refused ones.
    expect(await t.rows("SELECT id FROM labs WHERE id NOT IN (SELECT lab_id FROM lab_members)")).toEqual([]);
  });

  it("ends the browser sessions of a person who is removed, and lets them come back as a member with a new sign-in", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    expect(await t.ask(STUDENT)).toBe("pending_approval");
    await t.add(lab, STUDENT);
    await t.setRole(STUDENT, "admin");
    await t.browser(STUDENT, "s");
    await t.browser(PI, "p");
    expect([await t.signedIn("s"), await t.signedIn("p")]).toEqual([true, true]);
    t.time.now += 60_000;
    expect(await t.remove(lab, " Student@Example.org ")).toEqual({ status: 200, body: { lab } });
    expect([await t.signedIn("s"), await t.signedIn("p")]).toEqual([false, true]);
    expect(await t.rows("SELECT hash FROM web_sessions")).toEqual([{ hash: await sha256(sessionOf("p")) }]);
    expect(await t.remove(lab, STUDENT)).toEqual({ status: 404, body: { error: "member_not_found" } });
    expect((await t.list()).labs[0].members.map((member) => member.email)).toEqual([PI]);
    // A sign-in that was under way when they were removed.
    await t.browser(STUDENT, "u");
    t.time.now += 60_000;
    expect(await t.add(lab, STUDENT)).toEqual({ status: 200, body: { lab, notified: true } });
    expect([await t.signedIn("s"), await t.signedIn("u")]).toEqual([false, false]);
    expect(await t.rows("SELECT m.role, m.joined_at, m.removed_at FROM lab_members m JOIN users u ON u.id = m.user_id WHERE u.email = ?", STUDENT))
      .toEqual([{ role: "member", joined_at: t.time.now, removed_at: null }]);
    // By way of another lab, too: each lab keeps its one row.
    const other = await t.create("研究室 B", "other@example.org");
    await t.remove(lab, STUDENT);
    expect((await t.add(other, STUDENT)).status).toBe(200);
    expect(await t.add(lab, STUDENT)).toEqual({ status: 409, body: { error: "already_in_lab" } });
    await t.remove(other, STUDENT);
    expect((await t.add(lab, STUDENT)).status).toBe(200);
    expect(await t.rows("SELECT m.lab_id, m.role, m.removed_at IS NULL AS current FROM lab_members m JOIN users u ON u.id = m.user_id WHERE u.email = ? ORDER BY current", STUDENT))
      .toEqual([{ lab_id: other, role: "member", current: 0 }, { lab_id: lab, role: "member", current: 1 }]);
  });

  it("removes nobody whose browser sessions it cannot end", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    await t.add(lab, STUDENT);
    await t.browser(STUDENT, "s");
    const before = await t.stored();
    await t.db.prepare("CREATE TRIGGER fail_here BEFORE DELETE ON web_sessions BEGIN SELECT RAISE(ABORT, 'stopped in the middle'); END").run();
    await expect(t.remove(lab, STUDENT)).rejects.toThrow("stopped in the middle");
    expect(await t.stored()).toBe(before);
  });

  it("does not list a removed person as waiting until they ask again, and then tells the owner again", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    await t.ask(STUDENT);
    await t.ask("waiting@example.org");
    await t.add(lab, STUDENT);
    // A refused removal answers nobody's request.
    expect((await t.remove(lab, "waiting@example.org")).body).toEqual({ error: "member_not_found" });
    expect((await t.remove(lab, PI)).body).toEqual({ error: "last_owner" });
    await t.remove(lab, STUDENT);
    expect((await t.list()).waiting.map((person) => person.email)).toEqual(["waiting@example.org"]);
    expect(t.requests()).toEqual([STUDENT, "waiting@example.org"]);
    t.time.now += 3_600_000;
    expect(await t.ask(STUDENT)).toBe("pending_approval");
    expect((await t.list()).waiting).toEqual([
      { email: "waiting@example.org", lab: "申請した研究室", same_labs: [], requested_at: "2026-10-15T12:00:00.000Z" },
      { email: STUDENT, lab: "申請した研究室", same_labs: [], requested_at: "2026-10-15T13:00:00.000Z" },
    ]);
    expect(t.requests()).toEqual([STUDENT, "waiting@example.org", STUDENT]);
  });

  it("keeps the last owner in an active lab, also when two leave at once", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI), last = { status: 409, body: { error: "last_owner" } };
    await t.create("研究室 B", "elsewhere@example.org");
    await t.add(lab, STUDENT);
    await t.browser(PI, "p");
    const before = await t.stored();
    expect(await t.remove(lab, PI)).toEqual(last);
    expect(await t.stored()).toBe(before);
    expect(await t.signedIn("p")).toBe(true);
    await t.add(lab, "second@example.org");
    await t.setRole("second@example.org", "owner");
    const both = await Promise.all([t.remove(lab, PI), t.remove(lab, "second@example.org")]);
    expect(both.map((answer) => answer.status).sort()).toEqual([200, 409]);
    expect((await t.list()).labs[0].members.map((member) => member.role)).toEqual(["owner", "member"]);
    // An owner whose access was revoked cannot sign in: the lab still needs the other one.
    const left = (await t.list()).labs[0].members[0].email;
    await t.add(lab, "third@example.org");
    await t.setRole("third@example.org", "owner");
    await t.auth.revoke("third@example.org", t.time.now);
    expect(await t.remove(lab, left)).toEqual(last);
    expect((await t.remove(lab, "third@example.org")).status).toBe(200);
  });

  it("changes the representative in one step: the new one is an owner, the earlier one a member", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    const other = await t.create("研究室 B", "other@example.org");
    await t.add(lab, STUDENT);
    await t.add(lab, "manager@example.org");
    await t.setRole("manager@example.org", "admin");
    const roles = async () => (await t.list()).labs.map((item) => item.members.map((member) => [member.email, member.role]));
    const to = (email: string, id = lab) => t.change({ action: "representative", lab: id, email });
    expect(await to(STUDENT)).toEqual({ status: 200, body: { lab } });
    const changed = [[[STUDENT, "owner"], ["manager@example.org", "admin"], [PI, "member"]], [["other@example.org", "owner"]]];
    expect(await roles()).toEqual(changed);
    // Whoever is the representative already stays it. Someone of another lab, who left, or who cannot sign in never becomes it.
    await to(STUDENT);
    await t.add(lab, "left@example.org");
    await t.remove(lab, "left@example.org");
    for (const email of ["other@example.org", "left@example.org"]) expect(await to(email)).toEqual({ status: 404, body: { error: "member_not_found" } });
    await t.auth.revoke(PI, t.time.now);
    expect(await to(PI)).toEqual({ status: 409, body: { error: "user_revoked" } });
    expect(await roles()).toEqual(changed);
    expect((await to(STUDENT, other)).status).toBe(404);
    // Then the earlier one can go.
    expect((await t.remove(lab, PI)).status).toBe(200);
  });

  it("makes the first person of an empty lab its representative", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    await t.change({ action: "close", lab });
    await t.remove(lab, PI);
    await t.change({ action: "reopen", lab });
    await t.add(lab, STUDENT);
    await t.add(lab, PI);
    expect((await t.list()).labs[0].members.map((member) => [member.email, member.role])).toEqual([[STUDENT, "owner"], [PI, "member"]]);
  });

  it("finds the labs in use that have the name the person gave, the one spelt exactly so first", async () => {
    const t = await labSetup(), lab = await t.create("Yamada Lab １", PI);
    await t.change({ action: "close", lab: await t.create("佐藤研究室", "old@example.org") });
    // In the order of their names, the other spelling comes first.
    const spaced = await t.create("山田 研究室", "x@example.org"), exact = await t.create("山田研究室", "y@example.org");
    const names = { "a@example.org": "yamada　lab1", "b@example.org": "Yamada Lab 2", "c@example.org": "佐藤研究室", "d@example.org": "山田研究室", "e@example.org": "山田\u{e0100} 研究室" };
    for (const [email, name] of Object.entries(names)) expect(await t.ask(email, name)).toBe("pending_approval");
    expect((await t.list()).waiting.map((person) => [person.email, person.lab, person.same_labs])).toEqual([
      ["a@example.org", "yamada　lab1", [lab]], ["b@example.org", "Yamada Lab 2", []], ["c@example.org", "佐藤研究室", []],
      ["d@example.org", "山田研究室", [exact, spaced]], ["e@example.org", "山田\u{e0100} 研究室", [spaced, exact]],
    ]);
  });

  it("creates no second lab of a name behind the owner's back", async () => {
    const t = await labSetup(), create = (email: string, same?: unknown) => t.change({ action: "create", name: "研究室 A", email, same });
    const first = (await create(PI, [])).body.lab!;
    // The page that is still open says that the name is new.
    for (const same of [[], [first, first], "", null, [42]]) expect(await create(STUDENT, same)).toEqual({ status: 409, body: { error: "name_taken" } });
    const second = (await create(STUDENT, [first])).body.lab!;
    expect((await create("c@example.org", [second, first])).status).toBe(200);
    // Whoever does not say what they were shown is not asked.
    expect((await create("d@example.org")).status).toBe(200);
  });

  describe("the link in the owner's mail", () => {
    const pages = (t: Awaited<ReturnType<typeof labSetup>>) => ({
      open: async (link: string) => { const response = await t.call(new Request(link)); return { status: response.status, html: await response.text() }; },
      /** Presses a button of the page that was opened (`html`), by default the one that names no lab. */
      press: async (html: string, lab?: string) => {
        const hidden = [...html.matchAll(/<input type="hidden" name="(\w+)" value="([^"]*)">/g)].map(([, name, value]) => [name, value.replaceAll("&lt;", "<").replaceAll("&gt;", ">")]);
        const response = await t.call(new Request(`${ORIGIN}/v1/admin/approve`, {
          method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams([...hidden, ...(lab === undefined ? [] : [["lab", lab]])] as [string, string][]).toString(),
        }));
        return { status: response.status, html: await response.text() };
      },
    });
    const buttons = (html: string) => html.match(/<button[^>]*>[^<]*/g);

    it("lets the person in with one press, as the representative of the lab they named, and works once", async () => {
      const t = await labSetup(), { open, press } = pages(t);
      await t.ask(PI, "<b>研究室</b> A");
      const link = t.mailer.link(), before = await t.stored(), page = await open(link);
      expect([page.status, buttons(page.html)]).toEqual([200, ['<button class="main">承認']]);
      expect(page.html).toContain(`${PI}</h2><p>&lt;b&gt;研究室&lt;/b&gt; A（新しく登録）<br>`);
      // Following the link (for example by a mail scanner) does not approve.
      expect(await t.stored()).toBe(before);
      // Two presses at once: either of them may be the first.
      const [done, again] = (await Promise.all([press(page.html), press(page.html)])).sort((a, b) => a.status - b.status);
      expect([done.status, done.html.includes("承認しました"), done.html.includes("本人にメールで知らせました。"), again.status >= 400]).toEqual([200, true, true, true]);
      expect((await t.list()).labs.map((lab) => [lab.name, lab.members.map((member) => [member.email, member.role])])).toEqual([["<b>研究室</b> A", [[PI, "owner"]]]]);
      expect(t.mailer.to(PI).map((mail) => mail.subject)).toEqual(["Cytellect を利用できるようになりました"]);
      // It opened the Web app only, not the cloud features of the PC edition.
      expect(await t.rows("SELECT state, approved_at FROM users WHERE email = ?", PI)).toEqual([{ state: "pending", approved_at: null }]);
      expect([(await open(link)).status, (await press(page.html)).status]).toEqual([400, 400]);
    });

    it("offers the lab of the same name and a new one, says what joining opens, and takes no other lab", async () => {
      const t = await labSetup(), { open, press } = pages(t), lab = await t.create("研究室 A", PI), other = await t.create("研究室 B", "other@example.org");
      const page = async (email: string) => { await t.ask(email, "研究室A"); return (await open(t.mailer.link())).html; };
      const joining = await page("a@example.org");
      expect(buttons(joining)).toEqual([`<button class="main" name="lab" value="${lab}">この研究室に加える`, "<button>別の研究室として登録"]);
      expect(joining).toContain(`同じ名前の研究室が、もうあります（代表：${PI}）。加えると、この研究室の画像と結果を見られます。`);
      expect((await press(joining, other)).status).toBe(409);
      expect((await press(joining, lab)).status).toBe(200);
      expect((await press(await page("b@example.org"))).status).toBe(200);
      const members = async () => (await t.list()).labs.map((item) => [item.name, item.members.map((member) => member.email)]);
      expect(await members()).toEqual([["研究室 A", [PI, "a@example.org"]], ["研究室 B", ["other@example.org"]], ["研究室A", ["b@example.org"]]]);
      // Two of the name now: neither is the expected one, and each button names its representative.
      const third = await page("c@example.org"), [{ id }] = (await t.list()).labs.filter((item) => item.name === "研究室A");
      expect(buttons(third)).toEqual([
        `<button name="lab" value="${id}">研究室A（代表：b@example.org）に加える`, `<button name="lab" value="${lab}">研究室 A（代表：${PI}）に加える`, "<button>別の研究室として登録",
      ]);
      expect((await press(third, lab)).status).toBe(200);
      expect((await members())[0]).toEqual(["研究室 A", [PI, "a@example.org", "c@example.org"]]);
    });

    it("approves only what the page showed: after a change it asks once more, with the link still good", async () => {
      const t = await labSetup(), { open, press } = pages(t);
      for (const email of [PI, STUDENT]) await t.ask(email, "研究室 A");
      const link = t.mailer.link(), shown = await open(link);
      expect(buttons(shown.html)).toEqual(['<button class="main">承認']);
      // The other person of the lab was let in meanwhile: no second lab of the name appears by itself.
      const lab = await t.create("研究室 A", PI), asked = await press(shown.html);
      expect([asked.status, buttons(asked.html)?.[0], asked.html.includes("ページを開いた後に、内容が変わりました。")]).toEqual([409, `<button class="main" name="lab" value="${lab}">この研究室に加える`, true]);
      await t.change({ action: "close", lab });
      const closed = await press(asked.html, lab);
      expect([closed.status, buttons(closed.html)]).toEqual([409, ['<button class="main">承認']]);
      await t.change({ action: "reopen", lab });
      expect((await press((await open(link)).html, lab)).status).toBe(200);
      expect((await t.list()).labs.map((item) => item.members.length)).toEqual([2]);
      // Out again, and asking for another lab: an earlier page says nothing about that one.
      await t.ask("late@example.org", "研究室 X");
      const old = await open(t.mailer.link());
      await t.create("研究室 X", "late@example.org");
      await t.change({ action: "close", lab: (await t.list()).labs.find((item) => item.name === "研究室 X")!.id });
      await t.remove((await t.list()).labs.find((item) => item.name === "研究室 X")!.id, "late@example.org");
      t.time.now += 3_600_000;
      await t.ask("late@example.org", "研究室 Y");
      const other = await press(old.html);
      expect([other.status, other.html.includes("研究室 Y（新しく登録）"), (await t.list()).labs.some((item) => item.name === "研究室 Y")]).toEqual([409, true, false]);
    });

    it("does nothing for a request that has been answered, and each link answers its own request", async () => {
      const t = await labSetup(), { open, press } = pages(t);
      await t.ask(PI, "研究室 A");
      const web = await open(t.mailer.link()), webLink = t.mailer.link();
      await t.requestAccess(PI);
      const pc = await open(t.mailer.link());
      expect([pc.html.includes("PC 版"), web.html.includes("研究室 A")]).toEqual([true, true]);
      expect((await press(pc.html)).status).toBe(200);
      expect([(await t.rows("SELECT state FROM users WHERE email = ?", PI))[0], (await t.list()).labs]).toEqual([{ state: "allowed" }, []]);
      await t.create("研究室 B", PI);
      const again = await open(webLink);
      expect([again.status, buttons(again.html), (await press(web.html)).status]).toEqual([409, null, 409]);
      await t.ask(STUDENT, "研究室 C");
      const declined = await open(t.mailer.link());
      await t.auth.decline(STUDENT, "web", t.time.now);
      expect([(await open(t.mailer.link())).status, (await press(declined.html)).status, (await t.list()).labs.length]).toEqual([409, 409, 1]);
      // The PC edition's request of a member was declined: the link and the page that is still open bring nothing back.
      await t.auth.decline(PI, "pc", t.time.now);
      const member = "member@example.org";
      await t.create("研究室 E", member);
      const waits = await t.requestAccess(member), pcLink = t.mailer.link(), pcPage = await open(pcLink);
      expect([buttons(pcPage.html), await t.auth.decline(member, "pc", t.time.now)]).toEqual([['<button class="main">承認'], "pending"]);
      for (const answer of [await open(pcLink), await press(pcPage.html)]) expect([answer.status, answer.html.includes("処理済みの申請です"), buttons(answer.html)]).toEqual([409, true, null]);
      expect([t.mailer.to(member).filter((mail) => mail.subject.includes("利用できる")).length, await t.rows("SELECT state, approved_at FROM users WHERE email = ?", member)])
        .toEqual([1, [{ state: "pending", approved_at: null }]]);
      // The PC that asked is told, so that the person can ask again, which is a new question to the owner.
      expect(await t.requestState(waits)).toBe("none");
      t.time.now += 61_000;
      const asked = await t.requestAccess(member);
      expect([await t.requestState(asked), (await press((await open(t.mailer.link())).html)).status, await t.requestState(asked)]).toEqual(["pending_approval", 200, "allowed"]);
      await t.ask("late@example.org", "研究室 D");
      const old = await open(t.mailer.link());
      t.time.now += 7 * 86_400_000;
      expect([(await open(t.mailer.link())).status, (await press(old.html)).status]).toEqual([400, 400]);
    });
  });

  it("declines one request and leaves everything else of the person alone, whoever typed it", async () => {
    const t = await labSetup(), decline = async (email: string, request: string) => {
      const response = await t.send("POST", "/v1/admin/users", { email, action: "decline", request }, t.headers);
      return [response.status, await response.json()];
    };
    const gone = [409, { error: "request_not_found" }];
    // Someone who uses the PC edition: a stranger asked for the Web app with their address.
    await t.auth.allow(USER, t.time.now);
    const device = t.bearer(await t.login(USER));
    await t.ask(USER, "いたずら");
    expect(await decline(USER, "web")).toEqual([200, { email: USER, state: "allowed" }]);
    expect((await t.send("GET", "/v1/auth/status", undefined, device)).status).toBe(200);
    expect([(await t.list()).waiting, await decline(USER, "web"), await decline(USER, "pc")]).toEqual([[], gone, gone]);
    // A member of a lab: a stranger asked for the PC edition.
    const lab = await t.create("研究室 A", PI);
    await t.browser(PI, "p");
    await t.requestAccess(PI);
    expect(await decline(PI, "pc")).toEqual([200, { email: PI, state: "pending" }]);
    expect([await t.signedIn("p"), await t.rows("SELECT requested_at, notified_at FROM users WHERE email = ?", PI)]).toEqual([true, [{ requested_at: null, notified_at: null }]]);
    expect([await decline(PI, "pc"), await decline(PI, "web")]).toEqual([gone, gone]);
    // A page that is still open shows a request that has been approved.
    await t.ask("joined@example.org", "研究室 A");
    await t.add(lab, "joined@example.org");
    await t.browser("joined@example.org", "j");
    expect([await decline("joined@example.org", "web"), await t.signedIn("j")]).toEqual([gone, true]);
    // The owner's own address, which cannot be stopped.
    await t.ask(OWNER, "いたずら");
    expect(await decline(OWNER, "web")).toEqual([200, { email: OWNER, state: "allowed" }]);
    // Two requests of one person are two questions. Who has nothing else after the last one is refused for good.
    for (const [first, second] of [["web", "pc"], ["pc", "web"]]) {
      const email = `${first}-first@example.org`;
      await t.ask(email, "研究室 B");
      await t.requestAccess(email);
      expect(await decline(email, first)).toEqual([200, { email, state: "pending" }]);
      expect(await t.rows("SELECT requested_at IS NOT NULL AS pc, web_requested_lab IS NOT NULL AS web FROM users WHERE email = ?", email)).toEqual([{ pc: Number(first === "web"), web: Number(first === "pc") }]);
      expect(await decline(email, second)).toEqual([200, { email, state: "revoked" }]);
      expect(await t.ask(email)).toBe("revoked");
      expect(await decline(email, second)).toEqual(gone);
    }
    for (const request of ["", "both", undefined as unknown as string]) expect(await decline(USER, request)).toEqual([400, { error: "action_invalid" }]);
    expect((await t.list()).labs.map((item) => [item.id, item.members.length])).toEqual([[lab, 2]]);
  });

  it("completes a request that an earlier version recorded without a name", async () => {
    const t = await labSetup();
    await t.create("研究室 A", PI);
    await t.rows("INSERT INTO users (email, state, created_at, web_requested_at, web_notified_at) VALUES (?, 'pending', 1, 1, 1) RETURNING email", STUDENT);
    expect((await t.list()).waiting).toEqual([]);
    expect(await t.ask(STUDENT, "研究室 A")).toBe("pending_approval");
    expect((await t.list()).waiting.map((person) => [person.email, person.lab, person.same_labs.length])).toEqual([[STUDENT, "研究室 A", 1]]);
    expect(t.requests()).toEqual([STUDENT]);
  });

  it("makes no link of a name in the mails", async () => {
    const t = await labSetup(), name = "attacker.example/approve で承認";
    await t.ask(STUDENT, name);
    await t.create(name, PI);
    for (const text of [t.mailer.to(OWNER).at(-1)!.text, t.mailer.to(PI)[0].text]) {
      expect(text).toContain("attacker.\u2060example/approve で承認");
      expect(text).not.toContain("attacker.example");
    }
  });

  it("closes a lab and opens it again", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI), closedAt = t.time.now + 60_000;
    const state = async () => (await t.rows("SELECT state, closed_at FROM labs WHERE id = ?", lab))[0];
    await t.browser(PI, "p");
    t.time.now = closedAt;
    expect(await t.change({ action: "close", lab })).toEqual({ status: 200, body: { lab } });
    expect(await t.signedIn("p")).toBe(false);
    expect(await t.ask(PI)).toBe("revoked");
    // Closing it once more does not move the time that later periods count from.
    t.time.now += 3_600_000;
    await t.change({ action: "close", lab });
    expect(await state()).toEqual({ state: "closed", closed_at: closedAt });
    // Nobody can sign in to it, so nobody is told that they could.
    const mails = t.mailer.sent.length;
    expect(await t.add(lab, STUDENT)).toEqual({ status: 409, body: { error: "lab_closed" } });
    expect([t.mailer.sent.length, await t.rows("SELECT * FROM users WHERE email = ?", STUDENT)]).toEqual([mails, []]);
    await t.change({ action: "reopen", lab });
    expect(await state()).toEqual({ state: "active", closed_at: null });
    expect(await t.ask(PI)).toBe("code_sent");
    // The last owner of a closed lab is free to join another one: otherwise a lab made by mistake would hold them for good.
    await t.change({ action: "close", lab });
    expect((await t.remove(lab, PI)).status).toBe(200);
    await t.create("研究室 B", PI);
  });

  it("refuses someone whose access was revoked, and does not list them as waiting", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    await t.ask(STUDENT);
    await t.auth.revoke(STUDENT, t.time.now);
    const before = await t.stored(), refused = { status: 409, body: { error: "user_revoked" } };
    expect(await t.add(lab, STUDENT)).toEqual(refused);
    expect(await t.change({ action: "create", name: "研究室 B", email: STUDENT })).toEqual(refused);
    expect(await t.stored()).toBe(before);
    expect(t.mailer.to(STUDENT)).toEqual([]);
    expect((await t.list()).waiting).toEqual([]);
    // The service's owner is always allowed, whatever an earlier row says.
    await t.auth.revoke(OWNER, t.time.now);
    expect((await t.add(lab, OWNER)).status).toBe(200);
  });

  it("accepts a name of 1 to 80 characters on one line, and keeps markup as text", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    const refused = { status: 400, body: { error: "name_invalid" } }, before = await t.stored();
    for (const name of ["", " \t\u3000 ", "あ".repeat(81), "一行目\n二行目", "a\u0000b", "a\u2028b", "a\u202eb", "研究\u200b室", "\u200b", "\u3164", "\u2800 \ufe0f", "https://attacker.example", 42, null, undefined, ["研究室"]]) {
      expect(await t.change({ action: "rename", lab, name })).toEqual(refused);
      expect(await t.change({ action: "create", name, email: STUDENT })).toEqual(refused);
    }
    expect(await t.stored()).toBe(before);
    // Counted as the database counts: a character outside the basic plane is one.
    for (const name of ["𠮷".repeat(80), "<img src=x onerror=alert(1)>", "\"'; DROP TABLE labs; --", "渡邉\u{e0100}研", "3"]) {
      expect(await t.change({ action: "rename", lab, name: ` ${name} ` })).toEqual({ status: 200, body: { lab } });
      expect((await t.list()).labs.map((item) => item.name)).toEqual([name]);
    }
    await t.change({ action: "rename", lab, name: "<b>A</b> & B" });
    await t.add(lab, STUDENT);
    expect(t.mailer.to(STUDENT)[0].text).toMatch(/^研究室「<b>A<\/b> & B」に登録されました。\n/);
  });

  it("sets and clears a lab's own limit", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI);
    const limit = async () => (await t.list()).labs[0].limit_usd;
    for (const [value, kept] of [[3, 3], [0, 0], [null, null], [0.5, 0.5], ["", null], [10_000, 10_000]]) {
      expect(await t.change({ action: "limits", lab, limit_usd: value })).toEqual({ status: 200, body: { lab } });
      expect(await limit()).toBe(kept);
    }
    // A value that is missing or misspelt in the request must not quietly give the default.
    for (const wrong of [{}, { limit: 3 }, { limit_usd: -1 }, { limit_usd: "3" }, { limit_usd: 10_001 }, { limit_usd: true }]) {
      expect(await t.change({ action: "limits", lab, ...wrong })).toEqual({ status: 400, body: { error: "limits_invalid" } });
    }
    expect(await limit()).toBe(10_000);
  });

  it("refuses what it cannot read or find", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI), before = await t.stored();
    const unknown = "11111111-1111-4111-8111-111111111111";
    for (const [body, status, error] of [
      [{ action: "create", name: "研究室 B", email: "not an address" }, 400, "email_invalid"],
      ...["add_member", "remove_member", "representative"].map((action) => [{ action, lab, email: "" }, 400, "email_invalid"] as const),
      ...["add_member", "remove_member", "representative", "rename", "limits", "close", "reopen"].flatMap((action) =>
        [unknown, undefined, { lab }].map((id) => [{ action, lab: id, email: PI, name: "研究室 B", limit_usd: 1 }, 404, "lab_not_found"] as const)),
      ...["remove_member", "representative"].map((action) => [{ action, lab, email: "nobody@example.org" }, 404, "member_not_found"] as const),
      [{ action: "delete", lab }, 400, "action_invalid"],
      [[], 404, "lab_not_found"],
    ] as const) expect([body, await t.change(body)]).toEqual([body, { status, body: { error } }]);
    expect(await t.stored()).toBe(before);
  });

  it("succeeds and says so when the person could not be told", async () => {
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name));
    for (const origin of [undefined, "", "app.example.test", "http://app.example.test", `${APP}/login`]) {
      const t = await labSetup({ ...LAB_ENV, WEB_APP_ORIGIN: origin });
      expect((await t.change({ action: "create", name: "研究室 A", email: PI })).body).toEqual({ lab: expect.any(String), notified: false });
      expect(t.mailer.to(PI)).toEqual([]);
    }
    const t = await labSetup();
    t.mailer.failing = true;
    const { status, body } = await t.change({ action: "create", name: "研究室 A", email: PI });
    expect([status, body.notified]).toEqual([200, false]);
    expect(await t.add(body.lab!, STUDENT)).toEqual({ status: 200, body: { lab: body.lab, notified: false } });
    const unconfigured = await t.call(new Request(`${ORIGIN}/v1/admin/labs`, {
      method: "POST", headers: { ...t.headers, "content-type": "application/json" }, body: JSON.stringify({ action: "add_member", lab: body.lab, email: USER }),
    }), null);
    expect(await unconfigured.json()).toEqual({ lab: body.lab, notified: false });
    expect((await t.list()).labs[0].members).toHaveLength(3);
    for (const spy of logs) expect(spy).not.toHaveBeenCalled();
  });

  it("answers only the signed-in owner, on the admin origin, and changes only by JSON from there", async () => {
    const t = await labSetup(), lab = await t.create("研究室 A", PI), close = { action: "close", lab };
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    await t.browser(PI, "p");
    const before = await t.stored();
    const others: Record<string, string>[] = [{}, { cookie: `__Host-cytellect_admin=${sessionOf("x")}` }, { cookie: `__Host-cytellect-session=${sessionOf("p")}` }, t.bearer(device), t.bearer(BASE_ENV.ADMIN_TOKEN!)];
    for (const headers of others) {
      const read = await t.send("GET", "/v1/admin/labs", undefined, headers), write = await t.send("POST", "/v1/admin/labs", close, { ...headers, origin: ORIGIN });
      expect([read.status, await read.json(), write.status, await write.json()]).toEqual([401, { error: "auth_required" }, 401, { error: "auth_required" }]);
    }
    const { cookie } = t.headers;
    const send = (origin: string, headers: Record<string, string>, body = JSON.stringify(close)) => t.call(new Request(`${origin}/v1/admin/labs`, { method: "POST", headers: { cookie, ...headers }, body }));
    expect((await send(ORIGIN, { origin: "https://attacker.example", "content-type": "application/json" })).status).toBe(403);
    expect((await send(ORIGIN, { origin: ORIGIN, "content-type": "text/plain" })).status).toBe(403);
    expect((await send(ORIGIN, { origin: ORIGIN, "content-type": "application/x-www-form-urlencoded" }, `action=close&lab=${lab}`)).status).toBe(403);
    const other = "https://cytellect-proposal.example.workers.dev";
    expect((await send(other, { origin: other, "content-type": "application/json" })).status).toBe(404);
    expect((await t.call(new Request(`${other}/v1/admin/labs`, { headers: { cookie } }))).status).toBe(404);
    expect((await t.send("DELETE", "/v1/admin/labs", undefined, t.headers)).status).toBe(405);
    expect(await t.stored()).toBe(before);
  });

  describe("the page", () => {
    const soon = (check: () => unknown) => vi.waitFor(check, { timeout: 4000, interval: 5 });
    const texts = (within: PageElement, tag: string) => within.all(tag).map((item) => item.textContent);

    /** The page as the signed-in owner sees it, its script run against this service. */
    async function openOwnerPage(t: Awaited<ReturnType<typeof labSetup>>) {
      const sent: unknown[] = [], network: { down: boolean; broken?: string } = { down: false };
      const html = await (await t.send("GET", "/admin", undefined, t.headers)).text();
      const $ = openPage(html, async (path, init) => {
        if (network.down) throw new TypeError("Failed to fetch");
        if (!init?.body && path === network.broken) return new Response("", { status: 500 });
        if (init?.body) sent.push(JSON.parse(init.body as string));
        return t.call(new Request(`${ORIGIN}${path as string}`, { ...init, headers: { ...init?.headers as Record<string, string>, ...t.headers } }));
      });
      await soon(() => expect($("dashboard").hidden).toBe(false));
      const button = (within: PageElement, label: string) => within.all("button").find((item) => item.textContent === label)!;
      /** Presses the button and waits for the answer: the page takes nothing else until then. */
      const press = async (within: PageElement, label: string) => {
        const before = sent.length;
        button(within, label).act();
        expect($("dashboard").inert).toBe(true);
        await soon(() => expect($("dashboard").inert).toBe(false));
        return sent.slice(before);
      };
      const says = () => $("status").textContent;
      const card = (email: string) => $("requests").all("article").find((item) => item.all("h3")[0].textContent === email)!;
      const line = (id: string, name: string) => $(id).children.find((item) => item.children[0].children[0].textContent === name)!;
      const person = (within: PageElement, email: string) => within.all("li").find((item) => item.children[0].textContent === email)!;
      return { $, html, sent, network, button, press, says, card, line, person };
    }

    it("opens on the requests, the earliest first, each with one button to press and nothing to type", async () => {
      const t = await labSetup();
      await t.requestAccess("pc@example.org");
      t.time.now += 60_000;
      await t.ask("both@example.org", "研究室 B");
      t.time.now += 60_000;
      await t.requestAccess("both@example.org");
      // Neither someone who uses the PC edition already nor a member of a lab asks for anything.
      await t.auth.allow(USER, t.time.now);
      await t.create("研究室 A", PI);
      const { $ } = await openOwnerPage(t), cards = $("requests").children;
      expect(cards.map((item) => [item.all("h3")[0].textContent, texts(item, "span")[0], texts(item, "button")])).toEqual([
        ["pc@example.org", "PC 版", ["承認", "断る"]], ["both@example.org", "Web アプリ", ["変更", "承認", "断る"]], ["both@example.org", "PC 版", ["承認", "断る"]],
      ]);
      expect(cards[1].all("dd")[0].children[0].children[0].textContent).toBe("研究室 B（新しく登録）");
      expect([...$("requests").all("input"), ...$("requests").all("select")]).toEqual([]);
      expect([$("title-requests").textContent, $("count").textContent, $("count").hidden]).toEqual(["申請が 3 件あります", "3", false]);
      expect(["requests", "labs", "pc", "cost"].filter((name) => !$(`view-${name}`).hidden)).toEqual(["requests"]);
    });

    it("lets a person in with one press, and says so in the request's place", async () => {
      const t = await labSetup();
      await t.ask(PI, "研究室 A");
      await t.requestAccess(USER);
      const { $, press, card, line } = await openOwnerPage(t);
      expect(await press(card(PI), "承認")).toEqual([{ action: "create", name: "研究室 A", email: PI, same: [] }]);
      expect($("requests").children.map((item) => item.textContent)[0]).toBe(`${PI} を承認しました。本人にメールで知らせました。`);
      expect(PageElement.focused).toBe($("requests").children[0]);
      expect((await t.list()).labs.map((lab) => [lab.name, lab.members.map((member) => [member.email, member.role])])).toEqual([["研究室 A", [[PI, "owner"]]]]);
      expect(line("labs", "研究室 A")).toBeDefined();
      t.mailer.failing = true;
      expect(await press(card(USER), "承認")).toEqual([{ email: USER, action: "allow" }]);
      expect($("requests").children.map((item) => item.textContent)).toEqual([
        `${USER} を承認しました。本人へのメールは送れませんでした。直接お知らせください。`, `${PI} を承認しました。本人にメールで知らせました。`,
      ]);
      expect([$("title-requests").textContent, $("count").hidden]).toEqual(["申請はありません", true]);
      expect(line("pc", USER)).toBeDefined();
    });

    it("says that a lab of the name exists before it opens the lab to one more person", async () => {
      const t = await labSetup(), lab = await t.create("研究室 A", PI);
      for (const email of ["a@example.org", "b@example.org", "c@example.org"]) await t.ask(email, email === "c@example.org" ? "研究室 C" : "研究室Ａ");
      const { press, card, button } = await openOwnerPage(t);
      const labels = (email: string) => card(email).all("div").find((item) => item.className === "actions")!.children.map((item) => item.textContent);
      const note = (email: string) => card(email).children.find((item) => item.className === "note")!;
      expect([note("a@example.org").hidden, note("a@example.org").textContent, labels("a@example.org")]).toEqual([
        false, `同じ名前の研究室が、もうあります（代表：${PI}）。加えると、この研究室の画像と結果を見られます。`, ["この研究室に加える", "別の研究室として登録", "断る"],
      ]);
      expect(await press(card("a@example.org"), "この研究室に加える")).toEqual([{ action: "add_member", lab, email: "a@example.org" }]);
      expect(await press(card("b@example.org"), "別の研究室として登録")).toEqual([{ action: "create", name: "研究室Ａ", email: "b@example.org", same: [lab] }]);
      // Another name: a new lab, unless the owner knows which one is meant.
      expect([note("c@example.org").hidden, labels("c@example.org")]).toEqual([true, ["承認", "断る"]]);
      button(card("c@example.org"), "変更").act();
      const [list] = card("c@example.org").all("select");
      expect(list.all("option").map((item) => item.textContent)).toEqual(["研究室 C（新しく登録）", `研究室 A（代表：${PI}）`, "研究室Ａ（代表：b@example.org）"]);
      list.value = lab;
      list.act();
      expect([note("c@example.org").hidden, note("c@example.org").textContent, labels("c@example.org")])
        .toEqual([false, "加えると、この研究室の画像と結果を見られます。", ["この研究室に加える", "断る"]]);
      list.value = "";
      list.act();
      expect([note("c@example.org").hidden, labels("c@example.org")]).toEqual([true, ["承認", "断る"]]);
      list.value = lab;
      list.act();
      expect(await press(card("c@example.org"), "この研究室に加える")).toEqual([{ action: "add_member", lab, email: "c@example.org" }]);
      expect((await t.list()).labs.map((item) => item.members.length)).toEqual([3, 1]);
    });

    it("lets the owner pick among several labs of one name, by their representatives", async () => {
      const t = await labSetup(), first = await t.create("佐藤研究室", "x@example.org"), second = await t.create("佐藤研究室", "y@example.org"), other = await t.create("研究室 B", PI);
      await t.ask(STUDENT, "佐藤研究室");
      const { press, card, button } = await openOwnerPage(t), actions = () => card(STUDENT).all("div").find((item) => item.className === "actions")!;
      const note = () => card(STUDENT).children.find((item) => item.className === "note")!.textContent;
      const every = ["佐藤研究室（代表：x@example.org）に加える", "佐藤研究室（代表：y@example.org）に加える", "別の研究室として登録", "断る"];
      expect([note(), texts(actions(), "button"), actions().children.some((item) => item.className === "main")]).toEqual([
        "同じ名前の研究室が、もうあります。加えると、その研究室の画像と結果を見られます。", every, false,
      ]);
      button(card(STUDENT), "変更").act();
      const [list] = card(STUDENT).all("select"), pick = (id: string) => { list.value = id; list.act(); return [note(), texts(actions(), "button")]; };
      expect(list.all("option").map((item) => item.value).sort()).toEqual(["", first, second, other].sort());
      expect(pick(second)).toEqual(["同じ名前の研究室が、もうあります（代表：y@example.org）。加えると、この研究室の画像と結果を見られます。", ["この研究室に加える", "別の研究室として登録", "断る"]]);
      expect(pick(other)).toEqual(["加えると、この研究室の画像と結果を見られます。", ["この研究室に加える", "断る"]]);
      expect(pick("")[1]).toEqual(every);
      expect(await press(actions(), every[1])).toEqual([{ action: "add_member", lab: second, email: STUDENT }]);
    });

    it("asks before it declines, removes or stops, and the way back changes nothing", async () => {
      const t = await labSetup(), lab = await t.create("研究室 A", PI);
      await t.add(lab, STUDENT);
      await t.requestAccess("pc@example.org");
      await t.auth.allow(USER, t.time.now);
      const page = await openOwnerPage(t), { sent, button, press, card, line, person } = page;
      const places: [() => PageElement, string, string, unknown][] = [
        [() => card("pc@example.org"), "断る", "断ると、この人は申請し直せなくなります。本人には知らせません。", { email: "pc@example.org", action: "decline", request: "pc" }],
        [() => person(line("labs", "研究室 A"), STUDENT), "外す", `${STUDENT} は使えなくなります。この人の解析は、研究室に残ります。`, { lab, action: "remove_member", email: STUDENT }],
        [() => line("labs", "研究室 A"), "利用を停止", "メンバー全員が使えなくなります。画像と結果は残り、後で再開できます。", { lab, action: "close" }],
        [() => line("pc", USER), "利用を停止", `${USER} のすべての PC で、GPU と AI がすぐに止まります。Web アプリも使えなくなります。後で再開できます。`, { email: USER, action: "revoke" }],
      ];
      for (const [place, label, consequence, body] of places) {
        button(place(), label).act();
        expect(texts(place(), "p")).toContain(consequence);
        expect(PageElement.focused.textContent).toBe("やめる");
        button(place(), "やめる").act();
        expect(texts(place(), "p")).not.toContain(consequence);
        expect([PageElement.focused.textContent, sent]).toEqual([label, []]);
        button(place(), label).act();
        expect(await press(place(), label)).toEqual([body]);
        sent.length = 0;
      }
    });

    it("says of someone who has more than this request that declining takes only the request", async () => {
      const t = await labSetup();
      await t.create("研究室 A", PI);
      for (const email of [PI, "both@example.org"]) await t.requestAccess(email);
      await t.auth.allow(USER, t.time.now);
      for (const email of [USER, "both@example.org", STUDENT]) await t.ask(email);
      const { $, press, says, button } = await openOwnerPage(t), cards = () => $("requests").children;
      const consequence = (item: PageElement) => { button(item, "断る").act(); return item.all("div").find((box) => box.className === "careful open")!.children[0].textContent; };
      const only = "この申請だけを消します。この人のほかの利用や申請は変わりません。本人には知らせません。", all = "断ると、この人は申請し直せなくなります。本人には知らせません。";
      expect(cards().map((item) => [item.all("h3")[0].textContent, consequence(item)])).toEqual([
        ["both@example.org", only], [USER, only], [STUDENT, all], ["both@example.org", only], [PI, only],
      ]);
      const own = cards().find((item) => item.all("h3")[0].textContent === USER)!;
      expect(await press(own, "断る")).toEqual([{ email: USER, action: "decline", request: "web" }]);
      expect([says(), cards().length, $("declined").hidden]).toEqual([`${USER} の申請を断りました。`, 4, true]);
    });

    it("puts a declined request back, and gives someone who was stopped their access back", async () => {
      const t = await labSetup();
      await t.ask(STUDENT, "研究室 B");
      await t.requestAccess("pc@example.org");
      await t.auth.allow(USER, t.time.now);
      await t.auth.decline(STUDENT, "web", t.time.now);
      await t.auth.decline("pc@example.org", "pc", t.time.now);
      await t.auth.revoke(USER, t.time.now);
      const { $, press, says, card, line, person } = await openOwnerPage(t), mails = t.mailer.sent.length;
      expect([$("title-requests").textContent, texts($("declined"), "span")[0], $("declined").all("li").map((item) => item.children[0].textContent)])
        .toEqual(["申請はありません", "断った申請", ["pc@example.org", STUDENT]]);
      expect(await press(person($("declined"), STUDENT), "元に戻す")).toEqual([{ email: STUDENT, action: "restore" }]);
      expect(says()).toBe(`${STUDENT} の申請を、承認待ちに戻しました。`);
      expect(texts(card(STUDENT), "button")).toEqual(["承認", "断る"]);
      await press(person($("declined"), "pc@example.org"), "元に戻す");
      expect([texts(card("pc@example.org"), "button"), $("declined").hidden, t.mailer.sent.length]).toEqual([["承認", "断る"], true, mails]);
      expect(await press(line("pc", USER), "利用を再開")).toEqual([{ email: USER, action: "restore" }]);
      expect([says(), t.mailer.to(USER).length]).toEqual([`${USER} の利用を再開しました。本人にメールで知らせました。`, 1]);
      expect(await t.rows("SELECT email, state, revoked_at FROM users WHERE email <> ? ORDER BY email", OWNER)).toEqual([
        { email: "pc@example.org", state: "pending", revoked_at: null }, { email: USER, state: "allowed", revoked_at: null }, { email: STUDENT, state: "pending", revoked_at: null },
      ]);
    });

    it("looks after a lab: its members, representative, name, limit and use", async () => {
      const t = await labSetup(), lab = await t.create("研究室 A", PI);
      const { $, button, press, says, line, person } = await openOwnerPage(t);
      const now = (name = "研究室 A") => line("labs", name);
      const change = async (label: string, value: string, name = "研究室 A") => {
        const row = now(name).all("form").find((item) => item.all("label")[0].textContent === label)!;
        [...row.all("input"), ...row.all("select")][0].value = value;
        return press(row, row.all("button")[0].textContent);
      };
      // One person: nobody else could be the representative, who cannot be taken out.
      expect(now().all("label").map((item) => item.textContent)).toEqual(["メンバーを加える", "研究室の名前", "AI の上限（1 か月、USD）"]);
      expect(button(person(now(), PI), "外す")).toBeUndefined();
      expect(await change("メンバーを加える", ` ${STUDENT} `)).toEqual([{ lab, action: "add_member", email: ` ${STUDENT} ` }]);
      expect(says()).toBe(`${STUDENT} を加えました。本人にメールで知らせました。`);
      expect(await change("メンバーを加える", STUDENT)).toHaveLength(1);
      expect([says(), $("status").className, now().all("input")[0].value]).toEqual(["この人は、すでに研究室に入っています。", "status error", STUDENT]);
      expect(await change("代表", STUDENT)).toEqual([{ lab, action: "representative", email: STUDENT }]);
      expect([says(), texts(person(now(), STUDENT), "span"), texts(person(now(), PI), "button")]).toEqual([`${STUDENT} を代表にしました。`, [STUDENT, "代表"], ["外す"]]);
      expect(await change("研究室の名前", "研究室 B")).toEqual([{ lab, action: "rename", name: "研究室 B" }]);
      expect(says()).toBe("名前を「研究室 B」に変更しました。");
      expect(await change("AI の上限（1 か月、USD）", "2.5", "研究室 B")).toEqual([{ lab, action: "limits", limit_usd: 2.5 }]);
      expect((await t.list()).labs[0].limit_usd).toBe(2.5);
      expect(await change("AI の上限（1 か月、USD）", "", "研究室 B")).toEqual([{ lab, action: "limits", limit_usd: null }]);
      button(now("研究室 B"), "利用を停止").act();
      await press(now("研究室 B"), "利用を停止");
      expect([says(), texts(now("研究室 B"), "span")[1], now("研究室 B").all("form")]).toEqual(["研究室 B の利用を停止しました。", "停止中", []]);
      expect(await press(now("研究室 B"), "利用を再開")).toEqual([{ lab, action: "reopen" }]);
      expect(says()).toBe("研究室 B の利用を再開しました。");
    });

    it("says when a lab in use has no representative who can sign in, and offers the others", async () => {
      const t = await labSetup(), lab = await t.create("研究室 A", PI), missing = "ログインできる代表がいません。「設定」で代表を選んでください。", nobody = "ログインできる人がいません。「メンバーを加える」で加えてください。";
      await t.add(lab, STUDENT);
      const notices = async () => texts((await openOwnerPage(t)).$("labs"), "p");
      expect(await notices()).not.toContain(missing);
      // Stopping someone is how access ends at once, so it is never refused.
      await t.auth.revoke(PI, t.time.now);
      expect(await notices()).toContain(missing);
      const { line, press, person } = await openOwnerPage(t), form = () => line("labs", "研究室 A").all("form").find((item) => item.all("label")[0].textContent === "代表")!;
      expect(texts(form(), "option")).toEqual([STUDENT]);
      expect(texts(person(line("labs", "研究室 A"), PI), "span")).toEqual([PI, "利用停止中", "代表"]);
      form().all("select")[0].value = STUDENT;
      await press(form(), "変更");
      expect(await notices()).not.toContain(missing);
      // Nobody left who could be chosen: the page does not send the owner to a choice that is not there.
      await t.auth.revoke(STUDENT, t.time.now);
      const empty = await openOwnerPage(t);
      expect([texts(empty.$("labs"), "p").includes(nobody), texts(empty.$("labs"), "label").includes("代表")]).toEqual([true, false]);
      await t.change({ action: "close", lab });
      expect((await notices()).filter((text) => text === missing || text === nobody)).toEqual([]);
    });

    it("lists under the PC edition only those who may use it or once did, with the month's use and their limits", async () => {
      const t = await labSetup();
      await t.create("研究室 A", PI);
      await t.requestAccess("pc@example.org");
      for (const email of [OWNER, USER]) await t.auth.allow(email, t.time.now);
      await t.auth.setLimits(USER, 600, 2);
      const { $, press, says, line } = await openOwnerPage(t), [gpu, ai] = line("pc", USER).all("input");
      expect($("pc").children.map((item) => item.children[0].children[0].textContent)).toEqual([OWNER, USER]);
      expect(texts(line("pc", OWNER), "button")).toEqual(["上限を変更"]);
      expect([gpu.value, ai.value, texts(line("pc", USER), "p").slice(0, 2)]).toEqual([600, 2, ["今月の利用：0 / 600 秒。空欄は標準の上限。", "今月の利用：0.00 / 2 USD。空欄は標準の上限。"]]);
      gpu.value = "900";
      ai.value = "";
      await press(line("pc", USER), "上限を変更");
      expect(says()).toBe(`${USER} の上限を変更しました。`);
      expect(await t.rows("SELECT gpu_seconds_month, proposal_usd_month FROM users WHERE email = ?", USER)).toEqual([{ gpu_seconds_month: 900, proposal_usd_month: null }]);
      $("new-email").value = ` ${STUDENT} `;
      $("add-pc").act();
      await soon(() => expect($("dashboard").inert).toBe(false));
      expect([says(), $("new-email").value, line("pc", STUDENT) !== undefined]).toEqual([`${STUDENT} を加えました。本人にメールで知らせました。`, "", true]);
    });

    it("shows every value as text", async () => {
      const t = await labSetup(), name = "<img src=x onerror=alert(1)>";
      await t.create(name, PI);
      await t.ask(STUDENT, name);
      await t.ask("other@example.org", "<b>研究室</b>");
      const { $, html, card, line, button } = await openOwnerPage(t);
      button(card("other@example.org"), "変更").act();
      expect(texts(card("other@example.org"), "option")).toEqual(["<b>研究室</b>（新しく登録）", `${name}（代表：${PI}）`]);
      expect([line("labs", name) !== undefined, card(STUDENT).all("dd")[0].textContent]).toEqual([true, name]);
      expect(["img", "b"].flatMap((tag) => [...$("labs").all(tag), ...$("requests").all(tag)])).toEqual([]);
      expect(html).not.toContain(name);
      expect(html).not.toMatch(/innerHTML|outerHTML|insertAdjacentHTML|setHTML|document\.write|DOMParser|createContextualFragment|srcdoc/);
    });

    it("says what it could not read instead of showing nothing, and still lists the PC edition's people", async () => {
      const t = await labSetup();
      await t.requestAccess(USER);
      await t.ask(STUDENT);
      await t.create("研究室 A", PI);
      await t.auth.revoke(PI, t.time.now);
      const { $, network, press, says, card } = await openOwnerPage(t);
      network.broken = "/v1/admin/labs";
      expect(await press(card(USER), "承認")).toHaveLength(1);
      const missing = "研究室と、Web アプリの申請を読み込めませんでした。処理できませんでした（HTTP 500）。";
      // A stopped member of a lab is no declined request; without the labs the page cannot tell.
      expect([texts($("requests"), "p").includes(missing), $("title-requests").textContent, $("declined").hidden]).toEqual([true, "申請", true]);
      expect([texts($("labs-unread"), "p"), $("labs-empty").hidden, $("pc").children.length]).toEqual([[missing], true, 1]);
      network.broken = undefined;
      $("labs-unread").all("button")[0].act();
      await soon(() => expect($("labs").children.length).toBe(1));
      expect([$("labs-unread").children, says(), card(STUDENT) !== undefined, $("title-requests").textContent]).toEqual([[], "", true, "申請が 1 件あります"]);
    });

    it("keeps the good news when only the list could not be read again", async () => {
      const t = await labSetup();
      await t.requestAccess(USER);
      const { network, press, says, card } = await openOwnerPage(t);
      network.broken = "/v1/admin/users";
      await press(card(USER), "承認");
      expect(says()).toBe(`${USER} を承認しました。本人にメールで知らせました。一覧を読み直せませんでした。ページを開き直してください。`);
    });

    it("draws the page anew when an answer shows that it was out of date", async () => {
      const t = await labSetup();
      for (const email of [PI, STUDENT]) await t.ask(email, "研究室 A");
      const { $, press, says, card } = await openOwnerPage(t);
      await t.create("研究室 A", PI);
      await press(card(PI), "承認");
      expect([says(), $("status").className, card(PI), PageElement.focused]).toEqual([
        "同じ名前の研究室の登録が、ページを開いた後に変わりました。もう一度確かめてください。", "status error", undefined, $("title-requests"),
      ]);
      expect(texts(card(STUDENT), "button")).toEqual(["この研究室に加える", "別の研究室として登録", "断る"]);
      await t.auth.decline(STUDENT, "web", t.time.now);
      await press(card(STUDENT), "この研究室に加える");
      expect([says(), card(STUDENT)]).toEqual(["利用を停止したか、申請を断った人です。先に、「PC 版」の「利用を再開」か、「承認待ち」の「元に戻す」を押してください。", undefined]);
    });

    it("says why nothing changed, and leaves the focus where it was", async () => {
      const t = await labSetup();
      await t.requestAccess(USER);
      const { $, network, press, says, card, button } = await openOwnerPage(t), approve = button(card(USER), "承認");
      approve.focus();
      network.down = true;
      await press(card(USER), "承認");
      expect([says(), $("status").className, PageElement.focused]).toEqual(["サーバーに接続できません。通信の状態を確認してください。", "status error", approve]);
      network.down = false;
      await t.rows("DELETE FROM admin_sessions RETURNING hash");
      await press(card(USER), "承認");
      expect(says()).toBe("ログインの期限が切れました。ページを開き直してください。");
      expect(await t.rows("SELECT state FROM users WHERE email = ?", USER)).toEqual([{ state: "pending" }]);
    });

    it("says that the owner is logged out only when it is so", async () => {
      const t = await labSetup(), { $, network, says } = await openOwnerPage(t), sessions = () => t.rows("SELECT COUNT(*) AS n FROM admin_sessions");
      network.down = true;
      $("logout").act();
      await soon(() => expect([says(), $("dashboard").hidden]).toEqual(["サーバーに接続できません。通信の状態を確認してください。", false]));
      expect(await sessions()).toEqual([{ n: 1 }]);
      network.down = false;
      $("logout").act();
      await soon(() => expect([says(), $("dashboard").hidden, $("login").hidden]).toEqual(["ログアウトしました。", true, false]));
      expect(await sessions()).toEqual([{ n: 0 }]);
    });
  });
});

describe("Resend sender", () => {
  it("posts one message to the Resend API and reduces failures to a fixed error", async () => {
    const fetcher = vi.fn(async () => new Response("{\"id\":\"x\"}", { status: 200 }));
    const mailer = configuredMailer({ RESEND_API_KEY: "re_test_key", MAIL_FROM: "Cytellect <noreply@mail.example.org>" }, fetcher)!;
    await mailer.send({ to: USER, subject: "件名", text: "本文" });
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(RESEND_ENDPOINT);
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer re_test_key");
    expect(JSON.parse(init.body as string)).toEqual({ from: "Cytellect <noreply@mail.example.org>", to: [USER], subject: "件名", text: "本文" });
    const failing = configuredMailer({ RESEND_API_KEY: "re_test_key", MAIL_FROM: "noreply@mail.example.org" },
      vi.fn(async () => new Response("{\"message\":\"private provider detail\"}", { status: 422 })))!;
    await expect(failing.send({ to: USER, subject: "s", text: "t" })).rejects.toThrow(/^mail_failed$/);
  });
});

describe("brute-force limits", () => {
  it("buckets IPv6 clients by /64", async () => {
    expect(ipBucket("2001:DB8:1:2:3:4:5:6")).toBe("2001:db8:1:2::/64");
    expect(ipBucket("2001:db8::1")).toBe("2001:db8:0:0::/64");
    expect(ipBucket("2001:db8:0:0:ffff::")).toBe("2001:db8:0:0::/64");
    expect(ipBucket("::ffff:192.0.2.1")).toBe("0:0:0:0::/64");
    expect(ipBucket("192.0.2.1")).toBe("192.0.2.1");
    expect(ipBucket("not-an-ip")).toBe("not-an-ip");
    const t = await setup();
    for (let index = 0; index < 20; index += 1) {
      const ip = `2001:db8:5:6:${index.toString(16)}::1`;
      expect((await t.send("POST", "/v1/auth/code", { email: `p${index}@example.org` }, { "cf-connecting-ip": ip })).status).toBe(200);
    }
    const rotated = await t.send("POST", "/v1/auth/code", { email: "late@example.org" }, { "cf-connecting-ip": "2001:db8:5:6:ffff::9" });
    expect(rotated.status).toBe(429);
    expect((await t.send("POST", "/v1/auth/code", { email: "late@example.org" }, { "cf-connecting-ip": "2001:db8:5:7::1" })).status).toBe(200);
  });

  it("caps admin codes per recipient whatever the IP: 5 per hour and 10 per day", async () => {
    const t = await setup();
    const statuses: number[] = [];
    for (let index = 0; index < 6; index += 1) {
      statuses.push((await t.send("POST", "/v1/admin/session/code", { email: OWNER }, { "cf-connecting-ip": `203.0.113.${index}`, origin: ORIGIN })).status);
      t.time.now += 61_000;
    }
    expect(statuses).toEqual([200, 200, 200, 200, 200, 429]);
    t.time.now += 3_600_000;
    for (let index = 0; index < 6; index += 1) {
      statuses.push((await t.send("POST", "/v1/admin/session/code", { email: OWNER }, { "cf-connecting-ip": `198.51.100.${index}` })).status);
      t.time.now += 61_000;
    }
    expect(statuses.slice(6)).toEqual([200, 200, 200, 200, 200, 429]);
    t.time.now += 3_600_000;
    expect((await t.send("POST", "/v1/admin/session/code", { email: OWNER }, { "cf-connecting-ip": "192.0.2.200" })).status).toBe(429);
    expect(t.mailer.to(OWNER)).toHaveLength(10);
  });

  it.each(["admin", "device"] as const)("locks the address for a day after 20 wrong %s codes from any IP", async (purpose) => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const email = purpose === "admin" ? OWNER : USER;
    const codePath = purpose === "admin" ? "/v1/admin/session/code" : "/v1/auth/code";
    const verifyPath = purpose === "admin" ? "/v1/admin/session/verify" : "/v1/auth/verify";
    let ip = 0;
    const from = () => ({ "cf-connecting-ip": `203.0.113.${ip++}`, origin: ORIGIN });
    let last: Response | undefined;
    let code = "";
    for (let round = 0; round < 5; round += 1) {
      expect((await t.send("POST", codePath, { email }, from())).status).toBe(200);
      code = t.mailer.code(email);
      const wrong = code === "000000" ? "111111" : "000000";
      for (let guess = 0; guess < 4; guess += 1) last = await t.send("POST", verifyPath, { email, code: wrong }, from());
      t.time.now += 61_000;
    }
    expect([last!.status, await last!.json()]).toEqual([429, { error: "rate_limited", retry_after_seconds: 86_400 }]);
    // Even the right code and a new code are refused until the lock ends.
    expect((await t.send("POST", verifyPath, { email, code }, from())).status).toBe(429);
    expect((await t.send("POST", codePath, { email }, from())).status).toBe(429);
    expect(t.mailer.to(email)).toHaveLength(5);
    t.time.now += 86_400_000;
    expect((await t.send("POST", codePath, { email }, from())).status).toBe(200);
    expect((await t.send("POST", verifyPath, { email, code: t.mailer.code(email) }, from())).status).toBe(purpose === "admin" ? 204 : 200);
  });

  it("sends at most 10 device codes per address per day", async () => {
    const t = await setup();
    await t.auth.allow(USER, t.time.now);
    const statuses: number[] = [];
    for (let index = 0; index < 12; index += 1) {
      if (index === 6) t.time.now += 3_600_000;
      statuses.push((await t.send("POST", "/v1/auth/code", { email: USER }, { "cf-connecting-ip": `203.0.113.${index}` })).status);
      t.time.now += 61_000;
    }
    expect(statuses).toEqual([200, 200, 200, 200, 200, 200, 200, 200, 200, 200, 429, 429]);
    expect(t.mailer.to(USER)).toHaveLength(10);
  });
});

describe("GPU admission under concurrency", () => {
  const infer = (t: Awaited<ReturnType<typeof setup>>, device: string, signal?: AbortSignal) => {
    const payload = new Uint8Array([1, 2, 3, 4]);
    return t.call(new Request(`${ORIGIN}/v1/cellpose/v1/cellpose`, {
      method: "POST", body: payload, signal,
      headers: { ...t.bearer(device), "content-type": "application/octet-stream", "content-length": String(payload.length) },
    }));
  };
  const waitForAbort = (init: RequestInit) => new Promise<Response>((_resolve, reject) => {
    init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
  });
  const tick = () => new Promise((resolve) => setTimeout(resolve, 20));

  it("lets one inference per user run and refuses the rest, so concurrent requests cannot overrun the limit", async () => {
    let open!: () => void;
    const gate = new Promise<void>((resolve) => { open = resolve; });
    const t = await setup(BASE_ENV, async () => { await gate; return new Response(new Uint8Array([9]), { status: 200 }); });
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    await t.auth.addGpuSeconds(USER, "2026-10", 3599);
    let answered = 0;
    const pending = Array.from({ length: 20 }, () => infer(t, device).finally(() => { answered += 1; }));
    // Every request has been decided while the one admitted still runs, however slow the machine is.
    await vi.waitFor(() => expect([answered, t.gpuFetcher.mock.calls.length]).toEqual([19, 1]), { timeout: 4000 });
    t.time.wall += 4_000;
    open();
    const responses = await Promise.all(pending);
    const statuses = responses.map((response) => response.status);
    expect(statuses.filter((status) => status === 200)).toHaveLength(1);
    expect(statuses.filter((status) => status === 503)).toHaveLength(19);
    const busy = responses.find((response) => response.status === 503)!;
    expect(busy.headers.get("retry-after")).toBe("5");
    expect(await busy.json()).toEqual({ error: "gpu_busy", retry_after_seconds: 5 });
    expect(t.gpuFetcher).toHaveBeenCalledTimes(1);
    const after = await infer(t, device);
    expect([after.status, await after.json()]).toMatchObject([429, { error: "quota_exceeded", scope: "user" }]);
    expect((await t.auth.usage(USER, "2026-10")).gpu_seconds).toBe(3603);
  });

  it("holds 300 s per inference in flight, the admitted one included, against the global cap", async () => {
    let open!: () => void;
    const gate = new Promise<void>((resolve) => { open = resolve; });
    const t = await setup({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "400" }, async () => { await gate; return new Response("{}", { status: 200 }); });
    await t.auth.allow(USER, t.time.now);
    await t.auth.allow("second@example.org", t.time.now);
    const first = await t.login(USER);
    const second = await t.login("second@example.org");
    const running = infer(t, first);
    await vi.waitFor(() => expect(t.gpuFetcher).toHaveBeenCalledTimes(1), { timeout: 4000 });
    // 0 used + 300 (running) + 300 (this one) > 400.
    const refused = await infer(t, second);
    expect([refused.status, await refused.json()]).toMatchObject([429, { error: "quota_exceeded", scope: "global" }]);
    open();
    expect((await running).status).toBe(200);
    expect((await infer(t, second)).status).toBe(200);
    expect(t.gpuFetcher).toHaveBeenCalledTimes(2);
    // An inference needs room for its own hold: 300 s left of a 300 s cap is enough, less is not.
    const tight = await setup({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "300" });
    await tight.auth.allow(USER, tight.time.now);
    const device = await tight.login(USER);
    expect((await infer(tight, device)).status).toBe(200);
    expect((await infer(tight, device)).status).toBe(429);
  });

  it("answers a health check at once while the user's request is in flight, and bounds it by a deadline", async () => {
    let open!: () => void;
    const gate = new Promise<void>((resolve) => { open = resolve; });
    const t = await setup(BASE_ENV, async (url, init) => {
      if (url.endsWith("/health")) return waitForAbort(init);
      await gate;
      return new Response(new Uint8Array([9]), { status: 200 });
    });
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    const call = (request: Request) => handle(request, BASE_ENV, t.store, {
      auth: t.auth, mailer: t.mailer, now: () => t.time.now, clock: () => t.time.wall, gpuFetcher: t.gpuFetcher, healthTimeoutMs: 200,
    });
    const health = () => call(new Request(`${ORIGIN}/v1/cellpose/health`, { headers: t.bearer(device) }));
    // During the user's inference: 503 gpu_busy, nothing sent upstream.
    const running = infer(t, device);
    await tick();
    const duringInference = await health();
    expect([duringInference.status, duringInference.headers.get("retry-after"), await duringInference.json()])
      .toEqual([503, "5", { error: "gpu_busy", retry_after_seconds: 5 }]);
    expect(t.gpuFetcher).toHaveBeenCalledTimes(1);
    open();
    expect((await running).status).toBe(200);
    // During the user's own health check: 503 gpu_starting at once; the probe itself
    // ends at its deadline with the same answer and counts its time.
    const probing = health();
    await tick();
    const second = await health();
    expect([second.status, await second.json()]).toEqual([503, { error: "gpu_starting", retry_after_seconds: 5 }]);
    t.time.wall += 25_000;
    const probe = await probing;
    expect([probe.status, probe.headers.get("retry-after"), await probe.json()]).toEqual([503, "5", { error: "gpu_starting", retry_after_seconds: 5 }]);
    expect(t.gpuFetcher).toHaveBeenCalledTimes(2);
    expect((await t.auth.usage(USER, "2026-10")).gpu_seconds).toBe(26);
    expect(await t.db.prepare("SELECT COUNT(*) AS n FROM gpu_slots").first()).toEqual({ n: 0 });
  });

  it("sends only one of many concurrent health checks per user upstream and holds 30 s for each against the global cap", async () => {
    let open!: () => void;
    const gate = new Promise<void>((resolve) => { open = resolve; });
    const t = await setup({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "400" }, async () => { await gate; return new Response("{}", { status: 200 }); });
    const emails = Array.from({ length: 6 }, (_, index) => `user${index}@example.org`);
    const devices: string[] = [];
    for (const email of emails) {
      await t.auth.allow(email, t.time.now);
      devices.push(await t.login(email));
    }
    const probe = (device: string) => t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device));
    // 305 at once from one user: one reaches the upstream.
    const same = Array.from({ length: 305 }, () => probe(devices[0]));
    await tick();
    // Other users: admitted while 300 s still fit after the 30-s holds in flight
    // (0, 30, 60, 90 ≤ 100), then 429 global.
    const others = [];
    for (const device of devices.slice(1)) { others.push(probe(device)); await tick(); }
    t.time.wall += 2_000;
    open();
    const sameResults = await Promise.all(same);
    expect(sameResults.filter((response) => response.status === 200)).toHaveLength(1);
    expect(sameResults.filter((response) => response.status === 503)).toHaveLength(304);
    expect(await sameResults.find((response) => response.status === 503)!.json()).toEqual({ error: "gpu_starting", retry_after_seconds: 5 });
    const otherStatuses = (await Promise.all(others)).map((response) => response.status);
    expect(otherStatuses).toEqual([200, 200, 200, 429, 429]);
    expect(t.gpuFetcher).toHaveBeenCalledTimes(4);
    const total = (await t.db.prepare("SELECT SUM(gpu_seconds) AS seconds FROM user_usage").first<{ seconds: number }>())!.seconds;
    expect(total).toBeLessThanOrEqual(400);
    expect(await t.db.prepare("SELECT COUNT(*) AS n FROM gpu_slots").first()).toEqual({ n: 0 });
  });

  it("on client disconnect aborts the upstream call, counts the full hold and keeps the slot until it ends", async () => {
    let calls = 0;
    const t = await setup(BASE_ENV, async (_url, init) => {
      calls += 1;
      return calls === 1 ? waitForAbort(init) : new Response(new Uint8Array([9]), { status: 200 });
    });
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    const client = new AbortController();
    const pending = infer(t, device, client.signal);
    await tick();
    t.time.wall += 7_000;
    client.abort();
    expect((await pending).status).toBe(502);
    expect(t.gpuCalls[0].init.signal!.aborted).toBe(true);
    // The Modal server keeps computing: 300 s are counted, not the 7 s until the disconnect.
    expect((await t.auth.usage(USER, "2026-10")).gpu_seconds).toBe(300);
    const start = t.time.now;
    expect(await t.db.prepare("SELECT started_at, expires_at FROM gpu_slots WHERE email = ?").bind(USER).first())
      .toEqual({ started_at: start, expires_at: start + 300_000 });
    t.time.now = start + 299_000;
    const busy = await infer(t, device);
    expect([busy.status, (await busy.json() as { error: string }).error]).toEqual([503, "gpu_busy"]);
    t.time.now = start + 300_000;
    expect((await infer(t, device)).status).toBe(200);
    expect(t.gpuFetcher).toHaveBeenCalledTimes(2);
    expect(await t.db.prepare("SELECT COUNT(*) AS n FROM gpu_slots").first()).toEqual({ n: 0 });
  });

  it("keeps the slot when recording the usage fails, so neither the usage nor the hold is lost", async () => {
    const t = await setup(BASE_ENV, async () => new Response(new Uint8Array([9]), { status: 200 }));
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    await t.db.prepare("CREATE TRIGGER fail_usage BEFORE INSERT ON user_usage BEGIN SELECT RAISE(ABORT, 'test'); END").run();
    const response = await infer(t, device);
    // The finished result is still returned.
    expect(response.status).toBe(200);
    expect(errors).toHaveBeenCalledWith("gpu_usage_record_failed");
    expect(await t.db.prepare("SELECT expires_at FROM gpu_slots WHERE email = ?").bind(USER).first())
      .toEqual({ expires_at: t.time.now + 35 * 60_000 });
    const busy = await infer(t, device);
    expect([busy.status, (await busy.json() as { error: string }).error]).toEqual([503, "gpu_busy"]);
    await t.db.prepare("DROP TRIGGER fail_usage").run();
    t.time.now += 35 * 60_000;
    expect((await infer(t, device)).status).toBe(200);
    expect(await t.db.prepare("SELECT COUNT(*) AS n FROM gpu_slots").first()).toEqual({ n: 0 });
    expect((await t.auth.usage(USER, "2026-10")).gpu_seconds).toBe(1);
  });

  it("releases the slot when the upstream fails and takes over a stale slot", async () => {
    let failing = true;
    const t = await setup(BASE_ENV, async () => {
      if (failing) throw new TypeError("network");
      return new Response(new Uint8Array([9]), { status: 200 });
    });
    await t.auth.allow(USER, t.time.now);
    const device = await t.login(USER);
    expect(await (await infer(t, device)).json()).toEqual({ error: "gpu_upstream_unreachable" });
    failing = false;
    expect((await infer(t, device)).status).toBe(200);
    // A Worker stopped mid-request leaves its slot; it stops blocking after 35 minutes.
    await t.db.prepare("INSERT INTO gpu_slots (email, kind, hold_seconds, started_at, expires_at) VALUES (?, 'inference', 300, ?, ?)").bind(USER, t.time.now - 34 * 60_000, t.time.now + 60_000).run();
    expect((await infer(t, device)).status).toBe(503);
    t.time.now += 2 * 60_000;
    expect((await infer(t, device)).status).toBe(200);
  });
});

it("reads the approval form body within a bound even without Content-Length", async () => {
  const t = await setup();
  await t.send("POST", "/v1/auth/code", { email: USER });
  const token = new URL(t.mailer.link()).searchParams.get("t")!;
  const chunk = new TextEncoder().encode(`t=${token}&pad=${"x".repeat(8192)}`);
  const response = await t.call(new Request(`${ORIGIN}/v1/admin/approve`, {
    method: "POST", headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new ReadableStream({ start(controller) { controller.enqueue(chunk); controller.close(); } }), duplex: "half",
  } as RequestInit));
  expect(response.status).toBe(400);
  expect((await t.auth.user(USER))?.state).toBe("pending");
});

it("rate-limits request-state checks per IPv6 /64", async () => {
  const t = await setup();
  const requestToken = await t.requestAccess(USER);
  const check = (ip: string) => t.send("POST", "/v1/auth/request", { request_token: requestToken }, { "cf-connecting-ip": ip });
  for (let index = 0; index < 240; index += 1) expect((await check(`2001:db8:9:9:${index.toString(16)}::1`)).status).toBe(200);
  const limited = await check("2001:db8:9:9:ffff::2");
  expect([limited.status, (await limited.json() as { error: string }).error]).toEqual([429, "rate_limited"]);
  expect((await check("2001:db8:9:a::1")).status).toBe(200);
});

it("counts requests during the resend interval against the IP but not against the address", async () => {
  const t = await setup();
  await t.auth.allow(USER, t.time.now);
  let ip = 0;
  const from = () => ({ "cf-connecting-ip": `203.0.113.${ip++}`, origin: ORIGIN });
  expect((await t.send("POST", "/v1/auth/code", { email: USER }, from())).status).toBe(200);
  for (let index = 0; index < 10; index += 1) {
    t.time.now += 5_000;
    const waiting = await t.send("POST", "/v1/auth/code", { email: USER }, from());
    expect(waiting.status).toBe(429);
    expect((await waiting.json() as { retry_after_seconds: number }).retry_after_seconds).toBeLessThanOrEqual(60);
  }
  // Six per hour per address: the ten waiting requests above were not counted.
  const sent = [];
  for (let index = 0; index < 6; index += 1) {
    t.time.now += 61_000;
    sent.push((await t.send("POST", "/v1/auth/code", { email: USER }, from())).status);
  }
  expect(sent).toEqual([200, 200, 200, 200, 200, 429]);

  // From one IP, waiting requests do count: 1 code + 19 waiting use up 20 per hour.
  const other = "second@example.org";
  await t.auth.allow(other, t.time.now);
  const fixed = { "cf-connecting-ip": "198.51.100.77" };
  expect((await t.send("POST", "/v1/auth/code", { email: other }, fixed)).status).toBe(200);
  for (let index = 0; index < 19; index += 1) expect((await t.send("POST", "/v1/auth/code", { email: other }, fixed)).status).toBe(429);
  t.time.now += 61_000;
  const byIp = await t.send("POST", "/v1/auth/code", { email: other }, fixed);
  expect(byIp.status).toBe(429);
  expect((await byIp.json() as { retry_after_seconds: number }).retry_after_seconds).toBeGreaterThan(60);

  // Admin: the owner's waiting requests count against the IP (10 per hour); other
  // addresses get the usual answer meanwhile.
  const admin = { "cf-connecting-ip": "192.0.2.50", origin: ORIGIN };
  expect((await t.send("POST", "/v1/admin/session/code", { email: OWNER }, admin)).status).toBe(200);
  for (let index = 0; index < 8; index += 1) expect((await t.send("POST", "/v1/admin/session/code", { email: OWNER }, admin)).status).toBe(429);
  expect(await (await t.send("POST", "/v1/admin/session/code", { email: USER }, admin)).json()).toEqual({ state: "code_sent", retry_after_seconds: 60 });
  t.time.now += 61_000;
  expect((await t.send("POST", "/v1/admin/session/code", { email: OWNER }, admin)).status).toBe(429);
  expect(t.mailer.to(OWNER)).toHaveLength(1);
});

it("holds 300 s for each other user's inference in flight when admitting a health check", async () => {
  // An instant upstream: each health check counts its 1-second minimum.
  const t = await setup({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "750" }, async () => new Response("{}", { status: 200 }));
  await t.auth.allow(USER, t.time.now);
  const device = await t.login(USER);
  await t.auth.addGpuSeconds("other@example.org", "2026-10", 150);
  // 150 + 300 × (0 others + 1) = 450 ≤ 750.
  expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(200);
  // Another user's inference in flight moves the boundary by 300 s: 150 + 1 (above) + 300 × 2 = 751 > 750.
  await t.db.prepare("INSERT INTO gpu_slots (email, kind, hold_seconds, started_at, expires_at) VALUES (?, 'inference', 300, ?, ?)").bind("other@example.org", t.time.now, t.time.now + 2_100_000).run();
  const refused = await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device));
  expect([refused.status, (await refused.json() as { scope: string }).scope]).toEqual([429, "global"]);
  t.setEnv({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "751" });
  expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(200);
  // A health check holds only 30 s: another user's health check in flight moves the
  // boundary by 30 s, not 300 s: 152 + 30 + 300 = 482.
  await t.db.prepare("UPDATE gpu_slots SET kind = 'health', hold_seconds = 30").run();
  t.setEnv({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "481" });
  expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(429);
  t.setEnv({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "482" });
  expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(200);
  // The user's own inference in flight: the health check is answered at once.
  await t.db.prepare("INSERT INTO gpu_slots (email, kind, hold_seconds, started_at, expires_at) VALUES (?, 'inference', 300, ?, ?)").bind(USER, t.time.now, t.time.now + 2_100_000).run();
  expect(await (await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).json()).toEqual({ error: "gpu_busy", retry_after_seconds: 5 });
});

it("refuses a health check with the inference's global 429 when one more inference would not fit", async () => {
  const t = await setup({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "400" });
  await t.auth.allow(USER, t.time.now);
  const device = await t.login(USER);
  await t.auth.addGpuSeconds("other@example.org", "2026-10", 150);
  const health = await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device));
  expect([health.status, await health.json()]).toEqual([429, { error: "quota_exceeded", resets_at: "2026-11-01T00:00:00.000Z", scope: "global" }]);
  const payload = new Uint8Array([1]);
  const inference = await t.call(new Request(`${ORIGIN}/v1/cellpose/v1/cellpose`, {
    method: "POST", body: payload, headers: { ...t.bearer(device), "content-length": "1" },
  }));
  expect([inference.status, (await inference.json() as { scope: string }).scope]).toEqual([429, "global"]);
  t.setEnv({ ...BASE_ENV, GPU_MONTHLY_SECONDS: "450" });
  expect((await t.send("GET", "/v1/cellpose/health", undefined, t.bearer(device))).status).toBe(200);
  expect(t.gpuFetcher).toHaveBeenCalledTimes(1);
});
