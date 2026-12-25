"use client";
import {useRef, type ReactNode} from "react";
import {errorCodeMessage} from "@/lib/api";
import type {ImportView, ImportsState} from "@/lib/workspace/imports";
import type {UnreadImage} from "@/lib/workspace/use-workspace-runtime";
import styles from "./import-report.module.css";

interface Props {
  state: ImportsState;
  /** Files that belong to an import and were not chosen with it. */
  onComplete: (id: string, files: FileList) => void;
  /** Goes on with an import that stopped, or reads it once more. */
  onResume: (id: string) => void;
  /** The pictures of an import that are used although they were set aside: all of them. */
  onUse: (id: string, pictures: string[]) => void;
  /** Gives up an import that gave no image, with its files: one that did not arrive whole, or one that was chosen by mistake. */
  onForget?: (id: string) => void;
  /** What an earlier version could not read, and the way to forget it. */
  unread?: readonly UnreadImage[];
  onForgetUnread?: () => void;
  /** The lists are open from the start: where the report was asked for, or is all there is to say. */
  open?: boolean;
}
const MOST = 6;
const names = (files: readonly string[]) => files.length > MOST ? `${files.slice(0, MOST).join("、")} ほか ${files.length - MOST} 個` : files.join("、");
/** What helps: choosing what is lacking, or reading once more. */
const LACKING = new Set(["companions_missing", "part_of_another", "not_received"]), ONCE_MORE = new Set(["failed", "memory", "time", "disk_full"]);
const wordsOf = (code: string) => {const words = errorCodeMessage(code);return words === code ? errorCodeMessage("import_failed") : words;};

/** Buttons that ask for files and for a folder. */
function Choose({onChoose}: {onChoose: (files: FileList) => void}) {
  return <>{[true, false].map(folder => <ChooseOne key={String(folder)} folder={folder} onChoose={onChoose}>{folder ? "フォルダーを選ぶ" : "ファイルを選ぶ"}</ChooseOne>)}</>;
}
function ChooseOne({folder, onChoose, children}: {folder: boolean; onChoose: (files: FileList) => void; children: ReactNode}) {
  const input = useRef<HTMLInputElement>(null);
  return <><button type="button" onClick={() => input.current?.click()}>{children}</button>
    <input ref={own => {input.current = own;if (folder) own?.setAttribute("webkitdirectory", "");}} type="file" multiple hidden onChange={event => {if (event.target.files?.length) onChoose(event.target.files);event.target.value = "";}}/></>;
}

/** The rows about files that gave no image. Files that are none, such as notes in the folder, are named only when nothing
 * else came of the choice, and a file that was chosen again is told of by the later import. */
function toldOf(views: ImportsState["views"]) {
  return views.flatMap((view, at) => {
    const later = new Set(views.slice(at + 1).flatMap(({fields, aside, without_picture}) => [...fields, ...aside].map(({path}) => path).concat(without_picture.flatMap(({files}) => files))));
    return view.without_picture.filter(row => row.why !== "not_an_image" || (!view.fields.length && view.state === "done")).flatMap(row => {
      const files = row.files.filter(path => !later.has(path));
      return files.length ? [{view, row: {...row, files}}] : [];
    });
  });
}
/** Imports that did not come to their end and that nothing goes on with: the page was closed, or the connection ended. */
const haltedOf = ({views, under}: ImportsState) => under ? [] : views.filter(({state}) => state === "receiving" || state === "queued" || state === "reading");
/** How many files and pictures the report is about; 0 when there is nothing to say. */
export const reported = (state: ImportsState, unread: readonly UnreadImage[] = []) => toldOf(state.views).reduce((sum, {row}) => sum + row.files.length, 0) + state.unreadable.length
  + state.views.reduce((sum, {aside}) => sum + aside.length, 0) + state.views.filter(({problem}) => problem).length + (haltedOf(state).length || (state.error && !state.under ? 1 : 0)) + unread.length;

/** What did not become an image and why, beside the images that did: it holds nothing up (docs/drafts/open-any-image/plan.md). */
export function ImportReport({state, onComplete, onResume, onUse, onForget, unread = [], onForgetUnread, open = false}: Props) {
  const {views, unreadable, error, under} = state;
  if (!reported(state, unread)) return null;
  const halted = haltedOf(state), stopped = under ? [] : views.filter(({problem}) => problem);
  // One that gave some images keeps its files with them.
  const empty = under ? [] : views.filter(view => !view.fields.length && !halted.includes(view) && view.without_picture.length + view.aside.length > 0);
  const told = toldOf(views), count = told.reduce((sum, {row}) => sum + row.files.length, 0) + unreadable.length;
  const aside = views.flatMap(view => groupsOf(view).map(group => ({view, ...group}))), set = aside.reduce((sum, {pictures}) => sum + pictures.length, 0);
  return <section className={styles.report} aria-label="取り込んだファイル">
    {error && !under && !halted.length && <p role="alert">{wordsOf(error)}</p>}
    {halted.map(view => <div key={view.id} role="status" className={styles.stopped}>
      <p>{error ? wordsOf(error) : view.state === "receiving" ? "前の取り込みが、途中で止まっている。同じファイルをもう一度選ぶと、続きから始まる。" : "前の読み取りが、途中で止まっている。"}</p>
      <span>{error || view.state !== "receiving" ? <button type="button" onClick={() => onResume(view.id)}>続ける</button> : <Choose onChoose={files => onComplete(view.id, files)}/>}
        {onForget && view.state === "receiving" && !view.fields.length && <button type="button" onClick={() => onForget(view.id)}>やめる</button>}</span></div>)}
    {stopped.map(({id, problem}) => <div key={id} role="alert" className={styles.stopped}><p>{problem!.reason}。{problem!.next}</p><span><button type="button" onClick={() => onResume(id)}>もう一度読む</button></span></div>)}
    {count > 0 && <details open={open}><summary>画像が出なかったファイル {count} 個</summary><ul>
      {unreadable.length > 0 && <li><p>ブラウザーが開けなかったファイル。移動したか、クラウドにだけある</p><p>パソコンに保存してから、もう一度選ぶ。</p><small>{names(unreadable)}</small></li>}
      {told.map(({view, row}, index) => <li key={`${view.id} ${index}`}><p>{row.reason}</p>{row.next && <p>{row.next}</p>}
        <small>{names(row.files)}</small>
        {LACKING.has(row.why) ? <span><Choose onChoose={files => onComplete(view.id, files)}/></span>
          : ONCE_MORE.has(row.why) ? <span><button type="button" onClick={() => onResume(view.id)}>もう一度読む</button></span> : null}</li>)}</ul></details>}
    {set > 0 && <details open={open}><summary>使わなかった画像 {set} 枚</summary><ul>
      {aside.map(({view, reason, pictures}) => {
        const own = new Set(pictures.map(({id}) => id)), used = pictures.every(picture => picture.used), others = view.aside.filter(picture => picture.used && !own.has(picture.id)).map(({id}) => id);
        return <li key={`${view.id} ${reason}`}><p>{reason}</p><small>{names(pictures.map(({path, picture}) => picture ? `${path}（${picture}）` : path))}</small>
          <span><button type="button" onClick={() => onUse(view.id, used ? others : [...others, ...own])}>{used ? "使わない" : "この画像も使う"}</button></span></li>;})}</ul></details>}
    {unread.length > 0 && <details open={open}><summary>前の版で読めなかった画像 {unread.length} 枚</summary><ul>
      <li><p>もう一度選ぶと、いまの版で読めることがある。</p><small>{names(unread.map(({names: own}) => own.length ? own.join("、") : "名前の記録なし"))}</small>
        <span><button type="button" onClick={onForgetUnread}>記録を消す</button></span></li></ul></details>}
    {onForget && empty.length > 0 && <button type="button" className={styles.forget} onClick={() => {for (const {id} of empty) onForget(id);}}>画像が出なかった取り込みを消す</button>}
  </section>;
}

/** The pictures of an import that were set aside, together where the reason is the same. */
function groupsOf(view: ImportView) {
  const groups = new Map<string, ImportView["aside"]>();
  for (const picture of view.aside) groups.set(picture.reason, [...groups.get(picture.reason) ?? [], picture]);
  return [...groups].map(([reason, pictures]) => ({reason, pictures}));
}
