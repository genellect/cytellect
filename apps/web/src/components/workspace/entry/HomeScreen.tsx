"use client";
/** The everyday entrance: the analyses of the laboratory, the last used first, and a new one. The whole page takes images. */
import {useEffect, useLayoutEffect, useReducer, useRef, useState} from "react";
import {byTime, searched, type Analysis, type Progress} from "@/lib/analyses";
import {openedFor, personal} from "@/lib/web-session";
import AnalysisCard, {Kept} from "./AnalysisCard";
import type {Dropped} from "./dropped";
import {FirstAnalysis, NewAnalysisMenu} from "./NewAnalysis";
import {AccountLink, Bar, Problem} from "./Parts";
import styles from "./entry.module.css";

/** What was searched and how far the list was moved, for 「戻る」 and a reload. The entry of the browser's history has a number alone: the words
 * are the person's, and go with their sign-out and before somebody else's screens (web-session.ts). */
export const PLACE = "cytellectList";
type ListPlace = {search: string; top: number};
const placeNumber = () => (window.history.state as Record<string, string> | null)?.[PLACE];
function places(): Record<string, ListPlace> {
  try {return JSON.parse(window.sessionStorage.getItem(personal(PLACES)) ?? "{}") as Record<string, ListPlace>;} catch {return {};}
}
const PLACES = "cytellect.list", placeNow = (): ListPlace => places()[placeNumber() ?? ""] ?? {search: "", top: 0};
function keepPlace(place: ListPlace) {
  if (!openedFor()) return;
  const number = placeNumber() ?? crypto.randomUUID();
  if (!placeNumber()) window.history.replaceState({...window.history.state, [PLACE]: number}, "");
  try {window.sessionStorage.setItem(personal(PLACES), JSON.stringify({...places(), [number]: place}));} catch {}
}
function useListPlace() {
  const [search, setSearch] = useState(() => placeNow().search);
  const keep = () => keepPlace({search, top: window.scrollY});
  const latest = useRef(keep);
  useEffect(() => {latest.current = keep;});
  // The list stands as high as it will be before any figure has come.
  useLayoutEffect(() => {
    window.history.scrollRestoration = "manual";
    window.scrollTo(0, placeNow().top);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const moved = () => {clearTimeout(timer); timer = setTimeout(() => latest.current(), 100);};
    const leaves = () => {clearTimeout(timer); latest.current();};
    window.addEventListener("scroll", moved, {passive: true}); document.addEventListener("click", leaves, true);
    return () => {clearTimeout(timer); window.removeEventListener("scroll", moved); document.removeEventListener("click", leaves, true); window.history.scrollRestoration = "auto";};
  }, []);
  return [search, (text: string) => {setSearch(text); window.scrollTo(0, 0); keepPlace({search: text, top: 0});}] as const;
}

export default function HomeScreen({analyses, working, dropped: {over, problem}, onFiles}: {analyses: Analysis[]; /** The analyses that this page still works on, with their images on the way. */ working: ReadonlyMap<string, Progress | null>; dropped: Dropped; onFiles: (files: File[]) => void}) {
  const [search, setSearch] = useListPlace(), [asksNew] = useState(() => new URLSearchParams(window.location.search).has("new"));
  // What the cards have read stays while the list is there, also of those that a search leaves out.
  const [kept] = useState(() => new Kept());
  useEffect(() => {
    kept.open();
    return () => kept.close();
  }, [kept]);
  // Another tab has looked at an analysis: its figure is no longer new.
  const [, look] = useReducer((count: number) => count + 1, 0);
  useEffect(() => {window.addEventListener("storage", look); return () => window.removeEventListener("storage", look);}, []);
  useEffect(() => {if (asksNew) window.history.replaceState(window.history.state, "", "/workspace/");}, [asksNew]);
  const found = searched(analyses, search), any = analyses.length > 0;
  return <div className={styles.page} data-over={over || undefined}>
    <Bar middle={any && <label className={styles.find}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/></svg>
      <input type="search" aria-label="解析を検索" placeholder="解析を検索" value={search} onChange={event => setSearch(event.target.value)}/></label>}>
      {any && <NewAnalysisMenu opened={asksNew} onFiles={onFiles}/>}<AccountLink from="/"/></Bar>
    <main className={styles.home}>
      <Problem text={problem}/>
      {any ? <>
        <h1 className={styles.unseen}>解析</h1>
        <p role="status" className={found.length ? styles.unseen : styles.none}>{search.trim() && (found.length ? `${found.length} 件` : "一致する解析：なし")}</p>
        {byTime(found).map(({heading, analyses}) => <section key={heading} aria-label={heading}>
          <h2>{heading}</h2>
          <ul>{analyses.map(analysis => <li key={analysis.id}><AnalysisCard analysis={analysis} kept={kept} working={working.get(analysis.id)}/></li>)}</ul>
        </section>)}
      </> : <FirstAnalysis onFiles={onFiles}/>}
    </main>
  </div>;
}
