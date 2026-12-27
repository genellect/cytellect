"use client";
import {useEffect, useId, useRef, useState} from "react";
import {request} from "@/lib/api";
import {TABLE_CHANGED, TABLE_LATER, TABLE_MAY, TABLE_NOT_SENT, TABLE_OFFER, TABLE_SCOPE, TABLE_SCOPE_VERSION, TABLE_SENT} from "@/lib/table-ai";
import type {ReadingStatus, Slot, TableReading} from "@/lib/flow/use-table-reading";
import flow from "./flow.module.css";
import styles from "./table-ai.module.css";

/** How the reading stands, for the first row of the note: `head` before by what the images are divided, `whole` in the place of all of it. */
export function slotWords(slot: Slot | null): {head?: string; whole?: string} | null {
  if (slot?.kind === "reading") return {whole: "AI が列の意味を読んでいる"};
  if (slot?.kind === "other") return {whole: `${slot.by === "ai" ? "AI の読み方" : "前に直した使い方"}では、${slot.text}`};
  if (slot?.kind !== "said" || slot.by === "rules") return null;
  return {head: slot.by === "ai" ? "AI が表を読んで分けた" : slot.by === "same" ? "表から分けた（AI の読み方も同じ）" : "前に直した使い方で分けた"};
}
/** Asked once: what is sent, and the press that sends it. */
export function Offer({reading, sent, sentId, onSent, onDone}: {reading: TableReading; sent: boolean; sentId: string; onSent: () => void; onDone: () => void}) {
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState(false);
  // The button that was pressed goes: the keyboard stays in the note, which says what came of it.
  const allow = () => {if (busy) return;setBusy(true);setFailed(false);void reading.allow(true).then(onDone).catch(() => setFailed(true)).finally(() => setBusy(false));};
  return <div className={styles.line}>
    <p role="status">{TABLE_OFFER}{failed && <strong>記録できなかった。もう一度押す</strong>}</p>
    <button type="button" className={flow.button} aria-expanded={sent} aria-controls={sent ? sentId : undefined} onClick={onSent}>送るもの<span className={flow.arrow} aria-hidden="true"/></button><button type="button" className={flow.main} aria-disabled={busy || undefined} onClick={allow}>AI で読む</button>
  </div>;
}
/** What is sent, in full. */
export function Sent({id}: {id: string}) {
  return <div className={styles.sent} id={id} role="region" aria-label="送るもの"><ul>{TABLE_SENT.map(own => <li key={own}>{own}</li>)}</ul><p>{TABLE_CHANGED}{TABLE_MAY}</p><p>{TABLE_NOT_SENT}</p><p>{TABLE_LATER}</p></div>;
}

const day = (moment: string) => {const own = new Date(moment);return `${own.getMonth() + 1} 月 ${own.getDate()} 日`;};
/** How it stands with the reading, in one sentence. */
export function readingState({state, allowed, problem}: ReadingStatus): string {
  if (state === "sign_in_required") return "ログインすると使えます。";
  if (state !== "available") return "AI は未設定です。有効化には管理者の設定が必要です。";
  if (problem?.resets_at) return `${problem.code === "proposal_allowance_exhausted" ? "あなたの今月の枠" : "サービス全体の今月の枠"}のうち、表の読み取りに使う分を使い切りました。${day(problem.resets_at)}に再開します。`;
  return allowed ? "貼った表を読みます。" : "いまは切っています。";
}
/** The choice itself, the same in every place where it stands. */
export function TableAiChoice({status, onAllow}: {status: ReadingStatus; onAllow: (allowed: boolean) => Promise<void>}) {
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState(false), usable = status.state === "available";
  const choose = (allowed: boolean) => {if (busy) return;setBusy(true);setFailed(false);void onAllow(allowed).catch(() => setFailed(true)).finally(() => setBusy(false));};
  return <div className={styles.choice}>
    <label><input type="checkbox" checked={status.allowed} disabled={!usable && !status.allowed} onChange={event => choose(event.target.checked)}/>貼った表の列の意味を AI で読む</label>
    <p role="status">{readingState(status)}{failed && "変更を記録できませんでした。もう一度選んでください。"}</p>
    <p>{TABLE_SCOPE}{TABLE_MAY}</p><p>{TABLE_NOT_SENT}</p>
  </div>;
}
/** 「AI の設定」 of the flow. Nothing stands there while the service says that the reading is off. */
export function TableAiMenu({reading: {status, allow}}: {reading: Pick<TableReading, "status" | "allow">}) {
  const [open, setOpen] = useState(false), box = useRef<HTMLSpanElement>(null), button = useRef<HTMLButtonElement>(null), id = useId();
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {if (!box.current?.contains(event.target as Node)) setOpen(false);};
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  if (!status?.enabled) return null;
  return <span className={flow.menu} ref={box} onKeyDown={event => {if (event.key === "Escape" && open) {event.stopPropagation();setOpen(false);button.current?.focus();}}}>
    <button type="button" ref={button} className={flow.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>AI の設定<span className={flow.arrow} aria-hidden="true"/></button>
    {open && <div className={styles.menu} id={id} role="region" aria-label="AI の設定"><TableAiChoice status={status} onAllow={allow}/></div>}
  </span>;
}
/** The same in the settings of the present screens, which know nothing of a table. */
export function TableAiOfAccount() {
  const [status, setStatus] = useState<ReadingStatus | null>(null);
  useEffect(() => {
    let live = true;
    request<ReadingStatus>("/v1/ai/table-reading").then(own => {if (live) setStatus(own);}).catch(() => {});
    return () => {live = false;};
  }, []);
  return status?.enabled ? <TableAiChoice status={status} onAllow={async allowed => setStatus(await request<ReadingStatus>("/v1/ai/table-reading", {method: "PUT", body: JSON.stringify({allowed, scope: TABLE_SCOPE_VERSION})}))}/> : null;
}
