/**
 * Accounts for cloud access and the Web service. Only e-mail addresses, hashes of codes,
 * tokens and sessions, lab names and roles, request/approval timestamps and usage counters
 * are written here.
 */
import type { D1Database } from "./store";

export type UserState = "pending" | "allowed" | "revoked";
export type CodePurpose = "device" | "admin" | "web";
/** Web codes have their own table of the same shape: the CHECK of login_codes allows no third purpose. */
const codeTable = (purpose: CodePurpose) => purpose === "web" ? "web_login_codes" : "login_codes";

export interface UserRecord {
  email: string;
  state: UserState;
  gpu_seconds_month: number | null;
  proposal_usd_month: number | null;
  created_at: number;
  requested_at: number | null;
  notified_at: number | null;
  approved_at: number | null;
  revoked_at: number | null;
  web_requested_at: number | null;
  web_requested_lab: string | null;
}

export interface CodeRecord { code_hash: string; sent_at: number; expires_at: number; attempts: number }

export interface DeviceRecord {
  email: string;
  state: UserState;
  gpu_seconds_month: number | null;
  proposal_usd_month: number | null;
  last_used_at: number;
  expires_at: number;
  revoked_at: number | null;
}

export type LabRole = "owner" | "admin" | "member";

export interface LabRecord { id: string; name: string; state: "active" | "closed" }

/** A lab as the owner's admin page lists it. */
export interface LabListing extends LabRecord {
  created_at: number;
  /** The lab's own monthly limit; null means that the default applies. */
  limit_usd: number | null;
  /** The month's settled cost plus outstanding holds, as for a user. */
  usage_usd: number;
  requests: number;
  members: { email: string; role: LabRole; joined_at: number }[];
}

/** Someone who may use the Web service, with their current lab. */
export interface LabMember { user_id: string; email: string; role: LabRole; lab_id: string; lab_name: string }

export interface WebSessionRecord extends LabMember { last_used_at: number }

export interface Usage { gpu_seconds: number; proposal_usd: number }

export interface UserListing extends UserRecord { gpu_seconds: number; proposal_usd: number }

export interface ProposalLedger {
  spent_usd: number;
  held_usd: number;
  /** Settled requests; each made one or two model calls. */
  settled_requests: number;
  settled_calls: number;
  /** model is null for settlements whose usage was unknown (settled at the worst case). */
  models: { model: string | null; requests: number; calls: number; spent_usd: number }[];
  legacy_devices: { device: string; created_at: number; spent_usd: number; held_usd: number; requests: number }[];
}

/** Binds the address. */
const USER_ID = "(SELECT id FROM users WHERE email = ?)";
/** An open request for the PC edition, on a row of `users`. */
const PC_REQUEST = "state = 'pending' AND requested_at IS NOT NULL";
const inNoLab = (user: string) => `NOT EXISTS (SELECT 1 FROM lab_members m WHERE m.user_id = ${user} AND m.removed_at IS NULL)`;
const MEMBER_COLUMNS = "u.id AS user_id, u.email, m.role, l.id AS lab_id, l.name AS lab_name";
/** Who among `users u` may use the Web service: a current member of an active lab who is not revoked. */
const MAY_USE_WEB = "JOIN lab_members m ON m.user_id = u.id AND m.removed_at IS NULL "
  + "JOIN labs l ON l.id = m.lab_id AND l.state = 'active' WHERE u.state <> 'revoked'";

export class D1AuthStore {
  constructor(private readonly db: D1Database) {}

  user(email: string) {
    return this.db.prepare("SELECT * FROM users WHERE email = ?").bind(email).first<UserRecord>();
  }

  /** Records a request once; keeps the first request time and any existing state. */
  async requestAccess(email: string, now: number) {
    await this.db.prepare(
      "INSERT INTO users (email, state, created_at, requested_at) VALUES (?, 'pending', ?, ?) "
      + "ON CONFLICT (email) DO UPDATE SET requested_at = COALESCE(requested_at, excluded.requested_at)",
    ).bind(email, now, now).run();
    return (await this.user(email))!;
  }

  async markNotified(email: string, now: number) {
    await this.db.prepare("UPDATE users SET notified_at = ? WHERE email = ?").bind(now, email).run();
  }

  /**
   * Declines one open request, for the PC edition or for the Web service. Anyone can type any address, so nothing else of the
   * person is touched: with access to the other edition, a lab or the other request open, only this request goes. Someone
   * with nothing else is refused for good, until `restore`. Returns the person's state; null when there is no such request.
   */
  async decline(email: string, request: "pc" | "web", now: number) {
    const [open, more, clear] = request === "web"
      ? [`web_requested_lab IS NOT NULL AND state <> 'revoked' AND ${inNoLab("users.id")}`, "(state = 'allowed' OR requested_at IS NOT NULL)",
        "web_requested_at = NULL, web_requested_lab = NULL, web_notified_at = NULL"]
      : [PC_REQUEST, `(web_requested_lab IS NOT NULL OR NOT ${inNoLab("users.id")})`, "requested_at = NULL, notified_at = NULL"];
    const row = await this.db.prepare(`UPDATE users SET ${clear} WHERE email = ? AND ${open} AND ${more} RETURNING state`).bind(email).first<{ state: UserState }>()
      ?? await this.db.prepare(`UPDATE users SET state = 'revoked', revoked_at = ? WHERE email = ? AND ${open} AND NOT ${more} RETURNING state`)
        .bind(now, email).first<{ state: UserState }>();
    return row?.state ?? null;
  }

  /** Undoes a revocation: the person's access, or the request that was declined, is back. Returns their state; null when nothing was revoked. */
  async restore(email: string) {
    const row = await this.db.prepare(
      "UPDATE users SET state = CASE WHEN approved_at IS NULL THEN 'pending' ELSE 'allowed' END, revoked_at = NULL "
      + "WHERE email = ? AND state = 'revoked' RETURNING state",
    ).bind(email).first<{ state: UserState }>();
    return row?.state ?? null;
  }

  /** Pre-registers or approves. Returns the previous state (null when new). */
  async allow(email: string, now: number): Promise<UserState | null> {
    const previous = await this.user(email);
    await this.db.prepare(
      "INSERT INTO users (email, state, created_at, approved_at) VALUES (?, 'allowed', ?, ?) "
      + "ON CONFLICT (email) DO UPDATE SET state = 'allowed', approved_at = excluded.approved_at, revoked_at = NULL",
    ).bind(email, now, now).run();
    return previous?.state ?? null;
  }

  /** Approves an open request for the PC edition; false when there is none (any more). */
  async allowRequest(email: string, now: number) {
    const result = await this.db.prepare(`UPDATE users SET state = 'allowed', approved_at = ? WHERE email = ? AND ${PC_REQUEST}`).bind(now, email).run();
    return result.meta.changes === 1;
  }

  /**
   * Revokes the user, then every device and browser session of the user. The user state
   * alone already blocks all of them, so a failure between the statements cannot leave
   * access; ending each one keeps them from working again when the user is re-allowed.
   */
  async revoke(email: string, now: number) {
    await this.db.prepare(
      "INSERT INTO users (email, state, created_at, revoked_at) VALUES (?, 'revoked', ?, ?) "
      + "ON CONFLICT (email) DO UPDATE SET state = 'revoked', revoked_at = excluded.revoked_at",
    ).bind(email, now, now).run();
    await this.db.prepare("UPDATE user_devices SET revoked_at = ? WHERE email = ? AND revoked_at IS NULL").bind(now, email).run();
    await this.db.prepare("UPDATE web_sessions SET revoked_at = ? WHERE user_id = (SELECT id FROM users WHERE email = ?) AND revoked_at IS NULL")
      .bind(now, email).run();
  }

  async setLimits(email: string, gpuSeconds: number | null, proposalUsd: number | null) {
    const result = await this.db.prepare("UPDATE users SET gpu_seconds_month = ?, proposal_usd_month = ? WHERE email = ?")
      .bind(gpuSeconds, proposalUsd, email).run();
    return result.meta.changes === 1;
  }

  async listUsers(month: string) {
    const rows = await this.db.prepare(
      "SELECT u.*, COALESCE(g.gpu_seconds, 0) AS gpu_seconds, COALESCE(g.proposal_usd, 0) + "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations r WHERE r.user_email = u.email AND r.month = ?), 0) AS proposal_usd "
      + "FROM users u LEFT JOIN user_usage g ON g.email = u.email AND g.month = ? "
      // Whoever waits for an approval first; a pending row without a request belongs to the Web app only and comes last.
      + "ORDER BY CASE WHEN u.state = 'pending' AND u.requested_at IS NULL THEN 3 WHEN u.state = 'pending' THEN 0 WHEN u.state = 'allowed' THEN 1 ELSE 2 END, u.email",
    ).bind(month, month).all<UserListing>();
    return rows.results;
  }

  async putCode(email: string, purpose: CodePurpose, hash: string, now: number, expiresAt: number) {
    await this.db.prepare(
      `INSERT INTO ${codeTable(purpose)} (email, purpose, code_hash, sent_at, expires_at, attempts) VALUES (?, ?, ?, ?, ?, 0) `
      + "ON CONFLICT (email, purpose) DO UPDATE SET code_hash = excluded.code_hash, sent_at = excluded.sent_at, "
      + "expires_at = excluded.expires_at, attempts = 0",
    ).bind(email, purpose, hash, now, expiresAt).run();
  }

  code(email: string, purpose: CodePurpose) {
    return this.db.prepare(`SELECT code_hash, sent_at, expires_at, attempts FROM ${codeTable(purpose)} WHERE email = ? AND purpose = ?`)
      .bind(email, purpose).first<CodeRecord>();
  }

  /**
   * Claims one attempt on this very code atomically, before a candidate is compared; returns
   * the new count, or null when every attempt is claimed or the code is no longer the one read.
   */
  async claimAttempt(email: string, purpose: CodePurpose, hash: string, max: number) {
    const row = await this.db.prepare(
      `UPDATE ${codeTable(purpose)} SET attempts = attempts + 1 WHERE email = ? AND purpose = ? AND code_hash = ? AND attempts < ? RETURNING attempts`,
    ).bind(email, purpose, hash, max).first<{ attempts: number }>();
    return row?.attempts ?? null;
  }

  /** Consumes a matching, unexpired code exactly once; the caller holds a claimed attempt. */
  async consumeCode(email: string, purpose: CodePurpose, hash: string, now: number) {
    const result = await this.db.prepare(
      `DELETE FROM ${codeTable(purpose)} WHERE email = ? AND purpose = ? AND code_hash = ? AND expires_at > ?`,
    ).bind(email, purpose, hash, now).run();
    return result.meta.changes === 1;
  }

  async deleteCode(email: string, purpose: CodePurpose) {
    await this.db.prepare(`DELETE FROM ${codeTable(purpose)} WHERE email = ? AND purpose = ?`).bind(email, purpose).run();
  }

  async addDevice(hash: string, email: string, now: number, expiresAt: number) {
    await this.db.prepare("INSERT INTO user_devices (hash, email, created_at, last_used_at, expires_at) VALUES (?, ?, ?, ?, ?)")
      .bind(hash, email, now, now, expiresAt).run();
  }

  device(hash: string) {
    return this.db.prepare(
      "SELECT d.email, u.state, u.gpu_seconds_month, u.proposal_usd_month, d.last_used_at, d.expires_at, d.revoked_at "
      + "FROM user_devices d JOIN users u ON u.email = d.email WHERE d.hash = ?",
    ).bind(hash).first<DeviceRecord>();
  }

  async touchDevice(hash: string, now: number, expiresAt: number) {
    await this.db.prepare("UPDATE user_devices SET last_used_at = ?, expires_at = ? WHERE hash = ? AND revoked_at IS NULL")
      .bind(now, expiresAt, hash).run();
  }

  async removeDevice(hash: string) {
    await this.db.prepare("DELETE FROM user_devices WHERE hash = ?").bind(hash).run();
  }

  /** Records that the person asked for the Web service, and for which lab; returns the recorded name. The first request stays: anyone can type an address. */
  async requestWeb(email: string, lab: string, now: number) {
    await this.db.prepare(
      "INSERT INTO users (email, state, created_at, web_requested_at, web_requested_lab) VALUES (?1, 'pending', ?2, ?2, ?3) "
      // A request without a name is one that a version before 0007 recorded: complete it, and tell the owner of it.
      + "ON CONFLICT (email) DO UPDATE SET web_requested_at = ?2, web_requested_lab = ?3, web_notified_at = NULL WHERE web_requested_lab IS NULL",
    ).bind(email, now, lab).run();
    return (await this.user(email))!.web_requested_lab!;
  }

  /** True for the one request that is to tell the owner, also when two arrive together: the first, and one after `before`. */
  async claimWebNotice(email: string, now: number, before: number) {
    return await this.db.prepare(
      "UPDATE users SET web_notified_at = ? WHERE email = ? AND (web_notified_at IS NULL OR web_notified_at <= ?) RETURNING web_notified_at",
    ).bind(now, email, before).first() !== null;
  }

  /** The claimed notice did not go out. */
  async releaseWebNotice(email: string) {
    await this.db.prepare("UPDATE users SET web_notified_at = NULL WHERE email = ?").bind(email).run();
  }

  /** The person and their current lab; null for anyone who may not use the Web service. */
  labMember(email: string) {
    return this.db.prepare(`SELECT ${MEMBER_COLUMNS} FROM users u ${MAY_USE_WEB} AND u.email = ?`).bind(email).first<LabMember>();
  }

  /** The person who signs in with this Google account, and their lab; null for anyone who may not use the Web service. */
  identityMember(subject: string) {
    return this.db.prepare(`SELECT ${MEMBER_COLUMNS} FROM user_identities i JOIN users u ON u.id = i.user_id ${MAY_USE_WEB} AND i.provider = 'google' AND i.subject = ?`)
      .bind(subject).first<LabMember>();
  }

  /** Ties a new Google account to the person with this address who may use the Web service and has none yet; nothing for anyone else. */
  async linkIdentity(subject: string, email: string, now: number) {
    await this.db.prepare(
      `INSERT INTO user_identities (provider, subject, user_id, created_at) SELECT 'google', ?, u.id, ? FROM users u ${MAY_USE_WEB} AND u.email = ? `
      + "ON CONFLICT DO NOTHING",
    ).bind(subject, now, email).run();
  }

  async addWebSession(hash: string, userId: string, now: number, expiresAt: number) {
    await this.db.prepare("INSERT INTO web_sessions (hash, user_id, created_at, last_used_at, expires_at) VALUES (?, ?, ?, ?, ?)")
      .bind(hash, userId, now, now, expiresAt).run();
  }

  /** A live session with the person and lab as they are now; null when either no longer gives access. */
  webSession(hash: string, now: number) {
    return this.db.prepare(
      `SELECT s.last_used_at, ${MEMBER_COLUMNS} FROM web_sessions s JOIN users u ON u.id = s.user_id ${MAY_USE_WEB} `
      + "AND s.hash = ? AND s.revoked_at IS NULL AND s.expires_at > ?",
    ).bind(hash, now).first<WebSessionRecord>();
  }

  async touchWebSession(hash: string, now: number, expiresAt: number) {
    await this.db.prepare("UPDATE web_sessions SET last_used_at = ?, expires_at = ? WHERE hash = ? AND revoked_at IS NULL")
      .bind(now, expiresAt, hash).run();
  }

  async removeWebSession(hash: string) {
    await this.db.prepare("DELETE FROM web_sessions WHERE hash = ?").bind(hash).run();
  }

  /** Whether the person is in a lab, be it a closed one. */
  async inLab(email: string) {
    return await this.db.prepare(`SELECT 1 FROM lab_members WHERE user_id = ${USER_ID} AND removed_at IS NULL`).bind(email).first() !== null;
  }

  /** The lab's own monthly limit (null: the default) while it is in use; null when there is no such lab, or it is closed. */
  labInUse(id: string) {
    return this.db.prepare("SELECT proposal_usd_month FROM labs WHERE id = ? AND state = 'active'").bind(id).first<{ proposal_usd_month: number | null }>();
  }

  lab(id: string) {
    return this.db.prepare("SELECT id, name, state FROM labs WHERE id = ?").bind(id).first<LabRecord>();
  }

  /** Every lab, active ones first, with the month's AI use and its current members, owners first. */
  async listLabs(month: string): Promise<LabListing[]> {
    const labs = await this.db.prepare(
      "SELECT l.id, l.name, l.state, l.created_at, l.proposal_usd_month AS limit_usd, COALESCE(g.requests, 0) AS requests, "
      + "COALESCE(g.proposal_usd, 0) + COALESCE((SELECT SUM(amount_usd) FROM reservations r WHERE r.lab_id = l.id AND r.month = ?), 0) AS usage_usd "
      + "FROM labs l LEFT JOIN lab_ai_usage g ON g.lab_id = l.id AND g.month = ? ORDER BY l.state, l.name, l.created_at",
    ).bind(month, month).all<Omit<LabListing, "members">>();
    const members = await this.db.prepare(
      "SELECT m.lab_id, u.email, m.role, m.joined_at FROM lab_members m JOIN users u ON u.id = m.user_id WHERE m.removed_at IS NULL "
      + "ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, u.email",
    ).all<LabListing["members"][number] & { lab_id: string }>();
    return labs.results.map((lab) => ({
      ...lab, members: members.results.filter((item) => item.lab_id === lab.id).map(({ email, role, joined_at }) => ({ email, role, joined_at })),
    }));
  }

  /** Who asked for the Web service and is in no lab, the earliest request first. A revoked person has had their answer. */
  async listWaiting() {
    const rows = await this.db.prepare(
      "SELECT u.email, u.web_requested_at AS requested_at, u.web_requested_lab AS lab FROM users u "
      + `WHERE u.web_requested_lab IS NOT NULL AND u.state <> 'revoked' AND ${inNoLab("u.id")} ORDER BY u.web_requested_at, u.email`,
    ).all<{ email: string; requested_at: number; lab: string }>();
    return rows.results;
  }

  /**
   * Puts the person in a lab, in a new one when its name is given; someone who left this lab gets the same row back. The
   * first person in a lab is its representative (owner), everyone after that a member. The user's row (when there is none),
   * the new lab and the membership are written together or not at all. False when the person is in a lab already: the unique
   * indexes of lab_members decide that, also between requests that arrive together.
   */
  async joinLab(lab: string, email: string, now: number, newLabName?: string) {
    const statements = [
      this.db.prepare("INSERT INTO users (email, state, created_at) VALUES (?, 'pending', ?) ON CONFLICT (email) DO NOTHING").bind(email, now),
      ...(newLabName === undefined ? [] : [this.db.prepare("INSERT INTO labs (id, name, created_at) VALUES (?, ?, ?)").bind(lab, newLabName, now)]),
      // leaveLab has ended them, except one from a sign-in that was under way at that moment.
      this.endSessions(email),
      this.db.prepare(
        `INSERT INTO lab_members (lab_id, user_id, role, joined_at) VALUES (?, ${USER_ID}, `
        + "CASE WHEN EXISTS (SELECT 1 FROM lab_members WHERE lab_id = ? AND removed_at IS NULL) THEN 'member' ELSE 'owner' END, ?) "
        + "ON CONFLICT (lab_id, user_id) DO UPDATE SET role = excluded.role, joined_at = excluded.joined_at, removed_at = NULL WHERE removed_at IS NOT NULL",
      ).bind(lab, email, lab, now),
    ];
    try {
      return (await this.db.batch(statements)).at(-1)!.meta.changes === 1;
    } catch (error) {
      // Only selects the answer; the batch has failed and left nothing.
      if (await this.inLab(email)) return false;
      throw error;
    }
  }

  /**
   * Takes the person out of the lab. In the same transaction their browser sessions end and their request for the Web service
   * is closed: coming back takes a new sign-in, and asking again is a new request, of which the owner is told. Nobody is taken
   * out of an active lab when that leaves it no owner whose access is not revoked. A closed one lets its last owner go, who
   * could join no other lab otherwise.
   */
  async leaveLab(lab: string, email: string, now: number): Promise<"ok" | "last_owner" | "member_not_found"> {
    const [left] = await this.db.batch([
      this.db.prepare(
        `UPDATE lab_members SET removed_at = ? WHERE lab_id = ? AND user_id = ${USER_ID} AND removed_at IS NULL AND (role <> 'owner' `
        + "OR EXISTS (SELECT 1 FROM labs l WHERE l.id = lab_members.lab_id AND l.state = 'closed') "
        + "OR EXISTS (SELECT 1 FROM lab_members o JOIN users u ON u.id = o.user_id WHERE o.lab_id = lab_members.lab_id "
        + "AND o.user_id <> lab_members.user_id AND o.role = 'owner' AND o.removed_at IS NULL AND u.state <> 'revoked'))",
      ).bind(now, lab, email),
      this.endSessions(email),
      this.unlinkIdentity(email),
      this.db.prepare(
        "UPDATE users SET web_requested_at = NULL, web_requested_lab = NULL, web_notified_at = NULL WHERE email = ? "
        + "AND id IN (SELECT user_id FROM lab_members WHERE lab_id = ? AND removed_at = ?)",
      ).bind(email, lab, now),
    ]);
    if (left.meta.changes === 1) return "ok";
    // Only selects the reason; the statement above decided.
    return await this.db.prepare(`SELECT 1 FROM lab_members WHERE lab_id = ? AND user_id = ${USER_ID} AND removed_at IS NULL`)
      .bind(lab, email).first() ? "last_owner" : "member_not_found";
  }

  /** Unties the Google account of a person who is in no lab: whoever is registered again signs in with the account of that day. */
  private unlinkIdentity(email: string) {
    return this.db.prepare(`DELETE FROM user_identities WHERE user_id = ${USER_ID} AND ${inNoLab("user_identities.user_id")}`).bind(email);
  }

  /** Ends the browser sessions of a person who is in no lab. */
  private endSessions(email: string) {
    return this.db.prepare(`DELETE FROM web_sessions WHERE user_id = ${USER_ID} AND ${inNoLab("web_sessions.user_id")}`).bind(email);
  }

  /** Makes one of the lab's members its only representative, in one statement: the lab is never without one. */
  async setRepresentative(lab: string, email: string) {
    const changed = await this.db.prepare(
      `UPDATE lab_members SET role = CASE WHEN user_id = ${USER_ID} THEN 'owner' ELSE 'member' END WHERE lab_id = ? AND removed_at IS NULL `
      + `AND (role = 'owner' OR user_id = ${USER_ID}) AND EXISTS (SELECT 1 FROM lab_members n WHERE n.lab_id = lab_members.lab_id AND n.user_id = ${USER_ID} AND n.removed_at IS NULL)`,
    ).bind(email, lab, email, email).run();
    return changed.meta.changes > 0;
  }

  async renameLab(id: string, name: string) {
    await this.db.prepare("UPDATE labs SET name = ? WHERE id = ?").bind(name, id).run();
  }

  async setLabLimit(id: string, proposalUsd: number | null) {
    await this.db.prepare("UPDATE labs SET proposal_usd_month = ? WHERE id = ?").bind(proposalUsd, id).run();
  }

  /** Closing a closed lab again keeps the time of the first closing. */
  async closeLab(id: string, now: number) {
    await this.db.prepare("UPDATE labs SET state = 'closed', closed_at = COALESCE(closed_at, ?) WHERE id = ?").bind(now, id).run();
  }

  async reopenLab(id: string) {
    await this.db.prepare("UPDATE labs SET state = 'active', closed_at = NULL WHERE id = ?").bind(id).run();
  }

  async addAdminSession(hash: string, email: string, expiresAt: number) {
    await this.db.prepare("INSERT INTO admin_sessions (hash, email, expires_at) VALUES (?, ?, ?)").bind(hash, email, expiresAt).run();
  }

  async adminSession(hash: string, now: number) {
    const row = await this.db.prepare("SELECT email FROM admin_sessions WHERE hash = ? AND expires_at > ?")
      .bind(hash, now).first<{ email: string }>();
    return row?.email ?? null;
  }

  async removeAdminSession(hash: string, now: number) {
    await this.db.prepare("DELETE FROM admin_sessions WHERE hash = ? OR expires_at <= ?").bind(hash, now).run();
  }

  async addRequestToken(hash: string, email: string, expiresAt: number) {
    await this.db.prepare("INSERT INTO request_tokens (hash, email, expires_at) VALUES (?, ?, ?)").bind(hash, email, expiresAt).run();
  }

  /** State of the request the token was issued for, or null when unknown or expired. */
  /** What became of the request that the token was issued for. Without a state it was declined: nobody will answer it. */
  async requestTokenState(hash: string, now: number) {
    return this.db.prepare(
      `SELECT t.email, CASE WHEN u.state <> 'pending' OR ${PC_REQUEST} THEN u.state END AS state `
      + "FROM request_tokens t LEFT JOIN users u ON u.email = t.email WHERE t.hash = ? AND t.expires_at > ?",
    ).bind(hash, now).first<{ email: string; state: UserState | null }>();
  }

  async pruneRequestTokens(now: number) {
    await this.db.prepare("DELETE FROM request_tokens WHERE expires_at <= ?").bind(now).run();
  }

  async addApprovalLink(hash: string, email: string, expiresAt: number) {
    await this.db.prepare("INSERT INTO approval_links (hash, email, expires_at) VALUES (?, ?, ?)").bind(hash, email, expiresAt).run();
  }

  async approvalLinkUsable(hash: string, now: number) {
    return (await this.db.prepare("SELECT 1 AS ok FROM approval_links WHERE hash = ? AND used_at IS NULL AND expires_at > ?")
      .bind(hash, now).first()) !== null;
  }

  /** Marks the link used exactly once; returns its e-mail address. */
  async useApprovalLink(hash: string, now: number) {
    const row = await this.db.prepare(
      "UPDATE approval_links SET used_at = ? WHERE hash = ? AND used_at IS NULL AND expires_at > ? RETURNING email",
    ).bind(now, hash, now).first<{ email: string }>();
    return row?.email ?? null;
  }

  /**
   * Counter whose window starts at its first hit (one statement); returns the count
   * including this hit and when the window started.
   */
  async hit(key: string, now: number, window: number) {
    const row = await this.db.prepare(
      "INSERT INTO rate_limits (key, window_start, count) VALUES (?, ?, 1) ON CONFLICT (key) DO UPDATE SET "
      + "count = CASE WHEN window_start > ? THEN count + 1 ELSE 1 END, "
      + "window_start = CASE WHEN window_start > ? THEN window_start ELSE excluded.window_start END "
      + "RETURNING count, window_start",
    ).bind(key, now, now - window, now - window).first<{ count: number; window_start: number }>();
    return row ?? { count: Number.MAX_SAFE_INTEGER, window_start: now };
  }

  /** Starts (or restarts) a lock at `now`. */
  async lock(key: string, now: number) {
    await this.db.prepare(
      "INSERT INTO rate_limits (key, window_start, count) VALUES (?, ?, 1) "
      + "ON CONFLICT (key) DO UPDATE SET window_start = excluded.window_start, count = 1",
    ).bind(key, now).run();
  }

  /** Start of a lock still within `duration`, or null. */
  async lockedSince(key: string, now: number, duration: number) {
    const row = await this.db.prepare("SELECT window_start FROM rate_limits WHERE key = ? AND window_start > ?")
      .bind(key, now - duration).first<{ window_start: number }>();
    return row?.window_start ?? null;
  }

  async pruneRateLimits(before: number) {
    await this.db.prepare("DELETE FROM rate_limits WHERE window_start < ?").bind(before).run();
  }

  /** Settled GPU seconds and conservative proposal cost (settled plus outstanding holds). */
  async usage(email: string, month: string): Promise<Usage> {
    const row = await this.db.prepare(
      "SELECT COALESCE((SELECT gpu_seconds FROM user_usage WHERE email = ? AND month = ?), 0) AS gpu_seconds, "
      + "COALESCE((SELECT proposal_usd FROM user_usage WHERE email = ? AND month = ?), 0) + "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE user_email = ? AND month = ?), 0) AS proposal_usd",
    ).bind(email, month, email, month, email, month).first<Usage>();
    return row ?? { gpu_seconds: 0, proposal_usd: 0 };
  }

  /** Settled plus outstanding proposal cost for the whole service in the month. */
  async globalProposalUsd(month: string) {
    const row = await this.db.prepare(
      "SELECT COALESCE((SELECT spent_usd FROM usage_months WHERE month = ?), 0) + "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE month = ?), 0) AS usd",
    ).bind(month, month).first<{ usd: number }>();
    return row?.usd ?? 0;
  }

  /**
   * The month's proposal ledger for the owner's admin page: settled and held cost, settled
   * requests and model calls, cost per model, and cost per legacy (invitation) device. A device
   * is identified only by the first 8 characters of its token hash and its registration time.
   */
  async proposalLedger(month: string): Promise<ProposalLedger> {
    const totals = await this.db.prepare(
      "SELECT COALESCE((SELECT spent_usd FROM usage_months WHERE month = ?), 0) AS spent_usd, "
      + "COALESCE((SELECT SUM(amount_usd) FROM reservations WHERE month = ?), 0) AS held_usd, "
      + "(SELECT COUNT(*) FROM settlements WHERE month = ?) AS settled_requests, "
      + "(SELECT COALESCE(SUM(calls), 0) FROM settlements WHERE month = ?) AS settled_calls",
    ).bind(month, month, month, month).first<Omit<ProposalLedger, "models" | "legacy_devices">>();
    const models = await this.db.prepare(
      "SELECT model, COUNT(*) AS requests, COALESCE(SUM(calls), 0) AS calls, SUM(spent_usd) AS spent_usd "
      + "FROM settlements WHERE month = ? GROUP BY model ORDER BY spent_usd DESC, model",
    ).bind(month).all<ProposalLedger["models"][number]>();
    const devices = await this.db.prepare(
      "SELECT substr(d.hash, 1, 8) AS device, d.created_at, "
      + "COALESCE((SELECT SUM(s.spent_usd) FROM settlements s WHERE s.device = d.hash AND s.month = ?), 0) AS spent_usd, "
      + "COALESCE((SELECT SUM(r.amount_usd) FROM reservations r WHERE r.device = d.hash AND r.month = ?), 0) AS held_usd, "
      + "(SELECT COUNT(*) FROM settlements s WHERE s.device = d.hash AND s.month = ?) AS requests "
      + "FROM devices d WHERE d.revoked_at IS NULL "
      + "OR EXISTS (SELECT 1 FROM settlements s WHERE s.device = d.hash AND s.month = ?) "
      + "ORDER BY spent_usd + held_usd DESC, d.created_at LIMIT 200",
    ).bind(month, month, month, month).all<ProposalLedger["legacy_devices"][number]>();
    return {
      ...(totals ?? { spent_usd: 0, held_usd: 0, settled_requests: 0, settled_calls: 0 }),
      models: models.results, legacy_devices: devices.results,
    };
  }

  async globalGpuSeconds(month: string) {
    const row = await this.db.prepare("SELECT COALESCE(SUM(gpu_seconds), 0) AS seconds FROM user_usage WHERE month = ?")
      .bind(month).first<{ seconds: number }>();
    return row?.seconds ?? 0;
  }

  /**
   * Admits one GPU request for the user in one statement: at most one request of
   * either kind in flight per user (an expired slot is taken over), remaining user
   * time, and room for `admitSeconds` after the holds of every other request in
   * flight. The slot then holds `holdSeconds` itself.
   */
  async acquireGpuSlot(email: string, month: string, now: number, expiresAt: number, kind: "inference" | "health",
    holdSeconds: number, admitSeconds: number, userLimit: number, globalCap: number)
    : Promise<"ok" | "busy_inference" | "busy_health" | "user" | "global"> {
    const result = await this.db.prepare(
      "INSERT INTO gpu_slots (email, kind, hold_seconds, started_at, expires_at) SELECT ?, ?, ?, ?, ? WHERE "
      + "COALESCE((SELECT gpu_seconds FROM user_usage WHERE email = ? AND month = ?), 0) < ? AND "
      + "COALESCE((SELECT SUM(gpu_seconds) FROM user_usage WHERE month = ?), 0) + "
      + "COALESCE((SELECT SUM(hold_seconds) FROM gpu_slots WHERE email <> ? AND expires_at > ?), 0) + ? <= ? "
      + "ON CONFLICT (email) DO UPDATE SET kind = excluded.kind, hold_seconds = excluded.hold_seconds, "
      + "started_at = excluded.started_at, expires_at = excluded.expires_at WHERE gpu_slots.expires_at <= ?",
    ).bind(email, kind, holdSeconds, now, expiresAt, email, month, userLimit, month, email, now, admitSeconds, globalCap, now).run();
    if (result.meta.changes === 1) return "ok";
    // Only selects the reason; admission itself was decided atomically above.
    const active = await this.db.prepare("SELECT kind FROM gpu_slots WHERE email = ? AND expires_at > ?")
      .bind(email, now).first<{ kind: "inference" | "health" }>();
    if (active) return active.kind === "health" ? "busy_health" : "busy_inference";
    return (await this.usage(email, month)).gpu_seconds >= userLimit ? "user" : "global";
  }

  private gpuSeconds(email: string, month: string, seconds: number) {
    return this.db.prepare(
      "INSERT INTO user_usage (email, month, gpu_seconds, proposal_usd) VALUES (?, ?, ?, 0) "
      + "ON CONFLICT (email, month) DO UPDATE SET gpu_seconds = gpu_seconds + excluded.gpu_seconds",
    ).bind(email, month, seconds);
  }

  /** Records the elapsed time and releases the slot in one transaction (all or none). */
  async finishGpuRequest(email: string, month: string, seconds: number, startedAt: number) {
    await this.db.batch([
      this.gpuSeconds(email, month, seconds),
      this.db.prepare("DELETE FROM gpu_slots WHERE email = ? AND started_at = ?").bind(email, startedAt),
    ]);
  }

  /**
   * For a request whose client left before the answer: the GPU may still be working,
   * so count the full hold and keep the slot until `expiresAt`, in one transaction.
   */
  async abandonGpuRequest(email: string, month: string, seconds: number, startedAt: number, expiresAt: number) {
    await this.db.batch([
      this.gpuSeconds(email, month, seconds),
      this.db.prepare("UPDATE gpu_slots SET expires_at = ? WHERE email = ? AND started_at = ?").bind(expiresAt, email, startedAt),
    ]);
  }

  async addGpuSeconds(email: string, month: string, seconds: number) {
    await this.gpuSeconds(email, month, seconds).run();
  }
}
