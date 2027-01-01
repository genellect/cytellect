"use client";
import {useEffect, useId, useRef, useState} from "react";
import {columnName, wordsOfTable} from "@/lib/flow/by-table";
import {readOtherwise, type Use} from "@/lib/flow/table";
import type {PastedTable} from "@/lib/flow/use-table";
import flow from "./flow.module.css";
import styles from "./pasted-table.module.css";

const USES: ReadonlyArray<[Use, string]> = [["image", "画像"], ["group", "群"], ["second", "もう 1 つの違い"], ["run", "実験回"], ["animal", "個体"], ["none", "使わない"]];
/** As many rows as show what a column holds, and as many names as a tooltip can. */
const ROWS = 3, NAMES = 12;

interface Props {
  pasted: PastedTable;
  /** The images that are used, and what they are called. */
  images: readonly string[]; nameOf: (image: string) => string;
  onSelect: (images: readonly string[]) => void;
  /** What the names tell beside the table, and what dividing by it as well does. */
  names: {values: readonly string[]; take: () => void} | null;
}
/** What the pasted table was understood to say, in one row; behind it, what every column was taken for, to be changed there. */
export function PastedTableLine({pasted, images, nameOf, onSelect, names}: Props) {
  const [open, setOpen] = useState(false), id = useId(), {made} = pasted;
  const close = <button type="button" className={styles.close} aria-label="表の知らせを閉じる" title="閉じる" onClick={pasted.close}><span aria-hidden="true">×</span></button>;
  if (pasted.waiting) return <div className={styles.note}><p role="status">表：画像の読み取りを待っている</p></div>;
  if (pasted.nothing) return <div className={styles.note}><p role="status">表の中に、画像の名前や番号が見つからない</p>{close}</div>;
  if (pasted.choices.length) return <div className={styles.note}><p role="status"><strong>表の番号：名前のどの数字か</strong></p>
    {pasted.choices.map(({image, cell, take}, at) => <button type="button" key={at} className={flow.button} onClick={take}>「{nameOf(image)}」は {cell}</button>)}{close}</div>;
  if (!made) return null;
  const words = wordsOfTable(made, images), named = (all: readonly string[]) => all.slice(0, NAMES).map(nameOf).join("\n"), {table, uses} = made, told = (label: string, columns: readonly number[]) => {const names = columns.map(column => columnName(table, column)).join("、");return names && <span title={names}>{label}：{names}</span>;};
  const some = (label: string, all: readonly string[]) => all.length > 0 && <button type="button" className={styles.some} title={named(all)} aria-label={`${label} ${all.length} 枚を選ぶ`} onClick={() => onSelect(all)}>{label} {all.length} 枚</button>;
  const use = (column: number, own: Use) => {
    // Another column finds the images: the table is read anew by it.
    if (own === "image" && !table.columns[column].key) pasted.find({column});
    else pasted.use(uses.map((before, at) => at === column ? own : (own === "run" || own === "animal") && (before === "run" || before === "animal") ? table.columns[at].key ? "image" : "none" : before));
  };
  return <>
    <div className={styles.note}>
      <p role="status"><strong>表から分けた：{words.text}</strong>{some("表にない画像", words.lost)}{some("行が食い違う画像", words.torn)}{told("群の中で違う", words.within)}{told("1 枚の中で違う", words.several)}</p>
      <button type="button" className={flow.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>列の使い方<span className={flow.arrow} aria-hidden="true"/></button>{close}
    </div>
    {open && <div className={styles.uses} id={id}>
      {(words.counts !== null || names || table.other || table.without > 0) && <div className={styles.offers}>
        {words.counts !== null && <button type="button" className={flow.button} onClick={() => use(words.counts!, "animal")}>{columnName(table, words.counts)} を個体にする</button>}
        {names && <button type="button" className={flow.button} onClick={names.take}>名前の {names.values.join("、")} でも分ける</button>}
        {table.other && <button type="button" className={flow.button} onClick={() => pasted.find({table: readOtherwise(table)})}>名前の別の番号で探す</button>}
        {table.without > 0 && <span>画像のない行：{table.without}</span>}
      </div>}
      <div className={styles.columns} role="region" aria-label="列の使い方" tabIndex={0}><table>
        <thead><tr>{table.columns.map((_, column) => <th key={column} scope="col" data-used={uses[column] !== "none" || undefined}>
          <span>{columnName(table, column)}</span>{words.within.includes(column) && <small>群の中で違う</small>}{words.several.includes(column) && <small>1 枚の中で違う</small>}{pasted.missed === column && <small role="status">画像が見つからない</small>}
          <select aria-label={`${columnName(table, column)} の使い方`} value={uses[column]} onChange={event => use(column, event.target.value as Use)}>{USES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></th>)}</tr></thead>
        <tbody>{table.rows.slice(0, ROWS).map((row, at) => <tr key={at}>{row.map((cell, column) => <td key={column} data-used={uses[column] !== "none" || undefined}>{cell}</td>)}</tr>)}</tbody>
      </table></div></div>}
  </>;
}

/** For those who do not guess that a table can be pasted: what to copy, and a field to paste it into. */
export function PasteHere({onPaste}: {onPaste: PastedTable["paste"]}) {
  const [open, setOpen] = useState(false), [no, setNo] = useState(false), field = useRef<HTMLTextAreaElement>(null), button = useRef<HTMLButtonElement>(null), id = useId();
  useEffect(() => {if (open) field.current?.focus();}, [open]);
  const close = () => {setOpen(false);setNo(false);button.current?.focus();};
  return <div className={styles.here}>
    <button type="button" ref={button} className={flow.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => open ? close() : setOpen(true)}>Excel の表を貼って分ける</button>
    {open && <div id={id} onKeyDown={event => {if (event.key === "Escape") {event.stopPropagation();close();}}}>
      <p id={`${id}-how`}>Excel で、画像の名前か番号の列と、群の列をコピーする。</p>
      <textarea ref={field} rows={2} value="" placeholder="ここに貼る" aria-label="表を貼る場所" aria-describedby={`${id}-how`} onChange={() => {/* Only what is pasted counts. */}}
        onPaste={event => {event.preventDefault();if (onPaste(event.clipboardData)) {setOpen(false);setNo(false);} else setNo(true);}}/>
      {no && <p role="alert">2 列以上のセルが必要。</p>}
    </div>}
  </div>;
}
