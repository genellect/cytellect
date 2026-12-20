"use client";
import {useEffect,useRef} from "react";
import type {RequestedValues} from "./RequestedStrip";
import styles from "./pair-stage.module.css";

/** The narrow table beside each image of the pair (#317 D3, option B): the region's number and the requested measure only,
 * so the images stay large while the values on them can be read against a list (V-04, N-08). Its rows and the image's
 * regions select each other, as the full table's do. Values come from the API (the same values the image shows). */
export function RequestedTable({label,idLabel,values,selected,onSelect,onExpand,empty}:{label:string;
  /** The number column's heading: 「核」 for a measure of each nucleus, 「番号」 for nucleoli or cells, as the full table. */
  idLabel:string;values:RequestedValues|undefined;selected?:number;
  onSelect:(id:number)=>void;onExpand:()=>void;empty:string}){
  const rows=values?[...values].sort((a,b)=>a[0]-b[0]):[];
  // The selected row stays in view, as in the full table (an image click selects a nucleus far down the list).
  const body=useRef<HTMLTableSectionElement>(null);
  useEffect(()=>{if(selected!==undefined)body.current?.querySelector("tr[aria-selected=true]")?.scrollIntoView({block:"nearest"});},[selected]);
  return <div className={styles.requestedTable}>
    <div className={styles.requestedHead}><button type="button" onClick={onExpand} title="ほかの測定値の列も表示します">すべての列</button></div>
    {rows.length?<table aria-label={label}>
      <thead><tr><th scope="col">{idLabel}</th><th scope="col">{label}</th></tr></thead>
      <tbody ref={body}>{rows.map(([id,value])=><tr key={id} data-excluded={value.excluded} aria-selected={id===selected} data-selected={id===selected} onClick={()=>onSelect(id)}>
        <td><button type="button" onClick={event=>{event.stopPropagation();onSelect(id);}}>{id}</button></td><td>{value.text}{value.excluded?<span className={styles.excludedMark}>（除外）</span>:null}</td></tr>)}</tbody>
    </table>:<p className={styles.tableEmpty}>{empty}</p>}
  </div>;
}
