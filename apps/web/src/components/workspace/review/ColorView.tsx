import type {ReactNode} from "react";
import type {MeasurementRow} from "@/lib/workspace/api-adapter";
import type {ColorBy,NextComparison} from "@/lib/workspace/color-by";
import type {Point} from "@/lib/types";
import type {RegionClassification} from "./ReviewImageCanvas";
import type {NucleusTableGate} from "./nucleus-table-model";
import styles from "./connected-workspace.module.css";

/** The one next step beside a table (MV-09): the comparison of groups the colour mode leads to. */
export type NextAction=NextComparison&{disabled:boolean;onClick:()=>void};

/** How a stage colours and lists one field (MV-01–MV-09): computed by the workspace, read by the single and pair stages. */
export interface ColorView {
  colorBy:ColorBy;
  states:(fieldId:string)=>Record<number,RegionClassification>|undefined;
  legend:(fieldId:string)=>Array<{key:string;label:string;count?:number}>|undefined;
  fills:(fieldId:string)=>Array<{id:number;points:Point[]}>|undefined;
  gateTable:(fieldId:string)=>NucleusTableGate|undefined;
  heading:(nucleusTable:boolean,rows:MeasurementRow[],fieldId:string)=>string;
  next:NextAction|null;
}

/** The values are of the outlines before the correction that is being saved. Its place is kept, so that no button moves under a press
 * when a saving begins or ends; without `now` (nothing is saved like this here) there is none. */
export const Updating=({now}:{now?:boolean})=>now===undefined?null:<small className={styles.updating} data-now={now}>更新中</small>;
/** A table's heading, naming per what, which stain and which values (MV-06), with the next step on its right (MV-09).
 * Controls of the table itself (its views) sit on the same row, so the rows keep their readable height (V-04). */
export function TableHeading({heading,updating,next,short,children}:{heading:string;updating?:boolean;next?:NextAction|null;short?:boolean;children?:ReactNode}){
  return <div className={styles.tableHeading}><h3>{heading}</h3><Updating now={updating}/>{children}{next&&<NextStep next={next} short={short}/>}</div>;
}
/** The next step (MV-09). Before judging the compared fields again it says so, beside the button. `short`: where the
 * rows need the height, one line beside the heading; the measure stays in its name and title. */
export function NextStep({next,short=false}:{next:NextAction;short?:boolean}){
  if(short)return <span className={styles.nextStep} data-short=""><button type="button" disabled={next.disabled} aria-label={`${next.label} →`} title={next.disabled?"比較には陽性・陰性の判定が必要です":[next.label,next.note].filter(Boolean).join("。")} onClick={next.onClick}>群間で比較 →</button></span>;
  return <span className={styles.nextStep}><button type="button" disabled={next.disabled} title={next.disabled?"比較には陽性・陰性の判定が必要です":next.note} onClick={next.onClick}>{next.label} →</button>{next.note&&!next.disabled&&<small>{next.note}</small>}</span>;
}
