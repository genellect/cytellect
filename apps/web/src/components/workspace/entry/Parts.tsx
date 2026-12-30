"use client";
/** What the entry screens share: the bar with the name and the mark of the environment where new versions are tried, a screen that
 * waits, and the notice that the session has ended. */
import {useContext, useSyncExternalStore, type ReactNode} from "react";
import {SESSION_ENDED} from "@/lib/cloud-messages";
import {SIGNED_IN, SignedIn, withReturn} from "@/lib/web-account";
import {sessionTrouble} from "@/lib/web-session";
import styles from "./entry.module.css";

// Plain anchors: a page left open while a new version is placed loads the next screen whole (docs/web.md).
export function Bar({children}: {children?: ReactNode}) {
  const account = useContext(SignedIn);
  return <header className={styles.bar}>
    {account ? <a className={styles.brand} href="/">cytellect</a> : <span className={styles.brand}>cytellect</span>}
    {account?.environment === "staging" && <span className={styles.staging}>検証環境</span>}
    {children}
  </header>;
}
export const AccountLink = ({from}: {from: string}) => <a className={styles.barLink} href={withReturn("/account/", from)}>
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20c.8-3.6 3.7-5.5 7.5-5.5s6.7 1.9 7.5 5.5"/></svg>アカウント</a>;

/** Something has to come before the screen can show. `held`: the images dropped
 * meanwhile, which it keeps; `problem`: they could not be read. */
export function Waiting({text = "読み込み中…", error, held = 0, problem, onRetry}: {text?: string; error?: string; held?: number; problem?: string; onRetry?: () => void}) {
  return <div className={styles.page}><Bar/><main className={styles.waiting}><div className={error || held || problem ? styles.sheet : undefined}>
    {error ? <>{error !== SESSION_ENDED && <p role="alert" className={styles.problem}>{error}</p>}<button className={styles.second} onClick={onRetry}>再接続</button></> : <p role="status">{text}</p>}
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
