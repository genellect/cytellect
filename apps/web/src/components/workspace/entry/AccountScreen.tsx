"use client";
/** The account of the Web service (`/account/`): who is signed in, for which laboratory, and what goes to the AI. */
import {useState, useSyncExternalStore} from "react";
import {AI_SCOPE, DISCUSSION_SCOPE, includePreviews, setIncludePreviews, subscribeAiSettings} from "@/lib/workspace/ai-settings";
import {requestedPath, SignedIn, signInMessage, useSignedIn, webAccount, type Role, type WebAccount} from "@/lib/web-account";
import {useNoDrop} from "./dropped";
import {Bar, Session} from "./Parts";
import styles from "./entry.module.css";

const ROLES: Record<Role, string> = {owner: "代表", admin: "管理", member: "メンバー"};

function Account({account}: {account: WebAccount}) {
  const previews = useSyncExternalStore(subscribeAiSettings, includePreviews, () => true);
  const [leaving, setLeaving] = useState(false), [problem, setProblem] = useState("");
  async function leave() {
    if (leaving) return;
    setLeaving(true); setProblem("");
    try {await webAccount.logout(); window.location.replace("/login/");}
    catch (failure) {setProblem(`ログアウトできませんでした。${signInMessage(failure)}`); setLeaving(false);}
  }
  const rows = [["メールアドレス", account.email], ["研究室", <span key="lab" className={styles.name}>{account.lab.name}</span>], ["役割", ROLES[account.role]],
    ...(account.environment === "staging" ? [["環境", "検証"], ["解析の保存", "最後に使ってから 30 日"]] : [])];
  return <>
    <dl>{rows.map(([name, value]) => <div key={String(name)}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    <h2>AI への送信</h2>
    <label className={styles.choice}><input type="checkbox" checked={previews} onChange={event => setIncludePreviews(event.target.checked)}/>代表的な視野の縮小画像も送信（チャンネルごと、512 px 以下）</label>
    <details className={styles.fold}><summary>送信内容</summary>
      <h3>解析提案</h3><p>{AI_SCOPE}</p><h3>考察</h3><p>{DISCUSSION_SCOPE}</p></details>
    <button className={styles.second} aria-disabled={leaving} onClick={() => void leave()}>{leaving ? "ログアウト中…" : "ログアウト"}</button>
    <div role="alert">{problem && <p className={styles.problem}>{problem}</p>}</div>
  </>;
}

export default function AccountScreen() {
  const {account, error, retry} = useSignedIn();
  useNoDrop();
  return <SignedIn.Provider value={account}><Session><div className={styles.page}>
    <Bar><a className={styles.barLink} href="/" onClick={event => {event.currentTarget.href = requestedPath();}}>解析に戻る</a></Bar>
    <main className={styles.account}><div className={styles.sheet}>
      <h1>アカウント</h1>
      {account ? <Account account={account}/> : error ? <><p role="alert" className={styles.problem}>{error}</p><button className={styles.second} onClick={retry}>再接続</button></>
        : <p role="status">接続を確認中…</p>}
    </div></main>
  </div></Session></SignedIn.Provider>;
}
