"use client";
/** The sign-in of the Web service (`/login/`): one button. Whoever comes for the first time writes to the owner. */
import {useEffect, useState} from "react";
import {CONTACT_URL} from "@/lib/contact";
import {accountKey, currentPath, readReturn, requestedPath, SIGNED_IN, SignInError, signInAddress, signInMessage, webAccount, type SignInReturn} from "@/lib/web-account";
import {lastOpened, openFor} from "@/lib/web-session";
import {across, DYES, EMISSION_BOX} from "./emission";
import {useNoDrop} from "./dropped";
import google from "./google-g.svg";
import {Bar} from "./Parts";
import styles from "./entry.module.css";

/** Opens the sign-in of the service. It leads somewhere once the page knows where the person was going, not before. */
function GoogleButton() {
  const [next, setNext] = useState<string | null>(null), [opening, setOpening] = useState(false);
  useEffect(() => {
    setNext(requestedPath());
    // Back from Google with 「戻る」, the button is there to be pressed again.
    const back = () => setOpening(false);
    window.addEventListener("pageshow", back);
    return () => window.removeEventListener("pageshow", back);
  }, []);
  return <a className={styles.google} href={next === null ? undefined : signInAddress(next)} aria-disabled={opening || undefined}
    onClick={event => {if (opening) event.preventDefault(); else setOpening(true);}}><img src={google.src} width={28} height={28} alt=""/>Google でログイン</a>;
}
const Contact = ({children}: {children: string}) => <p className={styles.under}>{children}<a href={CONTACT_URL}>お問い合わせ</a></p>;

/** Emission from 395 to 770 nm across the window. An ornament with its names and its scale: a screen reader has nothing to do here. */
function Light() {
  return <div className={styles.light} aria-hidden="true">
    <svg viewBox={`0 0 ${EMISSION_BOX.width} ${EMISSION_BOX.height}`} preserveAspectRatio="none">
      {DYES.map(({name, path, color}) => <path key={name} d={path} fill={color}/>)}
    </svg>
    {DYES.map(({name, peak, ink}) => <b key={name} data-dye={name} style={{left: `${across(peak)}%`, color: ink}}>{name}<span>{peak} nm</span></b>)}
    <div className={styles.axis}>{[400, 450, 500, 550, 600, 650, 700, 750].map(wavelength => <i key={wavelength} style={{left: `${across(wavelength)}%`}}>{wavelength}</i>)}</div>
  </div>;
}

/** Signed in beside a screen that waits in another tab. This tab closes itself; the text is for a browser that does not let it. */
function Done({shown}: {shown: boolean}) {
  return <div className={`${styles.page} ${styles.login}`}>
    <Bar/>
    <main>{shown ? <><h1>ログインしました</h1><p className={styles.why}>このタブを閉じると、元の画面で続けられます。</p><a className={styles.google} href="/">解析の一覧</a></>
      : <p role="status">接続を確認中…</p>}</main>
    <Light/>
  </div>;
}

export default function LoginScreen() {
  const [done, setDone] = useState<"" | "asking" | "shown">("");
  const [returned, setReturned] = useState<SignInReturn>(null);
  useNoDrop();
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
    let timer: ReturnType<typeof setTimeout> | undefined;
    const landing = currentPath() === SIGNED_IN;
    if (landing) setDone("asking");
    webAccount.me().then(value => {
      if (!landing) {window.location.replace(requestedPath()); return;}
      // Somebody else now: the screen that waited was not theirs, and there is nothing to go back to.
      if (lastOpened() !== accountKey(value)) {window.location.replace("/"); return;}
      openFor(accountKey(value)); // The other tab hears it.
      window.close();
      timer = setTimeout(() => setDone("shown"), 500);
    }, (failure: unknown) => {
      if (!landing) return;
      setDone("");
      if (!(failure instanceof SignInError && failure.status === 401)) setReturned({failed: failure instanceof SignInError ? failure.code : ""});
    });
    window.addEventListener("hashchange", read);
    return () => {window.removeEventListener("hashchange", read); clearTimeout(timer);};
  }, []);
  if (done) return <Done shown={done === "shown"}/>;
  const unknown = returned && "unknown" in returned ? returned : null;
  const problem = returned && "failed" in returned ? signInMessage(returned.failed) : "";
  return <div className={`${styles.page} ${styles.login}`}>
    <Bar/>
    <main>
      <h1>{unknown ? "ログインできません" : "ログイン"}</h1>
      <div role="alert">
        {unknown && <p className={styles.why}>{unknown.unknown && <b>{unknown.unknown}</b>}このアカウントは登録されていません。</p>}
        {problem && <p className={styles.problem}>{problem.split(/(?<=。)/).map(sentence => <span key={sentence}>{sentence}</span>)}</p>}
      </div>
      <GoogleButton/>
      <Contact>{unknown ? "利用の登録は" : "はじめての方は"}</Contact>
    </main>
    <Light/>
  </div>;
}
