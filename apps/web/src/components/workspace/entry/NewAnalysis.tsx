"use client";
/** The two ways to choose the images of a new analysis: behind one button in the bar, or side by side while there is no analysis yet. */
import {useEffect, useRef, useState, type KeyboardEvent, type RefObject} from "react";
import styles from "./entry.module.css";

type Files = {onFiles: (files: File[]) => void};
function useFiles({onFiles}: Files) {
  const folder = useRef<HTMLInputElement>(null), images = useRef<HTMLInputElement>(null);
  useEffect(() => {folder.current?.setAttribute("webkitdirectory", "");}, []);
  const input = (ref: RefObject<HTMLInputElement | null>, label: string) => <input ref={ref} type="file" multiple hidden aria-label={label} onChange={({currentTarget}) => {
    const files = Array.from(currentTarget.files ?? []);
    currentTarget.value = "";
    onFiles(files);
  }}/>;
  return {chooseFolder: () => folder.current?.click(), chooseImages: () => images.current?.click(), inputs: <>{input(folder, "フォルダー")}{input(images, "画像")}</>};
}

export function FirstAnalysis({onFiles}: Files) {
  const {chooseFolder, chooseImages, inputs} = useFiles({onFiles});
  return <section className={styles.empty}>
    <h1>新しい解析</h1>
    <p>フォルダーごとドロップすると、群と実験回を名前から読み取ります。</p>
    <div className={styles.actions}><button className={styles.main} onClick={chooseFolder}>フォルダーを選ぶ</button><button className={styles.second} onClick={chooseImages}>画像を選ぶ</button></div>
    <p>CZI、LIF、ND2、OIR、OIB、LSM、TIFF、<span className={styles.whole}>OME-TIFF</span> など</p>{inputs}
  </section>;
}

const icon = {width: 20, height: 20, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true} as const;
/** `opened`: whoever asks for a new analysis inside another one finds the menu open. */
export function NewAnalysisMenu({onFiles, opened}: Files & {opened: boolean}) {
  const {chooseFolder, chooseImages, inputs} = useFiles({onFiles});
  const [open, setOpen] = useState(opened), place = useRef<HTMLDivElement>(null), button = useRef<HTMLButtonElement>(null);
  const items = () => [...place.current!.querySelectorAll<HTMLElement>("[role=menuitem]")];
  useEffect(() => {
    if (!open) return;
    items()[0].focus();
    const outside = (event: PointerEvent) => {if (!place.current!.contains(event.target as Node)) setOpen(false);};
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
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
  return <div ref={place} className={styles.new}>
    <button ref={button} className={styles.main} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}
      onKeyDown={event => {if (event.key === "ArrowDown") {event.preventDefault(); setOpen(true);}}}>
      <svg {...icon} width={18} height={18}><path d="M12 5v14M5 12h14"/></svg>新しい解析</button>
    {open && <div className={styles.menu} role="menu" aria-label="新しい解析" onKeyDown={move}>
      <button role="menuitem" tabIndex={-1} onClick={() => {close(); chooseFolder();}}><svg {...icon}><path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg><b>フォルダーを選ぶ</b><span>群と実験回を、名前から読み取り</span></button>
      <button role="menuitem" tabIndex={-1} onClick={() => {close(); chooseImages();}}><svg {...icon}><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m3 16 5-5 4 4 3-3 6 6"/><circle cx="15.5" cy="8.5" r="1.3"/></svg><b>画像を選ぶ</b><span>CZI、LIF、ND2、OIR、TIFF など</span></button>
    </div>}{inputs}
  </div>;
}
