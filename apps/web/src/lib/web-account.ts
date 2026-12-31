/**
 * The sign-in of the Web service as its screens see it: who is signed in, the way to the sign-in and back, and the text for
 * each failure. The session itself is a cookie that no script can read. It loads neither the analysis client (`api.ts`) nor
 * anything of the PC edition's account, so the first screen opens quickly on a phone too.
 */
import {createContext, useEffect, useRef, useState} from "react";
import {flushSync} from "react-dom";
import {cloudMessage} from "./cloud-messages";
import {askedByHead} from "./unanswered";
import {closeForAll, forgetWork, noteAnswer, noteRefusal, onSessionChange, openFor, sessionTrouble, unknown} from "./web-session";

export type Role = "owner" | "admin" | "member";
export type WebAccount = {state: "allowed"; user: string; email: string; role: Role; lab: {id: string; name: string}; environment: "staging" | "production"};
/** One person in one laboratory. */
export const accountKey = ({user, lab}: Pick<WebAccount, "user" | "lab">) => `${user}.${lab.id}`;

export class SignInError extends Error {
  constructor(public code: string, public status: number) {super(code);}
}
/** No answer, or one that is not the service's, such as the page of a network that asks for its own sign-in first. */
const UNREACHABLE = "api_unreachable";
const ANSWER_MS = 15_000;

async function ask<T>(name: "me" | "logout"): Promise<T> {
  let response: Response, answer: Record<string, unknown> | null = null;
  try {
    response = await fetch(`/v1/auth/web/${name}`, {cache: "no-store", signal: AbortSignal.timeout(ANSWER_MS), ...(name === "me" ? {}
      : {method: "POST", headers: {"Content-Type": "application/json", "X-Cytellect-Request": "1"}, body: "{}"})});
    if (response.status === 204) return undefined as T;
    answer = await response.json() as Record<string, unknown> | null;
  } catch {throw new SignInError(UNREACHABLE, 0);}
  if (response.ok && typeof answer?.state === "string") return answer as T;
  throw new SignInError(!response.ok && typeof answer?.detail === "string" ? answer.detail : UNREACHABLE, response.status);
}

export const webAccount = {
  me: () => ask<WebAccount>("me"),
  /** Signs out here and in every other tab. */
  async logout() {await ask<void>("logout"); closeForAll();},
};

/**
 * The one part of the screens that knows how a person signs in: an address that the button opens. The service goes through
 * Google from there and returns either to `next`, signed in, or to `/login/` with the reason behind a `#`, which no server
 * and no log sees (contracts.md, 8.2).
 */
export const signInAddress = (next: string) => `/v1/auth/web/google/start?next=${encodeURIComponent(next)}`;
export type SignInReturn = {unknown: string} | {failed: string} | null;
export function readReturn(hash: string): SignInReturn {
  const given = new URLSearchParams(hash.replace(/^#/, "")), unknown = given.get("unknown"), failed = given.get("failed");
  // Shown as it is given, so only what an address of a mailbox can be.
  if (unknown !== null) return {unknown: /^[^\s@<>"]{1,64}@[a-z0-9.-]{1,189}$/i.test(unknown) ? unknown : ""};
  return failed === null || failed === "sign_in_cancelled" ? null : {failed};
}

const MESSAGES: Record<string, string> = {
  account_rate_limited: "続けて試した回数が上限に達しました。少し待ってから、もう一度試してください。",
  account_cloud_unavailable: "ログインを一時的に受け付けていません。少し待ってから、もう一度試してください。",
  cookies_blocked: "このブラウザーは Cookie を受け取らない設定です。ログインには Cookie が必要です。",
};
export function signInMessage(error: unknown): string {
  const code = error instanceof SignInError ? error.code : typeof error === "string" ? error : UNREACHABLE;
  return (Object.hasOwn(MESSAGES, code) ? MESSAGES[code] : undefined) ?? cloudMessage(code) ?? "ログインできませんでした。もう一度試してください。";
}

/** The end of a sign-in that began beside a screen whose session had ended: the tab has done its work there. */
export const SIGNED_IN = "/login/?done";
/** Where a sign-in leads: one of the screens that ask for it, on this address. Anything else is the start. */
export function nextPath(value: string | null): string {
  if (!value || !URL.canParse(value, window.location.origin)) return "/";
  const to = new URL(value, window.location.origin);
  if (to.origin !== window.location.origin) return "/";
  if (to.pathname + to.search === SIGNED_IN) return SIGNED_IN;
  if (to.pathname === "/workspace/") return `/workspace/${to.search}`;
  return to.pathname === "/account/" ? `/account/${to.search}` : "/";
}
/** A screen that leads back to `here`, the sign-in or the account. */
export const withReturn = (screen: "/login/" | "/account/", here: string) => `${screen}?next=${encodeURIComponent(here)}`;
/** The path that is open, and the `next` it was given. */
export const currentPath = () => window.location.pathname + window.location.search;
export const requestedPath = () => nextPath(new URLSearchParams(window.location.search).get("next"));

/** Who is signed in, for the screens inside the gate; null in the other editions. */
export const SignedIn = createContext<WebAccount | null>(null);

/**
 * Who is signed in, asked each time a screen opens or comes back into view. Whoever is not goes to the sign-in, which leads
 * back here. When somebody else is signed in now, or somebody has signed out, what is on the screen goes first: `account` is
 * null from then on. A session that has merely ended takes nothing away: the screen may hold work that is nowhere else yet.
 */
export function useSignedIn() {
  const [account, setAccount] = useState<WebAccount | null>(null);
  const [error, setError] = useState(""), [failures, setFailures] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const shown = useRef("");
  useEffect(() => {
    let current = true;
    /** Takes the screen away and opens another address in its place: 「戻る」 does not lead back to it. */
    const leave = (address: string) => {
      if (!current) return;
      current = false; shown.current = ""; unknown(); setAccount(null); setError("");
      window.location.replace(address);
    };
    const signIn = () => leave(withReturn("/login/", currentPath()));
    const check = (first: boolean) => askedByHead(webAccount.me).then(value => {
      if (!current) return;
      const key = accountKey(value);
      if (!first && key === shown.current) {noteAnswer(); return;}
      if (shown.current && key !== shown.current) {leave("/"); return;}
      shown.current = key; openFor(key); setAccount(value); setError("");
    }, (failure: unknown) => {
      if (!current) return;
      if (failure instanceof SignInError && failure.status === 401) {if (first) signIn(); else noteRefusal(401, "session_required");}
      // A screen that is open stays while the connection is gone: it is still the same person's.
      else if (first) {setError(signInMessage(failure)); setFailures(count => count + 1);}
    });
    void check(true);
    const visible = () => {if (document.visibilityState === "visible" && shown.current) void check(false);};
    document.addEventListener("visibilitychange", visible);
    const stop = onSessionChange(({who}) => {
      if (who === null) {forgetWork(); leave("/login/");}
      else if (shown.current && who !== shown.current) leave("/");
    });
    const troubled = sessionTrouble.subscribe(() => {if (sessionTrouble.get() === "other") leave("/");});
    return () => {current = false; stop(); troubled(); document.removeEventListener("visibilitychange", visible);};
  }, [attempt]);
  // 「戻る」 can bring back a page as it was left, after someone has signed out on a shared computer. It is put away out of
  // sight, and comes back empty: the screen fills only once the service has said who is signed in.
  useEffect(() => {
    const root = document.documentElement;
    const hidden = (event: PageTransitionEvent) => {if (event.persisted) root.style.visibility = "hidden";};
    const back = (event: PageTransitionEvent) => {
      if (event.persisted) {shown.current = ""; unknown(); flushSync(() => {setAccount(null); setError(""); setAttempt(value => value + 1);});}
      root.style.visibility = "";
    };
    window.addEventListener("pagehide", hidden); window.addEventListener("pageshow", back);
    return () => {window.removeEventListener("pagehide", hidden); window.removeEventListener("pageshow", back);};
  }, []);
  return {account, error, failures, retry: () => setAttempt(value => value + 1)};
}
