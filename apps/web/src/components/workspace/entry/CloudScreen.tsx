"use client";
/** The gate of the Web service: what is behind it opens for the person who is signed in, and goes with them. */
import {useSyncExternalStore} from "react";
import {currentPath, SignedIn, useSignedIn, withReturn} from "@/lib/web-account";
import {sessionTrouble} from "@/lib/web-session";
import CloudWorkspace from "./CloudWorkspace";
import {Bar} from "./Parts";
import styles from "./entry.module.css";

/** The session has ended while an analysis is open. What is on the screen stays, with the way back in. */
function Ended() {
  const trouble = useSyncExternalStore(sessionTrouble.subscribe, sessionTrouble.get, () => null);
  return <div role="alert">{trouble === "ended" && <div className={styles.ended}>ログインの期限が切れました。<a href={withReturn("/login/", currentPath())}>ログイン</a></div>}</div>;
}

export default function CloudScreen() {
  const {account, error, retry} = useSignedIn();
  if (account) return <SignedIn.Provider value={account}><Ended/><CloudWorkspace/></SignedIn.Provider>;
  return <div className={styles.page}><Bar/><main className={styles.home}>
    {error ? <><p role="alert" className={styles.problem}>{error}</p><p><button className={styles.second} onClick={retry}>再接続</button></p></> : <p role="status">接続を確認中…</p>}
  </main></div>;
}
