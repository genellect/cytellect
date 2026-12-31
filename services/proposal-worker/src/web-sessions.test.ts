/**
 * The Web service's sign-in, called as the runtime calls it: through the Worker's two exports, against real SQLite with
 * every migration. `web` is the named entrypoint behind the Service Binding, `pc` the public address on the same database.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import example from "../../../fixtures/identity-statement.json";
import { D1AuthStore } from "./auth-store";
import { base64url, fromBase64url, sha256 } from "./http";
import type { Env } from "./index";
import { configuredMailer, RESEND_ENDPOINT } from "./mail";
import { CHECK_PERSON, checkPerson, sqliteDatabase } from "./test-support";
import { webCode, webVerify, type WebContext } from "./web-sessions";
import * as main from "./worker";

// The runtime provides this module; it does not exist in Node.
vi.mock("cloudflare:workers", () => ({ WorkerEntrypoint: class { constructor(readonly ctx: unknown, readonly env: unknown) {} } }));

const ORIGIN = "https://api.example.test";
const OWNER = "owner@example.org", USER = "researcher@example.org", STRANGER = "new.person@example.org";
const LAB = "11111111-1111-4111-8111-111111111111", OTHER_LAB = "22222222-2222-4222-8222-222222222222";
const LAB_NAMES: Record<string, string> = { [LAB]: "研究室 A", [OTHER_LAB]: "研究室 B" };
const START = Date.UTC(2027, 0, 5, 12), SECOND = 1000, MINUTE = 60 * SECOND, HOUR = 60 * MINUTE, DAY = 24 * HOUR;
const CLOSED = { status: 503, body: { detail: "account_cloud_unavailable" } };

const newKey = async (kid: string) => {
  const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]) as CryptoKeyPair;
  const { kty, crv, x, d } = await crypto.subtle.exportKey("jwk", pair.privateKey);
  return { jwk: { kty, crv, kid, x, d }, publicKey: pair.publicKey };
};
const KEY = await newKey("test-1");

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"], now: START }); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const pass = (milliseconds: number) => vi.setSystemTime(Date.now() + milliseconds);

interface Mail { to: string; subject: string; text: string }

async function setup(changes: Partial<Env> = {}) {
  const db = await sqliteDatabase();
  const env: Env = {
    DB: db, OWNER_EMAIL: OWNER, ADMIN_SIGNING_KEY: "s".repeat(48), ADMIN_ORIGIN: ORIGIN,
    RESEND_API_KEY: "re_test", MAIL_FROM: "Cytellect <noreply@mail.example.org>",
    WEB_ENVIRONMENT: "staging", IDENTITY_SIGNING_KEY: JSON.stringify(KEY.jwk), ...changes,
  };
  const mails: Mail[] = [], provider = { status: 200 };
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
    const { to: [to], subject, text } = JSON.parse(init.body as string) as { to: [string]; subject: string; text: string };
    if (provider.status === 200) mails.push({ to, subject, text });
    return new Response("{}", { status: provider.status });
  }));
  const web = new main.WebSessions({ waitUntil() {} }, env);
  // The old way in, by a code in a mail, has no door any more (web-entrypoint.ts): the admin page still shows its requests.
  const old = (): WebContext => ({ env, auth: new D1AuthStore(db), mailer: configuredMailer(env), now: Date.now(), environment: env.WEB_ENVIRONMENT, signingKey: env.IDENTITY_SIGNING_KEY, clock: Date.now, gpuFetcher: fetch });
  /** Each request comes from its own address unless one is given, so that only the limit under test applies. */
  let address = 0;
  const ip = () => `198.51.${(address += 1) >> 8}.${address & 255}`;
  const pc = async (method: string, path: string, body?: unknown, headers: Record<string, string> = {}) => {
    const response = await main.default.fetch(new Request(`${ORIGIN}${path}`, {
      method, headers: { "cf-connecting-ip": ip(), "content-type": "application/json", ...headers },
      body: body === undefined ? undefined : JSON.stringify(body),
    }), env);
    const text = await response.text();
    return { status: response.status, body: text ? JSON.parse(text) as Record<string, unknown> : null };
  };
  const run = (sql: string, ...values: unknown[]) => db.prepare(sql).bind(...values).run();
  const rows = async (sql: string, ...values: unknown[]) => (await db.prepare(sql).bind(...values).all()).results;
  const mailedCode = (to: string) => /\d{6}/.exec(mails.filter((mail) => mail.to === to).at(-1)?.text ?? "")?.[0] ?? "";
  /** The person in a lab, without what the admin page does besides. */
  const join = async (email: string, role = "member", lab = LAB) => {
    await run("INSERT INTO users (email, state, created_at) VALUES (?, 'pending', ?) ON CONFLICT (email) DO NOTHING", email, START);
    await run("INSERT OR IGNORE INTO labs (id, name, created_at) VALUES (?, ?, ?)", lab, LAB_NAMES[lab], START);
    await run("INSERT INTO lab_members (lab_id, user_id, role, joined_at) SELECT ?, id, ?, ? FROM users WHERE email = ?", lab, role, START, email);
  };
  const allowPc = (email: string) => new D1AuthStore(db).allow(email, START);
  const code = (email: unknown, from = ip()) => webCode(old(), { email }, { ip: from });
  /** Asks for access; the name of the lab is part of it. */
  const apply = (email: string, lab: unknown = "研究室 A") => webCode(old(), { email, lab }, { ip: ip() });
  const verify = (email: unknown, value: unknown, from = ip()) => webVerify(old(), { email, code: value }, { ip: from });
  const signIn = async (email: string) => {
    expect((await code(email)).body.state).toBe("code_sent");
    const { status, body, session } = await verify(email, mailedCode(email));
    expect([status, body.state]).toEqual([200, "allowed"]);
    return session!;
  };
  const pcSignIn = async (email: string) => {
    expect((await pc("POST", "/v1/auth/code", { email })).body).toEqual({ state: "code_sent", retry_after_seconds: 60 });
    const { body } = await pc("POST", "/v1/auth/verify", { email, code: mailedCode(email) });
    return { authorization: `Bearer ${body!.device_token as string}` };
  };
  return { db, env, mails, provider, web, pc, run, rows, mailedCode, join, allowPc, code, apply, verify, signIn, pcSignIn };
}

/** Holds the first `count` callers of a store method after their read until all have read, so that each acts on the same state. */
function together(method: "code" | "labMember", count: number) {
  const read = D1AuthStore.prototype[method] as (...values: unknown[]) => Promise<unknown>;
  let arrived = 0, open!: () => void;
  const gate = new Promise<void>((resolve) => { open = resolve; });
  vi.spyOn(D1AuthStore.prototype, method).mockImplementation(async function (this: D1AuthStore, ...values: unknown[]) {
    const row = await read.apply(this, values);
    if ((arrived += 1) === count) open();
    await gate;
    return row as never;
  });
}

const wrongFor = (code: string) => code === "123456" ? "654321" : "123456";
const claims = (part: string) => JSON.parse(new TextDecoder().decode(fromBase64url(part)!)) as Record<string, unknown>;

describe("a request to use the Web service", () => {
  it("first asks for the name of the lab, and until then records nothing and tells nobody", async () => {
    const t = await setup();
    expect(await t.code("  New.Person@Example.ORG ")).toEqual({ status: 200, body: { state: "lab_required", email: STRANGER } });
    const wrong = ["", "  ", "あ".repeat(81), "一行目\n二行目", "研究室 https://attacker.example", "WWW.attacker.example", "研究室\u202e", "\u200b", "\u3164", 42, null, ["研究室"]];
    for (const [index, lab] of wrong.entries()) {
      expect([lab, await t.apply(`p${index}@example.org`, lab)]).toEqual([lab, { status: 422, body: { detail: "account_lab_invalid" } }]);
    }
    expect([await t.rows("SELECT * FROM users"), t.mails]).toEqual([[], []]);
  });

  it("is recorded and told to the owner once; no code is sent and the PC edition's approval is not touched", async () => {
    const t = await setup();
    expect(await t.apply("  New.Person@Example.ORG ", " 研究室 A ")).toEqual({ status: 200, body: { state: "pending_approval", email: STRANGER } });
    pass(DAY);
    // Whoever types the address again changes nothing: neither with another name nor without one.
    expect((await t.apply(STRANGER, "研究室 B")).body).toEqual({ state: "pending_approval", email: STRANGER });
    expect((await t.code(STRANGER)).body).toEqual({ state: "pending_approval", email: STRANGER });
    const link = `${ORIGIN.replaceAll(".", "\\.")}/v1/admin/approve\\?t=[A-Za-z0-9_-]+\\.[A-Za-z0-9_-]+`;
    expect(t.mails).toEqual([{
      to: OWNER, subject: "Cytellect の Web アプリの利用申請",
      text: expect.stringMatching(new RegExp(`^${STRANGER.replaceAll(".", "\\.")} から、Web アプリの利用申請がありました。\n申請した人が書いた研究室の名前: 研究室 A\n\n`
        + `承認する場合は、次のリンクを開いて「承認」を押してください（7 日間、1 回だけ有効）。\n${link}\n\n管理ページ: ${ORIGIN}/admin\n$`)),
    }]);
    expect(await t.rows("SELECT email, state, created_at, web_requested_at, web_requested_lab, web_notified_at, requested_at, notified_at, approved_at FROM users"))
      .toEqual([{
        email: STRANGER, state: "pending", created_at: START, web_requested_at: START, web_requested_lab: "研究室 A", web_notified_at: START, requested_at: null, notified_at: null, approved_at: null,
      }]);
    expect(await t.rows("SELECT * FROM web_login_codes")).toEqual([]);
    // The PC edition's own request goes on as before: recorded apart, with its own approval link.
    expect((await t.pc("POST", "/v1/auth/code", { email: STRANGER })).body).toMatchObject({ state: "pending_approval", request_token: expect.any(String) });
    expect(t.mails.map((mail) => mail.subject)).toEqual(["Cytellect の Web アプリの利用申請", "Cytellect の利用申請"]);
    expect(t.mails[1].text).toContain("/v1/admin/approve?t=");
  });

  it("is told to the owner again when the person asks after the link in the first mail has expired", async () => {
    const t = await setup();
    await t.apply(STRANGER);
    pass(7 * DAY - 1);
    await t.code(STRANGER);
    expect(t.mails).toHaveLength(1);
    pass(1);
    await t.code(STRANGER);
    await t.code(STRANGER);
    expect(t.mails).toHaveLength(2);
  });

  it("names no link when the owner's page has no address of its own", async () => {
    const t = await setup({ ADMIN_ORIGIN: undefined });
    await t.apply(STRANGER);
    expect(t.mails[0].text).toBe(`${STRANGER} から、Web アプリの利用申請がありました。\n申請した人が書いた研究室の名前: 研究室 A\n\n管理ページの「承認待ち」で、「承認」を押してください。\n`);
  });

  it("is told to the owner once when two first requests arrive together, with the name that was recorded first", async () => {
    const t = await setup(), record = D1AuthStore.prototype.requestWeb;
    together("labMember", 2);
    // The one that recorded its name goes on last: the other one tells the owner.
    let recorded!: () => void, told!: () => void;
    const first = new Promise<void>((resolve) => { recorded = resolve; }), other = new Promise<void>((resolve) => { told = resolve; });
    vi.spyOn(D1AuthStore.prototype, "requestWeb").mockImplementation(async function (this: D1AuthStore, email, lab, now) {
      if (lab === "研究室 B") await first;
      const name = await record.call(this, email, lab, now);
      if (lab === "研究室 A") { recorded(); await other; }
      return name;
    });
    const answers = await Promise.all([t.apply(STRANGER, "研究室 A"), t.apply(STRANGER.toUpperCase(), "研究室 B").finally(told)]);
    expect(answers.map((item) => item.body.state)).toEqual(["pending_approval", "pending_approval"]);
    expect(await t.rows("SELECT web_requested_lab FROM users")).toEqual([{ web_requested_lab: "研究室 A" }]);
    expect(t.mails.map((mail) => mail.text.split("\n")[1])).toEqual(["申請した人が書いた研究室の名前: 研究室 A"]);
  });

  it("from someone who already uses the PC edition leaves that login as it is", async () => {
    const t = await setup();
    await t.allowPc(USER);
    await t.run("UPDATE users SET gpu_seconds_month = 600 WHERE email = ?", USER);
    const device = await t.pcSignIn(USER), before = await t.rows("SELECT * FROM users");
    expect((await t.code(USER)).body).toEqual({ state: "lab_required", email: USER });
    expect((await t.apply(USER)).body).toEqual({ state: "pending_approval", email: USER });
    expect(await t.rows("SELECT * FROM users")).toEqual([{ ...before[0], web_requested_at: START, web_requested_lab: "研究室 A", web_notified_at: START }]);
    expect((await t.pc("GET", "/v1/auth/status", undefined, device)).body).toMatchObject({ state: "allowed", limits: { gpu_seconds_month: 600 } });
  });

  it("is recorded, and told with the person's next request, when the owner's notices for the day are used up, by both logins together, or cannot be sent", async () => {
    const t = await setup();
    for (let index = 0; index < 10; index += 1) {
      await t.apply(`web-${index}@example.org`);
      await t.pc("POST", "/v1/auth/code", { email: `pc-${index}@example.org` });
    }
    expect(t.mails).toHaveLength(20);
    expect((await t.apply(STRANGER)).body.state).toBe("pending_approval");
    expect(t.mails).toHaveLength(20);
    pass(DAY);
    t.provider.status = 500;
    expect(await t.apply("later@example.org")).toEqual({ status: 200, body: { state: "pending_approval", email: "later@example.org" } });
    expect(await t.rows("SELECT email FROM users WHERE web_requested_at IS NOT NULL AND email IN (?, 'later@example.org') ORDER BY email", STRANGER))
      .toEqual([{ email: "later@example.org" }, { email: STRANGER }]);
    expect(t.mails).toHaveLength(20);
    t.provider.status = 200;
    for (const email of [STRANGER, "later@example.org", STRANGER, "later@example.org"]) await t.code(email);
    expect(t.mails.slice(20).map((mail) => [mail.to, mail.text.split(" ")[0]])).toEqual([[OWNER, STRANGER], [OWNER, "later@example.org"]]);
  });
});

describe("signing in", () => {
  it("works for a person who asked after one press of the owner on the admin page, and stops after another", async () => {
    const t = await setup({ WEB_APP_ORIGIN: "https://app.example.test" }), admin = "a".repeat(43);
    await t.run("INSERT INTO admin_sessions (hash, email, expires_at) VALUES (?, ?, ?)", await sha256(admin), OWNER, START + DAY);
    const act = (body: unknown) => t.pc("POST", "/v1/admin/labs", body, { origin: ORIGIN, cookie: `__Host-cytellect_admin=${admin}` });
    expect((await t.apply(STRANGER)).body.state).toBe("pending_approval");
    const { status, body } = await act({ action: "create", name: "研究室 A", email: STRANGER });
    expect([status, body]).toEqual([200, { lab: expect.any(String), notified: true }]);
    expect(t.mails.at(-1)).toMatchObject({ to: STRANGER, text: expect.stringContaining("\nhttps://app.example.test\n") });
    const session = await t.signIn(STRANGER);
    expect((await t.web.me(session)).body).toEqual({ state: "allowed", user: expect.any(String), email: STRANGER, role: "owner", lab: { id: body!.lab, name: "研究室 A" }, environment: "staging" });
    expect(await t.web.identity(session)).toMatchObject({ statement: expect.any(String) });
    await act({ action: "close", lab: body!.lab });
    expect([(await t.web.me(session)).status, await t.web.identity(session)]).toEqual([401, { detail: "session_required" }]);
  });

  it("exchanges a member's code once for a session, of which only the hash is stored", async () => {
    const t = await setup();
    await t.join(USER, "owner");
    expect(await t.code(" Researcher@Example.ORG ")).toEqual({ status: 200, body: { state: "code_sent", email: USER, retry_after_seconds: 60 } });
    expect(t.mails).toEqual([{ to: USER, subject: "Cytellect のログイン番号", text: expect.stringContaining("10 分間有効") }]);
    const code = t.mailedCode(USER);
    expect(await t.verify(USER, wrongFor(code))).toEqual({ status: 400, body: { detail: "account_code_invalid", attempts_left: 4 } });
    const { session, ...answer } = await t.verify(USER.toUpperCase(), ` ${code.slice(0, 3)} ${code.slice(3)} `);
    const body = { state: "allowed", user: expect.stringMatching(/^[0-9a-f-]{36}$/), email: USER, role: "owner", lab: { id: LAB, name: "研究室 A" }, environment: "staging" };
    expect(answer).toEqual({ status: 200, body });
    expect(session).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(await t.verify(USER, code)).toEqual({ status: 400, body: { detail: "account_code_expired" } });
    expect(await t.web.me(session!)).toEqual({ status: 200, body });
    expect(await t.rows("SELECT hash, created_at, last_used_at, expires_at, revoked_at FROM web_sessions"))
      .toEqual([{ hash: await sha256(session!), created_at: START, last_used_at: START, expires_at: START + 90 * DAY, revoked_at: null }]);
    const tables = (await t.rows("SELECT name FROM sqlite_master WHERE type = 'table'")).map((row) => row.name as string);
    const stored = JSON.stringify(await Promise.all(tables.map((table) => t.rows(`SELECT * FROM ${table}`))));
    expect(stored).not.toContain(session);
    expect(stored).not.toContain(`"${code}"`);
  });

  it("needs a lab, not the PC edition's approval, and gives no PC access", async () => {
    const t = await setup();
    await t.join(USER);
    await t.signIn(USER);
    expect(await t.rows("SELECT state FROM users WHERE email = ?", USER)).toEqual([{ state: "pending" }]);
    expect((await t.pc("POST", "/v1/auth/code", { email: USER })).body).toMatchObject({ state: "pending_approval" });
    // The service's owner is always allowed on the PC, but is in no lab either until someone adds them.
    expect((await t.code(OWNER)).body).toEqual({ state: "lab_required", email: OWNER });
  });

  it("gives one session when two verifications of one code arrive together", async () => {
    const t = await setup();
    await t.join(USER);
    await t.code(USER);
    const code = t.mailedCode(USER);
    together("code", 2);
    const answers = await Promise.all([t.verify(USER, code), t.verify(USER, code)]);
    expect(answers.map((item) => item.body.state ?? item.body.detail).sort()).toEqual(["account_code_expired", "allowed"]);
    expect(answers.filter((item) => item.session !== undefined)).toHaveLength(1);
    expect(await t.rows("SELECT COUNT(*) AS n FROM web_sessions")).toEqual([{ n: 1 }]);
  });

  it("refuses a code after ten minutes, after five wrong ones, and one that is not six digits", async () => {
    const t = await setup();
    await t.join(USER);
    await t.code(USER);
    pass(10 * MINUTE);
    expect((await t.verify(USER, t.mailedCode(USER))).body).toEqual({ detail: "account_code_expired" });
    await t.code(USER);
    const code = t.mailedCode(USER), tried = [];
    for (const value of [wrongFor(code), `${code}0`, undefined, { code }]) tried.push((await t.verify(USER, value)).body);
    expect(tried).toEqual([4, 3, 2, 1].map((left) => ({ detail: "account_code_invalid", attempts_left: left })));
    expect(await t.verify(USER, wrongFor(code))).toEqual({ status: 400, body: { detail: "account_code_attempts_exhausted" } });
    expect(await t.verify(USER, code)).toEqual({ status: 400, body: { detail: "account_code_attempts_exhausted" } });
    expect(await t.rows("SELECT COUNT(*) AS n FROM web_sessions")).toEqual([{ n: 0 }]);
  });

  it("answers for an address without a code, and for no address, as the PC login does", async () => {
    const t = await setup();
    expect(await t.verify(STRANGER, "123456")).toEqual({ status: 400, body: { detail: "account_code_expired" } });
    for (const value of ["not an address", "", undefined, 42, { email: USER }, `${"a".repeat(250)}@example.org`]) {
      expect(await t.code(value)).toEqual({ status: 422, body: { detail: "account_email_invalid" } });
      expect(await t.verify(value, "123456")).toEqual({ status: 422, body: { detail: "account_email_invalid" } });
    }
  });
});

describe("limits, counted together with the PC login", () => {
  /** Someone who may use both logins, asking for codes at each in turn and in changing spellings of the address. */
  async function both() {
    const t = await setup();
    await t.join(USER);
    await t.allowPc(USER);
    const ask = async (turn: number) => {
      const email = turn % 3 ? USER : ` ${USER.toUpperCase()} `;
      return (turn % 2 ? await t.pc("POST", "/v1/auth/code", { email }) : await t.code(email)).status;
    };
    return { ...t, ask };
  }

  it("sends at most six codes an hour and ten a day to one address", async () => {
    const t = await both(), sent = [];
    for (let turn = 0; turn < 8; turn += 1) { sent.push(await t.ask(turn)); pass(61 * SECOND); }
    expect(sent).toEqual([200, 200, 200, 200, 200, 200, 429, 429]);
    pass(HOUR);
    const later = [];
    for (let turn = 0; turn < 6; turn += 1) { later.push(await t.ask(turn)); pass(61 * SECOND); }
    expect(later).toEqual([200, 200, 200, 200, 429, 429]);
    expect(t.mails).toHaveLength(10);
    pass(HOUR);
    const refused = await t.code(USER);
    expect(refused).toEqual({ status: 429, body: { detail: "account_rate_limited", retry_after_seconds: expect.any(Number) } });
    expect(refused.body.retry_after_seconds).toBeGreaterThan(12 * 3600);
  });

  it("answers at most twenty code requests and thirty checks an hour from one client (IPv6: one /64)", async () => {
    const t = await setup();
    const from = (index: number) => `2001:db8:5:6:${index.toString(16)}::1`;
    const pcFrom = (index: number) => ({ "cf-connecting-ip": from(index) });
    for (let index = 0; index < 10; index += 1) {
      expect((await t.code(`web-${index}@example.org`, from(index))).status).toBe(200);
      expect((await t.pc("POST", "/v1/auth/code", { email: `pc-${index}@example.org` }, pcFrom(index))).status).toBe(200);
    }
    expect(await t.code(STRANGER, from(99))).toEqual({ status: 429, body: { detail: "account_rate_limited", retry_after_seconds: 3600 } });
    expect((await t.pc("POST", "/v1/auth/code", { email: STRANGER }, pcFrom(99))).status).toBe(429);
    for (let index = 0; index < 15; index += 1) {
      expect((await t.verify(USER, "123456", from(index))).status).toBe(400);
      expect((await t.pc("POST", "/v1/auth/verify", { email: USER, code: "123456" }, pcFrom(index))).status).toBe(400);
    }
    expect((await t.verify(USER, "123456", from(99))).body.detail).toBe("account_rate_limited");
    expect((await t.pc("POST", "/v1/auth/verify", { email: USER, code: "123456" }, pcFrom(99))).status).toBe(429);
    // A client whose address did not reach this service is not a client without limits.
    for (let index = 0; index < 20; index += 1) await t.code(`x-${index}@example.org`, "");
    expect((await t.code(STRANGER, "")).status).toBe(429);
  });

  it("waits 60 seconds between two codes, without counting the early request against the address", async () => {
    const t = await setup();
    await t.join(USER);
    await t.code(USER);
    for (let index = 0; index < 8; index += 1) {
      pass(5 * SECOND);
      expect(await t.code(USER.toUpperCase())).toEqual({ status: 429, body: { detail: "account_rate_limited", retry_after_seconds: 55 - 5 * index } });
    }
    pass(20 * SECOND);
    expect((await t.code(USER)).body.state).toBe("code_sent");
  });

  it("keeps the two logins' codes and wrong attempts apart, and never lets one code open the other login", async () => {
    const t = await setup();
    await t.join(USER);
    await t.allowPc(USER);
    await t.code(USER);
    const webCode = t.mailedCode(USER);
    await t.pc("POST", "/v1/auth/code", { email: USER });
    const pcCode = t.mailedCode(USER);
    expect((await t.verify(USER, pcCode)).body).toEqual({ detail: "account_code_invalid", attempts_left: 4 });
    for (let left = 4; left > 0; left -= 1) {
      expect((await t.pc("POST", "/v1/auth/verify", { email: USER, code: webCode })).body).toEqual({ error: "code_invalid", attempts_left: left });
    }
    expect((await t.pc("POST", "/v1/auth/verify", { email: USER, code: webCode })).body).toEqual({ error: "too_many_attempts" });
    expect((await t.pc("POST", "/v1/auth/verify", { email: USER, code: pcCode })).body).toEqual({ error: "too_many_attempts" });
    expect((await t.verify(USER, webCode)).body.state).toBe("allowed");
  });

  it("locks the Web login of an address for a day after twenty wrong codes, and leaves the PC login open", async () => {
    const t = await setup();
    await t.join(USER);
    await t.allowPc(USER);
    const answers = [];
    for (let round = 0; round < 4; round += 1) {
      expect((await t.code(USER)).body.state).toBe("code_sent");
      for (let index = 0; index < 5; index += 1) answers.push((await t.verify(USER, wrongFor(t.mailedCode(USER)))).body.detail);
      pass(61 * SECOND);
    }
    expect(answers.filter((detail) => detail === "account_rate_limited")).toHaveLength(1);
    expect(answers.at(-1)).toBe("account_rate_limited");
    expect((await t.code(USER)).body).toEqual({ detail: "account_rate_limited", retry_after_seconds: 86_400 - 61 });
    expect((await t.verify(USER, t.mailedCode(USER))).status).toBe(429);
    await t.pcSignIn(USER);
    pass(DAY);
    await t.signIn(USER);
  });
});

describe("a session", () => {
  it("lasts 90 days from its last use, which is written at most once an hour", async () => {
    const t = await setup();
    await t.join(USER);
    const session = await t.signIn(USER);
    const used = async () => (await t.rows("SELECT last_used_at, expires_at FROM web_sessions"))[0];
    pass(HOUR - 1);
    expect((await t.web.me(session)).status).toBe(200);
    expect(await used()).toEqual({ last_used_at: START, expires_at: START + 90 * DAY });
    pass(1);
    expect((await t.web.me(session)).status).toBe(200);
    expect(await used()).toEqual({ last_used_at: START + HOUR, expires_at: START + HOUR + 90 * DAY });
    pass(90 * DAY - 1);
    expect(await t.web.identity(session)).toMatchObject({ statement: expect.any(String) });
    pass(90 * DAY);
    expect(await t.web.me(session)).toEqual({ status: 401, body: { detail: "session_required" } });
    expect(await t.web.identity(session)).toEqual({ detail: "session_required" });
  });

  it.each([
    ["the person left the lab", ["UPDATE lab_members SET removed_at = 1"], { state: "lab_required", email: USER }, 200],
    ["the person left the lab and asked again", ["UPDATE lab_members SET removed_at = 1", "UPDATE users SET web_requested_at = 1, web_requested_lab = '研究室 B'"],
      { state: "pending_approval", email: USER }, 200],
    ["the person was revoked", ["UPDATE users SET state = 'revoked'"], { state: "revoked" }, 403],
    ["the lab was closed", ["UPDATE labs SET state = 'closed', closed_at = 1"], { state: "revoked" }, 200],
  ])("ends at the next check when %s", async (_reason, changes, answer, pcStatus) => {
    const t = await setup();
    await t.join(USER);
    await t.allowPc(USER);
    const session = await t.signIn(USER), device = await t.pcSignIn(USER);
    pass(MINUTE);
    await t.code(USER);
    for (const change of changes) await t.run(change);
    expect(await t.web.me(session)).toEqual({ status: 401, body: { detail: "session_required" } });
    expect(await t.web.identity(session)).toEqual({ detail: "session_required" });
    // A code sent before the change no longer signs in, and no new one is sent.
    expect(await t.verify(USER, t.mailedCode(USER))).toEqual({ status: 200, body: answer });
    pass(MINUTE);
    expect(await t.code(USER)).toEqual({ status: 200, body: answer });
    expect(await t.rows("SELECT COUNT(*) AS n FROM web_sessions")).toEqual([{ n: 1 }]);
    // Leaving a lab is not a matter of the PC edition; being revoked always was.
    expect((await t.pc("GET", "/v1/auth/status", undefined, device)).status).toBe(pcStatus);
  });

  it("takes no request from a member of a closed lab, which the owner could not answer", async () => {
    const t = await setup();
    await t.join(USER);
    await t.run("UPDATE labs SET state = 'closed', closed_at = 1");
    expect(await t.code(USER)).toEqual({ status: 200, body: { state: "revoked" } });
    expect(t.mails).toEqual([]);
    expect(await t.rows("SELECT web_requested_at, web_notified_at FROM users")).toEqual([{ web_requested_at: null, web_notified_at: null }]);
    await t.run("UPDATE labs SET state = 'active', closed_at = NULL");
    pass(MINUTE);
    expect((await t.code(USER)).body).toMatchObject({ state: "code_sent" });
  });

  it("does not come back when a revoked person is allowed again: like a PC, the browser signs in anew", async () => {
    const t = await setup();
    await t.join(USER);
    const session = await t.signIn(USER), auth = new D1AuthStore(t.db);
    await auth.revoke(USER, Date.now());
    await auth.allow(USER, Date.now());
    expect((await t.web.me(session)).status).toBe(401);
    pass(MINUTE);
    const again = await t.signIn(USER);
    expect((await t.web.me(again)).status).toBe(200);
  });

  it("follows the person to another lab", async () => {
    const t = await setup();
    await t.join(USER, "owner");
    const session = await t.signIn(USER);
    await t.run("UPDATE lab_members SET removed_at = 1");
    await t.join(USER, "member", OTHER_LAB);
    expect((await t.web.me(session)).body).toMatchObject({ role: "member", lab: { id: OTHER_LAB, name: "研究室 B" } });
  });

  it("ends by logging out, that session alone; unknown and malformed values change nothing", async () => {
    const t = await setup();
    await t.join(USER);
    const first = await t.signIn(USER);
    pass(MINUTE);
    const second = await t.signIn(USER);
    const values = ["", "x", "A".repeat(43), `${first}A`, `${first} `, "' OR 1=1 --", undefined, null, 42, { first }] as string[];
    for (const value of values) {
      expect(await t.web.me(value)).toEqual({ status: 401, body: { detail: "session_required" } });
      expect(await t.web.identity(value)).toEqual({ detail: "session_required" });
      expect(await t.web.logout(value)).toEqual({ status: 204, body: {} });
    }
    expect(await t.web.logout(first)).toEqual({ status: 204, body: {} });
    expect([(await t.web.me(first)).status, (await t.web.me(second)).status]).toEqual([401, 200]);
    expect(await t.rows("SELECT hash FROM web_sessions")).toEqual([{ hash: await sha256(second) }]);
  });
});

describe("the test-only person of staging (check-person of scripts/cloud_setup.py)", () => {
  it("represents its own lab, and neither the relay nor its statement opens another one", async () => {
    const t = await setup(), kept = ["users", "labs", "lab_members", "web_sessions", "user_identities"];
    await t.join(USER, "owner");
    const theirs = await t.signIn(USER), session = await checkPerson(t.db).begin();
    const all = () => Promise.all(kept.map((name) => t.rows(`SELECT * FROM ${name} ORDER BY 1, 2`))), before = await all();
    const { status, body } = await t.web.me(session);
    expect([status, body]).toEqual([200, {
      state: "allowed", user: expect.stringMatching(/^[0-9a-f-]{36}$/), email: CHECK_PERSON.email, role: "owner", lab: { id: CHECK_PERSON.lab, name: CHECK_PERSON.name }, environment: "staging",
    }]);
    const { statement } = await t.web.identity(session) as { statement: string };
    expect(claims(statement.split(".")[1])).toMatchObject({ sub: body.user, lab: CHECK_PERSON.lab, role: "owner" });
    expect(LAB).not.toBe(CHECK_PERSON.lab);

    // On the public address, which staging does not have: what the owner's page does with labs and people, the PC edition and the AI.
    const headers = { cookie: `__Host-cytellect-session=${session}; __Host-cytellect_admin=${session}`, authorization: `Bearer ${session}`, origin: ORIGIN, "x-cytellect-request": "1" };
    const about = { lab: LAB, email: USER, name: "ほか", limit_usd: 1, proposal_usd_month: 1, gpu_seconds_month: 1 };
    const asked: [string, string, unknown?][] = [
      ["GET", "/v1/admin/labs"], ["GET", "/v1/admin/users"], ["GET", "/v1/auth/status"],
      ...["create", "rename", "limits", "close", "reopen", "add_member", "remove_member", "representative"].map((action): [string, string, unknown] => ["POST", "/v1/admin/labs", { ...about, action }]),
      ...["allow", "revoke", "restore", "decline", "limits"].map((action): [string, string, unknown] => ["POST", "/v1/admin/users", { ...about, action }]),
      ["POST", "/v1/admin/invitations", {}], ["POST", "/v1/devices", { invitation: session }], ["POST", "/v1/proposals", {}], ["POST", "/v1/discussions", {}],
    ];
    for (const [method, path, sent] of asked) {
      const answer = await t.pc(method, path, sent, headers);
      expect([path, sent, answer.status]).toEqual([path, sent, path === "/v1/devices" ? 403 : 401]);
      expect(JSON.stringify(answer.body)).not.toMatch(new RegExp(`${LAB}|${USER}|${LAB_NAMES[LAB]}`));
    }
    expect(await all()).toEqual(before);
    expect((await t.web.logout(session)).status).toBe(204);
    expect([(await t.web.me(session)).status, (await t.web.me(theirs)).body.lab]).toEqual([401, { id: LAB, name: LAB_NAMES[LAB] }]);
  });

  it("is refused at the next question after --revoke, and the hourly extension does not revive the session", async () => {
    const t = await setup(), check = checkPerson(t.db), session = await check.begin();
    const row = async () => (await t.rows("SELECT last_used_at, expires_at, revoked_at FROM web_sessions"))[0];
    expect(await row()).toEqual({ last_used_at: START, expires_at: START + 90 * DAY, revoked_at: null });
    pass(2 * HOUR);
    expect((await t.web.me(session)).status).toBe(200);
    expect(await row()).toEqual({ last_used_at: START + 2 * HOUR, expires_at: START + 2 * HOUR + 90 * DAY, revoked_at: null });
    // The command comes between the look and the extension of a request that is under way.
    pass(2 * HOUR);
    const extend = D1AuthStore.prototype.touchWebSession;
    const during = vi.spyOn(D1AuthStore.prototype, "touchWebSession").mockImplementation(async function (this: D1AuthStore, ...given) { check.revoke(); await extend.apply(this, given); });
    await t.web.identity(session);
    expect(during).toHaveBeenCalledTimes(1);
    const ended = { last_used_at: START + 2 * HOUR, expires_at: START + 2 * HOUR + 90 * DAY, revoked_at: START + 4 * HOUR };
    for (const wait of [0, HOUR, 30 * DAY]) {
      pass(wait);
      expect([await t.web.me(session), await t.web.identity(session)]).toEqual([{ status: 401, body: { detail: "session_required" } }, { detail: "session_required" }]);
      expect(await row()).toEqual(ended);
    }
  });

  it("ends 90 days after its last use, and with the next value", async () => {
    const t = await setup(), check = checkPerson(t.db), first = await check.begin();
    pass(90 * DAY - 1);
    expect((await t.web.me(first)).status).toBe(200);
    pass(90 * DAY);
    expect((await t.web.me(first)).status).toBe(401);
    const second = await check.begin();
    expect((await t.web.me(second)).status).toBe(200);
    const third = await check.begin();
    expect(await Promise.all([first, second, third].map(async (value) => (await t.web.me(value)).status))).toEqual([401, 401, 200]);
    expect(await t.rows("SELECT COUNT(*) AS n FROM users UNION ALL SELECT COUNT(*) FROM labs")).toEqual([{ n: 1 }, { n: 1 }]);
  });
});

describe("the identity statement", () => {
  it("names the user, lab and role by number for five minutes, signed with the configured key", async () => {
    const t = await setup();
    await t.join(USER, "admin");
    const session = await t.signIn(USER), answer = await t.web.identity(session);
    if (!("statement" in answer)) throw new Error("no statement");
    const [header, payload, signature, ...rest] = answer.statement.split(".");
    expect(rest).toEqual([]);
    const iat = START / 1000, [{ id }] = await t.rows("SELECT id FROM users WHERE email = ?", USER);
    expect(claims(header)).toEqual({ alg: "EdDSA", kid: "test-1" });
    // Nothing else: neither the address nor the lab's name leaves this service with a request.
    expect(claims(payload)).toEqual({ iss: "cytellect-relay", aud: "cytellect-api:staging", sub: id, lab: LAB, role: "admin", iat, exp: iat + 300 });
    expect(answer.expires_at).toBe(iat + 300);
    const valid = (text: string) => crypto.subtle.verify({ name: "Ed25519" }, KEY.publicKey, fromBase64url(signature) as Uint8Array<ArrayBuffer>, new TextEncoder().encode(text));
    expect(await valid(`${header}.${payload}`)).toBe(true);
    expect(await valid(`${header}.${payload.slice(0, -1)}`)).toBe(false);

    // The other environment has its own audience, and an exchanged key is used at once.
    const next = await newKey("test-2");
    t.env.WEB_ENVIRONMENT = "production";
    t.env.IDENTITY_SIGNING_KEY = JSON.stringify(next.jwk);
    const exchanged = await t.web.identity(session);
    if (!("statement" in exchanged)) throw new Error("no statement");
    const parts = exchanged.statement.split(".");
    expect([claims(parts[0]).kid, claims(parts[1]).aud]).toEqual(["test-2", "cytellect-api:production"]);
    expect(await crypto.subtle.verify({ name: "Ed25519" }, next.publicKey, fromBase64url(parts[2]) as Uint8Array<ArrayBuffer>,
      new TextEncoder().encode(`${parts[0]}.${parts[1]}`))).toBe(true);
  });

  it("stays as the hosted API reads it: the API's tests open fixtures/identity-statement.json, written here", async () => {
    const { environment, identity: { user, lab, role }, statement, expires_at } = example, [publicKey] = example.keys.keys;
    const t = await setup({ WEB_ENVIRONMENT: environment, IDENTITY_SIGNING_KEY: JSON.stringify({ ...publicKey, d: base64url(new Uint8Array(32).fill(1)) }) });
    await t.run("INSERT INTO users (id, email, state, created_at) VALUES (?, ?, 'pending', ?)", user, USER, START);
    await t.join(USER, role, lab);
    const session = await t.signIn(USER);
    vi.setSystemTime(example.signed_at * 1000);
    // Where this fails, a deployed API may refuse everyone: it has to read the new form before the relay writes it.
    expect(await t.web.identity(session)).toEqual({ statement: statement.join("."), expires_at });
  });

  it("is not issued without a usable key or a known environment, and the key is never told", async () => {
    const t = await setup();
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name));
    await t.join(USER);
    const session = await t.signIn(USER), { jwk } = KEY;
    const { publicKey } = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]) as CryptoKeyPair;
    const unusable = [undefined, "", "{}", "null", JSON.stringify(jwk).slice(0, -1), `${jwk.d}`, JSON.stringify({ ...jwk, d: undefined }), JSON.stringify({ ...jwk, kid: undefined }),
      JSON.stringify({ ...jwk, kid: "a b" }), JSON.stringify({ ...jwk, d: "short" }), JSON.stringify({ keys: [jwk] }),
      JSON.stringify({ ...await crypto.subtle.exportKey("jwk", publicKey), kid: "test-1" })];
    for (const value of unusable) {
      t.env.IDENTITY_SIGNING_KEY = value;
      expect(await t.web.identity(session)).toEqual({ detail: "account_cloud_unavailable" });
    }
    t.env.IDENTITY_SIGNING_KEY = JSON.stringify(jwk);
    for (const value of [undefined, "", "Production", "local"]) {
      t.env.WEB_ENVIRONMENT = value;
      expect(await t.web.identity(session)).toEqual({ detail: "account_cloud_unavailable" });
      // A missing setting is this service's fault: the browser keeps its session, and nobody signs in meanwhile.
      expect(await t.web.me(session)).toEqual(CLOSED);
      expect([await t.code(USER), await t.verify(USER, "123456")]).toEqual([CLOSED, CLOSED]);
    }
    for (const spy of logs) expect(spy).not.toHaveBeenCalled();
  });
});

describe("a service that is not ready", () => {
  it("answers 503 until the login and its mail are configured", async () => {
    for (const change of [{ OWNER_EMAIL: "" }, { ADMIN_SIGNING_KEY: "short" }, { MAIL_FROM: "" }, { RESEND_API_KEY: "" }]) {
      const t = await setup(change);
      await t.join(USER);
      expect(await t.code(USER)).toEqual(CLOSED);
      expect(await t.rows("SELECT * FROM web_login_codes")).toEqual([]);
    }
  });

  it("lets a person ask for another code at once when the mail was not accepted", async () => {
    const t = await setup();
    await t.join(USER);
    t.provider.status = 500;
    expect(await t.code(USER)).toEqual({ status: 502, body: { detail: "account_mail_failed" } });
    t.provider.status = 200;
    expect((await t.code(USER)).body.state).toBe("code_sent");
  });

  it("sends mail to a stand-in only on this computer, and never the provider's key", async () => {
    const sentTo = async (endpoint: string | undefined) => {
      const fetcher = vi.fn(async () => new Response("{}"));
      await configuredMailer({ RESEND_API_KEY: "re_real_key", MAIL_FROM: "noreply@mail.example.org", MAIL_ENDPOINT: endpoint }, fetcher)!
        .send({ to: USER, subject: "件名", text: "本文" });
      const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
      return { url, key: JSON.stringify([...new Headers(init.headers)]).includes("re_real_key") };
    };
    for (const local of ["http://127.0.0.1:8972/", "http://localhost:8972/"]) expect(await sentTo(local)).toEqual({ url: local, key: false });
    for (const other of [undefined, "", "https://127.0.0.1:8972/", "http://127.0.0.1/", "http://127.0.0.1:8972/mail", "http://127.0.0.1:8972/\n",
      "http://localhost:8972@example.com/", "http://localhost.example.com:80/", "http://192.0.2.1:8972/", "https://example.com/"]) {
      expect(await sentTo(other)).toEqual({ url: RESEND_ENDPOINT, key: true });
    }
  });
});

describe("what can be reached", () => {
  it("offers six functions to a bound Worker and no helper", () => {
    // Over a binding every method of the prototype can be called; instance fields and `#` names cannot.
    const offered = Object.getOwnPropertyDescriptors(main.WebSessions.prototype);
    expect(Object.keys(offered).sort()).toEqual(["constructor", "end", "googleFinish", "googleStart", "identity", "logout", "me"]);
    expect(Object.values(offered).every((item) => typeof item.value === "function")).toBe(true);
    // Straight from the runtime's class: no layer in between adds a name.
    expect(Object.getOwnPropertyNames(Object.getPrototypeOf(main.WebSessions.prototype))).toEqual(["constructor"]);
    // Handlers only: `wrangler dev` does not start with a module that exports a plain value.
    expect(Object.keys(main).sort()).toEqual(["WebSessions", "default"]);
    expect(Object.keys(main.default)).toEqual(["fetch"]);
  });

  it("answers 404 for every /v1/auth/web/ path on the public address, whatever is sent", async () => {
    const t = await setup();
    await t.join(USER);
    const session = await t.signIn(USER);
    const headers = { cookie: `__Host-cytellect-session=${session}`, authorization: `Bearer ${session}`, origin: ORIGIN, "x-cytellect-request": "1" };
    for (const name of ["code", "verify", "google/start", "google/callback", "me", "logout", "identity", "usage", ""]) {
      for (const [method, body] of [["GET", undefined], ["POST", { email: USER, code: "123456", session }], ["DELETE", undefined]] as const) {
        expect(await t.pc(method, `/v1/auth/web/${name}`, body, headers)).toEqual({ status: 404, body: { error: "not_found" } });
      }
    }
    // A session is no device token either, on any route that takes one, and a device token no session.
    expect((await t.pc("GET", "/v1/auth/status", undefined, headers)).status).toBe(401);
    expect((await t.pc("POST", "/v1/proposals", {}, headers)).status).toBe(401);
    await t.allowPc(USER);
    const { authorization } = await t.pcSignIn(USER);
    expect((await t.web.me(authorization.slice("Bearer ".length))).status).toBe(401);
    expect((await t.web.me(session)).status).toBe(200);
  });

  it("never logs an address, a code or a session", async () => {
    const t = await setup();
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name));
    await t.join(USER);
    await t.code(STRANGER);
    const session = await t.signIn(USER);
    await t.verify(USER, "123456");
    await t.web.identity(session);
    await t.web.logout(session);
    t.provider.status = 500;
    pass(MINUTE);
    await t.code(USER);
    for (const spy of logs) expect(spy).not.toHaveBeenCalled();
  });
});
