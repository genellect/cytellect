/**
 * The sign-in of the Web service: what its screens ask of `/v1/auth/web/*` on their own address, the text for each failure,
 * and where a sign-in leads. The session itself is a cookie that no script can read. It loads neither the analysis client
 * (`api.ts`) nor anything of the PC edition's account, so the first screen opens quickly on a phone too.
 */
import {createContext, useEffect, useState} from "react";
import {cloudMessage} from "./cloud-messages";

export type Role = "owner" | "admin" | "member";
export type WebAccount = {state: "allowed"; email: string; role: Role; lab: {id: string; name: string}; environment: "staging" | "production"};
/** What follows an address or a number. */
export type SignInAnswer = WebAccount | {state: "code_sent"; email: string; retry_after_seconds: number}
  | {state: "lab_required" | "pending_approval"; email: string} | {state: "revoked"};

export class SignInError extends Error {
  constructor(public code: string, public status: number, public retryAfterSeconds?: number, public attemptsLeft?: number) {super(code);}
}
/** No answer, or one that is not the service's, such as the page of a network that asks for its own sign-in first. */
const UNREACHABLE = "api_unreachable";

async function ask<T>(name: "me" | "code" | "verify" | "logout", body?: unknown): Promise<T> {
  let response: Response, answer: Record<string, unknown> | null = null;
  try {
    response = await fetch(`/v1/auth/web/${name}`, {cache: "no-store", ...(name === "me" ? {}
      : {method: "POST", headers: {"Content-Type": "application/json", "X-Cytellect-Request": "1"}, body: JSON.stringify(body ?? {})})});
    if (response.status === 204) return undefined as T;
    answer = await response.json() as Record<string, unknown> | null;
  } catch {throw new SignInError(UNREACHABLE, 0);}
  if (response.ok && typeof answer?.state === "string") return answer as T;
  if (response.ok || typeof answer?.detail !== "string") throw new SignInError(UNREACHABLE, response.status);
  const number = (value: unknown) => typeof value === "number" ? value : undefined;
  throw new SignInError(answer.detail, response.status, number(answer.retry_after_seconds), number(answer.attempts_left));
}

/** A number is sent again after a minute at the earliest. An address that is asked for sooner is refused for the rest of it. */
const RESEND_SECONDS = 60;
export const webAccount = {
  me: () => ask<WebAccount>("me"),
  /** Asks for a number. One that was sent to the address less than a minute ago is as good. */
  async code(email: string): Promise<SignInAnswer> {
    try {return await ask<SignInAnswer>("code", {email});}
    catch (error) {
      if (!(error instanceof SignInError && error.code === "account_rate_limited" && (error.retryAfterSeconds ?? Infinity) <= RESEND_SECONDS)) throw error;
      return {state: "code_sent", email, retry_after_seconds: error.retryAfterSeconds!};
    }
  },
  /** Asks the owner of the service to let someone in for the first time, with the name of their laboratory. */
  apply: (email: string, lab: string) => ask<SignInAnswer>("code", {email, lab}),
  verify: (email: string, code: string) => ask<SignInAnswer>("verify", {email, code}),
  logout: () => ask<void>("logout"),
};

/** An address as it was meant: a Japanese keyboard also writes ＠ and full-width letters. */
export const readEmail = (typed: string) => typed.normalize("NFKC").trim().toLowerCase();
/** The number in what was typed or pasted: full-width digits, spaces between them, or the whole line of the mail. */
export function readNumber(typed: string): string {
  const text = typed.normalize("NFKC");
  return /(?:^|\D)(\d{6})(?!\d)/.exec(text)?.[1] ?? text.replace(/\D/g, "").slice(0, 6);
}

const waitText = (seconds: number) => seconds < 120 ? `約 ${Math.max(1, Math.ceil(seconds))} 秒後`
  : seconds < 3600 ? `約 ${Math.ceil(seconds / 60)} 分後` : `約 ${Math.ceil(seconds / 3600)} 時間後`;
const MESSAGES: Record<string, string> = {
  account_email_invalid: "メールアドレスを確認してください。例：name@example.ac.jp",
  account_lab_invalid: "研究室の名前を確認してください。80 文字までです。",
  account_code_format_invalid: "6 桁の番号を入力してください。",
  account_code_expired: "番号の期限が切れました。もう一度送ってください。",
  account_code_attempts_exhausted: "まちがいが続いたため、この番号は使えません。もう一度送ってください。",
  account_mail_failed: "メールを送れませんでした。少し待ってから、もう一度試してください。",
  account_cloud_unavailable: "ログインを一時的に受け付けていません。少し待ってから、もう一度試してください。",
};
export function signInMessage(error: unknown): string {
  if (!(error instanceof SignInError)) return signInMessage(new SignInError(UNREACHABLE, 0));
  if (error.code === "account_rate_limited") return `続けて試した回数が上限に達しました。${waitText(error.retryAfterSeconds ?? RESEND_SECONDS)}に、もう一度試してください。`;
  if (error.code === "account_code_invalid") return `番号が違います。${error.attemptsLeft === undefined ? "" : `あと ${error.attemptsLeft} 回試せます。`}`;
  return MESSAGES[error.code] ?? cloudMessage(error.code) ?? "処理できませんでした。もう一度試してください。";
}
/** The number can no longer be used: only a new one helps. */
export const numberIsVoid = (error: unknown) =>
  error instanceof SignInError && (error.code === "account_code_expired" || error.code === "account_code_attempts_exhausted");

/** Where a sign-in leads: a path of this address as it was asked for. Anything else, and the sign-in itself, is the start. */
export const nextPath = (value: string | null) => value && /^\/(?![/\\])\S*$/.test(value) && !value.startsWith("/login") ? value : "/";
/** A screen that leads back to `here`, the sign-in or the account. */
export const withReturn = (screen: "/login/" | "/account/", here: string) => `${screen}?next=${encodeURIComponent(here)}`;
/** The `next` of the address that is open. */
export const requestedPath = () => nextPath(new URLSearchParams(window.location.search).get("next"));

/** The address a number was sent to, kept in this tab for as long as the number is good for (10 minutes): a phone may load
 * the page anew when its reader comes back from the mail. `again`: when another number can be sent (ms since 1970). */
export type Sent = {email: string; again: number};
const SENT = "cytellect.sign-in.v1", SENT_MS = 10 * 60_000;
export function rememberSent(sent: Sent | null) {
  try {
    if (sent) window.sessionStorage.setItem(SENT, JSON.stringify(sent)); else window.sessionStorage.removeItem(SENT);
  } catch {} // Blocked storage: the page works as long as it stays open.
}
export function recallSent(now = Date.now()): Sent | null {
  try {
    const {email, again} = JSON.parse(window.sessionStorage.getItem(SENT) ?? "null") as Sent;
    return typeof email === "string" && again - RESEND_SECONDS * 1000 + SENT_MS > now ? {email, again} : null;
  } catch {return null;}
}

/** Who is signed in, for the screens inside the gate; null in the other editions. */
export const SignedIn = createContext<WebAccount | null>(null);
/** Who is signed in, asked once each time a screen opens. Someone who is not goes to the sign-in, which leads back here. */
export function useSignedIn() {
  const [account, setAccount] = useState<WebAccount | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    webAccount.me().then(value => {if (current) setAccount(value);}, (failure: unknown) => {
      if (!current) return;
      if (failure instanceof SignInError && failure.status === 401) window.location.replace(withReturn("/login/", window.location.pathname + window.location.search));
      else setError(signInMessage(failure));
    });
    return () => {current = false;};
  }, [attempt]);
  // 「戻る」 can bring back a page as it was left, with its images, after someone has signed out on a shared computer.
  useEffect(() => {
    const shown = (event: PageTransitionEvent) => {if (event.persisted) setAttempt(value => value + 1);};
    window.addEventListener("pageshow", shown);
    return () => window.removeEventListener("pageshow", shown);
  }, []);
  return {account, error, retry: () => {setError(""); setAttempt(value => value + 1);}};
}
