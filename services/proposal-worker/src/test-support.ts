/** Test-only stand-ins: D1 as real SQLite (node:sqlite) with every committed migration, and the admin page's DOM. */
import type { D1Database } from "./store";

// Untyped dynamic imports: the Worker's own type set excludes Node APIs.
const sqliteModule = "node:sqlite";
const fsModule = "node:fs";

export const MIGRATIONS = ["0001_init.sql", "0002_usage_integrity.sql", "0003_budget_reconciliation.sql", "0004_cloud_access.sql", "0005_cost_controls.sql", "0006_web_access.sql",
  "0007_web_request_lab.sql"];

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

/**
 * Just enough of a DOM to run the admin page's script without a browser. A value can only go in as text: markup in it stays
 * visible as such, and a script that handed it to an HTML parser would show nothing here.
 */
export class PageElement {
  className = "";
  value = "";
  hidden = false;
  inert = false;
  open = false;
  parentNode: PageElement | null = null;
  children: PageElement[] = [];
  attributes: Record<string, string> = {};
  /** The one element of the page that has the focus. */
  static focused: PageElement;
  #text = "";
  #listeners: Record<string, (event: { preventDefault(): void }) => void> = {};
  constructor(readonly tag: string) {}
  get textContent(): string { return this.#text + this.children.map((child) => child.textContent).join("|"); }
  set textContent(text: string) { this.#text = text; this.children = []; }
  append(...nodes: PageElement[]) { for (const node of nodes) node.parentNode = this; this.children.push(...nodes); }
  prepend(...nodes: PageElement[]) { this.replaceChildren(...nodes, ...this.children); }
  replaceChildren(...nodes: PageElement[]) { this.children = []; this.append(...nodes); }
  insertRow() { return this.#add("tr"); }
  insertCell() { return this.#add("td"); }
  addEventListener(type: string, listener: (event: { preventDefault(): void }) => void) { this.#listeners[type] = listener; }
  setAttribute(name: string, value: string) { this.attributes[name] = value; }
  removeAttribute(name: string) { delete this.attributes[name]; }
  focus() { PageElement.focused = this; }
  /** What a person does: presses a button (one without a listener sends its form), sends a form, or picks from a list whose value the test has set. */
  act(): void {
    const listener = this.#listeners[{ form: "submit", select: "change" }[this.tag] ?? "click"];
    if (listener) listener({ preventDefault() {} }); else this.parentNode!.#send();
  }
  #send(): void { if (this.tag === "form") this.act(); else this.parentNode!.#send(); }
  all(tag: string): PageElement[] { return this.children.flatMap((child) => [...child.tag === tag ? [child] : [], ...child.all(tag)]); }
  #add(tag: string) { const element = new PageElement(tag); this.append(element); return element; }
}

/** Runs the script of a served page; returns its elements by id. An id that the page's HTML does not have is an error. */
export function openPage(html: string, fetcher: typeof fetch) {
  const elements: Record<string, PageElement> = {};
  const byId = (id: string) => {
    if (elements[id]) return elements[id];
    const tag = new RegExp(`<(\\w+) id="${id}"[^>]*>`).exec(html);
    if (!tag) throw new Error(`The page has no element ${id}.`);
    elements[id] = new PageElement(tag[1]);
    elements[id].hidden = tag[0].endsWith(" hidden>");
    return elements[id];
  };
  const start = html.indexOf(">", html.indexOf("<script")) + 1, script = html.slice(start, html.indexOf("</script>", start));
  PageElement.focused = new PageElement("body");
  const page = { getElementById: byId, createElement: (tag: string) => new PageElement(tag), get activeElement() { return PageElement.focused; } };
  new Function("document", "fetch", "location", "addEventListener", script)(page, fetcher, { hash: "" }, () => undefined);
  return byId;
}
