"use client";
/** The sign-in of the Web service (`/login/`): one button. Whoever comes for the first time writes to the owner. */
import {useEffect, useState} from "react";
import {CONTACT_URL} from "@/lib/contact";
import {readReturn, requestedPath, signInAddress, signInMessage, webAccount, type SignInReturn} from "@/lib/web-account";
import {DYES, EMISSION_BOX} from "./emission";
import google from "./google-g.svg";
import {Bar} from "./Parts";
import styles from "./entry.module.css";

/** Opens the sign-in of the service. Before the page is ready it leads to the start. */
function GoogleButton() {
  const [next, setNext] = useState("/"), [opening, setOpening] = useState(false);
  useEffect(() => {
    setNext(requestedPath());
    // Back from Google with 「戻る」, the button is there to be pressed again.
    const back = () => setOpening(false);
    window.addEventListener("pageshow", back);
    return () => window.removeEventListener("pageshow", back);
  }, []);
  return <a className={styles.google} href={signInAddress(next)} aria-disabled={opening || undefined}
    onClick={event => {if (opening) event.preventDefault(); else setOpening(true);}}><img src={google.src} width={28} height={28} alt=""/>Google でログイン</a>;
}
const Contact = ({children}: {children: string}) => <p className={styles.under}>{children}<a href={CONTACT_URL}>お問い合わせ</a></p>;

/** Emission from 395 to 770 nm across the window. An ornament with its names: a screen reader has nothing to do here. */
function Light() {
  return <div className={styles.light} aria-hidden="true">
    <svg viewBox={`0 0 ${EMISSION_BOX.width} ${EMISSION_BOX.height}`} preserveAspectRatio="none">
      {DYES.map(({name, path, color}) => <path key={name} d={path} fill={color}/>)}
    </svg>
    {DYES.map(({name, peak, left}) => <b key={name} data-dye={name} style={{left: `${left}%`}}>{name}<span>{peak} nm</span></b>)}
  </div>;
}

export default function LoginScreen() {
  const [returned, setReturned] = useState<SignInReturn>(null);
  useEffect(() => {
    const read = () => {
      const given = readReturn(window.location.hash);
      // The address of a mailbox does not stay in the address of the page.
      if (window.location.hash) window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
      if (given) setReturned(given);
      else if (!navigator.cookieEnabled) setReturned({failed: "cookies_blocked"});
    };
    read();
    // Someone who is signed in already has nothing to do here.
    webAccount.me().then(() => window.location.replace(requestedPath()), () => undefined);
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);
  if (returned && "unknown" in returned) return <div className={styles.page}>
    <Bar/>
    <main className={styles.stage}>
      <h1>ログインできません</h1>
      <p role="alert" className={styles.why}>{returned.unknown && <b>{returned.unknown}</b>}このアカウントは登録されていません。</p>
      <div className={styles.actions}><GoogleButton/></div>
      <Contact>利用の登録は</Contact>
    </main>
  </div>;
  return <div className={`${styles.page} ${styles.login}`}>
    <Bar/>
    <main>
      <h1>ログイン</h1>
      <div role="alert">{returned && <p className={styles.problem}>{signInMessage(returned.failed).split(/(?<=。)/).map(sentence => <span key={sentence}>{sentence}</span>)}</p>}</div>
      <GoogleButton/>
      <Contact>はじめての方は</Contact>
    </main>
    <Light/>
  </div>;
}
