"use client";
import {Fragment,useEffect,useRef,useState,type ReactNode} from "react";
import {useChosenRowInView} from "./chosen-row";
import type {NucleusTableData} from "@/lib/workspace/api-adapter";
import type {RequestedMetric} from "@/lib/workspace/requested-metric";
import {headerParts,nucleusTableKey,nucleusTableView,type NucleusTableChannel,type NucleusTableGate} from "./nucleus-table-model";
import styles from "./nucleus-table.module.css";

/** Every nucleus of one field in one row: area, each stain's signal and the nucleus's confirmed nucleoli.
 * The values come from the API; a row selects the nucleus on the image, and a nucleus chosen on the
 * image brings its row into view. Missing values show their reason, never a zero. */
export function NucleusTable({table,updating,channels,gate,request,candidates,selected,onSelect,onSave,aside}:{table:NucleusTableData;/** Its values are of the outlines before a correction. */updating?:boolean;channels:NucleusTableChannel[];gate?:NucleusTableGate;selected?:number;onSelect:(n:number)=>void;onSave?:()=>Promise<void>;
  /** The requested measure of each candidate nucleus (nucleusTableView). */candidates?:ReadonlyMap<number,{value:number|null;text:string}>;
  /** The measure asked for (#317 B6): its column comes first. */request?:RequestedMetric|null;
  /** A control that shares the summary line (the next step), so the rows keep their room. */aside?:ReactNode}){
  const body=useRef<HTMLTableSectionElement>(null);
  const [saving,setSaving]=useState(""),[saveError,setSaveError]=useState("");
  async function save(){if(!onSave||saving)return;setSaving("保存中…");setSaveError("");try{await onSave();}catch(error){setSaveError(error instanceof Error?error.message:String(error));}finally{setSaving("");}}
  useChosenRowInView(body,selected);
  const view=nucleusTableView(table,channels,gate,request,candidates);
  return <>
    {/* The ledger accounts for every nucleus; it is one line that opens to its full text, beside the ZIP of the saved
        table (CSV with each column's unit and definition, and the JSON it was copied from), so the rows keep their room. */}
    <div className={styles.ledgerRow}><details className={styles.ledger}><summary aria-live="polite" title={view.ledger}>{updating&&<span className={styles.now}>更新中 · </span>}{view.ledger}{updating!==undefined&&<span className={styles.nowOpened} data-now={updating}> · 更新中</span>}</summary><p>{view.ledger}</p></details>
      {onSave&&<button type="button" className={styles.save} disabled={!!saving} onClick={()=>void save()} title="核ごとの表（CSV）、列の単位と定義（CSV）、元の値（JSON）を ZIP で保存">{saving||"CSV を保存"}</button>}{aside}</div>
    {saveError&&<p role="alert">保存できませんでした（{saveError}）。</p>}
    <table aria-label="核ごとの表" className={[styles.cells,view.nucleolarFirst?styles.nucleolarFirst:""].join(" ")}><thead><tr>{view.columns.map(column=><th key={column.key} title={column.requested?`頼んだ指標${column.title?`：${column.title}`:""}`:column.title} className={column.requested?styles.requested:column.key==="state"?styles.state:undefined}>{headerParts(column.label).map((part,index)=><Fragment key={part}>{index>0&&<wbr/>}<span className={/^[/（]/.test(part)?styles.qualifier:undefined}>{part}</span></Fragment>)}</th>)}</tr></thead>
      <tbody ref={body}>{view.rows.map(row=><tr key={row.id} aria-selected={row.id===selected} data-excluded={row.excluded||undefined} data-gate={row.status}>
        <td><button onClick={()=>onSelect(row.id)}>{row.id}</button></td>
        {row.cells.map((cell,i)=><td key={view.columns[i+1].key} title={cell.title} className={view.columns[i+1].requested?styles.requested:view.columns[i+1].key==="state"?styles.state:undefined}>{cell.text}</td>)}
      </tr>)}</tbody>
    </table>
  </>;
}

type TableLoader=(revision:string,field:string,nucleolarRevision?:string)=>Promise<NucleusTableData>;
// A table asked for by the table and by the image at the same time (the requested measure, #317 B6) is read once.
const reading=new Map<string,Promise<NucleusTableData>>();
function readTable(load:TableLoader,key:string,field:string,nuclearRevision:string,nucleolarRevision?:string){
  let pending=reading.get(key);
  if(!pending){pending=load(nuclearRevision,field,nucleolarRevision);reading.set(key,pending);const done=()=>{if(reading.get(key)===pending)reading.delete(key);};pending.then(done,done);}
  return pending;
}
/** A field's nucleus table as one source: the field, its nuclei and nucleoli (candidates or adopted) and its exclusion. */
export interface NucleusTableRequest {field:string;nuclearRevision?:string;nucleolarRevision?:string;exclusion?:string|null;
  /** Whether the nuclei and nucleoli are adopted (nucleusTableKey): adopting candidates changes the table. */adoption?:string}
/** The nucleus tables of several fields (each read once while on screen); a field's entry is absent until its table
 * is read, and an error is kept by field. */
export function useNucleusTables(load:TableLoader,sources:NucleusTableRequest[]):Record<string,{table?:NucleusTableData;error?:string}>{
  const keys=sources.map(source=>nucleusTableKey(source.field,source.nuclearRevision,source.nucleolarRevision,source.exclusion,source.adoption));
  // What the tables depend on, as one value: the effect reads its sources from it.
  const wanted=JSON.stringify(sources.map((source,index)=>({...source,key:keys[index]})));
  const [state,setState]=useState<Record<string,{key:string;table?:NucleusTableData;error?:string}>>({});
  const loader=useRef(load);
  useEffect(()=>{loader.current=load;},[load]);
  useEffect(()=>{
    let current=true;
    for(const source of JSON.parse(wanted) as Array<NucleusTableRequest&{key:string}>){
      if(!source.nuclearRevision)continue;
      readTable(loader.current,source.key,source.field,source.nuclearRevision,source.nucleolarRevision).then(table=>{if(current)setState(previous=>({...previous,[source.field]:{key:source.key,table}}));},
        error=>{if(current)setState(previous=>({...previous,[source.field]:{key:source.key,error:error instanceof Error?error.message:String(error)}}));});
    }
    return()=>{current=false;};
  },[wanted]);
  return Object.fromEntries(sources.flatMap((source,index)=>{const value=state[source.field];return value?.key===keys[index]?[[source.field,value]]:[];}));
}

/** Loads the nucleus table of the adopted nuclei (and nucleoli, when adopted) of one field. */
export function ConnectedNucleusTable({load,save,field,nuclearRevision,nucleolarRevision,exclusion,adoption,channels,gate,request,candidates,selected,onSelect,aside,updating=false,follows=false}:{
  load:(revision:string,field:string,nucleolarRevision?:string)=>Promise<NucleusTableData>;save?:(revision:string,field:string,nucleolarRevision?:string)=>Promise<void>;
  field:string;nuclearRevision?:string;nucleolarRevision?:string;
  /** The outlines are being corrected. */updating?:boolean;/** The rows stay, and say so, until those of the corrected outlines are read. */follows?:boolean;
  /** The field's exclusion on the workspace's selection screen (its reason, or none). The table repeats
   * it, and excluding or restoring a field changes no revision, so it is part of what the table shows. */
  exclusion?:string|null;
  /** Whether the revisions are adopted (nucleusTableKey). */adoption?:string;
  /** The requested measure of each candidate nucleus (nucleusTableView). */candidates?:ReadonlyMap<number,{value:number|null;text:string}>;
  channels:NucleusTableChannel[];gate?:NucleusTableGate;request?:RequestedMetric|null;selected?:number;onSelect:(n:number)=>void;aside?:ReactNode}){
  const [state,setState]=useState<{key:string;exclusion?:string|null;table?:NucleusTableData;error?:string}>({key:""});
  const key=nucleusTableKey(field,nuclearRevision,nucleolarRevision,exclusion,adoption);
  // The loader may be a new function on every render; only what the table depends on decides a new request.
  const loader=useRef(load);
  useEffect(()=>{loader.current=load;},[load]);
  useEffect(()=>{
    if(!nuclearRevision)return;
    let current=true;
    readTable(loader.current,key,field,nuclearRevision,nucleolarRevision).then(table=>{if(current)setState({key,exclusion,table});},
      error=>{if(current)setState({key,error:error instanceof Error?error.message:String(error)});});
    return()=>{current=false;};
  },[key,field,nuclearRevision,nucleolarRevision,exclusion]);
  if(!nuclearRevision)return <p>核ごとの表には、核の検出と採用が必要です。</p>;
  // The rows of the same nuclei stay while their nucleoli (or their adoption) are read into the table.
  const sameNuclei=state.table?.field_id===field&&state.table.nuclear_revision_id===nuclearRevision&&(state.exclusion||null)===(exclusion||null);
  const earlier=follows&&state.key!==key&&state.table?.field_id===field&&(state.exclusion||null)===(exclusion||null);
  if(state.key!==key&&!sameNuclei&&!earlier)return <p>核ごとの表を読み込み中…</p>;
  if(state.error)return <p role="alert">核ごとの表を読み込めませんでした（{state.error}）。</p>;
  return <NucleusTable table={state.table!} updating={follows?updating||earlier:undefined} channels={channels} gate={gate} request={request} candidates={candidates} aside={aside} selected={selected} onSelect={onSelect}
    onSave={save?()=>save(nuclearRevision,field,nucleolarRevision):undefined}/>;
}

/** What the workspace passes to show a field's nucleus table beside the image. */
export interface NucleusTableSource {
  shown:boolean;onShow:(shown:boolean)=>void;load:(revision:string,field:string,nucleolarRevision?:string)=>Promise<NucleusTableData>;
  save:(revision:string,field:string,nucleolarRevision?:string)=>Promise<void>;
  field:string;caption:string;nuclearRevision:string;nucleolarRevision?:string;exclusion?:string|null;adoption?:string;channels:NucleusTableChannel[];
  /** The requested measure of each candidate nucleus (nucleusTableView). */candidates?:ReadonlyMap<number,{value:number|null;text:string}>;
  /** The measure asked for (#317 B6): its column comes first. */request?:RequestedMetric|null;
  /** The nucleus chosen while the image shows its nucleoli, whose numbers are not the nuclei's (U19). */
  selection?:{selected:(fieldId:string)=>number|undefined;select:(fieldId:string,nucleus:number|undefined)=>void};
}
