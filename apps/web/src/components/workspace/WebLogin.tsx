"use client";
/**
 * The sign-in of the Web service (`/login/`). It asks one thing at a time: an address, the number sent to it, and of someone
 * who comes for the first time the name of their laboratory. Each step has one field and one main button.
 */
import {useEffect, useId, useRef, useState, type FormEvent} from "react";
import {CONTACT_URL} from "@/lib/contact";
import {
  SignInError, numberIsVoid, readEmail, readNumber, recallSent, rememberSent, requestedPath, signInMessage, webAccount,
  type SignInAnswer, type WebAccount,
} from "@/lib/web-account";
import cells from "./sign-in-cells.webp";
import styles from "./web-login.module.css";

/** `renewed`: another number was sent in place of the first. `void`: the number cannot be used any more, only a new one. */
type Step = "email" | "number" | "renewed" | "void" | "lab" | "received" | "refused";
const TITLES: Record<Step, string> = {
  email: "ログイン", number: "番号の入力", renewed: "番号の入力", void: "番号の入力",
  lab: "利用の申請", received: "申請を受け付けました", refused: "利用できません",
};
const SENDING = "送信中…";
/** What stands in the field is what is wrong: the field is marked, and the next key goes there. */
const ABOUT_THE_FIELD = new Set(["account_email_invalid", "account_lab_invalid", "account_code_invalid", "account_code_format_invalid"]);
const aboutTheField = (error: unknown) => error instanceof SignInError && ABOUT_THE_FIELD.has(error.code);

/** Whole seconds until `time` (ms since 1970), counted down. */
function useSecondsUntil(time: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (time <= Date.now()) return;
    setNow(Date.now());
    const timer = setInterval(() => {setNow(Date.now()); if (time <= Date.now()) clearInterval(timer);}, 1000);
    return () => clearInterval(timer);
  }, [time]);
  return Math.max(0, Math.ceil((time - now) / 1000));
}

/** `onSignedIn` hears once who it is. The form stays as it is until the caller moves on. */
export function LoginForm({onSignedIn}: {onSignedIn: (account: WebAccount) => void}) {
  const id = useId(), title = useRef<HTMLHeadingElement>(null), field = useRef<HTMLInputElement>(null), main = useRef<HTMLButtonElement>(null);
  const [step, setStep] = useState<Step>("email");
  const [email, setEmail] = useState("");
  /** When another number can be sent. */
  const [again, setAgain] = useState(0), wait = useSecondsUntil(again);
  /** The request under way: its button, and what that button says meanwhile. */
  const [doing, setDoing] = useState<{button: "main" | "again"; text: string} | null>(null);
  const [error, setError] = useState<unknown>(null);
  const busy = useRef(false), tried = useRef("");

  // A phone may have loaded the page anew on the way back from the mail: it goes on where it was.
  useEffect(() => {
    const sent = recallSent();
    if (sent) {setEmail(sent.email); setAgain(sent.again); setStep("number");}
  }, []);
  // Each step begins at its field, or at the heading where there is none; so does each new number.
  useEffect(() => {(field.current ?? main.current ?? title.current)?.focus();}, [step, again]);
  useEffect(() => {if (aboutTheField(error)) field.current?.focus();}, [error]);

  function show(answer: Exclude<SignInAnswer, WebAccount>, asked: string) {
    const address = "email" in answer ? answer.email : asked;
    setEmail(address);
    if (answer.state !== "code_sent") {
      rememberSent(null);
      setStep(answer.state === "lab_required" ? "lab" : answer.state === "pending_approval" ? "received" : "refused");
      return;
    }
    const sent = {email: address, again: Date.now() + answer.retry_after_seconds * 1000};
    rememberSent(sent); setAgain(sent.again); tried.current = "";
    if (field.current) field.current.value = "";
    setStep(step === "email" || step === "lab" ? "number" : "renewed");
  }
  async function run(button: "main" | "again", text: string, asked: string, task: () => Promise<SignInAnswer>) {
    if (busy.current) return;
    busy.current = true; setDoing({button, text}); setError(null);
    try {
      const answer = await task();
      // Stays busy: the page is about to change.
      if (answer.state === "allowed") {rememberSent(null); onSignedIn(answer); return;}
      show(answer, asked);
    } catch (failure) {
      if (failure instanceof SignInError && failure.code === "account_code_invalid" && field.current) field.current.value = "";
      if (numberIsVoid(failure)) setStep("void");
      setError(failure);
    }
    busy.current = false; setDoing(null);
  }
  const sendAgain = (button: "main" | "again") => {if (wait === 0) void run(button, SENDING, email, () => webAccount.code(email));};
  function enter(number: string) {
    tried.current = number;
    if (number.length < 6) setError(new SignInError("account_code_format_invalid", 0));
    else void run("main", "確認中…", email, () => webAccount.verify(email, number));
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    const typed = field.current?.value ?? "";
    if (step === "void") sendAgain("main");
    else if (step === "lab") void run("main", SENDING, email, () => webAccount.apply(email, typed));
    else if (step !== "email") enter(readNumber(typed));
    else {
      const address = readEmail(typed);
      // Back from the number of the same address, which is still on its way.
      if (address === email && again > Date.now()) {rememberSent({email, again}); setError(null); setStep("number");}
      else void run("main", SENDING, address, () => webAccount.code(address));
    }
  }
  /** The sixth digit is enough. Until then the text that a Japanese keyboard is composing is left alone. */
  function typeNumber(input: HTMLInputElement, composing: boolean) {
    const number = readNumber(input.value), complete = number.length === 6;
    if ((complete || !composing) && input.value !== number) input.value = number;
    if (complete && number !== tried.current) enter(number);
  }
  function correct() {
    if (busy.current) return;
    rememberSent(null); setError(null); setStep("email");
  }

  const address = <b>{email}</b>, typing = step === "number" || step === "renewed";
  const label = step === "email" ? "メールアドレス" : step === "lab" ? "研究室の名前" : typing ? "6 桁の番号" : "";
  const given = {
    id: `${id}-field`, required: true, spellCheck: false, "aria-invalid": aboutTheField(error) || undefined,
    "aria-describedby": `${id}-lead ${step === "lab" ? `${id}-hint ` : ""}${id}-problem`,
  };
  const sendAgainText = wait > 0 ? `もう一度送る（${wait} 秒後）` : "もう一度送る";
  const correction = <button type="button" className={styles.quiet} onClick={correct}>メールアドレスを直す</button>;
  // `method="dialog"`: pressed before the page is ready, the button does nothing, instead of loading the page anew.
  return <form className={styles.form} method="dialog" noValidate onSubmit={submit}>
    <h1 ref={title} tabIndex={-1}>{TITLES[step]}</h1>
    {step !== "void" && <p id={`${id}-lead`} className={styles.lead}>
      {step === "email" ? <><span>メールアドレスに、6 桁の番号を送ります。</span><span>パスワードは使いません。</span></>
        : step === "number" ? <>{address} に届いた番号を入力してください。</>
        : step === "renewed" ? <>{address} に、新しい番号を送りました。</>
        : step === "lab" ? <><span>{address} は、はじめての利用です。</span><span>研究室の名前を入れて申請してください。</span></>
        : step === "received" ? <><span>承認されると、{address} にメールが届きます。</span><span>この画面は閉じてかまいません。</span></>
        : <>{address} では、Cytellect を利用できません。</>}</p>}
    {label && <label htmlFor={given.id}>{label}</label>}
    {step === "email" && <input key="email" ref={field} {...given} type="email" inputMode="email" autoComplete="email" autoCapitalize="none" enterKeyHint="next" defaultValue={email}/>}
    {typing && <div className={styles.wells}><input key="number" ref={field} {...given} type="text" inputMode="numeric" autoComplete="one-time-code" enterKeyHint="go"
      onInput={event => typeNumber(event.currentTarget, (event.nativeEvent as InputEvent).isComposing)} onCompositionEnd={event => typeNumber(event.currentTarget, false)}/></div>}
    {step === "lab" && <><input key="lab" ref={field} {...given} type="text" autoComplete="organization" enterKeyHint="send"/>
      <p id={`${id}-hint`} className={styles.hint}>例：山田研究室</p></>}
    <div role="alert" id={`${id}-problem`}>{error !== null && <p className={styles.problem}>{signInMessage(error).split(/(?<=。)/).map(sentence => <span key={sentence}>{sentence}</span>)}</p>}</div>
    {(label || step === "void") && <button ref={main} className={styles.primary} aria-disabled={doing !== null || (step === "void" && wait > 0)}>
      {doing?.button === "main" ? doing.text : step === "email" ? "次へ" : step === "lab" ? "申請" : typing ? "ログイン" : sendAgainText}</button>}
    <span role="status" className={styles.spoken}>{doing?.text}</span>
    {typing && <details key={again} className={styles.fold}><summary>番号が届かない時</summary>
      <p>迷惑メールのフォルダーを確認してください。</p>
      <button type="button" className={styles.secondary} aria-disabled={doing !== null || wait > 0} onClick={() => sendAgain("again")}>{doing?.button === "again" ? doing.text : sendAgainText}</button>
      {correction}
    </details>}
    {(step === "void" || step === "lab" || step === "received") && correction}
    {step === "refused" && <a className={styles.primary} href={CONTACT_URL}>お問い合わせ</a>}
  </form>;
}

/** The form beside what the service measures: nuclei with their nucleoli, from a registered public image. */
export default function LoginScreen() {
  // Someone who is signed in already has nothing to do here.
  useEffect(() => {webAccount.me().then(() => window.location.replace(requestedPath()), () => undefined);}, []);
  return <div className={styles.page}>
    <header className={styles.brand}>cytellect</header>
    <main><LoginForm onSignedIn={() => window.location.replace(requestedPath())}/></main>
    <img className={styles.picture} src={cells.src} alt=""/>
    <footer className={styles.credit}><a href="https://data.4dnucleome.org/files-microscopy/4DNFI7FAWT6C/" target="_blank" rel="noopener noreferrer">画像：Fowler Lab / 4D Nucleome</a></footer>
  </div>;
}
