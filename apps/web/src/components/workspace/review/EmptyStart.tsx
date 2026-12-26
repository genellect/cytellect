"use client";
import type {ReactNode} from "react";
import styles from "./empty-start.module.css";

/**
 * What to choose, shown on one field: the same 300 × 300 px region of BBBC007v1 A9 (CC0 1.0) as its DNA image and its actin
 * image. Display pictures for this screen only (apps/web/public/samples/NOTICE.json); nothing is measured from them.
 */
const SAMPLES = [
  {file: "bbbc007-a9-dna", title: "測る蛍光画像", note: "例：a9_ch01.tif · DNA"},
  {file: "bbbc007-a9-actin", title: "同じ視野の別の染色", note: "例：a9_ch02.tif · アクチン"},
] as const;

interface Props {
  disabled: boolean; onFiles: () => void; onFolder: () => void; onExperiment: () => void; onMeasured: () => void;
  /** How far the chosen files are, until the first image is there; empty when none are on their way. */
  progress: string;
  /** None while another window sends them. */
  onStop?: () => void;
  /** Why the files that were chosen gave no image. */
  report: ReactNode;
}

/** A workspace that could not be read is not an empty one: the reason, and the one thing that can be done. */
export function NotOpened({reason, disabled, onAgain}: {reason: string; disabled: boolean; onAgain: () => void}) {
  return <section className={styles.start} aria-labelledby="not-opened-heading">
    <div className={styles.startPanel} role="alert">
      <h1 id="not-opened-heading">画像を読み込めませんでした</h1>
      <p className={styles.reason}>{reason}</p>
      <div className={styles.startActions}><button type="button" className={styles.primary} disabled={disabled} onClick={onAgain}>もう一度読み込む</button></div>
    </div>
  </section>;
}

/**
 * The empty workspace (#284 W5, Issue input 1 and 優先 1–2): images are added from here, as files of any kind. The screen is a
 * start, so it is drawn on the workspace's own surface and never as an empty image stage.
 */
export function EmptyStart({disabled, onFiles, onFolder, onExperiment, onMeasured, progress, onStop, report}: Props) {
  return <section className={styles.start} aria-labelledby="empty-start-heading">
    <div className={styles.startPanel}>
      <h1 id="empty-start-heading">画像を追加</h1>
      {progress ? <div className={styles.startActions}><p className={styles.progress} role="status">{progress}</p>{onStop && <button type="button" aria-label="取り込みを中止" onClick={onStop}>中止</button>}</div>
        : <div className={styles.startActions}>
          <button type="button" className={styles.primary} disabled={disabled} onClick={onFiles}>画像を選択</button>
          <button type="button" disabled={disabled} onClick={onFolder}>フォルダーを選択</button>
        </div>}
      {report ? <div className={styles.startReport}>{report}</div> : <>
        <p className={styles.drop}><span>顕微鏡のファイルのまま、どの形式でも選べます。</span><span>ここにドロップしても追加できます。</span></p>
        <ul className={styles.samples} aria-label="選ぶ画像の見本">
          {SAMPLES.map(sample => <li key={sample.file}>
            {/* The caption beside each picture says what it is; the picture itself adds no text. */}
            <img src={`/samples/${sample.file}.webp`} width={264} height={264} alt="" decoding="async"/>
            <span><strong>{sample.title}</strong>{sample.note}</span>
          </li>)}
        </ul>
        <p className={styles.sampleSource}>見本：BBBC007v1 A9 · CC0 1.0</p></>}
      <p className={styles.alternatives}>
        <button type="button" className={styles.link} onClick={onExperiment}>実験デザインから開始</button>
        <button type="button" className={styles.link} onClick={onMeasured}>測定済みデータを使用</button>
      </p>
    </div>
  </section>;
}
