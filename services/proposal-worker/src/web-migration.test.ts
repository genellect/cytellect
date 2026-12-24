/** Migrations 0006 and 0007 on a database that already holds rows of the previous version, and the previous version's statements after them. */
import { describe, expect, it } from "vitest";
import { MIGRATIONS, sqliteDatabase, type TestDatabase } from "./test-support";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const NOW = Date.UTC(2027, 0, 5), MONTH = "2027-01";
const LAB = "11111111-1111-4111-8111-111111111111", OTHER_LAB = "22222222-2222-4222-8222-222222222222";
const A = "a@example.org", B = "b@example.org", C = "c@example.org";

const run = (db: TestDatabase, sql: string, ...values: unknown[]) => db.prepare(sql).bind(...values).run();
const rows = async <T = Record<string, unknown>>(db: TestDatabase, sql: string, ...values: unknown[]) =>
  (await db.prepare(sql).bind(...values).all<T>()).results;
const userId = async (db: TestDatabase, email: string) => (await rows<{ id: string }>(db, "SELECT id FROM users WHERE email = ?", email))[0]?.id;

/** INSERTs with the columns that the previous version's auth-store.ts and store.ts name. */
const PREVIOUS = {
  request: "INSERT INTO users (email, state, created_at, requested_at) VALUES (?, 'pending', ?, ?) "
    + "ON CONFLICT (email) DO UPDATE SET requested_at = COALESCE(requested_at, excluded.requested_at)",
  allow: "INSERT INTO users (email, state, created_at, approved_at) VALUES (?, 'allowed', ?, ?) "
    + "ON CONFLICT (email) DO UPDATE SET state = 'allowed', approved_at = excluded.approved_at, revoked_at = NULL",
  revoke: "INSERT INTO users (email, state, created_at, revoked_at) VALUES (?, 'revoked', ?, ?) "
    + "ON CONFLICT (email) DO UPDATE SET state = 'revoked', revoked_at = excluded.revoked_at",
  code: "INSERT INTO login_codes (email, purpose, code_hash, sent_at, expires_at, attempts) VALUES (?, ?, ?, ?, ?, 0) "
    + "ON CONFLICT (email, purpose) DO UPDATE SET code_hash = excluded.code_hash, sent_at = excluded.sent_at, expires_at = excluded.expires_at, attempts = 0",
  device: "INSERT INTO user_devices (hash, email, created_at, last_used_at, expires_at) VALUES (?, ?, ?, ?, ?)",
  reserve: "INSERT INTO reservations (id, month, amount_usd, created_at, user_email, device) SELECT ?, ?, ?, ?, ?, ?",
  settle: "INSERT OR IGNORE INTO settlements (id, month, spent_usd, model, prompt_version, input_tokens, cached_input_tokens, output_tokens, calls, "
    + "ceiling_exceeded, user_email, device, requested_at, created_at, cache_write_tokens) "
    + "SELECT id, month, ?, NULL, NULL, NULL, NULL, NULL, 1, 0, user_email, device, created_at, ?, NULL FROM reservations WHERE id = ? AND month = ?",
};

/** A database at migration 0005 with rows in every table that 0006 touches or refers to. */
async function previousDatabase() {
  const db = await sqliteDatabase(MIGRATIONS.slice(0, 5));
  await run(db, PREVIOUS.allow, A, NOW, NOW);
  await run(db, PREVIOUS.request, B, NOW, NOW);
  await run(db, PREVIOUS.revoke, C, NOW, NOW);
  await run(db, "UPDATE users SET gpu_seconds_month = 600, proposal_usd_month = 2 WHERE email = ?", A);
  await run(db, PREVIOUS.device, "d".repeat(64), A, NOW, NOW, NOW + 1);
  await run(db, PREVIOUS.code, A, "device", "h", NOW, NOW + 1);
  await run(db, "INSERT INTO user_usage (email, month, gpu_seconds) VALUES (?, ?, 40)", A, MONTH);
  await run(db, PREVIOUS.reserve, "settled", MONTH, 0.5, NOW, A, "dev");
  await run(db, PREVIOUS.settle, 0.25, NOW, "settled", MONTH);
  await run(db, PREVIOUS.reserve, "held-user", MONTH, 0.5, NOW, A, "dev");
  await run(db, PREVIOUS.reserve, "held-legacy", MONTH, 0.5, NOW, null, "legacy");
  return db;
}

const snapshot = async (db: TestDatabase, tables: string[]) =>
  Object.fromEntries(await Promise.all(tables.map(async (table) => [table, await rows(db, `SELECT * FROM ${table} ORDER BY 1`)] as const)));
const definitions = async (db: TestDatabase) =>
  Object.fromEntries((await rows<{ name: string; sql: string }>(db, "SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL")).map((row) => [row.name, row.sql]));

describe("migration 0006", () => {
  it("only adds: earlier rows, tables, indexes and settle_reservation are unchanged", async () => {
    const db = await previousDatabase();
    const tables = (await rows<{ name: string }>(db, "SELECT name FROM sqlite_master WHERE type = 'table'")).map((row) => row.name);
    const before = await snapshot(db, tables), defined = await definitions(db);
    db.migrate(["0006_web_access.sql"]);
    const after = await snapshot(db, tables);
    for (const table of tables) {
      // Every earlier column keeps its value; a column of 0006 is NULL on an existing row, except the user's new number.
      const added = Object.keys(after[table][0] ?? {}).filter((column) => before[table].length > 0 && !(column in before[table][0]));
      expect(after[table].map((row) => Object.fromEntries(Object.entries(row).filter(([column]) => !added.includes(column))))).toEqual(before[table]);
      for (const column of added.filter((name) => name !== "id")) expect(after[table].map((row) => row[column])).toEqual(after[table].map(() => null));
      expect(added).toEqual({ users: ["id", "web_requested_at", "web_notified_at"], reservations: ["lab_id"], settlements: ["lab_id"] }[table] ?? []);
    }
    const now = await definitions(db);
    for (const name of Object.keys(defined).filter((item) => !["users", "reservations", "settlements"].includes(item))) expect(now[name]).toBe(defined[name]);
    expect(now.settle_reservation).toBe(defined.settle_reservation);
    expect(await rows(db, "PRAGMA foreign_key_check")).toEqual([]);
  });

  it("gives every existing user a number of their own", async () => {
    const db = await previousDatabase();
    db.migrate(["0006_web_access.sql"]);
    const ids = (await rows<{ id: string }>(db, "SELECT id FROM users")).map((row) => row.id);
    expect(ids).toHaveLength(3);
    for (const id of ids) expect(id).toMatch(UUID);
    expect(new Set(ids).size).toBe(3);
    await expect(run(db, "UPDATE users SET id = ? WHERE email = ?", await userId(db, A), C)).rejects.toThrow(/UNIQUE/);
  });

  it("numbers the users that the previous version adds after a rollback, and keeps a number once given", async () => {
    const db = await previousDatabase();
    db.migrate(["0006_web_access.sql"]);
    for (const [index, statement] of [PREVIOUS.request, PREVIOUS.allow, PREVIOUS.revoke].entries()) {
      const email = `new-${index}@example.org`;
      await run(db, statement, email, NOW, NOW);
      expect(await userId(db, email)).toMatch(UUID);
    }
    const first = await userId(db, A);
    await run(db, PREVIOUS.revoke, A, NOW, NOW);
    await run(db, PREVIOUS.allow, A, NOW, NOW);
    expect(await userId(db, A)).toBe(first);
    expect(await rows(db, "SELECT COUNT(*) AS n FROM users WHERE id IS NULL")).toEqual([{ n: 0 }]);
    // D1 reports the row updated by the trigger too, so `changes === 1` says nothing after a write to users.
    expect((await run(db, PREVIOUS.request, "counted@example.org", NOW, NOW)).meta.changes).toBe(2);
  });

  it("keeps the previous version's accounting: a PC request is settled as before and never counted for a lab", async () => {
    const db = await previousDatabase();
    db.migrate(["0006_web_access.sql"]);
    await run(db, PREVIOUS.settle, 0.125, NOW, "held-user", MONTH);
    await run(db, PREVIOUS.settle, 0.5, NOW, "held-legacy", MONTH);
    expect(await rows(db, "SELECT spent_usd FROM usage_months")).toEqual([{ spent_usd: 0.875 }]);
    expect(await rows(db, "SELECT email, gpu_seconds, proposal_usd FROM user_usage")).toEqual([{ email: A, gpu_seconds: 40, proposal_usd: 0.375 }]);
    expect(await rows(db, "SELECT * FROM reservations")).toEqual([]);
    expect(await rows(db, "SELECT * FROM lab_ai_usage")).toEqual([]);
  });

  it("counts a lab's settlement once, for the lab and the whole service, whatever is repeated", async () => {
    const db = await previousDatabase();
    db.migrate(["0006_web_access.sql"]);
    await run(db, "INSERT INTO labs (id, name, created_at) VALUES (?, '研究室 A', ?)", LAB, NOW);
    const settle = "INSERT OR IGNORE INTO settlements (id, month, spent_usd, lab_id) SELECT id, month, ?, lab_id FROM reservations WHERE id = ? AND month = ?";
    for (const id of ["lab-1", "lab-2"]) await run(db, "INSERT INTO reservations (id, month, amount_usd, created_at, lab_id) VALUES (?, ?, 0.5, ?, ?)", id, MONTH, NOW, LAB);
    for (let repeat = 0; repeat < 3; repeat += 1) await run(db, settle, 0.25, "lab-1", MONTH);
    expect(await rows(db, "SELECT * FROM lab_ai_usage")).toEqual([{ lab_id: LAB, month: MONTH, proposal_usd: 0.25, requests: 1 }]);
    await run(db, settle, 0.125, "lab-2", MONTH);
    expect(await rows(db, "SELECT * FROM lab_ai_usage")).toEqual([{ lab_id: LAB, month: MONTH, proposal_usd: 0.375, requests: 2 }]);
    // settle_reservation ran for the same rows: the budget counts them, the holds are gone, and no user is charged.
    expect(await rows(db, "SELECT spent_usd FROM usage_months")).toEqual([{ spent_usd: 0.625 }]);
    expect(await rows(db, "SELECT id FROM reservations ORDER BY id")).toEqual([{ id: "held-legacy" }, { id: "held-user" }]);
    expect(await rows(db, "SELECT email, proposal_usd FROM user_usage")).toEqual([{ email: A, proposal_usd: 0.25 }]);
  });

  it("lets a person be in one lab at a time, also when two labs add them at once", async () => {
    const db = await previousDatabase();
    db.migrate(["0006_web_access.sql"]);
    for (const id of [LAB, OTHER_LAB]) await run(db, "INSERT INTO labs (id, name, created_at) VALUES (?, '研究室', ?)", id, NOW);
    const user = await userId(db, A);
    const join = (lab: string, role = "member") => run(db, "INSERT INTO lab_members (lab_id, user_id, role, joined_at) VALUES (?, ?, ?, ?)", lab, user, role, NOW);
    const both = await Promise.allSettled([join(LAB, "owner"), join(OTHER_LAB)]);
    expect(both.map((item) => item.status).sort()).toEqual(["fulfilled", "rejected"]);
    const current = await rows<{ lab_id: string }>(db, "SELECT lab_id FROM lab_members WHERE user_id = ? AND removed_at IS NULL", user);
    expect(current).toHaveLength(1);
    // After leaving, the person can join the other lab; the earlier membership stays on record.
    await run(db, "UPDATE lab_members SET removed_at = ? WHERE user_id = ?", NOW, user);
    await join(current[0].lab_id === LAB ? OTHER_LAB : LAB);
    expect(await rows(db, "SELECT COUNT(*) AS n, SUM(removed_at IS NULL) AS current FROM lab_members")).toEqual([{ n: 2, current: 1 }]);
    // Coming back while in another lab is refused too.
    await expect(run(db, "UPDATE lab_members SET removed_at = NULL WHERE lab_id = ?", current[0].lab_id)).rejects.toThrow(/UNIQUE/);
  });

  it("refuses values outside the new tables' rules", async () => {
    const db = await previousDatabase();
    db.migrate(["0006_web_access.sql"]);
    const user = await userId(db, A);
    await run(db, "INSERT INTO labs (id, name, created_at) VALUES (?, '研究室', ?)", LAB, NOW);
    for (const [sql, ...values] of [
      ["INSERT INTO labs (id, name, created_at) VALUES ('short', '研究室', 1)"],
      ["INSERT INTO labs (id, name, created_at) VALUES (?, '', 1)", OTHER_LAB],
      ["INSERT INTO labs (id, name, created_at) VALUES (?, ?, 1)", OTHER_LAB, "あ".repeat(81)],
      ["UPDATE labs SET state = 'paused'"],
      ["INSERT INTO lab_members (lab_id, user_id, role, joined_at) VALUES (?, ?, 'guest', 1)", LAB, user],
      ["INSERT INTO lab_members (lab_id, user_id, role, joined_at) VALUES (?, 'nobody', 'member', 1)", LAB],
      ["INSERT INTO web_login_codes (email, purpose, code_hash, sent_at, expires_at) VALUES (?, 'device', 'h', 1, 2)", A],
      ["INSERT INTO login_codes (email, purpose, code_hash, sent_at, expires_at) VALUES (?, 'web', 'h', 1, 2)", A],
      ["INSERT INTO web_sessions (hash, user_id, created_at, last_used_at, expires_at) VALUES ('h', 'nobody', 1, 1, 2)"],
    ] as [string, ...unknown[]][]) await expect(run(db, sql, ...values)).rejects.toThrow(/constraint failed/);
    await run(db, "INSERT INTO labs (id, name, created_at) VALUES (?, ?, 1)", OTHER_LAB, "あ".repeat(80));
  });
});

describe("migration 0007", () => {
  it("only adds an empty column, and the previous version's statements go on", async () => {
    const db = await previousDatabase();
    db.migrate(["0006_web_access.sql"]);
    const before = await rows(db, "SELECT * FROM users ORDER BY email");
    db.migrate(["0007_web_request_lab.sql"]);
    expect(await rows(db, "SELECT * FROM users ORDER BY email")).toEqual(before.map((row) => ({ ...row, web_requested_lab: null })));
    await run(db, PREVIOUS.request, "d@example.org", NOW, NOW);
    await run(db, PREVIOUS.allow, B, NOW, NOW);
    expect(await rows(db, "SELECT email, state, web_requested_lab FROM users WHERE email IN (?, 'd@example.org') ORDER BY email", B))
      .toEqual([{ email: B, state: "allowed", web_requested_lab: null }, { email: "d@example.org", state: "pending", web_requested_lab: null }]);
    for (const name of ["", "あ".repeat(81)]) await expect(run(db, "UPDATE users SET web_requested_lab = ?", name)).rejects.toThrow("CHECK constraint failed");
  });
});
