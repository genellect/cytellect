/**
 * The sign-in of the Web service with Google (OpenID Connect, authorization code with PKCE). Reached only through the named
 * entrypoint WebSessions, like the rest of the Web service's sign-in (web-sessions.ts).
 *
 * The entry Worker keeps `state`, `nonce` and the PKCE verifier in a cookie of the browser that began, and compares `state`
 * when Google sends it back; this file does the rest. Google's `sub` tells who somebody is. The address is used once, to find
 * the person whom the owner has registered under it, and only where Google itself answers for the address.
 *
 * Whoever is not registered leaves no trace here: no row, no mail, no log.
 */
import { rs256Claims, type TokenRules } from "./access";
import { AUTH, RATE, authConfig, ipBucket, limited, normalizeEmail, type CloudEnv } from "./cloud";
import { base64url, sha256, token } from "./http";
import type { WebClient, WebContext } from "./web-sessions";

export interface GoogleEnv {
  GOOGLE_LOGIN_CLIENT_ID?: string;
  /** Secret. */
  GOOGLE_LOGIN_CLIENT_SECRET?: string;
  /** Local runs and browser tests only: a stand-in for Google on this computer. Any other address is ignored. */
  GOOGLE_LOGIN_STAND_IN?: string;
}
export interface GoogleContext extends WebContext {
  env: CloudEnv & GoogleEnv;
  /** Asks Google (tests substitute a fake). */
  googleFetcher: typeof fetch;
}

const LOCAL = /^http:\/\/(?:127\.0\.0\.1|localhost):\d{1,5}$/;
export const CALLBACK = "/v1/auth/web/google/callback";

interface Google { client: string; secret: string; redirect: string; authorize: string; token: string; rules: TokenRules }
/** Null while the sign-in is not configured. */
function google(env: GoogleContext["env"]): Google | null {
  const client = env.GOOGLE_LOGIN_CLIENT_ID?.trim() ?? "", secret = env.GOOGLE_LOGIN_CLIENT_SECRET ?? "", app = env.WEB_APP_ORIGIN?.trim() ?? "";
  if (!client || !secret || !(LOCAL.test(app) || /^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)+$/.test(app))) return null;
  const local = LOCAL.test(app) && LOCAL.test(env.GOOGLE_LOGIN_STAND_IN ?? "") ? env.GOOGLE_LOGIN_STAND_IN! : null;
  return {
    client, secret, redirect: `${app}${CALLBACK}`,
    ...(local ? { authorize: `${local}/authorize`, token: `${local}/token`, rules: { issuers: [local], audience: client, keys: `${local}/keys` } }
      : {
        authorize: "https://accounts.google.com/o/oauth2/v2/auth", token: "https://oauth2.googleapis.com/token",
        rules: { issuers: ["https://accounts.google.com", "accounts.google.com"], audience: client, keys: "https://www.googleapis.com/oauth2/v3/certs" },
      }),
  };
}

/** What the browser that began keeps until it comes back. */
export interface GoogleAttempt { state: string; nonce: string; verifier: string }
export type GoogleStart = { address: string; attempt: GoogleAttempt } | { failed: string };
export async function googleStart(ctx: GoogleContext): Promise<GoogleStart> {
  const to = google(ctx.env);
  if (!to || !authConfig(ctx.env) || !ctx.environment) return { failed: "account_cloud_unavailable" };
  const attempt = { state: token(), nonce: token(), verifier: token() };
  const challenge = base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(attempt.verifier))));
  return {
    attempt,
    address: `${to.authorize}?${new URLSearchParams({
      client_id: to.client, redirect_uri: to.redirect, response_type: "code", scope: "openid email",
      state: attempt.state, nonce: attempt.nonce, code_challenge: challenge, code_challenge_method: "S256",
      // Asked each time: on a shared computer Google would let the person before in again without a question.
      prompt: "select_account",
    })}`,
  };
}

/** Exchanges the code for Google's ID token. Null for a code that Google does not take; throws when Google cannot be asked. */
async function exchange(to: Google, code: string, verifier: string, fetcher: typeof fetch): Promise<string | null> {
  const answer = await fetcher(to.token, {
    method: "POST", redirect: "manual", signal: AbortSignal.timeout(10_000), headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ grant_type: "authorization_code", code, code_verifier: verifier, client_id: to.client, client_secret: to.secret, redirect_uri: to.redirect }).toString(),
  });
  if (answer.status >= 500) { await answer.body?.cancel(); throw new Error("google_unavailable"); }
  const { id_token: value } = await answer.json() as { id_token?: unknown };
  return answer.status === 200 && typeof value === "string" ? value : null;
}

/** Whether Google itself answers for the address: its own mail, or an organization's that it manages. Elsewhere the address was
 * confirmed once, and may belong to somebody else by now. */
const answersFor = (email: string, claims: Record<string, unknown>) =>
  claims.email_verified === true && (email.endsWith("@gmail.com") || (typeof claims.hd === "string" && claims.hd !== ""));

/** `unknown`: the address of an account that is not registered, for the screen alone. */
export type GoogleFinish = { session: string } | { unknown: string } | { failed: string };
export async function googleFinish(ctx: GoogleContext, input: { code: string; nonce: string; verifier: string }, client: WebClient): Promise<GoogleFinish> {
  const to = google(ctx.env), cfg = authConfig(ctx.env);
  if (!to || !cfg || !ctx.environment) return { failed: "account_cloud_unavailable" };
  if (await limited(ctx, cfg, RATE.googleIp, ipBucket(client.ip || "unknown"))) return { failed: "account_rate_limited" };
  let claims: Record<string, unknown> | null;
  try {
    const value = await exchange(to, input.code, input.verifier, ctx.googleFetcher);
    claims = value === null ? null : await rs256Claims(value, to.rules, ctx.googleFetcher, ctx.now);
  } catch {
    return { failed: "account_cloud_unavailable" };
  }
  const subject = claims?.sub;
  if (!claims || !input.nonce || claims.nonce !== input.nonce || typeof subject !== "string" || !subject || subject.length > 255) return { failed: "sign_in_failed" };
  const email = normalizeEmail(claims.email);
  let member = await ctx.auth.identityMember(subject);
  if (!member && email && answersFor(email, claims)) {
    await ctx.auth.linkIdentity(subject, email, ctx.now);
    member = await ctx.auth.identityMember(subject);
  }
  if (!member) return { unknown: email ?? "" };
  const session = token();
  await ctx.auth.addWebSession(await sha256(session), member.user_id, ctx.now, ctx.now + AUTH.deviceTtl);
  return { session };
}
