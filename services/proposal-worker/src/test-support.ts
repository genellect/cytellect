/** Test-only stand-ins: D1 as real SQLite (node:sqlite) with every committed migration, and the admin page's DOM. */
import { sha256, token } from "./http";
import type { D1Database } from "./store";

// Untyped dynamic imports: the Worker's own type set excludes Node APIs.
const sqliteModule = "node:sqlite";
const fsModule = "node:fs";

export const MIGRATIONS = ["0001_init.sql", "0002_usage_integrity.sql", "0003_budget_reconciliation.sql", "0004_cloud_access.sql", "0005_cost_controls.sql", "0006_web_access.sql",
  "0007_web_request_lab.sql", "0008_identities.sql"];

export interface TestDatabase extends D1Database {
  /** Applies further committed migrations to the rows already there. */
  migrate(names: string[]): void;
  /** Imports files of scripts/ with their values, as scripts/cloud_setup.py does: all of it or nothing. */
  importFiles(names: string[], values: Record<string, string | number>): void;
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
  const importFiles = (names: string[], values: Record<string, string | number>) => {
    const text = names.map((name) => readFileSync(new URL(`../scripts/${name}.sql`, import.meta.url), "utf8").replace(/^--.*$/gm, "")).join("\n");
    db.exec("BEGIN");
    try {
      db.exec(text.replace(/:([a-z]+)\b/g, (_: string, name: string) => typeof values[name] === "number" ? String(values[name]) : `'${values[name]}'`));
      db.exec("COMMIT");
    } catch (error) {
      db.exec("ROLLBACK");
      throw error;
    }
  };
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
  return { prepare: (query: string) => statement(query), batch, migrate, importFiles } as unknown as TestDatabase;
}

/**
 * The test-only person of staging with the SQL of the setup (`check-person` of scripts/cloud_setup.py; tests/test_cloud_setup.py runs that
 * command itself). `begin` returns the value of a new session, `revoke` ends all of them.
 */
export const CHECK_PERSON = { email: "check-a@cytellect.invalid", name: "確認用 A", lab: "99999999-9999-4999-8999-999999999999" };
export const checkPerson = (db: TestDatabase) => ({
  begin: async () => {
    const value = token(), now = Date.now();
    db.importFiles(["join-lab", "end-sessions", "add-session"], { ...CHECK_PERSON, hash: await sha256(value), now, expires: now + 90 * 24 * 3600 * 1000 });
    return value;
  },
  revoke: () => db.importFiles(["end-sessions"], { email: CHECK_PERSON.email, now: Date.now() }),
});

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

/** An account at Google. `claims` replaces or adds what the ID token says. */
export interface GoogleAccount { sub: string; email: string; email_verified?: boolean; hd?: string; claims?: Record<string, unknown> }

const newKey = async (kid: string) => {
  const pair = await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]) as CryptoKeyPair;
  const { n, e } = await crypto.subtle.exportKey("jwk", pair.publicKey);
  return { kid, privateKey: pair.privateKey, jwk: { kid, kty: "RSA", alg: "RS256", use: "sig", n, e } };
};
/** A key takes a second or more on a busy computer: the tests of a file share Google's. */
let googleKey: ReturnType<typeof newKey> | undefined;

/**
 * Google as the sign-in sees it: the token endpoint, which checks the code, the client and PKCE, and the published keys. Its
 * `fetch` answers those two addresses; another one is an error.
 */
export async function fakeGoogle(client = { id: "client.apps.googleusercontent.com", secret: "google-secret" }) {
  const encoder = new TextEncoder();
  const base64url = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const segment = (value: unknown) => base64url(encoder.encode(JSON.stringify(value)));
  const key = await (googleKey ??= newKey("google-1")), grants = new Map<string, { account: GoogleAccount; address: URL }>(), asked: string[] = [];
  /** What signs, and the header, for tests that forge a token. */
  const forge: { key: typeof key; header: Record<string, unknown>; status: number } = { key, header: {}, status: 200 };
  const network = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = String(input);
    asked.push(url);
    if (url === "https://www.googleapis.com/oauth2/v3/certs") return Response.json({ keys: [key.jwk] });
    if (url !== "https://oauth2.googleapis.com/token") throw new Error(`unexpected address ${url}`);
    if (forge.status !== 200) return Response.json({ error: "server" }, { status: forge.status });
    const given = Object.fromEntries(new URLSearchParams(init!.body as string)), grant = grants.get(given.code);
    grants.delete(given.code);
    const challenge = base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(given.code_verifier ?? ""))));
    if (!grant || given.client_id !== client.id || given.client_secret !== client.secret || given.grant_type !== "authorization_code"
      || given.redirect_uri !== grant.address.searchParams.get("redirect_uri") || challenge !== grant.address.searchParams.get("code_challenge")) {
      return Response.json({ error: "invalid_grant" }, { status: 400 });
    }
    const { claims, ...account } = grant.account, now = Math.floor(Date.now() / 1000);
    const signed = `${segment({ alg: "RS256", kid: forge.key.kid, typ: "JWT", ...forge.header })}.${segment({
      iss: "https://accounts.google.com", aud: client.id, azp: client.id, iat: now, exp: now + 3600, nonce: grant.address.searchParams.get("nonce"), ...account, ...claims,
    })}`;
    const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", forge.key.privateKey, encoder.encode(signed));
    return Response.json({ id_token: `${signed}.${base64url(new Uint8Array(signature))}`, access_token: "not used" });
  };
  let codes = 0;
  /** The person chooses `account` on the page at `address`; returns the code that Google sends back. */
  const choose = (address: string, account: GoogleAccount) => {
    const code = `4/code-${(codes += 1)}`;
    grants.set(code, { account: { email_verified: true, ...account }, address: new URL(address) });
    return code;
  };
  return { env: { GOOGLE_LOGIN_CLIENT_ID: client.id, GOOGLE_LOGIN_CLIENT_SECRET: client.secret, WEB_APP_ORIGIN: "https://app.example.org" }, fetch: network, choose, newKey, forge, asked };
}
