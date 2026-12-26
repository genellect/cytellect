"use client";
/** The account of the Web service (`/account/`): who is signed in, for which laboratory, and what goes to the AI. */
import {useState, useSyncExternalStore} from "react";
import {AI_SCOPE, DISCUSSION_SCOPE, includePreviews, setIncludePreviews, subscribeAiSettings} from "@/lib/workspace/ai-settings";
import {requestedPath, signInMessage, useSignedIn, webAccount, type Role} from "@/lib/web-account";
import styles from "./web-login.module.css";

const ROLES: Record<Role, string> = {owner: "代表", admin: "管理", member: "メンバー"};

export default function WebAccountScreen() {
  const {account, error, retry} = useSignedIn();
  const previews = useSyncExternalStore(subscribeAiSettings, includePreviews, () => true);
  const [leaving, setLeaving] = useState(false), [problem, setProblem] = useState("");
  async function leave() {
    if (leaving) return;
    setLeaving(true); setProblem("");
    try {await webAccount.logout(); window.location.replace("/login/");}
    catch (failure) {setProblem(`ログアウトできませんでした。${signInMessage(failure)}`); setLeaving(false);}
  }
  const staging = account?.environment === "staging";
  const rows = account && [["メールアドレス", account.email], ["研究室", <span key="lab" className={styles.name}>{account.lab.name}</span>], ["役割", ROLES[account.role]],
    ...(staging ? [["環境", "検証"], ["解析の保存", "最後に使ってから 30 日"]] : [])];
  return <div className={styles.account}>
    <header><a className={styles.brand} href="/">cytellect</a>{staging && <span className={styles.staging}>検証環境</span>}
      <a className={styles.back} href="/" onClick={event => {event.currentTarget.href = requestedPath();}}>解析に戻る</a></header>
    <main>
      <h1>アカウント</h1>
      {!rows ? error ? <><p role="alert" className={styles.problem}>{error}</p><button className={styles.secondary} onClick={retry}>再接続</button></> : <p role="status">接続を確認中…</p> : <>
        <dl>{rows.map(([name, value]) => <div key={String(name)}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
        <h2>AI への送信</h2>
        <label className={styles.choice}><input type="checkbox" checked={previews} onChange={event => setIncludePreviews(event.target.checked)}/>代表的な視野の縮小画像も送信（チャンネルごと、512 px 以下）</label>
        <details className={styles.fold}><summary>送信内容</summary>
          <h3>解析提案</h3><p>{AI_SCOPE}</p><h3>考察</h3><p>{DISCUSSION_SCOPE}</p></details>
        <button className={styles.secondary} aria-disabled={leaving} onClick={() => void leave()}>{leaving ? "ログアウト中…" : "ログアウト"}</button>
        <div role="alert">{problem && <p className={styles.problem}>{problem}</p>}</div>
      </>}
    </main>
  </div>;
}
