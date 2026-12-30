"use client";
/** The everyday entrance: the analyses of the laboratory, the last used first, and a new one. The whole page takes images. */
import {useState} from "react";
import {byTime, searched, type Analysis} from "@/lib/analyses";
import AnalysisCard from "./AnalysisCard";
import type {Dropped} from "./dropped";
import {FirstAnalysis, NewAnalysisMenu} from "./NewAnalysis";
import {AccountLink, Bar, Problem} from "./Parts";
import styles from "./entry.module.css";

export default function HomeScreen({analyses, dropped: {over, problem}, onFiles}: {analyses: Analysis[]; dropped: Dropped; onFiles: (files: File[]) => void}) {
  const [search, setSearch] = useState(""), found = searched(analyses, search), any = analyses.length > 0;
  return <div className={styles.page} data-over={over || undefined}>
    <Bar middle={any && <label className={styles.find}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/></svg>
      <input type="search" aria-label="解析を検索" placeholder="解析を検索" value={search} onChange={event => setSearch(event.target.value)}/></label>}>
      {any && <NewAnalysisMenu onFiles={onFiles}/>}<AccountLink from="/"/></Bar>
    <main className={styles.home}>
      <Problem text={problem}/>
      {any ? <>
        <h1 className={styles.unseen}>解析</h1>
        <p role="status" className={found.length ? styles.unseen : styles.none}>{search.trim() && (found.length ? `${found.length} 件` : "一致する解析：なし")}</p>
        {byTime(found).map(({heading, analyses}) => <section key={heading} aria-label={heading}>
          <h2>{heading}</h2>
          <ul>{analyses.map(analysis => <li key={analysis.id}><AnalysisCard analysis={analysis}/></li>)}</ul>
        </section>)}
      </> : <FirstAnalysis onFiles={onFiles}/>}
    </main>
  </div>;
}
