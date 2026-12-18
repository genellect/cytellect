"use client";
import {useEffect,useRef} from "react";
import type {MeasurementRow} from "@/lib/workspace/api-adapter";
import styles from "./nucleus-table.module.css";

/** The saved measurements of one field, one row per region; a row selects its outline, and an
 * outline chosen on the image brings its row into view. Values are shown to one decimal (three below 10),
 * as in the nucleus table; the exact value is in the cell's title and in the CSV. */
/** One decimal for ordinary values; small values (|x| < 10, e.g. a corrected mean near zero) keep three
 * decimals so they never read as 0. */
const shown=(value:number)=>value.toLocaleString(undefined,{maximumFractionDigits:Math.abs(value)<10?3:1});

type Column = "area_px" | "mean" | "integrated" | "mean_corrected" | "integrated_corrected";
const LABELS: Record<Column, string> = {area_px: "面積 / px²", mean: "平均輝度", integrated: "積算輝度", mean_corrected: "平均（背景補正）", integrated_corrected: "積算（背景補正）"};
/** The region table's column for a measure, or null when it has none (a median is in the CSV only). */
export const regionColumn = (metric: string): Column | null => metric in LABELS ? metric as Column : null;
export {shown as shownRegionValue};

/** `first`: the column of the measure asked for (#317 B6), shown first after the region. */
export function MeasurementTable({rows,selected,onSelect,first}:{rows:MeasurementRow[];selected?:number;onSelect:(n:number)=>void;first?:Column|null}){
  const body=useRef<HTMLTableSectionElement>(null);
  useEffect(()=>{if(selected!==undefined)body.current?.querySelector("tr[aria-selected=true]")?.scrollIntoView({block:"nearest"});},[selected]);
  const corrected=rows.some(row=>"mean_corrected" in row);
  const listed:Column[]=["area_px","mean","integrated",...(corrected?["mean_corrected","integrated_corrected"] as const:[])];
  const columns=first&&listed.includes(first)?[first,...listed.filter(column=>column!==first)]:listed;
  const requested=(column:Column)=>column===first?styles.requested:undefined;
  return <table><thead><tr><th>番号</th>{columns.map(column=><th key={column} className={requested(column)} title={column===first?"頼んだ指標":undefined}>{LABELS[column]}</th>)}</tr></thead><tbody ref={body}>{rows.map(row=><tr key={row.region_id} aria-selected={row.region_id===selected}><td><button onClick={()=>onSelect(row.region_id)}>{row.region_id}</button></td>{columns.map(column=>{const value=row[column];return <td key={column} className={requested(column)} title={value==null?row.correction_missing_reason||row.intensity_missing_reason||row.area_missing_reason||undefined:String(value)}>{value==null?"—":shown(value)}</td>;})}</tr>)}</tbody></table>;
}
