"use client";
import {useEffect, useState, useSyncExternalStore} from "react";
import {ApiError, errorCodeMessage, errorMessage, request} from "../api";
import type {Point} from "../types";
import type {PrimaryOutcome} from "./primary-outcome";
import {canonicalRequest,proposalRequest,sameRequest,type RequestedMetric} from "./requested-metric";
import {mergedPresentation,type FigurePresentationDraft} from "./figure-presentation";
import {automaticBackground, connectionLost, createApiAdapter, type EditPlan, nuclearRecipe, rawMeasurement, type ChannelAssignment, type ChannelAssignments, type AssistantMessage, type ImportedField, type IntakeRecord, type IntakeTarget, type SelectionEntry, type MaskOperation, type Recipe, type SavedResult, type ValidatedProposal, type WorkspaceRun} from "./api-adapter";
import type {Suggestion} from "./assignment-suggestions";
import {effectiveChannelAssignments} from "./channel-assignments";
import {intakePath} from "./dropped-files";
import {groupFiles, isSupportedImage, type AddedFile, type ChannelDefinition, type Grouping} from "./grouping";
import {defaultNucleolarMarker,nclObjectDetector,nucleolarDetectorV2, type NucleolarDefinition} from "./nucleolar-definition";
import {cellposeDetector,nclCellposeDetector,isCellposeDetector,selectNclModel,type AnyCellposeProcessingDetector,type NclParentCellposeProcessingDetector} from "./cellpose-settings";
import {applicableProcessing, preserveNclModelSelection, savedProcessing, withProcessingSettings, type ProposalProcessing} from "./proposal-processing";
import {PREVIEW_FAILED, RESULTS_FAILED, hasPreview, heldImages, listImage, loadReviewPreview, newestWorkspaceId, readListImage, readPreviews, releaseReviewPreview, reviewField, withReason, type ReviewData, type ReviewField, type ReviewTarget} from "./review-preview";
import {isPartial, regionCount, summarised, withoutRegions} from "./result-regions";
import {validTargetResults, type TargetResult} from "./target-results";
import {tiffInputMode,tiffHasOmeMetadata} from "./tiff-intake";
import {assignEach,labelProblem,openingPair,orderedFields,type ExperimentDesign} from "./experiment-design";
import {shortFieldNames} from "./field-names";
import {completedFields,fieldProgress,fieldStages,progressLine,readableSteps,type FieldProgress} from "./run-progress";
import {measureLabel} from "./metric-catalog";
const BACKGROUND_DETECTION="核を検出中",ASKING="AIに送信中",SAVING_MEASURE="表示する指標を保存中";
/** How long an action waits for the measure on screen to be saved. */
const MEASURE_WAIT_MS=10_000;
import type {AutomaticSetup} from "./automatic-setup";

export interface RuntimeSettings {
  nuclearMaxSide: number | null; nuclearProbability: number; nuclearNms: number;
  nucleolarDefinition: NucleolarDefinition;
  cellDefinition?: {source:"manual"|"cellpose";channel:string};
  nucleolarSigma: number | null; nucleolarRim: number | null; nucleolarMinimumArea: number | null; nucleolarMaximumArea: number | null;
  background: "raw" | "automatic" | "confirmed_roi";
}
export const defaultRuntimeSettings = (): RuntimeSettings => ({nuclearMaxSide:null,nuclearProbability:.5,nuclearNms:.3,
  nucleolarDefinition:{source:"dapi_poor",marker:"",pixelUm:null,relative:.7,algorithm:null},cellDefinition:{source:"manual",channel:""},nucleolarSigma:null,nucleolarRim:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null,background:"raw"});
const normalizedRuntimeSettings=(settings:RuntimeSettings):RuntimeSettings=>({...defaultRuntimeSettings(),...settings,
  nucleolarDefinition:{...defaultRuntimeSettings().nucleolarDefinition,...settings.nucleolarDefinition},cellDefinition:settings.cellDefinition??{source:"manual",channel:""}});
export type {EditPlan};
/** `again`: it may be saved all the same at the next try. */
/** `unused`: it is measured, and the image has another result: a later wish of this page, or one of another window. */
export type EditOutcome={saved:SavedResult;unused?:boolean}|{refused:string;again?:boolean}|{moved:true}|{lost:true};
export interface RuntimeSnapshot {
  data: ReviewData | null; busy: boolean; operation: string;
  /** The action chosen while the nuclei are still being detected, which follows it; empty when none waits. */
  waiting: string; error: string; assignments: ChannelAssignments;
  /** True while fields and saved results load (nothing to stop; analyses wait). */
  loading: boolean;
  activeTarget: ReviewTarget; settings: RuntimeSettings; proposal: ValidatedProposal | null; processing: ProposalProcessing | null; importIssues: Grouping["issues"];
  /** Saved rows of images that did not become a field (#284): they stay named after a restart. */
  intakeRows: IntakeRow[];
  /** What the last addition of images did, including what it did not register (no saved row). */
  intake: IntakeOutcome | null;
  /** The researcher's messages to the AI in this workspace and what came back (#284 W2), oldest first. */
  messages: AssistantMessage[];
  /** Each field's state in the current or last analysis run (#284 W8); absent for fields outside it. */
  progress: Record<string, FieldProgress>;
  /** While a run is followed, what each of its unfinished fields is doing (「核小体を検出中」, 「待機 · 核 済」; #317 A3). */
  stages: Record<string, string>;
  /** Run and group suggestions from the latest AI answer that made any (#284 W7). Shown in the experiment table and
   * saved only by the researcher's 「案を適用」; nothing here changes the design. */
  assignmentSuggestions: Suggestion[];
  /** How often something that was changed elsewhere had to be read again (`rereads`). */
  elsewhere: number;
}
/** An experiment that is put together with what the service holds at the moment of saving. `images`: those that the service knows. */
export interface ExperimentKept {take(saved:unknown,version:number,images:ReadonlySet<string>):unknown; kept(saved:unknown,version:number):void}
/** What an answer received in this session offers (#284 W7, plan 5.6): the kind of request, the fields a run covers,
 * the items to confirm, and how many assignment suggestions it made. `intent` null is an earlier draft. */
/** `applies`: the answer carries an analysis or processing settings (something 「設定を適用」 would apply). `metric`: the
 * first metric it proposes, as the screen names it (「核小体の面積割合」), or null. */
export interface AnswerView {intent: "answer" | "settings" | "run" | null; scope: "selected" | "all" | null; choices: Array<{question: string; options: string[]}>; assignments: number; applies: boolean; metric?: string | null}
/** The fields 「適用して実行」 runs: the selected one, or every registered field the researcher has not excluded. */
/** A channel an answer proposes as the nuclear stain, awaiting the researcher's own choice. */
export interface ChannelConfirmation {channel: string; label: string}
export interface RunTargets {scope: "selected" | "all"; fields: Array<{id: string; label: string}>; excluded: number}
/** A saved row without a field. `legacy` rows come from before rows carried names (#284). */
export interface IntakeRow {entry:string; names:string[]; state:"pending"|"rejected"|"legacy"; code:string|null; mask:boolean; target:IntakeTarget|null}
/** The result of adding images, item by item (#284 implementation plan, section 5.4): one item's failure is not the batch's. */
export interface IntakeOutcome {
  registered: Array<{fieldId:string; names:string[]}>;
  /** entry is null when no row was written (a file that could not be read any more). */
  /** `stage: "inspect"`: the judgement before adding found the file unreadable (never a mask candidate). */
  rejected: Array<{entry:string|null; names:string[]; code:string; stage?:"inspect"|"register"}>;
  /** 実行を中止 ended the addition: the fields not sent stay in the list of chosen files. */
  stopped?: boolean;
  /** Two different images name the same field and channel: the field waits for the researcher (not sent). */
  held: Array<{names:string[]; reason:"duplicate_channel"}>;
  /** Same bytes as another image: not a field unless the researcher records it as a separate acquisition. */
  duplicates: Array<{id:string; name:string; sameAs:string}>;
  /** Not a TIFF. */
  skipped: Array<{name:string}>;
  /** The selection held no file at all, or no TIFF (shown so a choice never ends silently). */
  empty?: "nothing" | "no_images";
}
/** The addition could not go on (no answer, ended session, changed workspace); the outcome holds what was done. */
/** A row is a mask candidate only when registration refused a 32-bit image the judgement before adding did not
 * see. A file that judgement found unreadable (a float or signed image shares the reason code) is a missing image. */
export function isMaskRow(intake:IntakeRecord|undefined|null):boolean{return !!intake&&intake.code===MASK_CANDIDATE_CODE&&intake.stage!=="inspect";}
/** A name as a row can hold it (255 characters, no control characters): a longer folder-relative path keeps its file name. */
function recordedName(name:string):string{const clean=name.replace(/[\u0000-\u001f\u007f]/g,"_");return clean.length<=255?clean:(clean.split("/").at(-1)||clean).slice(-255);}
/** The cause of an `IntakeInterrupted` that 実行を中止 raised: the researcher's own action, reported as a status. */
export const ADD_STOPPED="追加：中止";
/** Shown when a nuclear detection is asked for while no chosen field has a nuclear stain; the screen offers 設定 with it. */
export const NUCLEAR_STAIN_REQUIRED="核の検出には、核染色の指定が必要です。";
/** A field's failure in a run of several fields when it has no nuclear stain; the screen offers 設定 with it too. */
export const NUCLEAR_STAIN_MISSING="核染色の指定なし";
export class IntakeInterrupted extends Error {constructor(public outcome:IntakeOutcome, public cause:unknown){super(message(cause));}}
/** The bit depth the API refuses as an image: a 32-bit integer label image (a mask), not missing data (#284 input 5). */
export const MASK_CANDIDATE_CODE="region_image_bit_depth_unsupported";
/** The browser could not read a chosen file when it was added (it was moved or deleted after it was chosen). */
export const FILE_UNREADABLE_CODE="file_unreadable";
const FIELD_FILE_LIMIT=256*1024*1024;
/** How many results of a run are read at once while it goes on (#317 A2). */
const READ_LIMIT=4;
/** An addition asks for the engine at its first registered field; one that took longer asks again at its end (also when
 * stopped or interrupted), as the
 * engine started at the first field may have gone idle by then (a session counts as warm for 240 s). */
const WARM_AGAIN_MS=60_000;
/** How many results the workspace keeps with their regions after reading them (#317 A4): those of the fields seen last. */
const RESULT_CACHE_LIMIT=240;
/** How many fields keep their images and regions after leaving the screen: scrolling through a thousand fields does not
 * gather them all in the browser's memory. */
const FIELDS_KEPT=120;
/** How many cards of a list read their image at once. */
const CARDS_AT_ONCE=4;
/** How many rows are written before their images are sent, and joined to their fields after: an interruption keeps the
 * names of these, and adding a thousand images does not write the record of all images twice for each of them. */
const ROWS_AT_ONCE=25;
/** How often the images registered meanwhile join the list: drawing it takes longer than sending an image once there are
 * hundreds, and the last ones come with the workspace, read again when the addition ends. */
const ARRIVALS_EVERY_MS=250;
const emptyOutcome=():IntakeOutcome=>({registered:[],rejected:[],held:[],duplicates:[],skipped:[]});
const hex=(digest:ArrayBuffer)=>Array.from(new Uint8Array(digest),value=>value.toString(16).padStart(2,"0")).join("");
/** A refusal of this item only: the next field can still be sent. Anything else stops the addition, a full disk too: it
 * would refuse every field after this one, and the files stay chosen for when there is room again. */
const itemRefusal=(error:unknown):error is ApiError=>error instanceof ApiError&&error.code!=="disk_full"&&(error.status===422||error.status===413||error.code==="region_upload_id_conflict");
type Adapter = ReturnType<typeof createApiAdapter>;
/** `selection`: the version of the workspace selection the run started from; a later change (an exclusion, another
 * adoption) makes the server refuse to adopt the run. Unknown for a run read back after a reload. */
export interface RuntimeCandidate {result:SavedResult;recipe:Recipe;settingsFingerprint:string;runId?:string;runState?:WorkspaceRun["state"];backgroundPending?:boolean;selection?:number}
/** The candidates one action adopts together (one run), and why it cannot when it cannot (#326 D4): the run is still
 * going, a field failed, a field waits for its background region, or what is analysed changed after the run (the
 * server refuses each). `blocking` names the fields concerned: failed, waiting for their background, or excluded since. */
export interface CandidateAdoption {fields:string[];state:"ready"|"running"|"failed"|"background"|"changed";blocking:string[]}
type RuntimeTargets = Partial<Record<ReviewTarget, TargetResult>>;
/** The fields a run covers: one, a list, or (undefined) every included field. */
type FieldChoice = string | readonly string[];
const picked = (id:string, choice?:FieldChoice) => choice===undefined || (typeof choice==="string" ? id===choice : choice.includes(id));
/** What is read from results and changes no detection or measurement, as the API compares a run's specification
 * (workspace_runs.READING_ONLY): saving it keeps a run's candidates (#317 D4, U05). */
const READING_ONLY=["primary_outcome","requested_metric","metrics","selection","statistics","additional_analyses","figure_proposals","figure","figure_presentation","experiment"] as const;
export interface RuntimeSpecification {version:number; experiment_sha256?:string; spec:({channel_assignment_version:number;target:ReviewTarget;settings:RuntimeSettings;processing:ProposalProcessing|null;measurement:typeof rawMeasurement|null;selection?:unknown;statistics?:unknown;figure?:unknown;metrics?:unknown[];additional_analyses?:unknown[];figure_proposals?:unknown[];figure_presentation?:unknown;experiment?:ExperimentDesign|null;requested_metric?:RequestedMetric|null;backgrounds?:Record<string,Record<string,{polygon:Point[];confirmed:true}>>;confirmed_channel_ids?:string[]})|null}

type Dependencies = {
  /** A detection of nuclei that was under way when the workspace was opened goes on beside the screen, as the one after
   * registration does: the images and what is measured so far are there meanwhile. */
  followBeside?:boolean;
  /** What was changed elsewhere (another window) is read again and the action goes on with it, instead of being refused. */
  rereads?:boolean;
  /** False: the screen loads the pictures itself, and of the fields on it only the regions are read. */
  pictures?:boolean;
  adapter?:Adapter; /** The name a new workspace gets. */ title?:string; loadPreview?:typeof loadReviewPreview; releasePreview?:typeof releaseReviewPreview;
  readSpecification?:(workspace:string)=>Promise<RuntimeSpecification>; writeSpecification?:(workspace:string,value:RuntimeSpecification)=>Promise<RuntimeSpecification>};
const emptyData = (): ReviewData => ({workspaceId:"",title:"画像解析",fields:[],channels:[]});
const labels = {nuclei:"核",nucleoli:"核小体",nucleoplasm:"核質",cell:"細胞ROI"};
const message = (error:unknown) => error instanceof ApiError ? errorMessage(error) : error instanceof Error ? errorCodeMessage(error.message) : "処理できませんでした。";
// Each import gets a private batch folder; researchers only ever see their own relative path.
const shownPath = (path:string) => path.replace(/^import-[0-9a-f-]+\/(?:image-[0-9a-f-]+\/)?/,"");
const shownIssue = (issue:Grouping["issues"][number]):Grouping["issues"][number] => ({...issue,
  ..."path" in issue?{path:shownPath(issue.path)}:{},..."paths" in issue?{paths:issue.paths.map(shownPath)}:{},..."field" in issue?{field:shownPath(issue.field)}:{}});
const fingerprint = (value:unknown):string => JSON.stringify(value,(_,item) => item && typeof item === "object" && !Array.isArray(item) ? Object.fromEntries(Object.entries(item).sort(([a],[b])=>a.localeCompare(b))) : item);
// The API stores an absent nucleolar parent and an absent nucleus diameter as null; the client omits them.
const comparableRecipe = (recipe:Recipe) => Object.fromEntries(Object.entries(recipe).filter(([key,value])=>value!==null||!["nucleolar_revision_id","nucleus_diameter_px"].includes(key)));
export const sameRuntimeRecipe = (a:Recipe,b:Recipe) => fingerprint(comparableRecipe(a)) === fingerprint(comparableRecipe(b));

/** Legacy marker records store an unused sigma; display the operation actually replayed. */
function visibleNucleolarSettings(settings:RuntimeSettings,processing:ProposalProcessing|null):RuntimeSettings {
  const child=processing?.nucleoli;
  return settings.nucleolarDefinition.source==="marker" && child?.channel===settings.nucleolarDefinition.marker
    && child.detector.engine==="cytellect-nucleolar-v2" && child.detector.source==="marker" && child.detector.protocol_version==="2.0.0"
    ? {...settings,nucleolarSigma:.7}:settings;
}

/** Cell detection and GFP classification are separate; nuclei stay pinned to StarDist. */
export function runtimeRecipe(target:ReviewTarget,channel:ChannelDefinition,settings:RuntimeSettings,targets:RuntimeTargets,processing:ProposalProcessing|null):Recipe {
  if(target === "cell") {
    const definition=settings.cellDefinition;
    const defining=definition?.source==="cellpose"?definition.channel:channel.token;
    if(definition?.source==="cellpose") {
      if(!definition.channel)throw new Error("analysis_run_cell_channel_required");
      const detector=processing?.cells?.channel===defining?processing.cells.detector:cellposeDetector();
      const parent=targets.nuclei;
      return {id:"region-2d",version:"1.8.0",source:"cellpose_cell",region_set_id:"cell",label:"細胞",defining_channel_id:defining,detector,
        ...(parent?{nuclear_revision_id:parent.result.revision,nuclear_channel_id:parent.recipe.defining_channel_id}:{})};
    }
    return {id:"region-2d",version:"1.0.0",source:"manual",region_set_id:"cell",label:"細胞ROI",defining_channel_id:defining};
  }
  if(target === "nuclei") {
    const base=nuclearRecipe(channel,settings.nuclearMaxSide);
    const saved=targets.nuclei?.recipe;
    if(saved?.defining_channel_id===channel.token && saved.nuclear_role_source)base.nuclear_role_source=saved.nuclear_role_source;
    // Saved automatically scaled nuclei keep their scale protocol and a given nucleus diameter (as run_recipes.py).
    if(saved?.defining_channel_id===channel.token && saved.detection_scale && base.detection_scale)Object.assign(base,{version:saved.version,detection_scale:saved.detection_scale,...(saved.nucleus_diameter_px!=null?{nucleus_diameter_px:saved.nucleus_diameter_px}:{})});
    const recipe=withProcessingSettings(base,processing);
    const detector=recipe.detector?.engine === "fiji-stardist-2d" ? recipe.detector : {engine:"fiji-stardist-2d" as const,model:"Versatile (fluorescent nuclei)" as const,percentile_low:1,percentile_high:99.8};
    return {...recipe,detector:{...detector,probability:settings.nuclearProbability,nms:settings.nuclearNms}};
  }
  const parent=targets.nuclei;
  if(!parent) throw new Error("先に核の領域を確定してください。");
  if(target === "nucleoplasm" && !targets.nucleoli) throw new Error("先に核小体を検出・確認してください。");
  return {...runtimeNucleolarRecipe(channel,settings,targets,processing),region_set_id:target,label:labels[target],compartment:target,
    nuclear_revision_id:parent.result.revision,nuclear_channel_id:parent.recipe.defining_channel_id,
    ...(target==="nucleoplasm"?{nucleolar_revision_id:targets.nucleoli!.result.revision}:{})};
}

/** An explicit pixel minimum is the minimum: marker protocol 2.2.0 then has no physical minimum (as in run_recipes.py). */
function withExplicitMinimum<T extends {protocol_version:string;minimum_area_px:number;minimum_area_um2?:number|null}>(detector:T,minimum:number|null):T{
  if(minimum===null)return detector;
  return {...detector,minimum_area_px:minimum,...(detector.protocol_version==="2.2.0"?{minimum_area_um2:null}:{})};
}

/** Shared detector settings; parent revisions are attached only for execution. */
function runtimeNucleolarRecipe(channel:ChannelDefinition,settings:RuntimeSettings,targets:RuntimeTargets,processing:ProposalProcessing|null):Recipe {
  const definition=settings.nucleolarDefinition;
  const defining=definition.source === "dapi_poor" ? channel.token : definition.marker;
  if(!defining) throw new Error("核小体を定義するマーカーを指定してください。");
  const historical=targets.nucleoli?.recipe;
  if(!processing?.nucleoli && definition.source==="marker" && historical?.defining_channel_id===defining
    && historical.detector?.engine==="cytellect-nucleolar-v2" && historical.detector.source==="marker" && historical.detector.protocol_version==="2.0.0"){
    processing={...(processing??{version:"1.0.0",nuclei:null,nucleoli:null,signal:null}),nucleoli:{channel:defining,detector:historical.detector}};
  }
  const previous=processing?.nucleoli?.channel === defining ? processing.nucleoli.detector : undefined;
  const detector=definition.source === "ncl" ? definition.algorithm==="cellpose" ? isCellposeDetector(previous)?previous:nclCellposeDetector()
    : definition.algorithm==="legacy" ? previous?.engine==="fiji-nucleolar-compartments"?previous:{engine:"fiji-nucleolar-compartments" as const,protocol_version:"1.1.0" as const,threshold_method:"otsu" as const,threshold:null,smoothing_sigma_px:0,minimum_area_px:1,maximum_area_px:null,split_touching:false}
    : previous?.engine === "fiji-nucleolar-compartments" || previous?.engine === "cytellect-ncl-objects" || (!definition.algorithm&&isCellposeDetector(previous)) ? previous : nclObjectDetector()
    : withExplicitMinimum({...nucleolarDetectorV2(definition),...(settings.nucleolarSigma !== null ? {smoothing_sigma_px:settings.nucleolarSigma}:{}),...(settings.nucleolarRim !== null ? {rim_exclusion_px:settings.nucleolarRim}:{}),maximum_area_px:settings.nucleolarMaximumArea},settings.nucleolarMinimumArea);
  const recipe:Recipe={id:"region-2d",version:"1.4.0",source:"fiji_nuclear_compartment",region_set_id:"nucleoli",label:labels.nucleoli,compartment:"nucleoli",defining_channel_id:defining,detector};
  const proposed=withProcessingSettings(recipe,processing);
  if(proposed.detector?.engine === "cytellect-nucleolar-v2") return {...proposed,detector:withExplicitMinimum({...proposed.detector,relative_threshold:definition.relative,
    ...(settings.nucleolarSigma !== null && !(proposed.detector.source==="marker" && proposed.detector.protocol_version==="2.0.0") ? {smoothing_sigma_px:settings.nucleolarSigma}:{}),...(settings.nucleolarRim !== null ? {rim_exclusion_px:settings.nucleolarRim}:{}),
    maximum_area_px:settings.nucleolarMaximumArea},settings.nucleolarMinimumArea)};
  if(proposed.detector?.engine === "cytellect-ncl-objects") return {...proposed,detector:{...proposed.detector,
    ...(settings.nucleolarSigma !== null ? {smoothing_sigma_px:settings.nucleolarSigma}:{}),
    ...(settings.nucleolarMinimumArea !== null ? {minimum_area_px:settings.nucleolarMinimumArea}:{}),
    ...(settings.nucleolarMaximumArea !== null ? {maximum_area_px:settings.nucleolarMaximumArea}:{})}};
  if(proposed.detector?.engine === "fiji-nucleolar-compartments") return {...proposed,detector:{...proposed.detector,
    ...(settings.nucleolarSigma !== null ? {smoothing_sigma_px:settings.nucleolarSigma}:{}),
    ...(settings.nucleolarMinimumArea !== null ? {minimum_area_px:settings.nucleolarMinimumArea}:{}),maximum_area_px:settings.nucleolarMaximumArea}};
  return proposed;
}

/** The AI sees the same current controls and compatible historical detector used at execution. */
export function runtimeProposalProcessing(channel:ChannelDefinition,settings:RuntimeSettings,targets:RuntimeTargets,processing:ProposalProcessing|null):ProposalProcessing {
  const nucleus=runtimeRecipe("nuclei",channel,settings,targets,processing);
  const child=settings.nucleolarDefinition.source==="dapi_poor"||settings.nucleolarDefinition.marker?runtimeNucleolarRecipe(channel,settings,targets,processing):undefined;
  const cell=settings.cellDefinition?.source==="cellpose"&&settings.cellDefinition.channel?runtimeRecipe("cell",channel,settings,targets,processing):undefined;
  return savedProcessing(nucleus,child,undefined,cell)!;
}
export function createWorkspaceRuntime(dependencies:Dependencies={}) {
  const adapter=dependencies.adapter ?? createApiAdapter(), loadPreview=dependencies.loadPreview ?? loadReviewPreview, releasePreview=dependencies.releasePreview ?? releaseReviewPreview;
  let state:RuntimeSnapshot={data:null,busy:false,loading:false,operation:"",waiting:"",error:"",assignments:{version:0,assignments:[]},activeTarget:"nuclei",settings:defaultRuntimeSettings(),proposal:null,processing:null,importIssues:[],intakeRows:[],intake:null,messages:[],progress:{},stages:{},assignmentSuggestions:[],elsewhere:0};
  const readSpecification=dependencies.readSpecification ?? ((id:string)=>request<RuntimeSpecification>(`/v1/workspaces/${id}/analysis-spec`));
  // Only the version and the spec are written: read-only fields of the response (e.g. experiment_sha256) are never sent back.
  const writeSpecification=dependencies.writeSpecification ?? ((id:string,value:RuntimeSpecification)=>request<RuntimeSpecification>(`/v1/workspaces/${id}/analysis-spec`,{method:"PUT",body:JSON.stringify({version:value.version,spec:value.spec})}));
  let specification:RuntimeSpecification={version:0,spec:null},specificationDirty=false;
  /** What decided the figure before 「図に反映」 (#347). */
  interface FigureDecision {presentation:unknown;by?:string;composition?:string}
  type FigureDraft={composition_by?:string;plot?:{presentation?:Record<string,unknown>|null}|null};
  const figureDecision=(spec:{figure?:unknown;figure_presentation?:unknown}):FigureDecision=>{const figure=spec.figure as FigureDraft|null|undefined;
    return {presentation:spec.figure_presentation??null,by:figure?.composition_by,composition:figure?.plot?.presentation?.composition as string|undefined};};
  function withComposition(value:unknown,earlier:FigureDecision){
    const {composition_by,...figure}=(value??{}) as FigureDraft;void composition_by;
    const presentation=figure.plot?.presentation;
    return {...figure,...(presentation&&earlier.composition?{plot:{...figure.plot,presentation:{...presentation,composition:earlier.composition}}}:{}),...(earlier.by?{composition_by:earlier.by}:{})};
  }
  let beforeFigure:FigureDecision|null=null;
  let beforeProposal:{settings:RuntimeSettings;processing:ProposalProcessing|null;specification:RuntimeSpecification}|null=null;
  // The measure the researcher asked for (#317 B6) while it is not saved yet (undefined: the saved one stands). It is
  // saved with the next write of the analysis settings, and survives a reload of the saved state until then.
  let requestedChoice:RequestedMetric|null|undefined;
  let fieldsWanted=false,taking:Promise<void>|null=null;
  const soon=()=>new Promise<void>(resolve=>setTimeout(resolve,60));
  let closed=false,epoch=0,loads=0,stopped=false,activeRunId:string|null=null,opened:string|undefined;
  const runRequests=new Map<string,string>();
  let currentTargets=new Map<string,RuntimeTargets>(),registered=new Map<string,ImportedField>();
  const omeFiles=new Map<string,File>();
  const added:AddedFile[]=[],files=new Map<string,File>(),uploadKeys=new Map<string,string>(),sentPaths=new Set<string>(),uploaded=new Map<string,string>(),names=new Map<string,string>();
  // Hashes of files waiting to be sent (copies are found by content, #284 control A) and copies kept for
  // "別の撮影として追加" until the researcher decides or the workspace changes.
  const hashes=new Map<string,string>(),copies=new Map<string,{file:File;name:string}>();
  // Answers received in this session, by message: only these can be applied (a reload shows the text; applying it
  // again needs the message's 「再送」, answered from the record without a model call). The latest applicable answer and
  // the message that produced it continue the conversation (previous_goal, previous_proposal).
  const answers=new Map<string,ValidatedProposal>();let lastApplicable:{goal:string;proposal:ValidatedProposal}|null=null;
  /** The run and group suggestions of an answer, by workspace field (the response's `fields` resolve `f1`…). */
  function suggestionsOf(proposal:ValidatedProposal,links:readonly {token:string;field_id:string}[]):Suggestion[]{
    const byToken=new Map(links.map(link=>[link.token,link.field_id]));
    return (proposal.draft.assignments??[]).flatMap(value=>{const fieldId=byToken.get(value.field);
      return fieldId&&!labelProblem(value.run)&&!labelProblem(value.group)?[{fieldId,runLabel:value.run,groupLabel:value.group,source:"ai" as const}]:[];});
  }
  const intentOf=(id:string)=>answers.get(id)?.draft.intent??null;
  async function storeAssignments(assignments:ChannelAssignment[],fieldId?:string){
    const selected=fieldId?registered.get(fieldId):null;
    if(fieldId&&!selected)throw new Error("登録した画像が見つかりません。");
    const configuration=(field:ImportedField)=>fingerprint({mode:field.image_info.input_mode??"native",channels:field.image_info.channels.map(channel=>channel.channel_id).sort()});
    const field_ids=selected?[...registered.values()].filter(field=>configuration(field)===configuration(selected)).map(field=>field.id):undefined;
    await adapter.saveChannelAssignments(workspace(),{version:state.assignments.version,assignments,...(field_ids?{field_ids}:{})});histories.clear();publish({proposal:null,processing:null});await refresh(workspace());proposeDefinition();
  }
  /** The field an answer is about: the one selected when its message was sent (the model saw that field's channel
   * configuration), while it is still registered; otherwise the field selected now. */
  const channelSet=(fieldId:string)=>(state.data?.fields.find(value=>value.id===fieldId)?.channels??[]).map(value=>value.id).sort().join("\u0000");
  const answerField=(messageId:string,selectedFieldId?:string)=>{
    const recorded=state.messages.find(value=>value.id===messageId)?.field_id,sent=recorded&&state.data?.fields.some(value=>value.id===recorded)?recorded:undefined;
    // The selected field, when it has the channels the answer was made for; the answer's own field otherwise.
    if(sent&&selectedFieldId&&channelSet(sent)!==channelSet(selectedFieldId))return sent;
    return selectedFieldId||sent||state.data?.fields.find(value=>!value.exclusionReason)?.id;};
  /** The channels an answer proposes as the nuclear stain while the workspace has no nuclear channel for them yet
   * (the API's `needs_confirmation`): the researcher sets the role before the answer's settings can be applied. */
  async function recordNuclear(messageId:string,channel:string,selectedFieldId?:string){
    const proposal=answers.get(messageId),fieldId=answerField(messageId,selectedFieldId),field=state.data?.fields.find(value=>value.id===fieldId);
    if(!proposal||!field||!proposal.needs_confirmation.includes(channel)||!field.channels.some(value=>value.id===channel))throw new Error("核染色の指定には、この発言の再送が必要です。");
    // Only the named channel's role is settled here: the others keep theirs, and one without a role is measured, as when
    // the nuclear stain is chosen in 染色対応. What the answer proposed for them is not recorded.
    await storeAssignments(field.channels.map(value=>({channel_id:value.id,stain:value.stain,role:value.id===channel?"nuclear":value.role==="unused"?"unused":"measure"})),field.id);
    answers.set(messageId,{...proposal,needs_confirmation:proposal.needs_confirmation.filter(value=>value!==channel)});
    if(lastApplicable?.proposal===proposal)lastApplicable={...lastApplicable,proposal:answers.get(messageId)!};
  }
  /** Applying an answer that names one nuclear stain, shown with it, also records that stain. */
  async function recordProposedNuclear(messageId:string,selectedFieldId?:string){
    const pending=pendingConfirmation(messageId,selectedFieldId);
    if(pending.length===1)await recordNuclear(messageId,pending[0].channel,selectedFieldId);
  }
  function pendingConfirmation(messageId:string,selectedFieldId?:string):ChannelConfirmation[]{
    const proposal=answers.get(messageId);if(!proposal?.needs_confirmation.length)return [];
    const field=state.data?.fields.find(value=>value.id===answerField(messageId,selectedFieldId));
    return proposal.needs_confirmation.flatMap(token=>{const channel=field?.channels.find(value=>value.id===token);
      return channel&&channel.role!=="nuclear"?[{channel:token,label:channel.stain||channel.label||token}]:[];});
  }
  /** The answer of a message held in this session proposes settings (not a question's answer), whatever is left to confirm.
   * An answer without an analysis (recipe none, no processing) has no settings: applying it would only clear the saved
   * measurements. What it settles (a stain's role) is recorded by the confirmation. */
  function applicableAnswer(messageId:string){const message=state.messages.find(value=>value.id===messageId),draft=answers.get(messageId)?.draft;
    return !!draft&&message?.applicable!==false&&draft.intent!=="answer"&&(draft.recipe!=="none"||!!draft.processing);}
  const withMessage=(message:AssistantMessage)=>state.messages.some(value=>value.id===message.id)?state.messages.map(value=>value.id===message.id?message:value):[...state.messages,message];
  /** Asks the worker to start this workspace's analysis engine before a run (#317 SP-10). Not awaited; nothing about
   * it reaches the screen. */
  function warmEngine(){try{const id=state.data?.workspaceId;if(id)void adapter.warmEngine(id).catch(()=>undefined);}catch{/* a hint only */}}
  async function readMessages(id:string){try{return await adapter.listMessages(id);}catch{return state.messages;}}
  const candidateStore=new Map<string,Partial<Record<ReviewTarget,RuntimeCandidate>>>();
  // The fields each run read here could not analyse (failed or blocked steps), by run.
  const runFailures=new Map<string,string[]>();
  const histories=new Map<string,{undo:TargetResult[];redo:TargetResult[]}>(),listeners=new Set<()=>void>();
  function publish(patch:Partial<RuntimeSnapshot>){if(closed)return;state={...state,...patch};for(const listener of listeners)listener();}
  function replaceData(data:ReviewData){const previous=state.data;publish({data});if(previous && previous!==data)releasePreview(previous,data);}
  const workspace=()=>{if(!state.data?.workspaceId)throw new Error("画像を追加してください。");return state.data.workspaceId;};
  const history=(field:string,target:ReviewTarget)=>{const key=`${field}:${target}`;if(!histories.has(key))histories.set(key,{undo:[],redo:[]});return histories.get(key)!;};
  /** A field by its ID; the index follows the list, which is replaced and never changed. */
  let indexed:{fields:readonly ReviewField[];byId:Map<string,ReviewField>;short?:Map<string,string>}|null=null;
  const index=()=>{const fields=state.data?.fields??[];if(indexed?.fields!==fields)indexed={fields,byId:new Map(fields.map(field=>[field.id,field]))};return indexed!;};
  const fieldOf=(id:string)=>index().byId.get(id);
  const definitions=(fieldId?:string):ChannelDefinition[]=>(fieldId?fieldOf(fieldId)?.channels??[]:state.data?.channels??[]).map(value=>({token:value.id,stain:value.stain,role:value.role === "unused" ? null:value.role,evidence:"user"}));
  function nuclearChannel(fieldId?:string){let choices=definitions(fieldId).filter(value=>value.role === "nuclear");if(!choices.length && !state.assignments.version){const adopted=new Set((fieldId?[fieldOf(fieldId)]:state.data?.fields??[]).map(field=>field?.nuclearChannelId).filter(Boolean));if(adopted.size===1)choices=definitions(fieldId).filter(value=>adopted.has(value.token)).map(value=>({...value,role:"nuclear"}));}if(choices.length!==1)throw new Error("核検出に使うチャンネルを1つ指定してください。");return choices[0];}
  function bound(field:string,target:ReviewTarget,revision?:string){const result=currentTargets.get(field)?.[target];if(!result || (revision && result.result.revision!==revision))throw new Error(dependencies.rereads?"この画像の輪郭は、別の画面で変わっていた。いまの輪郭を読み直したので、もう一度直す。":"操作対象の解析版が変更されています。再読み込みしてください。");return result;}
  const answering=new Map<string,{of:unknown[];result:SavedResult|undefined}>();
  /** Whether a saved result was made with the recipe the settings make now. */
  function answersSettings(field:string,target:ReviewTarget,saved:TargetResult){
    try{
      const channel=target==="cell"?definitions(field).find(ch=>ch.token===(state.settings.cellDefinition?.source==="cellpose"?state.settings.cellDefinition.channel:saved.recipe.defining_channel_id)):nuclearChannel(field);
      return !!channel&&sameRuntimeRecipe(saved.recipe,runtimeRecipe(target,channel,state.settings,currentTargets.get(field)??{},state.processing));
    }catch{return false;}
  }
  /** Lets the browser draw what was just published before more loading occupies it. */
  const painted=()=>new Promise<void>(resolve=>typeof requestAnimationFrame==="function"?requestAnimationFrame(()=>setTimeout(resolve,0)):resolve());
  /** How many of these run: only the last one is shown, so another one is never started beside it for new images alone. */
  let refreshing=0,readWorkspace="";
  async function refresh(...options:Parameters<typeof reread>){refreshing++;try{await reread(...options);}finally{refreshing--;}}
  async function reread(id?:string,restoreSettings=false,limit?:number,fieldIds?:readonly string[],design?:ExperimentDesign|null){
    const ticket=++epoch;let next:ReviewData;
    // Previews already shown are kept: a field's image does not change, only its results do. The fields on screen are
    // read with their images and regions, the others when they come there.
    const shown=state.data?.workspaceId&&(!id||id===state.data.workspaceId)?new Set([...displayed].filter(value=>!!fieldOf(value))):undefined;
    try{next=await loadPreview(id || state.data?.workspaceId || undefined,fieldIds,{...(limit===undefined?{}:{limit}),reuse:state.data,read:resultOf,adapter,shown,design});}catch(error){if(error instanceof Error && error.message==="no_saved_workspace"){replaceData(emptyData());return;}throw error;}
    if(closed || ticket!==epoch){releasePreview(next,state.data);return;}
    try{
      const {saved,assignments}=next.source??{saved:await adapter.restore(next.workspaceId),assignments:await adapter.getChannelAssignments(next.workspaceId)};
      const recordedSpecification=await readSpecification(next.workspaceId);
      if(closed || ticket!==epoch){releasePreview(next,state.data);return;}
      const revisions=new Map(saved.revisions.map(value=>[value.id,value])),summaries=new Map(saved.results?.map(value=>[`${value.revision_id}\u0000${value.field_id}`,value]));
      /** The stains a field's saved result was measured under. */
      const stainsOf=(revision:string,field:string):Record<string,string|null>|undefined=>{const summary=summaries.get(`${revision}\u0000${field}`);if(summary)return summary.stains;
        const snapshot=(revisions.get(revision)?.config as {field_snapshot?:Record<string,{image_info:{channels:Array<{channel_id:string;stain:string|null}>}}>}|undefined)?.field_snapshot?.[field];
        return snapshot&&Object.fromEntries(snapshot.image_info.channels.map(channel=>[channel.channel_id,channel.stain]));};
      registered=new Map(saved.fields.map(field=>[field.id,field]));const targets=new Map<string,RuntimeTargets>();
      for(const field of next.fields){field.label=names.get(field.id)||field.label;const resultTargets:RuntimeTargets={};
        for(const target of ["nuclei","nucleoli","nucleoplasm","cell"] as const){const result=field.results[target];const recipe=result&&(summaries.get(`${result.revision}\u0000${field.id}`)?.recipe??revisions.get(result.revision)?.config.recipe);if(result&&recipe){
          const stains=stainsOf(result.revision,field.id);
          if(stains && effectiveChannelAssignments(assignments,field.id).some(value=>value.channel_id in stains && stains[value.channel_id]!==value.stain)){delete field.results[target];field.error="染色設定が保存結果から変更されています。現在の設定で解析してください。";continue;}
          resultTargets[target]={result,recipe};
        }}
        const nuclear=effectiveChannelAssignments(assignments,field.id).find(value=>value.role==="nuclear")?.channel_id;
        const valid:RuntimeTargets={...validTargetResults(resultTargets,undefined,{nuclear}),...(resultTargets.cell?{cell:resultTargets.cell}:{})};
        if(assignments.version&&!nuclear){delete valid.nuclei;delete valid.nucleoli;delete valid.nucleoplasm;}
        for(const target of ["nuclei","nucleoli","nucleoplasm","cell"] as const)if(!valid[target])delete field.results[target];
        if(!valid.nuclei)delete field.nuclearChannelId;
        targets.set(field.id,valid);
      }
      currentTargets=targets;let settings=state.settings,processing=state.processing;
      if(restoreSettings){histories.clear();const first=[...targets.values()].find(value=>value.nuclei||value.cell);processing=savedProcessing(first?.nuclei?.recipe,first?.nucleoli?.recipe,undefined,first?.cell?.recipe);if(processing?.nuclei)settings={...settings,nuclearMaxSide:processing.nuclei.detection_max_side_px,nuclearProbability:processing.nuclei.detector.probability,nuclearNms:processing.nuclei.detector.nms};const child=processing?.nucleoli;if(child?.detector.engine==="cytellect-nucleolar-v2")settings={...settings,nucleolarDefinition:{...settings.nucleolarDefinition,source:child.detector.source,marker:child.detector.source==="marker"?child.channel:"",relative:child.detector.relative_threshold},nucleolarSigma:child.detector.smoothing_sigma_px,nucleolarRim:child.detector.rim_exclusion_px,nucleolarMinimumArea:child.detector.minimum_area_px,nucleolarMaximumArea:child.detector.maximum_area_px};}
      if(restoreSettings && (processing?.nucleoli?.detector.engine==="fiji-nucleolar-compartments"||processing?.nucleoli?.detector.engine==="cytellect-ncl-objects"))settings={...settings,nucleolarDefinition:{...settings.nucleolarDefinition,source:"ncl",marker:processing.nucleoli.channel},nucleolarSigma:processing.nucleoli.detector.smoothing_sigma_px,nucleolarMinimumArea:processing.nucleoli.detector.minimum_area_px,nucleolarMaximumArea:processing.nucleoli.detector.maximum_area_px};
      if(restoreSettings && processing?.nucleoli && isCellposeDetector(processing.nucleoli.detector))settings={...settings,nucleolarDefinition:{...settings.nucleolarDefinition,source:"ncl",marker:processing.nucleoli.channel,algorithm:"cellpose"},nucleolarSigma:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null};
      if(restoreSettings && processing?.cells)settings={...settings,cellDefinition:{source:"cellpose",channel:processing.cells.channel}};
      if(restoreSettings && [...targets.values()].some(value=>value.nucleoplasm?.result.protocol==="4.0.0"))settings={...settings,background:"automatic"};
      // What was saved while this was read is newer.
      if(next.workspaceId!==readWorkspace||recordedSpecification.version>=specification.version){specification=recordedSpecification;specificationDirty=false;}
      readWorkspace=next.workspaceId;
      if(restoreSettings && specification.spec){
        settings=normalizedRuntimeSettings(specification.spec.settings);
        const historical=processing?.nucleoli;
        const preserveLegacyMarker=!specification.spec.processing && settings.nucleolarDefinition.source==="marker"
          && historical?.channel===settings.nucleolarDefinition.marker && historical.detector.engine==="cytellect-nucleolar-v2"
          && historical.detector.source==="marker" && historical.detector.protocol_version==="2.0.0";
        const preserveHistoricalCellpose=!specification.spec.processing&&settings.nucleolarDefinition.source==="ncl"
          &&historical?.channel===settings.nucleolarDefinition.marker&&isCellposeDetector(historical.detector)
          &&(!settings.nucleolarDefinition.algorithm||settings.nucleolarDefinition.algorithm==="cellpose");
        processing=preserveLegacyMarker||preserveHistoricalCellpose?processing:specification.spec.processing;
      }
      settings=visibleNucleolarSettings(settings,processing);
      delete next.source;
      publish({assignments,settings,processing,activeTarget:recordedSpecification.spec?.target??state.activeTarget,intakeRows:intakeRows(saved.selection?.entries??[])});replaceData(next);
    }catch(error){releasePreview(next,state.data);throw error;}
    // What came on the screen while this was read, or was read beside it, is not in it.
    unread.clear();lost=new Set(next.fields.filter(field=>field.error?.includes(RESULTS_FAILED)).map(field=>field.id));readShown();readCards();
  }
  // The nuclear detection after registration runs in the background of the researcher's work (#333 review): an action the
  // researcher starts meanwhile (an AI request, adopting, applying) waits for it to end instead of being refused.
  let background:Promise<unknown>|null=null;
  // A message to the AI does not wait for it (#347): what is sent (the text, the saved settings, the adopted results, the
  // images and their design) is read without the candidates being detected. Everything else waits for the answer, because
  // an answer made for other adopted results or stains could not be applied any more.
  let detectionRunning=false,stops=0,asking:Promise<unknown>|null=null;
  // Both save the conditions, and a run is bound to the version it starts from: a message sent while the detection is
  // still starting is sent once its run exists.
  let detectionStart:Promise<void>|null=null,detectionStarted:()=>void=()=>undefined;
  const BUSY="現在の処理が終わるまでお待ちください。",RUN_STOPPED="処理を中止しました。採用済みの領域は保持されています。";
  // The measure on screen is saved behind the researcher's work: no operation is shown, no button closes, and what they
  // start meanwhile begins once it is written. Both write the same settings, so they never run side by side. A save that
  // gets no answer in MEASURE_WAIT_MS is given up: it writes nothing more, takes no answer, and is repeated after the next action.
  let savingMeasure:Promise<void>|null=null;
  /** The server may have taken a save that was given up: the next action reads the saved settings before it writes. */
  let unsure=false;
  /** An action waits for that save, and the screen says so when it takes longer than a moment. */
  async function measureSaved(){
    const place=state.data?.workspaceId,told=setTimeout(()=>{if(savingMeasure&&!state.operation)publish({operation:SAVING_MEASURE});},300);
    try{while(savingMeasure)await savingMeasure;}finally{clearTimeout(told);if(state.operation===SAVING_MEASURE)publish({operation:""});}
    if(state.data?.workspaceId!==place)throw new Error("ワークスペースが切り替わったため、操作を中止しました。");
  }
  async function readSettingsAgain(){
    const id=state.data?.workspaceId;
    if(!id)return;
    const read=await readSpecification(id);
    if(state.data?.workspaceId!==id)return;
    unsure=false;
    if(read.version>specification.version){specification=read;specificationDirty=false;}
  }
  // The experiment of the flow screen (design 2.0.0) follows every change there and is saved behind it: beside a running
  // detection, which it does not change (READING_ONLY), else between the operations. The last change counts.
  let experimentToKeep:NonNullable<RuntimeSpecification["spec"]>["experiment"]|ExperimentKept|undefined,keeping:Promise<void>|null=null,writing:Promise<unknown>|null=null;
  const REREAD=["analysis_spec_changed","channel_assignments_changed"];
  async function keepLatest(){
    while(experimentToKeep!==undefined&&!closed){
      // A run is bound to the version of the settings it starts from: the change is saved once the run exists.
      if(detectionRunning)await detectionStart;
      else if(savingMeasure){await savingMeasure;continue;}
      else if(state.busy){await new Promise<void>(resolve=>{const next=()=>{if(!state.busy||detectionRunning){listeners.delete(next);resolve();}};listeners.add(next);});continue;}
      const own=experimentToKeep,put=own&&"take" in own?own:null;experimentToKeep=undefined;
      for(let turn=1;;turn++){
        const experiment=(put?put.take(specification.spec?.experiment??null,specification.version,new Set(registered.keys())):own) as ExperimentDesign|null;
        const spec={...currentSpecification(specification.spec?.target??state.activeTarget),experiment},write=writeSpecification(workspace(),{version:specification.version,spec});writing=write;
        try{specification=await write;put?.kept(specification.spec?.experiment??null,specification.version);break;}
        // Saved elsewhere in the meantime: the change is put on top of that.
        catch(error){if(!put||turn===4||!(error instanceof ApiError)||!REREAD.includes(error.code))throw error;writing=null;await readAgain();}
        finally{writing=null;}
      }
    }
  }
  async function exclusive<T>(operation:string,task:()=>Promise<T>){
    const detects=operation===BACKGROUND_DETECTION;
    if(savingMeasure)await measureSaved();
    if(keeping&&experimentToKeep===undefined)await keeping.catch(()=>undefined);
    if(detectionRunning&&!detects){
      const before=stops;publish({waiting:operation});
      // A message sent meanwhile is answered first: what it was asked about does not change under it.
      while(background||asking){const running:Promise<unknown>|null=background??asking;await running?.catch(()=>undefined);if(background===running)background=null;}
      publish({waiting:""});
      // 実行を中止 while an analysis waited ends that analysis too; what was to be saved is still saved.
      if(stops!==before&&/(解析|試行|実行|プレビュー)中$/.test(operation)){saveDeferredRequest();throw new Error(RUN_STOPPED);}
    }
    if(state.busy)throw new Error(BUSY);
    if(detects){detectionRunning=true;detectionStart=new Promise(resolve=>{detectionStarted=resolve;});}
    publish({busy:true,error:"",operation});
    try{if(unsure)await readSettingsAgain();return await task();}catch(error){publish({error:message(error)});throw error;}
    finally{if(detects){detectionRunning=false;detectionStarted();detectionStart=null;}publish({busy:asking!==null,operation:asking?ASKING:""});saveDeferredRequest();}
  }
  /** Sends to the AI beside the detection after registration, never beside another operation or another message. */
  async function ask<T>(task:()=>Promise<T>){
    if(savingMeasure)await measureSaved();
    if(asking||state.busy&&!detectionRunning)throw new Error(BUSY);
    publish({busy:true,error:"",...(detectionRunning?{}:{operation:ASKING})});
    const answer=(async()=>{if(unsure)await readSettingsAgain();return task();})();asking=answer;
    try{return await answer;}catch(error){publish({error:message(error)});throw error;}
    finally{asking=null;publish({busy:detectionRunning,...(detectionRunning?{}:{operation:""})});saveDeferredRequest();}
  }
  // A measure chosen while another operation ran (#317 B6) is saved as soon as that operation ends, unless it saved the
  // settings itself; it no longer waits for the next save of the settings, so a reload does not lose it.
  let requestDeferred=false;
  function saveDeferredRequest(){
    // An action that waits for the detection goes first; it saves this when it ends.
    if(!requestDeferred||state.busy||state.waiting)return;requestDeferred=false;
    void saveMeasure();
  }
  function saveMeasure():Promise<void>{
    const id=state.data?.workspaceId,unsaved=()=>requestedChoice!==undefined&&!sameRequest(requestedChoice,specification.spec?.requested_metric);
    if(savingMeasure||!id||!unsaved())return savingMeasure??Promise.resolve();
    // Until this save is given up or another workspace is opened.
    const here=()=>savingMeasure===own&&state.data?.workspaceId===id;
    const save=async()=>{
      // Another measure chosen while this one is written is written after it.
      try{while(here()&&unsaved()){await checkCurrent();if(here())await persistSpecification(specification.spec?.target??state.activeTarget,here);}}
      // Not saved: tried again after the next action.
      catch(error){if(here()){requestDeferred=true;publish({error:message(error)});}}
    };
    let limit:ReturnType<typeof setTimeout>|undefined;
    const late=new Promise<void>(resolve=>{limit=setTimeout(()=>{if(here()){savingMeasure=null;requestDeferred=true;unsure=true;}resolve();},MEASURE_WAIT_MS);});
    // The screen reads the saved settings when it is drawn: without this it would go on with those before.
    const own:Promise<void>=Promise.race([Promise.resolve().then(save),late]).finally(()=>{clearTimeout(limit);if(savingMeasure===own)savingMeasure=null;publish({});});
    return savingMeasure=own;
  }
  /** Revisions of outlines that this page has asked for: the service uses them by itself, and that is no change made elsewhere. */
  const ownRevisions=new Set<string>();
  /** Whether the adopted results, the stains or the settings were changed elsewhere since they were read. */
  async function movedOn(){
    await writing?.catch(()=>undefined);
    const id=workspace(),[same,assignments,recorded]=await Promise.all([adapter.isSelectionCurrent(id),adapter.getChannelAssignments(id),readSpecification(id)]);
    return !same||assignments.version!==state.assignments.version||recorded.version>specification.version;
  }
  /** Reads the workspace again. Images that an import has brought meanwhile are no change that anybody made. */
  async function readAgain(){
    const named=(id:string|null|undefined)=>id?ownRevisions.has(id)?"own":id:null;
    const entries=()=>new Map((adapter.selection()?.entries??[]).map(entry=>[entry.id,fingerprint([named(entry.revision_id),Object.entries(entry.target_revisions??{}).map(([target,id])=>[target,named(id)]),entry.exclusion_reason??null])]));
    const before=entries(),version=specification.version,stains=state.assignments.version;
    await refresh(workspace());
    if(specification.version>version||state.assignments.version!==stains||[...entries()].some(([id,now])=>before.has(id)&&before.get(id)!==now))publish({elsewhere:state.elsewhere+1});
  }
  async function checkCurrent(){if(dependencies.rereads){if(await movedOn())await readAgain();return;}const id=workspace();if(!await adapter.isSelectionCurrent(id))throw new Error("別の画面で採用状態が変わりました。再読み込みしてください。");if((await adapter.getChannelAssignments(id)).version!==state.assignments.version)throw new Error("染色設定が変更されています。再読み込みしてください。");}
  function currentSpecification(target:ReviewTarget){
    const saved:Record<string,unknown>={...specification.spec};
    if(requestedChoice!==undefined){if(requestedChoice)saved.requested_metric=requestedChoice;else delete saved.requested_metric;}
    return {...saved as NonNullable<RuntimeSpecification["spec"]>,channel_assignment_version:state.assignments.version,target,settings:state.settings,processing:state.processing?{...state.processing,cells:state.processing.cells??null}:null,
      measurement:state.settings.background === "confirmed_roi" ? null : state.settings.background === "automatic" ? automaticBackground : rawMeasurement};
  }
  async function persistSpecification(target:ReviewTarget,wanted=()=>true){
    const spec=currentSpecification(target);
    if(!specificationDirty&&fingerprint(specification.spec)===fingerprint(spec))return;
    const choice=requestedChoice,id=workspace(),saved=await writeSpecification(id,{version:specification.version,spec});
    // Another workspace opened meanwhile keeps its own settings, and an answer that came too late changes nothing.
    if(state.data?.workspaceId!==id)return;
    // The server took a save that was given up, perhaps after the settings were read again.
    if(!wanted()){unsure=true;return;}
    specification=saved;specificationDirty=false;
    if(requestedChoice===choice)requestedChoice=undefined;
  }
  function adopted(field:string,target:ReviewTarget,result:SavedResult,recipe:Recipe){const targets={...currentTargets.get(field)};if(target==="nuclei"){delete targets.nucleoli;delete targets.nucleoplasm;}if(target==="nucleoli")delete targets.nucleoplasm;targets[target]={result,recipe};currentTargets.set(field,targets);}
  // A candidate answers the specification it was detected under, by content: a later save that only declares the primary
  // measure (#257 RP-04) or changes the measure shown (#317 B6) keeps it adoptable, as the server does
  // (workspace_runs.same_detection_spec); any other change does not. Of the measurement only its kind counts, also as there:
  // settings that were saved before raw values got a newer version are written with that one at the next save.
  function candidateSignature(field:string){
    const of=[state.settings,state.processing,specification.spec,state.assignments.version];
    // The conditions are the same for every field, and asked for by every card of the list.
    if(!conditions||conditions.of.some((value,position)=>value!==of[position])){const detection:Record<string,unknown>={...specification.spec};for(const key of READING_ONLY)delete detection[key];
      detection.measurement=specification.spec?.measurement?.mode??null;
      conditions={of,text:fingerprint({settings:state.settings,processing:state.processing,spec:detection,assignments:state.assignments.version})};}
    return `${conditions.text}\n${Object.entries(currentTargets.get(field)??{}).map(([target,value])=>`${target}:${value?.result.revision}`).sort().join()}`;}
  let conditions:{of:unknown[];text:string}|null=null;
  function candidate(field:string,target:ReviewTarget){const value=candidateStore.get(field)?.[target];return value?.settingsFingerprint===candidateSignature(field)?value:undefined;}
  /** The candidate to show (display only, never adopted from here). Applying an answer changes the settings that candidates
   * are bound to; while its run is on, nuclei of the same recipe, which the run reuses, stay on screen until it reads them. */
  function shownCandidate(field:string,target:ReviewTarget){
    const value=candidate(field,target);if(value||target!=="nuclei"||!state.busy)return value;
    const earlier=candidateStore.get(field)?.nuclei;if(!earlier)return undefined;
    // Detected again, the field would keep the way in which these nuclei were sized: an analysis keeps its own (A18).
    try{return sameRuntimeRecipe(earlier.recipe,runtimeRecipe("nuclei",nuclearChannel(field),state.settings,{nuclei:earlier,...currentTargets.get(field)},state.processing))?earlier:undefined;}catch{return undefined;}
  }
  /** Whether a field's candidates are being replaced: a run is about to start over them, or it finished the field and its
   * results are still being read. The field keeps saying 検出候補 meanwhile, never 未測定. */
  const replacing=(field:string,target:ReviewTarget)=>state.busy&&(activeRunId?activeTargets.has(target)&&candidateStore.get(field)?.[target]?.runId!==activeRunId:background===null&&candidateStore.has(field));
  /** The regions the run being followed detects. */
  let activeTargets:ReadonlySet<string>=new Set();
  /** Ends the background detection early (other stains were saved while it ran): what it finished is reused by the
   * detection that follows, which measures the same outlines again under the saved stains. */
  let interrupted=false;
  function interruptDetection(){if(!background)return;interrupted=true;if(activeRunId)void adapter.cancelWorkspaceRun(workspace(),activeRunId).catch(()=>undefined);}
  const confirmedNuclear=(field:string)=>{try{return nuclearChannel(field).token;}catch{return null;}};
  // The nucleolar definition follows the recorded stains (A02) until the researcher, an applied answer or saved settings
  // decide it. Settings saved before are never changed.
  let definitionOpen=false;
  /** Defines nucleoli by the recorded nucleolar stain (NPM1 first), else by the DNA-poor region of the nuclear stain. Set
   * before the first detection: the candidates are bound to the settings, so it is left alone once there are any. */
  function proposeDefinition(){
    const fields=(state.data?.fields??[]).filter(field=>!field.exclusionReason&&field.kind!=="reference"),current=state.settings.nucleolarDefinition;
    if(!definitionOpen||!fields.length)return;
    if(fields.some(field=>currentTargets.get(field.id)?.nucleoli||OTHER_REGIONS.some(target=>candidate(field.id,target))))return;
    const marker=defaultNucleolarMarker(fields);if(marker===current.marker)return;
    const valid=!current.marker||fields.every(field=>field.channels.some(channel=>channel.id===current.marker&&channel.role!=="nuclear"&&channel.role!=="unused"));
    if(valid&&fields.some(field=>candidate(field.id,"nuclei")))return;
    publish({settings:{...state.settings,nucleolarDefinition:{...current,source:marker?"marker":"dapi_poor",marker,algorithm:null}}});
  }
  /** Whether nothing has decided the definition yet: the plain default, without settings of its own. */
  const definitionUntouched=()=>{const {nucleolarDefinition:{source,marker,relative},nucleolarSigma,nucleolarRim,nucleolarMinimumArea,nucleolarMaximumArea}=state.settings,plain=defaultRuntimeSettings().nucleolarDefinition;
    return source===plain.source&&!marker&&relative===plain.relative&&!state.processing?.nucleoli&&[nucleolarSigma,nucleolarRim,nucleolarMinimumArea,nucleolarMaximumArea].every(value=>value===null);};
  /** Whether the detection of nuclei may run by itself. A run saves its target with the specification, which every candidate
   * is bound to: in a workspace that works on another region, or holds other candidates (an AI run's nucleoli), detecting
   * nuclei would make those stale. */
  const OTHER_REGIONS=["nucleoli","nucleoplasm","cell"] as const;
  const nucleiOnly=()=>{const saved=specification.spec?.target;
    return (!saved||saved==="nuclei")&&!(state.data?.fields??[]).some(field=>OTHER_REGIONS.some(target=>candidate(field.id,target)));};
  /** The candidates of `target` one action adopts together: the run holding the most of them (a run is adopted whole),
   * or the fields' own candidates when they were made without a run. */
  function adoptionOf(target:ReviewTarget):CandidateAdoption|null{
    const fields=state.data?.fields??[],runs=new Map<string,string[]>();
    for(const field of fields){const value=candidate(field.id,target);if(!value)continue;const run=value.runId??"",held=runs.get(run);if(held)held.push(field.id);else runs.set(run,[field.id]);}
    const [runId,ids]=[...runs].sort((a,b)=>b[1].length-a[1].length)[0]??[];
    if(!ids)return null;
    if(!runId)return {fields:ids,state:"ready",blocking:[]};
    const values=ids.map(id=>candidate(id,target)!),runState=values[0].runState;
    if(runState==="queued"||runState==="running")return {fields:ids,state:"running",blocking:[]};
    if(runState!=="succeeded"&&runState!=="adopted")return {fields:ids,state:"failed",blocking:runFailures.get(runId)??[]};
    const waiting=ids.filter(id=>[...Object.values(candidateStore.get(id)??{})].some(value=>value?.runId===runId&&value.backgroundPending));
    if(waiting.length)return {fields:ids,state:"background",blocking:waiting};
    // An exclusion or another adoption since the run changed the selection it was made from: the server refuses it.
    const excluded=[...candidateStore].filter(([id,value])=>Object.values(value).some(item=>item?.runId===runId)&&!!fieldOf(id)?.exclusionReason).map(([id])=>id);
    const version=adapter.selection?.()?.version;
    if(excluded.length||values.some(value=>value.selection!==undefined&&version!==undefined&&value.selection!==version))return {fields:ids,state:"changed",blocking:excluded};
    return {fields:ids,state:"ready",blocking:[]};
  }
  async function acceptPrepared(field:string,target:ReviewTarget){
    if(!candidate(field,target))return false;
    const serverRun=candidate(field,target)?.runId;if(serverRun){const run=await adapter.waitWorkspaceRun(workspace(),serverRun);if(run.state!=="succeeded"&&run.state!=="adopted")return false;await adapter.acceptWorkspaceRun(workspace(),serverRun);rememberRunAdoption(run);
      // The run adopts all its fields: none of them keeps its candidates on screen (#326 D4).
      // Until the workspace is read again they are what was adopted, so that nothing looks unmeasured in between.
      for(const [id,values] of [...candidateStore])if(id===field||Object.values(values).some(value=>value?.runId===serverRun)){
        for(const key of ["nuclei","nucleoli","nucleoplasm","cell"] as const){const own=values[key];if(own?.runId===serverRun)adopted(id,key,own.result,own.recipe);}
        candidateStore.delete(id);}
      await refresh(workspace());return true;}
    const ordered:ReviewTarget[]=target==="cell"?["cell"]:target==="nuclei"?["nuclei"]:target==="nucleoli"?["nuclei","nucleoli"]:["nuclei","nucleoli","nucleoplasm"];
    const prepared=ordered.flatMap(key=>{const value=candidate(field,key);return value?[{key,value}]:[];});
    for(const {key,value} of prepared){const previous=currentTargets.get(field)?.[key];const result=await adapter.selectRevision(workspace(),value.result.revision,field);if(previous){history(field,key).undo.push(previous);history(field,key).redo=[];}adopted(field,key,result,value.recipe);}
    candidateStore.delete(field);const progress={...state.progress};delete progress[field];publish({progress});return true;
  }
  async function runField(field:string,target:ReviewTarget,preview=false){
    if(!preview && await acceptPrepared(field,target))return;
    const input=registered.get(field);if(!input)throw new Error("登録した画像が見つかりません。");
    const channel=target==="cell"?definitions(field).find(value=>state.settings.cellDefinition?.source==="cellpose"?value.token===state.settings.cellDefinition.channel:value.role!==null&&input.image_info.channels.some(plane=>plane.channel_id===value.token)):nuclearChannel(field);
    if(!channel)throw new Error("画像のチャンネルを選択してください。");
    const signature=candidateSignature(field),targets={...currentTargets.get(field)};
    if(preview)for(const key of ["nuclei","nucleoli","nucleoplasm","cell"] as const){const value=candidate(field,key);if(value)targets[key]={result:value.result,recipe:value.recipe};}
    const progress=(kind:string)=>(status:string)=>publish({operation:`${names.get(field)||state.data?.fields.find(value=>value.id===field)?.label||"視野"}：${kind} ${status==="queued"?"開始待ち":status==="running"?"検出・測定中":"結果を取得中"}`});
    async function perform(kind:ReviewTarget,recipe:Recipe){
      if(!input!.image_info.channels.some(value=>value.channel_id===recipe.defining_channel_id))throw new Error("検出用チャンネルの画像がありません。");
      const result=await adapter.run(workspace(),field,recipe,progress(labels[kind]),state.settings.background==="automatic"?automaticBackground:rawMeasurement,{adopt:!preview});
      if(preview){const values={...candidateStore.get(field)};if(kind==="nuclei"){delete values.nucleoli;delete values.nucleoplasm;}if(kind==="nucleoli")delete values.nucleoplasm;values[kind]={result,recipe,settingsFingerprint:signature};candidateStore.set(field,values);publish({});}
      else {const previous=currentTargets.get(field)?.[kind];if(previous){history(field,kind).undo.push(previous);history(field,kind).redo=[];}adopted(field,kind,result,recipe);}
      if(kind==="nuclei"){delete targets.nucleoli;delete targets.nucleoplasm;}if(kind==="nucleoli")delete targets.nucleoplasm;targets[kind]={result,recipe};
    }
    if(target==="cell"){const recipe=runtimeRecipe("cell",channel,state.settings,targets,state.processing);if(!targets.cell||!sameRuntimeRecipe(targets.cell.recipe,recipe))await perform("cell",recipe);return;}
    const parentRecipe=runtimeRecipe("nuclei",channel,state.settings,targets,state.processing);
    if(!targets.nuclei||!sameRuntimeRecipe(targets.nuclei.recipe,parentRecipe))await perform("nuclei",parentRecipe);
    if(target==="nuclei")return;
    if(target==="nucleoplasm"&&!targets.nucleoli)await perform("nucleoli",runtimeRecipe("nucleoli",channel,state.settings,targets,state.processing));
    const recipe=runtimeRecipe(target,channel,state.settings,targets,state.processing),existing=targets[target];
    if(existing&&sameRuntimeRecipe(existing.recipe,recipe)&&(target!=="nucleoplasm"||(existing.result.protocol==="4.0.0")===(state.settings.background==="automatic")))return;
    await perform(target,recipe);
  }
  // A saved result never changes: a revision's measurements and contours of a field are read once (#317 A4). An adopted
  // candidate and a field reloaded after another change are then shown without reading them again.
  const resultCache=new Map<string,Promise<SavedResult>>();
  function resultOf(revision:string,field:string,recipe?:Recipe){
    const key=`${revision}\u0000${field}`;let value=resultCache.get(key);
    if(!value){value=adapter.readResult(revision,field,recipe);resultCache.set(key,value);value.catch(()=>{if(resultCache.get(key)===value)resultCache.delete(key);});
      // The oldest results leave first; one read again is read from the API.
      while(resultCache.size>RESULT_CACHE_LIMIT)resultCache.delete(resultCache.keys().next().value!);}
    return value;
  }
  // The fields on screen: their results are read first while a run goes on (#317 A2), and with their regions; the cards
  // in view, whose images are read; the fields that hold either, in the order they were seen.
  let displayed:ReadonlySet<string>=new Set(),cards:ReadonlySet<string>=new Set(),seen:string[]=[];
  // What is being read, and what could not be: asked for again after the next refresh or when the field comes back.
  const reading=new Set<string>(),unread=new Set<string>();
  // The fields with a result that the workspace could not read: it is not among those a field on screen reads.
  let lost:ReadonlySet<string>=new Set();
  // How often the pixel size was changed: what was asked for before holds areas of the earlier size.
  let sizes=0;
  /** The image a card shows: the nuclear stain, else the first channel. */
  const cardChannel=(field:ReviewField)=>field.nuclearChannelId||field.channels[0]?.id;
  /** The results a field holds without their regions, adopted and candidates. */
  const partialOf=(id:string)=>[...Object.values(currentTargets.get(id)??{}),...Object.values(candidateStore.get(id)??{})].filter(value=>!!value&&isPartial(value.result)) as TargetResult[];
  /** Changes a field's results wherever the workspace holds them. */
  function changeResults(id:string,change:(result:SavedResult)=>SavedResult){
    const all=<T extends object>(values:T)=>Object.fromEntries(Object.entries(values).map(([key,value])=>[key,value&&{...value,result:change(value.result)}])) as T;
    const targets=currentTargets.get(id),candidates=candidateStore.get(id);
    if(targets)currentTargets.set(id,all(targets));if(candidates)candidateStore.set(id,all(candidates));
  }
  /** Publishes fields that changed; `images`: the maps a field's previews were read into. */
  function changeFields(ids:ReadonlySet<string>,change:(field:ReviewField)=>ReviewField){if(state.data)publish({data:{...state.data,fields:state.data.fields.map(field=>ids.has(field.id)?change(field):field)}});}
  /** Marks fields as seen and gives back the images and regions of those seen longest ago. */
  function keepSeen(ids:readonly string[]){
    const now=new Set(ids);seen=[...seen.filter(id=>!now.has(id)&&!!fieldOf(id)),...ids];
    const left=new Set(seen.slice(0,Math.max(0,seen.length-FIELDS_KEPT)).filter(id=>!displayed.has(id)&&!cards.has(id)));if(!left.size)return;
    seen=seen.filter(id=>!left.has(id));for(const id of left)changeResults(id,withoutRegions);
    const urls=[...left].flatMap(id=>{const field=fieldOf(id);return field?heldImages(field):[];});
    changeFields(left,field=>({...field,previews:{},previewDisplay:{},listImages:undefined,results:Object.fromEntries(Object.entries(field.results).map(([target,result])=>[target,result&&withoutRegions(result)]))}));
    for(const url of urls)URL.revokeObjectURL(url);
  }
  /** Reads the images of a field on screen and the regions of its results. */
  async function readField(id:string){
    const field=fieldOf(id),key=`${id}\u0000screen`,revisions=partialOf(id);
    if(!field||reading.has(key)||unread.has(key)||!revisions.length&&(dependencies.pictures===false||field.channels.every(channel=>hasPreview(field,channel.id))))return;
    reading.add(key);const images={id,channels:field.channels,previews:{...field.previews},previewDisplay:{...field.previewDisplay}},kept=new Set(Object.values(field.previews));
    const results=new Map<string,SavedResult>(),size=sizes;let failed=false;
    const [complete]=await Promise.all([dependencies.pictures===false?true:readPreviews(images),...revisions.map(async value=>{try{results.set(value.result.revision,await resultOf(value.result.revision,id,value.recipe));}catch{failed=true;}})]);
    // Read before the pixel size changed: whatever became of it, it is read again (`readWhole`).
    const early=size!==sizes;if(early){results.clear();failed=false;}
    reading.delete(key);if(!early&&(!complete||failed))unread.add(key);
    const now=fieldOf(id);
    if(closed||!now){for(const url of Object.values(images.previews))if(!kept.has(url))URL.revokeObjectURL(url);return;}
    const full=(result:SavedResult)=>isPartial(result)?results.get(result.revision)??result:result;changeResults(id,full);
    // Another reading of the same field may have ended first: its images stay, the second copies go.
    const previews={...images.previews},previewDisplay={...images.previewDisplay};
    for(const channel of Object.keys(previews))if(hasPreview(now,channel)&&now.previews[channel]!==previews[channel]){if(!kept.has(previews[channel]))URL.revokeObjectURL(previews[channel]);previews[channel]=now.previews[channel];previewDisplay[channel]=now.previewDisplay![channel];}
      else if(!hasPreview(now,channel)&&kept.has(previews[channel])){delete previews[channel];delete previewDisplay[channel];}
    changeFields(new Set([id]),value=>({...value,previews,previewDisplay,results:Object.fromEntries(Object.entries(value.results).map(([target,result])=>[target,result&&full(result)])),
      error:withReason(revisions.length&&!lost.has(id)?withReason(value.error,RESULTS_FAILED,failed):value.error,PREVIEW_FAILED,!complete)}));
  }
  /** Reads a field on screen: again as often as its pixel size changed meanwhile, and once more for results that came meanwhile. */
  async function readWhole(id:string){
    for(let more=true;displayed.has(id);){
      const size=sizes;await readField(id);
      if(size===sizes){if(!more||!partialOf(id).length)return;more=false;}
    }
  }
  /** Reads what the fields on screen lack. */
  function readShown(){for(const id of displayed)void readWhole(id);}
  let cardsRead=0;
  /** Reads the small image of a card. */
  async function readCard(id:string,channel:string){
    const key=`${id}\u0000card`;reading.add(key);let url="";
    try{url=await readListImage(id,channel);}catch{unread.add(key);}
    reading.delete(key);const now=fieldOf(id);
    if(url&&(closed||!now||now.listImages?.[channel])){URL.revokeObjectURL(url);return;}
    if(!closed&&now)changeFields(new Set([id]),value=>({...value,...(url?{listImages:{...value.listImages,[channel]:url}}:{}),
      error:withReason(value.error,PREVIEW_FAILED,!url||unread.has(`${id}\u0000screen`)&&!value.channels.every(item=>hasPreview(value,item.id)))}));
  }
  /** Reads the images of the cards in view, a few at a time; a card that left the view before its turn is passed over. */
  function readCards(){
    for(const id of cards){if(cardsRead>=CARDS_AT_ONCE)return;
      const field=fieldOf(id),channel=field&&cardChannel(field);if(!field||!channel||listImage(field,channel)||reading.has(`${id}\u0000card`)||unread.has(`${id}\u0000card`))continue;
      cardsRead++;void readCard(id,channel).finally(()=>{cardsRead--;readCards();});}
  }
  type RunStep=WorkspaceRun["steps"][number];
  const childTargets:Partial<Record<ReviewTarget,ReviewTarget[]>>={nuclei:["nucleoli","nucleoplasm"],nucleoli:["nucleoplasm"]};
  /** Reads the results of a run's finished steps as candidates while it goes on (#317 A2): each time the run is read,
   * the steps finished since are read, the fields on screen first, at most READ_LIMIT at a time, and shown at once.
   * Nothing is read twice; `settle` reads what is left once the run has ended and gives each candidate its final state. */
  function resultReader(signatures?:Map<string,string>,selection?:number){
    const known=new Map<string,Promise<void>>(),queue:Array<{step:RunStep;run:WorkspaceRun;settle:(error?:unknown)=>void}>=[];let active=0;
    const keyOf=(step:RunStep)=>`${step.field_id}\u0000${step.target}\u0000${step.revision_id}`;
    function store(step:RunStep,run:WorkspaceRun,result:SavedResult){
      const values={...candidateStore.get(step.field_id)};
      // A child from an earlier run does not stay beside the new parent it was not detected in.
      for(const child of childTargets[step.target]??[])if(values[child]&&values[child]!.runId!==run.id)delete values[child];
      values[step.target]={result,recipe:step.recipe!,settingsFingerprint:signatures?.get(step.field_id)??candidateSignature(step.field_id),runId:run.id,runState:run.state,backgroundPending:step.background_pending,selection};
      candidateStore.set(step.field_id,values);
    }
    function pump(){
      // Stable: the fields on screen move ahead, the others keep the run's order.
      queue.sort((a,b)=>Number(displayed.has(b.step.field_id))-Number(displayed.has(a.step.field_id)));
      while(active<READ_LIMIT&&queue.length){
        const item=queue.shift()!;active++;
        resultOf(item.step.revision_id!,item.step.field_id,item.step.recipe!)
          .then(result=>{if(!closed){store(item.step,item.run,result);publish({});}})
          .then(()=>item.settle(),error=>item.settle(error))
          .finally(()=>{active--;pump();});
      }
    }
    /** Takes the steps of `run` finished since it was last offered: the summary that came with a step, or for a field on
     * screen (and where no summary comes) its result, which is read. The caller publishes. */
    function offer(run:WorkspaceRun){
      for(const step of readableSteps(run,displayed)){const key=keyOf(step);if(known.has(key))continue;
        if(step.result&&!step.result.failure&&!displayed.has(step.field_id)){store(step,run,summarised(step.result));known.set(key,Promise.resolve());continue;}
        const done=new Promise<void>((resolve,reject)=>queue.push({step,run,settle:error=>error===undefined?resolve():reject(error)}));
        done.catch(()=>{if(known.get(key)===done)known.delete(key);});known.set(key,done);}
      pump();
    }
    /** Reads what the ended run still has, again for a read that failed while it ran, and records its final state. */
    async function settle(run:WorkspaceRun){
      for(let attempt=0;;attempt++){
        offer(run);
        const reads=readableSteps(run,displayed).map(step=>known.get(keyOf(step))!);
        const outcomes=await Promise.allSettled(reads),failed=outcomes.find(value=>value.status==="rejected");
        if(!failed)break;
        if(attempt)throw (failed as PromiseRejectedResult).reason;
      }
      for(const step of readableSteps(run,displayed)){const value=candidateStore.get(step.field_id)?.[step.target];
        if(value?.runId===run.id){value.runState=run.state;value.backgroundPending=step.background_pending;}}
    }
    return {offer,settle};
  }
  function rememberRunAdoption(run:WorkspaceRun){for(const step of run.steps){const previous=currentTargets.get(step.field_id)?.[step.target];if(previous&&previous.result.revision!==step.revision_id){history(step.field_id,step.target).undo.push(previous);history(step.field_id,step.target).redo=[];}}}
  async function readCandidates(run:WorkspaceRun,signatures?:Map<string,string>,reader=resultReader(signatures)){
    await reader.settle(run);
    runFailures.set(run.id,run.steps.filter(step=>step.state==="failed"||step.state==="blocked").map(step=>step.field_id).filter((id,index,all)=>all.indexOf(id)===index));
    if(state.data){const included=new Set(run.steps.map(step=>step.field_id));publish({data:{...state.data,fields:state.data.fields.map(field=>{
      if(!included.has(field.id))return field;
      const failures=run.steps.filter(step=>step.field_id===field.id&&(step.state==="failed"||step.state==="blocked")).map(step=>`解析処理：${labels[step.target]} — ${step.error?errorCodeMessage(step.error):"依存する領域の処理が完了しませんでした。"}`);
      const existing=field.error?.split("\n").filter(value=>!value.startsWith("解析処理："))??[];
      return {...field,error:[...new Set([...existing,...failures])].join("\n")||undefined};
    })}});}else publish({});
  }
  /** `left`: the opening that asks for it was left; the one after it recovers the run. `beside`: true when a detection of
   * nuclei is still under way and the caller lets it go on in the background. */
  async function recoverRun(left=()=>false,beside=false):Promise<boolean>{
    if(!state.data?.workspaceId||!("currentRun" in adapter))return false;
    // The newest run of these settings. When it was adopted (for example the run of the fields that succeeded after
    // another failed), nothing is recovered: an older, failed run's candidates are not shown over adopted results.
    const latest=await adapter.currentRun(workspace(),specification.version);
    if(left())return false;
    if(!latest||!["queued","running","succeeded","failed","cancelled"].includes(latest.state))return false;
    if(beside&&["queued","running"].includes(latest.state)&&latest.steps.every(step=>step.target==="nuclei"))return true;
    detectionStarted();activeRunId=latest.id;activeTargets=new Set(latest.steps.map(step=>step.target));
    const reader=resultReader(),underWay=["queued","running"].includes(latest.state);
    // The workspace is open: a run can take many minutes, and images are chosen and the run is stopped meanwhile.
    if(underWay&&state.loading)publish({loading:false});
    try{const run=!underWay?latest:await adapter.waitWorkspaceRun(workspace(),latest.id,value=>{reader.offer(value);publish({operation:`保存した処理を再開中 · ${progressLine(value,shortName,targetName,Date.now()/1000)}`,progress:{...state.progress,...fieldProgress(value)},stages:fieldStages(value,targetName)});},attempt=>publish({operation:`接続：確認中 · 再試行 ${attempt}`}));publish({progress:{...state.progress,...fieldProgress(run)},stages:{}});await readCandidates(run,undefined,reader);}
    finally{activeRunId=null;if(Object.keys(state.stages).length)publish({stages:{}});}
    return false;
  }
  /** The researcher's work goes on beside a detection, and what cannot be done beside it waits for its end. */
  function inBackground(task:()=>Promise<unknown>){
    const run=exclusive(BACKGROUND_DETECTION,async()=>{interrupted=false;
      try{await task();}catch(error){if(!interrupted)throw error;}});
    background=run;void run.catch(()=>undefined).finally(()=>{if(background===run)background=null;});
    return run;
  }
  /** The header's name of a field: the part that differs, so the line stays readable (#326 U09, U16). */
  const shortName=(id:string)=>{const known=index();known.short??=shortFieldNames(known.fields);return known.short.get(id)??fieldName(id);};
  const fieldName=(id:string)=>names.get(id)||fieldOf(id)?.label||"視野";
  const targetName=(value:string)=>labels[value as keyof typeof labels]??value;
  const progressOf=(ids:readonly string[],value:FieldProgress)=>({...state.progress,...Object.fromEntries(ids.map(id=>[id,value]))});
  /** Starts a run for the fields and follows it per field; a lost connection while following is retried, not failed. */
  async function followRun(target:ReviewTarget,ids:string[],preview:boolean,signatures:Map<string,string>){
    // The selection version is part of the key: after another field is adopted or excluded, the same fields and settings
    // start a new run instead of reading back the one made under the earlier selection, which can no longer be adopted.
    const selection=adapter.selection?.()?.version;
    const key=fingerprint({workspace:workspace(),version:specification.version,selection:selection??null,target,purpose:preview?"preview":"measurement",fields:ids.map(id=>({id,signature:candidateSignature(id)}))});
    if(!runRequests.has(key))runRequests.set(key,crypto.randomUUID());
    const created=await adapter.startWorkspaceRun(workspace(),{request_id:runRequests.get(key)!,spec_version:specification.version,target,field_ids:ids,purpose:preview?"preview":"measurement"});
    detectionStarted();activeRunId=created.id;activeTargets=new Set(created.steps.map(step=>step.target));if(interrupted&&background)interruptDetection();publish({progress:{...state.progress,...fieldProgress(created)},stages:fieldStages(created,targetName)});
    // Each reading of the run shows what it finished since, field by field (#317 A2).
    const reader=resultReader(signatures,selection);reader.offer(created);
    const run=await adapter.waitWorkspaceRun(workspace(),created.id,value=>{reader.offer(value);publish({operation:progressLine(value,shortName,targetName,Date.now()/1000),progress:{...state.progress,...fieldProgress(value)},stages:fieldStages(value,targetName)});},
      attempt=>publish({operation:`接続：確認中 · 再試行 ${attempt} · ${Object.values(state.progress).filter(value=>value==="候補を確認"||value==="保存済み").length} 視野 完了`}));
    publish({progress:{...state.progress,...fieldProgress(run)},stages:{}});
    return {run,key,reader};
  }
  async function runServer(target:ReviewTarget,fieldId?:FieldChoice,preview=false){
    // The worker runs the fields in this order, one field's regions together (#317 A2): the fields on screen first,
    // then the field list's order (group, run, name), so the results the researcher looks at come first.
    const chosen=orderedFields(state.data!.fields,specification.spec?.experiment??null).filter(field=>!field.exclusionReason&&picked(field.id,fieldId))
      .sort((a,b)=>Number(displayed.has(b.id))-Number(displayed.has(a.id)));
    if(!chosen.length)throw new Error("解析する画像を選択してください。");
    if(!preview&&chosen.length===1&&candidate(chosen[0].id,target)?.runId&&candidate(chosen[0].id,target)?.runState==="succeeded"&&!candidate(chosen[0].id,target)?.backgroundPending){await acceptPrepared(chosen[0].id,target);return;}
    // Without a nuclear stain on any chosen field the detection cannot start: said here, by its cause.
    if(target==="nuclei"&&chosen.every(field=>!confirmedNuclear(field.id)))throw new Error(NUCLEAR_STAIN_REQUIRED);
    publish({progress:progressOf(chosen.map(field=>field.id),"準備中")});
    // A request that never started leaves no 準備中 behind: the saved results show again (#284 W8).
    try{await persistSpecification(target);}catch(error){const progress={...state.progress};for(const field of chosen)if(progress[field.id]==="準備中")delete progress[field.id];publish({progress});throw error;}
    if(!preview)publish({activeTarget:target});stopped=false;
    const signatures=new Map(chosen.map(field=>[field.id,candidateSignature(field.id)]));
    try{let {run,key,reader}=await followRun(target,chosen.map(field=>field.id),preview,signatures);
      await readCandidates(run,signatures,reader);
      if(run.state==="cancelled"){runRequests.delete(key);throw new Error(RUN_STOPPED);}
      // A field without a nuclear stain fails its nuclear detection for that reason, not for its settings' values.
      const unstained=(field:string)=>{if(target!=="nuclei")return false;try{nuclearChannel(field);return false;}catch{return true;}};
      const failure=()=>run.steps.filter(step=>step.error).map(step=>`${fieldName(step.field_id)}：${unstained(step.field_id)?NUCLEAR_STAIN_MISSING:errorCodeMessage(step.error!)}`).join("\n");
      if(run.state==="failed"){runRequests.delete(key);
        // One field's failure does not hold the others back (#284 W8): the same run without the failed fields reuses
        // their finished steps, and its fields are adopted. The failed fields keep 「失敗」 and their reason.
        const done=completedFields(run).filter(id=>signatures.has(id));
        if(preview||!done.length)throw new Error(failure());
        const failed=failure(),again=await followRun(target,done,preview,signatures);run=again.run;key=again.key;reader=again.reader;
        await readCandidates(run,signatures,reader);
        if(run.state!=="succeeded"){runRequests.delete(key);throw new Error(failed);}
        publish({error:failed});
      }
      if(!preview){const adopted=run.steps.map(step=>step.field_id).filter((id,index,all)=>all.indexOf(id)===index);
        publish({progress:progressOf(adopted,"採用中")});
        await adapter.acceptWorkspaceRun(workspace(),run.id);rememberRunAdoption(run);for(const id of adopted)candidateStore.delete(id);
        // 採用中 stays until the adopted results are read, so a field never shows 未測定 in between.
        await refresh(workspace());
        const progress={...state.progress};for(const id of adopted)delete progress[id];publish({progress});}
    }catch(error){
      // A field still marked 準備中 or 待機 did not start: the request itself failed.
      const progress={...state.progress};for(const field of chosen)if(progress[field.id]==="準備中")delete progress[field.id];publish({progress});throw error;
    }finally{activeRunId=null;if(Object.keys(state.stages).length)publish({stages:{}});}
  }
  async function runInternal(target:ReviewTarget,fieldId?:FieldChoice,preview=false){
    await checkCurrent();
    if(target==="cell"&&state.settings.cellDefinition?.source==="cellpose"){
      const defining=state.settings.cellDefinition.channel;if(!defining)throw new Error("analysis_run_cell_channel_required");
      if(state.data!.fields.filter(field=>!field.exclusionReason&&picked(field.id,fieldId)).some(field=>!field.channels.some(ch=>ch.id===defining&&ch.role!=="unused")))throw new Error("analysis_run_cell_channel_unknown");
    }
    if(target==="nucleoli"||target==="nucleoplasm"){
      const chosen=state.data!.fields.filter(field=>!field.exclusionReason&&picked(field.id,fieldId));
      for(const field of chosen){
        const definition=state.settings.nucleolarDefinition;
        const channel=nuclearChannel(field.id);
        if(!channel)throw new Error("analysis_run_nuclear_parent_required");
        if(definition.source==="ncl"&&state.processing?.nucleoli?.detector.engine!=="fiji-nucleolar-compartments"){
          const parents=currentTargets.get(field.id)??{},parent=parents.nuclei;
          if(!parent||!sameRuntimeRecipe(parent.recipe,runtimeRecipe("nuclei",channel,state.settings,parents,state.processing)))throw new Error("analysis_run_nuclear_parent_required");
        }
        if(definition.source!=="dapi_poor"){
          if(!definition.marker)throw new Error("analysis_run_nucleolar_marker_required");
          if(definition.marker===channel.token||!field.channels.some(ch=>ch.id===definition.marker&&ch.role!=="unused"))throw new Error("analysis_run_nucleolar_marker_unknown");
        }
      }
    }
    if("startWorkspaceRun" in adapter){await runServer(target,fieldId,preview);return;}
    await persistSpecification(target);if(!preview)publish({activeTarget:target});stopped=false;
    const fields=state.data!.fields.filter(field=>!field.exclusionReason&&picked(field.id,fieldId));if(!fields.length)throw new Error("解析する画像を選択してください。");
    const failures:string[]=[];for(const field of fields){if(stopped||closed)break;try{await runField(field.id,target,preview);}catch(error){failures.push(`${field.label}：${message(error)}`);}}
    if(!preview)await refresh(workspace());if(failures.length)throw new Error(failures.join("\n"));
  }
  /** What an answer would set, without setting it. */
  function resolveProposal(proposal:ValidatedProposal,fieldId?:string){
    const channels=definitions(fieldId);try{const nucleus=nuclearChannel(fieldId),index=channels.findIndex(value=>value.token===nucleus.token);if(index>=0)channels[index]=nucleus;}catch{}
    const hasImages=!!state.data?.fields.length,automatic=hasImages&&(["nuclear-intensity","nuclear-ncl"].includes(proposal.draft.recipe)||!!proposal.draft.processing?.cells),processing=automatic?applicableProcessing(proposal,channels):null;if(automatic&&!processing?.nuclei&&!processing?.cells)throw new Error("核のチャンネルを確認してから解析案を適用してください。");
    let selectedProcessing:ProposalProcessing|null=null;
    const selectedField=fieldId||state.data?.fields.find(value=>!value.exclusionReason)?.id;
    if(selectedField){try{selectedProcessing=runtimeProposalProcessing(nuclearChannel(selectedField),state.settings,currentTargets.get(selectedField)??{},state.processing);}catch{/* Missing live selection cannot authorize an experimental model. */}}
    preserveNclModelSelection(processing,selectedProcessing);
    if(hasImages&&proposal.draft.recipe==="supplied-regions"&&!processing?.cells){const cell=fieldId?currentTargets.get(fieldId)?.cell:undefined;if(!["manual","cellpose_cell"].includes(cell?.recipe.source??"")||cell?.recipe.region_set_id!=="cell"||!regionCount(cell.result))throw new Error("選択視野の採用済み細胞ROIを確認してください。");}
    let settings=processing?.nuclei?{...state.settings,nuclearMaxSide:processing.nuclei.detection_max_side_px,nuclearProbability:processing.nuclei.detector.probability,nuclearNms:processing.nuclei.detector.nms}:{...state.settings};
    const child=processing?.nucleoli;if(child?.detector.engine==="cytellect-nucleolar-v2")settings={...settings,nucleolarDefinition:{...settings.nucleolarDefinition,source:child.detector.source,marker:child.detector.source==="marker"?child.channel:"",relative:child.detector.relative_threshold},nucleolarSigma:child.detector.smoothing_sigma_px,nucleolarRim:child.detector.rim_exclusion_px,nucleolarMinimumArea:child.detector.minimum_area_px,nucleolarMaximumArea:child.detector.maximum_area_px};else if(child&&isCellposeDetector(child.detector))settings={...settings,nucleolarDefinition:{...settings.nucleolarDefinition,source:"ncl",marker:child.channel,algorithm:"cellpose"},nucleolarSigma:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null};else if(child&&(child.detector.engine==="cytellect-ncl-objects"||child.detector.engine==="fiji-nucleolar-compartments"))settings={...settings,nucleolarDefinition:{...settings.nucleolarDefinition,source:"ncl",marker:child.channel,algorithm:child.detector.engine==="cytellect-ncl-objects"?"objects":"legacy"},nucleolarSigma:child.detector.smoothing_sigma_px,nucleolarMinimumArea:child.detector.minimum_area_px,nucleolarMaximumArea:child.detector.maximum_area_px};
    if(processing?.cells)settings={...settings,cellDefinition:{source:"cellpose",channel:processing.cells.channel}};
    settings=visibleNucleolarSettings(settings,processing);
    const draft=proposal.draft as ValidatedProposal["draft"] & {background?:{mode:RuntimeSettings["background"]}|null;gfp_selection?:{channel:string;unit:"nucleus"|"cell_roi";method:"manual"|"batch_otsu"|"negative_control";threshold:number|null;values:"raw"|"corrected";keep:"positive"|"negative";percentile:number}|null}, metrics=hasImages?draft.metrics:draft.metrics.filter(value=>value.channel===null), first=metrics[0], firstFigure=draft.figures.find(value=>hasImages||value.channel===null);
    const metricMap:Record<string,string>={area:"area_px",mean_raw:"mean",integral_raw:"integrated",integral_corrected:"integrated_corrected"};
    const metric=first?(metricMap[first.metric]??first.metric):null;
    if(draft.background)settings={...settings,background:draft.background.mode};
    const prior=specification.spec;
    const priorSelection=prior?.selection&&typeof prior.selection==="object"?prior.selection as Record<string,unknown>:{};
    let selection=priorSelection;
    const gate=draft.gfp_selection;
    if(gate&&hasImages){
      const {channel_gate:priorChannelGate,...legacySelection}=priorSelection;void priorChannelGate;
      const previousGate=priorSelection.gfp&&typeof priorSelection.gfp==="object"?priorSelection.gfp as Record<string,unknown>:{};
      if(gate.method==="negative_control"&&gate.unit==="nucleus"){
        const controls=previousGate.control_field_ids;
        if(Array.isArray(controls)&&controls.length)selection={...legacySelection,gfp:{version:"1.0.0",gate_protocol:"gfp-gate/2.0.0",gfp_channel_id:gate.channel,percentile:gate.percentile,control_field_ids:controls,keep:gate.keep}};
      }else if(gate.method!=="negative_control")selection={...legacySelection,gfp:{...(gate.unit==="cell_roi"?{unit:"cell_roi"}:{}),version:"1.1.0",gate_protocol:"gfp-gate/3.0.0",gfp_channel_id:gate.channel,method:gate.method,threshold:gate.threshold,values:gate.values,keep:gate.keep}};
    }
    const statistical=prior?.statistics&&typeof prior.statistics==="object"?prior.statistics:{};
    const figure=prior?.figure&&typeof prior.figure==="object"?prior.figure:{};
    const target:ReviewTarget=processing?.cells&&!processing.nucleoli?"cell":draft.recipe==="supplied-regions"?"cell":draft.recipe==="none"?(prior?.target??state.activeTarget):first?.region==="nucleoplasm"||["ncl_log2_nucleoplasm_over_nucleoli","nucleolar_area_fraction","nucleolar_count"].includes(first?.metric??"")?"nucleoplasm":first?.region==="nucleoli"?"nucleoli":processing?.nucleoli?"nucleoli":"nuclei";
    // What the proposal asks to measure is what the image screen shows (#317 B6); a proposal without one keeps the earlier.
    const asked=proposalRequest({...draft,metrics},target);
    const presentation=mergedPresentation(prior?.figure_presentation,(draft as {figure_presentation?:FigurePresentationDraft|null}).figure_presentation);
    const composed=(draft as {figure_presentation?:unknown}).figure_presentation&&(figure as {composition_by?:string}).composition_by!=="researcher"?{composition_by:"proposal"}:{};
    const nextProcessing=automatic?processing?{...processing,signal:null}:null:state.processing;
    const spec:NonNullable<RuntimeSpecification["spec"]>={...prior,channel_assignment_version:state.assignments.version,target,settings,processing:nextProcessing,measurement:settings.background==="confirmed_roi"?null:settings.background==="automatic"?automaticBackground:rawMeasurement,
      metrics,selection,additional_analyses:draft.additional_analyses??[],figure_proposals:draft.figures,
      // The figure's composition and legend facts (prompt 2026-11-19.1); an earlier draft has none.
      figure_presentation:presentation,
      statistics:{...statistical,method:draft.statistics,...(metric?{metric,channel_id:first.channel}: {}),...(draft.statistics.y?{metric:metricMap[draft.statistics.y.metric]??draft.statistics.y.metric,channel_id:draft.statistics.y.channel}:{}),...(draft.statistics.x?{x_metric:metricMap[draft.statistics.x.metric]??draft.statistics.x.metric,x_channel_id:draft.statistics.x.channel}:{x_metric:null,x_channel_id:null})},
      ...(firstFigure||Object.keys(figure).length?{figure:{...figure,...(firstFigure?{metric:metricMap[firstFigure.metric]??firstFigure.metric,channel_id:firstFigure.channel}:{}),...composed}}:{})};
    return {settings,processing:nextProcessing,target,spec,asked,definesNucleoli:!!child,draft,metric:metric??null};
  }
  function applyProposal(fieldId?:string){
    if(!state.proposal)throw new Error("解析案がありません。");
    const next=resolveProposal(state.proposal,fieldId);
    if(next.definesNucleoli)definitionOpen=false;
    beforeFigure=null;beforeProposal={settings:state.settings,processing:state.processing,specification:structuredClone(specification)};
    if(next.asked)requestedChoice=next.asked;
    specificationDirty=true;specification={...specification,spec:next.spec};
    publish({processing:next.processing,settings:next.settings,activeTarget:next.target});
  }
  /** Whether an answer to run changes the figure alone (#347): the fields it covers are adopted under the same detection
   * and measurement, and it asks for the comparison already made, with nothing else. Any difference runs it. */
  function changesFigureOnly(proposal:ValidatedProposal,compared:RequestedMetric|null,fields:string[],fieldId?:string){
    const draft=proposal.draft as ValidatedProposal["draft"]&{figure_presentation?:FigurePresentationDraft|null;gfp_selection?:unknown},saved=specification.spec;
    const statistics=saved?.statistics as {method?:{kind?:string;test?:string|null;omnibus?:string|null}|null;metric?:string;channel_id?:string|null;comparisons?:unknown[]}|null|undefined;
    const plot=(saved?.figure as {plot?:{presentation?:unknown}|null}|null|undefined)?.plot;
    if(!draft.figure_presentation||draft.scope==="selected"||!fields.length||draft.additional_analyses?.length||draft.assignments?.length||draft.choices?.length||draft.gfp_selection)return false;
    if(statistics?.method?.kind!=="comparison"||!statistics.comparisons?.length||!plot?.presentation)return false;
    const method=draft.statistics;
    if(method.kind!=="comparison"||(method.test??null)!==(statistics.method.test??null)||(method.omnibus??null)!==(statistics.method.omnibus??null)||method.x||method.y)return false;
    let next:ReturnType<typeof resolveProposal>;try{next=resolveProposal(proposal,fieldId);}catch{return false;}
    // One measure, the compared one, in the measurements and in every figure asked for.
    const asked=next.asked;
    if(!asked||!compared||!sameRequest(asked,compared)||canonicalRequest(statistics.metric??"")!==asked.metric||!draft.metrics.length)return false;
    const same=(value:{metric:string;channel:string|null;region?:string|null})=>value.metric===draft.metrics[0].metric&&value.channel===draft.metrics[0].channel&&(value.region??null)===(draft.metrics[0].region??null);
    if(!draft.metrics.every(same)||!draft.figures.every(same))return false;
    // Measured as the answer would measure: outlined backgrounds may have changed since, so those are measured again.
    const mode=next.settings.background==="raw"?"raw_intensity":next.settings.background==="automatic"?"automatic_background":null;
    if(!mode||next.settings.background!==state.settings.background)return false;
    // Detecting under the answer would make the adopted outlines again: the same recipe for the compared region, for the
    // regions it is made from and for every region the answer names.
    const regions=new Set<ReviewTarget>([asked.region_set_id,...(asked.region_set_id==="cell"?[]:["nuclei" as const]),...(asked.region_set_id==="nucleoplasm"||next.processing?.nucleoli?["nucleoli" as const]:[]),...(next.processing?.cells?["cell" as const]:[])]);
    const again=(id:string,target:ReviewTarget)=>{
      const adopted=currentTargets.get(id)??{},saved=adopted[target];if(!saved||candidate(id,target)||saved.result.measurement?.mode!==mode)return false;
      const nucleus=target==="cell"?undefined:nuclearChannel(id);
      if(nucleus&&next.processing?.nuclei&&next.processing.nuclei.channel!==nucleus.token)return false;
      const channel=nucleus??definitions(id).find(value=>value.token===(next.settings.cellDefinition?.source==="cellpose"?next.settings.cellDefinition.channel:saved.recipe.defining_channel_id));
      return !!channel&&sameRuntimeRecipe(saved.recipe,runtimeRecipe(target,channel,next.settings,adopted,next.processing));
    };
    try{return fields.every(id=>[...regions].every(target=>again(id,target)));}catch{return false;}
  }
  function dropImport(key:string,paths:string[]){for(const path of paths){files.delete(path);omeFiles.delete(path);hashes.delete(path);const index=added.findIndex(value=>value.path===path);if(index>=0)added.splice(index,1);}uploadKeys.delete(key);}
  /** Lists a registered image from the answer to its upload; those that arrive close together, in one go. Its image is
   * read when its card or itself is on screen, not the whole workspace after each upload. */
  const arrived:ImportedField[]=[];let arrivedAt=0;
  function showImported(saved:ImportedField,key:string){
    uploaded.set(key,saved.id);names.set(saved.id,key.split("/").at(-1)||key);registered.set(saved.id,saved);if(!state.data)return;
    arrived.push(saved);if(Date.now()-arrivedAt<ARRIVALS_EVERY_MS)return;
    arrivedAt=Date.now();
    const fields=[...state.data.fields],channels=[...state.data.channels],places=new Map(fields.map((field,index)=>[field.id,index]));
    for(const value of arrived.splice(0)){
      const place=places.get(value.id)??fields.length,known=fields[place],field=reviewField(value,place,state.assignments);field.label=names.get(value.id)||field.label;
      for(const channel of field.channels)if(!channels.some(item=>item.id===channel.id))channels.push(channel);
      fields[place]=known?{...field,previews:known.previews,previewDisplay:known.previewDisplay,listImages:known.listImages}:field;places.set(value.id,place);
    }
    publish({data:{...state.data,fields,channels},operation:`${uploaded.size} 視野を登録済み`});
  }
  /** The saved design, read before any image: it says which field comes first, and which two a two-group design opens on. */
  async function openingDesign(id?:string):Promise<ExperimentDesign|null>{
    try{const workspaceId=id??await newestWorkspaceId();return workspaceId?(await readSpecification(workspaceId)).spec?.experiment??null:null;}
    catch{return null;}
  }
  function intakeRows(entries:readonly SelectionEntry[]):IntakeRow[]{
    return entries.filter(entry=>!entry.field_id&&!entry.exclusion_reason).map(entry=>({entry:entry.id,names:entry.intake?.names??[],
      state:entry.intake?(entry.intake.state==="rejected"?"rejected":"pending"):"legacy",code:entry.intake?.code??null,mask:isMaskRow(entry.intake),target:entry.intake?.target??null}));
  }
  /** Puts registered fields where the researcher asked (the row's target), once, then forgets the target (#284 control C).
   * Run after every addition and when a workspace opens, so an interrupted addition is placed after a restart. */
  async function applyTargets(){
    const selection=adapter.selection(),design=specification.spec?.experiment;if(!selection)return;
    const placed=selection.entries.filter(entry=>entry.field_id&&entry.intake?.target);if(!placed.length||!design)return;
    const places=placed.flatMap(entry=>{const target=entry.intake!.target!;
      if(design.fields?.[entry.field_id!]||!(design.runs??[]).some(run=>run.id===target.run_id)||!(design.groups??[]).some(group=>group.id===target.group_id))return [];
      return [[entry.field_id!,{run_id:target.run_id,group_id:target.group_id,sample:target.sample}] as const];});
    const next=places.length?assignEach(design,places):design;
    if(next!==design){specification=await writeSpecification(workspace(),{version:specification.version,spec:{...specification.spec!,experiment:next}});specificationDirty=false;}
    await adapter.clearTargets(workspace(),placed.map(entry=>entry.id));
  }
  /** Forgets the files this session holds for a row (removed, or replaced by other files): they are never resent under it. */
  function forgetEntry(entry:string){for(const [key,id] of [...uploadKeys])if(id===entry){const grouped=groupFiles(added).fields.find(field=>field.key===key);dropImport(key,grouped?Object.values(grouped.files).map(file=>file.path):[key]);}}
  /** An addition interrupted before its fields were placed is placed when the workspace opens again. */
  async function placeAfterRestart(){if(!state.data?.workspaceId||!adapter.selection()?.entries.some(entry=>entry.field_id&&entry.intake?.target))return false;await applyTargets();return true;}
  /** Adds images (implementation plan, sections 5.2-5.4). Order: not a TIFF → same content → fields → name conflicts. */
  /** Forgets every file this session holds that did not become a field. Whatever ends an addition early (no answer
   * before or while sending, a changed workspace, 実行を中止, a file that cannot be read any more), nothing unsent
   * stays behind for a later addition to send on its own, into that addition's run and group. */
  function dropUnsent(){
    for(const path of [...files.keys()])if(!sentPaths.has(path)){files.delete(path);omeFiles.delete(path);hashes.delete(path);}
    for(let index=added.length-1;index>=0;index--)if(!sentPaths.has(added[index].path))added.splice(index,1);
    for(const key of [...uploadKeys.keys()])if(!uploaded.has(key))uploadKeys.delete(key);
  }
  async function intake(list:File[],mode:"automatic"|"single",target:IntakeTarget|null,options:{entry?:string;separate?:boolean}={}):Promise<IntakeOutcome>{
    try{return await intakeOnce(list,mode,target,options);}
    catch(error){
      dropUnsent();
      publish({importIssues:groupFiles(added,mode).issues.filter(issue=>issue.kind!=="duplicate_content"&&issue.kind!=="duplicate_channel").map(shownIssue)});
      throw error;
    }
  }
  async function intakeOnce(list:File[],mode:"automatic"|"single",target:IntakeTarget|null,options:{entry?:string;separate?:boolean}):Promise<IntakeOutcome>{
    stopped=false;arrived.length=0;const outcome=emptyOutcome();let halted=false,warmedAt:number|null=null;
    if(!registered.size&&definitionUntouched())definitionOpen=true;
    // The engine asked for at the first registered field may have gone idle in a long addition: ask again at its end,
    // also when it was stopped or interrupted, as its registered fields stay and can be run.
    const warmAgain=()=>{if(warmedAt!==null&&Date.now()-warmedAt>WARM_AGAIN_MS)warmEngine();};
    if(!list.length){outcome.empty="nothing";publish({intake:outcome});return outcome;}
    // A batch has its own identity: names in a later drop cannot overwrite earlier pixels.
    const batch=`import-${crypto.randomUUID()}`,fresh:AddedFile[]=[],freshOme:string[]=[],oversized=new Set<string>();
    const known=new Map<string,string>();
    for(const field of registered.values())for(const input of Object.values(field.image_info.inputs??{}))known.set(input.sha256,names.get(field.id)||field.display_name||field.id);
    // A row sent again (差し替え, e.g. after a reconnection) may hold the very files it still keeps: they are not copies of themselves.
    const replacing=new Set<string>();
    if(options.entry)for(const [key,id] of uploadKeys)if(id===options.entry){const grouped=groupFiles(added).fields.find(field=>field.key===key);for(const path of grouped?Object.values(grouped.files).map(file=>file.path):[key])replacing.add(path);}
    for(const [path,sha256] of hashes)if(!replacing.has(path))known.set(sha256,shownPath(path));
    for(const file of list){
      const originalPath=intakePath(file);if(!isSupportedImage(originalPath)){outcome.skipped.push({name:originalPath});continue;}
      let path=`${batch}/${originalPath}`;
      if(files.has(path))path=`${batch}/image-${crypto.randomUUID()}/${originalPath}`;
      let sha256:string|undefined;
      if(file.size>FIELD_FILE_LIMIT)oversized.add(path);
      else{let bytes:ArrayBuffer;
        // A file that can no longer be read (moved, deleted, its drive removed) is this item's failure, not the addition's.
        try{bytes=await file.arrayBuffer();}catch{outcome.rejected.push({entry:null,names:[recordedName(originalPath)],code:FILE_UNREADABLE_CODE});continue;}
        sha256=hex(await crypto.subtle.digest("SHA-256",bytes));
        const same=known.get(sha256);
        if(same!==undefined&&!options.separate){const id=crypto.randomUUID();copies.set(id,{file,name:originalPath});outcome.duplicates.push({id,name:originalPath,sameAs:same});continue;}
        known.set(sha256,originalPath);hashes.set(path,sha256);}
      if(!oversized.has(path)&&await tiffHasOmeMetadata(file)){omeFiles.set(path,file);freshOme.push(path);}
      else fresh.push({path,size:file.size,...(sha256?{sha256}:{}),inputMode:oversized.has(path)?"native":await tiffInputMode(file)});
      files.set(path,file);
    }
    if(!fresh.length&&!freshOme.length){if(!outcome.duplicates.length)outcome.empty="no_images";publish({intake:outcome});return outcome;}
    added.push(...fresh);let grouping=groupFiles(added,mode);
    // A name conflict holds its own field only (unsent, no row); the other fields are registered (#284 control B).
    for(const issue of grouping.issues){if(issue.kind!=="duplicate_channel")continue;
      const field=grouping.fields.find(value=>value.key===issue.field);if(!field||uploaded.has(field.key))continue;
      const paths=[...new Set([...issue.paths,...Object.values(field.files).map(file=>file.path)])];
      outcome.held.push({names:paths.map(shownPath),reason:"duplicate_channel"});dropImport(field.key,paths);}
    if(outcome.held.length)grouping=groupFiles(added,mode);
    publish({importIssues:grouping.issues.filter(issue=>issue.kind!=="duplicate_content"&&issue.kind!=="duplicate_channel").map(shownIssue)});
    const batchFields=grouping.fields.filter(field=>!uploaded.has(field.key)&&(!options.entry||field.key.startsWith(`${batch}/`)));
    const batchOme=[...omeFiles.keys()].filter(key=>!uploaded.has(key)&&(!options.entry||freshOme.includes(key)));
    if(options.entry&&batchFields.length+batchOme.length!==1){for(const field of batchFields)dropImport(field.key,Object.values(field.files).map(file=>file.path));for(const key of batchOme)dropImport(key,[key]);
      throw new Error("差し替えには、この行と同じ 1 視野の画像が必要です。");}
    if(!state.data?.workspaceId){const created=await adapter.create(dependencies.title);replaceData({...emptyData(),workspaceId:created.id,title:created.title});}else await checkCurrent();
    if(options.entry)forgetEntry(options.entry);
    try{
      type Sending={key:string;paths:string[];entry:string;shown:string[];refusal:string|null;row:IntakeRecord;upload:(entry:string)=>Promise<ImportedField>};
      const prepare=(key:string,paths:string[],refusal:string|null,upload:Sending["upload"]):Sending=>{
        const shown=paths.map(path=>recordedName(shownPath(path)));
        if(options.entry)uploadKeys.set(key,options.entry);
        if(!uploadKeys.has(key)){
          // Images added again under the names of a row whose upload was interrupted resolve that row, when they go
          // where the row was going (the same run and group, or none for both). A refused row, or a row going
          // elsewhere, is another image's record: it stays, and never passes its group on.
          const taken=new Set(uploadKeys.values()),wanted=[...shown].sort().join("\u0000"),place=(value:IntakeTarget|null|undefined)=>value?`${value.run_id}\u0000${value.group_id}\u0000${value.sample??""}`:"";
          const earlier=adapter.selection()?.entries.find(value=>!value.field_id&&!value.exclusion_reason&&!taken.has(value.id)&&value.intake?.state==="pending"
            &&[...value.intake.names].sort().join("\u0000")===wanted&&place(value.intake.target)===place(target));
          uploadKeys.set(key,earlier?.id??crypto.randomUUID());
        }
        const entry=uploadKeys.get(key)!;
        // This addition's run and group; a row sent again without one keeps what it recorded.
        const recorded=options.entry?undefined:adapter.selection()?.entries.find(value=>value.id===entry)?.intake;
        const rowTarget=target??recorded?.target??null,separate=options.separate??recorded?.separate;
        return {key,paths,entry,shown,refusal,upload,row:{names:shown,state:"pending",...(rowTarget?{target:rowTarget}:{}),...(separate?{separate:true}:{})}};
      };
      const send=async({key,paths,entry,shown,refusal,upload}:Sending)=>{
        let saved:ImportedField;
        try{if(refusal)throw new ApiError(refusal,422);saved=await upload(entry);}
        catch(error){if(!itemRefusal(error))throw error;
          await adapter.recordImport(workspace(),entry,{state:"rejected",stage:"register",code:error.code});
          outcome.rejected.push({entry,names:shown,code:error.code});dropImport(key,paths);return;}
        // Counted as registered once the upload answered, whatever fails after it (reading the preview, a re-read).
        for(const path of paths)sentPaths.add(path);
        outcome.registered.push({fieldId:saved.id,names:shown});
        // The first registered field asks the worker to start the engine (#317 SP-10) while the others are still
        // sent: a run is likely soon. A stopped or interrupted addition has then asked too.
        if(outcome.registered.length===1){warmedAt=Date.now();warmEngine();}
        showImported(saved,key);
      };
      const sendings:Array<()=>Sending>=[];
      for(const field of batchFields){
        const present=grouping.channels.filter(channel=>field.files[channel.token]),paths=Object.values(field.files).map(file=>file.path);
        const modes=new Set(present.map(channel=>field.files[channel.token].inputMode||"native"));
        const refusal=paths.some(path=>oversized.has(path))||paths.reduce((sum,path)=>sum+(files.get(path)?.size??0),0)>FIELD_FILE_LIMIT?"field_upload_limit":present.length>4?"field_channel_limit":modes.size>1?"field_input_modes_mixed":null;
        sendings.push(()=>prepare(field.key,paths,refusal,entry=>adapter.upload(workspace(),field,present,files,entry)));}
      for(const key of batchOme){const file=omeFiles.get(key)!;sendings.push(()=>prepare(key,[key],null,entry=>adapter.uploadOme(workspace(),file,entry)));}
      for(let from=0;from<sendings.length&&!halted;from+=ROWS_AT_ONCE){
        if(stopped||closed){halted=true;break;}
        const next=sendings.slice(from,from+ROWS_AT_ONCE).map(make=>make());
        await adapter.registerImports(workspace(),next.map(({entry,row})=>({id:entry,intake:row})));
        let tried=0;
        try{for(const item of next){if(stopped||closed){halted=true;break;}tried++;await send(item);}}
        // The rows of the fields that were not sent after all go; without an answer they stay, and name what is missing.
        catch(error){await adapter.saveImports(workspace(),next.slice(tried).map(item=>item.entry)).catch(()=>undefined);throw error;}
        await adapter.saveImports(workspace(),next.slice(tried).map(item=>item.entry));
      }
    }catch(error){
      // What was registered stays; rows not answered stay "pending" and are named after a restart (#284 W1). The
      // list before adding still holds the files (`intake` forgets them here), and adding them again resolves the
      // pending row.
      dropUnsent();
      try{await refresh(workspace());proposeDefinition();await applyTargets();}catch{/* the interruption is what is reported */}
      warmAgain();publish({intake:outcome});throw new IntakeInterrupted(outcome,error);
    }
    if(halted&&!closed){
      // 実行を中止: the fields not sent yet stay in the list of chosen files, never in this session's memory.
      dropUnsent();
      await refresh(workspace());proposeDefinition();await applyTargets();await refresh(workspace());
      warmAgain();outcome.stopped=true;publish({intake:outcome});throw new IntakeInterrupted(outcome,new Error(ADD_STOPPED));
    }
    warmAgain();
    await refresh(workspace());proposeDefinition();await applyTargets();await refresh(workspace());
    // Refused, held and copied files have left the record: the grouping notes describe what remains.
    publish({intake:outcome,importIssues:groupFiles(added,mode).issues.filter(issue=>issue.kind!=="duplicate_content"&&issue.kind!=="duplicate_channel").map(shownIssue)});
    return outcome;
  }
  async function reloadSaved(){await refresh(workspace(),true);if(await placeAfterRestart())await refresh(workspace());await recoverRun();}
  async function travel(field:string,target:ReviewTarget,direction:"undo"|"redo"){return exclusive(direction==="undo"?"前の版に戻しています":"次の版を採用しています",async()=>{await checkCurrent();const stack=history(field,target),destination=stack[direction].at(-1);if(!destination)return;const previous=bound(field,target),result=await adapter.selectRevision(workspace(),destination.result.revision,field);stack[direction].pop();stack[direction==="undo"?"redo":"undo"].push(previous);adopted(field,target,result,destination.recipe);await refresh(workspace());});}
  const runtime={
    adapter,subscribe(listener:()=>void){listeners.add(listener);return()=>{listeners.delete(listener);};},getSnapshot:()=>state,
    async load(id?:string){closed=false;opened=id;
      // Another opening may start, or the screen may close, while this one reads: only the last one goes on and reports. One
      // left behind has no workspace to work on, and would say that the opening was over: what waits for it would start.
      const own=++loads,left=()=>closed||own!==loads;
      if(id===NEW_WORKSPACE){runtime.newWorkspace();return;}
      // Another workspace: the answers held for the previous one are neither applied nor continued here.
      if(id!==state.data?.workspaceId){answers.clear();lastApplicable=null;requestedChoice=undefined;savingMeasure=null;}
      publish({busy:true,loading:true,error:"",operation:"画像と保存結果を読み込み中",...(id!==state.data?.workspaceId?{assignmentSuggestions:[]}:{})});
      let beside=false;
      if(savingMeasure)await measureSaved();
      const steps:Array<()=>Promise<unknown>>=[
        // What is shown first loads first: a two-group design opens side by side on the first run's field
        // of each group (V-01), both together; any other design on its first field. The others follow.
        async()=>{const design=await openingDesign(id),pair=openingPair(design),opening=pair.length>1?pair:undefined;if(!left())await refresh(id,true,opening?undefined:1,opening,design);},
        async()=>{if(!state.data?.workspaceId)return;const messages=await readMessages(state.data.workspaceId);if(!left())publish({messages});},
        async()=>{if(registered.size<=(state.data?.fields.length??0))return;publish({operation:"残りの視野を読み込み中"});await painted();if(!left())await refresh(workspace());},
        async()=>{definitionOpen=!specification.spec&&definitionUntouched();proposeDefinition();if(await placeAfterRestart()&&!left())await refresh(workspace());},
        async()=>{beside=await recoverRun(left,dependencies.followBeside);}];
      try{for(const step of steps){if(left())return;await step();}}
      catch(error){if(left())return;publish({error:message(error)});throw error;}
      finally{if(!left()){publish({busy:false,loading:false,operation:""});saveDeferredRequest();if(beside)void inBackground(recoverRun).catch(()=>undefined);}}
    },
    /** Reads the saved state again; if the first reading failed, that one. */
    reload(){return state.data?exclusive("保存結果を再読み込み中",reloadSaved):runtime.load(opened);},
    /** The local service answers again (#284 W9): re-read the rows and fields. A row whose upload reached the API shows as
     * registered (the API joins it by the row's ID), a row still "pending" keeps its names, and recorded targets are placed.
     * Nothing is sent again here; sending a row again uses the same row ID, so the API returns the same field. */
    reconnected(){
      if(state.busy)return Promise.resolve();
      // The first load never finished: open what the page was opening. A new workspace the researcher started has
      // nothing saved to re-read, and is never replaced by the workspace that was open before it.
      if(!state.data)return runtime.load(opened);
      if(!state.data.workspaceId){if(state.error)publish({error:""});return Promise.resolve();}
      return exclusive("保存結果を再読み込み中",reloadSaved);
    },
    /** The researcher comes back to this window, which another one may have changed since: its images, stains and settings are
     * read again then. Says whether they were. It never interrupts: with an operation running, the next look finds the change. */
    async lookAgain():Promise<boolean>{
      if(dependencies.rereads){
        if(!state.data?.workspaceId||state.loading||refreshing||keeping||(state.busy&&!runtime.detecting))return false;
        try{if(!await movedOn()||refreshing||(state.busy&&!runtime.detecting))return false;await readAgain();return true;}catch{return false;/* No answer: the next action says so. */}
      }
      const id=state.data?.workspaceId,free=()=>!state.busy&&!savingMeasure&&!closed&&state.data?.workspaceId===id;
      if(!id||!free())return false;
      const version=state.assignments.version,saved=specification.version;
      const [same,assignments,recorded]=await Promise.all([adapter.isSelectionCurrent(id),adapter.getChannelAssignments(id),readSpecification(id)]);
      // What this tab saved meanwhile is no change of another one.
      if(!free()||state.assignments.version!==version||specification.version!==saved||same&&assignments.version===version&&recorded.version===saved)return false;
      await exclusive("保存結果を再読み込み中",reloadSaved);return true;
    },
    /** Hide the last message (used for demo notices, which need no reload). */
    dismissError(){if(state.error)publish({error:""});},
    newWorkspace(){if(state.busy)throw new Error("現在の処理が終わるまでお待ちください。");++epoch;beforeProposal=null;beforeFigure=null;runRequests.clear();added.length=0;omeFiles.clear();files.clear();uploadKeys.clear();sentPaths.clear();uploaded.clear();names.clear();hashes.clear();copies.clear();histories.clear();candidateStore.clear();currentTargets.clear();registered.clear();displayed=new Set();cards=new Set();seen=[];unread.clear();specification={version:0,spec:null};publish({assignments:{version:0,assignments:[]},activeTarget:"nuclei",settings:defaultRuntimeSettings(),processing:null,proposal:null,error:"",importIssues:[],intakeRows:[],intake:null,messages:[],progress:{},stages:{},assignmentSuggestions:[]});answers.clear();resultCache.clear();lastApplicable=null;requestedChoice=undefined;savingMeasure=null;replaceData(emptyData());},
    dispose(){closed=true;++epoch;if(state.data)releasePreview(state.data);},
    nclDetector(field:string){
      try {const recipe=runtimeNucleolarRecipe(nuclearChannel(field),state.settings,currentTargets.get(field)??{},state.processing);return recipe.detector?.engine==="cytellect-ncl-objects"?recipe.detector:undefined;}catch{return undefined;}
    },
    cellposeSettings(field:string,target:"cell"|"nucleoli"):AnyCellposeProcessingDetector {
      const defining=target==="cell"?state.settings.cellDefinition?.channel:state.settings.nucleolarDefinition.marker;
      const saved=target==="cell"?state.processing?.cells:state.processing?.nucleoli;
      if(saved&&saved.channel===defining&&isCellposeDetector(saved.detector))return saved.detector;
      return target==="cell"?cellposeDetector():nclCellposeDetector();
    },
    selectNclModel(field:string,model:NclParentCellposeProcessingDetector["model"]){
      if(state.busy||state.settings.nucleolarDefinition.source!=="ncl")return;
      const defining=state.settings.nucleolarDefinition.marker;
      if(!defining)return;
      const previous=state.processing?.nucleoli;
      const base=previous?.channel===defining?previous.detector:nclCellposeDetector();
      if(base?.engine!=="cellpose-sam-ncl-parent"||base.protocol_version!=="4.3.0")return;
      const detector=selectNclModel(base,model);
      publish({processing:{...(state.processing??{version:"1.0.0",nuclei:null,nucleoli:null,signal:null}),nucleoli:{channel:defining,detector}}});
    },
    setCellposeParameter(field:string,target:"cell"|"nucleoli",key:"diameter_px"|"flow_threshold"|"cellprob_threshold"|"minimum_area_px"|"normalization_percentile_low"|"normalization_percentile_high"|"smoothing_sigma_px"|"background_radius_px"|"parent_background_percentile"|"nuclear_diameter_fraction"|"minimum_contrast_snr",value:number|null){
      if(state.busy)return;
      const defining=target==="cell"?state.settings.cellDefinition?.channel:state.settings.nucleolarDefinition.marker;
      if(!defining)return;
      const previous=target==="cell"?state.processing?.cells:state.processing?.nucleoli;
      const base=previous&&previous.channel===defining&&isCellposeDetector(previous.detector)?previous.detector:target==="cell"?cellposeDetector():nclCellposeDetector();
      if(key==="smoothing_sigma_px"&&base.engine==="cellpose-sam")return;
      if(key==="background_radius_px"&&base.engine!=="cellpose-sam-ncl")return;
      if((key==="parent_background_percentile"||key==="nuclear_diameter_fraction"||key==="minimum_contrast_snr")&&base.engine!=="cellpose-sam-ncl-parent")return;
      const detector={...base,[key]:value};
      publish({processing:{...(state.processing??{version:"1.0.0",nuclei:null,nucleoli:null,signal:null}),[target==="cell"?"cells":"nucleoli"]:{channel:defining,detector}}});
    },
    setNclParameter(field:string,key:keyof ReturnType<typeof nclObjectDetector>,value:number|null){
      if(state.busy||state.settings.nucleolarDefinition.source!=="ncl"||!state.settings.nucleolarDefinition.marker)return;
      const recipe=runtimeNucleolarRecipe(nuclearChannel(field),state.settings,currentTargets.get(field)??{},state.processing);
      if(recipe.detector?.engine!=="cytellect-ncl-objects")return;
      const detector={...recipe.detector,[key]:value};
      const settings={...state.settings,...(key==="smoothing_sigma_px"?{nucleolarSigma:value}:{}),...(key==="minimum_area_px"?{nucleolarMinimumArea:value}:{}),...(key==="maximum_area_px"?{nucleolarMaximumArea:value}:{})};
      publish({settings,processing:{...(state.processing??{version:"1.0.0",nuclei:null,nucleoli:null,signal:null}),nucleoli:{channel:recipe.defining_channel_id,detector}}});
    },
    selectNucleolarSource(source:NucleolarDefinition["source"],marker:string,algorithm:NucleolarDefinition["algorithm"]=source==="ncl"?"cellpose":null){
      if(state.busy)return;
      definitionOpen=false;
      const settings={...state.settings,nucleolarDefinition:{...state.settings.nucleolarDefinition,source,marker,algorithm},nucleolarSigma:null,nucleolarRim:null,nucleolarMinimumArea:null,nucleolarMaximumArea:null};
      const processing=source==="ncl"&&algorithm==="cellpose"&&marker
        ?{...(state.processing??{version:"1.0.0" as const,nuclei:null,nucleoli:null,signal:null}),nucleoli:{channel:marker,detector:nclCellposeDetector()}}
        :state.processing?{...state.processing,nucleoli:null}:null;
      publish({settings,processing});
    },
    setSettings(value:RuntimeSettings|((previous:RuntimeSettings)=>RuntimeSettings)){
      if(state.busy)return;
      const settings=normalizedRuntimeSettings(typeof value==="function"?value(state.settings):value),definition=settings.nucleolarDefinition;
      if(fingerprint(definition)!==fingerprint(state.settings.nucleolarDefinition))definitionOpen=false;
      let processing=state.processing;
      if(definition.source==="ncl"&&definition.algorithm==="cellpose"){
        const previous=processing?.nucleoli;
        processing={...(processing??{version:"1.0.0",nuclei:null,nucleoli:null,signal:null}),nucleoli:definition.marker
          ?{channel:definition.marker,detector:previous&&isCellposeDetector(previous.detector)?previous.detector:nclCellposeDetector()}:null};
      }
      publish({settings,processing});
    },
    setNucleolarSigma(value:number|null){
      if(state.busy)return;
      const settings={...state.settings,nucleolarSigma:value},definition=settings.nucleolarDefinition;
      let processing=state.processing;
      if(definition.source==="marker" && definition.marker){
        const previous=processing?.nucleoli?.channel===definition.marker?processing.nucleoli.detector:null;
        const detector=previous?.engine==="cytellect-nucleolar-v2" && previous.source==="marker"?previous:nucleolarDetectorV2(definition);
        processing={...(processing??{version:"1.0.0",nuclei:null,nucleoli:null,signal:null}),nucleoli:{channel:definition.marker,
          detector:{...detector,source:"marker",protocol_version:detector.protocol_version==="2.2.0"?"2.2.0":"2.1.0",smoothing_sigma_px:value??.7}}};
      }
      publish({settings,processing});
    },
    saveSettings(target:ReviewTarget=specification.spec?.target || "nuclei"){return exclusive("解析条件を保存中",async()=>{await checkCurrent();await persistSpecification(target);});},
    specification:()=>specification,
    /** The workspace that images are added to, made when there is none yet. It waits for what is under way and refuses nothing. */
    async workspaceForImages(title?:string){
      while(state.loading||(state.busy&&!state.data?.workspaceId))await soon();
      return state.data?.workspaceId||runtime.ensureWorkspace(title);
    },
    /** Shows the images that an import has registered, beside a detection that runs. While another operation is under way it
     * waits: that one must not lose its place. */
    takeFields(){
      fieldsWanted=true;
      return taking??=(async()=>{
        while(fieldsWanted&&!closed&&state.data?.workspaceId){
          if(refreshing||state.loading||(state.busy&&!runtime.detecting)){await soon();continue;}
          fieldsWanted=false;await refresh(workspace());proposeDefinition();
        }
      })().finally(()=>{taking=null;});
    },
    ensureWorkspace(title?:string){return exclusive("ワークスペースを準備中",async()=>{if(state.data?.workspaceId)return state.data.workspaceId;const created=await adapter.create(title??dependencies.title);replaceData({...emptyData(),workspaceId:created.id,title:created.title});return created.id;});},
    saveResultDraft(draft:{statistics?:unknown;figure?:unknown;additional_analyses?:unknown[];figure_proposals?:unknown[]}){return exclusive("統計・図の条件を保存中",async()=>{await checkCurrent();const spec={...currentSpecification(specification.spec?.target??state.activeTarget),...draft};specification=await writeSpecification(workspace(),{version:specification.version,spec});specificationDirty=false;publish({});return specification.spec;});},
    saveBackgrounds(backgrounds:Record<string,Record<string,{polygon:Point[];confirmed:true}>>,confirmed_channel_ids:string[]){return exclusive("背景領域を保存中",async()=>{await checkCurrent();publish({settings:{...state.settings,background:"confirmed_roi"}});specificationDirty=true;specification={...specification,spec:{...(specification.spec??{channel_assignment_version:state.assignments.version,target:state.activeTarget,settings:state.settings,processing:state.processing,measurement:null}),backgrounds,confirmed_channel_ids}};await persistSpecification(state.activeTarget);publish({});});},
    saveSelection(selection:unknown){return exclusive("対象選択を保存中",async()=>{await checkCurrent();await persistSpecification(specification.spec?.target??state.activeTarget);specification=await writeSpecification(workspace(),{version:specification.version,spec:{...specification.spec!,selection}});publish({});});},
    resultRecipe(field:string,target:ReviewTarget){return currentTargets.get(field)?.[target]?.recipe;},
    /** The recipe of what the image shows: the candidate's while there is one, else the adopted result's. */
    shownRecipe(field:string,target:ReviewTarget){return (candidate(field,target)??currentTargets.get(field)?.[target])?.recipe;},canUndo(field:string,target:ReviewTarget){return history(field,target).undo.length>0;},canRedo(field:string,target:ReviewTarget){return history(field,target).redo.length>0;},stop(){stopped=true;++stops;if(activeRunId)void adapter.cancelWorkspaceRun(workspace(),activeRunId).catch(error=>publish({error:message(error)}));},
    /** Registers the images item by item (#284). A refused image, a name conflict or a copy never stops the others,
     * and the images go to `target` (a run and group) once they are fields, whatever the caller does next. */
    importFiles(list:FileList|File[],mode:"automatic"|"single"="automatic",target?:IntakeTarget|null){return exclusive("画像を登録中",()=>intake(Array.from(list),mode,target??null));},
    /** Sends the images again for one saved row (the same row and upload key): the row is resolved, not duplicated. */
    replaceImport(entry:string,list:FileList|File[]){return exclusive("画像を差し替え中",async()=>{
      const row=adapter.selection()?.entries.find(value=>value.id===entry&&!value.field_id);if(!row)throw new Error("差し替えには、保存状態の再読み込みが必要です。");
      return intake(Array.from(list),"automatic",row.intake?.target??null,{entry});
    });},
    /** Registers a copy the researcher recorded as a separate acquisition (from the list before adding, #284 W5). */
    importSeparately(list:File[],target?:IntakeTarget|null){return exclusive("別の撮影として追加中",()=>intake(list,"automatic",target??null,{separate:true}));},
    /** True when 実行を中止 was pressed during the last addition or run: a 追加 of several additions ends there. */
    stopRequested(){return stopped;},
    /** Shows the result of one 追加 as a whole, when it took several calls of registration (the list before adding). */
    reportIntake(outcome:IntakeOutcome){publish({intake:outcome});},
    /** Records files the judgement before adding found unreadable, as rows with their reason (stage inspect, W5). */
    async recordRefused(refused:Array<{names:string[];code:string;target:IntakeTarget|null}>):Promise<void>{if(refused.length)await exclusive("取り込みの記録を保存中",async()=>{
      if(!state.data?.workspaceId){const created=await adapter.create(dependencies.title);replaceData({...emptyData(),workspaceId:created.id,title:created.title});}else await checkCurrent();
      await adapter.recordRefusals(workspace(),refused.map(item=>({names:item.names.map(recordedName),state:"rejected",stage:"inspect",code:item.code,...(item.target?{target:item.target}:{})})));
      await refresh(workspace());
    });},
    /** What the list before adding compares against: the hashes of registered inputs and each field's size. */
    registeredFacts(){const known=new Map<string,string>(),fields:Array<{name:string;shape:readonly number[]}>=[];
      for(const field of registered.values()){const name=names.get(field.id)||field.display_name||field.id;fields.push({name,shape:field.image_info.shape});for(const input of Object.values(field.image_info.inputs??{}))known.set(input.sha256,name);}
      return {known,fields};},
    /** "記録から削除": removes the row of an image that never became a field. Registered fields are not touched. */
    cancelImport(entry:string){return exclusive("取り込みの行を削除中",async()=>{await checkCurrent();await adapter.removeImport(workspace(),entry);forgetEntry(entry);await refresh(workspace());});},
    /** Records that a copy (same pixels as another image) is a separate acquisition, and registers it. */
    addSeparately(id:string){return exclusive("別の撮影として追加中",async()=>{const copy=copies.get(id);if(!copy)throw new Error("別の撮影としての追加には、画像の再選択が必要です。");copies.delete(id);
      const outcome=await intake([copy.file],"automatic",null,{separate:true});publish({intake:{...outcome,duplicates:[...(state.intake?.duplicates??[]).filter(value=>value.id!==id),...outcome.duplicates]}});return outcome;});},
    /** The saved experiment design (groups, runs, samples), or null. */
    experiment(){return specification.spec?.experiment??null;},
    /** Hash of the saved stratified design, as the API names it (cohort requests carry it). */
    experimentSha256(){return specification.experiment_sha256??null;},
    /** Saves the experiment design; it never runs, adopts or changes measurements. */
    saveExperiment(experiment:ExperimentDesign){return exclusive("実験デザインを保存中",async()=>{await checkCurrent();const spec={...currentSpecification(specification.spec?.target??state.activeTarget),experiment};specification=await writeSpecification(workspace(),{version:specification.version,spec});specificationDirty=false;publish({});});},
    /** Saves the experiment of the flow screen as soon as nothing stands against it; see `keepLatest`. */
    keepExperiment(experiment:unknown):Promise<void>{
      experimentToKeep=experiment as typeof experimentToKeep;
      return keeping??=keepLatest().catch(error=>{publish({error:message(error)});}).finally(()=>{keeping=null;});
    },
    /** The measure on screen is being saved: what calculates by itself with the saved settings waits for it. */
    get saving(){return savingMeasure!==null;},
    /** The measure the image screen shows (#317 B6): the one asked for last, saved with the analysis settings. */
    requestedMetric():RequestedMetric|null{return requestedChoice!==undefined?requestedChoice:specification.spec?.requested_metric??null;},
    /** Records the measure the researcher chose as the one the image shows (#317 B6, GD-05). It is display state, apart
     * from the primary-measure declaration, and keeps every candidate adoptable. Saved now when nothing else runs,
     * otherwise as soon as the running operation ends. */
    requestMetric(request:RequestedMetric|null){
      // On a screen that another workspace is about to replace there is nothing to save it with.
      if(state.loading&&opened!==undefined&&state.data?.workspaceId&&opened!==state.data.workspaceId)return Promise.resolve();
      if(sameRequest(request,runtime.requestedMetric()))return Promise.resolve();
      requestedChoice=request;publish({});
      if(state.busy){requestDeferred=true;return Promise.resolve();}
      return saveMeasure();
    },
    /** Declares the primary measure (#257 RP-04), or removes the declaration with null; the server records the time. */
    savePrimaryOutcome(primary:PrimaryOutcome|null){return exclusive("主要指標を保存中",async()=>{await checkCurrent();const spec:Record<string,unknown>={...currentSpecification(specification.spec?.target??state.activeTarget)};if(primary)spec.primary_outcome=primary;else delete spec.primary_outcome;specification=await writeSpecification(workspace(),{version:specification.version,spec:spec as typeof specification.spec});specificationDirty=false;publish({});});},
    saveAssignments(assignments:ChannelAssignment[],fieldId?:string){interruptDetection();return exclusive("染色設定を保存中",()=>storeAssignments(assignments,fieldId));},
    saveFieldLink(fieldId:string,kind:"analysis"|"reference",referenceFor:string|null=null){return exclusive("画像の対応を保存中",async()=>{await checkCurrent();const links=await adapter.getFieldLinks(workspace());await adapter.saveFieldLink(workspace(),fieldId,{version:links.version,selection_version:adapter.selection()?.version??0,kind,reference_for_field_id:referenceFor});await refresh(workspace());});},
    currentResult(field:string,target:ReviewTarget){
      const saved=currentTargets.get(field)?.[target];
      if(!saved)return undefined;
      if(target!=="nucleoli"&&target!=="nucleoplasm"&&target!=="cell")return saved.result;
      // Every card of the list asks at every drawing: whether the result still answers the settings is decided once for them.
      const key=`${field}\u0000${target}`,of=[saved,currentTargets.get(field),fieldOf(field),state.settings,state.processing,state.assignments],known=answering.get(key);
      if(known?.of.every((value,position)=>value===of[position]))return known.result;
      const result=answersSettings(field,target,saved)?saved.result:undefined;answering.set(key,{of,result});return result;
    },
    candidates:candidate, candidateResult(field:string,target:ReviewTarget){return candidate(field,target)?.result;},
    shownCandidate(field:string,target:ReviewTarget){return shownCandidate(field,target)?.result;},
    preview(field:string,target:ReviewTarget){return exclusive("候補をプレビュー中",()=>runInternal(target,field,true));},
    /** Whether a field's nuclear stain is settled enough to detect its nuclei (one channel has the nuclear role). */
    /** The detection after registration is running: the researcher's actions stay available and wait for it. */
    get detecting(){return state.busy&&background!==null&&!asking;},
    /** The field has an adopted analysis, or candidates of another region, which nothing measures again by itself. Nuclei
     * candidates are not counted: they are detected again when their stain changes. */
    hasAnalysis(field:string){return Object.keys(currentTargets.get(field)??{}).length>0||OTHER_REGIONS.some(target=>!!candidate(field,target));},
    /** The nuclei of fields without a result may be detected by themselves (detectNuclei). */
    detectsNuclei(){return nucleiOnly();},
    canDetectNuclei(field:string){try{nuclearChannel(field);return true;}catch{return false;}},
    /** Nuclear detection of newly registered fields (requirements IN-05, owner decision 2026-12-21): candidates on the
     * fields whose nuclear stain is settled, so outlines and each nucleus's values show as soon as a field is detected.
     * Nothing is adopted here; adopting stays the researcher's action (U05, L02). Returns the fields it ran on. */
    detectNuclei(ids:readonly string[]){
      if(!nucleiOnly())return Promise.resolve([] as string[]);
      const ready=ids.filter(id=>{const field=state.data?.fields.find(value=>value.id===id);return !!field&&!field.exclusionReason&&field.kind!=="reference"&&!currentTargets.get(id)?.nuclei&&!candidate(id,"nuclei")&&!!confirmedNuclear(id);});
      if(!ready.length)return Promise.resolve([] as string[]);
      return inBackground(()=>runInternal("nuclei",ready,true)).then(()=>ready);
    },
    acceptCandidates(field:string,target:ReviewTarget){return exclusive("候補を採用中",async()=>{await checkCurrent();if(!await acceptPrepared(field,target))throw new Error("現在の条件に一致する候補がありません。");await refresh(workspace());});},
    /** Measures and adopts the fields (one, a list, or every included field), as 「測定」 and 「必要な測定値を計算」 do. */
    run(target:ReviewTarget,fieldId?:FieldChoice){return exclusive(`${labels[target]}を解析中`,()=>runInternal(target,fieldId));},
    /** The candidates of `target` that one action adopts together, or null when there are none (#326 D4). */
    adoption:adoptionOf,
    /** 「N 視野の候補を採用」 (#326 D4): adopts the run's candidates, only from the researcher's action (U05, L02). */
    acceptRun(target:ReviewTarget){return exclusive("候補を採用中",async()=>{await checkCurrent();const value=adoptionOf(target);
      if(dependencies.rereads&&value?.state!=="ready"){
        // A run is adopted as a whole, and no longer once images came or left meanwhile, or when one of its images failed. What it found
        // for the others is right all the same: it is adopted image by image, and not calculated again.
        if(!value||value.state==="running"||value.state==="background")return;
        const found=value.fields.map(id=>({id,...candidate(id,target)!}));
        await adapter.selectRevisions(workspace(),found.map(({id,result})=>({field:id,revision:result.revision})));
        for(const {id,result,recipe} of found){adopted(id,target,result,recipe);candidateStore.delete(id);}
        await refresh(workspace());return;}
      if(value?.state!=="ready")throw new Error("採用できる候補がありません。");
      // Accepting a server run reads the workspace again itself: a second read would only hold the comparison (#347).
      let unread=false;for(const id of value.fields){const prepared=candidate(id,target);if(!prepared)continue;if(!await acceptPrepared(id,target))throw new Error("現在の条件に一致する候補がありません。");unread=!prepared.runId;}
      if(unread)await refresh(workspace());});},
    /** 「もう一度実行」 (#326 D4): new candidates on the run's fields that are still included, for a run that cannot be adopted. */
    rerun(target:ReviewTarget){return exclusive(`${labels[target]}を解析中`,async()=>{const value=adoptionOf(target);if(!value)throw new Error("採用できる候補がありません。");await runInternal(target,[...value.fields,...value.blocking],true);});},
    editMask(field:string,target:ReviewTarget,expectedRevision:string,operation:MaskOperation,polygon:Point[],region?:number,merged:number[]=[]){return exclusive("領域を保存・再測定中",async()=>{if(target==="nucleoplasm")throw new Error("核質は核と核小体から計算するため、直接編集できません。");await checkCurrent();const source=bound(field,target,expectedRevision),result=await adapter.editMask(workspace(),source.result,source.recipe,operation,polygon,region,merged);history(field,target).undo.push(source);history(field,target).redo=[];adopted(field,target,result,source.recipe);await refresh(workspace());});},
    correct(field:string,target:ReviewTarget,expectedRevision:string,kind:"delete"|"exclude",region:number){return exclusive("領域を更新中",async()=>{if(target==="nucleoplasm"&&kind==="delete")throw new Error("核質のマスクは直接変更できません。");await checkCurrent();const source=bound(field,target,expectedRevision),result=await adapter.correct(workspace(),source.result,kind,region,source.recipe);history(field,target).undo.push(source);history(field,target).redo=[];adopted(field,target,result,source.recipe);await refresh(workspace());});},
    /** Saves corrections of an image that the screen shows already (outline-queue.ts). `plan` is asked for what to save when its turn comes, with the
     * outlines that the image has then; null: they are others than those that were corrected. What came of it is told and is no error of the workspace. */
    saveOutlines(field:string,plan:(now:SavedResult)=>EditPlan|null,sent:()=>void){return exclusive<EditOutcome>("輪郭の修正を保存中",async()=>{
      try{
        await checkCurrent();
        const now=currentTargets.get(field)?.nuclei,own=now&&plan(now.result);
        if(!own)return {moved:true};
        if(!own.steps.length&&!own.over.length)return {saved:now.result};
        own.over.forEach(id=>ownRevisions.add(id));ownRevisions.add(own.revision);
        const {used,result}=await adapter.saveOutlines(workspace(),field,now.recipe,own,sent,revision=>resultOf(revision,field,now.recipe));
        if(used){adopted(field,"nuclei",result,now.recipe);publish({});}
        await refresh(workspace());return used?{saved:result}:{saved:result,unused:true};
      }catch(error){
        // Without an answer, or beside a change made elsewhere at the same time, it is tried again on what is there then.
        if(connectionLost(error)||error instanceof ApiError&&[401,403,408,429].includes(error.status))return {lost:true};
        return {refused:message(error),again:error instanceof ApiError&&(error.status>=500||error.status===409)};
      }});},
    /** The page may be closed in this moment: the same request, beside everything else and without waiting for what becomes of it. */
    sendOutlines(field:string,plan:EditPlan):Promise<boolean>{
      const now=currentTargets.get(field)?.nuclei;if(!now)return Promise.resolve(false);
      plan.over.forEach(id=>ownRevisions.add(id));ownRevisions.add(plan.revision);
      return adapter.sendOutlines(field,now.recipe,plan).then(()=>true,()=>false);},
    undo(field:string,target:ReviewTarget){return travel(field,target,"undo");},redo(field:string,target:ReviewTarget){return travel(field,target,"redo");},
    excludeField(field:string,reason:string|null){return exclusive("解析対象を更新中",async()=>{await checkCurrent();const entry=adapter.selection()?.entries.find(value=>value.field_id===field);if(!entry)throw new Error("保存した視野の登録状態を確認できません。");await adapter.excludeField(workspace(),entry.id,reason);await refresh(workspace());});},
    /** Several fields in one step: what is calculated from them never sees a part of it. */
    excludeFields(fields:readonly string[],reason:string|null){return exclusive("解析対象を更新中",async()=>{await checkCurrent();const own=new Set(fields),ids=new Set(adapter.selection()?.entries.flatMap(entry=>entry.field_id&&own.has(entry.field_id)?[entry.id]:[]));
      if(ids.size!==own.size)throw new Error("保存した視野の登録状態を確認できません。");await adapter.excludeFields(workspace(),ids,reason);await refresh(workspace());});},
    applyProposal,canUndoProposal:()=>beforeProposal!==null||beforeFigure!==null,
    undoProposal(){return exclusive("AI適用前の条件に戻しています",async()=>{await checkCurrent();
      // An answer that changed the figure alone takes back that alone: what was saved since stays.
      if(beforeFigure){const earlier=beforeFigure,now=currentSpecification(specification.spec?.target??state.activeTarget);
        specification=await writeSpecification(workspace(),{version:specification.version,spec:{...now,figure_presentation:earlier.presentation,figure:withComposition(now.figure,earlier)}});
        specificationDirty=false;beforeFigure=null;publish({});return;}
      if(!beforeProposal)return;const previous=beforeProposal;publish({settings:previous.settings,processing:previous.processing,activeTarget:previous.specification.spec?.target??"nuclei"});specificationDirty=true;specification={...specification,spec:previous.specification.spec};requestedChoice=undefined;await persistSpecification(state.activeTarget);beforeProposal=null;candidateStore.clear();publish({});});},
    /** Sends a message to the AI and shows the answer (#284 W2). It changes no setting and runs nothing: the answer
     * is applied, or applied and tried, only by `applyAnswer`, from the researcher's own action (decision 4). */
    requestProposal(goal:string,selectedFieldId?:string,retryFailed=false,messageId?:string){return ask(async()=>{
      if(!state.data?.fields.length&&!goal.trim())throw new Error("AI への送信には、画像または指示が必要です。");
      if(!state.data?.workspaceId){const created=await adapter.create(dependencies.title);replaceData({...emptyData(),workspaceId:created.id,title:created.title});}
      if(state.data?.fields.length)warmEngine();
      if(detectionStart)await detectionStart;
      await checkCurrent();await persistSpecification(state.activeTarget);
      const field=selectedFieldId||state.data?.fields.find(value=>!value.exclusionReason)?.id;let currentProcessing:ProposalProcessing|null=null;
      if(field){try{currentProcessing=runtimeProposalProcessing(nuclearChannel(field),state.settings,currentTargets.get(field)??{},state.processing);}catch{const cell=state.settings.cellDefinition?.channel;const channel=definitions(field).find(ch=>ch.token===cell);currentProcessing=channel&&state.settings.cellDefinition?.source==="cellpose"?savedProcessing(undefined,undefined,undefined,runtimeRecipe("cell",channel,state.settings,currentTargets.get(field)??{},state.processing)):null;}}
      // A proposal made for another channel configuration is not continued: its channels do not exist in this field.
      const here=new Set(definitions(field).map(value=>value.token));
      const continued=lastApplicable&&lastApplicable.proposal.draft.channels.every(value=>here.has(value.token))?lastApplicable:null;
      let response:Awaited<ReturnType<typeof adapter.draft>>;
      try{response=await adapter.draft(workspace(),goal,retryFailed,{current_processing:currentProcessing,previous_goal:continued?.goal??"",previous_proposal:continued?.proposal.draft??null,...(selectedFieldId?{field_id:selectedFieldId}:{})},messageId);}
      catch(error){publish({messages:await readMessages(workspace())});throw error;}
      // An answer to a question continues no settings: the conversation continues from the last proposal (#284 W7).
      if(response.proposal){answers.set(response.message.id,response.proposal);if(response.message.applicable!==false&&response.proposal.draft.intent!=="answer")lastApplicable={goal,proposal:response.proposal};}
      // Assignment suggestions are shown in the experiment table; they replace the previous answer's only when made.
      const suggested=response.proposal?suggestionsOf(response.proposal,response.fields??[]):[];
      publish({messages:withMessage(response.message),...(suggested.length?{assignmentSuggestions:suggested}:{})});
      return response;
    });},
    /** A field's run state, without a 候補を確認 whose candidates were since discarded or adopted (#284 W8). */
    progressOf(field:string,target:ReviewTarget){const value=state.progress[field];return value==="候補を確認"&&!candidate(field,target)&&!replacing(field,target)?undefined:value;},
    /** What a field of the followed run is doing (「核小体を検出中」), in the words of the header (#317 A3). */
    stageOf(field:string):string|undefined{return state.stages[field];},
    /** The fields on screen: a run reads their results first (#317 A2), and their images and regions are read now. */
    showFields(ids:readonly string[]){for(const id of ids)if(!displayed.has(id))unread.delete(`${id}\u0000screen`);displayed=new Set(ids);keepSeen(ids);readShown();},
    /** Reads again what the fields and cards on screen lack because it did not come: the session was over meanwhile. */
    readMissed(){unread.clear();readShown();readCards();},
    /** The cards in view in a list of fields: their images are read now. */
    showCards(ids:readonly string[]){for(const id of ids)if(!cards.has(id))unread.delete(`${id}\u0000card`);cards=new Set(ids);keepSeen(ids.filter(id=>!displayed.has(id)));readCards();},
    /** Shows 準備中 on fields whose preview or measurement is about to be requested (#284 W8). */
    markPreparing(ids:string[]){if(!state.busy)publish({progress:progressOf(ids,"準備中")});},
    /** Removes 準備中 that no request followed (a preview that did not start, or one that ran without a server run). */
    clearPreparing(ids:string[]){if(!ids.some(id=>state.progress[id]==="準備中"))return;const progress={...state.progress};for(const id of ids)if(progress[id]==="準備中")delete progress[id];publish({progress});},
    /** True when the applicable answer proposes an analysis that can be tried on an image. An answer that declares its
     * kind of request (#284 W7) offers 「設定を適用」 or 「適用して実行」 instead. */
    canTry(messageId:string,selectedFieldId?:string){return this.canApply(messageId,selectedFieldId)&&intentOf(messageId)===null&&!!state.data?.fields.length&&answers.get(messageId)?.draft.recipe!=="none";},
    /** True when this session holds the applicable answer of the message and it proposes settings (not a question's answer). */
    /** An answer that names one nuclear stain is applied with it; only one that names several waits for the choice. */
    canApply(messageId:string,selectedFieldId?:string){return applicableAnswer(messageId)&&pendingConfirmation(messageId,selectedFieldId).length<2;},
    /** The nuclear channels the answer proposes that the researcher has not set yet; applying and running wait for them. */
    confirmationOf(messageId:string,selectedFieldId?:string):ChannelConfirmation[]{const message=state.messages.find(value=>value.id===messageId);
      return message?.applicable===false||message?.effect!=="none"||intentOf(messageId)==="answer"?[]:pendingConfirmation(messageId,selectedFieldId);},
    /** 「核染色に … を指定」, for an answer that names several stains: records the chosen one as the nuclear stain of the
     * field's channel configuration (the researcher's own choice, as in 染色対応). It applies no settings and runs nothing. */
    confirmNuclear(messageId:string,channel:string,selectedFieldId?:string){return exclusive("染色設定を保存中",async()=>{
      await checkCurrent();await recordNuclear(messageId,channel,selectedFieldId);publish({});
    });},
    /** What the answer of a message received in this session offers; null when it is not held (a reload, a failure). */
    answerOf(messageId:string):AnswerView|null{const proposal=answers.get(messageId);if(!proposal)return null;const draft=proposal.draft;
      const first=draft.intent==="answer"?undefined:draft.metrics[0],stain=first?.channel?draft.channels.find(value=>value.token===first.channel)?.stain??state.data?.channels.find(value=>value.id===first.channel)?.stain:null;
      return {intent:draft.intent??null,scope:draft.scope??null,choices:draft.choices??[],assignments:(draft.assignments??[]).length,applies:draft.intent!=="answer"&&(draft.recipe!=="none"||!!draft.processing),
        metric:first?measureLabel(first.metric,first.region,stain):null};},
    /** The fields a run request covers: the selected field, or every registered field that is not excluded. A row
     * without a field (an image that was not registered) is not a field and is never among them. */
    runTargets(messageId:string,selectedFieldId?:string):RunTargets|null{
      const proposal=answers.get(messageId);if(!proposal||proposal.draft.intent!=="run"||!state.data)return null;
      const scope=proposal.draft.scope==="selected"?"selected":"all",eligible=state.data.fields.filter(field=>!field.exclusionReason);
      const chosen=selectedFieldId?answerField(messageId,selectedFieldId):undefined;
      const fields=(scope==="selected"?eligible.filter(field=>field.id===chosen):eligible).map(field=>({id:field.id,label:field.label}));
      return {scope,fields,excluded:state.data.fields.length-eligible.length};
    },
    /** True when the message's applicable run request has an analysis and fields to run it on. */
    canRun(messageId:string,selectedFieldId?:string){return this.canApply(messageId,selectedFieldId)&&answers.get(messageId)?.draft.recipe!=="none"&&!!this.runTargets(messageId,selectedFieldId)?.fields.length;},
    /** Saves what the names of the images settle (genellect/cytellect#337): each configuration's nuclear stain, as
     * 染色対応 records it, then the experiment design with the runs and groups of the folders. It applies no AI settings
     * and runs nothing; the researcher changes either where it is shown. */
    applySetup(choice:AutomaticSetup){return exclusive("群と染色を保存中",async()=>{
      await checkCurrent();
      for(const item of choice.nuclear){const field=state.data?.fields.find(value=>value.id===item.fieldId);
        if(!field||!field.channels.some(value=>value.id===item.channel))throw new Error("登録した画像が見つかりません。");
        // Only this channel's role is settled: the others keep theirs, and one without a role is measured, as when the
        // nuclear stain is chosen in 染色対応.
        await storeAssignments(field.channels.map(value=>({channel_id:value.id,stain:value.stain,role:value.id===item.channel?"nuclear":value.role==="unused"?"unused":"measure"})),field.id);}
      // An answer's proposed nuclear channel that is now the nuclear stain of its field is confirmed (as 「核染色に … を指定」).
      for(const [id,proposal] of answers){const field=state.data?.fields.find(value=>value.id===answerField(id));
        const left=proposal.needs_confirmation.filter(token=>field?.channels.find(value=>value.id===token)?.role!=="nuclear");
        if(left.length===proposal.needs_confirmation.length)continue;
        const next={...proposal,needs_confirmation:left};answers.set(id,next);if(lastApplicable?.proposal===proposal)lastApplicable={...lastApplicable,proposal:next};}
      if(choice.design){const spec={...currentSpecification(specification.spec?.target??state.activeTarget),experiment:choice.design};
        specification=await writeSpecification(workspace(),{version:specification.version,spec});specificationDirty=false;}
      publish({});
    });},
    /** Another stain shows the nuclei: they are found in it. ``outlines``: those that fields had in it before are used again. */
    showNuclei(nuclear:AutomaticSetup["nuclear"],outlines:ReadonlyArray<{field:string;revision:string}>=[]){interruptDetection();return exclusive("核の色を保存中",async()=>{
      await checkCurrent();
      for(const item of nuclear){const field=state.data?.fields.find(value=>value.id===item.fieldId);
        if(field?.channels.some(value=>value.id===item.channel))await storeAssignments(field.channels.map(value=>({channel_id:value.id,stain:value.stain,role:value.id===item.channel?"nuclear":value.role==="unused"?"unused":"measure"})),field.id);}
      if(outlines.length){await adapter.selectRevisions(workspace(),outlines);await refresh(workspace());}
      publish({});
    });},
    /** Outlines that fields had before are used again. `instead`: only as long as these are the ones in use. */
    takeOutlines(outlines:ReadonlyArray<{field:string;revision:string;instead?:string}>){return exclusive("前の輪郭に戻しています",async()=>{
      await checkCurrent();for(const {field,instead} of outlines)if(instead&&currentTargets.get(field)?.nuclei?.result.revision!==instead)throw new Error("この画像の輪郭は、別の画面で変わっていたので、戻していない。");await adapter.selectRevisions(workspace(),outlines);await refresh(workspace());publish({});
    });},
    /** Another pixel size for the fields (M-02, genellect/cytellect#337), before or after they are measured. Outlines and
     * intensities stay; the areas in µm² are read again from the API, candidates included. */
    setPixelSize(ids:readonly string[],x:number,y:number){return exclusive("画素の大きさを保存中",async()=>{
      await checkCurrent();await adapter.setPixelSize(workspace(),ids,x,y);
      sizes++;const changed=new Set(ids);for(const key of [...resultCache.keys()])if(changed.has(key.split("\u0000")[1]))resultCache.delete(key);
      // The areas a candidate holds are of the earlier size: read again for the fields on screen, given back for the others.
      for(const id of ids)changeResults(id,withoutRegions);
      await refresh(workspace());
    });},
    /** Applies the answer's settings and, with `trial`, previews them on the selected field (the researcher's action). */
    applyAnswer(messageId:string,trial:boolean,selectedFieldId?:string){return exclusive(trial?"AIの解析案を試行中":"AIの解析案を適用中",async()=>{
      const message=state.messages.find(value=>value.id===messageId);
      if(!answers.has(messageId)||!message||message.applicable===false)throw new Error("解析案の適用には、この発言の再送が必要です。");
      await checkCurrent();await recordProposedNuclear(messageId,selectedFieldId);const proposal=answers.get(messageId)!;publish({proposal});
      const field=answerField(messageId,selectedFieldId);
      const run=trial&&!!state.data?.fields.length&&proposal.draft.recipe!=="none";
      if(run&&!field)throw new Error("試行には、視野の選択が必要です。");
      applyProposal(field);
      // A field that failed does not undo what was saved: the message says what was done, then the failure is reported.
      const saved=specification.version;let failure:unknown=null;
      try{if(run)await runInternal(state.activeTarget,field!,true);else await persistSpecification(state.activeTarget);}catch(error){if(specification.version===saved&&!(run&&candidate(field!,state.activeTarget)))throw error;failure=error;}
      const recorded=await adapter.recordEffect(workspace(),messageId,run?"run":"settings");
      publish({messages:withMessage(recorded??{...message,effect:run?"run":"settings"})});
      if(failure)throw failure;
    });},
    /** Whether 「適用して実行」 is 「図に反映」 for this answer (#347). */
    figureOnly(messageId:string,compared:RequestedMetric|null,selectedFieldId?:string):boolean{
      const proposal=answers.get(messageId),targets=runtime.runTargets(messageId,selectedFieldId);
      return !!proposal&&!!targets&&runtime.canRun(messageId,selectedFieldId)&&!pendingConfirmation(messageId,selectedFieldId).length
        &&changesFigureOnly(proposal,compared,targets.fields.map(field=>field.id),answerField(messageId,selectedFieldId));
    },
    /** 「図に反映」 (#347): the answer's composition and legend terms go to the figure, over a composition chosen by hand
     * (the researcher just asked for it). No setting, measurement or statistic changes. */
    applyFigure(messageId:string,compared:RequestedMetric|null,selectedFieldId?:string){return exclusive("図の条件を保存中",async()=>{
      const message=state.messages.find(value=>value.id===messageId),proposal=answers.get(messageId);
      if(!proposal||!message||!runtime.figureOnly(messageId,compared,selectedFieldId))throw new Error("測定か統計の条件が変わりました。もう一度操作してください。");
      await checkCurrent();
      const prior=currentSpecification(specification.spec?.target??state.activeTarget),before=figureDecision(prior);
      const spec={...prior,figure_presentation:mergedPresentation(prior.figure_presentation,(proposal.draft as {figure_presentation?:FigurePresentationDraft|null}).figure_presentation),
        figure:{...(prior.figure as object),composition_by:"proposal"}};
      specification=await writeSpecification(workspace(),{version:specification.version,spec});specificationDirty=false;beforeProposal=null;beforeFigure=before;publish({proposal});
      const recorded=await adapter.recordEffect(workspace(),messageId,"settings");
      publish({messages:withMessage(recorded??{...message,effect:"settings"})});
    });},
    /** 「適用して実行」 of a run request (#284 W7): applies its settings and makes detection candidates on its target fields
     * (the selected one, or all eligible). Only from the researcher's action; adopting the candidates stays theirs. */
    runAnswer(messageId:string,selectedFieldId?:string){return exclusive("AIの解析案を実行中",async()=>{
      const message=state.messages.find(value=>value.id===messageId),targets=runtime.runTargets(messageId,selectedFieldId);let proposal=answers.get(messageId);
      if(!proposal||!message||message.applicable===false||proposal.draft.intent!=="run")throw new Error("解析案の適用には、この発言の再送が必要です。");
      if(proposal.draft.recipe==="none"||!targets?.fields.length)throw new Error("実行には、対象の視野が必要です。");
      await checkCurrent();await recordProposedNuclear(messageId,selectedFieldId);proposal=answers.get(messageId)!;publish({proposal});
      // The settings are checked against the channels the answer was made for, whichever field is selected now.
      const basis=answerField(messageId,selectedFieldId);
      applyProposal(targets.scope==="selected"?targets.fields[0].id:basis&&targets.fields.some(field=>field.id===basis)?basis:targets.fields[0].id);
      // Some fields may fail (another channel configuration, an unreadable image): the settings are saved and the other
      // fields have candidates, so the message is recorded as run and the failed fields are reported after it.
      const saved=specification.version;let failure:unknown=null;
      try{await runInternal(state.activeTarget,targets.scope==="selected"?targets.fields[0].id:undefined,true);}catch(error){if(specification.version===saved&&!targets.fields.some(field=>candidate(field.id,state.activeTarget)))throw error;failure=error;}
      // With no candidate on any field, only the settings were applied.
      const effect=targets.fields.some(field=>candidate(field.id,state.activeTarget))?"run" as const:"settings" as const;
      const recorded=await adapter.recordEffect(workspace(),messageId,effect);
      publish({messages:withMessage(recorded??{...message,effect})});
      if(failure)throw failure;
    });},
  };
  return runtime;
}

/** Opened instead of an ID, it starts a new workspace; without either, the one used last is opened. */
export const NEW_WORKSPACE="new";
export function useWorkspaceRuntime(initialWorkspaceId?:string,dependencies?:Dependencies){
  const [runtime]=useState(()=>createWorkspaceRuntime(dependencies));
  const state=useSyncExternalStore(runtime.subscribe,runtime.getSnapshot,runtime.getSnapshot);
  useEffect(()=>()=>runtime.dispose(),[runtime]);
  useEffect(()=>{
    // Recording a newly created ID in the URL must not reload its live inputs,
    // settings or candidate masks. Actual route changes still restore saved data.
    const current=runtime.getSnapshot().data;
    if(current&&(current.workspaceId||undefined)===initialWorkspaceId)return;
    void runtime.load(initialWorkspaceId).catch(()=>{});
  },[runtime,initialWorkspaceId]);
  return {...state,...runtime,workspaceId:state.data?.workspaceId||undefined};
}
