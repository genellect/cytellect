"use client";
import {useEffect, useId, useRef, useState, type ReactNode} from "react";
import {columnName, withUse, type Said} from "@/lib/flow/by-table";
import type {Experiment} from "@/lib/flow/experiment";
import {fittingIn, foldOf} from "@/lib/flow/fold";
import {readOtherwise, type Use} from "@/lib/flow/table";
import type {PastedTable} from "@/lib/flow/use-table";
import type {TableReading} from "@/lib/flow/use-table-reading";
import {ReadingLine, Sent} from "./TableAi";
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
  /** Reading the table with AI; its line stands below everything else, so that nothing above it moves. */
  reading: TableReading;
  /** How much of the panel the note takes, as soon as it stands there and whenever that changes. */
  onHeight: (height: number) => void;
}
/** Whether something stands below the first row: what was put together, what one number unites, or what n may count. */
const further = ({lines, several, divides}: Said) => lines.length > 0 || several.length > 0 || divides.length > 1;
/** The frame of the note. Its rows are as many as the differences need at this width: the images below it get what is left. */
function Note({more, onHeight, children}: {more: boolean; onHeight: (height: number) => void; children: ReactNode}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(() => onHeight(element.offsetHeight));
    observer.observe(element);
    return () => {observer.disconnect();onHeight(0);};
  }, [onHeight]);
  return <div className={styles.box} data-table-note ref={box}><div className={styles.note} data-further={more || undefined}>{children}</div></div>;
}
/** The differences behind one press, by their headings: as many as the line has room for, and how many more there are. */
function Behind({behind, open, onOpen}: {behind: ReturnType<typeof foldOf>["behind"]; open: boolean; onOpen: () => void}) {
  const line = useRef<HTMLDivElement>(null), ruler = useRef<HTMLSpanElement>(null), [fit, setFit] = useState(behind.length), count = (from: number) => behind.slice(from).reduce((all, own) => all + own.count, 0), names = behind.map(({name}, at) => `${name}${at < behind.length - 1 ? "、" : ""}`);
  const said = behind.slice(0, fit).map(({name}) => name).join("、"), more = count(fit), key = names.join("");
  useEffect(() => {
    const own = line.current, widths = ruler.current;
    if (!own || !widths) return;
    // The names are as wide as they stand, unseen, in the same writing; the frame of the button is what it has beside its words.
    const measure = () => {
      const [first, rest, ...all] = [...widths.children].map(one => one.getBoundingClientRect().width), button = own.querySelector("button")!, words = button.firstElementChild!;
      setFit(fittingIn(all, rest, Math.floor(own.clientWidth - (button.offsetWidth - words.getBoundingClientRect().width)) - first));
    };
    const observer = new ResizeObserver(measure);
    observer.observe(own);observer.observe(widths);
    return () => observer.disconnect();
  }, [key]);
  return <div className={styles.behind} ref={line}>
    <button type="button" className={flow.button} aria-expanded={open} title={more ? names.join("") : undefined} onClick={onOpen}><span className={styles.names}><span>ほか：{said}</span>{more > 0 && <span>ほか {more} 件</span>}</span><span className={flow.arrow} aria-hidden="true"/></button>
    <span className={styles.ruler} ref={ruler} aria-hidden="true"><span>ほか：</span><span>ほか {count(0)} 件</span>{names.map((name, at) => <span key={at}>{name}</span>)}</span>
  </div>;
}
/** What the pasted table was understood to say, in one row; below it, what stands together although the table or the names tell it apart,
 * with one press to divide by it. What every column was taken for is changed behind 「列の使い方」. */
export function PastedTableLine({pasted, said, nameOf, onSelect, onChange, onHeight, reading}: Props) {
  const [open, setOpen] = useState(false), [sent, setSent] = useState(false), [all, setAll] = useState(false), id = useId(), {made} = pasted;
  const {close: closeReading} = reading, close = <button type="button" className={styles.close} aria-label="表の知らせを閉じる" title="閉じる" onClick={() => {pasted.close();closeReading();}}><span aria-hidden="true">×</span></button>;
  const note = (inside: ReactNode, more = false) => <Note more={more} onHeight={onHeight}>{inside}</Note>;
  if (pasted.waiting) return note(<p role="status">表：画像の読み取りを待っている</p>);
  if (pasted.nothing) return note(<><p role="status">表の中に、画像の名前や番号が見つからない</p>{close}</>);
  if (pasted.choices.length) return note(<><p role="status"><strong>表の番号：名前のどの数字か</strong></p>
    {pasted.choices.map(({image, cell, take}, at) => <button type="button" key={at} className={flow.button} onClick={take}>「{nameOf(image)}」は {cell}</button>)}{close}</>);
  const read = reading.slot && <ReadingLine reading={reading} slot={reading.slot} sent={sent} sentId={`${id}-sent`} onSent={() => setSent(!sent)}/>, sending = sent && reading.slot?.kind === "asks" && <Sent id={`${id}-sent`}/>;
  // A change by hand took the note away; what is still open about the table stays.
  if (!made || !said) return read && reading.slot?.kind !== "said" ? <>{note(<>{read}{close}</>)}{sending}</> : null;
  const named = (images: readonly string[]) => images.slice(0, NAMES).map(nameOf).join("\n"), {table, uses} = made, unitName = (kind: "animal" | "run") => kind === "animal" ? "個体" : "実験回";
  const some = (label: string, images: readonly string[]) => images.length > 0 && <button type="button" className={styles.some} title={named(images)} aria-label={`${label} ${images.length} 枚を選ぶ`} onClick={() => onSelect(images)}>{label} {images.length} 枚</button>;
  // Another column finds the images: the table is read anew by it.
  const use = (column: number, own: Use) => own === "image" && !table.columns[column].key ? pasted.find({column}) : pasted.use(withUse(made, column, own));
  const press = (text: string, does: string, take: () => Experiment) => <button type="button" className={does === "で分ける" ? flow.button : `${flow.button} ${styles.other}`} aria-label={`${text} ${does}`} onClick={() => onChange(take())}>{does}</button>;
  /** One difference by its values, with what it can be. Left alone it stays put together, and is told. */
  const fold = foldOf(said.lines), shown = all ? said.lines : fold.shown, first = shown.findIndex(({kind}) => kind === "mixed");
  const line = (own: Said["lines"][number], at: number) => <li key={`${own.kind} ${own.text} ${at}`}>
    {own.kind === "joined" ? <span>同じ番号は同じ{unitName(said.kind)}：</span> : at === first && <span>{said.grouped ? "1 つの群にまとめた" : "分けていない"}：</span>}
    <strong>{own.text}</strong>{own.take && press(own.text, own.kind === "joined" ? `で別の${unitName(said.kind)}にする` : "で分ける", own.take)}{own.count && press(own.text, `を${unitName(own.count.as)}にする`, own.count.take)}</li>;
  return <>
    {note(<>
      <p role="status"><strong>{said.text}</strong>{some("表にない画像", said.lost)}{some("群が空の画像", said.blank)}{some("行が食い違う画像", said.torn)}</p>
      <button type="button" className={flow.button} aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>列の使い方<span className={flow.arrow} aria-hidden="true"/></button>{close}
      {further(said) && <div className={styles.mixed} role="group" aria-label="まとめた違い">
        {shown.length > 0 && <ul>{shown.map(line)}</ul>}
        {fold.behind.length > 0 && <Behind behind={fold.behind} open={all} onOpen={() => setAll(!all)}/>}
        {said.divides.length > 1 && <div className={styles.divides}><span>分けたもの：</span>{said.divides.map(({text, take}) => <span key={text}><strong>{text}</strong>{press(text, "で分けない", take)}</span>)}</div>}
        {said.several.length > 0 && <span>1 枚の中で違う：{said.several.join("、")}</span>}
      </div>}
      {read}
    </>, further(said) || !!read)}
    {sending}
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
