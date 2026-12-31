/**
 * Rights and usage only. Research images, goals and prompt bodies are never
 * written here (requirement L04).
 */

/** Minimal subset of the Cloudflare D1 binding used by this service. */
export interface D1Result { meta: { changes: number } }
export interface D1Statement {
  bind(...values: unknown[]): D1Statement;
  first<T = Record<string, unknown>>(): Promise<T | null>;
  run(): Promise<D1Result>;
  all<T = Record<string, unknown>>(): Promise<{ results: T[] }>;
}
export interface D1Database {
  prepare(query: string): D1Statement;
  /** Runs the statements in one transaction: all or none. */
  batch(statements: D1Statement[]): Promise<D1Result[]>;
}
export interface UsageRecord {
  model: string;
  promptVersion: string;
  inputTokens: number;
  cachedInputTokens: number;
  outputTokens: number;
  calls: number;
  /** Cache writes when the provider reports them; already part of inputTokens and priced there. */
  cacheWriteTokens?: number;
}

/** Owner notice keys: shares of the monthly budget, and one budget incident (`incident:<settlement id>`). */
export type NoticeThreshold = "50" | "80" | "100" | `incident:${string}`;

/** Length of a device's window for the hourly request limit. */
export const HOUR_MS = 3_600_000;

export interface Store {
  createInvitation(hash: string, expiresAt: number): Promise<void>;
  /** Marks the invitation used and registers the device; false when invalid, used or expired. */
  redeemInvitation(hash: string, deviceHash: string, now: number): Promise<boolean>;
  deviceActive(deviceHash: string): Promise<boolean>;
  /** Claim an opaque action UUID once; never stores request content or response. */
  claimRequest(deviceHash: string, requestId: string, now: number): Promise<boolean>;
  /**
   * Counts one request for the device in its hourly window (a fixed window from its first
   * request); null when admitted, otherwise the seconds until the window ends. A limit of 0
   * refuses every request.
   */
  countHourlyRequest(deviceHash: string, now: number, limit: number): Promise<number | null>;
  /**
   * Atomically reserves the worst-case cost; false when it would exceed the monthly budget.
   * A reservation that is never settled (a crashed request whose call may have been billed)
   * keeps counting at its worst case, so the budget is never exceeded by lost settlements.
   * `device` (the token hash) is recorded on the hold and copied to its settlement.
   */
  reserve(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, device?: string): Promise<boolean>;
  /**
   * Like reserve, but the hold must also fit the user's monthly proposal limit
   * (settled user cost plus the user's outstanding reservations). Settlement then
   * adds the accounted cost to that user's monthly usage.
   */
  reserveForUser(id: string, month: string, amountUsd: number, budgetUsd: number, now: number,
    email: string, userLimitUsd: number, device?: string): Promise<"ok" | "budget" | "user">;
  /**
   * Like reserve, for a device not bound to a user (a legacy invitation token): the hold must
   * also fit the device's monthly allowance (its settled cost this month plus its outstanding
   * reservations).
   */
  reserveForDevice(id: string, month: string, amountUsd: number, budgetUsd: number, now: number,
    device: string, deviceLimitUsd: number): Promise<"ok" | "budget" | "device">;
  /**
   * Like reserve, for a request of the Web service's API (`Env.HOSTED_API_TOKEN_SHA256`): the hold must
   * also fit the lab's monthly limit (its settled cost plus its outstanding reservations). Only the
   * lab's number is recorded: the relay does not know which person asked.
   */
  reserveForLab(id: string, month: string, amountUsd: number, budgetUsd: number, now: number,
    lab: string, labLimitUsd: number): Promise<"ok" | "budget" | "lab">;
  /** Worst-case cost still held by reservations that were never settled. */
  unsettled(month: string): Promise<number>;
  /** Global hold persists across months until operator reconciliation. */
  budgetBlocked(): Promise<boolean>;
  /** The oldest unresolved budget incident (its settlement and that settlement's month); null when none is open. */
  oldestOpenIncident(): Promise<{ id: string; month: string } | null>;
  /**
   * Releases the reservation and records the conservative accounted cost, settled at `now`. `forLab`: the
   * hold is one of reserveForLab, whose lab is copied and charged.
   */
  settle(id: string, month: string, spentUsd: number, usage?: UsageRecord, ceilingExceeded?: boolean, now?: number, forLab?: boolean): Promise<void>;
  /** Settled cost and outstanding holds of the month. */
  monthUsage(month: string): Promise<{ spent: number; held: number }>;
  /**
   * Claims the month's notice for one threshold: true for the first claim, and again for a
   * notice whose mail was never sent once its claim is older than `staleMs` (a failed send keeps
   * its claim, so retries are spaced by `staleMs`). Concurrent callers cannot both receive true.
   */
  claimNotice(month: string, threshold: NoticeThreshold, now: number, staleMs: number): Promise<boolean>;
  noticeSent(month: string, threshold: NoticeThreshold, now: number): Promise<void>;
}


const HOURLY_KEY = "proposal-hour:";
const retryAfter = (windowStart: number, now: number) => Math.max(1, Math.ceil((windowStart + HOUR_MS - now) / 1000));
/** No open budget incident, and the month's settled cost, its holds and this hold fit the budget. Binds month, month, amount, budget. */
const GLOBAL_FITS = "NOT EXISTS (SELECT 1 FROM budget_incidents WHERE resolved_at IS NULL) AND "
  + "COALESCE((SELECT spent_usd FROM usage_months WHERE month = ?), 0) + "
  + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE month = ?), 0) + ? <= ?";

export class D1Store implements Store {
  constructor(private readonly db: D1Database) {}

  async createInvitation(hash: string, expiresAt: number) {
    await this.db.prepare("INSERT INTO invitations (hash, expires_at) VALUES (?, ?)").bind(hash, expiresAt).run();
  }

  async redeemInvitation(hash: string, deviceHash: string, now: number) {
    const used = await this.db.prepare(
      "UPDATE invitations SET redeemed_at = ? WHERE hash = ? AND redeemed_at IS NULL AND expires_at > ?",
    ).bind(now, hash, now).run();
    if (used.meta.changes !== 1) return false;
    await this.db.prepare("INSERT INTO devices (hash, created_at) VALUES (?, ?)").bind(deviceHash, now).run();
    return true;
  }

  async deviceActive(deviceHash: string) {
    return (await this.db.prepare("SELECT 1 AS ok FROM devices WHERE hash = ? AND revoked_at IS NULL").bind(deviceHash).first()) !== null;
  }

  async claimRequest(deviceHash: string, requestId: string, now: number) {
    const result = await this.db.prepare("INSERT OR IGNORE INTO proposal_requests (device, request_id, created_at) VALUES (?, ?, ?)")
      .bind(deviceHash, requestId, now).run();
    return result.meta.changes === 1;
  }

  async countHourlyRequest(deviceHash: string, now: number, limit: number) {
    // The rate_limits table of the cloud access, under its own key prefix. One statement, so
    // concurrent requests are counted one after another.
    const row = await this.db.prepare(
      "INSERT INTO rate_limits (key, window_start, count) VALUES (?, ?, 1) ON CONFLICT (key) DO UPDATE SET "
      + "count = CASE WHEN window_start > ? THEN count + 1 ELSE 1 END, "
      + "window_start = CASE WHEN window_start > ? THEN window_start ELSE excluded.window_start END "
      + "RETURNING count, window_start",
    ).bind(`${HOURLY_KEY}${deviceHash}`, now, now - HOUR_MS, now - HOUR_MS).first<{ count: number; window_start: number }>();
    const { count, window_start } = row ?? { count: Number.MAX_SAFE_INTEGER, window_start: now };
    return count <= limit ? null : retryAfter(window_start, now);
  }

  async reserve(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, device?: string) {
    // One statement: SQLite serializes writes, so concurrent requests cannot both pass the check.
    const result = await this.db.prepare(
      "INSERT INTO reservations (id, month, amount_usd, created_at, device) SELECT ?, ?, ?, ?, ? WHERE " + GLOBAL_FITS,
    ).bind(id, month, amountUsd, now, device ?? null, month, month, amountUsd, budgetUsd).run();
    return result.meta.changes === 1;
  }

  async reserveForUser(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, email: string, userLimitUsd: number, device?: string) {
    const userHeld = "COALESCE((SELECT proposal_usd FROM user_usage WHERE email = ? AND month = ?), 0) + "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE user_email = ? AND month = ?), 0) + ? <= ?";
    const result = await this.db.prepare(
      "INSERT INTO reservations (id, month, amount_usd, created_at, user_email, device) SELECT ?, ?, ?, ?, ?, ? WHERE "
      + GLOBAL_FITS + " AND " + userHeld,
    ).bind(id, month, amountUsd, now, email, device ?? null, month, month, amountUsd, budgetUsd, email, month, email, month, amountUsd, userLimitUsd).run();
    if (result.meta.changes === 1) return "ok" as const;
    // Only selects the error code; admission itself was decided atomically above.
    const fits = await this.db.prepare(`SELECT 1 AS ok WHERE ${userHeld}`)
      .bind(email, month, email, month, amountUsd, userLimitUsd).first();
    return fits ? "budget" as const : "user" as const;
  }

  async reserveForDevice(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, device: string, deviceLimitUsd: number) {
    // The device's settled cost comes from its settlements; settle_reservation is unchanged.
    const deviceHeld = "COALESCE((SELECT SUM(spent_usd) FROM settlements WHERE device = ? AND month = ?), 0) + "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE device = ? AND month = ?), 0) + ? <= ?";
    const result = await this.db.prepare(
      "INSERT INTO reservations (id, month, amount_usd, created_at, device) SELECT ?, ?, ?, ?, ? WHERE "
      + GLOBAL_FITS + " AND " + deviceHeld,
    ).bind(id, month, amountUsd, now, device, month, month, amountUsd, budgetUsd, device, month, device, month, amountUsd, deviceLimitUsd).run();
    if (result.meta.changes === 1) return "ok" as const;
    const fits = await this.db.prepare(`SELECT 1 AS ok WHERE ${deviceHeld}`)
      .bind(device, month, device, month, amountUsd, deviceLimitUsd).first();
    return fits ? "budget" as const : "device" as const;
  }

  async reserveForLab(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, lab: string, labLimitUsd: number) {
    const labHeld = "COALESCE((SELECT proposal_usd FROM lab_ai_usage WHERE lab_id = ? AND month = ?), 0) + "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE lab_id = ? AND month = ?), 0) + ? <= ?";
    const result = await this.db.prepare(
      "INSERT INTO reservations (id, month, amount_usd, created_at, lab_id) SELECT ?, ?, ?, ?, ? WHERE "
      + GLOBAL_FITS + " AND " + labHeld,
    ).bind(id, month, amountUsd, now, lab, month, month, amountUsd, budgetUsd, lab, month, lab, month, amountUsd, labLimitUsd).run();
    if (result.meta.changes === 1) return "ok" as const;
    const fits = await this.db.prepare(`SELECT 1 AS ok WHERE ${labHeld}`)
      .bind(lab, month, lab, month, amountUsd, labLimitUsd).first();
    return fits ? "budget" as const : "lab" as const;
  }

  async unsettled(month: string) {
    const row = await this.db.prepare("SELECT COALESCE(SUM(amount_usd), 0) AS held FROM reservations WHERE month = ?")
      .bind(month).first<{ held: number }>();
    return row?.held ?? 0;
  }

  async budgetBlocked() {
    return (await this.db.prepare("SELECT 1 FROM budget_incidents WHERE resolved_at IS NULL LIMIT 1").first()) !== null;
  }

  async oldestOpenIncident() {
    // Incidents are only inserted (by the settlement trigger), so rowid is their order.
    return await this.db.prepare(
      "SELECT i.settlement_id AS id, s.month AS month FROM budget_incidents i JOIN settlements s ON s.id = i.settlement_id "
      + "WHERE i.resolved_at IS NULL ORDER BY i.rowid LIMIT 1",
    ).first<{ id: string; month: string }>();
  }

  async settle(id: string, month: string, spentUsd: number, usage?: UsageRecord, ceilingExceeded = false, now = Date.now(), forLab = false) {
    // One insertion + migration trigger atomically adds usage and removes the hold.
    // Repeated settlement or a failure after a successful commit cannot double count.
    // The device and the request time are copied from the hold, like the user. The lab is named only for a lab's
    // hold: every other settlement is the same statement as before migration 0006, which added that column.
    const lab = forLab ? ", lab_id" : "";
    await this.db.prepare(
      "INSERT OR IGNORE INTO settlements (id, month, spent_usd, model, prompt_version, input_tokens, cached_input_tokens, output_tokens, calls, "
      + `ceiling_exceeded, user_email, device, requested_at, created_at, cache_write_tokens${lab}) `
      + `SELECT id, month, ?, ?, ?, ?, ?, ?, ?, ?, user_email, device, created_at, ?, ?${lab} FROM reservations WHERE id = ? AND month = ?`,
    ).bind(spentUsd, usage?.model ?? null, usage?.promptVersion ?? null, usage?.inputTokens ?? null,
      usage?.cachedInputTokens ?? null, usage?.outputTokens ?? null, usage?.calls ?? null, Number(ceilingExceeded),
      now, usage?.cacheWriteTokens ?? null, id, month).run();
  }

  async monthUsage(month: string) {
    const row = await this.db.prepare(
      "SELECT COALESCE((SELECT spent_usd FROM usage_months WHERE month = ?), 0) AS spent, "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE month = ?), 0) AS held",
    ).bind(month, month).first<{ spent: number; held: number }>();
    return row ?? { spent: 0, held: 0 };
  }

  async claimNotice(month: string, threshold: NoticeThreshold, now: number, staleMs: number) {
    const first = await this.db.prepare("INSERT OR IGNORE INTO budget_notices (month, threshold, attempted_at) VALUES (?, ?, ?)")
      .bind(month, threshold, now).run();
    if (first.meta.changes === 1) return true;
    const retry = await this.db.prepare(
      "UPDATE budget_notices SET attempted_at = ? WHERE month = ? AND threshold = ? AND sent_at IS NULL AND attempted_at <= ?",
    ).bind(now, month, threshold, now - staleMs).run();
    return retry.meta.changes === 1;
  }

  async noticeSent(month: string, threshold: NoticeThreshold, now: number) {
    await this.db.prepare("UPDATE budget_notices SET sent_at = ? WHERE month = ? AND threshold = ?").bind(now, month, threshold).run();
  }
}

/** In-memory store with the same semantics, for tests and local development. */
export class MemoryStore implements Store {
  invitations = new Map<string, { expiresAt: number; redeemed: boolean }>();
  devices = new Map<string, { revoked: boolean }>();
  /** Hourly windows per device. */
  hourly = new Map<string, { windowStart: number; count: number }>();
  spent = new Map<string, number>();
  reservations = new Map<string, { month: string; amount: number; createdAt: number; user?: string; device?: string; lab?: string }>();
  userSpent = new Map<string, number>();
  /** Settled cost per device and month. */
  deviceSpent = new Map<string, number>();
  /** Settled cost per lab and month. */
  labSpent = new Map<string, number>();
  claimedRequests = new Set<string>();
  usage = new Map<string, UsageRecord>();
  settlements = new Map<string, { month: string; spent: number; device?: string; requestedAt: number; createdAt: number }>();
  notices = new Map<string, { attemptedAt: number; sentAt: number | null }>();
  blocked = false;
  /** Open budget incidents in the order they were recorded (settlement id and month). */
  incidents: { id: string; month: string }[] = [];

  async createInvitation(hash: string, expiresAt: number) { this.invitations.set(hash, { expiresAt, redeemed: false }); }

  async redeemInvitation(hash: string, deviceHash: string, now: number) {
    const invitation = this.invitations.get(hash);
    if (!invitation || invitation.redeemed || invitation.expiresAt <= now) return false;
    invitation.redeemed = true;
    this.devices.set(deviceHash, { revoked: false });
    return true;
  }

  async deviceActive(deviceHash: string) { return this.devices.get(deviceHash)?.revoked === false; }

  async claimRequest(deviceHash: string, requestId: string, _now: number) {
    const key = `${deviceHash}:${requestId}`;
    if (this.claimedRequests.has(key)) return false;
    this.claimedRequests.add(key);
    return true;
  }

  async countHourlyRequest(deviceHash: string, now: number, limit: number) {
    const current = this.hourly.get(deviceHash);
    const window = current && current.windowStart > now - HOUR_MS ? current : { windowStart: now, count: 0 };
    window.count += 1;
    this.hourly.set(deviceHash, window);
    return window.count <= limit ? null : retryAfter(window.windowStart, now);
  }

  async reserve(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, device?: string) {
    const held = [...this.reservations.values()].filter((item) => item.month === month).reduce((sum, item) => sum + item.amount, 0);
    if (this.blocked || this.reservations.has(id) || (this.spent.get(month) ?? 0) + held + amountUsd > budgetUsd) return false;
    this.reservations.set(id, { month, amount: amountUsd, createdAt: now, ...(device === undefined ? {} : { device }) });
    return true;
  }

  async reserveForUser(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, email: string, userLimitUsd: number, device?: string) {
    const userHeld = [...this.reservations.values()].filter((item) => item.month === month && item.user === email)
      .reduce((sum, item) => sum + item.amount, 0);
    if ((this.userSpent.get(`${email}:${month}`) ?? 0) + userHeld + amountUsd > userLimitUsd) return "user" as const;
    if (!(await this.reserve(id, month, amountUsd, budgetUsd, now, device))) return "budget" as const;
    this.reservations.get(id)!.user = email;
    return "ok" as const;
  }

  async reserveForDevice(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, device: string, deviceLimitUsd: number) {
    const deviceHeld = [...this.reservations.values()].filter((item) => item.month === month && item.device === device)
      .reduce((sum, item) => sum + item.amount, 0);
    if ((this.deviceSpent.get(`${device}:${month}`) ?? 0) + deviceHeld + amountUsd > deviceLimitUsd) return "device" as const;
    return await this.reserve(id, month, amountUsd, budgetUsd, now, device) ? "ok" as const : "budget" as const;
  }

  async reserveForLab(id: string, month: string, amountUsd: number, budgetUsd: number, now: number, lab: string, labLimitUsd: number) {
    const labHeld = [...this.reservations.values()].filter((item) => item.month === month && item.lab === lab)
      .reduce((sum, item) => sum + item.amount, 0);
    if ((this.labSpent.get(`${lab}:${month}`) ?? 0) + labHeld + amountUsd > labLimitUsd) return "lab" as const;
    if (!(await this.reserve(id, month, amountUsd, budgetUsd, now))) return "budget" as const;
    this.reservations.get(id)!.lab = lab;
    return "ok" as const;
  }

  async unsettled(month: string) {
    return [...this.reservations.values()].filter((item) => item.month === month).reduce((sum, item) => sum + item.amount, 0);
  }

  async budgetBlocked() { return this.blocked || this.incidents.length > 0; }

  async oldestOpenIncident() { return this.incidents[0] ?? null; }

  async settle(id: string, month: string, spentUsd: number, usage?: UsageRecord, ceilingExceeded = false, now = Date.now()) {
    const reservation = this.reservations.get(id);
    if (reservation?.month !== month) return;
    if (ceilingExceeded || spentUsd > reservation.amount) this.incidents.push({ id, month });
    if (usage) this.usage.set(id, usage);
    this.spent.set(month, (this.spent.get(month) ?? 0) + spentUsd);
    if (reservation.user) this.userSpent.set(`${reservation.user}:${month}`, (this.userSpent.get(`${reservation.user}:${month}`) ?? 0) + spentUsd);
    if (reservation.device) this.deviceSpent.set(`${reservation.device}:${month}`, (this.deviceSpent.get(`${reservation.device}:${month}`) ?? 0) + spentUsd);
    if (reservation.lab) this.labSpent.set(`${reservation.lab}:${month}`, (this.labSpent.get(`${reservation.lab}:${month}`) ?? 0) + spentUsd);
    this.settlements.set(id, { month, spent: spentUsd, device: reservation.device, requestedAt: reservation.createdAt, createdAt: now });
    this.reservations.delete(id);
  }

  async monthUsage(month: string) {
    return { spent: this.spent.get(month) ?? 0, held: await this.unsettled(month) };
  }

  async claimNotice(month: string, threshold: NoticeThreshold, now: number, staleMs: number) {
    const key = `${month}:${threshold}`, notice = this.notices.get(key);
    if (notice && (notice.sentAt !== null || notice.attemptedAt > now - staleMs)) return false;
    this.notices.set(key, { attemptedAt: now, sentAt: null });
    return true;
  }

  async noticeSent(month: string, threshold: NoticeThreshold, now: number) {
    const notice = this.notices.get(`${month}:${threshold}`);
    if (notice) notice.sentAt = now;
  }
}
