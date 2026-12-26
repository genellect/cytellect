"use client";
import {useState} from "react";
import type {Stain} from "@/lib/flow/measures";
import {EditableName, Menu} from "./Menu";
import styles from "./flow.module.css";

interface Props {
  nuclear: Stain | null; others: readonly Stain[];
  colour: (stain: string) => string;
  /** The stains shown in the images. */
  seen: ReadonlySet<string>; onSee: (stain: string, on: boolean) => void;
  onName: (stain: string, text: string) => void;
  /** Another stain shows the nuclei: they are found again. */
  onNuclear: (stain: string) => void;
}

/** Which colour shows the nuclei, which are shown in the images, and what they are called. */
export function Stains({nuclear, others, colour, seen, onSee, onName, onNuclear}: Props) {
  const stains = nuclear ? [nuclear, ...others] : others;
  return <>
    {nuclear && others.length > 0 && <Menu label={`核の色：${nuclear.label}`} choices={stains.map(({id, label}) => ({key: id, label, chosen: id === nuclear.id, onChoose: () => {if (id !== nuclear.id) onNuclear(id);}}))}/>}
    <span className={styles.stains} role="group" aria-label="見る色">{stains.map(stain => <Chip key={stain.id} stain={stain} colour={colour(stain.id)} shown={seen.has(stain.id)} onSee={on => onSee(stain.id, on)} onName={text => onName(stain.id, text)}/>)}</span>
  </>;
}

function Chip({stain: {label}, colour, shown, onSee, onName}: {stain: Stain; colour: string; shown: boolean; onSee: (on: boolean) => void; onName: (text: string) => void}) {
  const [naming, setNaming] = useState(false);
  if (naming) return <span className={styles.stain}><EditableName name={label} label="染色" open onRename={onName} onDone={() => setNaming(false)}/></span>;
  return <span className={styles.stain} data-shown={shown || undefined}>
    <label><input type="checkbox" checked={shown} onChange={event => onSee(event.target.checked)}/><i style={{background: shown ? colour : undefined}} aria-hidden="true"/><span>{label}</span></label>
    <button type="button" aria-label={`${label} の名前を変える`} title="名前を変える" onClick={() => setNaming(true)}><svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><path d="M11.3 1.9l2.8 2.8L5.4 13.4l-3.6.8.8-3.6z" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round"/></svg></button>
  </span>;
}
