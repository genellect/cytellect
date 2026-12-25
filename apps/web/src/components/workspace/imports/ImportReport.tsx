"use client";
import {useRef, type ReactNode} from "react";
import {importsReport, type Stains, type Told} from "@/lib/workspace/import-report";
import {errorCodeMessage} from "@/lib/api";
import type {ImportItem, ImportsState} from "@/lib/workspace/imports";
import type {UnreadImage} from "@/lib/workspace/use-workspace-runtime";
import styles from "./import-report.module.css";

interface Props {
  state: Pick<ImportsState, "items" | "error">;
  /** What the researcher has put away. */
  told?: Told;
  /** The stains of the images, to tell which lack one. */
  stains?: Stains;
  /** Files that belong to an import and did not come with it. */
  onComplete: (key: string, files: FileList) => void;
  /** Goes on with an import that stopped, sends what it lacks, or reads it once more. */
  onResume: (key: string) => void;
  /** The pictures of an import that are used although they were set aside: all of them. */
  onUse: (key: string, pictures: string[]) => void;
  /** Gives up an import without images, with its files. */
  onForget?: (key: string) => void;
  /** Puts the list away. */
  onPutAway?: () => void;
  /** What an earlier version could not read, and the way to forget it. */
  unread?: readonly UnreadImage[];
  onForgetUnread?: () => void;
  /** The lists are open from the start: where the report was asked for, or is all there is to say. */
  open?: boolean;
}
const MOST = 6;
const names = (files: readonly string[]) => files.length > MOST ? `${files.slice(0, MOST).join("、")} ほか ${files.length - MOST} 個` : files.join("、");
const wordsOf = (code: string) => {const words = errorCodeMessage(code);return words === code ? errorCodeMessage("import_failed") : words;};

/** What a press does with pictures that lie aside. `instead`: they take the place of others, which come back when they are taken away again. */
const label = (instead: boolean, used: boolean, count: number) => instead ? used ? "前の画像に戻す" : "こちらを使う" : used ? "使わない" : count > 1 ? `この ${count} 枚も使う` : "この画像も使う";

/** Buttons that ask for files and for a folder. */
function Choose({onChoose}: {onChoose: (files: FileList) => void}) {
  return <>{[true, false].map(folder => <ChooseOne key={String(folder)} folder={folder} onChoose={onChoose}>{folder ? "フォルダーを選ぶ" : "ファイルを選ぶ"}</ChooseOne>)}</>;
}
function ChooseOne({folder, onChoose, children}: {folder: boolean; onChoose: (files: FileList) => void; children: ReactNode}) {
  const input = useRef<HTMLInputElement>(null);
  return <><button type="button" onClick={() => input.current?.click()}>{children}</button>
    <input ref={own => {input.current = own;if (folder) own?.setAttribute("webkitdirectory", "");}} type="file" multiple hidden onChange={event => {if (event.target.files?.length) onChoose(event.target.files);event.target.value = "";}}/></>;
}

/** What beside 「取込」 is told of: how many files and pictures, and whether there is anything to look at. */
export function reported(state: Props["state"], told: Told, unread: readonly UnreadImage[] = [], stains?: Stains): {count: number; any: boolean} {
  const {count, notSent, noImages, lacks} = importsReport(state.items, told, stains), all = count + unread.length + (state.error && !state.items.some(({error}) => error) ? 1 : 0);
  return {count: all, any: all + notSent.length + noImages.length + lacks.length > 0};
}

/** What did not become an image and why, beside the images that did: it holds nothing up (docs/drafts/open-any-image/plan.md). */
export function ImportReport({state, told = {}, stains, onComplete, onResume, onUse, onForget, onPutAway, unread = [], onForgetUnread, open = false}: Props) {
  const {items, error} = state, {halted, broken, lines, aside, lacks, notSent, noImages} = importsReport(items, told, stains);
  if (!reported(state, told, unread, stains).any) return null;
  const count = lines.reduce((sum, {files}) => sum + files.length, 0), set = aside.reduce((sum, {pictures}) => sum + pictures.length, 0), others = notSent.length + noImages.length, lacking = lacks.reduce((sum, {images}) => sum + images.length, 0);
  const viewOf = (key: string) => items.find(item => item.key === key)!.view!;
  /** An import that did not come to its end, and all that can be done with it. */
  const goOn = ({key, stage, view, missing}: ImportItem) => stage === "stopping" ? null : <span>
    {stage === "stopped" ? <button type="button" onClick={() => onResume(key)}>続ける</button> : <><Choose onChoose={files => onComplete(key, files)}/>
      {view && missing.length < view.progress.files && <button type="button" onClick={() => onResume(key)}>届いた分だけ読む</button>}</>}
    {onForget && !view?.fields.length && <button type="button" onClick={() => onForget(key)}>やめる</button>}</span>;
  return <section className={styles.report} aria-label="取り込んだファイル">
    {error && !items.some(item => item.error) && <p role="alert">{wordsOf(error)}</p>}
    {halted.map(({item, says}) => <div key={item.key} role="status" className={styles.stopped}><p>{says}</p>{item.missing.length > 0 && <small>届いていないファイル：{names(item.missing)}</small>}{goOn(item)}</div>)}
    {broken.map(({key, view}) => <div key={key} role="alert" className={styles.stopped}><p>{view!.problem!.reason}。{view!.problem!.next}</p><span><button type="button" onClick={() => onResume(key)}>もう一度読む</button></span></div>)}
    {count > 0 && <details open={open}><summary>読めなかったファイル {count} 個</summary><ul>
      {lines.map(({key, reason, next, files, help}, index) => <li key={`${key} ${index}`}><p>{reason}</p>{next && <p>{next}</p>}
        <small>{names(files)}</small>
        {help && <span>{help === "choose" ? <Choose onChoose={chosen => onComplete(key, chosen)}/> : <button type="button" onClick={() => onResume(key)}>{help === "send" ? "もう一度送る" : "もう一度読む"}</button>}</span>}</li>)}</ul></details>}
    {set > 0 && <details open={open}><summary>使わなかった画像 {set} 枚</summary><ul>
      {aside.map(({key, reason, pictures}) => {
        const own = new Set(pictures.map(({id}) => id)), used = pictures.every(picture => picture.used), rest = viewOf(key).aside.filter(picture => picture.used && !own.has(picture.id)).map(({id}) => id);
        return <li key={`${key} ${reason}`}><p>{reason}</p><small>{names(pictures.map(({path, picture}) => picture ? `${path}（${picture}）` : path))}</small>
          <span><button type="button" onClick={() => onUse(key, used ? rest : [...rest, ...own])}>{label(pictures[0].why === "instead", used, pictures.length)}</button></span></li>;})}</ul></details>}
    {lacking > 0 && <details open={open}><summary>ほかの画像にある染色がない画像 {lacking} 枚</summary><ul>
      {lacks.map(({key, stains: missing, images}) => <li key={`${key} ${missing.join()}`}><p>{missing.join("、")} がない</p><small>{names(images)}</small><span><Choose onChoose={chosen => onComplete(key, chosen)}/></span></li>)}</ul></details>}
    {others > 0 && <details open={open && !count && !set}><summary>画像ではないファイル {others} 個</summary><ul>
      {notSent.length > 0 && <li><p>画像ではないので送っていない</p><small>{names(notSent)}</small></li>}
      {noImages.length > 0 && <li><p>送ったファイルのうち、画像ではなかったもの</p><small>{names(noImages)}</small></li>}</ul></details>}
    {unread.length > 0 && <details open={open}><summary>前の版で読めなかった画像 {unread.length} 枚</summary><ul>
      <li><p>もう一度選ぶと、いまの版で読めることがある。</p><small>{names(unread.map(({names: own}) => own.length ? own.join("、") : "名前の記録なし"))}</small>
        <span><button type="button" onClick={onForgetUnread}>記録を消す</button></span></li></ul></details>}
    {onPutAway && count + set + others + lacking > 0 && <button type="button" className={styles.forget} onClick={onPutAway}>この一覧を消す</button>}
  </section>;
}
