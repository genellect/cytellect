/**
 * Cloud access for installations: e-mail login codes, owner approval, user-bound
 * device tokens, the owner's admin page with the labs of the Web app (behind Cloudflare
 * Access when configured, see access.ts) and the GPU (Cellpose on Modal) gateway.
 *
 * Nothing but e-mail addresses, hashes of codes and tokens, lab names and roles,
 * request/approval timestamps and usage counters is stored. Request and response bodies of the
 * GPU gateway are streamed through unchanged and never read, stored or logged.
 * Login codes are never logged.
 */
import { accessConfig, accessEmail, type AccessConfig, type AccessEnv } from "./access";
import { adminPage, messagePage, type MessageButton } from "./admin-page";
import { D1AuthStore, type CodePurpose, type LabListing, type UserRecord, type UserState } from "./auth-store";
import { base64url, bearer, boundedText, equal, fromBase64url, hmac, json, month, nextMonth, readObject, sha256, token } from "./http";
import type { Mailer } from "./mail";

export interface CloudEnv extends AccessEnv {
  OWNER_EMAIL?: string;
  /** When set (e.g. "https://api.example.org"), the admin page and its APIs answer only on
   * this origin, so one access policy in front of it covers every way in, and approval
   * links point to it. Other origins (such as workers.dev) get 404 for those paths. */
  ADMIN_ORIGIN?: string;
  /** Address of the Web app ("https://app.example.org"), told to a person who was put in a lab. */
  WEB_APP_ORIGIN?: string;
  ADMIN_SIGNING_KEY?: string;
  RESEND_API_KEY?: string;
  MAIL_FROM?: string;
  /** Local runs and browser tests only: a stand-in for the mail provider on this computer (see mail.ts). */
  MAIL_ENDPOINT?: string;
  MODAL_URL?: string;
  MODAL_PROXY_TOKEN?: string;
  /** Global monthly GPU wall-clock seconds; the gateway is disabled unless positive. */
  GPU_MONTHLY_SECONDS?: string;
  USER_GPU_SECONDS_MONTH?: string;
  USER_PROPOSAL_USD_MONTH?: string;
  /** The proposal relay's monthly budget; read here for the admin page. */
  MONTHLY_BUDGET_USD?: string;
}

export interface CloudContext {
  env: CloudEnv;
  auth: D1AuthStore;
  mailer: Mailer | null;
  now: number;
  /** Wall clock for GPU elapsed time (tests substitute a fake). */
  clock: () => number;
  gpuFetcher: typeof fetch;
  /** ExecutionContext.waitUntil when running in Workers. */
  waitUntil?: (promise: Promise<unknown>) => void;
  /** Health-check deadline; tests shorten it. */
  healthTimeoutMs?: number;
  /** Fetches the Cloudflare Access signing keys (tests substitute a fake). */
  accessFetcher?: typeof fetch;
}

const SECOND = 1000, MINUTE = 60 * SECOND, HOUR = 60 * MINUTE;
export const DAY = 24 * HOUR;
export const AUTH = {
  codeTtl: 10 * MINUTE,
  codeResend: 60 * SECOND,
  maxAttempts: 5,
  deviceTtl: 90 * DAY,
  deviceTouch: HOUR,
  adminSessionTtl: 12 * HOUR,
  approvalTtl: 7 * DAY,
  requestTokenTtl: 14 * DAY,
  bodyBytes: 4096,
  /** Wrong codes per address and purpose within a day before the address is locked. */
  maxFailures: 20,
  lockDuration: DAY,
} as const;
/**
 * Limits per keyed hash of the IP (IPv6 by /64) or e-mail address: [kind, max, window].
 * A window starts at its first hit. Code sends are also limited per recipient, so
 * rotating IP addresses does not add codes or guesses for one address.
 */
export const RATE = {
  codeIp: ["code-ip", 20, HOUR],
  codeEmail: ["code-email", 6, HOUR],
  codeSendDay: ["code-send-day", 10, DAY],
  verifyIp: ["verify-ip", 30, HOUR],
  /** Sign-ins with Google. A whole institute can stand behind one address. */
  googleIp: ["google-ip", 120, HOUR],
  requestIp: ["request-ip", 240, HOUR],
  deviceIp: ["device-ip", 10, HOUR],
  adminIp: ["admin-ip", 10, HOUR],
  adminVerifyIp: ["admin-verify-ip", 20, HOUR],
  adminSendHour: ["admin-send-hour", 5, HOUR],
  adminSendDay: ["admin-send-day", 10, DAY],
  ownerNotices: ["owner-notice", 20, DAY],
} as const satisfies Record<string, readonly [string, number, number]>;
/** GPU admission: one request in flight per user; a slot older than this is stale. */
export const GPU_SLOT_STALE_MS = 35 * MINUTE;
/** Seconds held against the global cap for every inference request in flight. */
export const GPU_GLOBAL_HOLD_SECONDS = 300;
/** A health check waits at most this long (a cold start then answers 503 gpu_starting). */
export const GPU_HEALTH_TIMEOUT_MS = 25_000;
/** Held against the global cap by a health check in flight: its deadline plus rounding. */
export const GPU_HEALTH_HOLD_SECONDS = 30;
/** A health check's slot expires soon after its deadline, even if never released. */
export const GPU_HEALTH_SLOT_MS = 60_000;
export const DEFAULT_LIMITS = { gpuSeconds: 3600, proposalUsd: 5 };
export const GPU_PREFIX = "/v1/cellpose";
/** Modal server routes (engines/cellpose/server.py), mirrored under GPU_PREFIX. */
const GPU_ROUTES = { GET: ["/health"], POST: ["/", "/v1/cellpose"] } as const;
const GPU_MAX_BODY_BYTES = 256 * 1024 * 1024;
const ADMIN_COOKIE = "__Host-cytellect_admin";

const fail = (status: number, error: string, extra: Record<string, unknown> = {}, headers: Record<string, string> = {}) =>
  json(status, { error, ...extra }, headers);

export function normalizeEmail(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const email = value.trim().toLowerCase();
  return email.length <= 254 && /^[a-z0-9._%+-]{1,64}@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/.test(email)
    ? email : null;
}

export interface AuthConfig { owner: string; key: string }

/** Login, approval and the admin page are closed unless the owner and signing key are set. */
export function authConfig(env: CloudEnv): AuthConfig | null {
  const owner = normalizeEmail(env.OWNER_EMAIL);
  const key = env.ADMIN_SIGNING_KEY ?? "";
  return owner && key.length >= 32 ? { owner, key } : null;
}

export function nonNegative(value: string | undefined, fallback: number): number {
  if (value === undefined || value.trim() === "") return fallback;
  const number = Number(value);
  // A malformed operator value closes the feature rather than granting a default.
  return Number.isFinite(number) && number >= 0 ? number : 0;
}

export function userLimits(env: CloudEnv, user: { gpu_seconds_month: number | null; proposal_usd_month: number | null }) {
  return {
    gpu_seconds_month: user.gpu_seconds_month ?? Math.floor(nonNegative(env.USER_GPU_SECONDS_MONTH, DEFAULT_LIMITS.gpuSeconds)),
    proposal_usd_month: user.proposal_usd_month ?? nonNegative(env.USER_PROPOSAL_USD_MONTH, DEFAULT_LIMITS.proposalUsd),
  };
}

/** IPv4 address, or the /64 prefix of an IPv6 address (one subscriber's usual allocation). */
export function ipBucket(ip: string): string {
  if (!ip.includes(":")) return ip;
  const [head, tail, extra] = ip.toLowerCase().split("::");
  if (extra !== undefined) return ip;
  const left = head ? head.split(":") : [];
  const right = tail ? tail.split(":") : [];
  const width = (groups: string[]) => groups.reduce((sum, group) => sum + (group.includes(".") ? 2 : 1), 0);
  const groups = tail === undefined ? left : [...left, ...Array(Math.max(0, 8 - width(left) - width(right))).fill("0"), ...right];
  const prefix = groups.slice(0, 4);
  if (prefix.length < 4 || prefix.some((group) => !/^[0-9a-f]{1,4}$/.test(group))) return ip;
  return `${prefix.map((group) => parseInt(group, 16).toString(16)).join(":")}::/64`;
}

const clientIp = (request: Request) => ipBucket(request.headers.get("cf-connecting-ip") ?? "unknown");

const rateKey = (cfg: AuthConfig, kind: string, value: string) =>
  hmac(cfg.key, "rate-limit", `${kind}\u0000${value}`).then((hash) => `${kind}:${hash}`);

const retryAfter = (until: number, now: number) => Math.max(1, Math.ceil((until - now) / SECOND));

export async function limited(ctx: Pick<CloudContext, "auth" | "now">, cfg: AuthConfig, [kind, max, window]: readonly [string, number, number], value: string) {
  const { count, window_start } = await ctx.auth.hit(await rateKey(cfg, kind, value), ctx.now, window);
  if (count <= max) return null;
  return fail(429, "rate_limited", { retry_after_seconds: retryAfter(window_start + window, ctx.now) });
}

/**
 * The limit on redeeming a legacy invitation, per client address like every other sign-in
 * route. Its counters are keyed with the login's signing key when the e-mail login is
 * configured, and otherwise with ADMIN_TOKEN, which the invitation flow needs anyway: an
 * installation that only uses invitations keeps working. Without a database or either key
 * the route is closed.
 */
export async function legacyRedeemRefusal(request: Request, env: CloudEnv & { ADMIN_TOKEN?: string }, auth: D1AuthStore | undefined, now: number) {
  const adminToken = env.ADMIN_TOKEN ?? "";
  const cfg = authConfig(env) ?? (adminToken.length >= 20 ? { owner: "", key: adminToken } : null);
  if (!auth || !cfg) return fail(503, "auth_unavailable");
  return limited({ auth, now }, cfg, RATE.deviceIp, clientIp(request));
}

/** 429 while the address is locked after too many wrong codes for this purpose. */
async function lockedOut(ctx: CloudContext, cfg: AuthConfig, email: string, purpose: CodePurpose) {
  const since = await ctx.auth.lockedSince(await rateKey(cfg, `lock-${purpose}`, email), ctx.now, AUTH.lockDuration);
  return since === null ? null : fail(429, "rate_limited", { retry_after_seconds: retryAfter(since + AUTH.lockDuration, ctx.now) });
}

/** Counts a wrong code; at the daily maximum the code is voided and the address locked. */
async function recordFailure(ctx: CloudContext, cfg: AuthConfig, email: string, purpose: CodePurpose) {
  const { count } = await ctx.auth.hit(await rateKey(cfg, `fail-${purpose}`, email), ctx.now, DAY);
  if (count < AUTH.maxFailures) return null;
  await ctx.auth.lock(await rateKey(cfg, `lock-${purpose}`, email), ctx.now);
  await ctx.auth.deleteCode(email, purpose);
  return fail(429, "rate_limited", { retry_after_seconds: AUTH.lockDuration / SECOND });
}

function sixDigits(): string {
  // Rejection sampling keeps every code equally likely.
  for (;;) {
    const [value] = crypto.getRandomValues(new Uint32Array(1));
    if (value < 4_294_000_000) return String(value % 1_000_000).padStart(6, "0");
  }
}

const codeHash = (cfg: AuthConfig, email: string, purpose: CodePurpose, code: string) =>
  hmac(cfg.key, "login-code", `${purpose}\u0000${email}\u0000${code}`);

/** The owner is always allowed; the row exists so devices can reference it. */
export async function currentUser(ctx: CloudContext, cfg: AuthConfig, email: string): Promise<UserRecord | null> {
  const user = await ctx.auth.user(email);
  if (email !== cfg.owner || user?.state === "allowed") return user;
  await ctx.auth.allow(email, ctx.now);
  return ctx.auth.user(email);
}

/** 429 during the 60-second resend interval, checked before any counter is consumed. */
export async function resendWait(ctx: CloudContext, email: string, purpose: CodePurpose) {
  const existing = await ctx.auth.code(email, purpose);
  if (!existing || ctx.now - existing.sent_at >= AUTH.codeResend) return null;
  return fail(429, "rate_limited", { retry_after_seconds: Math.ceil((existing.sent_at + AUTH.codeResend - ctx.now) / SECOND) });
}

export async function sendCode(ctx: CloudContext, cfg: AuthConfig, email: string, purpose: CodePurpose): Promise<Response | null> {
  const locked = await lockedOut(ctx, cfg, email, purpose);
  if (locked) return locked;
  const waiting = await resendWait(ctx, email, purpose);
  if (waiting) return waiting;
  if (!ctx.mailer) return fail(503, "mail_unavailable");
  // Per recipient, whatever the requesting IP: bounds codes, guesses and mail volume.
  const capped = purpose === "admin"
    ? await limited(ctx, cfg, RATE.adminSendHour, email) ?? await limited(ctx, cfg, RATE.adminSendDay, email)
    : await limited(ctx, cfg, RATE.codeSendDay, email);
  if (capped) return capped;
  const code = sixDigits();
  await ctx.auth.putCode(email, purpose, await codeHash(cfg, email, purpose, code), ctx.now, ctx.now + AUTH.codeTtl);
  // The word on the screen that asks for it: コード in the PC edition, 番号 in the browser.
  const word = purpose === "device" ? "コード" : "番号";
  try {
    await ctx.mailer.send({
      to: email,
      subject: `Cytellect ${purpose === "admin" ? "管理ページ" : ""}のログイン${word}`,
      text: `ログイン${word}: ${code}\n\nこの${word}は 10 分間有効です。心当たりがない場合は、このメールを無視してください。\n`,
    });
  } catch {
    // An undelivered code must not block a retry by the cooldown.
    await ctx.auth.deleteCode(email, purpose);
    return fail(502, "mail_failed");
  }
  return null;
}

export async function verifyCode(ctx: CloudContext, cfg: AuthConfig, email: string, code: unknown, purpose: CodePurpose): Promise<Response | null> {
  const locked = await lockedOut(ctx, cfg, email, purpose);
  if (locked) return locked;
  const row = await ctx.auth.code(email, purpose);
  if (!row) return fail(400, "code_expired");
  if (row.expires_at <= ctx.now) {
    await ctx.auth.deleteCode(email, purpose);
    return fail(400, "code_expired");
  }
  // An attempt is claimed atomically before the code is compared: requests that arrive
  // together cannot compare more than maxAttempts candidates against one code.
  const attempts = await ctx.auth.claimAttempt(email, purpose, row.code_hash, AUTH.maxAttempts);
  if (attempts === null) {
    // No attempt left on this code, or the code was used or replaced since it was read.
    const current = await ctx.auth.code(email, purpose);
    return fail(400, current?.code_hash === row.code_hash ? "too_many_attempts" : "code_expired");
  }
  const candidate = typeof code === "string" ? code.replace(/\s/g, "") : "";
  const hash = /^\d{6}$/.test(candidate) ? await codeHash(cfg, email, purpose, candidate) : "";
  if (hash && equal(hash, row.code_hash)) {
    return await ctx.auth.consumeCode(email, purpose, hash, ctx.now) ? null : fail(400, "code_expired");
  }
  const lockedNow = await recordFailure(ctx, cfg, email, purpose);
  if (lockedNow) return lockedNow;
  if (attempts >= AUTH.maxAttempts) return fail(400, "too_many_attempts");
  return fail(400, "code_invalid", { attempts_left: AUTH.maxAttempts - attempts });
}

/** What a link approves. The two are signed apart: neither opens the other, also not on a version that knows only the first. */
const APPROVALS = { pc: "approval-link", web: "web-approval-link" } as const;

/** Signed, single-use approval link token: payload.signature. */
export async function approvalToken(ctx: CloudContext, cfg: AuthConfig, email: string, kind: keyof typeof APPROVALS) {
  const expires = ctx.now + AUTH.approvalTtl;
  const payload = base64url(new TextEncoder().encode(`${email}\n${expires}\n${token()}`));
  const signed = `${payload}.${await hmac(cfg.key, APPROVALS[kind], payload)}`;
  await ctx.auth.addApprovalLink(await sha256(signed), email, expires);
  return signed;
}

async function readApprovalToken(cfg: AuthConfig, value: unknown, now: number) {
  if (typeof value !== "string" || value.length > 1200) return null;
  const [payload, signature, extra] = value.split(".");
  if (!payload || !signature || extra !== undefined) return null;
  const web = equal(signature, await hmac(cfg.key, APPROVALS.web, payload));
  if (!web && !equal(signature, await hmac(cfg.key, APPROVALS.pc, payload))) return null;
  const bytes = fromBase64url(payload);
  if (!bytes) return null;
  const [email, expires] = new TextDecoder().decode(bytes).split("\n");
  if (normalizeEmail(email) !== email || !(Number(expires) > now)) return null;
  return { email, web, hash: await sha256(value) };
}

/** A configured origin; undefined when unset, null when set but malformed. */
function httpsOrigin(setting: string | undefined): string | null | undefined {
  const value = setting?.trim();
  if (!value) return undefined;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.origin === value.replace(/\/$/, "") ? url.origin : null;
  } catch {
    return null;
  }
}

export const adminOrigin = (env: CloudEnv) => httpsOrigin(env.ADMIN_ORIGIN);

/**
 * Refuses every admin path (the admin page, /v1/admin/* and the legacy invitation
 * route) outside ADMIN_ORIGIN; null lets the request through.
 */
export function adminOriginRefusal(url: URL, env: CloudEnv): Response | null {
  if (url.pathname !== "/admin" && !url.pathname.startsWith("/v1/admin/")) return null;
  const only = adminOrigin(env);
  if (only === null) return fail(503, "admin_origin_invalid");
  return only !== undefined && url.origin !== only ? fail(404, "not_found") : null;
}

/**
 * Cloudflare Access for the admin paths: undefined when not configured (the e-mail code
 * login applies), null when half set or malformed. Access also needs ADMIN_ORIGIN, so the
 * approval links in the owner's mail point to the origin the Access application covers.
 */
export function adminAccess(env: CloudEnv): AccessConfig | null | undefined {
  const access = accessConfig(env);
  return access && adminOrigin(env) === undefined ? null : access;
}

/** True when the request carries a verified Access token for the owner's address. */
export async function accessOwner(request: Request, access: AccessConfig, owner: string | null, fetcher: typeof fetch | undefined, now: number) {
  if (!owner) return false;
  const email = await accessEmail(request, access, fetcher ?? ((input, init) => fetch(input, init)), now);
  // Compared case-insensitively, like every address here; a service token has no e-mail.
  return normalizeEmail(email) === owner;
}

async function notifyOwner(ctx: CloudContext, cfg: AuthConfig, user: UserRecord, requestOrigin: string) {
  const configured = adminOrigin(ctx.env);
  const origin = configured ?? requestOrigin;
  if (!ctx.mailer || (user.notified_at !== null && ctx.now - user.notified_at < AUTH.approvalTtl)) return;
  // A global daily cap keeps a flood of distinct addresses from flooding the owner;
  // requests are still recorded and listed on the admin page.
  if (await limited(ctx, cfg, RATE.ownerNotices, "all")) return;
  try {
    const link = `${origin}/v1/admin/approve?t=${encodeURIComponent(await approvalToken(ctx, cfg, user.email, "pc"))}`;
    await ctx.mailer.send({
      to: cfg.owner,
      subject: "Cytellect の利用申請",
      text: `${user.email} から、Cytellect のクラウド機能（GPU 推論と解析提案）の利用申請がありました。\n\n`
        + `承認する場合は、次のリンクを開いて「承認」を押してください（7 日間、1 回だけ有効）。\n${link}\n\n`
        + `管理ページ: ${origin}/admin\n`,
    });
    await ctx.auth.markNotified(user.email, ctx.now);
  } catch {
    // Left unnotified: the next request retries, and the admin page lists it.
  }
}

async function notifyAllowed(ctx: CloudContext, email: string) {
  if (!ctx.mailer) return false;
  try {
    await ctx.mailer.send({
      to: email,
      subject: "Cytellect のクラウド機能が利用できるようになりました",
      text: "Cytellect のクラウド機能（GPU 推論と解析提案）が利用できるようになりました。\n\n"
        + "作業画面の「クラウド機能を有効にする」から、このメールアドレスでログインしてください。\n",
    });
    return true;
  } catch { return false; }
}

/** Tells a person that they can sign in to the Web app. Without the app's address nothing is sent. */
async function notifyLabMember(ctx: CloudContext, email: string, lab: string) {
  const origin = httpsOrigin(ctx.env.WEB_APP_ORIGIN);
  if (!ctx.mailer || !origin) return false;
  try {
    await ctx.mailer.send({
      to: email,
      subject: "Cytellect を利用できるようになりました",
      text: `研究室「${mailedName(lab)}」に登録されました。\n\n次のページで、このメールアドレスを使ってログインしてください。\n${origin}\n`,
    });
    return true;
  } catch { return false; }
}

export type DeviceLookup =
  | { kind: "none" | "expired" | "revoked" }
  | { kind: "ok"; email: string; limits: ReturnType<typeof userLimits> };

/** Resolves a user-bound device token; also extends its 90-day idle expiry. */
export async function lookupDevice(auth: D1AuthStore, env: CloudEnv, hash: string, now: number): Promise<DeviceLookup> {
  const device = await auth.device(hash);
  if (!device) return { kind: "none" };
  if (device.expires_at <= now) return { kind: "expired" };
  const owner = device.email === normalizeEmail(env.OWNER_EMAIL);
  if (!owner && device.state === "revoked") return { kind: "revoked" };
  if (device.revoked_at !== null || (!owner && device.state !== "allowed")) return { kind: "expired" };
  if (now - device.last_used_at >= AUTH.deviceTouch) await auth.touchDevice(hash, now, now + AUTH.deviceTtl);
  return { kind: "ok", email: device.email, limits: userLimits(env, device) };
}

async function authenticate(request: Request, ctx: CloudContext) {
  const presented = bearer(request);
  if (!presented) return fail(401, "auth_required");
  const result = await lookupDevice(ctx.auth, ctx.env, await sha256(presented), ctx.now);
  if (result.kind === "revoked") return fail(403, "revoked");
  if (result.kind !== "ok") return fail(401, "auth_required");
  return result;
}

const stateName = (state: UserState | undefined) =>
  state === "pending" ? "pending_approval" : state ?? "none";

// ---------------------------------------------------------------------------
// Installation routes

async function authCode(request: Request, ctx: CloudContext, cfg: AuthConfig, origin: string) {
  const email = normalizeEmail((await readObject(request, AUTH.bodyBytes))?.email);
  if (!email) return fail(400, "email_invalid");
  // Order: the IP limit counts every request, so the resend answer cannot be probed
  // for free; a request during the resend interval does not use up the address's limit.
  const blockedIp = await limited(ctx, cfg, RATE.codeIp, clientIp(request));
  if (blockedIp) return blockedIp;
  const waiting = await resendWait(ctx, email, "device");
  if (waiting) return waiting;
  const blocked = await limited(ctx, cfg, RATE.codeEmail, email);
  if (blocked) return blocked;
  await ctx.auth.pruneRateLimits(ctx.now - 2 * DAY);
  const user = await currentUser(ctx, cfg, email);
  if (user?.state === "revoked") return json(200, { state: "revoked" });
  if (user?.state === "allowed") {
    const failed = await sendCode(ctx, cfg, email, "device");
    return failed ?? json(200, { state: "code_sent", retry_after_seconds: AUTH.codeResend / SECOND });
  }
  // Not allowed: never send a code. Record the request and tell the owner once.
  await notifyOwner(ctx, cfg, await ctx.auth.requestAccess(email, ctx.now), origin);
  // Only the holder of this token can later read the request's state.
  await ctx.auth.pruneRequestTokens(ctx.now);
  const requestToken = token();
  await ctx.auth.addRequestToken(await sha256(requestToken), email, ctx.now + AUTH.requestTokenTtl);
  return json(200, { state: "pending_approval", request_token: requestToken });
}

async function authVerify(request: Request, ctx: CloudContext, cfg: AuthConfig) {
  const blocked = await limited(ctx, cfg, RATE.verifyIp, clientIp(request));
  if (blocked) return blocked;
  const body = await readObject(request, AUTH.bodyBytes);
  const email = normalizeEmail(body?.email);
  if (!email) return fail(400, "email_invalid");
  const failed = await verifyCode(ctx, cfg, email, body!.code, "device");
  if (failed) return failed;
  const user = await currentUser(ctx, cfg, email);
  if (user?.state !== "allowed") return fail(403, user?.state === "revoked" ? "revoked" : "pending_approval");
  // device_name is accepted for client compatibility but deliberately not stored.
  const device = token();
  const expires = ctx.now + AUTH.deviceTtl;
  await ctx.auth.addDevice(await sha256(device), email, ctx.now, expires);
  return json(200, { device_token: device, email, expires_at: new Date(expires).toISOString() });
}

async function authStatus(request: Request, ctx: CloudContext) {
  const result = await authenticate(request, ctx);
  if (result instanceof Response) return result;
  const usage = await ctx.auth.usage(result.email, month(ctx.now));
  return json(200, {
    state: "allowed", email: result.email, limits: result.limits,
    usage: { gpu_seconds: usage.gpu_seconds, proposal_usd: usage.proposal_usd }, resets_at: nextMonth(ctx.now),
  });
}

async function authRequest(request: Request, ctx: CloudContext, cfg: AuthConfig) {
  const blocked = await limited(ctx, cfg, RATE.requestIp, clientIp(request));
  if (blocked) return blocked;
  const value = (await readObject(request, AUTH.bodyBytes))?.request_token;
  // Unknown, malformed or expired tokens all read as "none": nothing else is revealed.
  if (typeof value !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(value)) return json(200, { state: "none" });
  const found = await ctx.auth.requestTokenState(await sha256(value), ctx.now);
  if (!found) return json(200, { state: "none" });
  return json(200, { state: found.email === cfg.owner ? "allowed" : stateName(found.state ?? undefined) });
}

async function authLogout(request: Request, ctx: CloudContext) {
  const presented = bearer(request);
  if (!presented) return fail(401, "auth_required");
  await ctx.auth.removeDevice(await sha256(presented));
  return new Response(null, { status: 204, headers: { "cache-control": "no-store" } });
}

// ---------------------------------------------------------------------------
// GPU gateway

function gpuConfig(env: CloudEnv) {
  const cap = Number(env.GPU_MONTHLY_SECONDS);
  let upstream: URL;
  try { upstream = new URL(env.MODAL_URL ?? ""); } catch { return null; }
  if (upstream.protocol !== "https:" || upstream.username || upstream.password || upstream.search || upstream.hash
    || !env.MODAL_PROXY_TOKEN || !Number.isInteger(cap) || cap <= 0) return null;
  return { base: upstream.origin + upstream.pathname.replace(/\/+$/, ""), token: env.MODAL_PROXY_TOKEN, cap };
}

async function gateway(request: Request, url: URL, ctx: CloudContext) {
  const route = url.pathname.slice(GPU_PREFIX.length) || "/";
  const method = request.method as keyof typeof GPU_ROUTES;
  if (!(GPU_ROUTES[method] as readonly string[] | undefined)?.includes(route)) {
    return GPU_ROUTES.GET.includes(route as never) || GPU_ROUTES.POST.includes(route as never)
      ? fail(405, "method_not_allowed") : fail(404, "cellpose_remote_route_unknown");
  }
  const config = gpuConfig(ctx.env);
  if (!config) return fail(503, "gpu_service_disabled");
  const user = await authenticate(request, ctx);
  if (user instanceof Response) return user;
  const headers = new Headers({ authorization: `Bearer ${config.token}` });
  for (const name of ["content-type", "accept"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  let body: ReadableStream<Uint8Array> | null = null;
  let length = 0;
  if (method === "POST") {
    length = Number(request.headers.get("content-length") ?? "");
    if (!request.headers.has("content-length") || !Number.isInteger(length) || length < 0) return fail(411, "cellpose_remote_input_invalid");
    if (length === 0 || length > GPU_MAX_BODY_BYTES) return fail(413, "cellpose_remote_input_too_large");
    headers.set("content-length", String(length));
  }

  const period = month(ctx.now);
  const resets = nextMonth(ctx.now);

  // One GPU request in flight per user, each holding time against the global cap, so
  // concurrent requests cannot together overrun either limit. Health checks are also
  // bounded by a deadline.
  const health = method === "GET";
  // Both kinds take the user's single slot. Admission needs room for one inference
  // (300 s) in both cases, so a health check is refused exactly when an inference
  // would be; a health check then holds only its own 30 s.
  const admitted = await ctx.auth.acquireGpuSlot(user.email, period, ctx.now,
    ctx.now + (health ? GPU_HEALTH_SLOT_MS : GPU_SLOT_STALE_MS), health ? "health" : "inference",
    health ? GPU_HEALTH_HOLD_SECONDS : GPU_GLOBAL_HOLD_SECONDS, GPU_GLOBAL_HOLD_SECONDS,
    user.limits.gpu_seconds_month, config.cap);
  // Another request of this user is in flight: answer at once without the upstream.
  if (admitted === "busy_health") return fail(503, "gpu_starting", { retry_after_seconds: 5 }, { "retry-after": "5" });
  if (admitted === "busy_inference") return fail(503, "gpu_busy", { retry_after_seconds: 5 }, { "retry-after": "5" });
  if (admitted !== "ok") return fail(429, "quota_exceeded", { resets_at: resets, scope: admitted });
  const deadline = health ? AbortSignal.timeout(ctx.healthTimeoutMs ?? GPU_HEALTH_TIMEOUT_MS) : null;
  // With the enable_request_signal flag, a client disconnect aborts the upstream call
  // at once, so the slot is released and the elapsed time recorded.
  const signal = deadline ? AbortSignal.any([request.signal, deadline]) : request.signal;

  if (method === "POST") {
    body = request.body;
    // The Modal server requires Content-Length: keep the stream's length known in Workers.
    const Fixed = (globalThis as { FixedLengthStream?: new (length: number) => TransformStream<Uint8Array, Uint8Array> }).FixedLengthStream;
    if (body && Fixed) {
      const fixed = new Fixed(length);
      void body.pipeTo(fixed.writable).catch(() => undefined);
      body = fixed.readable;
    }
  }
  const started = ctx.clock();
  const forward = (async () => {
    try {
      return await ctx.gpuFetcher(`${config.base}${route}`, {
        method, headers, body, redirect: "manual", signal,
        ...(body ? { duplex: "half" } : {}),
      } as RequestInit);
    } finally {
      const seconds = Math.max(1, Math.ceil((ctx.clock() - started) / SECOND));
      try {
        if (health) await ctx.auth.finishGpuRequest(user.email, period, Math.min(seconds, GPU_HEALTH_HOLD_SECONDS), ctx.now);
        else if (request.signal.aborted) {
          // The Modal server finishes an accepted inference even after the client
          // leaves. Count the whole hold and keep the slot (gpu_busy for this user)
          // until it ends, instead of the shorter time until the disconnect.
          await ctx.auth.abandonGpuRequest(user.email, period, Math.max(seconds, GPU_GLOBAL_HOLD_SECONDS), ctx.now,
            ctx.now + Math.max(seconds, GPU_GLOBAL_HOLD_SECONDS) * SECOND);
        } else await ctx.auth.finishGpuRequest(user.email, period, seconds, ctx.now);
      } catch {
        // Usage and release are one transaction: on failure the slot stays and keeps
        // counting as a hold until it expires. Fixed text only; no request details.
        console.error("gpu_usage_record_failed");
      }
    }
  })();
  // Keeps accounting and release alive briefly if the client disconnects.
  ctx.waitUntil?.(forward.catch(() => undefined));
  let upstream: Response;
  try {
    upstream = await forward;
  } catch {
    if (deadline?.aborted && !request.signal.aborted) {
      return fail(503, "gpu_starting", { retry_after_seconds: 5 }, { "retry-after": "5" });
    }
    return fail(502, "gpu_upstream_unreachable");
  }
  if (upstream.status >= 300 && upstream.status < 400) {
    await upstream.body?.cancel().catch(() => undefined);
    return fail(502, "gpu_upstream_invalid");
  }
  const out = new Headers({ "cache-control": "no-store" });
  for (const name of ["content-type", "content-length", "retry-after"]) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  // Status and body unchanged, including 503 while the GPU container starts.
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

// ---------------------------------------------------------------------------
// Owner administration

function cookie(request: Request, name: string) {
  for (const part of (request.headers.get("cookie") ?? "").split(";")) {
    const [key, ...value] = part.trim().split("=");
    if (key === name) return value.join("=");
  }
  return null;
}

/** JSON from this origin only: forms and cross-site pages cannot send it with the cookie. */
function sameOriginJson(request: Request, url: URL) {
  const origin = request.headers.get("origin");
  return (request.headers.get("content-type") ?? "").split(";")[0].trim() === "application/json"
    && (origin === null || origin === url.origin);
}

/** viaAccess: the gate in handleCloud has verified the owner's Cloudflare Access token. */
async function adminEmail(request: Request, ctx: CloudContext, cfg: AuthConfig, viaAccess: boolean) {
  if (viaAccess) return cfg.owner;
  const value = cookie(request, ADMIN_COOKIE);
  if (!value || !/^[A-Za-z0-9_-]{43}$/.test(value)) return null;
  const email = await ctx.auth.adminSession(await sha256(value), ctx.now);
  return email === cfg.owner ? email : null;
}

const noContent = (headers: Record<string, string> = {}) =>
  new Response(null, { status: 204, headers: { "cache-control": "no-store", ...headers } });

const iso = (value: number | null) => value === null ? null : new Date(value).toISOString();

async function adminUsers(ctx: CloudContext, cfg: AuthConfig) {
  const period = month(ctx.now);
  const users = await ctx.auth.listUsers(period);
  const defaults = userLimits(ctx.env, { gpu_seconds_month: null, proposal_usd_month: null });
  return json(200, {
    owner: cfg.owner, month: period, resets_at: nextMonth(ctx.now), defaults,
    global: {
      gpu_seconds: await ctx.auth.globalGpuSeconds(period), gpu_seconds_month: gpuConfig(ctx.env)?.cap ?? 0,
      proposal_usd: await ctx.auth.globalProposalUsd(period),
    },
    proposals: await proposalSummary(ctx, period),
    users: users.map((user) => ({
      email: user.email, state: user.email === cfg.owner ? "allowed" : user.state,
      requested_at: iso(user.requested_at), approved_at: iso(user.approved_at), revoked_at: iso(user.revoked_at),
      // Undefined on a database without migration 0006: this list must not depend on it.
      web_requested_at: iso(user.web_requested_at ?? null),
      limits: { ...userLimits(ctx.env, user), custom: user.gpu_seconds_month !== null || user.proposal_usd_month !== null },
      usage: { gpu_seconds: user.gpu_seconds, proposal_usd: user.proposal_usd },
    })),
  });
}

/** The month's proposal spending against the budget, for the owner only: no addresses, no full hashes. */
async function proposalSummary(ctx: CloudContext, period: string) {
  const ledger = await ctx.auth.proposalLedger(period);
  const value = Number(ctx.env.MONTHLY_BUDGET_USD);
  const budget = ctx.env.MONTHLY_BUDGET_USD && Number.isFinite(value) && value > 0 ? value : 0;
  return {
    budget_usd: budget, spent_usd: ledger.spent_usd, held_usd: ledger.held_usd,
    percent: budget ? Math.round((ledger.spent_usd + ledger.held_usd) / budget * 1000) / 10 : null,
    settled_requests: ledger.settled_requests, settled_calls: ledger.settled_calls,
    models: ledger.models,
    legacy_devices: ledger.legacy_devices.map((device) => ({ ...device, created_at: iso(device.created_at) })),
    // Budget notices need the owner's address (set whenever this page works) and a mail sender.
    notices_configured: ctx.mailer !== null,
  };
}

function limitValue(value: unknown, integer: boolean, max: number): number | null | undefined {
  if (value === null || value === undefined || value === "") return null;
  const number = typeof value === "number" ? value : Number.NaN;
  return Number.isFinite(number) && number >= 0 && number <= max && (!integer || Number.isInteger(number)) ? number : undefined;
}

async function adminChange(request: Request, ctx: CloudContext, cfg: AuthConfig) {
  const body = await readObject(request, AUTH.bodyBytes);
  const email = normalizeEmail(body?.email);
  if (!email) return fail(400, "email_invalid");
  if (body!.action === "allow") {
    const previous = await ctx.auth.allow(email, ctx.now);
    // `notified` only when there was something to tell: whether the mail went out.
    return json(200, { email, state: "allowed", ...(previous !== "allowed" && email !== cfg.owner ? { notified: await notifyAllowed(ctx, email) } : {}) });
  }
  if (body!.action === "revoke") {
    if (email === cfg.owner) return fail(400, "owner_cannot_be_revoked");
    await ctx.auth.revoke(email, ctx.now);
    return json(200, { email, state: "revoked" });
  }
  if (body!.action === "decline") {
    const { request } = body!;
    if (request !== "pc" && request !== "web") return fail(400, "action_invalid");
    const state = await ctx.auth.decline(email, request, ctx.now);
    return state ? json(200, { email, state }) : fail(409, "request_not_found");
  }
  if (body!.action === "restore") {
    const state = await ctx.auth.restore(email);
    if (!state) return fail(409, "not_revoked");
    // A declined request only waits again; there is nothing to tell the person yet.
    return json(200, { email, state, ...(state === "allowed" ? { notified: await notifyAllowed(ctx, email) } : {}) });
  }
  if (body!.action === "limits") {
    const gpu = limitValue(body!.gpu_seconds_month, true, 100_000_000);
    const usd = limitValue(body!.proposal_usd_month, false, 10_000);
    if (gpu === undefined || usd === undefined) return fail(400, "limits_invalid");
    if (!(await ctx.auth.setLimits(email, gpu, usd))) return fail(404, "user_not_found");
    return json(200, { email, limits: userLimits(ctx.env, { gpu_seconds_month: gpu, proposal_usd_month: usd }) });
  }
  return fail(400, "action_invalid");
}

/** How names are compared: letter width, case, spaces and signs that show nothing do not make another lab. */
const plainName = (name: string) => name.normalize("NFKC").replace(/[\s\p{Default_Ignorable_Code_Point}]+/gu, "").toLowerCase();

/** The labs in use that have the name, one that is spelt exactly so first. Two labs may have one name. */
const labsNamed = (labs: LabListing[], name: string) => labs.filter((lab) => lab.state === "active" && plainName(lab.name) === plainName(name))
  .sort((a, b) => Number(b.name === name) - Number(a.name === name));
const idsOf = (labs: { id: string }[]) => labs.map((lab) => lab.id).sort().join(",");

/** Who waits for the Web service, each with the name they gave and the labs in use that have it already. */
async function webRequests(ctx: CloudContext, labs: LabListing[]) {
  return (await ctx.auth.listWaiting()).map((person) => ({ ...person, same: labsNamed(labs, person.lab) }));
}

async function adminLabs(ctx: CloudContext) {
  const period = month(ctx.now);
  const labs = await ctx.auth.listLabs(period), waiting = await webRequests(ctx, labs);
  return json(200, {
    month: period,
    labs: labs.map((lab) => ({
      ...lab, created_at: iso(lab.created_at), members: lab.members.map((member) => ({ ...member, joined_at: iso(member.joined_at) })),
    })),
    waiting: waiting.map(({ email, lab, same, requested_at }) => ({ email, lab, same_labs: same.map(({ id }) => id), requested_at: iso(requested_at) })),
  });
}

/**
 * 1 to 80 characters, counted as the database does, on one line, with a letter or a digit that can be seen. The name comes from
 * anyone who asks for access and goes into mails and onto the owner's page: no control or format characters, which could reorder
 * the text around it, and no web address.
 */
export function labName(value: unknown): string | null {
  const name = typeof value === "string" ? value.trim() : "", { length } = [...name];
  return length <= 80 && /[\p{L}\p{N}]/u.test(plainName(name)) && !/[\p{Cc}\p{Cf}\u2028\u2029]|:\/\/|www\./iu.test(name) ? name : null;
}

/** The name in a mail. A mail program makes a link of "example.com"; the invisible sign after each dot keeps it a name. */
export const mailedName = (name: string) => name.replaceAll(".", ".\u2060");

/** Puts the person in the lab, a new one of that name when it has no number yet, and tells them. */
async function putInLab(ctx: CloudContext, cfg: AuthConfig, lab: { id?: string; name: string }, email: string): Promise<{ error: string } | { lab: string; notified: boolean }> {
  if ((await currentUser(ctx, cfg, email))?.state === "revoked") return { error: "user_revoked" };
  const id = lab.id ?? crypto.randomUUID();
  if (!(await ctx.auth.joinLab(id, email, ctx.now, lab.id ? undefined : lab.name))) return { error: "already_in_lab" };
  return { lab: id, notified: await notifyLabMember(ctx, email, lab.name) };
}

async function adminLabChange(request: Request, ctx: CloudContext, cfg: AuthConfig) {
  const body = await readObject(request, AUTH.bodyBytes) ?? {};
  const { action } = body, name = labName(body.name), email = normalizeEmail(body.email);
  const join = async (lab: { id?: string; name: string }, person: string) => {
    const joined = await putInLab(ctx, cfg, lab, person);
    return "error" in joined ? fail(409, joined.error) : json(200, joined);
  };
  if (action === "create") {
    if (!name) return fail(400, "name_invalid");
    if (!email) return fail(400, "email_invalid");
    // `same`: the labs of that name that the owner was shown. One that came since then may be the person's.
    const { same } = body;
    if (same !== undefined && (!Array.isArray(same) || idsOf(same.map((id) => ({ id: String(id) }))) !== idsOf(labsNamed(await ctx.auth.listLabs(month(ctx.now)), name)))) {
      return fail(409, "name_taken");
    }
    return join({ name }, email);
  }
  const lab = typeof body.lab === "string" ? await ctx.auth.lab(body.lab) : null;
  if (!lab) return fail(404, "lab_not_found");
  if (action === "add_member") {
    if (!email) return fail(400, "email_invalid");
    // Nobody can sign in to it: the mail would not be true, and the person could join no other lab.
    return lab.state === "closed" ? fail(409, "lab_closed") : join(lab, email);
  }
  if (action === "remove_member") {
    if (!email) return fail(400, "email_invalid");
    const left = await ctx.auth.leaveLab(lab.id, email, ctx.now);
    if (left !== "ok") return fail(left === "last_owner" ? 409 : 404, left);
  } else if (action === "representative") {
    if (!email) return fail(400, "email_invalid");
    // The lab would be left without anyone who can sign in and look after it.
    if ((await currentUser(ctx, cfg, email))?.state === "revoked") return fail(409, "user_revoked");
    if (!(await ctx.auth.setRepresentative(lab.id, email))) return fail(404, "member_not_found");
  } else if (action === "rename") {
    if (!name) return fail(400, "name_invalid");
    await ctx.auth.renameLab(lab.id, name);
  } else if (action === "limits") {
    // An omitted value is a mistake of the caller; null or "" is the default.
    const limit = body.limit_usd === undefined ? undefined : limitValue(body.limit_usd, false, 10_000);
    if (limit === undefined) return fail(400, "limits_invalid");
    await ctx.auth.setLabLimit(lab.id, limit);
  } else if (action === "close") await ctx.auth.closeLab(lab.id, ctx.now);
  else if (action === "reopen") await ctx.auth.reopenLab(lab.id);
  else return fail(400, "action_invalid");
  return json(200, { lab: lab.id });
}

/** The page behind the link in the owner's mail. Opening it only shows the request: mail scanners that follow links cannot approve. */
async function approvePage(request: Request, url: URL, ctx: CloudContext, cfg: AuthConfig) {
  const form = request.method === "POST" ? new URLSearchParams(await boundedText(request.body, AUTH.bodyBytes) ?? "") : null;
  const value = (form ?? url.searchParams).get("t"), link = await readApprovalToken(cfg, value, ctx.now);
  const invalid = () => messagePage(400, "リンクが無効です", "このリンクは期限切れか、すでに使われています。管理ページで確認してください。");
  if (!link || !(await ctx.auth.approvalLinkUsable(link.hash, ctx.now))) return invalid();
  const { email } = link, use = async () => await ctx.auth.useApprovalLink(link.hash, ctx.now) === email;
  const done = () => messagePage(409, "処理済みの申請です", `${email} の申請は、すでに処理されています。管理ページで確認してください。`);
  const approved = (notified: boolean) => messagePage(200, "承認しました",
    `${email} は、Cytellect を使えるようになりました。\n${notified ? "本人にメールで知らせました。" : "本人へのメールは送れませんでした。直接お知らせください。"}`);
  const ask = (status: number, text: string, shown: Record<string, string>, ...buttons: MessageButton[]) =>
    messagePage(status, "利用の承認", text, { action: "/v1/admin/approve", about: email, fields: { t: value!, ...shown }, buttons });
  if (!link.web) {
    const user = await ctx.auth.user(email);
    if (user?.state !== "pending" || user.requested_at === null) return done();
    if (!form) return ask(200, "PC 版で、細胞の検出（GPU）と解析の提案（AI）を使えるようになります。承認すると、本人にメールで知らせます。", {}, { label: "承認", main: true });
    if (!(await use())) return invalid();
    return await ctx.auth.allowRequest(email, ctx.now) ? approved(await notifyAllowed(ctx, email)) : done();
  }
  const person = (await webRequests(ctx, await ctx.auth.listLabs(month(ctx.now)))).find((item) => item.email === email);
  if (!person) return done();
  const { same } = person, shown = { name: person.lab, same: idsOf(same) };
  const question = (status: number, before = "") => {
    if (!same.length) return ask(status, `${before}${person.lab}（新しく登録）\n承認すると、本人にメールで知らせます。`, shown, { label: "承認", main: true });
    const titled = (lab: LabListing) => `（代表：${lab.members.find((member) => member.role === "owner")?.email ?? "なし"}）`, one = same.length === 1;
    return ask(status, `${before}${one ? same[0].name : person.lab}\n同じ名前の研究室が、もうあります${one ? titled(same[0]) : ""}。加えると、${one ? "この" : "その"}研究室の画像と結果を見られます。`,
      shown, ...same.map((lab) => ({ label: one ? "この研究室に加える" : `${lab.name}${titled(lab)}に加える`, lab: lab.id, main: one })), { label: "別の研究室として登録" });
  };
  if (!form) return question(200);
  // Approves what the page showed, and nothing else: the request or the labs may have changed while it was open.
  const lab = form.get("lab") || null, chosen = same.find((item) => item.id === lab);
  if (form.get("name") !== shown.name || form.get("same") !== shown.same || (lab && !chosen)) {
    return question(409, "ページを開いた後に、内容が変わりました。もう一度確かめてください。\n");
  }
  if (!(await use())) return invalid();
  const joined = await putInLab(ctx, cfg, chosen ?? { name: person.lab }, email);
  return "error" in joined ? done() : approved(joined.notified);
}

async function admin(request: Request, url: URL, ctx: CloudContext, cfg: AuthConfig, viaAccess: boolean) {
  const path = url.pathname, method = request.method;
  // Signing in through Access replaces the e-mail code session entirely, for every method.
  if (viaAccess && path.startsWith("/v1/admin/session/")) return fail(404, "not_found");
  if (path === "/v1/admin/approve" && (method === "GET" || method === "POST")) return approvePage(request, url, ctx, cfg);
  if (path === "/v1/admin/users" && method === "GET") {
    return await adminEmail(request, ctx, cfg, viaAccess) ? adminUsers(ctx, cfg) : fail(401, "auth_required");
  }
  if (path === "/v1/admin/labs" && method === "GET") {
    return await adminEmail(request, ctx, cfg, viaAccess) ? adminLabs(ctx) : fail(401, "auth_required");
  }
  if (method !== "POST") return fail(405, "method_not_allowed");
  if (!sameOriginJson(request, url)) return fail(403, "forbidden");
  if (path === "/v1/admin/session/code") {
    const body = await readObject(request, AUTH.bodyBytes);
    const email = normalizeEmail(body?.email);
    if (!email) return fail(400, "email_invalid");
    const blocked = await limited(ctx, cfg, RATE.adminIp, clientIp(request));
    if (blocked) return blocked;
    // The same answer for every address, except that during the owner's resend
    // interval the owner's address alone gets 429. A code is sent to the owner only.
    const waiting = email === cfg.owner ? await resendWait(ctx, email, "admin") : null;
    if (waiting) return waiting;
    const failed = email === cfg.owner ? await sendCode(ctx, cfg, email, "admin") : null;
    return failed ?? json(200, { state: "code_sent", retry_after_seconds: AUTH.codeResend / SECOND });
  }
  if (path === "/v1/admin/session/verify") {
    const blocked = await limited(ctx, cfg, RATE.adminVerifyIp, clientIp(request));
    if (blocked) return blocked;
    const body = await readObject(request, AUTH.bodyBytes);
    const email = normalizeEmail(body?.email);
    if (!email) return fail(400, "email_invalid");
    const failed = await verifyCode(ctx, cfg, email, body!.code, "admin");
    if (failed) return failed;
    if (email !== cfg.owner) return fail(403, "forbidden");
    const session = token();
    await ctx.auth.addAdminSession(await sha256(session), email, ctx.now + AUTH.adminSessionTtl);
    return noContent({
      "set-cookie": `${ADMIN_COOKIE}=${session}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=${AUTH.adminSessionTtl / SECOND}`,
    });
  }
  if (path === "/v1/admin/session/logout") {
    const value = cookie(request, ADMIN_COOKIE);
    if (value) await ctx.auth.removeAdminSession(await sha256(value), ctx.now);
    return noContent({ "set-cookie": `${ADMIN_COOKIE}=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0` });
  }
  if (path === "/v1/admin/users") {
    return await adminEmail(request, ctx, cfg, viaAccess) ? adminChange(request, ctx, cfg) : fail(401, "auth_required");
  }
  if (path === "/v1/admin/labs") {
    return await adminEmail(request, ctx, cfg, viaAccess) ? adminLabChange(request, ctx, cfg) : fail(401, "auth_required");
  }
  return fail(404, "not_found");
}

/** True for paths served by this module. */
export function isCloudPath(path: string) {
  return path === "/admin" || path.startsWith("/v1/auth/") || path === GPU_PREFIX || path.startsWith(`${GPU_PREFIX}/`)
    || (path.startsWith("/v1/admin/") && path !== "/v1/admin/invitations");
}

export async function handleCloud(request: Request, ctx: CloudContext): Promise<Response> {
  const url = new URL(request.url);
  const path = url.pathname, method = request.method;
  if (path === GPU_PREFIX || path.startsWith(`${GPU_PREFIX}/`)) return gateway(request, url, ctx);
  const cfg = authConfig(ctx.env);
  const refused = adminOriginRefusal(url, ctx.env);
  if (refused) return refused;
  const isAdmin = path === "/admin" || path.startsWith("/v1/admin/");
  // Every method on every admin path, the approval link included, passes this gate.
  const access = isAdmin ? adminAccess(ctx.env) : undefined;
  if (access === null) return fail(503, "access_config_invalid");
  if (access && cfg) {
    if (!(await accessOwner(request, access, cfg.owner, ctx.accessFetcher, ctx.now))) {
      // Pages a browser opens (the admin page and the approval link) answer with a page.
      return path === "/admin" || path === "/v1/admin/approve"
        ? messagePage(403, "サインインが必要です", "管理ページと承認のリンクは、オーナーが Cloudflare Access でサインインしたときだけ開けます。")
        : fail(401, "auth_required");
    }
  }
  if (path === "/admin") {
    if (method !== "GET") return fail(405, "method_not_allowed");
    return cfg ? adminPage(Boolean(access)) : messagePage(503, "管理ページは準備中です", "オーナーのメールアドレスと署名用の鍵が設定されていません。");
  }
  if (!cfg) return fail(503, "auth_unavailable");
  // Reaching here with Access configured means the gate above verified the owner.
  if (path.startsWith("/v1/admin/")) return admin(request, url, ctx, cfg, Boolean(access));
  const routes: Record<string, [string, () => Promise<Response>]> = {
    "/v1/auth/code": ["POST", () => authCode(request, ctx, cfg, url.origin)],
    "/v1/auth/verify": ["POST", () => authVerify(request, ctx, cfg)],
    "/v1/auth/status": ["GET", () => authStatus(request, ctx)],
    "/v1/auth/request": ["POST", () => authRequest(request, ctx, cfg)],
    "/v1/auth/logout": ["POST", () => authLogout(request, ctx)],
  };
  const route = routes[path];
  if (!route) return fail(404, "not_found");
  return route[0] === method ? route[1]() : fail(405, "method_not_allowed");
}
