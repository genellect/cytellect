"use client";
import {useRef, useState, type ReactNode} from "react";
import {importsReport, type Stains, type Told} from "@/lib/workspace/import-report";
import {errorCodeMessage} from "@/lib/api";
import {sampleFiles, sampleOf, type SampleSet} from "@/lib/sample-images";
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
  onComplete: (key: string, files: ArrayLike<File>) => void;
  /** Goes on with an import that stopped, sends what it lacks, or reads it once more. */
  onResume: (key: string) => void;
  /** Uses pictures of an import that were set aside, or sets them aside again. */
  onUse: (key: string, pictures: string[], used: boolean) => void;
  /** Takes files out of an import, by their numbers. */
  onTakeOut?: (key: string, numbers: number[]) => void;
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
/** In the order of their numbers, whatever order they were read in. */
const names = (given: readonly string[], between = "、") => {const files = [...given].sort((one, other) => one.localeCompare(other, "ja", {numeric: true}));return files.length > MOST ? `${files.slice(0, MOST).join(between)} ほか ${files.length - MOST} 個` : files.join(between);};
const total = (lines: ReadonlyArray<{pictures: readonly unknown[]}>) => lines.reduce((sum, {pictures}) => sum + pictures.length, 0);
const wordsOf = (code: string) => {const words = errorCodeMessage(code);return words === code ? errorCodeMessage("import_failed") : words;};

/** Forgets files that gave no image. Those of the researcher stay where they are, so nothing is asked before. The line goes with its button:
 * who works with the keyboard stays in the list. */
const TakeOut = ({files, onPress}: {files: readonly string[]; onPress: () => void}) => <button type="button" onClick={event => {event.currentTarget.closest("section")?.focus();onPress();}}>{files.length > 1 ? `この ${files.length} 個を取り込みから外す` : "取り込みから外す"}</button>;

/** What a press does with pictures that lie aside. `instead`: they take the place of others, which come back when they are taken away again. */
const label = (instead: boolean, used: boolean, count: number) => instead ? used ? "前の画像に戻す" : "こちらを使う" : used ? "使わない" : count > 1 ? `この ${count} 枚も使う` : "この画像も使う";

/** Buttons that ask for files, and for a folder where one may be meant. */
function Choose({folders = true, onChoose}: {folders?: boolean; onChoose: (files: FileList) => void}) {
  return <>{(folders ? [true, false] : [false]).map(folder => <ChooseOne key={String(folder)} folder={folder} onChoose={onChoose}>{folder ? "フォルダーを選ぶ" : "ファイルを選ぶ"}</ChooseOne>)}</>;
}
function ChooseOne({folder, onChoose, children}: {folder: boolean; onChoose: (files: FileList) => void; children: ReactNode}) {
  const input = useRef<HTMLInputElement>(null);
  return <><button type="button" onClick={() => input.current?.click()}>{children}</button>
    <input ref={own => {input.current = own;if (folder) own?.setAttribute("webkitdirectory", "");}} type="file" multiple hidden onChange={event => {if (event.target.files?.length) onChoose(event.target.files);event.target.value = "";}}/></>;
}

/** The same for the images of 「見本の画像で試す」, which nobody has as files of their own. */
function FetchSample({set, onFiles}: {set: SampleSet; onFiles: (files: File[]) => void}) {
  const [fetches, setFetches] = useState(false), [problem, setProblem] = useState("");
  return <><button type="button" aria-disabled={fetches || undefined} onClick={() => {
    if (fetches) return;
    setFetches(true); setProblem("");
    void sampleFiles(set).then(onFiles, (error: Error) => setProblem(error.message)).finally(() => setFetches(false));
  }}>{fetches ? "見本の画像を取得中…" : "見本の画像をもう一度取る"}</button>{problem && <small role="alert">{problem}</small>}</>;
}

/** What beside 「取込」 is told of: how many files and pictures, and whether there is anything to look at. */
export function reported(state: Props["state"], told: Told, unread: readonly UnreadImage[] = [], stains?: Stains): {count: number; any: boolean} {
  const {count, notSent, noImages, lacks} = importsReport(state.items, told, stains), all = count + unread.length + (state.error && !state.items.some(({error}) => error) ? 1 : 0);
  return {count: all, any: all + notSent.length + noImages.length + lacks.length > 0};
}

/** What did not become an image and why, beside the images that did: it holds nothing up (docs/drafts/open-any-image/plan.md). */
export function ImportReport({state, told = {}, stains, onComplete, onResume, onUse, onTakeOut, onForget, onPutAway, unread = [], onForgetUnread, open = false}: Props) {
  const {items, error} = state, {halted, broken, lines, aside, lacks, notSent, noImages, settled} = importsReport(items, told, stains);
  if (!reported(state, told, unread, stains).any) return null;
  const count = lines.reduce((sum, {files}) => sum + files.length, 0), usedAside = aside.filter(({pictures}) => pictures.every(({used}) => used)), unusedAside = aside.filter(line => !usedAside.includes(line)), none = noImages.reduce((sum, {files}) => sum + files.length, 0), others = notSent.length + none, lacking = lacks.reduce((sum, {images}) => sum + images.length, 0);
  /** An import that did not come to its end, and all that can be done with it. */
  const goOn = ({key, stage, view, missing}: ImportItem) => {const sample = sampleOf(missing);return stage === "stopping" ? null : <span>
    {stage === "stopped" ? <button type="button" onClick={() => onResume(key)}>続ける</button> : <>{sample ? <FetchSample set={sample} onFiles={files => onComplete(key, files)}/> : <Choose onChoose={files => onComplete(key, files)}/>}
      {view && missing.length < view.progress.files && <button type="button" onClick={() => onResume(key)}>届いた分だけ読む</button>}</>}
    {onForget && !view?.fields.length && <button type="button" onClick={() => onForget(key)}>やめる</button>}</span>;};
  return <section className={styles.report} aria-label="取り込んだファイル" tabIndex={-1}>
    {error && !items.some(item => item.error) && <p role="alert">{wordsOf(error)}</p>}
    {halted.map(({item, says}) => <div key={item.key} role="status" className={styles.stopped}><p>{says}</p>{item.missing.length > 0 && <small>届いていないファイル：{names(item.missing)}</small>}{goOn(item)}</div>)}
    {broken.map(({key, view}) => <div key={key} role="alert" className={styles.stopped}><p>{view!.problem!.reason}。{view!.problem!.next}</p><span><button type="button" onClick={() => onResume(key)}>もう一度読む</button></span></div>)}
    {count > 0 && <details open={open}><summary>読めなかったファイル {count} 個</summary><ul>
      {lines.map(({key, reason, next, files, help, numbers}, index) => {const chosen = help === "file" || help === "folder", sample = chosen && sampleOf(files);return <li key={`${key} ${index}`}><p>{reason}</p>{next && !sample && <p>{next}</p>}
        <small>{names(files)}</small>
        {(help || onTakeOut && numbers.length > 0) && <span>{sample ? <FetchSample set={sample} onFiles={files => onComplete(key, files)}/> : chosen ? <Choose folders={help === "folder"} onChoose={files => onComplete(key, files)}/> : help && <button type="button" onClick={() => onResume(key)}>{help === "send" ? "もう一度送る" : "もう一度読む"}</button>}
          {onTakeOut && numbers.length > 0 && <TakeOut files={files} onPress={() => onTakeOut(key, numbers)}/>}</span>}</li>;})}</ul></details>}
    {[{title: "使わなかった画像", lines: unusedAside}, {title: "一覧から選んで使った画像", lines: usedAside}].map(({title, lines: own}) => own.length > 0 && <details key={title} open={open}><summary>{title} {total(own)} 枚</summary><ul>
      {own.map(({key, reason, pictures}) => {
        const used = pictures.every(picture => picture.used);
        return <li key={`${key} ${reason}`}><p>{reason}</p><small className={styles.lines}>{names(pictures.map(({path, picture}) => picture ? `${path}（${picture}）` : path), "\n")}</small>
          <span><button type="button" onClick={() => onUse(key, pictures.map(({id}) => id), !used)}>{label(pictures[0].why === "instead", used, pictures.length)}</button></span></li>;})}</ul></details>)}
    {lacking > 0 && <details open={open}><summary>ほかの画像にある染色がない画像 {lacking} 枚</summary><ul>
      {lacks.map(({key, stains: missing, images}) => <li key={`${key} ${missing.join()}`}><p>{missing.join("、")} がない</p><small>{names(images)}</small><span><Choose onChoose={chosen => onComplete(key, chosen)}/></span></li>)}</ul></details>}
    {others > 0 && <details open={open && !count && !unusedAside.length}><summary>画像ではないファイル {others} 個</summary><ul>
      {notSent.length > 0 && <li><p>画像ではないので送っていない</p><small>{names(notSent)}</small></li>}
      {noImages.map(({key, files, numbers}) => <li key={key}><p>送ったファイルのうち、画像ではなかったもの</p><small>{names(files)}</small>{onTakeOut && <span><TakeOut files={files} onPress={() => onTakeOut(key, numbers)}/></span>}</li>)}</ul></details>}
    {unread.length > 0 && <details open={open}><summary>前の版で読めなかった画像 {unread.length} 枚</summary><ul>
      <li><p>もう一度選ぶと、いまの版で読めることがある。</p><small>{names(unread.map(({names: own}) => own.length ? own.join("、") : "名前の記録なし"))}</small>
        <span><button type="button" onClick={onForgetUnread}>記録を消す</button></span></li></ul></details>}
    {onPutAway && settled && <button type="button" className={styles.forget} onClick={onPutAway}>この一覧を消す</button>}
  </section>;
}
