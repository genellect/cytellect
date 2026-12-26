"use client";
import {useRef, type ReactNode} from "react";
import {errorCodeMessage} from "@/lib/api";
import {unfinished, type ImportView, type ImportsState} from "@/lib/workspace/imports";
import styles from "./import-report.module.css";

interface Props {
  state: ImportsState;
  /** Files that belong to an import and were not chosen with it. */
  onComplete: (id: string, files: FileList) => void;
  /** Goes on with an import that stopped, or reads it once more. */
  onResume: (id: string) => void;
  /** Ends an import that stopped, without the rest of its files. */
  onForget?: (id: string) => void;
  /** The screen itself has the buttons that choose files, and they go on with an import that stopped. */
  chosenAbove?: boolean;
  /** The pictures of an import that are used although they were set aside: all of them. */
  onUse: (id: string, pictures: string[]) => void;
  /** Why a picture was set aside, where the screen can say it better than the service. */
  reasonOf?: (picture: ImportView["aside"][number]) => string;
}
const MOST = 6;
const names = (files: readonly string[]) => files.length > MOST ? `${files.slice(0, MOST).join("、")} ほか ${files.length - MOST} 個` : files.join("、");

/** A button that asks for files or for a folder. */
function Choose({folder = false, onChoose, children}: {folder?: boolean; onChoose: (files: FileList) => void; children: ReactNode}) {
  const input = useRef<HTMLInputElement>(null);
  return <><button type="button" onClick={() => input.current?.click()}>{children}</button>
    <input ref={own => {input.current = own;if (folder) own?.setAttribute("webkitdirectory", "");}} type="file" multiple hidden onChange={event => {if (event.target.files?.length) onChoose(event.target.files);event.target.value = "";}}/></>;
}

/** What did not become an image and why, beside the images that did: it holds nothing up (docs/drafts/open-any-image/plan.md). */
export function ImportReport({state, onComplete, onResume, onUse, reasonOf, onForget, chosenAbove = false}: Props) {
  const {views, unreadable, error, under} = state;
  const waiting = under ? [] : unfinished(views), stopped = views.filter(({problem}) => problem);
  // Files that are none, such as notes in the folder, are named only when nothing else came of the choice.
  const without = views.flatMap(view => view.without_picture.map(row => ({view, row}))), told = without.filter(({view, row}) => row.why !== "not_an_image" || (!view.fields.length && view.state === "done"));
  const count = told.reduce((sum, {row}) => sum + row.files.length, 0) + unreadable.length, aside = views.flatMap(view => groupsOf(view, reasonOf).map(group => ({view, ...group}))), set = aside.reduce((sum, {pictures}) => sum + pictures.length, 0);
  if (!error && !waiting.length && !stopped.length && !count && !set) return null;
  return <section className={styles.report} aria-label="画像の読み取り">
    {error && !waiting.length && <p role="alert">{errorCodeMessage(error)}</p>}
    {waiting.map(view => <div key={view.id} role="status" className={styles.stopped}><p>{error ? errorCodeMessage(error) : "前の読み取りが途中で止まっている。同じファイルをもう一度選ぶと、続きから読む。"}</p>
      {(error || !chosenAbove) && <span>{error && <button type="button" onClick={() => onResume(view.id)}>続きから読む</button>}
        {!chosenAbove && <><Choose folder onChoose={files => onComplete(view.id, files)}>フォルダーを選ぶ</Choose><Choose onChoose={files => onComplete(view.id, files)}>ファイルを選ぶ</Choose>
          {onForget && <button type="button" onClick={() => onForget(view.id)}>残りは読まない</button>}</>}</span>}</div>)}
    {stopped.map(({id, problem}) => <div key={id} role="alert" className={styles.stopped}><p>{problem!.reason}。{problem!.next}</p><span><button type="button" onClick={() => onResume(id)}>もう一度読む</button></span></div>)}
    {count > 0 && <details><summary>画像が出なかったファイル {count} 個</summary><ul>
      {unreadable.length > 0 && <li><p>ブラウザーが開けなかったファイル。移動したか、クラウドにだけある</p><p>パソコンに保存してから、もう一度選ぶ。</p><small>{names(unreadable)}</small></li>}
      {told.map(({view, row}, index) => <li key={`${view.id} ${index}`}><p>{row.reason}</p>{row.next && <p>{row.next}</p>}
        <small>{names(row.files)}</small>
        {row.needs?.length ? <span><Choose folder onChoose={files => onComplete(view.id, files)}>フォルダーを選ぶ</Choose><Choose onChoose={files => onComplete(view.id, files)}>ファイルを選ぶ</Choose></span>
          : row.why === "time" || row.why === "memory" || row.why === "disk_full" ? <span><button type="button" onClick={() => onResume(view.id)}>もう一度読む</button></span> : null}</li>)}</ul></details>}
    {set > 0 && <details><summary>使わなかった画像 {set} 枚</summary><ul>
      {aside.map(({view, reason, pictures}) => {
        const own = new Set(pictures.map(({id}) => id)), used = pictures.every(picture => picture.used), others = view.aside.filter(picture => picture.used && !own.has(picture.id)).map(({id}) => id);
        return <li key={`${view.id} ${reason}`}><p>{reason}</p><small>{names(pictures.map(({path, picture}) => picture ? `${path}（${picture}）` : path))}</small>
          <span><button type="button" onClick={() => onUse(view.id, used ? others : [...others, ...own])}>{used ? "使わない" : "この画像も使う"}</button></span></li>;})}</ul></details>}
  </section>;
}

/** The pictures of an import that were set aside, together where the reason is the same. */
function groupsOf(view: ImportView, reasonOf: Props["reasonOf"] = ({reason}) => reason) {
  const groups = new Map<string, ImportView["aside"]>();
  for (const picture of view.aside) {const reason = reasonOf(picture);groups.set(reason, [...groups.get(reason) ?? [], picture]);}
  return [...groups].map(([reason, pictures]) => ({reason, pictures}));
}
