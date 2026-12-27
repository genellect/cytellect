/**
 * Sign-in of the Web service: e-mail codes, browser sessions and the identity statement for the hosted API.
 * Reached only through the named entrypoint WebSessions (web-entrypoint.ts), never by a public route.
 *
 * The codes and their limits are those of the PC login (cloud.ts), on the same counters: using both logins gives an
 * address no more codes and a client no more requests. Wrong codes are counted for each login apart, as for the admin
 * page, so guessing at one does not lock the other. What differs is who may sign in: a current member of an active
 * lab, whatever the PC edition's own approval says. Addresses, codes and sessions are never logged.
 */
import type { LabMember } from "./auth-store";
import {
  AUTH, DAY, RATE, adminOrigin, approvalToken, authConfig, currentUser, ipBucket, labName, limited, mailedName, normalizeEmail, resendWait, sendCode, verifyCode,
  type AuthConfig, type CloudContext,
} from "./cloud";
import { sha256, token } from "./http";
import { readSigningKey, signIdentity } from "./identity";

export interface WebContext extends CloudContext {
  /** WEB_ENVIRONMENT and IDENTITY_SIGNING_KEY as configured. */
  environment: string | undefined;
  signingKey: string | undefined;
}
/** The browser's address (cf-connecting-ip), as the entry Worker received it. */
export interface WebClient { ip: string }
export interface WebAnswer { status: number; body: Record<string, unknown> }
/** `session` is the value for the browser's cookie, present only after a successful sign-in. */
export interface WebSignIn extends WebAnswer { session?: string }
export type WebIdentity = { statement: string; expires_at: number } | { detail: string };

const SESSION = /^[A-Za-z0-9_-]{43}$/;

const answer = (body: Record<string, unknown>): WebAnswer => ({ status: 200, body });
const refuse = (status: number, detail: string, extra: Record<string, unknown> = {}): WebAnswer => ({ status, body: { detail, ...extra } });

/** The PC login's refusals under the names of its account screen, so both screens can use the same messages. */
const REFUSALS: Record<string, [number, string]> = {
  rate_limited: [429, "account_rate_limited"],
  code_invalid: [400, "account_code_invalid"],
  code_expired: [400, "account_code_expired"],
  too_many_attempts: [400, "account_code_attempts_exhausted"],
  mail_failed: [502, "account_mail_failed"],
};
/** Not configured, the mail sender included. */
const CLOSED: [number, string] = [503, "account_cloud_unavailable"];

/** `retry_after_seconds` and `attempts_left` pass unchanged. */
async function refusal(response: Response): Promise<WebAnswer> {
  const { error, ...extra } = await response.json() as { error: string };
  return refuse(...REFUSALS[error] ?? CLOSED, extra);
}

const environmentOf = ({ environment }: WebContext) =>
  environment === "staging" || environment === "production" ? environment : null;

const clientIp = (client: WebClient) => ipBucket(client.ip || "unknown");

const signedIn = (member: LabMember, environment: string) => answer({
  state: "allowed", user: member.user_id, email: member.email, role: member.role, lab: { id: member.lab_id, name: member.lab_name }, environment,
});

/** For a member of a lab that the owner has closed: stopped like a revoked person, not one who asks to be let in. */
const LAB_CLOSED = { state: "revoked" };

/** Tells the owner of a request for the Web service, with a link that approves it; again only once that link has expired. */
async function notifyWebRequest(ctx: WebContext, cfg: AuthConfig, email: string, lab: string) {
  if (!ctx.mailer || !(await ctx.auth.claimWebNotice(email, ctx.now, ctx.now - AUTH.approvalTtl))) return;
  const origin = adminOrigin(ctx.env);
  try {
    if (await limited(ctx, cfg, RATE.ownerNotices, "all")) throw new Error("owner_notices_used_up");
    const link = origin && `${origin}/v1/admin/approve?t=${encodeURIComponent(await approvalToken(ctx, cfg, email, "web"))}`;
    await ctx.mailer.send({
      to: cfg.owner,
      subject: "Cytellect の Web アプリの利用申請",
      text: `${email} から、Web アプリの利用申請がありました。\n申請した人が書いた研究室の名前: ${mailedName(lab)}\n\n`
        + (link ? `承認する場合は、次のリンクを開いて「承認」を押してください（7 日間、1 回だけ有効）。\n${link}\n\n管理ページ: ${origin}/admin\n`
          : "管理ページの「承認待ち」で、「承認」を押してください。\n"),
    });
  } catch {
    // The request stays recorded, and the person's next one tries again, as for the PC login.
    await ctx.auth.releaseWebNotice(email);
  }
}

export async function webCode(ctx: WebContext, input: { email?: unknown; lab?: unknown }, client: WebClient): Promise<WebAnswer> {
  const cfg = authConfig(ctx.env);
  if (!cfg || !environmentOf(ctx)) return refuse(...CLOSED);
  const email = normalizeEmail(input.email);
  if (!email) return refuse(422, "account_email_invalid");
  // The PC login's order: every request counts against the client, one during the resend interval not against the address.
  const limit = await limited(ctx, cfg, RATE.codeIp, clientIp(client))
    ?? await resendWait(ctx, email, "web")
    ?? await limited(ctx, cfg, RATE.codeEmail, email);
  if (limit) return refusal(limit);
  await ctx.auth.pruneRateLimits(ctx.now - 2 * DAY);
  const user = await currentUser(ctx, cfg, email);
  if (user?.state === "revoked") return answer({ state: "revoked" });
  if (!(await ctx.auth.labMember(email))) {
    if (await ctx.auth.inLab(email)) return answer(LAB_CLOSED);
    // Never a code. Who has not asked yet is asked for the name of their lab first, and until then nothing is recorded. The
    // request is recorded, and the owner told, once; the PC edition's approval stays as it is.
    let lab = user?.web_requested_lab;
    if (!lab) {
      if (input.lab === undefined) return answer({ state: "lab_required", email });
      const name = labName(input.lab);
      if (!name) return refuse(422, "account_lab_invalid");
      lab = await ctx.auth.requestWeb(email, name, ctx.now);
    }
    await notifyWebRequest(ctx, cfg, email, lab);
    return answer({ state: "pending_approval", email });
  }
  const failed = await sendCode(ctx, cfg, email, "web");
  return failed ? refusal(failed) : answer({ state: "code_sent", email, retry_after_seconds: AUTH.codeResend / 1000 });
}

export async function webVerify(ctx: WebContext, input: { email?: unknown; code?: unknown }, client: WebClient): Promise<WebSignIn> {
  const cfg = authConfig(ctx.env), environment = environmentOf(ctx);
  if (!cfg || !environment) return refuse(...CLOSED);
  const limit = await limited(ctx, cfg, RATE.verifyIp, clientIp(client));
  if (limit) return refusal(limit);
  const email = normalizeEmail(input.email);
  if (!email) return refuse(422, "account_email_invalid");
  const failed = await verifyCode(ctx, cfg, email, input.code, "web");
  if (failed) return refusal(failed);
  // The code was right, but access may have ended since it was sent: then the answers are those of webCode.
  const user = await currentUser(ctx, cfg, email);
  if (user?.state === "revoked") return answer({ state: "revoked" });
  const member = await ctx.auth.labMember(email);
  if (!member) return answer(await ctx.auth.inLab(email) ? LAB_CLOSED : { state: user?.web_requested_lab ? "pending_approval" : "lab_required", email });
  const session = token();
  await ctx.auth.addWebSession(await sha256(session), member.user_id, ctx.now, ctx.now + AUTH.deviceTtl);
  return { ...signedIn(member, environment), session };
}

/** The person and lab behind a session as they are now, or null. Like a PC login it lasts 90 days from its last use, recorded at most hourly. */
async function live(ctx: WebContext, session: string) {
  if (typeof session !== "string" || !SESSION.test(session)) return null;
  const hash = await sha256(session);
  const found = await ctx.auth.webSession(hash, ctx.now);
  if (found && ctx.now - found.last_used_at >= AUTH.deviceTouch) await ctx.auth.touchWebSession(hash, ctx.now, ctx.now + AUTH.deviceTtl);
  return found;
}

export async function webMe(ctx: WebContext, session: string): Promise<WebAnswer> {
  const environment = environmentOf(ctx);
  // Not a 401: a missing setting must not end the browser's session.
  if (!environment) return refuse(...CLOSED);
  const found = await live(ctx, session);
  return found ? signedIn(found, environment) : refuse(401, "session_required");
}

export async function webLogout(ctx: WebContext, session: string): Promise<WebAnswer> {
  if (typeof session === "string" && SESSION.test(session)) await ctx.auth.removeWebSession(await sha256(session));
  return { status: 204, body: {} };
}

/** Whoever knows only the hash of a session cannot use it; they can end it. */
export async function webEnd(ctx: WebContext, hash: string): Promise<void> {
  if (typeof hash === "string" && /^[0-9a-f]{64}$/.test(hash)) await ctx.auth.removeWebSession(hash);
}

export async function webIdentity(ctx: WebContext, session: string): Promise<WebIdentity> {
  const environment = environmentOf(ctx), signer = await readSigningKey(ctx.signingKey);
  if (!environment || !signer) return { detail: "account_cloud_unavailable" };
  const found = await live(ctx, session);
  if (!found) return { detail: "session_required" };
  return signIdentity(signer, environment, { user: found.user_id, lab: found.lab_id, role: found.role }, ctx.now);
}
