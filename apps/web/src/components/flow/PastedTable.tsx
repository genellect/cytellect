"use client";
import {useEffect, useId, useRef, useState, type ReactNode} from "react";
import {columnName, withUse, type Said} from "@/lib/flow/by-table";
import type {Experiment} from "@/lib/flow/experiment";
import {fittingIn} from "@/lib/flow/fold";
import {readOtherwise, type Use} from "@/lib/flow/table";
import {lineWords} from "@/lib/flow/table-said";
import type {UnitWords} from "@/lib/flow/unit-words";
import type {PastedTable} from "@/lib/flow/use-table";
import type {TableReading} from "@/lib/flow/use-table-reading";
import {Offer, Sent, slotWords} from "./TableAi";
import flow from "./flow.module.css";
import styles from "./pasted-table.module.css";

const USES: ReadonlyArray<[Use, string]> = [["image", "画像"], ["group", "群"], ["second", "もう 1 つの違い"], ["run", "実験回"], ["animal", "個体"], ["none", "使わない"]];
/** As many rows as show what a column holds, and as many names as a tooltip can. */
const ROWS = 3, NAMES = 12;
/** What leads to the table, wherever it stands. */
export const PASTE = "Excel の表を貼って分ける";

interface Props {
  pasted: PastedTable;
  /** What the screen says of it; null as long as it has divided nothing. */
  said: Said | null;
  /** By which columns the images are divided, and what n counts: the sentence that stands beside the figure as well. */
  text: string; words: UnitWords;
  nameOf: (image: string) => string;
  onSelect: (images: readonly string[]) => void;
  onChange: (next: Experiment) => void;
  /** Reading the table with AI: how it stands is said in the first row, in the place of what the rules made of the table. */
  reading: TableReading;
  /** How much of the panel the note takes, as soon as it stands there and whenever that changes. */
  onHeight: (height: number) => void;
}
/** The frame of the note, with what is opened below it: the images get the height that is left. `steady`: the first row keeps the room of
 * two lines, so that nothing below it moves when an answer comes. */
function Note({steady = false, onHeight, below, children}: {steady?: boolean; onHeight: (height: number) => void; below?: ReactNode; children: ReactNode}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(() => onHeight(element.offsetHeight));
    observer.observe(element);
    return () => {observer.disconnect();onHeight(0);};
  }, [onHeight]);
  return <div className={styles.box} data-table-note ref={box}><div className={styles.note} data-steady={steady || undefined}>{children}</div>{below}</div>;
}
/** Several differences in one line, by their values: as many as it has room for, and how many more there are. */
function InOneLine({first, told}: {first: string; told: readonly string[]}) {
  const line = useRef<HTMLParagraphElement>(null), ruler = useRef<HTMLSpanElement>(null), [fit, setFit] = useState(told.length), names = told.map((text, at) => `${text}${at < told.length - 1 ? "、" : ""}`), key = names.join("");
  const more = Math.max(0, told.length - fit);
  useEffect(() => {
    const own = line.current, widths = ruler.current;
    if (!own || !widths) return;
    // The names are as wide as they stand, unseen, in the same writing.
    const measure = () => {const [word, rest, ...all] = [...widths.children].map(one => one.getBoundingClientRect().width);setFit(fittingIn(all, rest, Math.floor(own.clientWidth) - word));};
    const observer = new ResizeObserver(measure);
    observer.observe(own);observer.observe(widths);
    return () => observer.disconnect();
  }, [key]);
  return <p className={styles.told} ref={line} title={more ? `${first}${key}` : undefined}><span>{first}<strong>{told.slice(0, fit).join("、")}</strong></span>{more > 0 && <span>ほか {more} 件</span>}
    <span className={styles.ruler} ref={ruler} aria-hidden="true"><span>{first}</span><span>ほか {told.length} 件</span>{names.map((name, at) => <span key={at}>{name}</span>)}</span></p>;
}
/** What the pasted table was understood to say, in one row: by which columns the images are divided, and what n counts. Below it, in one more,
 * what stands together although the table or the names tell it apart. A single difference has its button there; everything else is changed
 * behind 「列の使い方」. */
export function PastedTableLine({pasted, said, text, words, nameOf, onSelect, onChange, onHeight, reading}: Props) {
  const [open, setOpen] = useState(false), [sent, setSent] = useState(false), id = useId(), line = useRef<HTMLParagraphElement>(null), {made} = pasted, {slot} = reading;
  const {close: closeReading} = reading, close = <button type="button" className={styles.close} aria-label="表の知らせを閉じる" title="閉じる" onClick={() => {pasted.close();closeReading();}}><span aria-hidden="true">×</span></button>;
  const note = (inside: ReactNode, below?: ReactNode) => <Note steady={!!reading.status?.enabled} onHeight={onHeight} below={below}>{inside}</Note>, first = (inside: ReactNode) => <p role="status" className={styles.first} ref={line} tabIndex={-1}><span>{inside}</span></p>;
  if (pasted.waiting) return note(first("表：画像の読み取りを待っている"));
  if (pasted.nothing) return note(<>{first("表の中に、画像の名前や番号が見つからない")}{close}</>);
  if (pasted.choices.length) return note(<>{first(<strong>表の番号：名前のどの数字か</strong>)}
    {pasted.choices.map(({image, cell, take}, at) => <button type="button" key={at} className={flow.button} onClick={take}>「{nameOf(image)}」は {cell}</button>)}{close}</>);
  const offer = slot?.kind === "asks" && <Offer reading={reading} sent={sent} sentId={`${id}-sent`} onSent={() => setSent(!sent)} onDone={() => line.current?.focus()}/>, sending = sent && slot?.kind === "asks" && <Sent id={`${id}-sent`}/>;
  const status = slotWords(slot), take = slot?.kind === "other" && <button type="button" className={`${flow.button} ${styles.take}`} onClick={() => {slot.take();line.current?.focus();}}>この分け方にする</button>;
  // A change by hand took the note away; what is still open about the table stays.
  if (!made || !said) return slot && slot.kind !== "said" ? note(<>{status && first(status.whole ?? <strong>{status.head}</strong>)}{take}{offer}{close}</>, sending) : null;
  const named = (images: readonly string[]) => images.slice(0, NAMES).map(nameOf).join("\n"), {table, uses} = made;
  const some = (label: string, images: readonly string[]) => images.length > 0 && <button type="button" className={styles.some} title={named(images)} aria-label={`${label} ${images.length} 枚を選ぶ`} onClick={() => onSelect(images)}>{label} {images.length} 枚</button>;
  // Another column finds the images: the table is read anew by it.
  const use = (column: number, own: Use) => own === "image" && !table.columns[column].key ? pasted.find({column}) : pasted.use(withUse(made, column, own));
  const press = (does: string, own: () => Experiment) => <button type="button" className={flow.button} onClick={() => onChange(own())}>{does}</button>;
  const lines = said.lines.map(own => ({...own, words: lineWords(own, said, words)})), mixed = lines.findIndex(({kind}) => kind === "mixed"), prefix = said.grouped ? "同じ群にある違い：" : "分けていない違い：", told = lines.map((own, at) => at === mixed && (at || lines.length === 2) ? `${prefix}${own.words.told}` : own.words.told), [only] = lines, missing = said.lost.length + said.blank.length + said.torn.length > 0;
  /** The values stand once: in the button that divides by them, where there is one. */
  const told_ = ({kind, words: own}: typeof lines[number], beside: boolean) => kind === "mixed" ? <>{prefix}{!beside && <strong>{own.told}</strong>}</> : kind === "joined" && beside ? own.told.slice(0, own.told.indexOf("：") + 1) : <strong>{own.told}</strong>;
  const uses_ = <div className={styles.uses} id={id}>
    {(lines.length > 0 || said.divides.length > 1) && <div className={styles.mixed} role="group" aria-label="分け方を直す">
      {lines.length > 0 && <ul>{lines.map((own, at) => <li key={`${own.kind} ${own.text} ${at}`}><span>{told_(own, !!own.take)}</span>{own.take && press(own.words.take, own.take)}{own.count && press(own.words.count, own.count.take)}</li>)}</ul>}
      {said.divides.length > 1 && <div className={styles.divides}>{said.divides.map(({text: own, take: back}) => <span key={own}>{press(`${own} で分けない`, back)}</span>)}</div>}
    </div>}
    {(table.other || table.without > 0) && <div className={styles.offers}>
      {table.other && <button type="button" className={flow.button} onClick={() => pasted.find({table: readOtherwise(table)})}>名前の別の番号で探す</button>}
      {table.without > 0 && <span>画像のない行：{table.without}</span>}
    </div>}
    <div className={styles.columns} role="region" aria-label="列の使い方" tabIndex={0}><table>
      <thead><tr>{table.columns.map((_, column) => <th key={column} scope="col" data-used={uses[column] !== "none" || undefined}>
        <span>{columnName(table, column)}</span>{said.mixed.some(({from}) => "column" in from && from.column === column) && <small>群の中で違う</small>}{pasted.missed === column && <small role="status">画像が見つからない</small>}
        <select aria-label={`${columnName(table, column)} の使い方`} value={uses[column]} onChange={event => use(column, event.target.value as Use)}>{USES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></th>)}</tr></thead>
      <tbody>{table.rows.slice(0, ROWS).map((row, at) => <tr key={at}>{row.map((cell, column) => <td key={column} data-used={uses[column] !== "none" || undefined}>{cell}</td>)}</tr>)}</tbody>
    </table></div></div>;
  return note(<>
    {first(status?.whole ?? <><strong>{status?.head ?? said.text}。</strong>{text}</>)}
    {take}<button type="button" className={flow.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>列の使い方<span className={flow.arrow} aria-hidden="true"/></button>{close}
    {(lines.length > 0 || missing || said.several.length > 0) && <div className={styles.facts} role="group" aria-label="まとめた違い">
      {lines.length === 1 ? <p className={styles.single}><span>{told_(only, !!only.take && !open)}</span>{!open && (only.take ? press(only.words.take, only.take) : only.count && press(only.words.count, only.count.take))}</p>
        : lines.length === 2 ? <p className={styles.two}>{told.map(own => <span key={own}><strong>{own}</strong></span>)}</p> : lines.length > 0 && <InOneLine first={mixed === 0 ? prefix : ""} told={told}/>}
      {missing && <p>{some("表にない画像", said.lost)}{some("群が空の画像", said.blank)}{some("行が食い違う画像", said.torn)}</p>}
      {said.several.length > 0 && <p>1 枚の中で違う：{said.several.join("、")}</p>}
    </div>}
    {offer}
  </>, <>{sending}{open && uses_}</>);
}

/** For those who do not guess that a table can be pasted: what to copy, and a field to paste it into. */
export function PasteHere({onPaste}: {onPaste: PastedTable["paste"]}) {
  const [open, setOpen] = useState(false), button = useRef<HTMLButtonElement>(null), id = useId(), close = () => {setOpen(false);button.current?.focus();};
  return <div className={styles.here}>
    <button type="button" ref={button} className={flow.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => open ? close() : setOpen(true)}>{PASTE}</button>
    {open && <PasteField id={id} onPaste={onPaste} onClose={close}/>}
  </div>;
}
/** The field itself; it closes when a table came, or with Esc. */
function PasteField({id, onPaste, onClose}: {id: string; onPaste: PastedTable["paste"]; onClose: () => void}) {
  const [no, setNo] = useState(false), field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {field.current?.focus();}, []);
  return <div id={id} onKeyDown={event => {if (event.key === "Escape") {event.stopPropagation();onClose();}}}>
    <p id={`${id}-how`}>Excel で、画像の名前か番号の列と、群の列をコピーする。</p>
    <textarea ref={field} rows={2} value="" placeholder="ここに貼る" aria-label="表を貼る場所" aria-describedby={`${id}-how`} onChange={() => {/* Only what is pasted counts. */}}
      onPaste={event => {event.preventDefault();if (onPaste(event.clipboardData)) onClose();else setNo(true);}}/>
    {no && <p role="alert">2 列以上のセルが必要。</p>}
  </div>;
}
/** The same where the images have groups already, opened from 「群を変える」. */
export function PasteAgain({onPaste, onClose}: {onPaste: PastedTable["paste"]; onClose: () => void}) {
  const id = useId();
  return <div className={styles.here}><strong>{PASTE}</strong><PasteField id={id} onPaste={onPaste} onClose={onClose}/><button type="button" className={flow.button} onClick={onClose}>やめる</button></div>;
}
