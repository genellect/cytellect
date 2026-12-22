"use client";
import {fieldsText,resultAcquisition,runDatesText,type ResultAcquisition} from "@/lib/workspace/acquisition";
import type {RunPreparation} from "@/lib/workspace/experiment-design";
import {RunChoice,runsName} from "./workspace/review/RunChoice";
import styles from "./workspace.module.css";

/** The choice about the runs in the /legacy panels (genellect/cytellect#337), named after the entered units. */
export function LegacyRunChoice({units,value,onChange,outcome}:{units:Array<{name:string|null;date:string|null}>;value:RunPreparation|null;onChange:(value:RunPreparation)=>void;outcome:string}){
  const names=[...new Set(units.map(unit=>unit.name).filter((name):name is string=>!!name))];
  return <RunChoice name={names.length?runsName(names):"実験単位"} value={value} disabled={false} onChange={onChange}
    dates={runDatesText(names.map(label=>({label,dates:units.filter(unit=>unit.name===label).map(unit=>unit.date)})))} outcome={value==="separate"?"p 値：あり":outcome}/>;
}

/** What the files record about the images of a saved result; nothing for one calculated before the records were read. */
export function LegacyAcquisition({parts,spec,fields}:{parts:unknown[];spec:unknown;fields:Array<{id:string;metadata:{condition:string|null}}>}){
  const separate=(spec as {design?:{runs?:string}}|undefined)?.design?.runs==="separate";
  const read=parts.map(value=>resultAcquisition(value as ResultAcquisition|null|undefined,separate,ids=>fieldsText(ids,id=>fields.find(field=>field.id===id)?.metadata.condition)));
  const alerts=[...new Set(read.flatMap(value=>value.alerts))],note=read.map(value=>value.note).find(Boolean);
  return <>{alerts.map(text=><p key={text} role="status" className={styles.notice}>{text}</p>)}{note&&<p className={styles.small}>{note}</p>}</>;
}
