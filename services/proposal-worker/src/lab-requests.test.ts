/** Proposals and discussions that the API of the Web service asks for (docs/drafts/cloud-migration/contracts.md §7.5), against real
 * SQLite with every migration: a request is counted for its lab and for nobody else, and the requests of the PC edition stay as
 * they are. A stand-in model: no request leaves the test. */
import { describe, expect, it, vi } from "vitest";
import { D1AuthStore } from "./auth-store";
import { DISCUSSION_PROMPT_VERSION } from "./discussion";
import { sha256 } from "./http";
import { handle, readConfig, worstCaseUsd, type Env } from "./index";
import { LEGACY_PROMPT_VERSION } from "./openai";
import { D1Store, HOUR_MS, MemoryStore, type D1Database, type D1Statement } from "./store";
import { MIGRATIONS, sqliteDatabase } from "./test-support";

const LAB = "11111111-1111-4111-8111-111111111111", OTHER = "22222222-2222-4222-8222-222222222222";
const KEY = "k".repeat(43), NEXT_KEY = "n".repeat(43), DEVICE = "d".repeat(43), LOGIN = "l".repeat(43);
const NOW = Date.UTC(2026, 9, 15, 12), MONTH = "2026-10", RESETS = "2026-11-01T00:00:00.000Z";
const DRAFT = {
  recipe: "nuclear-intensity", channels: [{ token: "dapi", stain: "DAPI", role: "nuclear", reason: "核染色" }],
  metrics: [{ metric: "area", channel: null, region: "nucleus" }],
  statistics: { kind: "descriptive", test: null, omnibus: null, association: null, x: null, y: null }, additional_analyses: [],
  figures: [{ kind: "field-distribution", metric: "area", channel: null, region: "nucleus", analysis_index: 0 }],
  missing_information: [], reference_ids: ["senft-2023"], rationale: "核面積の分布を視野ごとに示す。",
};
const CONTEXT = { protocol: "1.1.0", goal: "核面積", channels: [{ token: "dapi", stain: "DAPI", role: "nuclear" }], field_count: 2 };
const DISCUSSION = {
  prompt_version: DISCUSSION_PROMPT_VERSION, context: {
    protocol: "result-discussion/1.0.0", language: "ja", experiment: { purpose: "処理で核小体が変わるかを見る", cells: "U2OS", stains: ["NPM1"] },
    result: {
      metric: "nucleolar_area_px", region: "nucleoplasm", stain: null, unit: "px²", scale: "ratio", control: "Untreated", treatment: "Treated", design: "paired",
      test: "none", exploratory_threshold: false, n_control: 3, n_treatment: 3, n_runs: 3, p_value: null, effect: null,
      groups: [{ condition: "Untreated", mean: 623.8 }, { condition: "Treated", mean: 450.8 }], difference: null, ratio: null,
      runs: [{ run: "run 1", control: 566.5, treatment: 469.8, difference: -96.7, ratio: 0.83 }], warnings: [], heading: null,
    },
  },
};
const DISCUSSED = { implications: ["核小体が小さくなる可能性がある。"], alternatives: ["視野の細胞密度の違いでも説明できる。"], next_steps: ["視野を増やして確かめる。"] };
const PC: Env = {
  DB: undefined as never, OPENAI_API_KEY: "sk-test", OPENAI_MODEL: "gpt-6.1-sol", MONTHLY_BUDGET_USD: "1", PRICE_INPUT_USD_PER_MTOK: "2",
  PRICE_OUTPUT_USD_PER_MTOK: "10", PRICE_CACHED_INPUT_USD_PER_MTOK: "0.10", PRICE_CACHE_WRITE_USD_PER_MTOK: "2.50",
};
/** Accounted cost of one stand-in answer: 1000 input tokens at the cache-write tariff and 200 output tokens. */
const SPENT = (1000 * 2.5 + 200 * 10) / 1e6;
const WORST = worstCaseUsd({ ...readConfig(PC)!, promptVersion: LEGACY_PROMPT_VERSION } as never, CONTEXT, []);

/** The database, with the text of every statement that is prepared. */
function watched(db: D1Database): { db: D1Database; statements: string[] } {
  const statements: string[] = [];
  return { statements, db: { prepare: (query: string): D1Statement => { statements.push(query); return db.prepare(query); }, batch: (all) => db.batch(all) } };
}

async function setup(more: Partial<Env> = {}, migrations = MIGRATIONS) {
  const raw = await sqliteDatabase(migrations), { db, statements } = watched(raw);
  const store = new D1Store(db), auth = new D1AuthStore(db), time = { now: NOW };
  const env: Env = { ...PC, HOSTED_API_TOKEN_SHA256: await sha256(KEY), LAB_PROPOSAL_USD_MONTH: "1", ...more };
  const fetcher = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => new Response(JSON.stringify({
    status: "completed", usage: { input_tokens: 1000, output_tokens: 200 }, output: [{ type: "message", content: [{ type: "output_text",
      text: JSON.stringify(String(init?.body).includes("result-discussion") ? DISCUSSED : DRAFT) }] }] })));
  if (migrations === MIGRATIONS) {
    for (const [id, name] of [[LAB, "研究室 A"], [OTHER, "研究室 B"]]) await raw.prepare("INSERT INTO labs (id, name, created_at) VALUES (?, ?, 1)").bind(id, name).run();
  }
  const ask = async ({ key = KEY, lab = LAB as string | null, id = crypto.randomUUID() as string | null, path = "/v1/proposals", body = { context: CONTEXT } as unknown } = {}) => {
    const response = await handle(new Request(`https://relay.example${path}`, { method: "POST", body: JSON.stringify(body), headers: {
      authorization: `Bearer ${key}`, ...(id ? { "idempotency-key": id } : {}), ...(lab === null ? {} : { "x-cytellect-lab": lab }) } }),
    env, store, { auth, now: () => time.now, fetcher, pause: async () => {} });
    return [response.status, await response.json() as Record<string, unknown>] as const;
  };
  const rows = async (query: string) => (await raw.prepare(query).all()).results;
  /** A device of an invitation and one of a login. */
  const devices = async () => {
    await store.createInvitation("invitation", NOW + 1);
    await store.redeemInvitation("invitation", await sha256(DEVICE), NOW);
    await auth.allow("person@example.org", NOW);
    await auth.addDevice(await sha256(LOGIN), "person@example.org", NOW, NOW + 90 * 86_400_000);
  };
  return { ask, rows, store, raw, time, env, fetcher, devices, statements };
}

describe("a request of the Web service's API", () => {
  it("is counted for its lab and in the whole, and for no person or device", async () => {
    const t = await setup();
    expect((await t.ask())[0]).toBe(200);
    expect(await t.ask({ path: "/v1/discussions", body: DISCUSSION })).toMatchObject([200, { draft: DISCUSSED }]);
    expect((await t.ask({ lab: OTHER }))[0]).toBe(200);
    expect(await t.rows("SELECT lab_id, requests, round(proposal_usd, 6) AS usd FROM lab_ai_usage WHERE month = '2026-10' ORDER BY lab_id")).toEqual([
      { lab_id: LAB, requests: 2, usd: 2 * SPENT }, { lab_id: OTHER, requests: 1, usd: SPENT }]);
    expect(await t.rows("SELECT round(spent_usd, 6) AS usd FROM usage_months")).toEqual([{ usd: Math.round(3 * SPENT * 1e6) / 1e6 }]);
    expect(await t.rows("SELECT lab_id, user_email, device FROM settlements ORDER BY lab_id")).toEqual(
      [LAB, LAB, OTHER].map((lab_id) => ({ lab_id, user_email: null, device: null })));
    expect(await t.rows("SELECT * FROM user_usage")).toEqual([]);
    expect(await t.rows("SELECT DISTINCT device FROM proposal_requests ORDER BY device")).toEqual([{ device: `lab:${LAB}` }, { device: `lab:${OTHER}` }]);
    expect(await t.rows("SELECT * FROM reservations")).toEqual([]);
    // The model is told nothing of the lab.
    expect(JSON.stringify(t.fetcher.mock.calls)).not.toContain(LAB);
  });

  it("is paid for once, however often it is sent", async () => {
    const t = await setup(), id = crypto.randomUUID();
    expect((await t.ask({ id }))[0]).toBe(200);
    for (const again of [id, id.toUpperCase()]) expect(await t.ask({ id: again })).toEqual([409, { code: "duplicate_request" }]);
    expect(t.fetcher).toHaveBeenCalledTimes(1);
    expect(await t.rows("SELECT requests FROM lab_ai_usage")).toEqual([{ requests: 1 }]);
    // Another lab's request that has the same number by chance is another request.
    expect((await t.ask({ id, lab: OTHER }))[0]).toBe(200);
  });

  it("is refused at the lab's limit with the day on which it begins again, and other labs go on", async () => {
    const t = await setup({ LAB_PROPOSAL_USD_MONTH: String(WORST + SPENT / 2) });
    const refused = [429, { code: "quota_exceeded", resets_at: RESETS }];
    expect((await t.ask())[0]).toBe(200);
    expect(await t.ask()).toEqual(refused);
    expect((await t.ask({ lab: OTHER }))[0]).toBe(200);
    expect(t.fetcher).toHaveBeenCalledTimes(2);
    // The limit that the owner has set for this lab comes before the usual one.
    await t.raw.prepare("UPDATE labs SET proposal_usd_month = ? WHERE id = ?").bind(WORST + 10 * SPENT, LAB).run();
    expect((await t.ask())[0]).toBe(200);
    await t.raw.prepare("UPDATE labs SET proposal_usd_month = 0 WHERE id = ?").bind(LAB).run();
    expect(await t.ask()).toEqual(refused);
    await t.raw.prepare("UPDATE labs SET proposal_usd_month = NULL WHERE id = ?").bind(LAB).run();
    t.time.now = Date.parse(RESETS);
    expect((await t.ask())[0]).toBe(200);
  });

  it("counts what is still open, so that two at once do not pass the limit together", async () => {
    const t = await setup({ LAB_PROPOSAL_USD_MONTH: String(WORST * 1.5) }), open: (() => void)[] = [];
    const answer = t.fetcher.getMockImplementation()!;
    t.fetcher.mockImplementation(async (url, init) => { await new Promise<void>((go) => { open.push(go); }); return answer(url, init); });
    const first = t.ask();
    await vi.waitFor(() => expect(open).toHaveLength(1));
    expect(await t.ask()).toEqual([429, { code: "quota_exceeded", resets_at: RESETS }]);
    open[0]();
    expect((await first)[0]).toBe(200);
    const store = new MemoryStore();
    for (const each of [t.store, store]) {
      expect(await each.reserveForLab("a", MONTH, 0.5, 9, NOW, "x", 0.75)).toBe("ok");
      expect(await each.reserveForLab("b", MONTH, 0.5, 9, NOW, "x", 0.75)).toBe("lab");
      expect(await each.reserveForLab("c", MONTH, 0.5, 0.75, NOW, "y", 0.75)).toBe("budget");
      await each.settle("a", MONTH, 0.25, undefined, false, NOW, true);
      expect(await each.reserveForLab("d", MONTH, 0.5, 9, NOW, "x", 0.75)).toBe("ok");
    }
  });

  it("is counted for its lab at the reserved amount when the answer is lost or cannot be used", async () => {
    for (const answer of [async () => { throw new TypeError("the connection ended"); }, async () => new Response("not an answer")]) {
      const t = await setup();
      t.fetcher.mockImplementation(answer);
      expect((await t.ask())[0]).toBeGreaterThanOrEqual(500);
      expect(await t.rows("SELECT * FROM reservations")).toEqual([]);
      const [used] = await t.rows("SELECT lab_id, requests, proposal_usd FROM lab_ai_usage") as { lab_id: string; requests: number; proposal_usd: number }[];
      expect(used).toMatchObject({ lab_id: LAB, requests: 1 });
      expect(used.proposal_usd).toBeCloseTo(WORST, 9);
    }
  });

  it("is refused for a lab whose own limit is 0, also before it has used anything", async () => {
    const t = await setup();
    await t.raw.prepare("UPDATE labs SET proposal_usd_month = 0 WHERE id = ?").bind(LAB).run();
    expect(await t.ask()).toEqual([429, { code: "quota_exceeded", resets_at: RESETS }]);
    expect(t.fetcher).not.toHaveBeenCalled();
    expect((await t.ask({ lab: OTHER }))[0]).toBe(200);
  });

  it("is refused by the budget of all with the answer that a person gets", async () => {
    const t = await setup({ MONTHLY_BUDGET_USD: String(WORST / 2) });
    await t.devices();
    const refused = [429, { code: "monthly_budget_exhausted", resets_at: RESETS }];
    expect(await t.ask()).toEqual(refused);
    expect(await t.ask({ key: LOGIN, lab: null })).toEqual(refused);
    expect(t.fetcher).not.toHaveBeenCalled();
  });

  it("is limited by the hour for the whole lab, apart from the devices", async () => {
    const t = await setup({ LAB_HOURLY_REQUESTS: "2", DEVICE_HOURLY_REQUESTS: "0" });
    expect([(await t.ask())[0], (await t.ask())[0]]).toEqual([200, 200]);
    expect(await t.ask()).toEqual([429, { code: "rate_limited", retry_after_seconds: HOUR_MS / 1000 }]);
    expect((await t.ask({ lab: OTHER }))[0]).toBe(200);
    t.time.now += HOUR_MS;
    expect((await t.ask())[0]).toBe(200);
  });

  it("uses the usual values where nothing is set, and nothing where a value is malformed", () => {
    const limits = (more: Partial<Env>) => { const { labUsd, labHourlyRequests } = readConfig({ ...PC, ...more })!; return [labUsd, labHourlyRequests]; };
    const users = readConfig(PC)!.deviceUsd;
    expect(limits({})).toEqual([users, 240]);
    expect(limits({ LAB_PROPOSAL_USD_MONTH: "", LAB_HOURLY_REQUESTS: " ", USER_PROPOSAL_USD_MONTH: "0.5" })).toEqual([0.5, 240]);
    for (const wrong of ["-1", "much"]) expect(limits({ LAB_PROPOSAL_USD_MONTH: wrong, LAB_HOURLY_REQUESTS: wrong })).toEqual([0, 0]);
  });

  it("needs a lab that is in use", async () => {
    const t = await setup();
    await t.raw.prepare("UPDATE labs SET state = 'closed' WHERE id = ?").bind(OTHER).run();
    for (const lab of [null, "", "lab", OTHER, `lab:${LAB}`, `${LAB}, ${LAB}`, "33333333-3333-4333-8333-333333333333"]) {
      expect(await t.ask({ lab })).toEqual([403, { code: "lab_unknown" }]);
    }
    expect(t.fetcher).not.toHaveBeenCalled();
    expect(await t.rows("SELECT key FROM rate_limits")).toEqual([]);
  });

  it("passes the check of the versions without being counted", async () => {
    const t = await setup();
    expect(await t.ask({ id: null })).toEqual([400, { code: "request_id_required" }]);
    expect([await t.rows("SELECT key FROM rate_limits"), await t.rows("SELECT id FROM reservations")]).toEqual([[], []]);
  });

  it("is accepted with either key while the key is changed, and with none when the setting is empty", async () => {
    const t = await setup(), [old, next] = [await sha256(KEY), await sha256(NEXT_KEY)];
    const accepted = async (value: string | undefined) => {
      t.env.HOSTED_API_TOKEN_SHA256 = value;
      return [(await t.ask())[0], (await t.ask({ key: NEXT_KEY }))[0]];
    };
    expect(await accepted(old)).toEqual([200, 401]);
    expect(await accepted(`${old}, ${next.toUpperCase()}`)).toEqual([200, 200]);
    expect(await accepted(next)).toEqual([401, 200]);
    // The key itself, or half of a hash, in the setting opens nothing.
    for (const closed of [undefined, "", ",", KEY, old.slice(1), `${old}${next}`]) expect(await accepted(closed)).toEqual([401, 401]);
    expect(await t.ask()).toEqual([401, { code: "unauthorized" }]);
  });
});

describe("a request of the PC edition", () => {
  const ledger = "SELECT s.month, s.spent_usd, s.model, s.prompt_version, s.calls, s.user_email, s.device, s.requested_at, s.created_at, s.lab_id FROM settlements s ORDER BY s.device";

  it("is answered and counted the same whatever it says of a lab and whatever is set for labs", async () => {
    const outcomes = [];
    for (const [lab, more] of [[null, { HOSTED_API_TOKEN_SHA256: undefined, LAB_PROPOSAL_USD_MONTH: undefined }], [LAB, {}],
      [LAB, { LAB_PROPOSAL_USD_MONTH: "0", LAB_HOURLY_REQUESTS: "0" }], ["33333333-3333-4333-8333-333333333333", {}]] as [string | null, Partial<Env>][]) {
      const t = await setup(more);
      await t.devices();
      t.statements.length = 0;
      const answers = [];
      for (const key of [DEVICE, LOGIN, "unknown".repeat(6)]) answers.push(await t.ask({ key, lab }));
      expect(answers.map(([status]) => status)).toEqual([200, 200, 401]);
      expect(await t.rows("SELECT * FROM lab_ai_usage")).toEqual([]);
      outcomes.push({ answers, statements: [...t.statements], ledger: await t.rows(ledger), hours: await t.rows("SELECT key, count FROM rate_limits ORDER BY key"),
        users: await t.rows("SELECT * FROM user_usage"), sent: t.fetcher.mock.calls.map(([, init]) => init?.body) });
    }
    expect(outcomes[0].ledger).toHaveLength(2);
    expect(outcomes[0].statements.filter((text) => /\blab/.test(text))).toEqual([]);
    for (const outcome of outcomes.slice(1)) expect(outcome).toEqual(outcomes[0]);
  });

  it("is settled on a database that has nothing of the labs yet", async () => {
    const t = await setup({}, MIGRATIONS.slice(0, 5));
    await t.devices();
    expect([(await t.ask({ key: DEVICE, lab: null }))[0], (await t.ask({ key: LOGIN, lab: null }))[0]]).toEqual([200, 200]);
    expect(await t.rows("SELECT COUNT(*) AS n FROM settlements")).toEqual([{ n: 2 }]);
  });
});
