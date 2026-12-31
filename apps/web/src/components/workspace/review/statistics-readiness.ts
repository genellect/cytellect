import {runPreparation,type ExperimentDesign,type RunPreparation} from "../../../lib/workspace/experiment-design";
import type {ResultOperation} from "./connected-results-model";

/** What a statistics request says, read from the work done before 統計. Nothing is confirmed here
 * (genellect/cytellect#337): the regions and fields are those adopted in 画像, the acquisition settings are compared from
 * the files' records by the API, nuclei without an established nucleolus stay as missing and are counted in the
 * result's n, and how the runs were prepared is the researcher's choice beside the p value. */
export interface Declarations {
  /** Every included field has an adopted measurement of the region (画像). */
  regions:boolean;
  /** The runs were prepared separately. Without it a comparison is described, never tested (E-05). */
  independence:boolean;
  acquisition:boolean;
  sampling:boolean;
  missingness:boolean;
}

export interface DeclarationSource {
  /** `unmeasured`: the included fields without an adopted measurement of the region, candidates or not. */
  demo:boolean;experiment:ExperimentDesign|null|undefined;unmeasured:number;
  /** Without a design: the choice made in 統計 for the groups and units typed there. */
  typedRuns?:RunPreparation|null;
}

/** The runs' preparation as the request states it: the design's, or the one chosen for typed units. */
export function requestedRuns({demo,experiment,typedRuns=null}:Pick<DeclarationSource,"demo"|"experiment"|"typedRuns">):RunPreparation|"not_stated"|undefined {
  // The public demo replays the requests its tour recorded, which hold the earlier statements (2.0.0).
  if(demo)return undefined;
  return (experiment?runPreparation(experiment):typedRuns)??"not_stated";
}

export function declarations(source:DeclarationSource):Declarations {
  const {demo,experiment,unmeasured}=source;
  // A recorded scene without a design was recorded with the tour's own statement of its units, as before.
  if(demo)return {regions:true,independence:experiment?!!experiment.independence_confirmed:true,acquisition:true,sampling:true,missingness:true};
  return {regions:unmeasured===0,independence:requestedRuns(source)==="separate",acquisition:true,sampling:true,missingness:true};
}

/** The one piece of work in 画像 a result still waits for, opened with →; null when nothing is missing. Fields whose
 * candidates are not adopted are named apart from those never measured (#326 D4), and first: they are adopted before
 * the others are measured, as measuring changes what the candidates' run was made from. The demo never asks. */
export interface RemainingWork {kind:"candidates"|"unread"|"unmeasured";label:string}
export function remainingWork({demo,unmeasured,candidates=0,unread=0}:Pick<DeclarationSource,"demo"|"unmeasured">&{operation?:ResultOperation;
  /** Of the `unmeasured` fields, those with candidates not adopted yet. */
  candidates?:number;
  /** Fields whose adopted measurements could not be read: they are not counted as unmeasured. */
  unread?:number}):RemainingWork|null {
  if(demo)return null;
  if(candidates>0)return {kind:"candidates",label:`画像：検出した輪郭 ${candidates} 視野`};
  if(unread>0)return {kind:"unread",label:`読み込めない測定値：${unread} 視野`};
  if(unmeasured>0)return {kind:"unmeasured",label:`画像：未測定 ${unmeasured} 視野`};
  return null;
}

/** How many images have no measurement yet. Those whose outlines are being looked for are told apart from the others, which are named
 * and can be left out: the number agrees with the names. While all of them are being looked for, that is all there is to say. */
export const unmeasuredText=(rest:number,expected:number)=>`${rest||expected} 視野の測定が未完了です。${rest&&expected?`検出中：${expected} 視野`:""}`;
