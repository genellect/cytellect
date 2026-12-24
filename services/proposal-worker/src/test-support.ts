/** Test-only D1 stand-in: real SQLite (node:sqlite) with every committed migration. */
import type { D1Database } from "./store";

// Untyped dynamic imports: the Worker's own type set excludes Node APIs.
const sqliteModule = "node:sqlite";
const fsModule = "node:fs";

export const MIGRATIONS = ["0001_init.sql", "0002_usage_integrity.sql", "0003_budget_reconciliation.sql", "0004_cloud_access.sql", "0005_cost_controls.sql", "0006_web_access.sql"];

export interface TestDatabase extends D1Database {
  /** Applies further committed migrations to the rows already there. */
  migrate(names: string[]): void;
}

export async function sqliteDatabase(migrations = MIGRATIONS): Promise<TestDatabase> {
  const { DatabaseSync } = await import(sqliteModule);
  const { readFileSync } = await import(fsModule);
  const db = new DatabaseSync(":memory:");
  db.exec("PRAGMA foreign_keys = ON");
  const migrate = (names: string[]) => {
    for (const name of names) db.exec(readFileSync(new URL(`../migrations/${name}`, import.meta.url), "utf8"));
  };
  migrate(migrations);
  // meta.changes as D1 counts it: together with the rows that triggers changed.
  const changed = () => Number(db.prepare("SELECT total_changes() AS n").get().n);
  const execute = (query: string, values: unknown[]) => {
    const before = changed();
    db.prepare(query).run(...values);
    return { meta: { changes: changed() - before } };
  };
  const statement = (query: string, values: unknown[] = []) => ({
    query, values,
    bind: (...next: unknown[]) => statement(query, next),
    first: async () => db.prepare(query).get(...values) ?? null,
    run: async () => execute(query, values),
    all: async () => ({ results: db.prepare(query).all(...values) }),
  });
  // D1's batch is one transaction: every statement or none.
  const batch = async (statements: { query: string; values: unknown[] }[]) => {
    db.exec("BEGIN");
    try {
      const results = statements.map((item) => execute(item.query, item.values));
      db.exec("COMMIT");
      return results;
    } catch (error) {
      db.exec("ROLLBACK");
      throw error;
    }
  };
  return { prepare: (query: string) => statement(query), batch, migrate } as unknown as TestDatabase;
}

/**
 * What the legacy invitation redemption needs besides the invitation itself: the rate
 * limiter's database. Its counters are keyed with ADMIN_TOKEN, as on an invitation-only Worker.
 */
export async function redeemSupport() {
  const { D1AuthStore } = await import("./auth-store");
  return { env: {}, options: { auth: new D1AuthStore(await sqliteDatabase()) } };
}
