"use client";
import {useEffect, useId, useRef, useState} from "react";
import {columnName, type Said} from "@/lib/flow/by-table";
import type {Experiment} from "@/lib/flow/experiment";
import {readOtherwise, type Use} from "@/lib/flow/table";
import type {PastedTable} from "@/lib/flow/use-table";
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
  nameOf: (image: string) => string;
  onSelect: (images: readonly string[]) => void;
  onChange: (next: Experiment) => void;
}
/** Whether something stands below the first row: what was put together, what one number unites, or what n may count. */
const further = ({mixed, joined, several, counts}: Said) => mixed.length > 0 || joined.length > 0 || several.length > 0 || counts !== null;
/** As high as the rows mostly are, with the room around them. */
export const heightOfNote = (said: Said | null) => said && further(said) ? 98 : 56;
/** What the pasted table was understood to say, in one row; below it, what stands together although the table or the names tell it apart,
 * with one press to divide by it. What every column was taken for is changed behind 「列の使い方」. */
export function PastedTableLine({pasted, said, nameOf, onSelect, onChange}: Props) {
  const [open, setOpen] = useState(false), id = useId(), {made} = pasted;
  const close = <button type="button" className={styles.close} aria-label="表の知らせを閉じる" title="閉じる" onClick={pasted.close}><span aria-hidden="true">×</span></button>;
  if (pasted.waiting) return <div className={styles.note}><p role="status">表：画像の読み取りを待っている</p></div>;
  if (pasted.nothing) return <div className={styles.note}><p role="status">表の中に、画像の名前や番号が見つからない</p>{close}</div>;
  if (pasted.choices.length) return <div className={styles.note}><p role="status"><strong>表の番号：名前のどの数字か</strong></p>
    {pasted.choices.map(({image, cell, take}, at) => <button type="button" key={at} className={flow.button} onClick={take}>「{nameOf(image)}」は {cell}</button>)}{close}</div>;
  if (!made || !said) return null;
  const named = (all: readonly string[]) => all.slice(0, NAMES).map(nameOf).join("\n"), {table, uses} = made, {counts} = said;
  const some = (label: string, all: readonly string[]) => all.length > 0 && <button type="button" className={styles.some} title={named(all)} aria-label={`${label} ${all.length} 枚を選ぶ`} onClick={() => onSelect(all)}>{label} {all.length} 枚</button>;
  const use = (column: number, own: Use) => {
    // Another column finds the images: the table is read anew by it.
    if (own === "image" && !table.columns[column].key) pasted.find({column});
    else pasted.use(uses.map((before, at) => at === column ? own : (own === "run" || own === "animal") && (before === "run" || before === "animal") ? table.columns[at].key ? "image" : "none" : before));
  };
  return <>
    <div className={styles.note} data-further={further(said) || undefined}>
      <p role="status"><strong>{said.text}</strong>{some("表にない画像", said.lost)}{some("群が空の画像", said.blank)}{some("行が食い違う画像", said.torn)}</p>
      <button type="button" className={flow.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>列の使い方<span className={flow.arrow} aria-hidden="true"/></button>{close}
      {further(said) && <div className={styles.mixed} role="group" aria-label="まとめた違い">
        {said.mixed.length > 0 && <span>{said.grouped ? "1 つの群にまとめた" : "分けていない"}：</span>}
        {said.mixed.map(({text, take}, at) => take ? <button type="button" key={at} className={flow.button} onClick={() => onChange(take())}>{text} で分ける</button> : <strong key={at}>{text}</strong>)}
        {said.joined.length > 0 && <span>同じ番号は同じ{said.kind === "animal" ? "個体" : "実験回"}：</span>}
        {said.joined.map(({text, take}, at) => <button type="button" key={at} className={flow.button} onClick={() => onChange(take())}>{text} で別の{said.kind === "animal" ? "個体" : "実験回"}にする</button>)}
        {said.several.length > 0 && <span>1 枚の中で違う：{said.several.join("、")}</span>}
        {counts && <button type="button" className={flow.button} onClick={() => use(counts.column, counts.as)}>{columnName(table, counts.column)} を{counts.as === "animal" ? "個体" : "実験回"}にする</button>}
      </div>}
    </div>
    {open && <div className={styles.uses} id={id}>
      {(table.other || table.without > 0) && <div className={styles.offers}>
        {table.other && <button type="button" className={flow.button} onClick={() => pasted.find({table: readOtherwise(table)})}>名前の別の番号で探す</button>}
        {table.without > 0 && <span>画像のない行：{table.without}</span>}
      </div>}
      <div className={styles.columns} role="region" aria-label="列の使い方" tabIndex={0}><table>
        <thead><tr>{table.columns.map((_, column) => <th key={column} scope="col" data-used={uses[column] !== "none" || undefined}>
          <span>{columnName(table, column)}</span>{said.mixed.some(({from}) => "column" in from && from.column === column) && <small>群の中で違う</small>}{pasted.missed === column && <small role="status">画像が見つからない</small>}
          <select aria-label={`${columnName(table, column)} の使い方`} value={uses[column]} onChange={event => use(column, event.target.value as Use)}>{USES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></th>)}</tr></thead>
        <tbody>{table.rows.slice(0, ROWS).map((row, at) => <tr key={at}>{row.map((cell, column) => <td key={column} data-used={uses[column] !== "none" || undefined}>{cell}</td>)}</tr>)}</tbody>
      </table></div></div>}
  </>;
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
