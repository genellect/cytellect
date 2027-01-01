"use client";
import {useEffect, useState, useSyncExternalStore} from "react";
import {ApiError, errorCodeMessage, errorMessage, request} from "../api";
import type {Job, Point} from "../types";
import type {PrimaryOutcome} from "./primary-outcome";
import {canonicalRequest,proposalRequest,sameRequest,type RequestedMetric} from "./requested-metric";
import {mergedPresentation,type FigurePresentationDraft} from "./figure-presentation";
import {contentChanged, drawnChange, drawnIds, isStep, outlineChange, said, sameOutlinesOn, stillAdopted, whyRefused, type CorrectionChange, type Drawing, type SentDrawing} from "./corrections";
import {EXCLUDED_BY_HAND, NOT_MEASURED, recorded, automaticBackground, createApiAdapter, heldBack, nuclearRecipe, recordsNuclei, SELECTION_CHANGED, rawMeasurement, type ChannelAssignment,type Decided, type ChannelAssignments, type AssistantMessage, type ImportedField, type SelectionEntry, type MaskOperation, type Recipe, type SavedResult, type ValidatedProposal, type WaitingEdit, type WorkspaceRun} from "./api-adapter";
import type {Suggestion} from "./assignment-suggestions";
import {decidedBy,effectiveChannelAssignments,standsBehind} from "./channel-assignments";
import type {ChannelDefinition} from "./grouping";
import {defaultNucleolarMarker,nclObjectDetector,nucleolarDetectorV2, type NucleolarDefinition} from "./nucleolar-definition";
import {cellposeDetector,nclCellposeDetector,isCellposeDetector,selectNclModel,type AnyCellposeProcessingDetector,type NclParentCellposeProcessingDetector} from "./cellpose-settings";
import {applicableProcessing, preserveNclModelSelection, savedProcessing, withProcessingSettings, type ProposalProcessing} from "./proposal-processing";
import {patternOf} from "./automatic-setup";
import {PREVIEW_FAILED, RESULTS_FAILED, ROLES_UNREAD, hasPreview, heldImages, listChannel, listImage, loadReviewPreview, newestWorkspaceId, readListImage, readPreviews, releaseReviewPreview, rolesRead, withReason, type ReviewData, type ReviewField, type ReviewTarget} from "./review-preview";
import {isPartial, regionCount, summarised, withoutRegions} from "./result-regions";
import {validTargetResults, type TargetResult} from "./target-results";
import {labelProblem,openingPair,orderedFields,type ExperimentDesign} from "./experiment-design";
import {shortFieldNames} from "./field-names";
import {completedFields,fieldProgress,fieldStages,longRun,progressLine,readableSteps,type FieldProgress} from "./run-progress";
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
export interface RuntimeSnapshot {
  data: ReviewData | null; busy: boolean; operation: string;
  /** The nuclei of a large image are searched, which can take long (the Web service says so). */
  long?: boolean;
  /** The action chosen while the nuclei are still being detected, which follows it; empty when none waits. */
  waiting: string; error: string; assignments: ChannelAssignments;
  /** True while fields and saved results load (nothing to stop; analyses wait). */
  loading: boolean;
  activeTarget: ReviewTarget; settings: RuntimeSettings; proposal: ValidatedProposal | null; processing: ProposalProcessing | null;
  /** The field whose outlines are being changed in one request: its numbers are of the outlines before. */
  correcting: string; changing: ChangingOutlines | null;
  /** Corrections, each one request, that were drawn and are on their way, in their turn; and those that were refused. */
  drawings: Array<SentDrawing & {field: string; target: ReviewTarget}>;
  /** Images that an import has registered are being read, to be shown. */
  arriving: boolean;
  /** The detection after registration was asked for, and the service has not taken it yet: from then on it goes on by itself. */
  startingDetection: boolean;
  /** What an earlier version could not read, by the names of its files (selection rows without an image). */
  unread: UnreadImage[];
  /** The researcher's messages to the AI in this workspace and what came back (#284 W2), oldest first. */
  messages: AssistantMessage[];
  /** Each field's state in the current or last analysis run (#284 W8); absent for fields outside it. */
  progress: Record<string, FieldProgress>;
  /** While a run is followed, what each of its unfinished fields is doing (「核小体を検出中」, 「待機 · 核 済」; #317 A3). */
  stages: Record<string, string>;
  /** Run and group suggestions from the latest AI answer that made any (#284 W7). Shown in the experiment table and
   * saved only by the researcher's 「案を適用」; nothing here changes the design. */
  assignmentSuggestions: Suggestion[];
  /** Corrections that the Web service has accepted and not adopted yet, oldest first. */
  edits: WaitingEdit[];
  /** The images of the newest analysis with these settings, whose candidates come back when the workspace is opened; null until it is
   * known. One without a result that is not among them was not looked at yet, or in an earlier analysis whose steps are used again. */
  looked: ReadonlySet<string> | null;
}
/** What an answer received in this session offers (#284 W7, plan 5.6): the kind of request, the fields a run covers,
 * the items to confirm, and how many assignment suggestions it made. `intent` null is an earlier draft. */
/** `applies`: the answer carries an analysis or processing settings (something 「設定を適用」 would apply). `metric`: the
 * first metric it proposes, as the screen names it (「核小体の面積割合」), or null. */
export interface AnswerView {intent: "answer" | "settings" | "run" | null; scope: "selected" | "all" | null; choices: Array<{question: string; options: string[]}>; assignments: number; applies: boolean; metric?: string | null}
/** The fields 「適用して実行」 runs: the selected one, or every registered field the researcher has not excluded. */
/** A channel an answer proposes as the nuclear stain, awaiting the researcher's own choice. */
export interface ChannelConfirmation {channel: string; label: string}
export interface RunTargets {scope: "selected" | "all"; fields: Array<{id: string; label: string}>; excluded: number}
/** An image that an earlier version recorded as not readable; the oldest rows hold no names. */
export interface UnreadImage {entry:string; names:string[]}
/** Shown when a nuclear detection is asked for while no chosen field has a nuclear stain; the screen leads to 核の色 with it. */
export const NUCLEAR_STAIN_REQUIRED="核の検出には、核の色の指定が必要です。";
/** A field's failure in a run of several fields when it has no nuclear stain; the screen leads there too. */
export const NUCLEAR_STAIN_MISSING="核の色の指定なし";
/** How many results of a run are read at once while it goes on (#317 A2). */
const READ_LIMIT=4;
/** How long after it was asked for the engine is asked for again while images keep coming: a session that is not used
 * counts as warm for 240 s. */
const WARM_AGAIN_MS=60_000;
/** How many results the workspace keeps with their regions after reading them (#317 A4): those of the fields seen last. */
const RESULT_CACHE_LIMIT=240;
/** How many fields keep their images and regions after leaving the screen: scrolling through a thousand fields does not
 * gather them all in the browser's memory. */
const FIELDS_KEPT=120;
/** How many cards of a list read their image at once. */
const CARDS_AT_ONCE=4;
type Adapter = ReturnType<typeof createApiAdapter>;
/** `record`: what was adopted of the field when the run started (`adoptionRecord`); a later change of it (an exclusion, another
 * adoption) makes the server refuse to adopt the run. Unknown for a run read back after a reload. */
export interface RuntimeCandidate {result:SavedResult;recipe:Recipe;settingsFingerprint:string;runId?:string;runState?:WorkspaceRun["state"];backgroundPending?:boolean;record?:string}
/** The candidates one action adopts together (one run and those that are just as ready), and why it cannot when it cannot (#326 D4): the run is still
 * going, a field failed, a field waits for its background region, or what is analysed changed after the run (the
 * server refuses each). `blocking` names the fields concerned: failed, waiting for their background, or excluded since. */
export interface CandidateAdoption {fields:string[];state:"ready"|"running"|"failed"|"background"|"changed";blocking:string[]}
type RuntimeTargets = Partial<Record<ReviewTarget, TargetResult>>;
/** The regions that are made from another one, and go with it. */
const childTargets:Partial<Record<ReviewTarget,ReviewTarget[]>>={nuclei:["nucleoli","nucleoplasm"],nucleoli:["nucleoplasm"]};
/** What was in use before a change; `made`: what was made from it and was in use with it. */
type Earlier = TargetResult & {made?: RuntimeTargets};
/** What a correction, an undo or a redo changes on the image while it is saved: the regions that go or change, and the outlines that come. */
export interface ChangingOutlines {target: ReviewTarget; ids: number[]; outlines: Point[][]}
/** The fields a run covers: one, a list, or (undefined) every included field. */
type FieldChoice = string | readonly string[];
const picked = (id:string, choice?:FieldChoice) => choice===undefined || (typeof choice==="string" ? id===choice : choice.includes(id));
/** What is read from results and changes no detection or measurement, as the API compares a run's specification
 * (workspace_runs.READING_ONLY): saving it keeps a run's candidates (#317 D4, U05). */
const READING_ONLY=["primary_outcome","requested_metric","metrics","selection","statistics","additional_analyses","figure_proposals","figure","figure_presentation","experiment"] as const;
export interface RuntimeSpecification {version:number; /** Why a threshold that was typed in is found automatically now, in the service's words. */ threshold_note?:string|null; experiment_sha256?:string; spec:({channel_assignment_version:number;target:ReviewTarget;settings:RuntimeSettings;processing:ProposalProcessing|null;measurement:typeof rawMeasurement|null;selection?:unknown;statistics?:unknown;figure?:unknown;metrics?:unknown[];additional_analyses?:unknown[];figure_proposals?:unknown[];figure_presentation?:unknown;experiment?:ExperimentDesign|null;requested_metric?:RequestedMetric|null;backgrounds?:Record<string,Record<string,{polygon:Point[];confirmed:true}>>;confirmed_channel_ids?:string[]})|null}

type Dependencies = {adapter?:Adapter; /** The name a new workspace gets. */ title?:string; /** It begins empty, and opens nothing. */ begun?:boolean; loadPreview?:typeof loadReviewPreview; releasePreview?:typeof releaseReviewPreview;
  readSpecification?:(workspace:string)=>Promise<RuntimeSpecification>; writeSpecification?:(workspace:string,value:RuntimeSpecification)=>Promise<RuntimeSpecification>};
const emptyData = (): ReviewData => ({workspaceId:"",title:"画像解析",fields:[],channels:[]});
const labels = {nuclei:"核",nucleoli:"核小体",nucleoplasm:"核質",cell:"細胞ROI"};
const message = (error:unknown) => error instanceof ApiError ? errorMessage(error) : error instanceof Error ? errorCodeMessage(error.message) : "処理できませんでした。";
const fingerprint = (value:unknown):string => JSON.stringify(value,(_,item) => item && typeof item === "object" && !Array.isArray(item) ? Object.fromEntries(Object.entries(item).sort(([a],[b])=>a.localeCompare(b))) : item);
// The API stores an absent nucleolar parent and an absent nucleus diameter as null; the client omits them. Who said which colour shows the
// nuclei is recorded with a result and changes no outline (found_alike of the service).
const comparableRecipe = (recipe:Recipe) => Object.fromEntries(Object.entries(recipe).filter(([key,value])=>key!=="nuclear_role_source"&&(value!==null||!["nucleolar_revision_id","nucleus_diameter_px"].includes(key))));
/** Raw values are the same in every version of their measurement, and the API measures an analysis in the version that it holds
 * (region_enqueue.raw_version_of). So settings that differ in the version alone are the same, as for the API (same_detection_spec). */
const unversioned = (spec:Record<string,unknown>|null|undefined) => spec && {...spec,measurement:(spec.measurement as {mode?:string}|null|undefined)?.mode ?? null};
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
    // A recorded stain says it only while the colour is still called so (nuclear_role of the service).
    if(saved?.defining_channel_id===channel.token && saved.nuclear_role_source==="recorded_stain" && recordsNuclei(channel.stain))base.nuclear_role_source=saved.nuclear_role_source;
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
  // A screen that is closed follows its run no longer: the service goes on with it.
  const adapter=dependencies.adapter ?? createApiAdapter({wait:(ms=1200)=>new Promise(resolve=>setTimeout(()=>{if(!closed)resolve();},ms))}), loadPreview=dependencies.loadPreview ?? loadReviewPreview, releasePreview=dependencies.releasePreview ?? releaseReviewPreview;
  let state:RuntimeSnapshot={data:dependencies.begun?emptyData():null,busy:false,loading:false,operation:"",waiting:"",error:"",assignments:{version:0,assignments:[]},activeTarget:"nuclei",settings:defaultRuntimeSettings(),proposal:null,processing:null,correcting:"",changing:null,drawings:[],arriving:false,startingDetection:false,unread:[],messages:[],progress:{},stages:{},assignmentSuggestions:[],edits:[],looked:null};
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
  /** `changed`: what the answer writes of the saved settings. What was saved of the rest since, such as the places of the images, stays. */
  let beforeProposal:{settings:RuntimeSettings;processing:ProposalProcessing|null;specification:RuntimeSpecification;changed:string[];roles:RolesBefore|null}|null=null;
  /** The stains that applying an answer recorded as a person's, and those of the same images before it, with what stood behind them. */
  type RolesBefore={message:string;needed:string[];given:ChannelAssignment[];before:Array<{id:string;assignments:ChannelAssignment[];decided?:Decided}>};
  let rolesBefore:RolesBefore|null=null;
  // The measure the researcher asked for (#317 B6) while it is not saved yet (undefined: the saved one stands). It is
  // saved with the next write of the analysis settings, and survives a reload of the saved state until then.
  let requestedChoice:RequestedMetric|null|undefined;
  /** A run that was under way when the workspace was opened is waited for: nothing is read or saved for it meanwhile. */
  let following=false;
  // Images that an import has registered (takeFields): asked for again while they are read, read now, and the engine's last call.
  let fieldsWanted=false,taking:Promise<void>|null=null,fetching:Promise<unknown>|null=null,warmedAt=0;
  const pause=(ms:number)=>new Promise<void>(resolve=>setTimeout(resolve,ms));
  let closed=false,epoch=0,loads=0,stopped=false,activeRunId:string|null=null,opened:string|undefined;
  const runRequests=new Map<string,string>();
  let currentTargets=new Map<string,RuntimeTargets>(),registered=new Map<string,ImportedField>();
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
  /** The images that a field's stains are saved for with it: those with the same channels whose stains are the same now, or, where
   * nothing is saved yet, are called the same by their own files. (Colours without a stain are what the name of the file says.) Not those that
   * are left out: nobody sees them change, and they are not counted beside the choice. */
  function stainedAlike(fieldId:string):string[]{
    const selected=registered.get(fieldId);if(!selected)throw new Error("登録した画像が見つかりません。");
    const kind=(field:ImportedField)=>{const saved=effectiveChannelAssignments(state.assignments,field.id),own=field.image_info.channels;
      const paths=own.some(channel=>channel.stain)?undefined:field.image_info.reading?.sources.map(source=>source.path);
      return fingerprint({mode:field.image_info.input_mode??"native",...(paths?{pattern:patternOf(paths)}:{}),channels:own.map(channel=>channel.channel_id).sort(),stains:(saved.length?saved.map(value=>[value.channel_id,value.stain,value.role]):own.map(channel=>[channel.channel_id,channel.stain??null])).map(value=>value.join("\u0000")).sort()});};
    const alike=kind(selected);return [...registered.values()].filter(field=>field.id===fieldId||!fieldOf(field.id)?.exclusionReason&&kind(field)===alike).map(field=>field.id);
  }
  /** Saves the stains of these images and of no other. Only what depended on stains that are others now is given up: the settings of
   * the detection, the steps back and the candidates of the other images stay, also when images are added. */
  async function storeAssignments(assignments:ChannelAssignment[],field_ids?:string[],decided?:Decided){
    if(field_ids?.some(id=>!registered.has(id)))throw new Error("登録した画像が見つかりません。");
    const said=(values:readonly ChannelAssignment[])=>fingerprint(values.map(value=>[value.channel_id,value.stain,value.role].join("\u0000")).sort());
    const changed=new Set((field_ids??[...registered.keys()]).filter(id=>{const before=effectiveChannelAssignments(state.assignments,id);return (before.length>0||!!currentTargets.get(id)?.nuclei)&&said(before)!==said(assignments);}));
    // The settings of the detection name channels, and hold for all images: they stay while an image keeps the stains that they were made for.
    const kept=[...registered.keys()].some(id=>!changed.has(id)&&effectiveChannelAssignments(state.assignments,id).length>0);
    await adapter.saveChannelAssignments(workspace(),{version:state.assignments.version,assignments,...(field_ids?{field_ids}:{}),...(decided?{decided}:{})});
    for(const id of changed)for(const key of [...histories.keys()])if(key.startsWith(`${id}:`))histories.delete(key);
    if(changed.size)publish({proposal:null,...(kept?{}:{processing:null})});
    await refresh(workspace());proposeDefinition();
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
    const given=field.channels.map(value=>({channel_id:value.id,stain:value.stain,role:value.id===channel?"nuclear" as const:value.role==="unused"?"unused" as const:"measure" as const})),ids=stainedAlike(field.id);
    const before=ids.map(id=>({id,assignments:effectiveChannelAssignments(state.assignments,id),decided:decidedBy(state.assignments,id)}));
    await storeAssignments(given,ids);
    rolesBefore={message:messageId,needed:proposal.needs_confirmation,given,before};
    answers.set(messageId,{...proposal,needs_confirmation:proposal.needs_confirmation.filter(value=>value!==channel)});
    if(lastApplicable?.proposal===proposal)lastApplicable={...lastApplicable,proposal:answers.get(messageId)!};
  }
  /** Applying an answer that names one nuclear stain, shown with it, also records that stain, as the choice of whoever applies it: also
   * where the page had guessed the same one, for nobody stands behind a guess. */
  async function recordProposedNuclear(messageId:string,selectedFieldId?:string){
    rolesBefore=null;
    const proposal=answers.get(messageId),field=state.data?.fields.find(value=>value.id===answerField(messageId,selectedFieldId));
    const pending=pendingConfirmation(messageId,selectedFieldId).map(({channel})=>channel);
    const named=pending.length?pending:proposal?.needs_confirmation.filter(token=>field?.channels.some(value=>value.id===token))??[];
    if(named.length!==1)return;
    if(!pending.length&&field&&standsBehind(field)==="person")answers.set(messageId,{...proposal!,needs_confirmation:[]});
    else await recordNuclear(messageId,named[0],selectedFieldId);
  }
  /** Takes back what applying an answer recorded of the stains, of the images that still have it as it was recorded. Images that came since and
   * took it over have nobody behind it any more: it is found anew. So it is for those that had none before. An image keeps the colour that its
   * adopted results rest on: whoever adopted them has said it, and with another one they would be gone from the screen. */
  async function takeBackRoles({message:id,needed,given,before}:RolesBefore){
    const said=(values:readonly ChannelAssignment[])=>fingerprint(values.map(value=>[value.channel_id,value.stain,value.role]).sort()),own=said(given);
    const now=(field:string)=>said(effectiveChannelAssignments(state.assignments,field))===own?decidedBy(state.assignments,field)??"person":null,known=new Set(before.map(value=>value.id));
    const back=before.filter(value=>registered.has(value.id)&&now(value.id)==="person").concat([...registered.keys()].filter(field=>!known.has(field)&&now(field)==="as_person").map(field=>({id:field,assignments:[],decided:undefined})));
    const nuclei=(values:readonly ChannelAssignment[])=>values.find(({role})=>role==="nuclear")?.channel_id,colour=nuclei(given);
    const taken=back.filter(value=>!(colour&&value.assignments.length&&nuclei(value.assignments)!==colour&&fieldOf(value.id)?.restsOn?.includes(colour)));
    const groups=new Map<string,{ids:string[];assignments:ChannelAssignment[];decided?:Decided}>();
    for(const {id:field,...value} of taken){const next=value.assignments.length?value:{assignments:given,decided:"image" as const},key=fingerprint(next),group=groups.get(key);if(group)group.ids.push(field);else groups.set(key,{...next,ids:[field]});}
    for(const {ids,assignments,decided} of groups.values())await storeAssignments(assignments,ids,decided);
    const proposal=answers.get(id);if(proposal&&taken.length)answers.set(id,{...proposal,needs_confirmation:needed});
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
  const histories=new Map<string,{undo:Earlier[];redo:Earlier[]}>(),listeners=new Set<()=>void>();
  function publish(patch:Partial<RuntimeSnapshot>){if(closed)return;state={...state,...patch};for(const listener of listeners)listener();}
  function replaceData(data:ReviewData){const previous=state.data;publish({data});if(previous && previous!==data)releasePreview(previous,data);}
  const workspace=()=>{if(!state.data?.workspaceId)throw new Error("画像を追加してください。");return state.data.workspaceId;};
  const history=(field:string,target:ReviewTarget)=>{const key=`${field}:${target}`;if(!histories.has(key))histories.set(key,{undo:[],redo:[]});return histories.get(key)!;};
  /** A field by its ID; the index follows the list, which is replaced and never changed. */
  let indexed:{fields:readonly ReviewField[];byId:Map<string,ReviewField>;short?:Map<string,string>}|null=null;
  const index=()=>{const fields=state.data?.fields??[];if(indexed?.fields!==fields)indexed={fields,byId:new Map(fields.map(field=>[field.id,field]))};return indexed!;};
  const fieldOf=(id:string)=>index().byId.get(id);
  /** The service keeps who said it, where no recorded stain does (role_evidence). */
  const evidenceOf=(stain:string|null,field?:ReviewField):ChannelDefinition["evidence"]=>field&&standsBehind(field)==="name"&&recordsNuclei(stain)?"registered_source":"user";
  const definitions=(fieldId?:string):ChannelDefinition[]=>(fieldId?fieldOf(fieldId)?.channels??[]:state.data?.channels??[]).map(value=>({token:value.id,stain:value.stain,role:value.role === "unused" ? null:value.role,evidence:evidenceOf(value.stain,fieldId?fieldOf(fieldId):undefined)}));
  function nuclearChannel(fieldId?:string){let choices=definitions(fieldId).filter(value=>value.role === "nuclear");if(!choices.length && !state.assignments.version){const adopted=new Set((fieldId?[fieldOf(fieldId)]:state.data?.fields??[]).map(field=>field?.nuclearChannelId).filter(Boolean));if(adopted.size===1)choices=definitions(fieldId).filter(value=>adopted.has(value.token)).map(value=>({...value,role:"nuclear"}));}if(choices.length!==1)throw new Error("核検出に使うチャンネルを1つ指定してください。");return choices[0];}
  function bound(field:string,target:ReviewTarget,revision?:string){const result=currentTargets.get(field)?.[target];if(!result || (revision && result.result.revision!==revision))throw new Error("操作対象の解析版が変更されています。再読み込みしてください。");return result;}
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
  let refreshing=0;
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
      // They could not be read with the fields, and can be now: the fields are given them, before anything is found out or saved of them.
      if(next.rolesUnread){const inputs=new Map(saved.fields.map(value=>[value.id,value]));
        for(const field of next.fields){const input=inputs.get(field.id);if(input)Object.assign(field,rolesRead(input,assignments));}
        next.rolesUnread=false;next.warnings=next.warnings?.filter(text=>text!==ROLES_UNREAD);}
      const recordedSpecification=await readSpecification(next.workspaceId);
      if(closed || ticket!==epoch){releasePreview(next,state.data);return;}
      const revisions=new Map(saved.revisions.map(value=>[value.id,value])),summaries=new Map(saved.results?.map(value=>[`${value.revision_id}\u0000${value.field_id}`,value]));
      /** The stains a field's saved result was measured under. */
      const stainsOf=(revision:string,field:string):Record<string,string|null>|undefined=>{const summary=summaries.get(`${revision}\u0000${field}`);if(summary)return summary.stains;
        const snapshot=(revisions.get(revision)?.config as {field_snapshot?:Record<string,{image_info:{channels:Array<{channel_id:string;stain:string|null}>}}>}|undefined)?.field_snapshot?.[field];
        return snapshot&&Object.fromEntries(snapshot.image_info.channels.map(channel=>[channel.channel_id,channel.stain]));};
      registered=new Map(saved.fields.map(field=>[field.id,field]));const targets=new Map<string,RuntimeTargets>();
      for(const field of next.fields){const resultTargets:RuntimeTargets={};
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
      specification=recordedSpecification;specificationDirty=false;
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
      // A correction that is adopted by now can be undone, whichever reading brought it.
      for(const value of known.values()){const {edit,source}=value,target=edit.target as ReviewTarget;
        if(source&&targets.get(edit.field_id)?.[target]?.result.revision===edit.revision_id){history(edit.field_id,target).undo.push(source);history(edit.field_id,target).redo=[];value.source=undefined;}}
      delete next.source;
      publish({assignments,settings,processing,activeTarget:recordedSpecification.spec?.target??state.activeTarget,unread:unreadImages(saved.selection?.entries??[])});replaceData(next);
      // An image that is not there any more has nothing to be corrected.
      if(state.drawings.some(one=>!registered.has(one.field)&&!isStep(one.operation)))publish({drawings:state.drawings.filter(one=>registered.has(one.field)||isStep(one.operation))});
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
  let detectionRunning=false,stops=0,pressedBefore=0,asking:Promise<unknown>|null=null;
  // Both save the conditions, and a run is bound to the version it starts from: a message sent while the detection is
  // still starting is sent once its run exists.
  let detectionStart:Promise<void>|null=null,detectionStarted:()=>void=()=>undefined;
  // The experiment design is no condition of the detection, and what that finds stays usable when the design changes
  // (workspace_runs.same_detection_spec): it is saved beside it, so that 実験 goes on while the nuclei are being found.
  let arranging:Promise<unknown>|null=null;
  // What new images settle (stains, groups and runs) is being saved, by the screen and not by the researcher: an action waits for it, and
  // is neither refused nor lost. "stains": the experiment is not touched.
  let settingUp:{run:Promise<unknown>;saves:"stains"|"design"}|null=null;
  let line:Promise<unknown>=Promise.resolve(),setupFailed="";
  /** Whether it is that saving itself, or an action whose turn has come: neither goes to the end of the line again, where it would wait
   * for itself. */
  type Way="setup"|"turn";
  /** Runs the actions that came meanwhile once it is saved, one after the other. What was pressed for one workspace does not start in
   * another one, nor an analysis after 実行を中止. Between the last look and the action nothing is awaited: another saving could begin. */
  function afterSetUp<T>(action:()=>Promise<T>,analyses=false){const before=line,place=state.data?.workspaceId,pressed=stops,own=(async()=>{await before;while(settingUp)await settingUp.run.catch(()=>undefined);
      if(state.data?.workspaceId!==place)throw new Error(SWITCHED);if(analyses&&stops!==pressed)throw new Error(RUN_STOPPED);return action();})();
    line=own.catch(()=>undefined);return own;}
  /** The error line as an action begins: empty, but for the saving it waited for, which failed and has not been read yet. */
  const errorAt=(way?:Way)=>way==="turn"?setupFailed:"";
  const arranged=async()=>{while(arranging)await arranging.catch(()=>undefined);};
  const BUSY="現在の処理が終わるまでお待ちください。",RUN_STOPPED="処理を中止しました。採用済みの領域は保持されています。",SWITCHED="ワークスペースが切り替わったため、操作を中止しました。";
  const NONE_TO_LEAVE_OUT="除外できる視野がありません。検出中か、測定または除外が済んでいます。";
  const analyses=(operation:string)=>/(解析|試行|実行|プレビュー)中$/.test(operation);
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
    if(state.data?.workspaceId!==place)throw new Error(SWITCHED);
  }
  async function readAgain(){
    const id=state.data?.workspaceId;
    if(!id)return;
    const read=await readSpecification(id);
    if(state.data?.workspaceId!==id)return;
    unsure=false;
    if(read.version>specification.version){specification=read;specificationDirty=false;}
  }
  /** What was asked for and has not come to its end, from the call on: also while it waits for its turn. The detection behind the work is none. */
  let going=0;
  async function counted<T>(task:()=>Promise<T>):Promise<T>{going++;publish({});try{return await task();}finally{going--;publish({});}}
  /** `correcting`: the image whose correction it is, when it is one request. */
  const exclusive=<T,>(operation:string,task:()=>Promise<T>,way?:Way,correcting=""):Promise<T>=>operation===BACKGROUND_DETECTION?oneAtATime(operation,task,way):counted(()=>oneAtATime(operation,task,way,correcting));
  async function oneAtATime<T>(operation:string,task:()=>Promise<T>,way?:Way,correcting=""):Promise<T>{
    // What the page itself is saving is waited for by all that are pressed meanwhile, one after the other: without a turn of its own the
    // second one would find the first one running, and be lost.
    if((settingUp||savingMeasure||arranging)&&!way)return afterSetUp(()=>oneAtATime(operation,task,"turn",correcting),analyses(operation));
    // So it is with several that wait for the detection: the second one would be refused while the first one runs.
    if(detectionRunning&&operation!==BACKGROUND_DETECTION&&!way){
      if(state.waiting)return afterSetUp(()=>oneAtATime(operation,task,"turn",correcting),analyses(operation));
      const before=line,own=oneAtATime(operation,task,"turn",correcting);line=Promise.all([before,own.catch(()=>undefined)]);return own;
    }
    const place=state.data?.workspaceId,pressed=stops;
    const detects=operation===BACKGROUND_DETECTION;
    if(savingMeasure)await measureSaved();
    if(arranging)await arranged();
    if(detectionRunning&&!detects){
      publish({waiting:operation});
      // A message sent meanwhile is answered first: what it was asked about does not change under it.
      while(background||asking||arranging){const running:Promise<unknown>|null=background??asking??arranging;await running?.catch(()=>undefined);if(background===running)background=null;}
      publish({waiting:""});
      if(state.data?.workspaceId!==place)throw new Error(SWITCHED);
    }
    // New images can settle something again while this waited, such as their places in a design that was just made.
    if(settingUp&&way!=="setup"){while(settingUp)await settingUp.run.catch(()=>undefined);if(state.data?.workspaceId!==place)throw new Error(SWITCHED);}
    // 実行を中止 while an analysis waited ends that analysis too; what was to be saved is still saved.
    if(stops!==pressed&&analyses(operation)){saveDeferredRequest();throw new Error(RUN_STOPPED);}
    if(state.busy)throw new Error(BUSY);
    if(detects){detectionRunning=true;detectionStart=new Promise(resolve=>{detectionStarted=resolve;});}
    pressedBefore=stops;publish({busy:true,error:errorAt(way),operation,correcting});
    // New images that are being read are read first: what is saved next is saved over what they were read with.
    try{await fetching;if(unsure)await readAgain();return await task();}catch(error){publish({error:message(error)});throw error;}
    finally{if(detects){detectionRunning=false;detectionStarted();detectionStart=null;}publish({busy:asking!==null,operation:asking?ASKING:"",correcting:"",changing:null,long:false});saveDeferredRequest();}
  }
  /** Leaves images out, or takes them back (`null`), one press after the other. `chosen`: asked when its turn has come, of the selection as it
   * is saved then. The images are not read again: nothing else of them changes. */
  let leaving:Promise<unknown>=Promise.resolve();
  function leaveOut(chosen:()=>readonly string[],reason:string|null){
    const before=leaving,place=state.data?.workspaceId;
    // Something that began in the moment of the press, such as a calculation of the page's own, is waited for: the press is not lost by it.
    // A detection that is asked for but still waits behind another save lets nothing be saved beside it yet. Every new try comes after a pause:
    // without one, what is waited for would never get its turn.
    const inTurn=async(task:()=>Promise<void>)=>{for(;;){while(state.busy&&!detectionRunning&&!closed)await pause(60);
      if(state.data?.workspaceId!==place)throw new Error(SWITCHED);
      try{return await arrange("解析対象を更新中",task);}catch(error){if(!(error instanceof Error&&error.message===BUSY)||closed)throw error;await pause(60);}}};
    const own=(async()=>{await before;
      await inTurn(async()=>{await checkCurrent();const ids=new Set(chosen()),entries=adapter.selection()?.entries.filter(value=>!!value.field_id&&ids.has(value.field_id))??[];
        if(entries.length<ids.size)throw new Error("保存した視野の登録状態を確認できません。");
        if(!entries.length)throw new Error(NONE_TO_LEAVE_OUT);  // Measured, or being looked at, since the button was drawn: a press never goes without a word.
        await adapter.excludeField(workspace(),entries.map(value=>value.id),reason);
        changeFields(ids,value=>({...value,exclusionReason:reason??undefined}));});})();
    leaving=own.catch(()=>undefined);return own;
  }
  /** Saves the experiment design beside the detection after registration, one save after the other; without one, as any other action. */
  const arrange=(operation:string,task:()=>Promise<void>,way?:Way)=>counted(()=>besideDetection(operation,task,way));
  async function besideDetection(operation:string,task:()=>Promise<void>,way?:Way):Promise<void>{
    if((settingUp||savingMeasure||arranging)&&!way)return afterSetUp(()=>besideDetection(operation,task,"turn"));
    if(savingMeasure)await measureSaved();
    // Both save the conditions, and the run is bound to the version it starts from.
    if(detectionStart)await detectionStart;
    if(arranging)await arranged();
    if(!detectionRunning||asking)return oneAtATime(operation,task,way);
    const saving=(async()=>{await fetching;if(unsure)await readAgain();await task();})();arranging=saving;publish({error:errorAt(way)});
    try{await saving;}catch(error){publish({error:message(error)});throw error;}
    finally{arranging=null;publish({});saveDeferredRequest();}
  }
  /** Sends to the AI beside the detection after registration, never beside another operation or another message. */
  const ask=<T,>(task:()=>Promise<T>,way?:Way):Promise<T>=>counted(()=>askNow(task,way));
  async function askNow<T>(task:()=>Promise<T>,way?:Way):Promise<T>{
    if((settingUp||savingMeasure||arranging)&&!way)return afterSetUp(()=>askNow(task,"turn"));
    if(savingMeasure)await measureSaved();
    if(arranging)await arranged();
    if(asking||state.busy&&!detectionRunning)throw new Error(BUSY);
    publish({busy:true,error:errorAt(way),...(detectionRunning?{}:{operation:ASKING})});
    const answer=(async()=>{await fetching;if(unsure)await readAgain();return task();})();asking=answer;
    try{return await answer;}catch(error){publish({error:message(error)});throw error;}
    finally{asking=null;publish({busy:detectionRunning,...(detectionRunning?{}:{operation:""})});saveDeferredRequest();}
  }
  // A measure chosen while another operation ran (#317 B6) is saved as soon as that operation ends, unless it saved the
  // settings itself; it no longer waits for the next save of the settings, so a reload does not lose it.
  let requestDeferred=false;
  function saveDeferredRequest(){
    showEnded();
    // An action that waits for the detection goes first; it saves this when it ends.
    if(!requestDeferred||state.busy||state.waiting||arranging)return;requestDeferred=false;
    void saveMeasure();
  }
  function saveMeasure():Promise<void>{
    const id=state.data?.workspaceId,unsaved=()=>requestedChoice!==undefined&&!sameRequest(requestedChoice,specification.spec?.requested_metric);
    if(savingMeasure||!id||!unsaved())return savingMeasure??Promise.resolve();
    // Until this save is given up or another workspace is opened.
    const here=()=>savingMeasure===own&&state.data?.workspaceId===id;
    const save=async()=>{
      // Another measure chosen while this one is written is written after it.
      try{if(arranging)await arranged();while(here()&&unsaved()){await checkCurrent();if(here())await persistSpecification(specification.spec?.target??state.activeTarget,here);}}
      // Not saved: tried again after the next action.
      catch(error){if(here()){requestDeferred=true;publish({error:message(error)});}}
    };
    let limit:ReturnType<typeof setTimeout>|undefined;
    const late=new Promise<void>(resolve=>{limit=setTimeout(()=>{if(here()){savingMeasure=null;requestDeferred=true;unsure=true;}resolve();},MEASURE_WAIT_MS);});
    // The screen reads the saved settings when it is drawn: without this it would go on with those before.
    const own:Promise<void>=Promise.race([Promise.resolve().then(save),late]).finally(()=>{clearTimeout(limit);if(savingMeasure===own)savingMeasure=null;publish({});});
    return savingMeasure=own;
  }
  /** Something of this workspace was changed elsewhere, or since the screen read it. */
  class Outdated extends Error {}
  const outdated=(error:unknown)=>error instanceof Outdated||error instanceof ApiError&&["channel_assignments_changed","workspace_selection_changed","analysis_spec_changed"].includes(error.code);
  /** Candidates are taken over as the workspace is now. Where the screen has not read that yet, it reads it, and the images whose stains or
   * results were changed are looked at again. It goes on by itself, once, where this gives the outlines that the researcher saw; other ones are
   * shown first, and what was adopted elsewhere meanwhile stays. */
  async function upToDate(target:ReviewTarget,accept:()=>Promise<void>){
    const seen=new Map([...candidateStore].flatMap(([id,values])=>values[target]&&!fieldOf(id)?.exclusionReason?[[id,{found:{...values},used:currentTargets.get(id)?.[target]?.result.revision}] as const]:[]));
    try{return await accept();}catch(error){if(!outdated(error))throw error;}
    await adapter.isSelectionCurrent(workspace());await refresh(workspace());
    const there=[...seen].filter(([id])=>!!fieldOf(id)&&!fieldOf(id)?.exclusionReason),again=there.filter(([id,{used}])=>currentTargets.get(id)?.[target]?.result.revision===used);
    const same=(one:SavedResult,other:SavedResult|undefined)=>!!other&&(one.masks.metadata.mask_revision_id===other.masks.metadata.mask_revision_id||JSON.stringify(one.masks.regions)===JSON.stringify(other.masks.regions));
    if(again.length)await runInternal(target,again.map(([id])=>id),true);
    if(again.length<seen.size||again.some(([id,{found}])=>(Object.keys(found) as ReviewTarget[]).some(key=>!!found[key]&&!same(found[key].result,candidate(id,key)?.result))))throw new Error("ほかの画面での変更を読み込みました。いまの輪郭を確かめてください。");
    try{return await accept();}catch(error){throw outdated(error)?new Error("画像の染色か採用が、ほかの画面で変わりました。もう一度操作してください。"):error;}
  }
  async function checkCurrent(){const id=workspace();
    // A correction that waited may have been adopted a moment ago: that is read, and the action goes on.
    if(!await adapter.isSelectionCurrent(id)){if(known.size&&await adapter.changedByEdits(id,[...known.values()].map(value=>value.edit)))await refresh(id);else throw new Outdated(SELECTION_CHANGED);}if((await adapter.getChannelAssignments(id)).version!==state.assignments.version)throw new Outdated("染色設定が変更されています。再読み込みしてください。");}
  function currentSpecification(target:ReviewTarget){
    const saved:Record<string,unknown>={...specification.spec};
    if(requestedChoice!==undefined){if(requestedChoice)saved.requested_metric=requestedChoice;else delete saved.requested_metric;}
    return {...saved as NonNullable<RuntimeSpecification["spec"]>,channel_assignment_version:state.assignments.version,target,settings:state.settings,processing:state.processing?{...state.processing,cells:state.processing.cells??null}:null,
      measurement:state.settings.background === "confirmed_roi" ? null : state.settings.background === "automatic" ? automaticBackground : rawMeasurement};
  }
  async function writeDesign(experiment:ExperimentDesign){
    const id=workspace(),saved=await writeSpecification(id,{version:specification.version,spec:{...currentSpecification(specification.spec?.target??state.activeTarget),experiment}});
    // (Another workspace opened meanwhile keeps its own settings.)
    if(state.data?.workspaceId===id){specification=saved;specificationDirty=false;}
  }
  async function persistSpecification(target:ReviewTarget,wanted=()=>true){
    const spec=currentSpecification(target);
    if(!specificationDirty&&fingerprint(unversioned(specification.spec))===fingerprint(unversioned(spec)))return;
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
  // (workspace_runs.same_detection_spec); any other change does not.
  // Of the stains, only those of the field count, and not the version of the record, which every image that is added raises.
  function candidateSignature(field:string){
    const of=[state.settings,state.processing,specification.spec,state.assignments];
    // The conditions are the same for every field, and asked for by every card of the list.
    if(!conditions||conditions.of.some((value,position)=>value!==of[position])){const detection:Record<string,unknown>={...specification.spec};for(const key of [...READING_ONLY,"channel_assignment_version"])delete detection[key];
      conditions={of,text:fingerprint({settings:state.settings,processing:state.processing,spec:unversioned(detection)}),stains:new Map()};}
    let stains=conditions.stains.get(field);if(stains===undefined){stains=fingerprint(effectiveChannelAssignments(state.assignments,field));conditions.stains.set(field,stains);}
    const used=Object.entries(currentTargets.get(field)??{}).map(([target,value])=>`${target}:${value?.result.revision}`).sort();
    return [conditions.text,stains,used.filter(value=>!value.startsWith("cell:")).join(),used.filter(value=>value.startsWith("cell:")).join()].join("\n");}
  /** What such a text, or an `adoptionRecord`, says for one target. Nuclei, nucleoli and nucleoplasm are made from one another and share the
   * third line; cells have the fourth, and what is adopted of the ones changes nothing for the others (`family_outlines` of the service). */
  const saysOf=(text:string,target:ReviewTarget)=>{const lines=text.split("\n");lines.splice(target==="cell"?2:3,1);return lines.join("\n");};
  const sameOutlines=(key:string,target:ReviewTarget)=>(key==="cell")===(target==="cell");
  /** Lets go of a field's candidates of a target and of those made from the same outlines. The others stay, for when the conditions they
   * were made under, of which the target is one, are in use again. */
  function dropCandidates(field:string,target:ReviewTarget){
    const left=Object.entries(candidateStore.get(field)??{}).filter(([key])=>!sameOutlines(key,target));
    if(left.length)candidateStore.set(field,Object.fromEntries(left));else candidateStore.delete(field);
  }
  let conditions:{of:unknown[];text:string;stains:Map<string,string>}|null=null;
  /** Whether outlines of an image are being looked for, or will be as soon as the detection comes to it: it has no measurement yet, which is
   * no reason to leave it out. (What a run that was stopped had not begun keeps its last word: that counts only while a run is on. Another
   * action, such as saving which images are left out, is none.) */
  function expectsOutlines(id:string){
    const value=state.progress[id],runs=background!==null||activeRunId!==null||following;
    return value==="準備中"||value==="採用中"||runs&&(value==="待機"||value==="検出中")||background!==null&&value===undefined&&!!confirmedNuclear(id);
  }
  function withoutMeasurement(id:string){
    if(expectsOutlines(id))return false;
    const entry=adapter.selection()?.entries.find(value=>value.field_id===id);
    return !!entry&&!entry.exclusion_reason&&!entry.revision_id&&!Object.values(entry.target_revisions??{}).some(Boolean)&&!Object.values(candidateStore.get(id)??{}).some(Boolean);
  }
  function candidate(field:string,target:ReviewTarget){const value=candidateStore.get(field)?.[target];return value&&saysOf(value.settingsFingerprint,target)===saysOf(candidateSignature(field),target)?value:undefined;}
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
  const replacing=(field:string,target:ReviewTarget)=>state.busy&&(activeRunId?activeTargets.has(target)&&candidateStore.get(field)?.[target]?.runId!==activeRunId:background===null&&Object.keys(candidateStore.get(field)??{}).some(key=>sameOutlines(key,target)));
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
  /** Runs that lost an image: it was read in another way since, taken out, or given other stains. What they found of the others is shown, but
   * the service adopts a run whole. */
  const stainsOf=(signature:string|undefined)=>signature?.split("\n")[1];
  const brokenRuns=()=>new Set([...candidateStore].flatMap(([id,values])=>Object.values(values).flatMap(value=>value?.runId&&!fieldOf(id)?.exclusionReason&&(!registered.has(id)||stainsOf(value.settingsFingerprint)!==stainsOf(candidateSignature(id)))?[value.runId]:[])));
  /** What the record of adoption says of a field: the results that are used, and whether it is excluded (which says nothing against its outlines). The service adopts a run while this
   * is as it was for the run's own fields (workspace_runs.same_for_fields); what is adopted of another field, or an image that is added,
   * changes nothing for them. */
  let entries:{of:unknown;byField:ReadonlyMap<string|null|undefined,SelectionEntry>}|null=null;
  function adoptionRecord(field:string){const selection=adapter.selection?.();if(!entries||entries.of!==selection)entries={of:selection,byField:new Map([...selection?.entries??[]].reverse().map(value=>[value.field_id,value]))};
    const entry=entries.byField.get(field);const used=Object.entries(entry?.target_revisions??{}).map(([target,revision])=>`${target}:${revision}`).sort(),active=entry?.revision_id,loose=active&&!Object.values(entry?.target_revisions??{}).includes(active)?active:"";
    return [fingerprint(entry?.exclusion_reason??null),"",...[false,true].map(cells=>[...used.filter(value=>value.startsWith("cell:")===cells),loose].join())].join("\n");}
  /** The candidates of `target` one action adopts together: the run holding the most of them (a run is adopted whole),
   * or the fields' own candidates when they were made without a run. Where these can be adopted, so are those of the other runs
   * that can: images that came later were looked at in a run of their own. */
  function adoptionOf(target:ReviewTarget):CandidateAdoption|null{
    const fields=state.data?.fields??[],runs=new Map<string,string[]>();
    for(const field of fields){const value=field.exclusionReason?undefined:candidate(field.id,target);if(value){const run=value.runId??"",own=runs.get(run);if(own)own.push(field.id);else runs.set(run,[field.id]);}}
    const all=[...runs].sort((a,b)=>b[1].length-a[1].length).map(([runId,ids])=>runAdoption(target,runId,ids)),first=all[0];
    if(first?.state!=="ready"||all.length===1)return first??null;
    const ready=new Set(all.flatMap(value=>value.state==="ready"?value.fields:[]));
    return {...first,fields:fields.flatMap(({id})=>ready.has(id)?[id]:[])};
  }
  /** Whether a run failed for no other image than those that were left out since. */
  const onlyLeftOutFailed=(runId:string,state:string|undefined)=>{const failures=runFailures.get(runId)??[];return state==="failed"&&failures.length>0&&failures.every(id=>!!fieldOf(id)?.exclusionReason);};
  function runAdoption(target:ReviewTarget,runId:string,ids:string[]):CandidateAdoption{
    if(!runId)return {fields:ids,state:"ready",blocking:[]};
    const values=ids.map(id=>candidate(id,target)!),runState=values[0].runState;
    if(runState==="queued"||runState==="running")return {fields:ids,state:"running",blocking:[]};
    // An image that was left out since holds up none of the others: their outlines do not depend on it.
    const failures=runFailures.get(runId)??[],blocking=failures.filter(id=>!fieldOf(id)?.exclusionReason);
    if(runState!=="succeeded"&&runState!=="adopted"&&!onlyLeftOutFailed(runId,runState))return {fields:ids,state:"failed",blocking};
    const waiting=ids.filter(id=>[...Object.values(candidateStore.get(id)??{})].some(value=>value?.runId===runId&&value.backgroundPending));
    if(waiting.length)return {fields:ids,state:"background",blocking:waiting};
    // Another adoption since the run changed what it was made from: the server refuses it.
    if(brokenRuns().has(runId)||values.some((value,index)=>value.record!==undefined&&saysOf(value.record,target)!==saysOf(adoptionRecord(ids[index]),target)))return {fields:ids,state:"changed",blocking:[]};
    return {fields:ids,state:"ready",blocking:[]};
  }
  /** Adopts a run. Its fields that were given newer outlines since it began (a correction, another window) keep those, and the screen says so. */
  async function acceptOthers(id:string):Promise<ReadonlySet<string>>{
    const {kept=[],steps=[]}=await adapter.acceptWorkspaceRun(workspace(),id)??{},others=new Set(steps.map(step=>step.field_id)).size-kept.length;
    if(kept.length)await refresh(workspace());
    // Made from the nuclei of before, these were not adopted either: what such a field has none of now is to be measured.
    const gone=[...new Set(steps.filter(step=>step.target!=="nuclei"&&kept.includes(step.field_id)&&!currentTargets.get(step.field_id)?.[step.target]).map(step=>targetName(step.target)))];
    if(kept.length)publish({error:[state.error,`${kept.map(shortName).join("、")}：この解析の間に輪郭が新しくなったため、新しい方を残しました。${others>0?`ほかの ${others} 視野には、解析の結果を採用しました。`:""}${gone.length?`${gone.join("と")}は、もう一度「測定」してください。`:""}`].filter(Boolean).join("\n")});
    return new Set(kept);
  }
  async function acceptPrepared(field:string,target:ReviewTarget){
    if(!candidate(field,target))return false;
    const serverRun=candidate(field,target)?.runId;if(serverRun){const run=await adapter.waitWorkspaceRun(workspace(),serverRun);if(run.state!=="succeeded"&&run.state!=="adopted"&&!onlyLeftOutFailed(serverRun,run.state))return false;const kept=await acceptOthers(serverRun);rememberRunAdoption(run,id=>!kept.has(id)&&Object.values(candidateStore.get(id)??{}).some(value=>value?.runId===serverRun));
      // The run adopts all its fields: none of them keeps its candidates on screen (#326 D4).
      for(const [id,values] of [...candidateStore])if(id===field||Object.values(values).some(value=>value?.runId===serverRun))dropCandidates(id,target);
      await refresh(workspace());return true;}
    const ordered:ReviewTarget[]=target==="cell"?["cell"]:target==="nuclei"?["nuclei"]:target==="nucleoli"?["nuclei","nucleoli"]:["nuclei","nucleoli","nucleoplasm"];
    const prepared=ordered.flatMap(key=>{const value=candidate(field,key);return value?[{key,value}]:[];});
    for(const {key,value} of prepared){const previous=currentTargets.get(field)?.[key]&&inUse(field,key);const result=await adapter.selectRevision(workspace(),value.result.revision,field);if(previous){history(field,key).undo.push(previous);history(field,key).redo=[];}adopted(field,key,result,value.recipe);}
    dropCandidates(field,target);const progress={...state.progress};delete progress[field];publish({progress});return true;
  }
  async function runField(field:string,target:ReviewTarget,preview=false){
    if(!preview && await acceptPrepared(field,target))return;
    const input=registered.get(field);if(!input)throw new Error("登録した画像が見つかりません。");
    const channel=target==="cell"?definitions(field).find(value=>state.settings.cellDefinition?.source==="cellpose"?value.token===state.settings.cellDefinition.channel:value.role!==null&&input.image_info.channels.some(plane=>plane.channel_id===value.token)):nuclearChannel(field);
    if(!channel)throw new Error("画像のチャンネルを選択してください。");
    const signature=candidateSignature(field),targets={...currentTargets.get(field)};
    if(preview)for(const key of ["nuclei","nucleoli","nucleoplasm","cell"] as const){const value=candidate(field,key);if(value)targets[key]={result:value.result,recipe:value.recipe};}
    const progress=(kind:string)=>(status:string)=>publish({operation:`${fieldName(field)}：${kind} ${status==="queued"?"開始待ち":status==="running"?"検出・測定中":"結果を取得中"}`});
    async function perform(kind:ReviewTarget,recipe:Recipe){
      if(!input!.image_info.channels.some(value=>value.channel_id===recipe.defining_channel_id))throw new Error("検出用チャンネルの画像がありません。");
      const result=await adapter.run(workspace(),field,recipe,progress(labels[kind]),state.settings.background==="automatic"?automaticBackground:rawMeasurement,{adopt:!preview});
      if(preview){const values={...candidateStore.get(field)};if(kind==="nuclei"){delete values.nucleoli;delete values.nucleoplasm;}if(kind==="nucleoli")delete values.nucleoplasm;values[kind]={result,recipe,settingsFingerprint:signature};candidateStore.set(field,values);publish({});}
      else {const previous=currentTargets.get(field)?.[kind]&&inUse(field,kind);if(previous){history(field,kind).undo.push(previous);history(field,kind).redo=[];}adopted(field,kind,result,recipe);}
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
    if(!value){value=adapter.readResult(revision,field,recipe);keep(key,value);value.catch(()=>{if(resultCache.get(key)===value)resultCache.delete(key);});}
    return value;
  }
  /** The oldest results leave first; one read again is read from the API. */
  function keep(key:string,value:Promise<SavedResult>){resultCache.set(key,value);while(resultCache.size>RESULT_CACHE_LIMIT)resultCache.delete(resultCache.keys().next().value!);}
  // The fields on screen: their results are read first while a run goes on (#317 A2), and with their regions; the cards
  // in view, whose images are read; the fields that hold either, in the order they were seen.
  let displayed:ReadonlySet<string>=new Set(),cards:ReadonlySet<string>=new Set(),seen:string[]=[];
  // What is being read, and what could not be: asked for again after the next refresh or when the field comes back.
  const reading=new Set<string>(),unread=new Set<string>();
  // The fields with a result that the workspace could not read: it is not among those a field on screen reads.
  let lost:ReadonlySet<string>=new Set();
  // How often the pixel size was changed: what was asked for before holds areas of the earlier size.
  let sizes=0;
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
    changeFields(left,field=>({...field,previews:{},previewDisplay:{},listImages:undefined,blank:undefined,results:Object.fromEntries(Object.entries(field.results).map(([target,result])=>[target,result&&withoutRegions(result)]))}));
    for(const url of urls)URL.revokeObjectURL(url);
  }
  /** Reads the images of a field on screen and the regions of its results. */
  async function readField(id:string){
    const field=fieldOf(id),key=`${id}\u0000screen`,revisions=partialOf(id);
    if(!field||reading.has(key)||unread.has(key)||!revisions.length&&field.channels.every(channel=>hasPreview(field,channel.id)))return;
    reading.add(key);const images={id,channels:field.channels,previews:{...field.previews},previewDisplay:{...field.previewDisplay}},kept=new Set(Object.values(field.previews));
    const results=new Map<string,SavedResult>(),size=sizes;let failed=false;
    const [complete]=await Promise.all([readPreviews(images),...revisions.map(async value=>{try{results.set(value.result.revision,await resultOf(value.result.revision,id,value.recipe));}catch{failed=true;}})]);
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
    const key=`${id}\u0000card`;reading.add(key);let url="",blank=false;
    try{({url,blank}=await readListImage(id,channel));}catch{unread.add(key);}
    reading.delete(key);const now=fieldOf(id);
    if(url&&(closed||!now||now.listImages?.[channel])){URL.revokeObjectURL(url);return;}
    if(!closed&&now)changeFields(new Set([id]),value=>({...value,...(url?{listImages:{...value.listImages,[channel]:url}}:{}),...(blank?{blank:[...value.blank??[],channel]}:{}),
      error:withReason(value.error,PREVIEW_FAILED,!url||unread.has(`${id}\u0000screen`)&&!value.channels.every(item=>hasPreview(value,item.id)))}));
  }
  /** Reads the images of the cards in view, a few at a time; a card that left the view before its turn is passed over. */
  function readCards(){
    for(const id of cards){if(cardsRead>=CARDS_AT_ONCE)return;
      const field=fieldOf(id),channel=field&&listChannel(field);if(!field||!channel||(recorded()?listImage(field,channel):field.listImages?.[channel])||reading.has(`${id}\u0000card`)||unread.has(`${id}\u0000card`))continue;
      cardsRead++;void readCard(id,channel).finally(()=>{cardsRead--;readCards();});}
  }
  type RunStep=WorkspaceRun["steps"][number];
  /** Reads the results of a run's finished steps as candidates while it goes on (#317 A2): each time the run is read,
   * the steps finished since are read, the fields on screen first, at most READ_LIMIT at a time, and shown at once.
   * Nothing is read twice; `settle` reads what is left once the run has ended and gives each candidate its final state. */
  function resultReader(signatures?:Map<string,string>,records?:ReadonlyMap<string,string>){
    const known=new Map<string,Promise<void>>(),queue:Array<{step:RunStep;run:WorkspaceRun;settle:(error?:unknown)=>void}>=[];let active=0;
    const keyOf=(step:RunStep)=>`${step.field_id}\u0000${step.target}\u0000${step.revision_id}`;
    function store(step:RunStep,run:WorkspaceRun,result:SavedResult){
      const values={...candidateStore.get(step.field_id)};
      // A child from an earlier run does not stay beside the new parent it was not detected in.
      for(const child of childTargets[step.target]??[])if(values[child]&&values[child]!.runId!==run.id)delete values[child];
      values[step.target]={result,recipe:step.recipe!,settingsFingerprint:signatures?.get(step.field_id)??candidateSignature(step.field_id),runId:run.id,runState:run.state,backgroundPending:step.background_pending,record:records?.get(step.field_id)};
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
  function rememberRunAdoption(run:WorkspaceRun,own:(field:string)=>boolean=()=>true){for(const step of run.steps)if(own(step.field_id)){const previous=currentTargets.get(step.field_id)?.[step.target]&&inUse(step.field_id,step.target);if(previous&&previous.result.revision!==step.revision_id){history(step.field_id,step.target).undo.push(previous);history(step.field_id,step.target).redo=[];}}}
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
  /** `left`: the opening that asks for it was left; the one after it recovers the run. */
  async function recoverRun(left=()=>false){
    if(!state.data?.workspaceId||!("currentRun" in adapter))return;
    // The newest run of these settings. When it was adopted (for example the run of the fields that succeeded after
    // another failed), nothing is recovered: an older, failed run's candidates are not shown over adopted results.
    const latest=await adapter.currentRun(workspace(),specification.version);
    if(left())return;
    const underWay=!!latest&&["queued","running"].includes(latest.state);
    // Its images say from the first moment on that they are looked at.
    publish({looked:new Set(latest?.steps.map(step=>step.field_id)),...(underWay?{progress:{...state.progress,...fieldProgress(latest)},stages:fieldStages(latest,targetName)}:{})});
    if(!latest||!["queued","running","succeeded","failed","cancelled"].includes(latest.state))return;
    activeRunId=latest.id;activeTargets=new Set(latest.steps.map(step=>step.target));
    const reader=resultReader();
    // The workspace is open: a run can take many minutes, and images are chosen and the run is stopped meanwhile.
    if(underWay&&state.loading)publish({loading:false});
    following=underWay;
    try{const run=!underWay?latest:await adapter.waitWorkspaceRun(workspace(),latest.id,value=>{reader.offer(value);publish({operation:`保存した処理を再開中 · ${progressLine(value,shortName,targetName,Date.now()/1000)}`,progress:{...state.progress,...fieldProgress(value)},stages:fieldStages(value,targetName),long:longRun(value)});},attempt=>publish({operation:`接続：確認中 · 再試行 ${attempt}`}));following=false;await fetching;publish({progress:{...state.progress,...fieldProgress(run)},stages:{}});await readCandidates(run,undefined,reader);}
    finally{following=false;activeRunId=null;if(Object.keys(state.stages).length)publish({stages:{}});}
  }
  /** The correction of these outlines that is not adopted yet. Nuclei, nucleoli and nucleoplasm are made from one another,
   * so a field has one at a time for them, and one for its cells. */
  const waitingEdit=(field:string,target:ReviewTarget)=>state.edits.find(edit=>edit.state!=="kept"&&edit.field_id===field&&sameOutlines(edit.target??"",target));
  function assertNoEditWaits(field:string,target:ReviewTarget){if(waitingEdit(field,target))throw new Error("この視野の前の直しが待機中です。取り消すか、終わってから直してください。");}
  /** Corrections that this screen knows of and whose end it has not shown yet; `source`: what each corrects, for the undo.
   * `listed`: the API has been asked since it was accepted, so that one missing there has ended. */
  const known=new Map<string,{edit:Pick<WaitingEdit,"job_id"|"revision_id"|"corrected_revision_id"|"field_id"|"target">;source?:TargetResult;listed:boolean}>();
  let reader={},behind=false;
  /** Sends a correction and adopts it. One that the Web service holds back is let go of: the API adopts it, `followEdits` says
   * why it waits and shows it when it is there, and everything else goes on. */
  async function edited(field:string,target:ReviewTarget,source:TargetResult,send:(onJob:(job:Job)=>void)=>Promise<SavedResult>){
    let held:Job|undefined;
    try{const result=await send(job=>{if(heldBack(job)){held=job;throw new Error("");}});history(field,target).undo.push(source);history(field,target).redo=[];adopted(field,target,result,source.recipe);await refresh(workspace());}
    catch(error){if(!held)throw error;
      known.set(held.id,{edit:{job_id:held.id,revision_id:held.revision_id,corrected_revision_id:source.result.revision,field_id:field,target},source,listed:false});
      // The line at the field is there when the drawing goes.
      await Promise.race([followEdits(),pause(3000)]);}
  }
  /** Reads the corrections that wait, again and again as long as one does or the end of one is not shown yet. Asked again, for
   * a new one, it starts anew. Settles after the first reading. */
  function followEdits():Promise<void>{
    const place=state.data?.workspaceId,own=reader={},here=()=>!closed&&reader===own&&state.data?.workspaceId===place;let compared=false;
    if(!place||!("followEdits" in adapter))return Promise.resolve();
    return new Promise(read=>{void adapter.followEdits(place,async edits=>{
      if(!here())return false;
      for(const value of known.values())value.listed=true;
      for(const edit of edits)if(edit.state!=="kept"&&!known.has(edit.job_id)){const source=currentTargets.get(edit.field_id)?.[edit.target as ReviewTarget];
        known.set(edit.job_id,{edit,source:source?.result.revision===edit.corrected_revision_id?source:undefined,listed:true});}
      if(JSON.stringify(edits)!==JSON.stringify(state.edits))publish({edits});
      read();
      // What the service adopted while the workspace was being read is not in what was read.
      if(!compared){const same=await adapter.isSelectionCurrent(place);compared=true;if(!here())return false;behind||=!same;}
      showEnded();
      return known.size>0||behind;
    }).catch(()=>undefined/* the next opening, or the next look at this tab, reads them again */).finally(read);});
  }
  /** Reads the workspace again once a correction has ended and nothing else is under way, and says of one that is not there why.
   * Nobody asked for it: no button closes, and an action that comes meanwhile waits for it, as for a save of the design. */
  function showEnded(){
    if(state.busy||state.waiting||arranging||closed||!state.data?.workspaceId)return;
    const open=new Set(state.edits.filter(edit=>edit.state!=="kept").map(edit=>edit.job_id)),ended=[...known.values()].filter(({edit,listed})=>listed&&!open.has(edit.job_id)).map(value=>value.edit);
    if(!ended.length&&!behind)return;
    const shown=(async()=>{
      await fetching;await refresh(workspace());behind=false;
      const lost:string[]=[];
      for(const edit of ended){
        known.delete(edit.job_id);
        const now=currentTargets.get(edit.field_id)?.[edit.target as ReviewTarget];
        if(now?.result.revision===edit.revision_id||state.edits.some(value=>value.job_id===edit.job_id))continue;
        const failure=await adapter.editFailure(workspace(),edit);
        if(failure)lost.push(`${shortName(edit.field_id)}：${message(failure)}`);
        else if(now&&now.result.revision!==edit.corrected_revision_id)lost.push(`${shortName(edit.field_id)}：待っていた直しは使っていません。待つ間に、別の輪郭が採用されました。`);
      }
      if(lost.length)publish({error:[state.error,...lost].filter(Boolean).join("\n")});
    })();arranging=shown;
    // Read again by the next reading of the corrections where this one failed.
    shown.then(()=>{arranging=null;publish({});saveDeferredRequest();},()=>{arranging=null;publish({});});
  }
  /** The header's name of a field: the part that differs, so the line stays readable (#326 U09, U16). */
  const shortName=(id:string)=>{const known=index();known.short??=shortFieldNames(known.fields);return known.short.get(id)??fieldName(id);};
  const fieldName=(id:string)=>fieldOf(id)?.label||"視野";
  const targetName=(value:string)=>labels[value as keyof typeof labels]??value;
  const progressOf=(ids:readonly string[],value:FieldProgress)=>({...state.progress,...Object.fromEntries(ids.map(id=>[id,value]))});
  /** Starts a run for the fields and follows it per field; a lost connection while following is retried, not failed. */
  async function followRun(target:ReviewTarget,ids:string[],preview:boolean,signatures:Map<string,string>){
    // What is adopted of the fields is part of the key: once one of them is adopted or excluded, the same fields and settings
    // start a new run instead of reading back the one made before, which can no longer be adopted.
    const key=fingerprint({workspace:workspace(),version:specification.version,stains:state.assignments.version,target,purpose:preview?"preview":"measurement",fields:ids.map(id=>({id,record:adoptionRecord(id),signature:candidateSignature(id)}))});
    if(!runRequests.has(key))runRequests.set(key,crypto.randomUUID());
    const created=await adapter.startWorkspaceRun(workspace(),{request_id:runRequests.get(key)!,spec_version:specification.version,target,field_ids:ids,purpose:preview?"preview":"measurement"});
    detectionStarted();if(state.startingDetection)publish({startingDetection:false});activeRunId=created.id;activeTargets=new Set(created.steps.map(step=>step.target));if(interrupted&&background)interruptDetection();
    // 実行を中止 can be pressed before the service has made the run, which it could not end then.
    if(stops!==pressedBefore)void adapter.cancelWorkspaceRun(workspace(),created.id).catch(error=>publish({error:message(error)}));
    publish({progress:{...state.progress,...fieldProgress(created)},stages:fieldStages(created,targetName)});
    // Each reading of the run shows what it finished since, field by field (#317 A2).
    const reader=resultReader(signatures,new Map(created.steps.map(step=>[step.field_id,adoptionRecord(step.field_id)])));reader.offer(created);
    const run=await adapter.waitWorkspaceRun(workspace(),created.id,value=>{reader.offer(value);publish({operation:progressLine(value,shortName,targetName,Date.now()/1000),progress:{...state.progress,...fieldProgress(value)},stages:fieldStages(value,targetName),long:longRun(value)});},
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
      // Images that failed for the same reason share one line.
      const failure=()=>{const lines=new Map<string,Set<string>>();
        for(const step of run.steps)if(step.error){const why=unstained(step.field_id)?NUCLEAR_STAIN_MISSING:errorCodeMessage(step.error);lines.set(why,(lines.get(why)??new Set()).add(step.field_id));}
        return [...lines].map(([why,ids])=>`${[...ids].map(fieldName).join("、")}：${why}`).join("\n");};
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
        const kept=await acceptOthers(run.id);rememberRunAdoption(run,id=>!kept.has(id));for(const id of adopted)dropCandidates(id,target);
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
  /** What the list of all images calls the stain that an image shows in a channel (ConnectedWorkspace: the service's list). */
  let nameInAll=(_field:string,channel:string)=>channel;
  /** An answer names the channels of the image that it was made for. What it compares is asked of all images. */
  function askedOfAll<T>(value:T,field:string|undefined):T{
    if(!field||!value||typeof value!=="object")return value;
    if(Array.isArray(value))return value.map(item=>askedOfAll(item,field)) as T;
    return Object.fromEntries(Object.entries(value).map(([key,own])=>[key,key==="channel"&&typeof own==="string"?nameInAll(field,own):askedOfAll(own,field)])) as T;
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
    const said=proposal.draft as ValidatedProposal["draft"] & {background?:{mode:RuntimeSettings["background"]}|null;gfp_selection?:{channel:string;unit:"nucleus"|"cell_roi";method:"manual"|"batch_otsu"|"negative_control";threshold:number|null;values:"raw"|"corrected";keep:"positive"|"negative";percentile:number}|null};
    const draft={...said,metrics:askedOfAll(said.metrics,selectedField),statistics:askedOfAll(said.statistics,selectedField),figures:askedOfAll(said.figures,selectedField),additional_analyses:askedOfAll(said.additional_analyses,selectedField),gfp_selection:askedOfAll(said.gfp_selection,selectedField)},metrics=hasImages?draft.metrics:draft.metrics.filter(value=>value.channel===null), first=metrics[0], firstFigure=draft.figures.find(value=>hasImages||value.channel===null);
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
    const prior:Record<string,unknown>=specification.spec??{},written:Record<string,unknown>=next.spec;
    beforeFigure=null;beforeProposal={settings:state.settings,processing:state.processing,specification:structuredClone(specification),roles:rolesBefore,
      changed:["requested_metric",...Object.keys(written).filter(key=>fingerprint(written[key]??null)!==fingerprint(prior[key]??null))]};rolesBefore=null;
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
  /** The saved design, read before any image: it says which field comes first, and which two a two-group design opens on. */
  async function openingDesign(id?:string):Promise<ExperimentDesign|null>{
    try{const workspaceId=id??await newestWorkspaceId();return workspaceId?(await readSpecification(workspaceId)).spec?.experiment??null:null;}
    catch{return null;}
  }
  /** The rows of images that never became one (selection rows without a field). */
  function unreadImages(entries:readonly SelectionEntry[]):UnreadImage[]{
    return entries.filter(entry=>!entry.field_id&&!entry.exclusion_reason).map(entry=>({entry:entry.id,names:entry.intake?.names??[]}));
  }
  async function reloadSaved(){await refresh(workspace(),true);
    // What was refused can be saved now. Of a deletion there is nothing to be kept.
    if(state.drawings.length)publish({drawings:state.drawings.flatMap(one=>one.state!=="refused"?[one]:one.operation==="delete"?[]:[one.reload?{...one,reload:false,reason:""}:one])});void followEdits();await recoverRun();}
  /** Whether a correction is one request that is answered with all that it changes (K13-3); else it is a job, as before. */
  const oneRequest=()=>state.data?.corrections===true&&!recorded(),oneOf=(field:string)=>oneRequest()?field:"";
  /** Shows what the service has just adopted for a field, from its answer: only this field changes, and nothing is read again. */
  async function showAdopted(field:string,made:RuntimeTargets,complete=true){
    const targets:RuntimeTargets=stillAdopted({...currentTargets.get(field),...made},adapter.selection(),field),used=targets.nuclei?.recipe.defining_channel_id;
    for(const {result} of Object.values(made))keep(`${result.revision}\u0000${field}`,Promise.resolve(result));
    currentTargets.set(field,targets);
    changeFields(new Set([field]),value=>({...value,nuclearChannelId:value.channels.some(channel=>channel.id===used)?used:undefined,results:Object.fromEntries(Object.entries(targets).map(([key,value])=>[key,value!.result]))}));
    // A result that the screen did not have whole.
    if(!complete)await refresh(workspace()).catch(error=>publish({error:message(error)}));
  }
  /** Sends what names the saved state on screen. Where that changed by nothing but corrections that waited and that the service has adopted
   * since, it is read again and the change is sent for it; any other change is said, whoever made it. */
  async function overSaved<T>(send:()=>Promise<T>):Promise<T>{
    try{return await send();}catch(error){if(!known.size||!contentChanged(error))throw said(error);}
    await checkCurrent();try{return await send();}catch(error){throw said(error);}
  }
  /** What is in use of a region, with what is made from it: an undo gives back all that was there. */
  function inUse(field:string,target:ReviewTarget):Earlier{
    const own=currentTargets.get(field)??{},made=Object.fromEntries((childTargets[target]??[]).flatMap(child=>own[child]?[[child,own[child]]]:[]));
    return {...bound(field,target),made};
  }
  async function correctNow(field:string,target:ReviewTarget,expectedRevision:string,change:()=>CorrectionChange){
    const sent=change();bound(field,target,expectedRevision);let source=inUse(field,target);
    publish({changing:{target,ids:sent.operation==="exclude"?[]:sent.ids,outlines:sent.polygon.length?[sent.polygon as Point[]]:[]}});
    const {made,complete}=await overSaved(()=>{bound(field,target,expectedRevision);source=inUse(field,target);
      return adapter.correctRegions(source.result,source.recipe,sent,state.assignments.version,Object.fromEntries(Object.entries(currentTargets.get(field)!).map(([key,value])=>[key,value!.result])));});
    const past=history(field,target);past.undo.push(source);past.redo=[];
    await showAdopted(field,Object.fromEntries(made.map(({target,result,recipe})=>[target,{result,recipe}])),complete);
  }
  // What was drawn is let go of at once: the image is free for the next one, and for another image. All that waits is saved as one operation, one
  // after the other, so that nothing begins between two of them on outlines that are about to change.
  let drawnBefore=0,savingDrawings=false;
  const drawingIs=(id:number,change:Partial<SentDrawing>|null)=>publish({drawings:state.drawings.flatMap(one=>one.id!==id?[one]:change?[{...one,...change}]:[])});
  // Why one was refused stands at the drawing, not in the line of the page.
  const refuse=(id:number,error:unknown)=>drawingIs(id,{state:"refused",...whyRefused(error,message(error))});
  // An undo or a redo that is refused is said there: nothing of it is kept, nor of the steps after it.
  const steps=new Map<number,{done:()=>void;failed:(error:unknown)=>void}>();
  function endSteps(error?:unknown,only?:number){
    const ended=state.drawings.filter(one=>isStep(one.operation)&&(only===undefined||one.id===only));
    publish({drawings:state.drawings.filter(one=>!ended.includes(one)),...(error===undefined?{}:{error:message(error)})});
    for(const {id} of ended){const step=steps.get(id);steps.delete(id);if(error===undefined)step?.done();else step?.failed(error);}
  }
  /** What is left to go back or forth, after the steps that wait. */
  function stepsLeft(field:string,target:ReviewTarget){
    const stack=history(field,target),waiting=(kind:"undo"|"redo")=>state.drawings.filter(one=>one.operation===kind&&one.field===field&&one.target===target).length,back=waiting("undo")-waiting("redo");
    return {undo:stack.undo.length-back,redo:stack.redo.length+back};
  }
  function step(field:string,target:ReviewTarget,operation:"undo"|"redo"){
    if(stepsLeft(field,target)[operation]<1)return Promise.resolve();
    const id=++drawnBefore;publish({drawings:[...state.drawings,{operation,polygon:[],merged:[],on:{},id,ids:[],field,target,state:"waiting",reason:"",reload:false}]});
    const ended=new Promise<void>((done,failed)=>{steps.set(id,{done,failed});});void saveDrawings();return ended;
  }
  const nextDrawing=()=>state.drawings.find(one=>one.state==="waiting");
  async function saveDrawings(){
    if(savingDrawings)return;savingDrawings=true;
    try{
      while(nextDrawing()&&!closed){
        // Another action that was started before goes first.
        while(state.busy&&!detectionRunning&&!closed)await pause(60);
        if(closed||!nextDrawing())return;
        try{await exclusive("領域を保存・再測定中",async()=>{for(let own=nextDrawing();own;own=nextDrawing()){
          const back=isStep(own.operation);publish({correcting:own.field,changing:null,operation:!back?"領域を保存・再測定中":own.operation==="undo"?"前の版に戻しています":"次の版を採用しています"});drawingIs(own.id,{state:"saving"});
          try{await saveDrawn(own);if(back)endSteps(undefined,own.id);else drawingIs(own.id,null);}catch(error){if(back)endSteps(error);else refuse(own.id,error);}}},undefined,nextDrawing()!.field);}
        catch(error){publish({error:""});for(const {id} of state.drawings.filter(one=>one.state!=="refused"&&!isStep(one.operation)))refuse(id,error);if(state.drawings.some(one=>isStep(one.operation)))endSteps(error);}
      }
    }finally{savingDrawings=false;}
  }
  async function saveDrawn({field,target,operation,ids,polygon,region,merged,on}:RuntimeSnapshot["drawings"][number]){
    assertNoEditWaits(field,target);if(isStep(operation))return travelNow(field,target,operation);
    const now=bound(field,target);
    // The outlines of an image that left the screen long ago were given back.
    if(isPartial(now.result))currentTargets.set(field,{...currentTargets.get(field),[target]:{...now,result:await resultOf(now.result.revision,field,now.recipe)}});
    if(!sameOutlinesOn(on,bound(field,target,now.result.revision).result.masks.regions))throw new Error("直す領域が、別の輪郭に変わっています。");
    await correctNow(field,target,now.result.revision,()=>operation==="delete"?{operation,ids,polygon:[]}:drawnChange(operation,polygon,region,merged));
  }
  /** The earlier or later result is at hand: adopting it is the one request. */
  async function travelNow(field:string,target:ReviewTarget,direction:"undo"|"redo"){
    const stack=history(field,target),destination=stack[direction].at(-1);if(!destination)return;
    const previous=inUse(field,target),wanted=Object.entries({[target]:destination,...destination.made}).map(async([key,{result,recipe}])=>[key,{result:await resultOf(result.revision,field,recipe),recipe}] as const);
    const back:RuntimeTargets=Object.fromEntries(await Promise.all(wanted));
    publish({changing:{target,...outlineChange(previous.result.masks.regions,back[target]!.result.masks.regions)}});
    await overSaved(()=>{bound(field,target,previous.result.revision);
      return adapter.adoptHeld(workspace(),back[target]!.result,Object.fromEntries([target,...childTargets[target]??[]].map(key=>[key,back[key as ReviewTarget]?.result.revision])));});
    stack[direction].pop();stack[direction==="undo"?"redo":"undo"].push(previous);await showAdopted(field,back);
  }
  async function travel(field:string,target:ReviewTarget,direction:"undo"|"redo"){if(oneRequest()){assertNoEditWaits(field,target);return step(field,target,direction);}
    return exclusive(direction==="undo"?"前の版に戻しています":"次の版を採用しています",async()=>{assertNoEditWaits(field,target);await checkCurrent();const stack=history(field,target),destination=stack[direction].at(-1);if(!destination)return;const previous=bound(field,target),result=await adapter.selectRevision(workspace(),destination.result.revision,field);stack[direction].pop();stack[direction==="undo"?"redo":"undo"].push(previous);adopted(field,target,result,destination.recipe);await refresh(workspace());});}
  const runtime={
    adapter,subscribe(listener:()=>void){listeners.add(listener);return()=>{listeners.delete(listener);};},getSnapshot:()=>state,
    async load(id?:string){closed=false;opened=id;warmedAt=0;
      // Another opening may start, or the screen may close, while this one reads: only the last one goes on and reports. One
      // left behind has no workspace to work on, and would say that the opening was over: what waits for it would start.
      const own=++loads,left=()=>closed||own!==loads;
      // Another workspace: the answers held for the previous one are neither applied nor continued here.
      if(id!==state.data?.workspaceId){answers.clear();lastApplicable=null;requestedChoice=undefined;savingMeasure=null;known.clear();behind=false;}
      publish({busy:true,loading:true,error:"",operation:"画像と保存結果を読み込み中",long:false,...(id!==state.data?.workspaceId?{assignmentSuggestions:[],edits:[],drawings:[],looked:null}:{})});
      if(savingMeasure)await measureSaved();
      // What is shown first loads first: a two-group design opens side by side on the first run's field
      // of each group (V-01), both together; any other design on its first field. The others follow.
      try{const design=await openingDesign(id),pair=openingPair(design),opening=pair.length>1?pair:undefined;await refresh(id,true,opening?undefined:1,opening,design);if(state.data?.workspaceId)publish({messages:await readMessages(state.data.workspaceId)});}catch(error){if(left())return;publish({busy:false,loading:false,operation:"",long:false,error:message(error)});throw error;}
      if(left())return;
      try{
        if(registered.size>(state.data?.fields.length??0)){publish({operation:"残りの視野を読み込み中"});await painted();await refresh(workspace());if(left())return;}definitionOpen=!specification.spec&&definitionUntouched();proposeDefinition();void followEdits();await recoverRun(left);}catch(error){if(left())return;publish({error:message(error)});throw error;}finally{if(!left()){publish({busy:false,loading:false,operation:"",long:false});saveDeferredRequest();}}},
    /** Reads the saved state again; if the first reading failed, that one. */
    reload(){return state.data?exclusive("保存結果を再読み込み中",reloadSaved):runtime.load(opened);},
    /** Reads the workspace again when another tab changed its images, stains or settings since; says whether it did. It never
     * interrupts: with an operation running, the next look finds the change. */
    async lookAgain():Promise<boolean>{
      const id=state.data?.workspaceId,free=()=>!state.busy&&!savingMeasure&&!closed&&state.data?.workspaceId===id;
      if(!id||!free())return false;
      const version=state.assignments.version,saved=specification.version,adopted=adapter.selection?.()?.version;
      const [same,assignments,recorded]=await Promise.all([adapter.isSelectionCurrent(id),adapter.getChannelAssignments(id),readSpecification(id)]);
      // What this tab saved meanwhile is no change of another one.
      if(!free()||state.assignments.version!==version||specification.version!==saved||adapter.selection?.()?.version!==adopted||same&&assignments.version===version&&recorded.version===saved)return false;
      await exclusive("保存結果を再読み込み中",reloadSaved);return true;
    },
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
    /** Hide the last message (used for demo notices, which need no reload). */
    dismissError(){setupFailed="";if(state.error)publish({error:""});},
    /** Something that was asked for, or that the screen saves of the images, is not done yet, and would not be done without this page. A detection
     * behind the work, one that is followed since the opening, and an opening are none: the service goes on with them, or they can be left. */
    unfinished():boolean{return going>0||!!state.waiting||state.drawings.length>0;},
    /** What one press begins is one thing until its end, also between its steps. */
    together<T>(task:()=>Promise<T>){return counted(task);},
    /** The screen is closed. A measure that waits for the end of a detection is saved now. */
    leave(){if(!requestDeferred||state.loading)return;requestDeferred=false;void (detectionStart??Promise.resolve()).then(saveMeasure);},
    resume(){closed=false;},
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
      while(state.loading||(state.busy&&!state.data?.workspaceId))await pause(60);
      return state.data?.workspaceId||runtime.ensureWorkspace(title);
    },
    /** Shows the images that an import has registered, beside a detection that runs. While another operation is under way it
     * waits: that one must not lose its place. The engine is asked for with the first of them (#317 SP-10). */
    takeFields(){
      fieldsWanted=true;
      return taking??=(async()=>{
        publish({arriving:true});
        for(let tries=0;fieldsWanted&&!closed&&state.data?.workspaceId;){
          // A detection saves its conditions as it starts; from then on it changes nothing that is read here. What the researcher saves
          // beside it does (the design, which images are left out): that is written first, and then read.
          if(refreshing||arranging||state.loading||state.busy&&!following&&(!runtime.detecting||!activeRunId)){await pause(60);continue;}
          fieldsWanted=false;
          // The stains of the first images settle what a nucleolus is, unless something has settled it before.
          if(!registered.size&&definitionUntouched())definitionOpen=true;
          if(Date.now()-warmedAt>WARM_AGAIN_MS){warmedAt=Date.now();warmEngine();}
          let problem:unknown=null;
          await (fetching=refresh(workspace()).then(proposeDefinition,error=>{problem=error;}));fetching=null;
          if(problem===null)tries=0;
          else if(++tries<4){fieldsWanted=true;await pause(1000*2**(tries-1));}
          else publish({error:message(problem)});
        }
      })().finally(()=>{taking=null;publish({arriving:false});});
    },
    ensureWorkspace(title?:string){return exclusive("ワークスペースを準備中",async()=>{if(state.data?.workspaceId)return state.data.workspaceId;const created=await adapter.create(title||dependencies.title);replaceData({...emptyData(),workspaceId:created.id,title:created.title});return created.id;});},
    saveResultDraft(draft:{statistics?:unknown;figure?:unknown;additional_analyses?:unknown[];figure_proposals?:unknown[]}){return exclusive("統計・図の条件を保存中",async()=>{await checkCurrent();const spec={...currentSpecification(specification.spec?.target??state.activeTarget),...draft};specification=await writeSpecification(workspace(),{version:specification.version,spec});specificationDirty=false;publish({});return specification.spec;});},
    saveBackgrounds(backgrounds:Record<string,Record<string,{polygon:Point[];confirmed:true}>>,confirmed_channel_ids:string[]){return exclusive("背景領域を保存中",async()=>{await checkCurrent();publish({settings:{...state.settings,background:"confirmed_roi"}});specificationDirty=true;specification={...specification,spec:{...(specification.spec??{channel_assignment_version:state.assignments.version,target:state.activeTarget,settings:state.settings,processing:state.processing,measurement:null}),backgrounds,confirmed_channel_ids}};await persistSpecification(state.activeTarget);publish({});});},
    saveSelection(selection:unknown){return exclusive("対象選択を保存中",async()=>{await checkCurrent();await persistSpecification(specification.spec?.target??state.activeTarget);specification=await writeSpecification(workspace(),{version:specification.version,spec:{...specification.spec!,selection}});publish({});});},
    resultRecipe(field:string,target:ReviewTarget){return currentTargets.get(field)?.[target]?.recipe;},
    /** The recipe of what the image shows: the candidate's while there is one, else the adopted result's. */
    shownRecipe(field:string,target:ReviewTarget){return (candidate(field,target)??currentTargets.get(field)?.[target])?.recipe;},canUndo(field:string,target:ReviewTarget){return history(field,target).undo.length>0;},canRedo(field:string,target:ReviewTarget){return history(field,target).redo.length>0;},stop(){stopped=true;++stops;if(activeRunId)void adapter.cancelWorkspaceRun(workspace(),activeRunId).catch(error=>publish({error:message(error)}));},
    /** Forgets the images that an earlier version could not read. */
    forgetUnread(){return exclusive("記録を消しています",async()=>{await checkCurrent();await adapter.removeImports(workspace(),state.unread.map(({entry})=>entry));await refresh(workspace());});},
    /** The saved experiment design (groups, runs, samples), or null. */
    experiment(){return specification.spec?.experiment??null;},
    /** Hash of the saved stratified design, as the API names it (cohort requests carry it). */
    experimentSha256(){return specification.experiment_sha256??null;},
    /** Saves the experiment design; it never runs, adopts or changes measurements. */
    saveExperiment(experiment:ExperimentDesign){return arrange("実験デザインを保存中",async()=>{await checkCurrent();await writeDesign(experiment);publish({});});},
    /** The experiment design is being saved beside the detection. */
    get arranging(){return arranging!==null;},
    /** The measure on screen is being saved: what calculates by itself with the saved settings waits for it. */
    get saving(){return savingMeasure!==null;},
    /** The measure the image screen shows (#317 B6): the one asked for last, saved with the analysis settings. */
    namesInAll(name:(field:string,channel:string)=>string){nameInAll=name;},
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
    /** For an image and those that are stained alike, or for it alone; for the images that are named; without any, for all. */
    saveAssignments(assignments:ChannelAssignment[],of?:string|string[],alone=false){interruptDetection();return exclusive("染色設定を保存中",()=>storeAssignments(assignments,typeof of==="string"?alone?[of]:stainedAlike(of):of));},
    /** How many images have the stains of this one, itself among them. */
    stainedAlike(fieldId:string){return registered.has(fieldId)?stainedAlike(fieldId).length:1;},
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
    /** What new images settle is being saved, and nothing else runs: actions stay available and wait for it. */
    get settingUp(){return state.busy&&!asking?settingUp?.saves??null:null;},
    /** The field has an adopted analysis, or candidates of another region, which nothing measures again by itself. Nuclei
     * candidates are not counted: they are detected again when their stain changes. */
    hasAnalysis(field:string){return Object.keys(currentTargets.get(field)??{}).length>0||OTHER_REGIONS.some(target=>!!candidate(field,target));},
    /** The nuclei of fields without a result may be detected by themselves (detectNuclei). */
    detectsNuclei(){return nucleiOnly();},
    /** Ends the detection after registration, whose images are about to be read in another way, as a change of their stains does. Resolved
     * once it has ended, in its turn among the actions that wait. */
    endDetection(){interruptDetection();return exclusive("読み方を変更中",async()=>undefined);},
    canDetectNuclei(field:string){try{nuclearChannel(field);return true;}catch{return false;}},
    /** Nuclear detection of newly registered fields (requirements IN-05, owner decision 2026-12-21): candidates on the
     * fields whose nuclear stain is settled, so outlines and each nucleus's values show as soon as a field is detected.
     * Nothing is adopted here; adopting stays the researcher's action (U05, L02). Returns the fields it ran on.
     * `recoloured`: images whose 核の色 a person changed. Their nuclei are found also while another region is worked on. */
    detectNuclei(ids:readonly string[],recoloured:ReadonlySet<string>=new Set()){
      const allowed=nucleiOnly();
      const ready=ids.filter(id=>{if(!allowed&&!recoloured.has(id))return false;const field=state.data?.fields.find(value=>value.id===id);return !!field&&!field.exclusionReason&&field.kind!=="reference"&&!currentTargets.get(id)?.nuclei&&!candidate(id,"nuclei")&&!!confirmedNuclear(id);});
      if(!ready.length)return Promise.resolve([] as string[]);
      // Images whose run lost another one go with them: the service uses again what it found, and one step adopts all.
      const broken=brokenRuns(),left=(state.data?.fields??[]).flatMap(({id})=>{const value=candidate(id,"nuclei");return value?.runId&&broken.has(value.runId)&&!currentTargets.get(id)?.nuclei?[id]:[];});
      publish({startingDetection:true});
      const run=exclusive(BACKGROUND_DETECTION,async()=>{interrupted=false;
        // Its turn may have come after another action, which measured some of them, or left them out: those are not made candidates again.
        const still=[...ready.filter(id=>!fieldOf(id)?.exclusionReason&&!currentTargets.get(id)?.nuclei&&!candidate(id,"nuclei")&&!!confirmedNuclear(id)),...left.filter(id=>!currentTargets.get(id)?.nuclei)];if(!still.length)return;
        try{await runInternal("nuclei",still,true);}catch(error){if(!interrupted)throw error;
          // Ended for other stains: no image says any more that it waits for this run.
          const progress={...state.progress};for(const id of still)if(["準備中","待機","検出中"].includes(progress[id]??""))delete progress[id];publish({progress});}}).then(()=>ready);
      // Told at once: until then it looked like an action that holds the others, and a press in that moment was lost.
      background=run;publish({});void run.catch(()=>undefined).finally(()=>{if(background===run)background=null;if(state.startingDetection)publish({startingDetection:false});});
      return run;
    },
    acceptCandidates(field:string,target:ReviewTarget){return exclusive("候補を採用中",()=>upToDate(target,async()=>{await checkCurrent();if(!await acceptPrepared(field,target))throw new Error("現在の条件に一致する候補がありません。");await refresh(workspace());}));},
    /** Measures and adopts the fields (one, a list, or every included field), as 「測定」 and 「必要な測定値を計算」 do. */
    run(target:ReviewTarget,fieldId?:FieldChoice){return exclusive(`${labels[target]}を解析中`,()=>runInternal(target,fieldId));},
    /** The candidates of `target` that one action adopts together, or null when there are none (#326 D4). */
    adoption:adoptionOf,
    /** 「N 視野の候補を採用」 (#326 D4): adopts the run's candidates, only from the researcher's action (U05, L02). */
    acceptRun(target:ReviewTarget){return exclusive("候補を採用中",()=>upToDate(target,async()=>{await checkCurrent();const value=adoptionOf(target);if(value?.state!=="ready")throw new Error("採用できる候補がありません。");
      // Accepting a server run reads the workspace again itself: a second read would only hold the comparison (#347).
      let unread=false;for(const id of value.fields){const prepared=candidate(id,target);if(!prepared)continue;if(!await acceptPrepared(id,target))throw new Error("現在の条件に一致する候補がありません。");unread=!prepared.runId;}
      if(unread)await refresh(workspace());}));},
    /** 「もう一度実行」 (#326 D4): new candidates on the run's fields that are still included, for a run that cannot be adopted. */
    rerun(target:ReviewTarget){return exclusive(`${labels[target]}を解析中`,async()=>{const value=adoptionOf(target);if(!value)throw new Error("採用できる候補がありません。");await runInternal(target,[...value.fields,...value.blocking],true);});},
    editMask(field:string,target:ReviewTarget,expectedRevision:string,operation:MaskOperation,polygon:Point[],region?:number,merged:number[]=[]){return exclusive("領域を保存・再測定中",async()=>{if(target==="nucleoplasm")throw new Error("核質は核と核小体から計算するため、直接編集できません。");assertNoEditWaits(field,target);if(oneRequest())return correctNow(field,target,expectedRevision,()=>drawnChange(operation,polygon,region,merged));await checkCurrent();const source=bound(field,target,expectedRevision);await edited(field,target,source,onJob=>adapter.editMask(workspace(),source.result,source.recipe,operation,polygon,region,merged,onJob));},undefined,oneOf(field));},
    correct(field:string,target:ReviewTarget,expectedRevision:string,kind:"delete"|"exclude",region:number){return exclusive("領域を更新中",async()=>{if(target==="nucleoplasm"&&kind==="delete")throw new Error("核質のマスクは直接変更できません。");assertNoEditWaits(field,target);if(oneRequest())return correctNow(field,target,expectedRevision,()=>({operation:kind,ids:[region],polygon:[],...(kind==="exclude"?{reason:EXCLUDED_BY_HAND}:{})}));await checkCurrent();const source=bound(field,target,expectedRevision);await edited(field,target,source,onJob=>adapter.correct(workspace(),source.result,kind,region,source.recipe,onJob));},undefined,oneOf(field));},
    /** Saves what was drawn, or a deletion, after those before it. It is in `drawings` until it is there, also when it is refused. */
    saveDrawing(field:string,target:ReviewTarget,drawing:Drawing){
      publish({drawings:[...state.drawings,{...drawing,id:++drawnBefore,ids:drawnIds(drawing),field,target,state:"waiting",reason:"",reload:false}]});void saveDrawings();},
    stepsLeft,dropDrawing(id:number){drawingIs(id,null);},
    /** Whether the numbers of an image are those of outlines that are being changed. */
    updating(field:string){return !oneRequest()?undefined:state.correcting===field||state.drawings.some(one=>one.field===field&&one.state!=="refused");},
    waitingEdit,
    /** The correction that was measured and kept, while what it corrects is still adopted: that of these outlines, else of those that are
     * made from one another with them. A correction of nuclei is kept because nucleoli were adopted, and nucleoli are then on screen. */
    keptEdit(field:string,target:ReviewTarget){
      const kept=state.edits.filter(edit=>edit.state==="kept"&&edit.field_id===field&&sameOutlines(edit.target??"",target)&&currentTargets.get(field)?.[edit.target as ReviewTarget]?.result.revision===edit.corrected_revision_id);
      return kept.findLast(edit=>edit.target===target)??kept.at(-1);},
    /** The correction that the image of these outlines draws: one that waits, or was kept. */
    drawnEdit(field:string,target:ReviewTarget){const edit=waitingEdit(field,target)??runtime.keptEdit(field,target);return edit?.target===target?edit:undefined;},
    /** Withdraws one correction that waits, or gives up one that was kept: whether it did. One that has ended just before is shown. */
    async withdrawEdit(edit:WaitingEdit){
      try{const cancelled=await adapter.cancelJob(edit.job_id);if(cancelled)known.delete(edit.job_id);await followEdits();return cancelled;}catch(error){publish({error:message(error)});return undefined;}},
    /** Adopts a correction that was kept; what was made from the old outlines is no longer adopted, as after any correction. */
    adoptEdit(edit:WaitingEdit){return exclusive("直した輪郭を採用中",async()=>{await checkCurrent();const target=edit.target as ReviewTarget,source=bound(edit.field_id,target,edit.corrected_revision_id),result=await adapter.selectRevision(workspace(),edit.revision_id,edit.field_id);
      history(edit.field_id,target).undo.push(source);history(edit.field_id,target).redo=[];adopted(edit.field_id,target,result,source.recipe);await refresh(workspace());void followEdits();});},
    undo(field:string,target:ReviewTarget){return travel(field,target,"undo");},redo(field:string,target:ReviewTarget){return travel(field,target,"redo");},
/** Saved at once, also while nuclei are detected: no outline depends on which images are left out (workspace_runs.same_for_fields). */
    excludeField(field:string|readonly string[],reason:string|null){return leaveOut(()=>[field].flat(),reason);},
    /** Whether nothing is known of an image but that it is there: no region of it is adopted, none could not be read, none waits to be adopted,
     * and none is being looked for. */
    withoutMeasurement,expectsOutlines,
    /** Leaves those of these images out that still have no measurement of any region, whatever another screen did meanwhile. */
    leaveOutUnmeasured(ids:readonly string[]){return leaveOut(()=>ids.filter(withoutMeasurement),NOT_MEASURED);},
    applyProposal,canUndoProposal:()=>beforeProposal!==null||beforeFigure!==null,
    undoProposal(){return exclusive("AIによる設定変更を戻しています",async()=>{await checkCurrent();
      // An answer that changed the figure alone takes back that alone: what was saved since stays.
      if(beforeFigure){const earlier=beforeFigure,now=currentSpecification(specification.spec?.target??state.activeTarget);
        specification=await writeSpecification(workspace(),{version:specification.version,spec:{...now,figure_presentation:earlier.presentation,figure:withComposition(now.figure,earlier)}});
        specificationDirty=false;beforeFigure=null;publish({});return;}
      if(!beforeProposal)return;const previous=beforeProposal;if(previous.roles)await takeBackRoles(previous.roles);
      const spec:Record<string,unknown>={...specification.spec},prior:Record<string,unknown>=previous.specification.spec??{};for(const key of previous.changed){if(key in prior)spec[key]=prior[key];else delete spec[key];}
      publish({settings:previous.settings,processing:previous.processing,activeTarget:previous.specification.spec?.target??"nuclei"});specificationDirty=true;specification={...specification,spec:spec as RuntimeSpecification["spec"]};requestedChoice=undefined;await persistSpecification(state.activeTarget);beforeProposal=null;candidateStore.clear();publish({});});},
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
    /** Saves what the names of the images settle (genellect/cytellect#337): the stains of images that have none yet, as
     * 染色対応 records them, then the experiment design with the runs and groups of the folders. It applies no AI settings
     * and runs nothing; the researcher changes either where it is shown. */
    applySetup(choice:AutomaticSetup){const run=(choice.design&&!choice.stains.length?arrange:exclusive<void>)("群と染色を保存中",async()=>{
      await checkCurrent();
      for(const {fieldIds,assignments,decided} of choice.stains)await storeAssignments(assignments,fieldIds,decided);
      if(choice.design)await writeDesign(choice.design);
      publish({});
    },"setup");
      const own={run,saves:choice.design?"design" as const:"stains" as const},ended=()=>{if(settingUp===own){settingUp=null;publish({});}};
      // Refused while another action runs, it is saved later (saveSetup): that is no error to read.
      settingUp=own;setupFailed="";publish({});run.then(ended,error=>{const said=message(error);setupFailed=said===BUSY?"":said;ended();});return run;},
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

/** `title`: the name of the analysis, if this workspace is a new one that already has a name. `begun`: it begins here, empty. */
export function useWorkspaceRuntime(initialWorkspaceId?:string,title?:string,begun=false){
  const [runtime]=useState(()=>createWorkspaceRuntime({title,begun}));
  const state=useSyncExternalStore(runtime.subscribe,runtime.getSnapshot,runtime.getSnapshot);
  useEffect(()=>{runtime.resume();return()=>{runtime.leave();runtime.dispose();};},[runtime]);
  useEffect(()=>{
    // Recording a newly created ID in the URL must not reload its live inputs,
    // settings or candidate masks. Actual route changes still restore saved data.
    const current=runtime.getSnapshot().data;
    if(current&&(current.workspaceId||undefined)===initialWorkspaceId)return;
    void runtime.load(initialWorkspaceId).catch(()=>{});
  },[runtime,initialWorkspaceId]);
  return {...state,...runtime,workspaceId:state.data?.workspaceId||undefined};
}
