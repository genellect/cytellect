"use client";
/** The first screen: a new analysis, and beside it the laboratory's analyses, or an example while there is none. The whole page takes images. */
import {useEffect, useRef, useState} from "react";
import type {Analysis} from "@/lib/analyses";
import AnalysisSheet from "./AnalysisSheet";
import type {Dropped} from "./dropped";
import Example from "./Example";
import {AccountLink, Bar, Problem} from "./Parts";
import styles from "./entry.module.css";

function NewAnalysis({first, problem, onFiles}: {first?: boolean; problem: string; onFiles: (files: File[]) => void}) {
  const images = useRef<HTMLInputElement>(null), folder = useRef<HTMLInputElement>(null), Heading = first ? "h1" : "h2";
  useEffect(() => {folder.current?.setAttribute("webkitdirectory", "");}, []);
  function chosen(input: HTMLInputElement) {
    const files = Array.from(input.files ?? []);
    input.value = "";
    onFiles(files);
  }
  return <section className={`${styles.sheet} ${styles.new}`} aria-labelledby="new">
    <Heading id="new">新しい解析</Heading>
    <p>顕微鏡のファイルを、フォルダーごと追加。<br/>群と実験回は、名前から読み取ります。</p>
    <div className={styles.actions}>
      <button className={styles.main} onClick={() => folder.current?.click()}>フォルダーを選ぶ</button>
      <button className={styles.second} onClick={() => images.current?.click()}>画像を選ぶ</button>
    </div>
    <input ref={folder} type="file" multiple hidden aria-label="フォルダー" onChange={event => chosen(event.currentTarget)}/>
    <input ref={images} type="file" multiple hidden aria-label="画像" onChange={event => chosen(event.currentTarget)}/>
    <Problem text={problem}/>
    <dl><div data-drop><dt>ドロップ</dt><dd>画面のどこでも</dd></div><div><dt>形式</dt><dd>CZI、LIF、ND2、OIR、OIB、LSM、TIFF、OME-TIFF など</dd></div></dl>
  </section>;
}

/** With more analyses than this, they can be searched. */
const FEW = 10;
const plain = (text: string) => text.normalize("NFKC").toLowerCase();

export default function HomeScreen({analyses, dropped: {over, problem}, onFiles}: {analyses: Analysis[]; dropped: Dropped; onFiles: (files: File[]) => void}) {
  const [search, setSearch] = useState("");
  const found = analyses.filter(({title}) => plain(title).includes(plain(search.trim())));
  return <div className={styles.page} data-over={over || undefined}>
    <Bar><AccountLink from="/"/></Bar>
    {!analyses.length ? <main className={styles.first}><NewAnalysis first problem={problem} onFiles={onFiles}/><Example/></main>
      : <main className={styles.home}>
        <div className={styles.head}><h1>解析</h1><span role="status">{search.trim() ? `${found.length} / ${analyses.length}` : analyses.length}</span>
          {analyses.length > FEW && <input type="search" aria-label="名前で検索" placeholder="名前で検索" value={search} onChange={event => setSearch(event.target.value)}/>}</div>
        <ul className={styles.list}>
          <li><NewAnalysis problem={problem} onFiles={onFiles}/></li>
          {found.map(analysis => <li key={analysis.id}><AnalysisSheet analysis={analysis}/></li>)}
        </ul>
      </main>}
  </div>;
}
