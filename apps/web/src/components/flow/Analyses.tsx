"use client";
import Link from "next/link";
import {useEffect, useId, useRef, useState, type KeyboardEvent} from "react";
import {removeWorkspace, renameWorkspace, savedWorkspaces} from "@/lib/workspace/review-preview";
import {EditableName} from "./Menu";
import own from "./analyses.module.css";
import styles from "./flow.module.css";

type Saved = Awaited<ReturnType<typeof savedWorkspaces>>[number];
interface Props {
  current: string | undefined;
  onRenamed: (id: string, title: string, before: string) => void;
  /** The analysis that is open is gone. */
  onRemoved: () => void;
}
const DAY = new Intl.DateTimeFormat("ja-JP", {month: "numeric", day: "numeric", hour: "numeric", minute: "2-digit"});

/** All analyses: to go back to one, to call it otherwise, or to delete it. */
export function Analyses({current, onRenamed, onRemoved}: Props) {
  const [saved, setSaved] = useState<Saved[]>([]), [open, setOpen] = useState(false), [under, setUnder] = useState<{id: string; does: "naming" | "removing"} | null>(null), [failed, setFailed] = useState(""), id = useId();
  const box = useRef<HTMLSpanElement>(null), button = useRef<HTMLButtonElement>(null);
  // Read again whenever it opens: another window may have changed it.
  useEffect(() => {let gone = false;savedWorkspaces().then(all => {if (!gone) setSaved(all);}, () => {});return () => {gone = true;};}, [current, open]);
  const close = (back = true) => {setOpen(false);setUnder(null);setFailed("");if (back) button.current?.focus();};
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {if (!box.current?.contains(event.target as Node)) {setOpen(false);setUnder(null);setFailed("");}};
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  // What had the focus gives way to something else in its row, or goes with it.
  const focus = (row: string | undefined, what: string) => requestAnimationFrame(() => {(row && box.current?.querySelector<HTMLElement>(`[data-row="${CSS.escape(row)}"] ${what}`) || button.current)?.focus();});
  const rename = async ({id: row, title: before}: Saved, title: string) => {
    const called = (name: string) => setSaved(all => all.map(one => one.id === row ? {...one, title: name} : one));
    called(title);setFailed("");
    try {await renameWorkspace(row, title);onRenamed(row, title, before);} catch {called(before);setFailed("名前を変えられなかった");}
  };
  const remove = async ({id: row}: Saved) => {
    const at = saved.findIndex(one => one.id === row), next = saved[at + 1] ?? saved[at - 1];
    setFailed("");
    try {await removeWorkspace(row);} catch {setFailed("消せなかった");return;}
    setUnder(null);setSaved(all => all.filter(one => one.id !== row));focus(next?.id, "a");
    if (row === current) onRemoved();
  };
  const keys = (event: KeyboardEvent) => {if (event.key !== "Escape") return;event.stopPropagation();if (under) {setUnder(null);focus(under.id, "[data-remove]");} else close();};
  return saved.length > 0 && <span className={styles.menu} ref={box} onKeyDown={open ? keys : undefined}>
    <button type="button" ref={button} className={styles.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => open ? close() : setOpen(true)}>解析の一覧<span className={styles.arrow} aria-hidden="true"/></button>
    {open && <div className={own.all} id={id} role="group" aria-label="解析の一覧">
      {failed && <p role="alert">{failed}</p>}
      <ul>{saved.map(one => <li key={one.id} data-row={one.id}>
        {under?.id === one.id && under.does === "removing" ? <div className={own.removing} role="group" aria-label={`${one.title} を消す`}><p>「{one.title}」を消す。画像と輪郭も消え、元に戻せない</p>
          <button type="button" className={own.remove} onClick={() => void remove(one)}>消す</button><button type="button" className={styles.button} autoFocus onClick={() => {setUnder(null);focus(one.id, "[data-remove]");}}>やめる</button></div>
          : <>{under?.id === one.id ? <EditableName name={one.title} label="解析" most={100} open onRename={title => void rename(one, title)} onDone={() => {setUnder(null);focus(one.id, "[data-rename]");}}/>
            : <Link href={`/workspace?view=flow&id=${encodeURIComponent(one.id)}`} aria-current={one.id === current ? "page" : undefined} onClick={() => close(false)}><span>{one.title}</span><small>{DAY.format(one.created * 1000)}</small></Link>}
            <button type="button" data-rename="" aria-label={`${one.title} の名前を変える`} title="名前を変える" onClick={() => setUnder({id: one.id, does: "naming"})}><svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M11.3 1.9l2.8 2.8L5.4 13.4l-3.6.8.8-3.6z"/></svg></button>
            <button type="button" data-remove="" aria-label={`${one.title} を消す`} title="消す" onClick={() => setUnder({id: one.id, does: "removing"})}><svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M2.5 4.3h11M6 4V2.3h4V4M3.8 4.3l.7 9.4h7l.7-9.4M6.7 7v4.2M9.3 7v4.2"/></svg></button></>}
      </li>)}</ul>
    </div>}
  </span>;
}
