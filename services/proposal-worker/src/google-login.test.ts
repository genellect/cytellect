/** The sign-in with Google, called as the entry Worker calls it: through the entrypoint WebSessions, against real SQLite with every migration. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearAccessKeyCache } from "./access";
import { D1AuthStore } from "./auth-store";
import { sha256 } from "./http";
import type { Env } from "./index";
import { fakeGoogle, sqliteDatabase, type GoogleAccount } from "./test-support";
import { WebSessions } from "./web-entrypoint";

vi.mock("cloudflare:workers", () => ({ WorkerEntrypoint: class { constructor(readonly ctx: unknown, readonly env: unknown) {} } }));

const START = Date.UTC(2027, 0, 5, 12), DAY = 24 * 60 * 60 * 1000;
const LAB = "11111111-1111-4111-8111-111111111111";
const GMAIL = "researcher@gmail.com", INSTITUTE = "researcher@example.ac.jp";
/** Google answers for an address of its own mail, and for one of an organization that it manages. */
const PERSON: GoogleAccount = { sub: "1001", email: GMAIL }, COLLEAGUE: GoogleAccount = { sub: "2002", email: INSTITUTE, hd: "example.ac.jp" };

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"], now: START }); clearAccessKeyCache(); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

async function setup(changes: Partial<Env> = {}) {
  const db = await sqliteDatabase(), google = await fakeGoogle(), auth = new D1AuthStore(db);
  const env = { DB: db, OWNER_EMAIL: "owner@example.org", ADMIN_SIGNING_KEY: "s".repeat(48), WEB_ENVIRONMENT: "staging", ...google.env, ...changes } as Env;
  vi.stubGlobal("fetch", google.fetch);
  const web = new WebSessions({ waitUntil() {} }, env);
  const rows = async (sql: string) => (await db.prepare(sql).bind().all<Record<string, unknown>>()).results;
  const count = async (table: string) => (await rows(`SELECT COUNT(*) AS n FROM ${table}`))[0].n;
  /** What the owner does on the admin page. */
  const register = (email: string, lab = LAB) => auth.joinLab(lab, email, Date.now(), lab === LAB ? undefined : "研究室");
  await db.prepare("INSERT INTO labs (id, name, created_at) VALUES (?, '研究室 A', 1)").bind(LAB).run();
  const begin = async () => {
    const begun = await web.googleStart();
    if ("failed" in begun) throw new Error(begun.failed);
    return begun;
  };
  const signIn = async (account: GoogleAccount, change: Partial<{ code: string; nonce: string; verifier: string }> = {}, ip = "198.51.100.7") => {
    const { address, attempt } = await begin();
    return web.googleFinish({ code: google.choose(address, account), nonce: attempt.nonce, verifier: attempt.verifier, ...change }, { ip });
  };
  const personOf = async (answer: Awaited<ReturnType<typeof signIn>>) => "session" in answer ? (await web.me(answer.session)).body : answer;
  return { db, google, auth, env, web, rows, count, register, begin, signIn, personOf };
}

describe("the way to Google", () => {
  it("asks for the account and its address alone, with fresh values each time", async () => {
    const t = await setup(), { address, attempt } = await t.begin(), url = new URL(address);
    expect(url.origin + url.pathname).toBe("https://accounts.google.com/o/oauth2/v2/auth");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      client_id: t.env.GOOGLE_LOGIN_CLIENT_ID, redirect_uri: "https://app.example.org/v1/auth/web/google/callback", response_type: "code", scope: "openid email",
      state: attempt.state, nonce: attempt.nonce, code_challenge: expect.stringMatching(/^[\w-]{43}$/), code_challenge_method: "S256", prompt: "select_account",
    });
    expect(address).not.toContain(attempt.verifier);
    const again = (await t.begin()).attempt;
    expect(new Set([...Object.values(attempt), ...Object.values(again)]).size).toBe(6);
  });

  it("is closed until every setting is there, and asks a stand-in only on this computer", async () => {
    const CLOSED = { failed: "account_cloud_unavailable" };
    for (const change of [{ GOOGLE_LOGIN_CLIENT_ID: "" }, { GOOGLE_LOGIN_CLIENT_SECRET: undefined }, { WEB_APP_ORIGIN: "" }, { WEB_APP_ORIGIN: "http://app.example.org" },
      { ADMIN_SIGNING_KEY: "short" }, { WEB_ENVIRONMENT: undefined }]) {
      const { web, google } = await setup(change);
      expect([change, await web.googleStart(), await web.googleFinish({ code: "c", nonce: "n", verifier: "v" }, { ip: "1" })]).toEqual([change, CLOSED, CLOSED]);
      expect(google.asked).toEqual([]);
    }
    const goes = async (app: string, standIn: string) => new URL((await (await setup({ WEB_APP_ORIGIN: app, GOOGLE_LOGIN_STAND_IN: standIn })).begin()).address).origin;
    expect(await goes("http://localhost:8970", "http://localhost:8972")).toBe("http://localhost:8972");
    for (const [app, standIn] of [["https://app.example.org", "http://localhost:8972"], ["http://localhost:8970", "https://evil.example"], ["http://localhost:8970", "http://localhost:8972@evil.example"]]) {
      expect([app, standIn, await goes(app, standIn)]).toEqual([app, standIn, "https://accounts.google.com"]);
    }
  });
});

describe("a person whom the owner registered in staging, which has no admin page (scripts/join-lab.sql, leave-lab.sql)", () => {
  /** As scripts/cloud_setup.py fills it in, and as D1 imports a file: all of it or nothing. */
  async function run(t: Awaited<ReturnType<typeof setup>>, file: "join" | "leave", values: Record<string, string | number>) {
    const { readFileSync } = await import("node:fs" as string);
    const sql: string = readFileSync(new URL(`../scripts/${file}-lab.sql`, import.meta.url), "utf8");
    const filled = sql.replace(/^--.*$/gm, "").replace(/:([a-z]+)\b/g, (_, name: string) => typeof values[name] === "number" ? String(values[name]) : `'${values[name]}'`);
    await t.db.batch(filled.split(";").filter((one) => one.trim()).map((one) => t.db.prepare(one).bind()));
  }
  const join = (t: Awaited<ReturnType<typeof setup>>, values: Record<string, string | number>) => run(t, "join", values);
  const TABLES = ["SELECT email, state, created_at, approved_at FROM users ORDER BY email", "SELECT id, name, state, created_at FROM labs ORDER BY id",
    "SELECT m.lab_id, u.email, m.role, m.joined_at, m.removed_at FROM lab_members m JOIN users u ON u.id = m.user_id ORDER BY u.email, m.lab_id", "SELECT hash FROM web_sessions ORDER BY hash", "SELECT subject FROM user_identities ORDER BY subject",
    "SELECT email, web_requested_at, web_requested_lab, web_notified_at FROM users ORDER BY email"];

  it("signs in as the representative of the new laboratory", async () => {
    const t = await setup(), lab = "22222222-2222-4222-8222-222222222222";
    await join(t, { email: INSTITUTE, lab, name: "検証", now: START });
    expect(await t.personOf(await t.signIn(COLLEAGUE))).toMatchObject({ state: "allowed", role: "owner", email: INSTITUTE, lab: { id: lab, name: "検証" }, environment: "staging" });
    expect(await t.personOf(await t.signIn(PERSON))).toEqual({ unknown: GMAIL });
  });

  it("can take out the only representative, which the admin page refuses, and lets the next person be it", async () => {
    const t = await setup(), at = { lab: "22222222-2222-4222-8222-222222222222", name: "検証" };
    await join(t, { email: INSTITUTE, ...at, now: START });
    const session = await t.signIn(COLLEAGUE);
    if (!("session" in session)) throw new Error("not signed in");
    expect(await t.auth.leaveLab(at.lab, INSTITUTE, START + 1)).toBe("last_owner");
    await run(t, "leave", { email: INSTITUTE, lab: at.lab, joined: START, now: START + 1 });
    expect((await t.web.me(session.session)).status).toBe(401);
    expect(await t.personOf(await t.signIn(COLLEAGUE))).toEqual({ unknown: INSTITUTE });
    await join(t, { email: GMAIL, ...at, now: START + 2 });
    expect(await t.personOf(await t.signIn(PERSON))).toMatchObject({ role: "owner", lab: { id: at.lab, name: "検証" } });
  });

  it("leaves the rows that the admin page would leave", async () => {
    const byFile = await setup(), byPage = await setup(), lab = "22222222-2222-4222-8222-222222222222", at = { lab, name: "検証", now: START };
    for (const email of [INSTITUTE, GMAIL]) {
      await join(byFile, { email, ...at });
      await byPage.auth.joinLab(lab, email, START, email === INSTITUTE ? "検証" : undefined);
    }
    // Both have signed in, and one asked before the owner had added them.
    for (const t of [byFile, byPage]) {
      for (const [account, email] of [[COLLEAGUE, INSTITUTE], [PERSON, GMAIL]] as const) {
        await t.auth.linkIdentity(account.sub, email, START);
        await t.auth.addWebSession(`session of ${email}`, String((await t.rows(`SELECT id FROM users WHERE email = '${email}'`))[0].id), START, START + DAY);
      }
      await t.auth.requestWeb(GMAIL, "検証", START);
    }
    await run(byFile, "leave", { email: GMAIL, lab, joined: START, now: START + 1 });
    expect(await byPage.auth.leaveLab(lab, GMAIL, START + 1)).toBe("ok");
    for (const table of TABLES) expect(await byFile.rows(table)).toEqual(await byPage.rows(table));
    expect(await byFile.rows("SELECT hash FROM web_sessions")).toEqual([{ hash: `session of ${INSTITUTE}` }]);
    // A sign-in that was under way at that moment.
    for (const t of [byFile, byPage]) await t.auth.addWebSession("late", String((await t.rows(`SELECT id FROM users WHERE email = '${GMAIL}'`))[0].id), START, START + DAY);
    await join(byFile, { email: GMAIL, ...at, now: START + 2 });
    await byPage.auth.joinLab(lab, GMAIL, START + 2);
    for (const table of TABLES) expect(await byFile.rows(table)).toEqual(await byPage.rows(table));
    // Somebody in another laboratory: refused by the database, and nothing of it stays.
    const before = await Promise.all(TABLES.map((table) => byFile.rows(table)));
    await expect(join(byFile, { email: GMAIL, lab: "33333333-3333-4333-8333-333333333333", name: "ほか", now: START + 3 })).rejects.toThrow(/UNIQUE/);
    expect(await Promise.all(TABLES.map((table) => byFile.rows(table)))).toEqual(before);
  });
});

describe("a registered person", () => {
  it("is tied to the account at the first sign-in; afterwards the account alone counts, whatever its address", async () => {
    const t = await setup();
    await t.register(GMAIL); await t.register(INSTITUTE);
    const [first] = await t.rows(`SELECT id FROM users WHERE email = '${GMAIL}'`);
    const answer = await t.signIn({ ...PERSON, email: " Researcher@Gmail.com" });
    expect(await t.personOf(answer)).toMatchObject({ state: "allowed", user: first.id, email: GMAIL, role: "owner", lab: { id: LAB } });
    expect(await t.rows("SELECT hash, expires_at FROM web_sessions")).toEqual([{ hash: await sha256((answer as { session: string }).session), expires_at: START + 90 * DAY }]);
    expect(await t.personOf(await t.signIn(COLLEAGUE))).toMatchObject({ email: INSTITUTE, role: "member" });
    // The address has changed at Google, also to the colleague's: it is still the first person.
    for (const email of ["other@example.org", INSTITUTE]) expect(await t.personOf(await t.signIn({ ...PERSON, email, email_verified: false }))).toMatchObject({ user: first.id, email: GMAIL });
    expect([await t.count("users"), await t.count("user_identities")]).toEqual([2, 2]);
  });

  it("is not opened by another account under the same address", async () => {
    const t = await setup();
    await t.register(GMAIL);
    await t.signIn(PERSON);
    // The mailbox has passed to somebody else, who has an account of their own.
    expect(await t.signIn({ ...PERSON, sub: "3003" })).toEqual({ unknown: GMAIL });
    expect([await t.count("user_identities"), await t.count("web_sessions")]).toEqual([1, 1]);
  });

  it("is tied only by an address that Google had them prove, their university's too", async () => {
    const t = await setup();
    await t.register(GMAIL); await t.register(INSTITUTE);
    const doubtful: GoogleAccount[] = [
      { ...PERSON, email_verified: false }, { ...COLLEAGUE, hd: undefined, email_verified: false }, { ...COLLEAGUE, email_verified: false },
      { ...PERSON, claims: { email_verified: "true" } }, { sub: "9", email: "researcher@gmail.com.example.org" },
    ];
    for (const account of doubtful) expect([account, await t.signIn(account)]).toEqual([account, { unknown: account.email }]);
    expect([await t.count("user_identities"), await t.count("web_sessions")]).toEqual([0, 0]);
    expect(await t.personOf(await t.signIn({ ...COLLEAGUE, hd: undefined }))).toMatchObject({ email: INSTITUTE });
    expect(await t.signIn({ ...COLLEAGUE, sub: "3003", hd: undefined })).toEqual({ unknown: INSTITUTE });
  });

  it("is one person when two first sign-ins arrive together", async () => {
    const t = await setup();
    await t.register(GMAIL);
    const answers = await Promise.all([t.signIn(PERSON), t.signIn(PERSON)]);
    expect((await Promise.all(answers.map(t.personOf))).map((person) => (person as { email: string }).email)).toEqual([GMAIL, GMAIL]);
    expect([await t.count("users"), await t.count("user_identities")]).toEqual([1, 1]);
  });

  it("stays out once they have left, are revoked or the lab is closed; registered again, they come with the account of that day", async () => {
    const t = await setup();
    await t.register("boss@gmail.com"); await t.register(GMAIL);
    await t.signIn(PERSON);
    for (const [change, back] of [["UPDATE users SET state = 'revoked'", "UPDATE users SET state = 'pending'"], ["UPDATE labs SET state = 'closed'", "UPDATE labs SET state = 'active'"]]) {
      await t.db.prepare(change).bind().run();
      expect([change, await t.signIn(PERSON)]).toEqual([change, { unknown: GMAIL }]);
      await t.db.prepare(back).bind().run();
    }
    expect(await t.auth.leaveLab(LAB, GMAIL, Date.now())).toBe("ok");
    expect(await t.signIn(PERSON)).toEqual({ unknown: GMAIL });
    expect(await t.count("user_identities")).toBe(0);
    await t.register(GMAIL);
    expect(await t.personOf(await t.signIn({ ...PERSON, sub: "4004" }))).toMatchObject({ email: GMAIL });
  });
});

it("leaves no old count of a client behind", async () => {
  const t = await setup();
  await t.register(GMAIL);
  await t.signIn(PERSON);
  expect(await t.count("rate_limits")).toBe(1);
  vi.setSystemTime(START + 2 * DAY + 1);
  await t.signIn(PERSON, {}, "203.0.113.9");
  expect(await t.count("rate_limits")).toBe(1);
});

it("ends the session behind a hash, and no other", async () => {
  const t = await setup();
  await t.register(GMAIL);
  const [first, second] = [await t.signIn(PERSON), await t.signIn(PERSON)] as { session: string }[];
  for (const other of ["", first.session, `${await sha256(first.session)}0`, null as unknown as string]) await t.web.end(other);
  expect(await t.count("web_sessions")).toBe(2);
  await t.web.end(await sha256(first.session));
  expect([(await t.web.me(first.session)).status, (await t.web.me(second.session)).status]).toEqual([401, 200]);
});

it("leaves nothing of someone who is not registered: no row, no mail, no log", async () => {
  const t = await setup({ RESEND_API_KEY: "re_test", MAIL_FROM: "noreply@mail.example.org" });
  const logs = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name));
  const tables = (await t.rows("SELECT name FROM sqlite_master WHERE type = 'table' AND name <> 'rate_limits'")).map((row) => row.name as string);
  const stored = async () => JSON.stringify(await Promise.all(tables.map((table) => t.rows(`SELECT * FROM ${table}`))));
  const before = await stored();
  expect(await t.signIn(PERSON)).toEqual({ unknown: GMAIL });
  expect(await t.signIn({ sub: "5", email: "", claims: { email: undefined } })).toEqual({ unknown: "" });
  expect(await stored()).toBe(before);
  // The limit counts a keyed hash of the client, not the account.
  expect(JSON.stringify(await t.rows("SELECT * FROM rate_limits"))).not.toMatch(/researcher|1001|198\.51/);
  // Google alone was asked: a mail would have been an error here.
  expect(new Set(t.google.asked.map((url) => new URL(url).hostname))).toEqual(new Set(["oauth2.googleapis.com", "www.googleapis.com"]));
  for (const spy of logs) expect(spy).not.toHaveBeenCalled();
});

describe("an answer that is not Google's to this attempt", () => {
  it("signs nobody in", async () => {
    const t = await setup(), seconds = START / 1000;
    await t.register(GMAIL);
    const FAILED = { failed: "sign_in_failed" };
    // Another attempt's nonce, a verifier that does not belong to the code, a code that Google does not know.
    for (const change of [{ nonce: "n".repeat(43) }, { nonce: "" }, { verifier: "v".repeat(43) }, { code: "4/other" }]) expect([change, await t.signIn(PERSON, change)]).toEqual([change, FAILED]);
    const claims: Record<string, unknown>[] = [
      { nonce: undefined }, { aud: "other.apps.googleusercontent.com" }, { aud: undefined }, { iss: "https://evil.example" }, { iss: undefined }, { exp: seconds - 61 }, { exp: undefined },
      { nbf: seconds + 120 }, { sub: undefined }, { sub: "" }, { sub: 1001 }, { sub: "1".repeat(256) },
    ];
    for (const wrong of claims) expect([wrong, await t.signIn({ ...PERSON, claims: wrong })]).toEqual([wrong, FAILED]);
    // Signed by somebody else under Google's key id, or not at all.
    const { forge } = t.google, genuine = forge.key;
    forge.key = { ...await t.google.newKey("x"), kid: genuine.kid };
    expect(await t.signIn(PERSON)).toEqual(FAILED);
    forge.key = genuine;
    for (const header of [{ alg: "none" }, { alg: "HS256" }, { kid: undefined }, { kid: "unknown" }]) {
      forge.header = header;
      expect([header, await t.signIn(PERSON)]).toEqual([header, FAILED]);
    }
    forge.header = {};
    expect([await t.count("user_identities"), await t.count("web_sessions")]).toEqual([0, 0]);
    expect(await t.personOf(await t.signIn({ ...PERSON, claims: { iss: "accounts.google.com" } }))).toMatchObject({ email: GMAIL });
  });

  it("takes a code once", async () => {
    const t = await setup();
    await t.register(GMAIL);
    const { address, attempt: { nonce, verifier } } = await t.begin(), input = { code: t.google.choose(address, PERSON), nonce, verifier };
    expect(await t.web.googleFinish(input, { ip: "1" })).toHaveProperty("session");
    expect(await t.web.googleFinish(input, { ip: "1" })).toEqual({ failed: "sign_in_failed" });
  });

  it("says that the service cannot sign in now while Google does not answer", async () => {
    const t = await setup();
    await t.register(GMAIL);
    t.google.forge.status = 503;
    expect(await t.signIn(PERSON)).toEqual({ failed: "account_cloud_unavailable" });
    vi.stubGlobal("fetch", async () => { throw new TypeError("network"); });
    expect(await t.signIn(PERSON)).toEqual({ failed: "account_cloud_unavailable" });
  });
});

it("exchanges at most 120 codes an hour for one client (IPv6: one /64)", async () => {
  const t = await setup();
  await t.register(GMAIL);
  for (let index = 0; index < 120; index += 1) await t.web.googleFinish({ code: "x", nonce: "n", verifier: "v" }, { ip: `2001:db8:5:6:${index.toString(16)}::1` });
  const asked = t.google.asked.length;
  expect(await t.signIn(PERSON, {}, "2001:db8:5:6:ffff::1")).toEqual({ failed: "account_rate_limited" });
  expect(t.google.asked).toHaveLength(asked);
  expect(await t.signIn(PERSON, {}, "2001:db8:5:7::1")).toHaveProperty("session");
});
