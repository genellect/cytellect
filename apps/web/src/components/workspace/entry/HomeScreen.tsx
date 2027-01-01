"use client";
/** The everyday entrance: the analyses of the laboratory, the last used first, and a new one. The whole page takes images. */
import {useEffect, useLayoutEffect, useReducer, useRef, useState} from "react";
import {byTime, searched, type Analysis, type Progress} from "@/lib/analyses";
import {openedFor, personal} from "@/lib/web-session";
import AnalysisCard, {Kept} from "./AnalysisCard";
import type {Dropped} from "./dropped";
import {FirstAnalysis, NewAnalysisMenu, useFiles} from "./NewAnalysis";
import {AccountLink, Bar, Problem, Unread} from "./Parts";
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
function useListPlace(stands: boolean) {
  const [search, setSearch] = useState(""), [stood, setStood] = useState(false);
  // Whose list it is, and with it what was searched, is known once it stands. What was typed meanwhile stays.
  if (stood !== stands) {setStood(stands); if (stands && !search) setSearch(placeNow().search);}
  const latest = useRef({search, keep() {}});
  useLayoutEffect(() => {latest.current = {search, keep: () => keepPlace({search, top: window.scrollY})};});
  // The list stands as high as it will be before any figure has come.
  useLayoutEffect(() => {
    window.history.scrollRestoration = "manual";
    return () => {window.history.scrollRestoration = "auto";};
  }, []);
  useLayoutEffect(() => {
    if (!stands) return;
    const place = placeNow();
    // Whoever has typed or moved meanwhile stays where they are.
    if (place.search !== latest.current.search) latest.current.keep(); else if (place.top && !window.scrollY) window.scrollTo(0, place.top);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const moved = () => {clearTimeout(timer); timer = setTimeout(() => latest.current.keep(), 100);};
    const leaves = () => {clearTimeout(timer); latest.current.keep();};
    window.addEventListener("scroll", moved, {passive: true}); document.addEventListener("click", leaves, true);
    return () => {clearTimeout(timer); window.removeEventListener("scroll", moved); document.removeEventListener("click", leaves, true);};
  }, [stands]);
  return [search, (text: string) => {setSearch(text); window.scrollTo(0, 0); keepPlace({search: text, top: 0});}] as const;
}

const NO_WORK: ReadonlyMap<string, Progress | null> = new Map();
interface Props {
  /** null: not known yet. The frame stands, and can be used. */ analyses: Analysis[] | null; error?: string; failures?: string; onRetry?: () => void;
  /** Another number each time that 「戻る」 or 「進む」 leads here. */ steps?: number;
  /** The analyses that this page still works on, with their images on the way. */ working?: ReadonlyMap<string, Progress | null>;
  dropped: Dropped; onFiles: (files: File[]) => void;
}
/** What waits says nothing on the screen, until the service has not answered for some seconds: it may have to start. */
const SILENT_MS = 5000;
export default function HomeScreen({steps = 0, analyses, error, failures, onRetry, working = NO_WORK, dropped: {over, problem}, onFiles}: Props) {
  const [search, setSearch] = useListPlace(!!analyses), [asksNew] = useState(() => typeof window !== "undefined" && new URLSearchParams(window.location.search).has("new"));
  // Whoever asks for a new analysis inside another one finds the menu open.
  const [open, setOpen] = useState(asksNew), [choose, inputs] = useFiles(onFiles);
  // What the cards have read stays while the list is there, also of those that a search leaves out.
  const [kept] = useState(() => new Kept());
  useEffect(() => {
    kept.open();
    return () => kept.close();
  }, [kept]);
  // What was typed before the scripts came is on the screen, and React does not know it.
  const field = useRef<HTMLInputElement>(null), type = useRef(setSearch);
  useLayoutEffect(() => {if (field.current?.value) type.current(field.current.value);}, []);
  // Another tab has looked at an analysis: its figure is no longer new.
  const [, look] = useReducer((count: number) => count + 1, 0);
  useEffect(() => {window.addEventListener("storage", look); return () => window.removeEventListener("storage", look);}, []);
  useEffect(() => {if (asksNew) window.history.replaceState(window.history.state, "", "/workspace/");}, [asksNew]);
  const waits = !analyses, [long, setLong] = useState(false);
  useEffect(() => {
    if (!waits) return;
    const timer = setTimeout(() => setLong(true), SILENT_MS);
    return () => clearTimeout(timer);
  }, [waits]);
  // Who has asked again goes on in the list: the button that had the focus is gone.
  const main = useRef<HTMLElement>(null), again = useRef(false);
  useLayoutEffect(() => {
    if (!waits && again.current && document.activeElement === document.body) main.current?.focus({preventScroll: true});
    again.current = false;
  }, [waits]);
  // After 「戻る」 the keyboard goes on in the list, whose name is read out. (The place in it stays.)
  useEffect(() => {if (steps && !asksNew) main.current?.focus({preventScroll: true});}, [steps, asksNew]);
  // Without an analysis the bar has nothing to look for and no menu, unless that is open: it goes when it is closed. Who was there goes on in the page.
  const found = searched(analyses ?? [], search), none = analyses?.length === 0, tools = !none || open, [inBar, setInBar] = useState(false);
  const status = waits ? long ? "サービスに接続中…" : "読み込み中…" : search.trim() || long ? found.length || !search.trim() ? `${found.length} 件` : "一致する解析：なし" : "";
  return <div className={styles.page} data-over={over || undefined}>
    <Bar middle={tools ? <label className={styles.find} onFocus={() => setInBar(true)} onBlur={() => setInBar(false)}>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/></svg>
      <input ref={field} type="search" aria-label="解析を検索" placeholder="解析を検索" value={search} onChange={event => setSearch(event.target.value)}/></label> : <span className={styles.find}/>}>
      {tools && <span className={styles.open} onFocus={() => setInBar(true)} onBlur={() => setInBar(false)}><NewAnalysisMenu choose={choose} open={open} setOpen={setOpen}/></span>}<AccountLink from="/"/></Bar>
    {inputs}
    <main ref={main} tabIndex={-1} aria-label="解析の一覧" className={styles.home}>
      <Problem text={problem}/>
      {none ? <FirstAnalysis choose={choose} onFiles={onFiles} focused={inBar && !tools}/> : <>
        <h1 className={styles.unseen}>解析</h1>
        {error && waits ? <div className={styles.sheet}><Unread error={error} failures={failures} onRetry={() => {again.current = true; onRetry?.();}}/></div>
          : <p role="status" className={waits && long ? styles.silence : waits || found.length ? styles.unseen : styles.none}>{status}</p>}
        {waits && !error && <Places/>}
        {byTime(found).map(({heading, analyses}) => <section key={heading} aria-label={heading}>
          <h2>{heading}</h2>
          <ul>{analyses.map(analysis => <li key={analysis.id}><AnalysisCard analysis={analysis} kept={kept} working={working.get(analysis.id)}/></li>)}</ul>
        </section>)}
      </>}
    </main>
  </div>;
}
/** Where the first analyses will stand, in their sizes: nothing moves when they come. */
const Places = () => <section className={styles.places} aria-hidden="true"><h2><i/></h2>
  <ul>{[0, 1, 2, 3, 4, 5].map(place => <li key={place}><span className={styles.plate}/><strong><i/></strong><small><i/></small></li>)}</ul></section>;
