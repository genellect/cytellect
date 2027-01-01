"use client";
/** The two ways to choose the images of a new analysis: behind one button in the bar, or side by side while there is no analysis yet. */
import {useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject} from "react";
import {SAMPLES, sampleFiles, type SampleSet} from "@/lib/sample-images";
import styles from "./entry.module.css";

export interface Ways {folder: () => void; images: () => void}
/** `inputs` have to stay on the page while the window of the browser is open in which files are chosen, whatever the page shows meanwhile:
 * without them the files that are chosen there are lost. */
export function useFiles(onFiles: (files: File[]) => void): [Ways, ReactNode] {
  const folder = useRef<HTMLInputElement>(null), images = useRef<HTMLInputElement>(null);
  useEffect(() => {folder.current?.setAttribute("webkitdirectory", "");}, []);
  const input = (ref: RefObject<HTMLInputElement | null>, label: string) => <input ref={ref} type="file" multiple hidden aria-label={label} onChange={({currentTarget}) => {
    const files = Array.from(currentTarget.files ?? []);
    currentTarget.value = "";
    onFiles(files);
  }}/>;
  return [{folder: () => folder.current?.click(), images: () => images.current?.click()}, <>{input(folder, "フォルダー")}{input(images, "画像")}</>];
}

/** The keyboard and the pointer in a menu that a button opens. */
function useMenu(open: boolean, setOpen: (open: boolean) => void) {
  const place = useRef<HTMLDivElement>(null), button = useRef<HTMLButtonElement>(null);
  const items = () => [...place.current!.querySelectorAll<HTMLElement>("[role=menuitem]")];
  useEffect(() => {
    if (!open) return;
    items()[0].focus();
    const outside = (event: PointerEvent) => {if (!place.current!.contains(event.target as Node)) setOpen(false);};
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open, setOpen]);
  function close() {setOpen(false); button.current?.focus();}
  function move(event: KeyboardEvent) {
    const all = items(), at = all.indexOf(document.activeElement as HTMLElement);
    const to = {ArrowDown: (at + 1) % all.length, ArrowUp: (at + all.length - 1) % all.length, Home: 0, End: all.length - 1}[event.key];
    if (event.key === "Escape") close();
    else if (event.key === "Tab") return setOpen(false);
    else if (to === undefined) return;
    else all[to].focus();
    event.preventDefault();
  }
  return {place, button, close, move};
}

/** The public images for whoever has none at hand: one line, until somebody presses it. */
function Samples({onFiles}: {onFiles: (files: File[]) => void}) {
  const [open, setOpen] = useState(false), [fetches, setFetches] = useState(false), [problem, setProblem] = useState(""), about = useId();
  const {place, button, close, move} = useMenu(open, setOpen);
  // Whoever goes on with images of their own, or leaves, no longer waits for these.
  const asked = useRef<AbortController>(null);
  useEffect(() => () => asked.current?.abort(), []);
  async function take(set: SampleSet) {
    close(); setFetches(true); setProblem("");
    const {signal} = asked.current = new AbortController();
    try {
      const files = await sampleFiles(set, signal);
      if (!signal.aborted) onFiles(files);
    } catch (error) {
      if (!signal.aborted) {setFetches(false); setProblem((error as Error).message);}
    }
  }
  return <div ref={place} className={styles.samples}>
    <button ref={button} aria-haspopup="menu" aria-expanded={open} aria-disabled={fetches || undefined} onClick={() => {if (!fetches) setOpen(!open);}}>{fetches ? "見本の画像を取得中…" : "見本の画像で試す"}</button>
    {open && <div className={styles.menu}>
      <div role="menu" aria-label="見本の画像" aria-describedby={about} onKeyDown={move}>{SAMPLES.map(set => <button key={set.id} role="menuitem" tabIndex={-1} onClick={() => void take(set)}><b>{set.title}</b><span>{set.line}</span></button>)}</div>
      <p id={about}>公開の実画像（CC BY、CC0）。作者と出典は、解析の画面に出ます。</p>
    </div>}
    <div role="alert">{problem && <p className={styles.problem}>{problem}</p>}</div>
  </div>;
}

/** `focused`: whoever was at a control of the bar that has gone goes on here. */
export function FirstAnalysis({choose, onFiles, focused}: {choose: Ways; onFiles: (files: File[]) => void; focused: boolean}) {
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => {if (focused) first.current?.focus();}, [focused]);
  return <section className={styles.empty}>
    <h1>新しい解析</h1>
    <p>フォルダーごとドロップすると、群と実験回を名前から読み取ります。</p>
    <div className={styles.actions}><button ref={first} className={styles.main} onClick={choose.folder}>フォルダーを選ぶ</button><button className={styles.second} onClick={choose.images}>画像を選ぶ</button></div>
    <p>CZI、LIF、ND2、OIR、OIB、LSM、TIFF、<span className={styles.whole}>OME-TIFF</span> など</p>
    <Samples onFiles={onFiles}/>
  </section>;
}

const icon = {width: 20, height: 20, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true} as const;
export function NewAnalysisMenu({choose, open, setOpen}: {choose: Ways; open: boolean; setOpen: (open: boolean) => void}) {
  const {place, button, close, move} = useMenu(open, setOpen);
  return <div ref={place} className={styles.new}>
    <button ref={button} className={styles.main} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}
      onKeyDown={event => {if (event.key === "ArrowDown") {event.preventDefault(); setOpen(true);}}}>
      <svg {...icon} width={18} height={18}><path d="M12 5v14M5 12h14"/></svg>新しい解析</button>
    {open && <div className={styles.menu} role="menu" aria-label="新しい解析" onKeyDown={move}>
      <button role="menuitem" tabIndex={-1} onClick={() => {close(); choose.folder();}}><svg {...icon}><path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg><b>フォルダーを選ぶ</b><span>群と実験回を、名前から読み取り</span></button>
      <button role="menuitem" tabIndex={-1} onClick={() => {close(); choose.images();}}><svg {...icon}><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m3 16 5-5 4 4 3-3 6 6"/><circle cx="15.5" cy="8.5" r="1.3"/></svg><b>画像を選ぶ</b><span>CZI、LIF、ND2、OIR、TIFF など</span></button>
    </div>}
  </div>;
}
