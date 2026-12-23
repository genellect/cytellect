/** Cost controls of the proposal relay (docs/drafts/cost-controls/plan.md §6.1–§6.3) against real SQLite
 * with every migration: the device allowance, the hourly limit, the ledger's device and times, and the
 * owner's budget notices. A stand-in model and mailer: no request leaves the test. */
import { describe, expect, it, vi } from "vitest";
import { D1AuthStore } from "./auth-store";
import { NOTICE_STALE_MS, noticeMessage } from "./budget-notices";
import { DISCUSSION_PROMPT_VERSION } from "./discussion";
import { sha256 } from "./http";
import { CLAUDE, CLAUDE_WHEN_DECLINED } from "./anthropic";
import { handle, readConfig, worstCaseUsd, type Env, type HandleOptions } from "./index";
import { MailError, type MailMessage, type Mailer } from "./mail";
import { LEGACY_PROMPT_VERSION } from "./openai";
import { D1Store } from "./store";
import { sqliteDatabase } from "./test-support";

const OWNER = "owner@example.org";
const USER = "researcher@example.org";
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
const ENV: Env = {
  DB: undefined as never, OWNER_EMAIL: " Owner@Example.org ", OPENAI_API_KEY: "sk-test", OPENAI_MODEL: "gpt-6.1-sol",
  MONTHLY_BUDGET_USD: "1", PRICE_INPUT_USD_PER_MTOK: "2", PRICE_OUTPUT_USD_PER_MTOK: "10",
  PRICE_CACHED_INPUT_USD_PER_MTOK: "0.10", PRICE_CACHE_WRITE_USD_PER_MTOK: "2.50",
};
/** Accounted cost of one stand-in answer: 1000 input tokens at the cache-write tariff and 200 output tokens. */
const SPENT = (1000 * 2.5 + 200 * 10) / 1e6;
const WORST = worstCaseUsd({ ...readConfig(ENV)!, promptVersion: LEGACY_PROMPT_VERSION } as never, CONTEXT, []);
const MONTH = "2026-10";
const DISCUSSION_CONTEXT = {
  protocol: "result-discussion/1.0.0", language: "ja",
  experiment: { purpose: "処理で核小体が変わるかを見る", cells: "U2OS", stains: ["NPM1"] },
  result: {
    metric: "nucleolar_area_px", region: "nucleoplasm", stain: null, unit: "px²", scale: "ratio", control: "Untreated",
    treatment: "Oxaliplatin 10 µM", design: "paired", test: "none", exploratory_threshold: false, n_control: 3,
    n_treatment: 3, n_runs: 3, p_value: null, effect: null,
    groups: [{ condition: "Untreated", mean: 623.8 }, { condition: "Oxaliplatin 10 µM", mean: 450.8 }],
    difference: null, ratio: null,
    runs: [{ run: "run 1", control: 566.5, treatment: 469.8, difference: -96.7, ratio: 0.83 }],
    warnings: ["descriptive_comparison_no_test_or_interval"], heading: null,
  },
};

class FakeMailer implements Mailer {
  sent: MailMessage[] = [];
  failing = false;
  /** Every call to the provider, failed or not. */
  attempts = 0;
  async send(message: MailMessage) {
    this.attempts += 1;
    if (this.failing) throw new MailError();
    this.sent.push(message);
  }
}

function modelReply(usage = { input_tokens: 1000, output_tokens: 200 }) {
  return new Response(JSON.stringify({ status: "completed", output: [{ type: "message", content: [{ type: "output_text", text: JSON.stringify(DRAFT) }] }], usage }));
}

async function setup(env: Env = ENV) {
  const db = await sqliteDatabase();
  const store = new D1Store(db), auth = new D1AuthStore(db), mailer = new FakeMailer();
  const time = { now: Date.UTC(2026, 9, 15, 12) };
  const pending: Promise<unknown>[] = [];
  const fetcher = vi.fn(async () => modelReply());
  let currentEnv = env;
  const call = (request: Request, options: HandleOptions = {}) => handle(request, currentEnv, store, {
    auth, mailer, now: () => time.now, fetcher, pause: async () => {}, waitUntil: (promise) => { pending.push(promise); }, ...options,
  });
  const post = (token: string | null, body: unknown = { context: CONTEXT }, path = "/v1/proposals", id: string | null = crypto.randomUUID()) =>
    new Request(`https://api.example.test${path}`, {
      method: "POST", body: JSON.stringify(body),
      headers: { ...(id ? { "idempotency-key": id } : {}), ...(token ? { authorization: `Bearer ${token}` } : {}) },
    });
  /** A legacy invitation token (not bound to a user). */
  const legacy = async (name = "legacy") => {
    const token = `${name}-device-token-0123456789`;
    await store.createInvitation(`invitation-${name}`, time.now + 3_600_000);
    expect(await store.redeemInvitation(`invitation-${name}`, await sha256(token), time.now)).toBe(true);
    return token;
  };
  /** A device token from the e-mail login, bound to an allowed user. */
  const userBound = async (name = "user") => {
    const token = `${name}-device-token-0123456789`;
    await auth.allow(USER, time.now);
    await auth.addDevice(await sha256(token), USER, time.now, time.now + 90 * 86_400_000);
    return token;
  };
  /** Runs everything handed to waitUntil, as the runtime does after the response. */
  const afterResponse = async () => { while (pending.length) await pending.shift(); };
  const count = async (table: string) => ((await db.prepare(`SELECT COUNT(*) AS n FROM ${table}`).first<{ n: number }>())!).n;
  return { db, store, auth, mailer, time, fetcher, call, post, legacy, userBound, afterResponse, count, pending,
    setEnv: (next: Env) => { currentEnv = next; } };
}

describe("monthly allowance per device", () => {
  it("refuses a legacy device beyond its allowance like a user's limit, without a model call or settlement", async () => {
    const t = await setup({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: String(WORST + 0.001) });
    const token = await t.legacy();
    expect((await t.call(t.post(token))).status).toBe(200);
    // Settled cost + this request's worst case now exceed the allowance.
    const refused = await t.call(t.post(token));
    expect([refused.status, await refused.json()]).toEqual([429, { code: "quota_exceeded", resets_at: "2026-11-01T00:00:00.000Z" }]);
    expect(refused.headers.get("cache-control")).toBe("no-store");
    expect(t.fetcher).toHaveBeenCalledTimes(1);
    expect([await t.count("settlements"), await t.count("reservations")]).toEqual([1, 0]);
    // Another legacy device has its own allowance, and the next month starts again.
    expect((await t.call(t.post(await t.legacy("second")))).status).toBe(200);
    t.time.now = Date.UTC(2026, 10, 1);
    expect((await t.call(t.post(token))).status).toBe(200);
  });

  it("counts the device's outstanding holds, so a crashed request keeps counting", async () => {
    const t = await setup({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: String(WORST * 1.5) });
    const token = await t.legacy();
    expect(await t.store.reserveForDevice("in-flight", MONTH, WORST, 1, t.time.now, await sha256(token), WORST * 1.5)).toBe("ok");
    const refused = await t.call(t.post(token));
    expect([refused.status, ((await refused.json()) as { code: string }).code]).toEqual([429, "quota_exceeded"]);
    expect(t.fetcher).not.toHaveBeenCalled();
  });

  it("fails closed on a malformed or zero allowance", async () => {
    for (const value of ["five", "-1", "0"]) {
      const t = await setup({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: value });
      const refused = await t.call(t.post(await t.legacy()));
      expect([refused.status, ((await refused.json()) as { code: string }).code]).toEqual([429, "quota_exceeded"]);
      expect(t.fetcher).not.toHaveBeenCalled();
      expect(await t.count("reservations")).toBe(0);
    }
  });

  it("applies only the user's limit to a user-bound device, and records the device on its settlement", async () => {
    const t = await setup({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: "0" });
    const token = await t.userBound();
    t.fetcher.mockImplementation(async () => { t.time.now += 5_000; return modelReply(); });
    const requested = t.time.now;
    expect((await t.call(t.post(token))).status).toBe(200);
    expect(await t.db.prepare("SELECT user_email, device, requested_at, created_at, spent_usd, cache_write_tokens FROM settlements").first())
      .toEqual({ user_email: USER, device: await sha256(token), requested_at: requested, created_at: requested + 5_000, spent_usd: SPENT, cache_write_tokens: null });
    expect(await t.db.prepare("SELECT proposal_usd FROM user_usage WHERE email = ?").bind(USER).first()).toEqual({ proposal_usd: SPENT });
  });

  it("no longer requires, reads or increments the monthly request count", async () => {
    const t = await setup({ ...ENV, DEVICE_MONTHLY_REQUESTS: "1" });
    const token = await t.legacy();
    for (let index = 0; index < 3; index += 1) expect((await t.call(t.post(token))).status).toBe(200);
    expect(await t.count("device_usage")).toBe(0);
    t.setEnv({ ...ENV, DEVICE_MONTHLY_REQUESTS: undefined });
    expect((await t.call(t.post(token))).status).toBe(200);
    expect((await t.db.prepare("SELECT device, requested_at, created_at FROM settlements").all()).results)
      .toEqual(Array(4).fill({ device: await sha256(token), requested_at: t.time.now, created_at: t.time.now }));
  });

  it("stores the cache writes the provider reports, apart from the ledger's cost", async () => {
    const t = await setup({ ...ENV, ANTHROPIC_API_KEY: "test-only" });
    // The short form the discussion prompt asks for, so that no correction call is made.
    const answer = { implications: ["核小体が小さくなる可能性がある。"], alternatives: ["固定の影響かもしれない。"], next_steps: ["視野を増やして確かめる。"] };
    t.fetcher.mockImplementation(async () => new Response(JSON.stringify({ type: "message", stop_reason: "end_turn",
      content: [{ type: "text", text: JSON.stringify(answer) }],
      usage: { input_tokens: 100, output_tokens: 200, cache_creation_input_tokens: 400, cache_read_input_tokens: 500 } })));
    const response = await t.call(t.post(await t.legacy(), { context: DISCUSSION_CONTEXT, prompt_version: DISCUSSION_PROMPT_VERSION }, "/v1/discussions"));
    expect(response.status).toBe(200);
    // Cache writes stay priced inside input_tokens, as before.
    expect(await t.db.prepare("SELECT model, input_tokens, cached_input_tokens, cache_write_tokens, spent_usd FROM settlements").first())
      .toEqual({ model: CLAUDE.model, input_tokens: 1000, cached_input_tokens: 500, cache_write_tokens: 400,
        spent_usd: (500 * CLAUDE.cacheWrite + 500 * CLAUDE.cachedInput + 200 * CLAUDE.output) / 1e6 });
  });
});

describe("hourly request limit per device", () => {
  it("refuses with the seconds to wait, before the request ID is recorded or a model is called", async () => {
    const t = await setup({ ...ENV, DEVICE_HOURLY_REQUESTS: "2" });
    const token = await t.legacy();
    for (let index = 0; index < 2; index += 1) expect((await t.call(t.post(token))).status).toBe(200);
    t.time.now += 600_000;
    const refused = await t.call(t.post(token));
    expect([refused.status, await refused.json()]).toEqual([429, { code: "rate_limited", retry_after_seconds: 3000 }]);
    expect(refused.headers.get("cache-control")).toBe("no-store");
    expect(t.fetcher).toHaveBeenCalledTimes(2);
    expect([await t.count("proposal_requests"), await t.count("settlements"), await t.count("reservations")]).toEqual([2, 2, 0]);
    // The discussion route shares the device's window; another device has its own.
    const discussion = await t.call(t.post(token, { context: DISCUSSION_CONTEXT, prompt_version: DISCUSSION_PROMPT_VERSION }, "/v1/discussions"));
    expect([discussion.status, ((await discussion.json()) as { code: string }).code]).toEqual([429, "rate_limited"]);
    expect((await t.call(t.post(await t.legacy("second")))).status).toBe(200);
    // The window ends an hour after its first request.
    t.time.now += 3_000_000;
    expect((await t.call(t.post(token))).status).toBe(200);
  });

  it("never counts the release probes: no Idempotency-Key, or an empty body", async () => {
    const t = await setup({ ...ENV, DEVICE_HOURLY_REQUESTS: "1" });
    const token = await t.legacy();
    for (let index = 0; index < 3; index += 1) {
      const missing = await t.call(t.post(token, { context: CONTEXT }, "/v1/proposals", null));
      expect([missing.status, await missing.json()]).toEqual([400, { code: "request_id_required" }]);
      const empty = await t.call(t.post(token, {}));
      expect([empty.status, await empty.json()]).toEqual([400, { code: "request_invalid" }]);
    }
    expect(await t.count("rate_limits")).toBe(0);
    expect((await t.call(t.post(token))).status).toBe(200);
    expect(((await (await t.call(t.post(token))).json()) as { code: string }).code).toBe("rate_limited");
  });

  it("applies to user-bound devices too, and fails closed on a malformed value", async () => {
    const t = await setup({ ...ENV, DEVICE_HOURLY_REQUESTS: "1" });
    const token = await t.userBound();
    expect((await t.call(t.post(token))).status).toBe(200);
    expect((await t.call(t.post(token))).status).toBe(429);
    t.setEnv({ ...ENV, DEVICE_HOURLY_REQUESTS: "sixty" });
    const closed = await t.call(t.post(await t.legacy()));
    expect([closed.status, ((await closed.json()) as { code: string }).code]).toEqual([429, "rate_limited"]);
    expect(t.fetcher).toHaveBeenCalledTimes(1);
  });
});

describe("owner notices", () => {
  const sent = (t: Awaited<ReturnType<typeof setup>>) => t.mailer.sent.map((message) => message.subject);

  it("sends 50% and 80% once each, counting held spend, after the response", async () => {
    const t = await setup();
    const token = await t.legacy();
    // Another request in flight holds half of the budget.
    expect(await t.store.reserve("other", MONTH, 0.5 - SPENT / 2, 1, t.time.now)).toBe(true);
    const response = await t.call(t.post(token));
    expect(response.status).toBe(200);
    // Nothing is sent before the response is returned.
    expect(t.mailer.sent).toEqual([]);
    await t.afterResponse();
    expect(sent(t)).toEqual(["Cytellect 解析提案：今月の予算の 50% に達しました"]);
    expect(t.mailer.sent[0].to).toBe(OWNER);
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(1);
    // Another hold, then an answer with a long output: settled plus held spend passes 80%.
    expect(await t.store.reserve("more", MONTH, 0.25, 1, t.time.now)).toBe(true);
    t.fetcher.mockImplementationOnce(async () => modelReply({ input_tokens: 1000, output_tokens: 8000 }));
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(sent(t)).toEqual(["Cytellect 解析提案：今月の予算の 50% に達しました", "Cytellect 解析提案：今月の予算の 80% に達しました"]);
    expect((await t.db.prepare("SELECT threshold, sent_at FROM budget_notices ORDER BY threshold").all()).results)
      .toEqual([{ threshold: "50", sent_at: t.time.now }, { threshold: "80", sent_at: t.time.now }]);
    // A new month has its own notices.
    t.time.now = Date.UTC(2026, 10, 2);
    await t.store.reserve("november", "2026-11", 0.6, 1, t.time.now);
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(3);
    expect(t.mailer.sent[2].text).toContain("2026-11");
  });

  it("sends 100% on the first request refused by the budget, once", async () => {
    const t = await setup();
    const token = await t.legacy();
    await t.store.reserve("other", MONTH, 1 - WORST / 2, 1, t.time.now);
    for (let index = 0; index < 2; index += 1) {
      const refused = await t.call(t.post(token));
      expect([refused.status, await refused.json()]).toEqual([429, { code: "monthly_budget_exhausted", resets_at: "2026-11-01T00:00:00.000Z" }]);
    }
    await t.afterResponse();
    expect(sent(t)).toEqual(["Cytellect 解析提案：今月の予算に達し、依頼を止めています"]);
    expect(t.mailer.sent[0].text).toContain("docs/proposal-deployment.md");
    expect(t.fetcher).not.toHaveBeenCalled();
    expect(await t.count("settlements")).toBe(0);
  });

  it("sends the incident notice once per incident when a budget incident stops every request", async () => {
    const t = await setup();
    const token = await t.legacy();
    const subject = "Cytellect 解析提案：見積もりを超えた使用を検出し、依頼を止めています";
    t.fetcher.mockImplementation(async () => modelReply({ input_tokens: 1000, output_tokens: 8001 }));
    // The valid draft is still returned, but the over-ceiling usage records an incident.
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(sent(t)).toEqual([subject]);
    const stopped = await t.call(t.post(token));
    expect([stopped.status, await stopped.json()]).toEqual([503, { code: "budget_reconciliation_required", billed: false }]);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(1);
    // The same incident persists across months until resolved, and is not told again.
    t.time.now = Date.UTC(2026, 10, 2);
    expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(1);
    // Resolved, then a second incident in the same month: it is told too.
    await t.db.prepare("UPDATE budget_incidents SET resolved_at = ?").bind(t.time.now).run();
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(sent(t)).toEqual([subject, subject]);
    expect(t.mailer.sent[1].text).toContain("2026-11");
    expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(2);
    // Each row is keyed by its incident's settlement; the mails themselves name no identifier.
    const incidents = (await t.db.prepare("SELECT settlement_id AS id, s.month AS month FROM budget_incidents JOIN settlements s ON s.id = settlement_id ORDER BY budget_incidents.rowid").all<{ id: string; month: string }>()).results;
    expect((await t.db.prepare("SELECT month, threshold FROM budget_notices ORDER BY month").all()).results)
      .toEqual(incidents.map((incident) => ({ month: incident.month, threshold: `incident:${incident.id}` })));
    for (const message of t.mailer.sent) for (const incident of incidents) expect(message.text).not.toContain(incident.id);
  });

  it("tells two incidents open in one month one after the other, oldest first", async () => {
    const t = await setup();
    const token = await t.legacy();
    // Two requests that were in flight together both settled over their ceiling.
    for (const id of ["first", "second"]) expect(await t.store.reserve(id, MONTH, 0.1, 1, t.time.now)).toBe(true);
    for (const id of ["first", "second"]) await t.store.settle(id, MONTH, 0.1, undefined, true, t.time.now);
    expect(await t.count("budget_incidents")).toBe(2);
    expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(1);
    expect(await t.db.prepare("SELECT threshold FROM budget_notices").first()).toEqual({ threshold: "incident:first" });
    expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(1);
    await t.db.prepare("UPDATE budget_incidents SET resolved_at = 1 WHERE settlement_id = 'first'").run();
    expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.sent).toHaveLength(2);
    expect(await t.count("budget_notices")).toBe(2);
  });

  it("refuses a malformed notice key in the ledger", async () => {
    const t = await setup();
    for (const threshold of ["incident", "incident:", "90", "Incident:x"]) {
      await expect(t.db.prepare("INSERT INTO budget_notices (month, threshold) VALUES (?, ?)").bind(MONTH, threshold).run()).rejects.toThrow();
    }
  });

  it("answers an incident opened between its check and the reservation as the operator's check, not the budget", async () => {
    const t = await setup();
    const token = await t.legacy();
    // An earlier request recorded an incident; this request's own check ran before it.
    t.fetcher.mockImplementationOnce(async () => modelReply({ input_tokens: 1000, output_tokens: 8001 }));
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    t.mailer.sent = [];
    await t.db.prepare("DELETE FROM budget_notices").run();
    const check = vi.spyOn(t.store, "budgetBlocked").mockResolvedValueOnce(false);
    const raced = await t.call(t.post(token));
    expect([raced.status, await raced.json()]).toEqual([503, { code: "budget_reconciliation_required", billed: false }]);
    expect(check).toHaveBeenCalledTimes(2);
    expect(t.fetcher).toHaveBeenCalledTimes(1);
    await t.afterResponse();
    // The incident's notice, never the "budget reached" one.
    expect(sent(t)).toEqual(["Cytellect 解析提案：見積もりを超えた使用を検出し、依頼を止めています"]);
    expect(await t.count("reservations")).toBe(0);
  });

  it("retries a notice whose mail failed after the claim goes stale, and never fails the request for it", async () => {
    const t = await setup();
    const token = await t.legacy();
    await t.store.reserve("other", MONTH, 0.5, 1, t.time.now);
    t.mailer.failing = true;
    const failedAt = t.time.now;
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(t.mailer.attempts).toBe(1);
    // The failed claim is kept, not released.
    expect(await t.db.prepare("SELECT threshold, attempted_at, sent_at FROM budget_notices").first())
      .toEqual({ threshold: "50", attempted_at: failedAt, sent_at: null });
    // Within NOTICE_STALE_MS, further requests do not call the provider again, even once it works.
    t.time.now = failedAt + NOTICE_STALE_MS - 1;
    expect((await t.call(t.post(token))).status).toBe(200);
    t.mailer.failing = false;
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(t.mailer.attempts).toBe(1);
    expect(t.mailer.sent).toEqual([]);
    // Once the claim is stale, the next occasion sends it, and never again after success.
    t.time.now = failedAt + NOTICE_STALE_MS;
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(sent(t)).toEqual(["Cytellect 解析提案：今月の予算の 50% に達しました"]);
    expect(await t.db.prepare("SELECT sent_at FROM budget_notices").first()).toEqual({ sent_at: t.time.now });
    t.time.now += 2 * NOTICE_STALE_MS;
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(t.mailer.attempts).toBe(2);
  });

  it("calls a failing mail provider for an open incident at most once per stale interval, however many requests are stopped", async () => {
    const t = await setup();
    const token = await t.legacy();
    expect(await t.store.reserve("over", MONTH, 0.1, 1, t.time.now)).toBe(true);
    await t.store.settle("over", MONTH, 0.1, undefined, true, t.time.now);
    t.mailer.failing = true;
    const firstAt = t.time.now;
    for (let index = 0; index < 5; index += 1) {
      const stopped = await t.call(t.post(token));
      expect([stopped.status, await stopped.json()]).toEqual([503, { code: "budget_reconciliation_required", billed: false }]);
      t.time.now += 60_000;
    }
    await t.afterResponse();
    expect(t.mailer.attempts).toBe(1);
    expect(await t.db.prepare("SELECT attempted_at, sent_at FROM budget_notices").first()).toEqual({ attempted_at: firstAt, sent_at: null });
    // Stale: tried again once, and still failing it waits another interval.
    t.time.now = firstAt + NOTICE_STALE_MS;
    for (let index = 0; index < 3; index += 1) expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.attempts).toBe(2);
    // Working again after the next interval: sent once, then never repeated.
    t.mailer.failing = false;
    t.time.now = firstAt + 2 * NOTICE_STALE_MS;
    for (let index = 0; index < 3; index += 1) expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(sent(t)).toEqual(["Cytellect 解析提案：見積もりを超えた使用を検出し、依頼を止めています"]);
    t.time.now += 2 * NOTICE_STALE_MS;
    expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.attempts).toBe(3);
  });

  it("sends nothing and claims nothing without mail, an owner address or waitUntil", async () => {
    const t = await setup();
    const token = await t.legacy();
    await t.store.reserve("other", MONTH, 0.6, 1, t.time.now);
    expect((await t.call(t.post(token), { mailer: null })).status).toBe(200);
    t.setEnv({ ...ENV, OWNER_EMAIL: "" });
    expect((await t.call(t.post(token))).status).toBe(200);
    t.setEnv(ENV);
    expect((await t.call(t.post(token), { waitUntil: undefined })).status).toBe(200);
    await t.afterResponse();
    expect(t.mailer.sent).toEqual([]);
    expect(await t.count("budget_notices")).toBe(0);
    // A failing store during the notice does not fail the request either.
    vi.spyOn(t.store, "monthUsage").mockRejectedValue(new Error("d1 unavailable"));
    const error = vi.spyOn(console, "error").mockImplementation(() => undefined);
    expect((await t.call(t.post(token))).status).toBe(200);
    await t.afterResponse();
    expect(error).toHaveBeenCalledWith("budget_notice_failed");
    error.mockRestore();
  });

  it("writes only the month, the amounts, the budget and what happens next", async () => {
    const t = await setup();
    const legacy = await t.legacy(), bound = await t.userBound();
    await t.store.reserve("other", MONTH, 0.6, 1, t.time.now);
    expect((await t.call(t.post(bound))).status).toBe(200);
    await t.store.reserve("more", MONTH, 0.2, 1, t.time.now);
    expect((await t.call(t.post(legacy))).status).toBe(429);
    await t.afterResponse();
    expect(t.mailer.sent.map((message) => message.subject)).toEqual(["Cytellect 解析提案：今月の予算の 50% に達しました",
      "Cytellect 解析提案：今月の予算に達し、依頼を止めています"]);
    const hashes = [await sha256(legacy), await sha256(bound)];
    for (const message of t.mailer.sent) {
      const text = message.subject + message.text;
      expect(text).toContain(MONTH);
      expect(text).toContain("1.00 USD");
      for (const hash of hashes) expect(text).not.toContain(hash.slice(0, 8));
      expect(text).not.toContain(USER);
      expect(text).not.toContain("核面積");
      expect(text).not.toMatch(/https?:\/\//);
    }
    expect(noticeMessage("80", MONTH, 0.5, 0.31, 1).text).toBe("解析提案の今月の使用額（精算済みと確保中の合計）が、月の予算の 80% に達しました。\n\n"
      + "対象の月: 2026-10（UTC）\n使用額（精算済み）: 0.50 USD\n確保中（応答を待つ依頼の最大見積もり）: 0.31 USD\n月の予算（MONTHLY_BUDGET_USD）: 1.00 USD\n\n"
      + "予算に達すると、翌月 1 日（UTC）まで新しい依頼を受け付けません。内訳は管理ページで確認できます。\n");
  });
});

describe("settlement of a failed model call (plan §9)", () => {
  const providerError = (status: number) => async () => Response.json({ error: { type: "server_error", message: "private provider detail" } }, { status });
  const row = (t: Awaited<ReturnType<typeof setup>>) => t.db.prepare(
    "SELECT spent_usd, model, prompt_version, input_tokens, cached_input_tokens, output_tokens, calls, ceiling_exceeded, device, requested_at, created_at "
    + "FROM settlements").all();
  const ledger = async (t: Awaited<ReturnType<typeof setup>>) => [
    ((await t.db.prepare("SELECT COALESCE(SUM(spent_usd), 0) AS usd FROM usage_months").first<{ usd: number }>())!).usd,
    await t.count("reservations"), await t.count("budget_incidents")];

  it.each([400, 401, 403, 404, 413, 429, 500, 503, 529])("settles a provider's refusal (HTTP %i with its error object) at 0, releases the hold and leaves the allowance", async (status) => {
    const t = await setup({ ...ENV, DEVICE_PROPOSAL_USD_MONTH: String(WORST + 0.001) });
    const legacy = await t.legacy(), bound = await t.userBound();
    t.fetcher.mockImplementation(providerError(status));
    for (const token of [legacy, legacy, bound]) {
      const response = await t.call(t.post(token));
      // 503 with the allowlisted diagnostics only, and that nothing was billed.
      expect([response.status, await response.json()]).toEqual([503, { code: "model_unavailable", provider_http_status: status, provider_error_code: "server_error", billed: false }]);
    }
    const settled = { spent_usd: 0, model: "gpt-6.1-sol", prompt_version: LEGACY_PROMPT_VERSION, input_tokens: 0, cached_input_tokens: 0,
      output_tokens: 0, calls: 0, ceiling_exceeded: 0, requested_at: t.time.now, created_at: t.time.now };
    expect((await row(t)).results).toEqual([
      { ...settled, device: await sha256(legacy) }, { ...settled, device: await sha256(legacy) }, { ...settled, device: await sha256(bound) }]);
    expect(await ledger(t)).toEqual([0, 0, 0]);
    expect(await t.db.prepare("SELECT proposal_usd FROM user_usage WHERE email = ?").bind(USER).first()).toEqual({ proposal_usd: 0 });
    // The device's allowance (one worst case) is untouched: the next request is admitted and billed.
    t.fetcher.mockImplementation(async () => modelReply());
    expect((await t.call(t.post(legacy))).status).toBe(200);
    expect(await ledger(t)).toEqual([SPENT, 0, 0]);
  });

  it("settles Claude's overload refusal (HTTP 529 with its error object) at 0 too, resent once", async () => {
    const t = await setup({ ...ENV, ANTHROPIC_API_KEY: "test-only" });
    t.fetcher.mockImplementation(async () => Response.json({ type: "error", error: { type: "overloaded_error", message: "private" } }, { status: 529 }));
    const response = await t.call(t.post(await t.legacy(), { context: DISCUSSION_CONTEXT, prompt_version: DISCUSSION_PROMPT_VERSION }, "/v1/discussions"));
    expect([response.status, await response.json()]).toEqual([503, { code: "model_unavailable", provider_http_status: 529, provider_error_code: "overloaded_error", billed: false }]);
    expect(await t.db.prepare("SELECT spent_usd, model, prompt_version, calls FROM settlements").first())
      .toEqual({ spent_usd: 0, model: CLAUDE.model, prompt_version: DISCUSSION_PROMPT_VERSION, calls: 0 });
    expect(await ledger(t)).toEqual([0, 0, 0]);
    expect(t.fetcher).toHaveBeenCalledTimes(2);
  });

  // Claude declined before any output: its usage has no output tokens and its input can be billed.
  const claudeReply = (stop: string, text: string, usage: Record<string, number>) => async () => Response.json({ type: "message", stop_reason: stop,
    content: text ? [{ type: "text", text }] : [], usage });
  const SHORT_ANSWER = JSON.stringify({ implications: ["核小体が小さくなる可能性がある。"], alternatives: ["固定の影響かもしれない。"], next_steps: ["視野を増やして確かめる。"] });
  const discuss = async (t: Awaited<ReturnType<typeof setup>>) =>
    t.call(t.post(await t.legacy(), { context: DISCUSSION_CONTEXT, prompt_version: DISCUSSION_PROMPT_VERSION }, "/v1/discussions"));

  it("settles both calls at their cost, not at the worst case, when the other Claude answers a declined request", async () => {
    const t = await setup({ ...ENV, ANTHROPIC_API_KEY: "test-only" });
    t.fetcher.mockImplementationOnce(claudeReply("refusal", "", { input_tokens: 1000, output_tokens: 0 }))
      .mockImplementationOnce(claudeReply("end_turn", SHORT_ANSWER, { input_tokens: 1000, output_tokens: 200 }));
    const response = await discuss(t);
    expect([response.status, ((await response.json()) as { model: string }).model]).toEqual([200, CLAUDE_WHEN_DECLINED.model]);
    expect(await t.db.prepare("SELECT spent_usd, model, input_tokens, output_tokens, calls FROM settlements").first())
      .toEqual({ spent_usd: (2000 * CLAUDE.cacheWrite + 200 * CLAUDE.output) / 1e6, model: CLAUDE_WHEN_DECLINED.model, input_tokens: 2000, output_tokens: 200, calls: 2 });
    expect((await ledger(t)).slice(1)).toEqual([0, 0]);
  });

  it("never makes a third billable call: a request both models decline fails", async () => {
    const t = await setup({ ...ENV, ANTHROPIC_API_KEY: "test-only" });
    t.fetcher.mockImplementation(claudeReply("refusal", "", { input_tokens: 1000, output_tokens: 0 }));
    const response = await discuss(t);
    expect([response.status, await response.json()]).toEqual([502, { code: "model_refused" }]);
    expect(t.fetcher).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["a relay's timeout (HTTP 408)", async () => Response.json({ error: { type: "timeout_error", message: "private" } }, { status: 408 })],
    ["a gateway's timeout (HTTP 504)", async () => new Response("<html>Gateway Timeout</html>", { status: 504 })],
    ["a gateway's timeout with an error object (HTTP 504)", async () => Response.json({ error: { type: "timeout_error", message: "private" } }, { status: 504 })],
    ["a bad gateway (HTTP 502)", async () => Response.json({ error: { type: "api_error", message: "private" } }, { status: 502 })],
    ["Cloudflare's origin timeout (HTTP 524)", async () => new Response("<html>A timeout occurred</html>", { status: 524 })],
    ["Cloudflare's 520 with an error object", async () => Response.json({ error: { type: "api_error", message: "private" } }, { status: 520 })],
    ["a server error with an HTML body (HTTP 500)", async () => new Response("<html>Internal Server Error</html>", { status: 500 })],
    ["an overload without a body (HTTP 529)", async () => new Response(null, { status: 529 })],
    ["a 503 whose error is not an object", async () => Response.json({ error: "private" }, { status: 503 })],
    ["a redirect (HTTP 302)", async () => new Response(null, { status: 302, headers: { location: "https://elsewhere.example/" } })],
    ["a timeout", async () => { throw new DOMException("timed out", "TimeoutError"); }],
    ["a network failure", async () => { throw new TypeError("network"); }],
    ["an interrupted body", async () => new Response(new ReadableStream({ start(controller) { controller.error(new DOMException("aborted", "AbortError")); } }))],
    ["an unreadable body", async () => new Response("not json", { status: 200 })],
    ["an incomplete answer", async () => new Response(JSON.stringify({ status: "incomplete", output: [], usage: { input_tokens: 1000, output_tokens: 8000 } }))],
  ] as const)("keeps the worst case after %s, where billing is unknown", async (_name, reply) => {
    const t = await setup();
    t.fetcher.mockImplementation(reply);
    const response = await t.call(t.post(await t.legacy()));
    expect(response.status).toBeGreaterThanOrEqual(502);
    // A response after which a call may have been billed never says it was not.
    expect(await response.json()).not.toHaveProperty("billed");
    expect(await t.db.prepare("SELECT spent_usd, model FROM settlements").first()).toEqual({ spent_usd: WORST, model: null });
    expect(await ledger(t)).toEqual([WORST, 0, 0]);
  });

  it("never settles below a completed first call when the provider refuses the repair call", async () => {
    const t = await setup();
    t.fetcher.mockImplementationOnce(async () => new Response(JSON.stringify({ status: "completed",
      output: [{ type: "message", content: [{ type: "output_text", text: "not JSON" }] }], usage: { input_tokens: 1000, output_tokens: 200 } })))
      .mockImplementationOnce(providerError(500));
    const response = await t.call(t.post(await t.legacy()));
    const body = await response.json() as { provider_http_status: number };
    expect([response.status, body.provider_http_status]).toEqual([503, 500]);
    expect(body).not.toHaveProperty("billed");
    expect(t.fetcher).toHaveBeenCalledTimes(2);
    expect(await t.db.prepare("SELECT spent_usd, input_tokens, output_tokens, calls FROM settlements").first())
      .toEqual({ spent_usd: SPENT, input_tokens: 1000, output_tokens: 200, calls: 1 });
    expect(await ledger(t)).toEqual([SPENT, 0, 0]);
  });

  it("keeps the worst case when the completed first call reported no usage", async () => {
    const t = await setup();
    t.fetcher.mockImplementationOnce(async () => new Response(JSON.stringify({ status: "completed",
      output: [{ type: "message", content: [{ type: "output_text", text: "not JSON" }] }] })))
      .mockImplementationOnce(providerError(500));
    expect((await t.call(t.post(await t.legacy()))).status).toBe(503);
    expect(await t.db.prepare("SELECT spent_usd, model FROM settlements").first()).toEqual({ spent_usd: WORST, model: null });
  });

  it("settles at 0 when the budget hold stops the first call, and at the first call's cost when it stops the repair", async () => {
    const t = await setup();
    const token = await t.legacy();
    // The handler's own check passes; the hold appears before the first outbound call.
    vi.spyOn(t.store, "budgetBlocked").mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    const first = await t.call(t.post(token));
    expect([first.status, await first.json()]).toEqual([503, { code: "budget_reconciliation_required", billed: false }]);
    expect(t.fetcher).not.toHaveBeenCalled();
    expect(await t.db.prepare("SELECT spent_usd, calls FROM settlements").first()).toEqual({ spent_usd: 0, calls: 0 });
    // Before the repair call: handler check, first call, then the hold.
    vi.spyOn(t.store, "budgetBlocked").mockResolvedValueOnce(false).mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    t.fetcher.mockImplementationOnce(async () => new Response(JSON.stringify({ status: "completed",
      output: [{ type: "message", content: [{ type: "output_text", text: "not JSON" }] }], usage: { input_tokens: 1000, output_tokens: 200 } })));
    const repair = await t.call(t.post(token));
    // The first call was billed: the refusal does not say otherwise.
    expect([repair.status, await repair.json()]).toEqual([503, { code: "budget_reconciliation_required" }]);
    expect(t.fetcher).toHaveBeenCalledTimes(1);
    expect((await t.db.prepare("SELECT spent_usd, calls FROM settlements ORDER BY spent_usd").all()).results)
      .toEqual([{ spent_usd: 0, calls: 0 }, { spent_usd: SPENT, calls: 1 }]);
    expect(await ledger(t)).toEqual([SPENT, 0, 0]);
  });

  it("does not count a zero settlement toward the 50% notice", async () => {
    const t = await setup();
    const token = await t.legacy();
    // Held spend just below half of the budget: the old worst-case settlement would have crossed it.
    expect(await t.store.reserve("other", MONTH, 0.5 - WORST / 2, 1, t.time.now)).toBe(true);
    t.fetcher.mockImplementation(providerError(500));
    expect((await t.call(t.post(token))).status).toBe(503);
    await t.afterResponse();
    expect(t.mailer.sent).toEqual([]);
    expect(await t.count("budget_notices")).toBe(0);
  });
});
