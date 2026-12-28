"use client";
import {useEffect,useRef,useState} from "react";
import {editLine} from "@/lib/workspace/waiting-edits";
import type {ReviewTarget} from "@/lib/workspace/review-preview";
import type {useWorkspaceRuntime} from "@/lib/workspace/use-workspace-runtime";
import styles from "./connected-workspace.module.css";

/** What was made from the outlines of a target. */
const DERIVED:Partial<Record<string,ReviewTarget[]>>={nuclei:["nucleoli","nucleoplasm"],nucleoli:["nucleoplasm"]};
/** At a field whose correction waits: what the image shows, why it waits, and the way to withdraw it. At one whose correction was
 * measured and kept: the ways to adopt it and to give it up. What was done stands in its place, and has the focus that the button had. */
export function WaitingEditLine({runtime,field,target,brief=false}:{runtime:ReturnType<typeof useWorkspaceRuntime>;field:string;target:ReviewTarget;brief?:boolean}){
  const waits=runtime.waitingEdit(field,target),edit=waits??runtime.keptEdit(field,target),[done,setDone]=useState(""),told=useRef<HTMLSpanElement>(null);
  useEffect(()=>{if(done&&!edit)told.current?.focus();},[done,edit]);
  if(!edit)return done?<div className={styles.editLine}><span role="status" tabIndex={-1} ref={told}>{done}</span></div>:null;
  const derived=(DERIVED[edit.target??""]??[]).filter(value=>runtime.resultRecipe(field,value));
  const withdraw=(said:string)=>void runtime.withdrawEdit(edit).then(withdrawn=>{if(withdrawn!==undefined)setDone(withdrawn?said:"直しの測定は、取り消す前に終わっていました。");});
  return <div className={styles.editLine}><span role="status">{editLine(edit,derived,brief)}</span>{waits?<button type="button" onClick={()=>withdraw("直しを取り消しました。")}>直しを取り消す</button>
    :<><button type="button" disabled={runtime.busy} onClick={()=>void runtime.adoptEdit(edit).then(()=>setDone("直した輪郭を採用しました。"),()=>undefined)}>採用</button>
      <button type="button" onClick={()=>withdraw("直す前の輪郭を使います。")}>使わない</button></>}</div>;
}
