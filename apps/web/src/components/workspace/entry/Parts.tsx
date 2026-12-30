"use client";
/** What the entry screens share: the bar with the name and the mark of the environment where new versions are tried, a screen that
 * waits, and the notice that the session has ended. */
import {useContext, useEffect, useState, useSyncExternalStore, type ReactNode} from "react";
import {SESSION_ENDED} from "@/lib/cloud-messages";
import {SIGNED_IN, SignedIn, withReturn} from "@/lib/web-account";
import {sessionTrouble} from "@/lib/web-session";
import styles from "./entry.module.css";

// Plain anchors: a page left open while a new version is placed loads the next screen whole (docs/web.md).
/** The name of the product, in the same place on every screen. */
export function Brand() {
  const account = useContext(SignedIn);
  return <div className={styles.brand}>{account ? <a href="/">cytellect</a> : <span>cytellect</span>}{account?.environment === "staging" && <i>テスト環境</i>}</div>;
}
/** The way to the account: the first letter of the address of whoever is signed in. */
export function AccountLink({from}: {from: string}) {
  const account = useContext(SignedIn);
  return <a className={styles.me} href={withReturn("/account/", from)} aria-label={`アカウント ${account?.email ?? ""}`.trim()} title={account?.email}><span aria-hidden="true">{account?.email[0]?.toUpperCase()}</span></a>;
}
export const Bar = ({middle, children}: {middle?: ReactNode; children?: ReactNode}) =>
  <header className={styles.bar}><Brand/>{middle}<div className={styles.right}>{children}</div></header>;

/** Why nothing comes, and the way to ask again. The end of a session is said above the screen. */
export const Unread = ({error, onRetry}: {error: string; onRetry?: () => void}) =>
  <>{error !== SESSION_ENDED && <p role="alert" className={styles.problem}>{error}</p>}<button className={styles.second} onClick={onRetry}>再接続</button></>;
/** What waits says nothing on the screen, until the service has not answered for some seconds: it may have to start. A line that
 * moves nothing says so then. */
const SILENT_MS = 5000;
export function Silence() {
  const [long, setLong] = useState(false);
  useEffect(() => {const timer = setTimeout(() => setLong(true), SILENT_MS); return () => clearTimeout(timer);}, []);
  return <p role="status" className={long ? styles.silence : styles.unseen}>{long ? "サービスに接続中…" : "読み込み中…"}</p>;
}
/** An analysis has to come before its screen can show. `held`: the images dropped
 * meanwhile, which it keeps; `problem`: they could not be read. */
export function Waiting({error, held = 0, problem, onRetry}: {error?: string; held?: number; problem?: string; onRetry?: () => void}) {
  return <div className={styles.page}><Bar/><main className={styles.waiting}><div className={error || held || problem ? styles.sheet : undefined}>
    {error ? <Unread error={error} onRetry={onRetry}/> : <p role="status">読み込み中…</p>}
    {held > 0 && <p role="status">受け取り：{held}</p>}
    <Problem text={problem}/></div></main></div>;
}
export const Problem = ({text}: {text?: string}) => <div role="alert">{text && <p className={styles.problem}>{text}</p>}</div>;

/** Around a screen. When its session ends, what is on it stays and a line above it says so; the sign-in opens in a tab of its own, which closes itself: images
 * that were chosen and outlines that were drawn are nowhere else yet. The line goes once the same person is signed in again. */
export function Session({children}: {children: ReactNode}) {
  const ended = useSyncExternalStore(sessionTrouble.subscribe, sessionTrouble.get, () => null) === "ended";
  return <div className={ended ? styles.over : undefined}>
    <div role="alert" className={ended ? styles.ended : undefined}>{ended && <>ログインの期限が切れました。<a href={withReturn("/login/", SIGNED_IN)} target="_blank" rel="noopener">ログイン</a></>}</div>
    {children}</div>;
}
