"use client";
import {Fragment, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode} from "react";
import styles from "./flow.module.css";

export interface Choice {key: string; label: ReactNode; chosen?: boolean; onChoose: () => void}

/** A button that opens a list of choices below it, with a line to write a name of one's own when ``onName`` is given.
 * ``more``: three points instead of the label, which is then only heard. ``end``: the list ends where the button does. */
export function Menu({label, choices, onName, named = "新しい名前", disabled = false, more = false, end = false, className}: {label: string; choices: readonly Choice[]; onName?: (text: string) => void; named?: string; disabled?: boolean; more?: boolean; end?: boolean; className?: string}) {
  const [open, setOpen] = useState(false), [text, setText] = useState(""), id = useId();
  const box = useRef<HTMLSpanElement>(null), button = useRef<HTMLButtonElement>(null);
  const close = (back = true) => {setOpen(false);setText("");if (back) button.current?.focus();};
  useEffect(() => {
    if (!open) return;
    box.current?.querySelector<HTMLElement>("[role=menuitemradio], input")?.focus();
    const outside = (event: PointerEvent) => {if (!box.current?.contains(event.target as Node)) {setOpen(false);setText("");}};
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  const keys = (event: KeyboardEvent) => {
    if (event.key === "Escape") {event.stopPropagation();close();return;}
    const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const items = [...box.current!.querySelectorAll<HTMLElement>("[role=menuitemradio], input")], at = items.indexOf(document.activeElement as HTMLElement);
    items[(at + step + items.length) % items.length]?.focus();
  };
  return <span className={`${styles.menu} ${className ?? ""}`} ref={box} onKeyDown={open ? keys : undefined} onBlur={event => {if (open && event.relatedTarget && !box.current?.contains(event.relatedTarget as Node)) close(false);}}>
    <button type="button" ref={button} className={more ? styles.more : styles.button} disabled={disabled} aria-label={more ? label : undefined} title={more ? label : undefined} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => open ? close() : setOpen(true)}>
      {more ? <span aria-hidden="true">⋯</span> : <>{label}<span className={styles.arrow} aria-hidden="true"/></>}</button>
    {open && <span className={styles.list} data-end={end || undefined}>
      <span className={styles.choices} id={id} role="menu" aria-label={label}>{choices.map(choice => <button type="button" key={choice.key} role="menuitemradio" aria-checked={!!choice.chosen} onClick={() => {close();choice.onChoose();}}>{choice.label}</button>)}</span>
      {onName && <form onSubmit={event => {event.preventDefault();const name = text.trim();if (!name) return;close();onName(name);}}>
        <input value={text} maxLength={80} placeholder={named} aria-label={named} onChange={event => setText(event.target.value)}/><button type="submit" disabled={!text.trim()}>決める</button>
      </form>}
    </span>}
  </span>;
}

/** A long name goes on to the next line behind a mark that divides it (ActD_50nM), before it breaks within a word; the point
 * of a number divides nothing (0.012nM). */
const breakable = (name: string) => name.split(/(?<=[_\-/;:+]|[.,](?!\d))/).map((part, index) => <Fragment key={index}>{index > 0 && <wbr/>}{part}</Fragment>);

/** A name that is written anew where it stands. ``shown``: the part of it that is read there, when the rest stands above.
 * ``open``: it is being written from the start, and ``onDone`` follows. */
export function EditableName({name, shown = name, label, onRename, className, open = false, onDone, most = 80}: {name: string; shown?: string; label: string; onRename: (text: string) => void; className?: string; open?: boolean; onDone?: () => void; most?: number}) {
  const [text, setText] = useState<string | null>(open ? name : null), given = useRef(false);
  const finish = (save: boolean) => {
    if (given.current) return;
    given.current = true;
    const next = (text ?? "").trim();
    setText(null);
    onDone?.();
    if (save && next && next !== name) onRename(next);
  };
  if (text === null) return <button type="button" className={`${styles.name} ${className ?? ""}`} title="名前を変える" aria-label={`${label}：${name}。名前を変える`} onClick={() => {given.current = false;setText(name);}}>{breakable(shown)}</button>;
  return <input className={`${styles.nameInput} ${className ?? ""}`} value={text} maxLength={most} aria-label={`${label}の名前`} autoFocus onFocus={event => event.target.select()} onChange={event => setText(event.target.value)}
    onBlur={() => finish(true)} onKeyDown={event => {if (event.key === "Enter") {event.preventDefault();finish(true);} else if (event.key === "Escape") {event.stopPropagation();finish(false);}}}/>;
}
