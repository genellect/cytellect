"use client";
/** The first start, and every new analysis: the whole page takes images. */
import {useEffect, useRef} from "react";
import type {Dropped} from "./dropped";
import {AccountLink, Bar, Problem} from "./Parts";
import styles from "./entry.module.css";

const EXAMPLE = "https://doi.org/10.5281/zenodo.11237850";

/** Stays on one line. */
const Count = () => <span className={styles.whole}>核の数</span>;

export default function StartScreen({dropped: {over, problem}, onFiles}: {dropped: Dropped; onFiles: (files: File[]) => void}) {
  const images = useRef<HTMLInputElement>(null), folder = useRef<HTMLInputElement>(null), example = useRef<HTMLDialogElement>(null), title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {folder.current?.setAttribute("webkitdirectory", "");}, []);
  function chosen(input: HTMLInputElement) {
    const files = Array.from(input.files ?? []);
    input.value = "";
    onFiles(files);
  }
  // Images dropped beside the frame or on the bar count too (dropped.ts).
  return <div className={styles.page}>
    <Bar><AccountLink from="/workspace/"/></Bar>
    <main className={`${styles.stage} ${styles.drop}`} data-over={over || undefined}>
      <h1>画像をここに入れる</h1>
      <div className={styles.actions}>
        <button className={styles.main} onClick={() => folder.current?.click()}>フォルダーを選ぶ</button>
        <button className={styles.second} onClick={() => images.current?.click()}>画像を選ぶ</button>
      </div>
      <input ref={folder} type="file" multiple hidden aria-label="フォルダー" onChange={event => chosen(event.currentTarget)}/>
      <input ref={images} type="file" multiple hidden aria-label="画像" onChange={event => chosen(event.currentTarget)}/>
      <Problem text={problem}/>
      <button className={styles.example} aria-haspopup="dialog" onClick={() => {example.current?.showModal(); title.current?.focus();}}>
        <img src="/samples/example-figure.svg" width={580} height={428} alt=""/>
        <span><strong>できあがりの例を開く</strong><span>薬の濃度と<Count/>、公開画像 60 枚</span></span>
      </button>
    </main>
    <dialog ref={example} className={styles.dialog} aria-labelledby="example-title" onClick={event => {if (event.target === event.currentTarget) event.currentTarget.close();}}>
      <h2 id="example-title" ref={title} tabIndex={-1}>画像 1 枚あたりの<Count/></h2>
      <img src="/samples/example-figure.svg" width={580} height={428} alt="Paclitaxel の濃度ごとの核の数。平均は、DMSO で 20、81 nM で 5"/>
      <p>小さな点は画像 1 枚、大きな点と横線は平均。96 穴プレート 1 枚、濃度ごとに 6 枚。</p>
      <p><a href={EXAMPLE} target="_blank" rel="noopener noreferrer">画像：Calistri・Heiser、CC BY 4.0</a></p>
      <button className={styles.second} onClick={() => example.current?.close()}>閉じる</button>
    </dialog>
  </div>;
}
