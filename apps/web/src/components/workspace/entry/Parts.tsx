"use client";
/** What the entry screens share: the bar with the name, and the mark of the environment where new versions are tried. */
import {useContext, type ReactNode} from "react";
import {SignedIn, withReturn} from "@/lib/web-account";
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
export const AccountLink = ({from}: {from: string}) => <a className={styles.barLink} href={withReturn("/account/", from)}>アカウント</a>;
