/** D1Store against real SQLite (node:sqlite) with the committed migrations. */
import { describe, expect, it } from "vitest";
import { D1Store } from "./store";
import { MIGRATIONS, sqliteDatabase } from "./test-support";

const database = () => sqliteDatabase();

describe("D1Store SQL", () => {
  it("atomically records overspending, preserves competing holds and blocks every month", async () => {
    const db = await database(), a = new D1Store(db), b = new D1Store(db);
    await a.reserve("overspend", "2026-10", 0.1, 5, 0);
    await b.reserve("in-flight", "2026-10", 0.2, 5, 1);
    const results = await Promise.all([
      a.settle("overspend", "2026-10", 0.3),
      b.reserve("racing", "2026-10", 0.1, 5, 2),
    ]);
    expect(results[1]).toBe(false);
    expect(await b.budgetBlocked()).toBe(true);
    expect(await b.unsettled("2026-10")).toBe(0.2);
    expect(await b.reserve("next-month", "2026-11", 0.1, 5, 3)).toBe(false);
    await a.settle("overspend", "2026-10", 9); // stale retry cannot change accounting
    await b.settle("in-flight", "2026-10", 0.05);
    expect(await db.prepare("SELECT spent_usd FROM usage_months WHERE month='2026-10'").first()).toEqual({ spent_usd: 0.35 });
    expect(await db.prepare("SELECT reserved_usd, accounted_usd, reason FROM budget_incidents").first())
      .toEqual({ reserved_usd: 0.1, accounted_usd: 0.3, reason: "reservation_exceeded" });
    expect(await b.budgetBlocked()).toBe(true);
    await db.prepare("UPDATE budget_incidents SET resolved_at=10, resolution_note='Reviewed tariff correction'").run();
    expect(await b.budgetBlocked()).toBe(false);
    expect(await b.reserve("retained-history", "2026-10", 4.66, 5, 11)).toBe(false);
  });

  it("latches a per-call ceiling violation even below the two-call reservation", async () => {
    const db = await database(), store = new D1Store(db);
    await store.reserve("bound", "2026-10", 0.5, 5, 0);
    await store.settle("bound", "2026-11", 0.1, undefined, true);
    expect(await store.budgetBlocked()).toBe(false);
    await store.settle("bound", "2026-10", 0.1, undefined, true);
    expect(await store.budgetBlocked()).toBe(true);
    expect(await db.prepare("SELECT reason FROM budget_incidents").first()).toEqual({ reason: "usage_ceiling_exceeded" });
  });

  it("rolls back incident and cost together if settlement cannot commit", async () => {
    const db = await database(), store = new D1Store(db);
    await store.reserve("failure", "2026-10", 0.1, 5, 0);
    await db.prepare("CREATE TRIGGER fail_delete BEFORE DELETE ON reservations BEGIN SELECT RAISE(ABORT, 'test'); END").run();
    await expect(store.settle("failure", "2026-10", 0.3)).rejects.toThrow();
    expect(await store.budgetBlocked()).toBe(false);
    expect(await store.unsettled("2026-10")).toBe(0.1);
    expect(await db.prepare("SELECT COUNT(*) AS n FROM settlements").first()).toEqual({ n: 0 });
    await db.prepare("DROP TRIGGER fail_delete").run();
    await store.settle("failure", "2026-10", 0.3);
    expect(await store.budgetBlocked()).toBe(true);
  });
  it("stores only accounting usage and provenance alongside conservative cost", async () => {
    const db = await database();
    const store = new D1Store(db);
    await store.reserve("metered", "2026-10", 0.8, 1, 0);
    await store.settle("metered", "2026-10", 0.2, { model: "gpt-6.1-sol", promptVersion: "2026-10-05.2", inputTokens: 1000, cachedInputTokens: 700, outputTokens: 200, calls: 1 });
    expect(await db.prepare("SELECT model, prompt_version, input_tokens, cached_input_tokens, output_tokens, calls FROM settlements WHERE id = ?").bind("metered").first())
      .toMatchObject({ model: "gpt-6.1-sol", prompt_version: "2026-10-05.2", input_tokens: 1000, cached_input_tokens: 700, output_tokens: 200, calls: 1 });
  });
  it("rolls back settlement accounting if removing the reservation fails", async () => {
    const db = await database();
    const store = new D1Store(db);
    await store.reserve("crash", "2026-10", 0.8, 1, 0);
    await db.prepare("CREATE TRIGGER test_failure BEFORE DELETE ON reservations BEGIN SELECT RAISE(ABORT, 'test'); END").run();
    await expect(store.settle("crash", "2026-10", 0.2)).rejects.toThrow();
    expect(await store.unsettled("2026-10")).toBe(0.8);
    await db.prepare("DROP TRIGGER test_failure").run();
    await store.settle("crash", "2026-10", 0.2);
    expect(await store.reserve("next", "2026-10", 0.8, 1, 1)).toBe(true);
  });
  it("claims action UUIDs once per device without storing research content", async () => {
    const store = new D1Store(await database());
    expect(await store.claimRequest("dev", "opaque-uuid", 0)).toBe(true);
    expect(await store.claimRequest("dev", "opaque-uuid", 1)).toBe(false);
    expect(await store.claimRequest("dev2", "opaque-uuid", 1)).toBe(true);
  });

  it("settlement retries and wrong-month settlement cannot double charge or lose a hold", async () => {
    const store = new D1Store(await database());
    await store.reserve("retry", "2026-10", 0.8, 1, 0);
    await store.settle("retry", "2026-11", 0.5);
    expect(await store.unsettled("2026-10")).toBe(0.8);
    await store.settle("retry", "2026-10", 0.2);
    await store.settle("retry", "2026-10", 0.2);
    expect(await store.unsettled("2026-10")).toBe(0);
    expect(await store.reserve("next", "2026-10", 0.8, 1, 0)).toBe(true);
  });
  it("redeems an invitation once and only before it expires", async () => {
    const store = new D1Store(await database());
    await store.createInvitation("inv", 1_000);
    expect(await store.redeemInvitation("inv", "dev", 2_000)).toBe(false);
    await store.createInvitation("inv2", 5_000);
    expect(await store.redeemInvitation("inv2", "dev", 2_000)).toBe(true);
    expect(await store.redeemInvitation("inv2", "dev-2", 2_001)).toBe(false);
    expect(await store.deviceActive("dev")).toBe(true);
    expect(await store.deviceActive("dev-2")).toBe(false);
  });

  it("migration 0005 only adds: existing rows, totals and the previous version's statements are unchanged", async () => {
    const { readFileSync } = await import("node:" + "fs") as { readFileSync(path: URL, encoding: string): string };
    const db = await sqliteDatabase(MIGRATIONS.slice(0, 4));
    const previous = new D1Store(db);
    // Rows written by the previous version, with its own statements.
    await db.prepare("INSERT INTO reservations (id, month, amount_usd, created_at, user_email) VALUES ('held', '2026-10', 0.3, 1, 'user@example.org')").run();
    await db.prepare("INSERT INTO reservations (id, month, amount_usd, created_at) VALUES ('old', '2026-10', 0.5, 2)").run();
    await db.prepare("INSERT OR IGNORE INTO settlements (id, month, spent_usd, model, prompt_version, input_tokens, cached_input_tokens, output_tokens, calls, ceiling_exceeded, user_email) "
      + "SELECT id, month, 0.2, 'gpt-6.1-sol', 'p', 1, 0, 1, 1, 0, user_email FROM reservations WHERE id = 'old'").run();
    await db.prepare("INSERT INTO device_usage (device, month, requests) VALUES ('dev', '2026-10', 50)").run();
    const tables = ["reservations", "settlements", "usage_months", "user_usage", "device_usage"];
    const snapshot = () => Promise.all(tables.map(async (table) => (await db.prepare(`SELECT * FROM ${table} ORDER BY 1`).all<Record<string, unknown>>()).results));
    const before = await snapshot();
    for (const statement of readFileSync(new URL("../migrations/0005_cost_controls.sql", import.meta.url), "utf8").split(";\n")) {
      if (statement.replace(/--.*$/gm, "").trim()) await db.prepare(statement).run();
    }
    // Every existing value and total is as before; the new columns are NULL on existing rows.
    const after = await snapshot();
    expect(after.map((rows, index) => rows.map((row, at) => Object.fromEntries(Object.keys(before[index][at]).map((key) => [key, row[key]])))))
      .toEqual(before);
    expect(after[1]).toEqual([expect.objectContaining({ id: "old", device: null, requested_at: null, created_at: null, cache_write_tokens: null })]);
    expect(after[0]).toEqual([expect.objectContaining({ id: "held", device: null })]);
    // The previous version's statements (named columns) still work after the migration, as a rollback needs.
    await db.prepare("INSERT OR IGNORE INTO settlements (id, month, spent_usd, model, prompt_version, input_tokens, cached_input_tokens, output_tokens, calls, ceiling_exceeded, user_email) "
      + "SELECT id, month, 0.1, NULL, NULL, NULL, NULL, NULL, NULL, 0, user_email FROM reservations WHERE id = 'held'").run();
    expect(await previous.monthUsage("2026-10")).toEqual({ spent: 0.30000000000000004, held: 0 });
    expect(await previous.reserve("after", "2026-10", 0.1, 1, 3)).toBe(true);
  });

  it("counts device requests in an hourly window and answers the seconds until it ends", async () => {
    const db = await database(), store = new D1Store(db);
    const hour = 3_600_000, start = Date.UTC(2026, 9, 15, 12);
    const results = [];
    for (let index = 0; index < 4; index += 1) results.push(await store.countHourlyRequest("dev", start + index * 1000, 3));
    expect(results).toEqual([null, null, null, 3597]);
    // Another device has its own window; a limit of 0 refuses every request.
    expect(await store.countHourlyRequest("other", start, 3)).toBeNull();
    expect(await store.countHourlyRequest("closed", start, 0)).toBe(3600);
    // The window is fixed from its first request and starts again after an hour.
    expect(await store.countHourlyRequest("dev", start + hour - 1, 3)).toBe(1);
    expect(await store.countHourlyRequest("dev", start + hour, 3)).toBeNull();
    // Kept in the cloud access's table under its own prefix; nothing is written to the monthly count.
    expect((await db.prepare("SELECT key FROM rate_limits ORDER BY key").all<{ key: string }>()).results.map((row) => row.key))
      .toEqual(["proposal-hour:closed", "proposal-hour:dev", "proposal-hour:other"]);
    expect(await db.prepare("SELECT COUNT(*) AS n FROM device_usage").first()).toEqual({ n: 0 });
  });

  it("holds a legacy device's cost atomically within its allowance, counting settled and outstanding holds", async () => {
    const db = await database(), a = new D1Store(db), b = new D1Store(db);
    expect(await a.reserveForDevice("first", "2026-10", 0.3, 50, 1, "dev", 1)).toBe("ok");
    await a.settle("first", "2026-10", 0.25, undefined, false, 2);
    expect(await a.reserveForDevice("held", "2026-10", 0.35, 50, 3, "dev", 1)).toBe("ok");
    // 0.25 settled + 0.35 held + 0.45 > 1: refused; two racing holds cannot both pass.
    const racing = await Promise.all([a.reserveForDevice("r1", "2026-10", 0.4, 50, 4, "dev", 1), b.reserveForDevice("r2", "2026-10", 0.4, 50, 4, "dev", 1)]);
    expect(racing.sort()).toEqual(["device", "ok"]);
    expect(await a.reserveForDevice("r3", "2026-10", 0.01, 50, 5, "dev", 1)).toBe("device");
    // Other devices and the next month are unaffected; a zero allowance refuses.
    expect(await a.reserveForDevice("other", "2026-10", 0.9, 50, 6, "dev-2", 1)).toBe("ok");
    expect(await a.reserveForDevice("next", "2026-11", 0.9, 50, 7, "dev", 1)).toBe("ok");
    expect(await a.reserveForDevice("closed", "2026-10", 0.01, 50, 8, "dev-3", 0)).toBe("device");
    // The global budget and an open incident still apply.
    expect(await a.reserveForDevice("budget", "2026-10", 0.5, 2, 9, "dev-4", 5)).toBe("budget");
    expect(await db.prepare("SELECT COUNT(*) AS n FROM reservations WHERE id IN ('r3', 'closed', 'budget')").first()).toEqual({ n: 0 });
  });

  it("copies the device and request time to the settlement and keeps cache writes apart", async () => {
    const db = await database(), store = new D1Store(db);
    expect(await store.reserveForUser("bound", "2026-10", 0.5, 5, 1_000, "user@example.org", 5, "dev")).toBe("ok");
    await store.settle("bound", "2026-10", 0.2, { model: "claude-sonnet-5-5", promptVersion: "p", inputTokens: 1000,
      cachedInputTokens: 500, outputTokens: 200, calls: 1, cacheWriteTokens: 400 }, false, 5_000);
    expect(await store.reserve("plain", "2026-10", 0.5, 5, 6_000)).toBe(true);
    await store.settle("plain", "2026-10", 0.5, undefined, false, 7_000);
    expect((await db.prepare("SELECT id, user_email, device, requested_at, created_at, cache_write_tokens, spent_usd FROM settlements ORDER BY id").all()).results)
      .toEqual([
        { id: "bound", user_email: "user@example.org", device: "dev", requested_at: 1_000, created_at: 5_000, cache_write_tokens: 400, spent_usd: 0.2 },
        { id: "plain", user_email: null, device: null, requested_at: 6_000, created_at: 7_000, cache_write_tokens: null, spent_usd: 0.5 },
      ]);
    // The ledger's totals are those of the unchanged trigger.
    expect(await store.monthUsage("2026-10")).toEqual({ spent: 0.7, held: 0 });
    expect(await db.prepare("SELECT proposal_usd FROM user_usage WHERE email = 'user@example.org'").first()).toEqual({ proposal_usd: 0.2 });
  });

  it("claims each notice once, also under concurrency, and claims an unsent one again", async () => {
    const db = await database(), a = new D1Store(db), b = new D1Store(db);
    const claims = await Promise.all([a.claimNotice("2026-10", "50", 1, 600_000), b.claimNotice("2026-10", "50", 1, 600_000)]);
    expect(claims.sort()).toEqual([false, true]);
    // In flight: not claimed again until released or stale.
    expect(await a.claimNotice("2026-10", "50", 2, 600_000)).toBe(false);
    await a.releaseNotice("2026-10", "50");
    expect(await a.claimNotice("2026-10", "50", 3, 600_000)).toBe(true);
    await a.noticeSent("2026-10", "50", 4);
    expect(await a.claimNotice("2026-10", "50", 10_000_000, 600_000)).toBe(false);
    await a.releaseNotice("2026-10", "50");
    expect(await a.claimNotice("2026-10", "50", 10_000_000, 600_000)).toBe(false);
    // A claim whose send never finished is taken again once stale.
    expect(await a.claimNotice("2026-10", "80", 5, 600_000)).toBe(true);
    expect(await a.claimNotice("2026-10", "80", 600_004, 600_000)).toBe(false);
    expect(await a.claimNotice("2026-10", "80", 600_005, 600_000)).toBe(true);
    // Each month has its own notices.
    expect(await a.claimNotice("2026-11", "50", 6, 600_000)).toBe(true);
    expect((await db.prepare("SELECT month, threshold, sent_at FROM budget_notices ORDER BY month, threshold").all()).results).toEqual([
      { month: "2026-10", threshold: "50", sent_at: 4 }, { month: "2026-10", threshold: "80", sent_at: null },
      { month: "2026-11", threshold: "50", sent_at: null },
    ]);
  });

  it("reserves within the budget, settles actual cost and keeps unsettled reservations counted", async () => {
    const store = new D1Store(await database());
    expect(await store.reserve("a", "2026-10", 0.6, 1, 0)).toBe(true);
    expect(await store.reserve("b", "2026-10", 0.6, 1, 1)).toBe(false);
    await store.settle("a", "2026-10", 0.25);
    expect(await store.unsettled("2026-10")).toBe(0);
    expect(await store.reserve("c", "2026-10", 0.7, 1, 2)).toBe(true);
    expect(await store.reserve("d", "2026-10", 0.1, 1, 86_400_000)).toBe(false);
    await store.settle("c", "2026-10", 0.5);
    expect(await store.reserve("e", "2026-10", 0.25, 1, 3)).toBe(true);
    expect(await store.reserve("f", "2026-11", 0.9, 1, 4)).toBe(true);
  });

  it("admits a user-bound hold only within both the global budget and the user's limit", async () => {
    const db = await database(), store = new D1Store(db);
    expect(await store.reserveForUser("u1", "2026-10", 0.6, 5, 0, "a@example.org", 1)).toBe("ok");
    expect(await store.reserveForUser("u2", "2026-10", 0.6, 5, 1, "a@example.org", 1)).toBe("user");
    expect(await store.reserveForUser("u3", "2026-10", 0.6, 5, 2, "b@example.org", 1)).toBe("ok");
    expect(await store.reserveForUser("u4", "2026-10", 4, 5, 3, "c@example.org", 10)).toBe("budget");
    await store.settle("u1", "2026-10", 0.25);
    expect(await db.prepare("SELECT proposal_usd FROM user_usage WHERE email = 'a@example.org'").first()).toEqual({ proposal_usd: 0.25 });
    expect(await store.reserveForUser("u5", "2026-10", 0.7, 5, 4, "a@example.org", 1)).toBe("ok");
    expect(await store.reserveForUser("u6", "2026-11", 0.9, 5, 5, "a@example.org", 1)).toBe("ok");
    // Invitation-era reservations carry no user and never touch per-user usage.
    await store.reserve("legacy", "2026-10", 0.1, 5, 6);
    await store.settle("legacy", "2026-10", 0.1);
    expect(await db.prepare("SELECT COUNT(*) AS n FROM user_usage").first()).toEqual({ n: 1 });
  });
});
