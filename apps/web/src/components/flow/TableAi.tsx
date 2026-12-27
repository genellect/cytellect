"use client";
import {useEffect, useId, useRef, useState} from "react";
import {request} from "@/lib/api";
import {TABLE_CHANGED, TABLE_LATER, TABLE_MAY, TABLE_NOT_SENT, TABLE_OFFER, TABLE_SCOPE, TABLE_SCOPE_VERSION, TABLE_SENT} from "@/lib/table-ai";
import type {ReadingStatus, Slot, TableReading} from "@/lib/flow/use-table-reading";
import flow from "./flow.module.css";
import styles from "./table-ai.module.css";

const BY: Record<Extract<Slot, {kind: "said"}>["by"], string> = {rules: "", ai: "AI が列の意味を読んだ。", same: "AI の読み方も同じ。", before: "前に直した列の使い方。"};
/** The line about reading the table with AI: one place, whatever it says. */
export function ReadingLine({reading, slot, sent, sentId, onSent}: {reading: TableReading; slot: Slot; sent: boolean; sentId: string; onSent: () => void}) {
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState(false), line = useRef<HTMLDivElement>(null);
  // The button that was pressed goes: the keyboard stays on the line, which says what came of it.
  const allow = () => {if (busy) return;setBusy(true);setFailed(false);void reading.allow(true).then(() => line.current?.focus()).catch(() => setFailed(true)).finally(() => setBusy(false));};
  const text = slot.kind === "asks" ? TABLE_OFFER : slot.kind === "reading" ? "表の列の意味を読んでいる" : slot.kind === "said" ? `${BY[slot.by]}${slot.text}` : `${slot.by === "ai" ? "AI の読み方では" : "前に直した使い方では"}、${slot.text}`;
  return <div className={styles.line} data-kind={slot.kind} ref={line} tabIndex={-1}>
    <p role="status" title={slot.kind === "asks" ? undefined : text}>{text}{failed && <strong>記録できなかった。もう一度押す</strong>}</p>
    {slot.kind === "asks" && <><button type="button" className={flow.button} aria-expanded={sent} aria-controls={sent ? sentId : undefined} onClick={onSent}>送るもの<span className={flow.arrow} aria-hidden="true"/></button><button type="button" className={flow.main} aria-disabled={busy || undefined} onClick={allow}>AI で読む</button></>}
    {slot.kind === "other" && <button type="button" className={flow.button} onClick={() => {slot.take();line.current?.focus();}}>この分け方にする</button>}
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
