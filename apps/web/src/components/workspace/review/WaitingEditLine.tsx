"use client";
import {useEffect,useRef,useState} from "react";
import {CLOUD_MODE} from "@/lib/api";
import {editLine,editName} from "@/lib/workspace/waiting-edits";
import type {ReviewTarget} from "@/lib/workspace/review-preview";
import type {useWorkspaceRuntime} from "@/lib/workspace/use-workspace-runtime";
import styles from "./connected-workspace.module.css";

/** What was made from the outlines of a target. */
const DERIVED:Partial<Record<string,ReviewTarget[]>>={nuclei:["nucleoli","nucleoplasm"],nucleoli:["nucleoplasm"]};
/** At a field whose correction waits: what the image shows, why it waits, and the way to withdraw it. At one whose correction was
 * measured and kept: the ways to adopt it and to give it up, or the way to the region it is of. What was done stands in its place, and
 * has the focus that the button had, until the next action. The line is there from the start, so that what it says is read out. */
export function WaitingEditLine({runtime,field,target,onTarget,brief=false}:{runtime:ReturnType<typeof useWorkspaceRuntime>;field:string;target:ReviewTarget;onTarget:(target:ReviewTarget)=>void;brief?:boolean}){
  const waits=runtime.waitingEdit(field,target),edit=waits??runtime.keptEdit(field,target),[done,setDone]=useState(""),told=useRef<HTMLSpanElement>(null);
  useEffect(()=>{if(!done||edit)return;
    told.current?.focus();
    // After the click, so that nothing moves under the pointer before it.
    const next=()=>setDone("");document.addEventListener("click",next);document.addEventListener("keydown",next);
    return()=>{document.removeEventListener("click",next);document.removeEventListener("keydown",next);};},[done,edit]);
  if(!edit&&!done&&!CLOUD_MODE)return null;
  const here=edit?.target===target,derived=(DERIVED[edit?.target??""]??[]).filter(value=>runtime.resultRecipe(field,value));
  const withdraw=(said:string)=>void runtime.withdrawEdit(edit!).then(withdrawn=>{if(withdrawn!==undefined)setDone(withdrawn?said:"直しの測定は、取り消す前に終わっていました。");});
  return <div className={styles.editLine} data-empty={!edit&&!done||undefined}><span role="status" tabIndex={-1} ref={told}>{edit?editLine(edit,{derived,brief,here}):done}</span>
    {!edit?null:waits?<button type="button" onClick={()=>withdraw("直しを取り消しました。")}>直しを取り消す</button>
    :!here?<button type="button" disabled={runtime.busy} onClick={()=>{onTarget(edit.target as ReviewTarget);told.current?.focus();}}>{editName(edit)}を表示</button>
    :<><button type="button" disabled={runtime.busy} onClick={()=>void runtime.adoptEdit(edit).then(()=>setDone("直した輪郭を採用しました。"),()=>undefined)}>採用</button>
      <button type="button" onClick={()=>withdraw("直す前の輪郭を使います。")}>使わない</button></>}</div>;
}
