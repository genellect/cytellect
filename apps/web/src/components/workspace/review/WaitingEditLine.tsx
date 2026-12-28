"use client";
import {editLine} from "@/lib/workspace/waiting-edits";
import type {ReviewTarget} from "@/lib/workspace/review-preview";
import type {useWorkspaceRuntime} from "@/lib/workspace/use-workspace-runtime";
import styles from "./connected-workspace.module.css";

/** At a field whose correction waits: why, and the way to withdraw it. At one whose correction was measured and kept: the way to adopt it. */
export function WaitingEditLine({runtime,field,target}:{runtime:ReturnType<typeof useWorkspaceRuntime>;field:string;target:ReviewTarget}){
  const waits=runtime.waitingEdit(field,target),edit=waits??runtime.keptEdit(field,target);
  if(!edit)return null;
  return <div className={styles.editLine}><span role="status">{editLine(edit)}</span>{waits?<button type="button" onClick={()=>void runtime.withdrawEdit(edit)}>取り消す</button>
    :<button type="button" disabled={runtime.busy} onClick={()=>void runtime.adoptEdit(edit).catch(()=>undefined)}>採用</button>}</div>;
}
