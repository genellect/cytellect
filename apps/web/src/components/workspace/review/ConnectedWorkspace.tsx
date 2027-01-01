"use client";
import {isCellposeDetector} from "@/lib/workspace/cellpose-settings";
import {defaultNucleolarMarker,markerOf as markerIn,nclObjectDetector,nextNucleolarBasis,nucleolarBasis} from "@/lib/workspace/nucleolar-definition";
import {Fragment,Suspense,memo,useCallback,useContext,useEffect,useEffectEvent,useLayoutEffect,useMemo,useReducer,useRef,useState,useSyncExternalStore,type CSSProperties,type DragEvent,type ReactNode} from "react";
import {useSearchParams} from "next/navigation";
import {NUCLEAR_STAIN_MISSING,NUCLEAR_STAIN_REQUIRED,useWorkspaceRuntime,type RuntimeSettings} from "@/lib/workspace/use-workspace-runtime";
import {askedColour,channelIn,colourIn,colourOf,useColours,type ChosenStain} from "@/lib/workspace/use-colours";
import {RESULTS_FAILED,channelChoice,channelName,listChannel,listImage,throughTheSample,unreadRows,type ReviewField,type ReviewTarget} from "@/lib/workspace/review-preview";
import {metricChoice,metricForSubject,metricStructure,metricTarget,metricUsesChannel,nucleusPositivity,withReading} from "@/lib/workspace/metric-catalog";
import {MetricSelect} from "./MetricSelect";
import {SubjectMetricSelect} from "./SubjectMetricSelect";
import {NucleolarStressList} from "./NucleolarStressList";
import {rowVariants,type ThemeRow} from "@/lib/workspace/research-themes";
import {primaryOutcome,samePrimary,type PrimaryOutcome} from "@/lib/workspace/primary-outcome";
import type {ChannelAssignment,CompartmentSummaryFile,CompartmentSummaryRow,MeasurementRow,GfpGateResult,Recipe,SavedResult,RevisionRecord} from "@/lib/workspace/api-adapter";
import {useNarrow} from "@/lib/use-narrow";
import {AI_LIMIT_CODES,API_CONFIGURED,ApiError,CLOUD_MODE,errorCodeMessage,errorMessage,request} from "@/lib/api";
import {afterAiRequest} from "@/lib/cloud-account";
import {SESSION_ENDED} from "@/lib/cloud-messages";
import {sessionTrouble} from "@/lib/web-session";
import {SignedIn} from "@/lib/web-account";
import {activateShowcase,closestExample,isShowcaseNotice,loadShowcaseExtras,type ProposalExample,type RecordedStatistic,type ShowcaseDataset,type ShowcaseScene} from "@/lib/showcase";
import {droppedFiles,FOLDER_UNREADABLE,NO_IMAGES,type Dropped} from "@/lib/workspace/dropped-files";
import {AtLimitIcon,ReviewImageCanvas,type ReviewImageViewport} from "./ReviewImageCanvas";
import type {components} from "@/lib/generated";
import type {Point} from "@/lib/types";
import {ConnectedBackground,type WorkspaceBackgrounds} from "./ConnectedBackground";
import {ConnectedGfp,type WorkspaceGfpFilter} from "./ConnectedGfp";
import {ConnectedResults} from "./ConnectedResults";
import {ExperimentSetup,type AddTarget} from "./ExperimentSetup";
import {adoptedNuclei} from "@/lib/workspace/experiment-summary";
import {isPartial,regionCount} from "@/lib/workspace/result-regions";
import {atLimitMark,limitText} from "@/lib/workspace/saturation";
import {CardsInView,FieldImage} from "./FieldImage";
import {MeasurementTable,regionColumn,shownRegionValue} from "./MeasurementTable";
import {ConnectedNucleusTable,useNucleusTables,type NucleusTableSource} from "./NucleusTable";
import {nucleusTableView} from "./nucleus-table-model";
import {nucleolarSummary,nucleusMeasure,requestedMetric,requestLabel,type RequestedMetric} from "@/lib/workspace/requested-metric";
import type {RequestedValues} from "./RequestedStrip";
import {ConnectedPartition} from "./ConnectedPartition";
import {ConnectedChannelGate} from "./ConnectedChannelGate";
import {NUCLEOLUS_CONTEXT} from "@/lib/workspace/context-pick";
import {correctable,corrections} from "./one-request";
import {channelGateRequest,decisionAgain,recordedChannelGate,type ChannelGateFilter,type ChannelGateResult} from "@/lib/workspace/channel-gate";
import {PARTITION_DIRECTION,colorByChoices,gateLegendItems,gateStates,nextComparison,shownColorBy,tableHeading,type ColorBy,type GateStatus,type NextComparison} from "@/lib/workspace/color-by";
import type {RegionClassification} from "./ReviewImageCanvas";
import type {NucleusTableGate} from "./nucleus-table-model";
import {NextStep,TableHeading,Updating,type ColorView,type NextAction} from "./ColorView";
import {AssistantPanel,messageVersion} from "./AssistantPanel";
import {CandidateAdoptionActions,type AdoptionAction} from "./CandidateAdoption";
import {ImageFacts} from "./ImageFacts";
import {NuclearPicker} from "./NuclearPicker";
import {unusedMarks,unusedText} from "@/lib/workspace/assignment-suggestions";
import {standsBehind} from "@/lib/workspace/channel-assignments";
import {automaticSetup,placedBy,rearranged,rolesOf,rolesSaved,takenAs,undecidedNuclei,type NuclearItem,type SetupField} from "@/lib/workspace/automatic-setup";
import type {AcquisitionOverview} from "@/lib/workspace/acquisition";
import {Elapsed} from "./Elapsed";
import {GOES_ON,LONG_WAIT,waitingInFull} from "@/lib/cloud-messages";
import {editsLine} from "@/lib/workspace/waiting-edits";
import {WaitingEditLine} from "./WaitingEditLine";
import {blockedSend,fitComposer,heldSend,opensWorkspace,sendsText} from "./composer";
import {shortFieldNames} from "@/lib/workspace/field-names";
import {enclosedRegions,enclosingOutline,outerRings} from "@/lib/workspace/context-pick";
import {EmptyStart,NotOpened} from "./EmptyStart";
import {ImportReport,reported} from "../imports/ImportReport";
import {heldImport,imagesUnderWay,underWay} from "@/lib/workspace/imports";
import {planOf} from "@/lib/workspace/import-plan";
import {useImports} from "@/lib/workspace/use-imports";
import {putAway,savedTold,saveTold,type Told} from "@/lib/workspace/import-report";
import {addedTo,byNames,noted,savedPlaces,savePlaces,toPlace,unattended,withPlaced,type Places} from "@/lib/workspace/import-places";
import {axisNote,choiceOf,type ReadingChoice} from "@/lib/flow/image-reading";
import type {IntakeTarget} from "@/lib/workspace/api-adapter";
import type {ReasonPlace} from "@/lib/workspace/assistant-reasons";
import {ConnectionNotice,useLocalConnection} from "./ConnectionNotice";
import {PairStage,pairDisplayText,pairRuns,type Historical,type PairDisplay} from "./PairStage";
import {apart,followingLine,progressText} from "@/lib/workspace/run-progress";
import {assignFields,fieldsIn,orderedFields,withRunPreparation,type ExperimentDesign} from "@/lib/workspace/experiment-design";
import {centre,densestPoint,imageStageLayout} from "./image-stage-layout";
import {emptyMetadata} from "./connected-results-model";
import {experimentSetupShown,initialPanelState,panelReducer} from "./panel-state";
import {compositeLayers,overlayChannels,shownStains} from "./composite-layers";
import styles from "./connected-workspace.module.css";
import {DemoBadge,DemoGuide,SceneIntro,SceneIntroButton,SceneSwitcher,SideCredit,DOWNLOAD_HREF,LiveStatus,ProposalExamples,ShowcaseContext,UploadDialog,useSceneIntro,useShowcaseUi,type DemoStep,type ShowcaseUi} from "./showcase-ui";
import showcaseStyles from "./showcase.module.css";
import {AccountIndicator,AI_SCOPE,CloudNotices,CloudPhase,GpuStatus,useCloudAccount} from "../CloudAccount";
import {AiProvider,AiSettings,AiAvailabilityHint,useAi} from "../AiSettings";
import {firstRunGoal,markProposalScopeSeen,proposalScopeSeen,setIncludePreviews} from "@/lib/workspace/ai-settings";
import {AccountLink,Brand} from "../entry/Parts";
import {ContactLink} from "./ContactLink";
import {SampleCredit} from "./SampleCredit";
import {sampleOf} from "@/lib/sample-images";
import {GeneratedContentReportLink} from "./GeneratedContentReportLink";
import {gateKey,recordedGateMatches} from "./result-choice";

type Mode="experiment"|"image"|"statistics"|"figure";
/** A field's pixel size as part of what its table shows. */
const pixelKey=(field?:ReviewField)=>field?.pixelSizeUm?`:${field.pixelSizeUm.x}x${field.pixelSizeUm.y}`:"";
const targets:Record<ReviewTarget,string>={nuclei:"核",nucleoli:"核小体",nucleoplasm:"核質",cell:"細胞ROI"};
type Channel=Parameters<typeof channelName>[0];
/** What a channel is called; its id is added only when another channel is called the same. */
function channelLabel(ch:Channel,all:readonly Channel[]){
  const name=channelName(ch);return all.filter(other=>channelName(other)===name).length>1?`${name} · ${ch.id}`:name;
}
type Runtime=ReturnType<typeof useWorkspaceRuntime>;
const paths={stop:"M6 6h12v12H6z",plus:"M12 4v16M4 12h16",compare:"M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",pair:"M3 5h8v14H3zM13 5h8v14h-8z",link:"M10 14l4-4M8.5 11.5 6 14a3 3 0 0 0 4 4l2.5-2.5M15.5 12.5 18 10a3 3 0 0 0-4-4l-2.5 2.5",table:"M4 5h16v14H4zM4 10h16M10 10v9",settings:"M4 7h16M4 17h16M8 4v6M16 14v6",close:"m6 6 12 12M6 18 18 6",back:"m10 5-7 7 7 7M3 12h18",ai:"M4 4h16v12H9l-5 4V4M8 8h8M8 12h5",send:"M12 20V4m-7 7 7-7 7 7"};
function Icon({name}:{name:keyof typeof paths}){return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><path d={paths[name]}/></svg>;}
/** What a new analysis begins with when its images were chosen before the workspace opened (the start of the Web service). */
export interface FirstImages {/** Grows while more are dropped before the workspace takes them. */ files:File[];/** What the browser could not open of them. */ unopened?:string[];title?:string;/** Why the last drop gave none. */ problem?:string}
/** `showcase`: the public demo (/demo) — the same workspace on the serverless transport (docs/showcase.md). */
/** Where one page may hold several analyses (the Web service: CloudWorkspace, the PC edition: LocalWorkspaces): which one this is, and whether
 * it is the one that is shown. `begun`: it began in this page, empty; `pressed`: by the button, just now; `steps`: another number each time
 * that 「戻る」 or 「進む」 leads to it. */
export interface Place {id?:string;shown:boolean;begun?:boolean;pressed?:boolean;steps?:number;/** Its number is known. */onId:(id:string)=>void;
  /** `works`: it has something to do that nothing else does. `images`: how far they are. The list says it while this is hidden. */
  onWork:(works:boolean,images:ReturnType<typeof imagesUnderWay>)=>void;/** To the list, and there to a new analysis. */onNew:()=>void}
export default function ConnectedWorkspace({showcase=false,first,place}:{showcase?:boolean;first?:FirstImages;place?:Place}={}){
  const route=<Suspense fallback={<p>読み込み中…</p>}><WorkspaceRoute first={first} place={place}/></Suspense>;
  // The provider reads the scene from the query, so it renders inside the same boundary.
  return showcase?<Suspense fallback={<p>読み込み中…</p>}><ShowcaseProvider>{route}</ShowcaseProvider></Suspense>:route;
}
function ShowcaseProvider({children}:{children:ReactNode}){
  // Activated during render so the first runtime request already uses the demo transport.
  useState(()=>activateShowcase());
  const [extras,setExtras]=useState<{examples:ProposalExample[];dataset:ShowcaseDataset|null;scenes:ShowcaseScene[];statistics:Record<string,RecordedStatistic[]>|null}>({examples:[],dataset:null,scenes:[],statistics:null});
  const [upload,setUpload]=useState<"image"|"csv"|null>(null);
  const id=useSearchParams().get("id");
  useEffect(()=>{let live=true;void loadShowcaseExtras().then(value=>{if(live)setExtras(value);});return()=>{live=false;};},[]);
  // The scene of the opened workspace; without one named, the first scene (the newest workspace).
  const scene=extras.scenes.find(item=>item.workspaceId===id)??extras.scenes[0]??null;
  const value=useMemo<ShowcaseUi>(()=>({enabled:true,examples:scene?.examples??extras.examples,
    dataset:scene?.dataset??extras.dataset,scenes:extras.scenes,scene,statistics:extras.statistics?(scene?extras.statistics[scene.id]??[]:null):null,requestUpload:setUpload}),[extras,scene]);
  const close=useMemo(()=>()=>setUpload(null),[]);
  return <ShowcaseContext.Provider value={value}>{children}<UploadDialog kind={upload} onClose={close}/></ShowcaseContext.Provider>;
}
/** Why an image is not analysed, as the record of the results says it. */
const LEFT_OUT="利用者が解析対象から除外";
const ELSEWHERE="ほかの画面の画像の読み取り";
const DROP_PROBLEMS=[FOLDER_UNREADABLE,NO_IMAGES];
const steps=new Set(["image","statistics","figure"]);
function WorkspaceRoute({first,place}:{first?:FirstImages;place?:Place}){
  const params=useSearchParams();
  const id=place?place.id:params.get("id")||undefined;
  // `?step=image|statistics|figure` opens that tab (the demo and production alike).
  const step=!place?.begun&&steps.has(params.get("step")||"")?params.get("step") as DemoStep:undefined;
  const runtime=useWorkspaceRuntime(id,first?.title,place?.begun);
  const cloud=useCloudAccount(),showcase=useShowcaseUi(),onId=place?.onId;
  useEffect(()=>{
    if(id||!runtime.workspaceId)return;
    // At once: it can be left while something of it is still going on.
    if(onId){onId(runtime.workspaceId);return;}
    if(runtime.busy)return;
    const url=new URL(window.location.href);
    url.searchParams.set("id",runtime.workspaceId);
    window.history.replaceState(window.history.state,"",url);
  },[id,runtime.workspaceId,runtime.busy,onId]);
  // The tab has the name of its analysis.
  const name=!showcase.enabled&&runtime.data?.workspaceId&&place?.shown!==false?runtime.data.title:"";
  useEffect(()=>{if(!name)return;const before=document.title;document.title=`${name} | Cytellect`;return()=>{document.title=before;};},[name]);
  return <AiProvider demo={showcase.enabled} accountState={cloud?.checking?"checking":cloud?.account?.state}
    onLogin={cloud?.openLogin} onRefresh={cloud?.refresh}><Workspace runtime={runtime} initialMode={step} first={first} place={place}/></AiProvider>;
}

function Workspace({runtime:r,initialMode,first,place}:{runtime:Runtime;initialMode?:DemoStep;first?:FirstImages;place?:Place}){
  const aiAccess=useAi(),cloud=useCloudAccount(),signedIn=useContext(SignedIn);
  // Experiment design (requirements E-01–E-08): saving never runs or changes analyses.
  const experiment=r.experiment();
  // Listed by group, run and name, whatever order the images were chosen or registered in (GD-07, #317 B10).
  const data=r.data;const showcase=useShowcaseUi(),demo=showcase.enabled;
  const fields=useMemo(()=>orderedFields(data?.fields||[],experiment),[data,experiment]);
  const sample=useMemo(()=>demo?undefined:sampleOf(fields.flatMap(value=>value.paths??[])),[demo,fields]);
  const sampleOnly=useMemo(()=>sample&&{replicates:sample.replicates,only:fields.every(value=>!!sampleOf(value.paths??[]))},[sample,fields]);
  // The part of each field's name that differs, where the whole one would be cut off (#326 U09); the title keeps the whole.
  const shortNames=useMemo(()=>shortFieldNames(fields),[fields]);
  const shortName=(value:{id:string;label:string})=>shortNames.get(value.id)??value.label;
  const intro=useSceneIntro(demo?showcase.scene?.id:undefined);
  // The demo offers the region sets it recorded (no cell ROI); production offers every region set.
  // Physical units need every analysed field to have a pixel size, from its file or entered (M-02).
  const calibrated=fields.length>0&&fields.every(value=>value.kind==="reference"||!!value.pixelSizeUm);
  const regionOffered=(id:ReviewTarget)=>!demo||(id!=="cell"&&(!showcase.dataset?.regions||showcase.dataset.regions.includes(id)));
  const [mode,setMode]=useState<Mode>(initialMode??"image"),[selected,setSelected]=useState(""),[chosenStain,setStain]=useState<ChosenStain|null>(null),[target,setTarget]=useState<ReviewTarget>("nuclei"),[region,setRegion]=useState<number>(),[nucleusPick,setNucleusPick]=useState<{field:string;id:number}>(),[nucleusView,setNucleusView]=useState(true);
  // The partition's target and reference by name, shared by every pane and the table heading: nucleoplasm ÷ nucleoli,
  // the direction of the statistics metric (owner decision 1, MV-05).
  const [partitionPair,setPartitionPair]=useState<{target:string;reference:string}>({...PARTITION_DIRECTION});
  // How the image colours its regions; the colour mode is the entry to a measurement (MV-01).
  const [colorBy,setColorBy]=useState<ColorBy>("outline");
  // A saved decision that no longer matches the nuclei and fields (MV-10), and a request to judge again in statistics (MV-09).
  const [gateStale,setGateStale]=useState(""),[reclassifyRequest,setReclassifyRequest]=useState(0);
  const explicitMetric=useRef(false);
  /** The metric the opening result set (onOpening), while nobody has chosen another (DM-04). */
  const openedMetric=useRef<string|null>(null);
  const [compareRequest,setCompareRequest]=useState(0);
  // The comparison 統計 and グラフ show, which an answer about the figure must be about (#347).
  const [compared,setCompared]=useState<RequestedMetric|null>(null);
  // Whether the image leaves room for the table beside it (then the 測定値 button moves it below).
  const [sideRoom,setSideRoom]=useState(false);
  const [lastResultMode,setLastResultMode]=useState<"statistics"|"figure">("statistics");
  // Every chosen file that may hold a picture is sent as it is, and the images inside appear one by one
  // (docs/drafts/open-any-image/plan.md). Files of one colour each are one image where their names say so. What gave no image
  // is listed with its reason, and holds nothing up.
  // `taking`: choices whose files are not with the imports yet, such as a dropped folder that is still being read.
  const [taking,setTaking]=useState(0);
  const imports=useImports(r,{enabled:!demo,plan:planOf}),coming=imports.under!==null||r.arriving,adding=taking>0||coming&&!heldImport(imports.under);
  /** The import of the files chosen last, until it is over; empty before it has a name. */
  const chosenLast=useRef<string|null>(null);
  // The cell of the experiment that images were added to: they go there, before what their names say.
  const [places,setPlaces]=useState<Places>(savedPlaces);
  useEffect(()=>savePlaces(places),[places]);
  // What of the 取込 list was put away.
  const [told,setTold]=useState<Told>(savedTold);
  // A closed file dialog changes nothing; it is said so, not left silent (#284 input 6).
  const [cancelled,setCancelled]=useState(false);
  const [metric,setMetric]=useState("mean"),[range,setRange]=useState("selected"),[compare,setCompare]=useState(false),[picked,setPicked]=useState<string[]>([]),[picker,setPicker]=useState(false),[table,setTable]=useState(false);
  // The images come first: the panel starts closed, in the demo and in production alike; 設定 opens it.
  const [panelState,dispatchPanel]=useReducer(panelReducer,initialPanelState);
  // Several stains open as a colour merge; choosing one stain shows it alone.
  const [composite,setComposite]=useState(true);
  // Side by side opens one stain per pane, as before; its overlay is chosen (#317 B7), apart from one field's.
  const [pairComposite,setPairComposite]=useState(false);
  const ai=panelState.view==="ai",panel=panelState.view==="settings",files=panelState.view==="imports"&&!demo;
  // The request being sent (#317 A6).
  const [sending,setSending]=useState<{text:string;message:string|null;known:Record<string,string>}|null>(null);
  // The input grows with the text from one to six lines (#317 B5).
  const composer=useRef<HTMLTextAreaElement>(null);
  const [instruction,setInstruction]=useState(""),[assignments,setAssignments]=useState(false),[editing,setEditing]=useState(false),[search,setSearch]=useState(""),[returnMode,setReturnMode]=useState<Mode|null>(null);
  useEffect(()=>{if(composer.current)fitComposer(composer.current);},[instruction]);
  const sourceReturn=useRef<{mode:Mode;field:string;stain:ChosenStain|null;target:ReviewTarget;metric:string;region:number|undefined;historical:Historical|null}|null>(null);
  // The notice of a stopped AI (a limit or the operator's check), as shown above: it is closed, not reloaded.
  const [aiStopped,setAiStopped]=useState("");
  const [localError,setLocalError]=useState(""),[viewport,setViewport]=useState<Record<string,ReviewImageViewport|null>>({});
  // While the local service is unreachable, its session ended or the origin is wrong, ConnectionNotice speaks instead (#284 W9).
  const connected=useLocalConnection()==="connected";
  const [previewRequest,setPreviewRequest]=useState<{field:string;target:ReviewTarget;sequence:number}|null>(null);
  const [gfpSaved,setGfpSaved]=useState<{signature:string;result:GfpGateResult;filter:WorkspaceGfpFilter}|null>(null);
  const [channelSaved,setChannelSaved]=useState<{signature:string;result:ChannelGateResult;filter:ChannelGateFilter}|null>(null);
  const [backgroundDraw,setBackgroundDraw]=useState<{field:string;channels:string[];id:string}|null>(null);
  const [historical,setHistorical]=useState<Historical|null>(null);
  const sourceRequest=useRef(0);
  const fileInput=useRef<HTMLInputElement>(null),folderInput=useRef<HTMLInputElement>(null);
  // An image that was read in another way is where the one before it was.
  const field=fields.find(value=>value.id===selected)||fields.find(value=>selected&&imports.views.some(view=>view.fields.some(one=>one.field_id===value.id&&one.replaces?.includes(selected))))||fields[0];
  // Nucleoli and nucleoplasm open on the nucleolar marker (the defined one, else the first other used stain) unless a stain was chosen;
  // so does the nucleolus-and-nucleoplasm colour mode, whose partition of a nuclear stain would say nothing (MV-05).
  const markerOf=()=>(field?.channels.find(value=>value.id===r.settings.nucleolarDefinition.marker&&value.id!==field?.nuclearChannelId&&value.role!=="nuclear")??field?.channels.find(value=>value.id!==field?.nuclearChannelId&&value.role!=="nuclear"&&value.role!=="unused"))?.id;
  const markerChannel=target==="nucleoli"||target==="nucleoplasm"||(target==="nuclei"&&colorBy==="compartments")?markerOf():undefined;
  // The stains are those of the whole analysis. One is chosen (`chosenStain`), on an image or in 統計, and stays, whichever image is open; what
  // shows it in an image, and what 統計 and グラフ ask for, follow from it. An image without it shows another one, and changes no choice.
  const colours=useColours(demo?undefined:r.adapter.getColours,demo?undefined:data?.workspaceId,fields);
  const channelOf=(value:ReviewField|undefined)=>channelIn(colours,chosenStain,value);
  const actualChannel=channelOf(field)||markerChannel||field?.nuclearChannelId||field?.channels.find(value=>value.role==="nuclear")?.id||field?.channels[0]?.id||"";
  const allChannels:ReviewField["channels"]=useMemo(()=>colours.map(({channel_id,label,stain,nuclear})=>({id:channel_id,label,stain,role:nuclear?"nuclear" as const:"measure" as const})),[colours]);
  const everyChannel:ReviewField["channels"]=allChannels.length?allChannels:field?.channels||data?.channels||[];
  // What 統計 and the next step compare until a stain is chosen: a measured stain, by its role in the experiment, not the
  // stain the nuclei are found with, whose brightness is seldom the question (#326). The researcher's choice stands.
  const usualChannel=demo||channelOf(field)||markerChannel?actualChannel:field?.channels.find(value=>value.id!==field.nuclearChannelId&&value.role!=="nuclear"&&value.role!=="unused")?.id??actualChannel;
  const resultChannel=askedColour(colours,chosenStain,markerChannel&&field?{channel:markerChannel,field:field.id}:undefined)?.channel_id??(chosenStain?.channel||usualChannel);
  useEffect(()=>{r.namesInAll?.((id,channel)=>colourIn(colours,id,channel)?.channel_id??channel);},[r,colours]);
  /** What the list of all images calls the stain that the open image shows in this channel. */
  const colourHere=(channel:string)=>colourIn(colours,field?.id,channel)?.channel_id??channel;
  /** The channel of an image for a stain of that list; null where the image does not have it. */
  const channelHere=(id:string,colour:string)=>colours.length?colours.find(value=>value.channel_id===colour)?.ids[id]??null:colour;
  const historicResult=historical?.target===target&&historical.result.field===field?.id?historical.result:undefined;
  const candidate=field&&!historicResult?r.shownCandidate(field.id,target):undefined;
  const result=historicResult||candidate||(field?r.currentResult(field.id,target):undefined);
  const rows=result?.rows.filter(value=>value.channel_id===actualChannel)||[],unread=unreadRows(result,field?.error);
  // Nuclei of the shown field (the demo answers its tables from the recording).
  const nuclearResult=target==="nuclei"&&!historicResult&&!candidate&&field?r.currentResult(field.id,"nuclei"):undefined;
  // The measure asked for (#317 B6, GD-04): a value of each nucleus is read from the nucleus table of the nuclei and
  // nucleoli on screen, candidates included, when the image shows nuclei or their nucleoplasm (numbered by nucleus).
  const requested=r.requestedMetric();
  // The measure asked for is the one the workspace reads: the statistics and the next step compare it (#317 B6).
  const requestKey=JSON.stringify(requested);
  /** The same as an image holds it, whose channels can have other IDs. */
  const requestedIn=(id:string)=>requested?.channel_id?{...requested,channel_id:channelHere(id,requested.channel_id)??requested.channel_id}:requested;
  useEffect(()=>{if(!requested)return;explicitMetric.current=true;setMetric(requested.metric);if(requested.channel_id)setStain({channel:requested.channel_id});},[requestKey]);// eslint-disable-line react-hooks/exhaustive-deps -- the request decides, by its content
  // The nucleoli of each nucleus are asked for: the image shows the nucleoli, and their values stand at their nuclei (U19).
  const nucleolarRequest=nucleolarSummary(requested)&&target==="nucleoli"&&!historical;
  const nucleusRequest=!!requested&&nucleusMeasure(requested)&&(target==="nuclei"||target==="nucleoplasm"||nucleolarRequest)&&!historical;
  // Such a measure is measured with the nucleoplasm, which its nuclei and nucleoli come with.
  const runTarget:ReviewTarget=nucleolarRequest?"nucleoplasm":target;
  const nucleiOf=(id:string)=>(r.shownCandidate(id,"nuclei")??r.currentResult(id,"nuclei"))?.masks.regions??[];
  const nucleoliOf=(id:string)=>(r.candidateResult(id,"nucleoli")??r.currentResult(id,"nucleoli"))?.masks.regions??[];
  /** The nucleus chosen while the image shows nucleoli (its row, its value): the one around the chosen nucleolus, or
   * one without nucleoli, which has no region to choose. */
  const nucleusSelection=nucleolarRequest?{
    selected:(id:string)=>{if(id!==field?.id)return undefined;if(region===undefined)return nucleusPick?.field===id?nucleusPick.id:undefined;
      const ring=outerRings(nucleoliOf(id)).find(value=>value.id===region);return ring?enclosingOutline(ring,nucleiOf(id)):undefined;},
    select:(id:string,nucleus:number|undefined)=>{const outline=nucleus===undefined?undefined:outerRings(nucleiOf(id)).find(value=>value.id===nucleus);
      setSelected(id);setRegion(outline?enclosedRegions(outline,nucleoliOf(id))[0]:undefined);setNucleusPick(nucleus===undefined?undefined:{field:id,id:nucleus});}}:undefined;
  /** The nuclei and nucleoli a field's nucleus table is read from: the candidates when the field has them. The demo
   * answers only the tables its recording read, those of the adopted results. */
  function tableRevisions(id:string){
    const candidateNuclei=demo?undefined:r.shownCandidate(id,"nuclei"),nuclei=candidateNuclei??r.currentResult(id,"nuclei");
    if(!nuclei)return undefined;
    const nucleoli=(demo?undefined:r.candidateResult(id,"nucleoli"))??(candidateNuclei?undefined:r.currentResult(id,"nucleoli"));
    return {nuclearRevision:nuclei.revision,nucleolarRevision:nucleoli?.revision,adoption:adoptionOf(id,nuclei.revision,nucleoli?.revision)};
  }
  /** Whether a table's nuclei and nucleoli are the adopted ones (nucleusTableKey). */
  function adoptionOf(id:string,nuclear:string,nucleolar?:string){
    // The table's areas in µm² also follow the field's pixel size.
    return `${r.currentResult(id,"nuclei")?.revision===nuclear?"a":"c"}${nucleolar?r.currentResult(id,"nucleoli")?.revision===nucleolar?"a":"c":"-"}${pixelKey(fields.find(value=>value.id===id))}`;
  }
  // Candidate nuclei without a requested measure also list each nucleus with every stain (U03, as the public demo opens).
  const tableFrom=field&&!historicResult?(nucleusRequest||target==="nuclei"&&!!candidate)&&!demo?tableRevisions(field.id):nuclearResult?{nuclearRevision:nuclearResult.revision,nucleolarRevision:r.currentResult(field.id,"nucleoli")?.revision,
    adoption:adoptionOf(field.id,nuclearResult.revision,r.currentResult(field.id,"nucleoli")?.revision)}:undefined:undefined;
  const nucleusTableSource:NucleusTableSource|undefined=field&&tableFrom?{shown:nucleusView,onShow:setNucleusView,load:r.adapter.nucleusTable,request:requestedIn(field.id),save:r.adapter.saveNucleusTable,field:field.id,caption:field.label,exclusion:field.exclusionReason,
    nuclearRevision:tableFrom.nuclearRevision,nucleolarRevision:tableFrom.nucleolarRevision,adoption:tableFrom.adoption,channels:field.channels,selection:nucleusSelection}:undefined;
  const planes=fields.flatMap(value=>value.channels.map(ch=>({field:value,channel:ch,key:`${value.id}:${ch.id}`})));
  const visible=compare?planes.filter(value=>picked.includes(value.key)):planes.filter(value=>value.field.id===field?.id&&value.channel.id===actualChannel);
  // The table beside one image lists `rows` (the selected field in the selected channel), which a comparison may not show:
  // its heading names those rows' stain, and their field when the image is another field's.
  // The field the rows come from, named when the images in view include another field.
  const rowsField=field&&visible.some(value=>value.field.id!==field.id)?field.label:"";
  const mergeable=!!field&&compositeLayers(field).length>1,merged=composite&&mergeable&&!compare;
  // The stains the colour merge shows (重ねる染色, #317 D5), display only: by default the nuclear stain and the stains the
  // requested measure reads; the researcher's choice stands until another measure is requested.
  const nucleolarMarker=r.settings.nucleolarDefinition.source!=="dapi_poor"?r.settings.nucleolarDefinition.marker||null:null;
  const [overlayChoice,setOverlayChoice]=useState<{key:string;ids:string[]}|null>(null);
  // The public demo keeps every stain, as recorded: the choice is the researcher's workspace's (display only).
  const overlay=field&&!demo?overlayChoice?.key===requestKey?overlayChoice.ids:overlayChannels(field,requestedIn(field.id),nucleolarMarker):null;
  const overlayShown=field?compositeLayers(field,overlay).map(layer=>layer.channel):[];
  /** Side by side: what each image shows, and the stains of the merge as each of them holds them. An image without the chosen stain shows
   * another one and says so (`missing`): bright nuclei beside a dim stain would read as an effect of the treatment. */
  const wanted=chosenStain?colourOf(colours,chosenStain):colourIn(colours,field?.id,actualChannel);
  const shownIn=(value:ReviewField)=>{const own=value.id===field?.id?actualChannel:channelOf(value),usual=markerChannel?value.channels.find(ch=>ch.id===markerChannel)?.id:undefined,nuclear=value.nuclearChannelId??value.channels.find(ch=>ch.role==="nuclear")?.id;
    const channel=own||(chosenStain?undefined:usual)||nuclear||value.channels[0]?.id||"";
    const chosen=!colours.length||colourIn(colours,value.id,channel)===wanted;return {channel,chosen,missing:chosen?undefined:wanted?.label};};
  const pairStains={of:(id:string,channel:string)=>colourIn(colours,id,channel)?.channel_id??channel,in:(id:string,stain:string)=>channelHere(id,stain)??(fields.find(value=>value.id===id)?.channels.some(ch=>ch.id===stain)&&!colourIn(colours,id,stain)?stain:null)};
  const overlayIn=(value:ReviewField)=>demo?null:!field||value.id===field.id?overlay:overlayChoice?.key===requestKey?overlayChoice.ids.flatMap(id=>pairStains.in(value.id,pairStains.of(field.id,id))??[]):overlayChannels(value,requestedIn(value.id),nucleolarMarker);
  function chooseOverlay(id:string,on:boolean){const next=on?[...new Set([...overlayShown,id])]:overlayShown.filter(value=>value!==id);if(next.length)setOverlayChoice({key:requestKey,ids:next});}
  const transportAvailable=API_CONFIGURED||demo;
  const busy=r.busy||editing||!transportAvailable;
  // The detection after registration runs behind the researcher's work: measuring, asking the AI, adopting and applying
  // stay available and start once it ends (the runtime waits for it, and measuring then adopts what it found; #333).
  // While other stains are being saved (which ends that detection early), an action would be refused: it waits.
  const [savingStains,setSavingStains]=useState(false);
  // So is what new images settle, which the screen saves by itself: a press in that moment is not lost.
  const running=r.busy&&!r.detecting&&!r.settingUp,heldUp=r.waiting==="AIの解析案を実行中"||savingStains||editing||!transportAvailable,actionBusy=running||heldUp;
  // The experiment is saved beside that detection, at once: groups and runs do not wait for the nuclei.
  const designBusy=(r.busy&&!r.detecting&&r.settingUp!=="stains")||r.waiting==="AIの解析案を実行中"||savingStains||!transportAvailable;
  // Choosing and judging files go on while images register or an analysis runs; only 追加 waits (#284 W5 change 1).
  const intakeDisabled=!data||r.loading||!transportAvailable;
  // The first reading of the workspace has ended, with its data or with an error (a dismissed error does not undo it).
  const [opened,setOpened]=useState(false);
  if(!opened&&(data||r.error))setOpened(true);
  // Without its data there is nothing to show of a workspace, and it must not look like an empty one.
  const notOpened=!demo&&connected&&!data&&!r.loading&&!!r.error&&!(CLOUD_MODE&&r.error===SESSION_ENDED);
  // The 取込 list: files that gave no image, pictures that were set aside, and what an earlier version could not read.
  const stains=new Map(fields.map(value=>[value.id,value.channels.flatMap(({stain})=>stain??[])]));
  const {count:intakeCount,any:intakeAny}=demo?{count:0,any:false}:reported(imports,told,r.unread,stains);
  // The images that came since the page was opened; one that is read in another way is not counted again.
  const brought=imports.views.flatMap(view=>view.fields),came=brought.filter(one=>[one.field_id,...one.replaces??[]].every(id=>imports.arrived.includes(id))).length;
  const underWayLine=underWay(imports),elsewhereLine=heldImport(imports.elsewhere,{what:ELSEWHERE})||(imports.elsewhere?`ほかの画面で取り込み中：${imports.elsewhere.done} / ${imports.elsewhere.of}`:""),apartLine=heldImport(imports.apart,{what:"別の解析の画像の読み取り"})||(imports.apart?`別の解析へ取り込み中：${imports.apart.done} / ${imports.apart.of}`:""),intakeLine=underWayLine||elsewhereLine||apartLine||(cancelled?"選択：取り消し":came?`画像を ${came} 枚追加`:"");
  // What the service holds back, with what goes on then and when: at the start, or above the work.
  const heldReading=heldImport(imports.under,{whole:true})||(underWayLine?"":heldImport(imports.elsewhere,{what:ELSEWHERE,whole:true}));
  // Files that gave no image at all are explained at once, not only counted: in the start's own place, or beside the work.
  const starting=mode==="image"&&!field;
  const tellNothingCame=useEffectEvent(()=>{const key=chosenLast.current;if(key===null)return;
    const item=key?imports.items.find(value=>value.key===key):imports.items.at(-1);
    if(!item||item.stage==="stopping")return;
    chosenLast.current=null;if(!starting&&(item.error||!item.view?.fields.length))dispatchPanel("open-imports");});
  useEffect(()=>{if(!coming)tellNothingCame();},[coming,imports.items]);
  const [guide,setGuide]=useState(false);
  // The in-browser API downloads after the recorded view has painted (capable devices only).
  const loaded=!!data;
  useEffect(()=>{if(!demo||!loaded)return;const timer=setTimeout(()=>activateShowcase().prepare(),1500);return()=>clearTimeout(timer);},[demo,loaded]);
  // A link to a result tab (?step=) opens it as choosing the tab does: with a workspace to save into.
  const linkedResult=useRef(initialMode==="statistics"||initialMode==="figure");
  const openLinkedResult=useEffectEvent(()=>{if(!data?.workspaceId)void act(()=>r.ensureWorkspace());});
  useEffect(()=>{if(!linkedResult.current||!loaded||r.busy)return;linkedResult.current=false;openLinkedResult();},[loaded,r.busy]);
  // (Another analysis can be behind this one, or before it.)
  const root=useRef<HTMLElement>(null);
  useEffect(()=>closeDismissible(root.current),[mode,field?.id]);
  useEffect(()=>{
    const outside=(event:PointerEvent)=>closeDismissible(root.current,event.target instanceof Node?event.target:null);
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape')closeDismissible(root.current);};
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
    return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);};
  },[]);
  function chooseFiles(folder=false){if(demo){showcase.requestUpload("image");return;}(folder?folderInput:fileInput).current?.click();}
  const gfpUnit=target==="cell"?"cell_roi":"nucleus";
  const classificationTarget=target==="cell"?"cell":"nuclei";
  const nuclearFields=fields.flatMap(value=>{const current=r.currentResult(value.id,classificationTarget);return current&&!value.exclusionReason?[{fieldId:value.id,label:value.label,revisionId:current.revision}]:[];});
  const nuclearSignature=JSON.stringify([data?.workspaceId,gfpUnit,nuclearFields.map(value=>[value.fieldId,value.revisionId])]);
  const storedSpec=r.specification().spec as components["schemas"]["AnalysisSpec"]|null;
  const backgrounds:WorkspaceBackgrounds=Object.fromEntries(Object.entries(storedSpec?.backgrounds||{}).map(([id,channels])=>[id,
    Object.fromEntries(Object.entries(channels).map(([channel,roi])=>[channel,{confirmed:true as const,
      polygon:roi.polygon.filter(point=>point.length===2).map(point=>[point[0],point[1]] as Point)}]))]));
  const storedSelection=r.specification().spec?.selection as {gfp?:WorkspaceGfpFilter|null;channel_gate?:ChannelGateFilter|null}|undefined;
  const savedFilter=storedSelection?.gfp||null;
  const gfpFilter=savedFilter&&(savedFilter.version==="1.1.0"?savedFilter.unit||"nucleus":"nucleus")===gfpUnit?savedFilter:null;
  const channelFields=fields.flatMap(value=>{const current=r.currentResult(value.id,"nuclei");return current&&!value.exclusionReason?[{fieldId:value.id,label:value.label,revisionId:current.revision}]:[];});
  const channelSignature=JSON.stringify([data?.workspaceId,channelFields,fields.map(value=>[value.id,value.metadata,value.channels])]);
  // Said beside the filter whose typed threshold was put back to automatic.
  const thresholdNote=(filter:{method?:string}|null|undefined)=>filter?.method==="batch_otsu"?r.specification().threshold_note??undefined:undefined;
  const channelFilter=metricTarget(metric,target)!=="cell"?storedSelection?.channel_gate??null:null;
  const channelClassification=!historical&&channelSaved?.signature===channelSignature&&JSON.stringify(channelSaved.filter)===JSON.stringify(channelFilter)?channelSaved.result.nuclei:undefined;
  const classificationCurrent=gfpSaved?.signature===nuclearSignature&&JSON.stringify(gfpSaved.filter)===JSON.stringify(gfpFilter);
  const classification=!historical&&classificationCurrent?gfpSaved.result.objects??gfpSaved.result.nuclei:undefined;
  const filterKey=JSON.stringify(gfpFilter);
  const restoreClassification=useEffectEvent(async()=>{
    if(!gfpFilter||!data?.workspaceId||!nuclearFields.length)return null;
    const legacy=gfpFilter.version==="1.0.0";
    const response=await r.adapter.gfpGate(data.workspaceId,{
      gfp_channel_id:gfpFilter.gfp_channel_id,unit:gfpUnit,percentile:legacy?gfpFilter.percentile:99,
      method:legacy?"negative_control":gfpFilter.method,values:legacy?"raw":gfpFilter.values,
      ...(!legacy&&gfpFilter.method==="manual"&&gfpFilter.threshold!==null?{threshold:gfpFilter.threshold}:{}),
      fields:nuclearFields.map(value=>({field_id:value.fieldId,revision_id:value.revisionId,
        control:legacy&&gfpFilter.control_field_ids.includes(value.fieldId)})),
    });
    return {signature:nuclearSignature,result:response,filter:gfpFilter};
  });
  useEffect(()=>{
    if(busy||classificationCurrent||filterKey==="null")return;
    let cancelled=false;
    void restoreClassification().then(value=>{if(value&&!cancelled)setGfpSaved(value);}).catch(error=>{
      if(!cancelled)setLocalError(error instanceof Error?error.message:"GFPの分類を読み込めませんでした。");
    });
    return()=>{cancelled=true;};
  },[busy,classificationCurrent,filterKey,nuclearSignature]);
  const sourceTarget=metricTarget(metric,target),checkedTarget=metricStructure(metric,target);
  const sources=useMemo(()=>fields.map(value=>({fieldId:value.id,label:value.label,result:value.results[sourceTarget],metadata:{...emptyMetadata,...Object.fromEntries(Object.keys(emptyMetadata).map(key=>[key,value.metadata?.[key]??null]))},excluded:!!value.exclusionReason,reason:value.exclusionReason,reference:value.kind==="reference",unread:!!value.error?.includes(RESULTS_FAILED),
    pixelSize:value.pixelSizeUm??null,acquiredOn:value.acquiredOn??null})),[fields,sourceTarget]);
  const editedField=(id:string)=>{const known=fields.find(value=>value.id===id);return known?shortName(known):"視野";};
  // An action chosen while the nuclei are still being detected says that it follows (#347).
  const operationText=r.waiting&&r.operation!=="AIに送信中"?followingLine(r.operation,r.waiting==="AIの解析案を実行中"?"実行":"続行"):r.operation||editsLine(r.edits,editedField);
  // The Web service holds something back: said in full on every screen, and not counted in seconds.
  const heldRun=r.busy&&waitingInFull(operationText)!==operationText,long=r.busy&&r.long?`${LONG_WAIT}${r.waiting?"":GOES_ON}`:"",strip=apart(operationText),heldLine=heldRun||!!long||!r.operation&&!!operationText,heldEdits=editsLine(r.edits,editedField,true);
  const sideSwitch=<div className={styles.sideSwitch} role="group" aria-label="右の列の切替" data-side-switch>
    <button type="button" aria-pressed={!ai} onClick={()=>dispatchPanel("work")}>設定</button><button type="button" aria-pressed={ai} onClick={()=>dispatchPanel("open-ai")}>AI</button></div>;
  const canSend=!actionBusy&&aiAccess.available&&!!instruction.trim();
  async function act(action:()=>Promise<unknown>){setLocalError("");try{await r.together(action);}catch(error){setLocalError(error instanceof ApiError?errorMessage(error):error instanceof Error?errorCodeMessage(error.message):"処理を完了できませんでした。");}}
  // The cards of the list keep one handler, so that a change elsewhere draws none of them again.
  const latestOpen=useRef<(id:string)=>void>(()=>undefined);useLayoutEffect(()=>{latestOpen.current=openField;});
  const openCard=useCallback((id:string)=>latestOpen.current(id),[]);
  function openField(id:string,ch?:string){if(editing)return;setPreviewRequest(null);++sourceRequest.current;setHistorical(null);setSelected(id);
    // Side by side, a field chosen in the list brings its own run into the two panes.
    const fieldRun=experiment?.fields?.[id]?.run_id;if(fieldRun)setPairRun(fieldRun);
    if(ch)setStain({channel:ch,field:id});setRegion(undefined);setCompare(false);if(target==="cell"&&r.settings.cellDefinition?.source!=="cellpose"&&!fields.find(value=>value.id===id)?.results.cell&&!busy)void act(()=>r.run("cell",id));}
  async function openSource(id:string,n?:number,revision?:string,sourceStructure?:ReviewTarget,sourceChannel?:string|null,shownStructure?:ReviewTarget){
    if(editing)return;
    setPreviewRequest(null);
    const generation=++sourceRequest.current;
    await act(async()=>{
      // The values come from one region set; they are checked on the structure they describe.
      const resolvedTarget=sourceStructure||sourceTarget,shown=shownStructure||(sourceStructure?resolvedTarget:metricStructure(metric,target));
      const sourceField=fields.find(value=>value.id===id);
      if(!sourceField)throw new Error(imports.views.some(view=>view.fields.some(one=>one.replaces?.includes(id)))?"この図のあとで、元の画像を別の読み方で読み直しました。計算し直すと、図の点から画像を開けます。":"図の元画像を確認できません。");
      if(sourceChannel&&!sourceField.channels.some(value=>value.id===sourceChannel))throw new Error("図の測定チャンネルと元画像が一致しません。");
      let saved:SavedResult|undefined,recipe:Recipe|undefined;
      if(revision){
        let record=await request<RevisionRecord & {config:RevisionRecord["config"] & {cohort_sources?:Record<string,{revision_id:string}>}}>(`/v1/revisions/${encodeURIComponent(revision)}`);
        const pinned=record.config.cohort_sources?.[id]?.revision_id;
        if(pinned){revision=pinned;record=await request<RevisionRecord>(`/v1/revisions/${encodeURIComponent(pinned)}`);}
        if(!record.config.field_ids.includes(id))throw new Error("図の出典と視野が一致しません。");
        saved=await r.adapter.readResult(revision,id,record.config.recipe);recipe=record.config.recipe;
        if(saved.field!==id||saved.regionSet!==resolvedTarget)throw new Error("図の測定対象と保存された領域が一致しません。");
      }
      const held=sourceField.results[resolvedTarget],sourceResult=saved||(held&&isPartial(held)?await r.adapter.readResult(held.revision,id):held);
      if(n!==undefined&&!sourceResult?.masks.regions.some(value=>value.id===n))throw new Error("図の対象領域を保存されたマスクで確認できません。");
      // A per-nucleus value (a nucleus's nucleoli) is checked on that analysis's own nucleoli,
      // with the nucleus it belongs to outlined (Q-05, V-04).
      let checked=saved,context:Historical["context"],nucleus:number|undefined;
      if(shown!==resolvedTarget){
        nucleus=n;
        if(saved&&recipe){
          const structureRevision=shown==="nucleoli"?recipe.nucleolar_revision_id:shown==="nuclei"?recipe.nuclear_revision_id:undefined,nuclearRevision=recipe.nuclear_revision_id;
          if(!structureRevision)throw new Error("図の値を確かめる構造を、保存された解析版で確認できません。");
          checked=await r.adapter.readResult(structureRevision,id);
          if(checked.field!==id||checked.regionSet!==shown)throw new Error("図の測定対象と保存された領域が一致しません。");
          if(nuclearRevision)context=(await request<SavedResult["masks"]>(`/v1/revisions/${encodeURIComponent(nuclearRevision)}/region-masks?field_id=${encodeURIComponent(id)}`)).regions;
        }
      }
      if(generation!==sourceRequest.current)return;
      sourceReturn.current={mode,field:selected,stain:chosenStain,target,metric,region,historical};
      setHistorical(checked?{target:shown,result:checked,context,nucleus}:null);
      setReturnMode(mode);setSelected(id);setTarget(shown);setRegion(shown===resolvedTarget?n:undefined);setCompare(false);setMode("image");
      const shownThere=sourceChannel||sourceField.nuclearChannelId||sourceField.channels[0]?.id;if(shownThere)setStain({channel:shownThere,field:id});
    });
  }
  function returnToResult(){if(editing)return;const context=sourceReturn.current;if(!context)return;++sourceRequest.current;setSelected(context.field);setStain(context.stain);setTarget(context.target);setMetric(context.metric);setRegion(context.region);setHistorical(context.historical);setMode(context.mode);setReturnMode(null);sourceReturn.current=null;}
  // Images chosen on the start of the Web service, or dropped before the workspace could take them, are brought in
  // like any other choice, each once.
  const [handed,setHanded]=useState({files:0,unopened:0}),untaken=(first?.files.length??0)-handed.files,received=untaken>0&&!!fields.length?`受け取り：${untaken}`:"",addFirst=useEffectEvent((files:File[],unopened:string[])=>add(Promise.resolve({files,unopened})));
  useEffect(()=>{if(!first||first.files.length<=handed.files&&(first.unopened?.length??0)<=handed.unopened||intakeDisabled)return;setHanded({files:first.files.length,unopened:first.unopened?.length??0});addFirst(first.files.slice(handed.files),(first.unopened??[]).slice(handed.unopened));},[first,handed,intakeDisabled]);
  useEffect(()=>{if(first?.problem)setLocalError(first.problem);},[first?.problem]);
  // The keyboard stays at the button that began this analysis.
  const newButton=useRef<HTMLButtonElement>(null),pressed=!!place?.pressed;
  useEffect(()=>{if(pressed)newButton.current?.focus();},[pressed]);
  // After 「戻る」 and 「進む」 it goes to the heading of the images, which is read out; on a narrow screen, which has none, to the chosen tab. What
  // another window changed meanwhile is read.
  const listHeading=useRef<HTMLSpanElement>(null),steps=place?.steps??0;
  const arrive=useEffectEvent(()=>{[listHeading.current,root.current?.querySelector<HTMLElement>("nav [aria-current]")].find(element=>element?.checkVisibility())?.focus();lookAgain();});
  useEffect(()=>{if(steps)arrive();},[steps]);
  function changeMode(value:Mode){if(editing)return;dispatchPanel("work");if(returnMode===value){returnToResult();return;}++sourceRequest.current;sourceReturn.current=null;setPreviewRequest(null);if(value==="statistics"||value==="figure")setLastResultMode(value);setMode(value);setReturnMode(null);setAssignments(false);setPicker(false);if(value!=="image"&&!data?.workspaceId&&!r.busy)void act(()=>r.ensureWorkspace());}
  // From a settings change the field shows 準備中 until its preview starts (#284 W8: the 650 ms wait is not silent).
  function queuePreview(nextTarget:ReviewTarget=target){if(field){setPreviewRequest({field:field.id,target:nextTarget,sequence:Date.now()});r.markPreparing([field.id]);}}
  // A measurement that succeeds replaces the preview that was waiting to start when it was pressed: left queued, the
  // preview would run after the measurement and turn the field just measured back into a candidate (the
  // installed-release acceptance, 2026-12-20). A measurement that fails or is stopped leaves it queued, so the changed
  // setting is still previewed. Adopting the outlines does the same: a preview left over would lay a candidate over them.
  async function replacingQueuedPreview<T>(run:()=>Promise<T>):Promise<T>{
    const queued=previewRequest;const result=await run();
    if(queued){r.clearPreparing([queued.field]);setPreviewRequest(current=>current?.sequence===queued.sequence?null:current);}
    return result;
  }
  function setSetting<K extends keyof RuntimeSettings>(key:K,value:RuntimeSettings[K]){r.setSettings(previous=>({...previous,[key]:value}));queuePreview();}
  const previewNow=useEffectEvent(async(request:{field:string;target:ReviewTarget})=>{
    // Without its nuclear stain there is nothing to try yet; naming it detects the nuclei with the setting as it is then. The
    // attempt would only fail, and refuse the stain that is saved at that moment.
    if(request.target!=="cell"&&!r.canDetectNuclei(request.field)){setPreviewRequest(null);r.clearPreparing([request.field]);return;}
    const definition=r.settings.nucleolarDefinition;
    if(request.target==="cell"&&r.settings.cellDefinition?.source==="cellpose"&&!r.settings.cellDefinition.channel){r.clearPreparing([request.field]);return;}
    if((request.target==="nucleoli"||request.target==="nucleoplasm")&&definition.source!=="dapi_poor"&&!definition.marker){r.clearPreparing([request.field]);return;}
    setPreviewRequest(null);
    // Nobody asked for this detection: without a nuclear stain there is nothing to preview, and nothing to report. The
    // message would stay on screen and hold the detection that saving the stains starts. 測定 says it when it is pressed.
    if(request.target!=="cell"&&!r.canDetectNuclei(request.field)){r.clearPreparing([request.field]);return;}
    await act(()=>r.preview(request.field,request.target)).finally(()=>r.clearPreparing([request.field]));
  });
  function selectNucleolarSource(source:RuntimeSettings["nucleolarDefinition"]["source"]){
    const channels=field?.channels||[];
    const markers=channels.filter(ch=>ch.role==="measure"&&["ncl","nucleolin"].includes(markerIn(ch.stain)));
    const marker=source==="ncl"?(markers.length===1?markers[0].id:""):source==="marker"?r.settings.nucleolarDefinition.marker||(field?defaultNucleolarMarker([field]):""):"";
    r.selectNucleolarSource(source,marker);
    if(marker&&field)setStain({channel:marker,field:field.id});
    queuePreview();
  }
  const nclDefaults=(field?r.nclDetector(field.id):undefined)||nclObjectDetector();
  const nclAlgorithm=r.settings.nucleolarDefinition.algorithm||(isCellposeDetector(r.processing?.nucleoli?.detector)?"cellpose":r.processing?.nucleoli?.detector.engine==="fiji-nucleolar-compartments"?"legacy":"objects");
  const nclProcessing=r.processing?.nucleoli;
  const rawNclCellpose=!!nclProcessing&&nclAlgorithm==="cellpose"&&nclProcessing.channel===r.settings.nucleolarDefinition.marker&&nclProcessing.detector.engine==="cellpose-sam";
  // A Cellpose detector is chosen for the region on screen (the GPU phase shows while it runs).
  const cellposeChosen=(target==="cell"&&r.settings.cellDefinition?.source==="cellpose")||((target==="nucleoli"||target==="nucleoplasm")&&r.settings.nucleolarDefinition.source==="ncl"&&nclAlgorithm==="cellpose");
  const previewSettings=JSON.stringify([r.settings,r.processing]);
  useEffect(()=>{if(!previewRequest||busy)return;const timer=setTimeout(()=>void previewNow(previewRequest),650);return()=>clearTimeout(timer);},[previewRequest,busy,previewSettings]);
  // The nucleoli of each nucleus are measured with the nucleoplasm, and checked on the nucleoli (U19).
  const asksNucleoli=nucleolarSummary(requested);
  useEffect(()=>{setTarget(r.activeTarget==="nucleoplasm"&&asksNucleoli?"nucleoli":r.activeTarget);setRegion(undefined);setNucleusPick(undefined);},[r.activeTarget]);// eslint-disable-line react-hooks/exhaustive-deps -- a measure chosen later never undoes the researcher's region
  // The measure asked for may be read after the region it was measured with: only that region gives way to the nucleoli.
  useEffect(()=>{if(asksNucleoli)setTarget(previous=>previous==="nucleoplasm"?"nucleoli":previous);},[asksNucleoli]);
  // A demo scene opens on the channel its opening comparison measures, unless one was already chosen.
  const openingChannel=demo?showcase.scene?.channel:undefined;
  useEffect(()=>{if(openingChannel)setStain(previous=>previous??{channel:openingChannel});},[openingChannel]);
  async function classify(result:GfpGateResult,filter:WorkspaceGfpFilter){await act(async()=>{await r.saveSelection({field_ids:nuclearFields.map(value=>value.fieldId),gfp:filter});setGfpSaved({signature:nuclearSignature,result,filter});});}
  async function classifyChannel(result:ChannelGateResult,filter:ChannelGateFilter){await r.saveSelection({field_ids:channelFields.map(value=>value.fieldId),gfp:null,channel_gate:filter});setGfpSaved(null);setGateStale("");setChannelSaved({signature:channelSignature,result,filter});}
  /** The colour mode chosen on the image. Positive and negative nuclei are judged in the side panel, which opens with it (MV-04). */
  function chooseColorBy(value:ColorBy){setColorBy(value);if(value!=="outline"&&target!=="nuclei")changeTarget("nuclei");if(value==="positivity")dispatchPanel("settings");}
  /** The next step (MV-09): statistics with what the image shows; positivity judges the compared fields again by the same rule. */
  function compareGroups(next:NextComparison){
    explicitMetric.current=true;setMetric(next.metric);if(next.channel)setStain({channel:next.channel});setCompareRequest(Date.now());
    if(next.reclassify)setReclassifyRequest(Date.now());changeMode("statistics");
  }
  async function saveBackground(polygon:Point[]){
    if(!backgroundDraw)return;
    const updated={...backgrounds,[backgroundDraw.field]:{...backgrounds[backgroundDraw.field]}};
    for(const channel of backgroundDraw.channels)updated[backgroundDraw.field][channel]={polygon,confirmed:true};
    await r.saveBackgrounds(updated,[...new Set([...(storedSpec?.confirmed_channel_ids||[]),...backgroundDraw.channels])]);
    setBackgroundDraw(null);queuePreview();
  }
  function changeTarget(value:ReviewTarget){
    ++sourceRequest.current;setPreviewRequest(null);setHistorical(null);setTarget(value);setRegion(undefined);
    // The colour modes are per nucleus; another region shows its outlines.
    if(value!=="nuclei")setColorBy("outline");
    if(value==="cell"&&r.settings.cellDefinition?.source!=="cellpose"&&field&&!field.results.cell&&!busy)void act(()=>r.run("cell",field.id));
  }
  const [measured,setMeasured]=useState(0),[reread,setReread]=useState(0);
  // Another tab may have left images out, placed them in other groups or corrected them: when the researcher comes back to
  // this one, it reads the workspace again, so that no result of before stands as the present one.
  const lookAgain=useEffectEvent(()=>{if(demo||place?.shown===false||editing||adding||document.visibilityState!=="visible")return;
    void r.lookAgain().then(changed=>{if(changed)setReread(value=>value+1);}).catch(()=>{/* 接続 says when the service does not answer */});});
  useEffect(()=>{const back=()=>lookAgain();window.addEventListener("focus",back);document.addEventListener("visibilitychange",back);
    return()=>{window.removeEventListener("focus",back);document.removeEventListener("visibilitychange",back);};},[]);
  /** 測定 that waits for the colour that shows the nuclei: it goes on with the answer. */
  const [measureNext,setMeasureNext]=useState<{wanted:string[];target:ReviewTarget}|null>(null),pickerArea=useRef<HTMLElement>(null),pickerAsked=useRef(false);
  async function chooseNuclei(item:NuclearItem,channel:string){
    await saveStains(rolesOf(item,channel),item.fieldIds);
    if(!measureNext)return;
    // Images of another kind wait for an answer of their own.
    const now=measureNext.wanted.filter(id=>item.fieldIds.includes(id)),rest=measureNext.wanted.filter(id=>!now.includes(id));setMeasureNext(rest.length?{...measureNext,wanted:rest}:null);
    if(channel&&now.length)await runMeasure(measureNext.target,now);
  }
  /** The measurement finds the nuclei itself: left in the queue, they would be detected once more, and their images be candidates again. */
  async function runMeasure(of:ReviewTarget,ids:string[],all=false){
    setDetectQueue(previous=>previous.filter(id=>!ids.includes(id)));
    await replacingQueuedPreview(()=>r.run(of,all?undefined:ids.length===1?ids[0]:ids));
  }
  async function measure(){setMeasured(value=>value+1);
    // Statistics then shows the measured region (DM-04 is for the first look only): an opening metric bound to another
    // region (such as the nucleolar eccentricity) gives way to the default metric of the measured one.
    if(!explicitMetric.current&&openedMetric.current&&metric===openedMetric.current&&metricTarget(metric,target)!==target){setMetric("mean");openedMetric.current=null;}
    // Nuclei that nobody has pointed out are asked for now, above the image, and are measured with the answer; the others are measured now.
    const wanted=range==="selected"?field?[field.id]:[]:fields.filter(value=>value.kind!=="reference"&&!value.exclusionReason).map(({id})=>id);
    const open=runTarget==="cell"?[]:wanted.filter(id=>undecidedIds.has(id)),ready=wanted.filter(id=>!open.includes(id));
    if(open.length)queueDetection(open);setMeasureNext(open.length?{wanted:open,target:runTarget}:null);
    if(open.length&&!ready.length){pickerAsked.current=true;return;}
    await act(()=>runMeasure(runTarget,ready,range!=="selected"&&!open.length));}
  // In 統計 and グラフ the settings are part of the page. Where there is no room beside the result they stand far below it: the button goes there.
  const resultsNarrow=useNarrow(850),settingsBelow=resultsNarrow&&!ai&&(mode==="statistics"||mode==="figure");
  function showSettings(){
    const own=settingsBelow?[...document.querySelectorAll<HTMLElement>("[data-result-settings]")].find(value=>value.checkVisibility?.()??value.offsetParent!==null):undefined;
    if(own){own.focus({preventScroll:true});own.scrollIntoView({block:"start"});return;}
    if(ai)setMode("image");dispatchPanel("settings");}
  async function send(){if(!instruction.trim())return;setHeld(null);await sendInstruction(instruction);}
  // Enter while the text cannot be sent (#347): said beside the input, and sent once when the opening or the adding of images
  // ends. Writing on takes it back.
  const [held,setHeld]=useState<{text:string;wait:boolean;note:string;images?:boolean}|null>(null);
  function submit(){if(canSend&&!adding){void send();return;}
    if(instruction.trim()&&aiAccess.available&&!(held?.wait&&held.text===instruction))setHeld({text:instruction,images:adding,...blockedSend({adding,opening:isOpening(),editing,answering:!!sending})});}
  // Read from the runtime itself: an effect of the same moment may have started the next step.
  function isOpening(){const live=r.getSnapshot();return opensWorkspace(live.operation)||setupWaits&&!live.busy&&!researcherBusy;}
  // The demo answers any wording: it maps the request onto the closest recorded analysis, or explains what this dataset supports.
  const [demoReply,setDemoReply]=useState("");
  // A proposal sends the scope in AI_SCOPE; it is confirmed once before the first request after it widened (L03).
  // A resend keeps its message and its retry flag through the confirmation: it sends the same scope as a new message.
  const [scopePending,setScopePending]=useState<{value:string;retry:boolean;message?:string}|null>(null);
  // A confirmation of the AI panel appears above the conversation: it comes into view and takes the focus when it
  // opens, wherever the conversation was scrolled to, so its buttons are the next stop of the keyboard. Cancelling
  // gives the focus back to what opened it (the input, or a message's 「再送」).
  const confirmationOpener=useRef<HTMLElement|null>(null);
  const reveal=useCallback((element:HTMLElement|null)=>{if(!element)return;
    // What opened this confirmation: never a control of a confirmation (this one or one it follows), and never what
    // opened an earlier one.
    const active=document.activeElement;
    // Called twice for one confirmation (React does so while developing), it already has the focus: who opened it stays known.
    if(active!==element)confirmationOpener.current=active instanceof HTMLElement&&active!==document.body&&!active.closest('section[role="group"]')?active:null;
    element.scrollIntoView({block:"nearest"});element.focus({preventScroll:true});},[]);
  const returnFocus=()=>{const opener=confirmationOpener.current;confirmationOpener.current=null;if(opener?.isConnected)opener.focus();};
  // An earlier request of the same instruction failed or timed out and may have been charged: the service sends it
  // again only when the researcher says so (the same rule as the discussion's 「再生成」).
  // `answered`: a recorded answer is fetched again (after a reload, or one refused on the service's side); its settings
  // may come from the record or from another model call, so it is confirmed like an unfinished request.
  const [retryPending,setRetryPending]=useState<{value:string;message?:string;retry:boolean;answered:boolean}|null>(null);
  // The message whose applied settings 「AI による設定変更を戻す」 restores.
  const [appliedMessage,setAppliedMessage]=useState<string|null>(null);
  // An answer never changes settings or runs anything (#284 W2, decision 4); in the demo, choosing a recorded example is
  // the researcher's action, so it is applied and tried as before.
  async function sendInstruction(value:string,confirmed=false,retry=false,message?:string){
    if(!aiAccess.available){dispatchPanel("open-ai");return;}
    dispatchPanel("open-ai");setDemoReply("");setRetryPending(null);
    if(!demo&&!confirmed&&!proposalScopeSeen()){setScopePending({value,retry,message});return;}
    setScopePending(null);
    if(demo){
      const example=showcase.examples.find(item=>item.instruction===value.trim())??closestExample(value,showcase.examples);
      if(!example){setDemoReply(`${showcase.scene?.assistantScope??"このデモは、記録済みの公開画像の解析にのみ応答します。"}指示の例は下にあります。`);return;}
      await act(async()=>{const response=await r.requestProposal(example.instruction,field?.id);await r.applyAnswer(response.message.id,true,field?.id);setAppliedMessage(response.message.id);});return;
    }
    // The text leaves the input once the conversation holds it (the API records the message): a request that never
    // reached the API, or one waiting for the resend confirmation, keeps what was typed.
    const known=new Set(r.messages.map(item=>item.id));
    const kept=()=>{if(r.getSnapshot().messages.some(item=>!known.has(item.id)||item.id===message))setInstruction(current=>current===value?"":current);};
    setSending({text:value,message:message??null,known:Object.fromEntries(r.messages.map(item=>[item.id,messageVersion(item)]))});
    // The account view follows the request, so the AI panel's allowance line is current (CO-08).
    await act(()=>afterAiRequest(r.requestProposal(value,field?.id,retry,message),cloud).then(kept).catch(error=>{
      if(error instanceof ApiError&&error.code==="proposal_explicit_retry_required"){r.dismissError();setRetryPending({value,message,retry:true,answered:false});return;}
      kept();
      // A request the API recorded as failed says why under its own message, with 「再送」; the banner above is for
      // requests that never became a message (no connection, a refused session).
      const recorded=r.getSnapshot().messages.find(item=>!known.has(item.id)||item.id===message);
      // Only when this attempt is what the message records (its reasons name this error): an attempt that never
      // reached the API leaves an earlier failure under the message, and is reported above.
      const codes=error instanceof ApiError?[error.code,...(error.reasons??[])]:[];
      // A stopped AI (a limit or the operator's check) also says, above, why and when it resumes (docs/drafts/cost-controls/plan.md, section 6.4).
      if(recorded?.state==="failed"&&recorded.reasons.some(reason=>codes.includes(reason))&&!(error instanceof ApiError&&AI_LIMIT_CODES.has(error.code))){r.dismissError();return;}
      if(error instanceof ApiError&&AI_LIMIT_CODES.has(error.code))setAiStopped(errorMessage(error));
      throw error;})).finally(()=>setSending(null));
  }
  // The message whose settings were applied offers the undo, also when a field then failed (the failure is reported after).
  const applied=(id:string)=>{if(r.getSnapshot().messages.find(item=>item.id===id)?.effect!=="none")setAppliedMessage(id);};
  const applyAnswer=(id:string,trial:boolean)=>void act(async()=>{try{await recolouring(()=>r.applyAnswer(id,trial,field?.id),!trial);}finally{applied(id);}});
  // 「適用して実行」 of a run request (#284 W7): candidates on its target fields; adopting them stays the researcher's.
  // The run's results are read on the images, which the AI panel would narrow (two panes at 1440 px: about 210 px each
  // instead of 350): the panel closes as the run starts, and the answer and its adoption stay one click away (AI). The
  // adoption is also on the image's own row; a run that does not start reopens the answer. The public demo keeps its
  // recorded layout.
  const runAnswer=(id:string)=>{
    // An answer that changes the figure alone is applied to it and shown in グラフ (#347).
    if(!demo&&r.figureOnly(id,compared,field?.id)){void act(async()=>{await r.applyFigure(id,compared,field?.id);applied(id);dispatchPanel("work");changeMode("figure");});return;}
    if(!demo)dispatchPanel("work");void act(async()=>{try{await recolouring(()=>r.runAnswer(id,field?.id));}catch(error){if(!demo)dispatchPanel("open-ai");throw error;}finally{applied(id);}});};
  // The candidates one action adopts (#326 D4), on the image, under the AI answer and in 統計: adopting them stays the
  // researcher's action; a run that cannot be adopted leads to its failed field or to the background region to confirm.
  // Going on with the outlines on screen adopts them (genellect/cytellect#337): for two groups the comparison opens with
  // them, on the nuclear area unless a measure was chosen (every image has it, whatever its brightness).
  const comparing=!demo&&experiment?.layout==="pair";
  // The measure is set before the adoption: 統計 calculates what it shows as soon as the outlines are adopted.
  const measureToCompare=(of:ReviewTarget)=>{if(!explicitMetric.current&&of==="nuclei")setMetric(calibrated?"area_um2":"area_px");};
  function compareAdopted(){setCompareRequest(Date.now());if(mode!=="statistics")changeMode("statistics");}
  const adoptionAction=(of:ReviewTarget)=>(kind:AdoptionAction)=>{const value=r.adoption(of);if(!value)return;
    if(kind==="adopt")void act(async()=>{if(comparing)measureToCompare(of);await replacingQueuedPreview(()=>r.acceptRun(of));if(comparing)compareAdopted();});else if(kind==="rerun")void act(()=>r.rerun(of));
    else{changeMode("image");setSelected(value.blocking[0]);setTarget(of);if(kind==="background")dispatchPanel("settings");}};
  const adoptionActions=(of:ReviewTarget)=>{const value=r.adoption(of);return value?<CandidateAdoptionActions adoption={value} compare={comparing} busy={actionBusy} onAction={adoptionAction(of)}/>:null;};
  // The demo's previews are of the field shown and adopted field by field, as before.
  const imageAdoption=candidate&&field&&!demo?r.adoption(target):null;
  const statisticsAdoption=demo?null:r.adoption(sourceTarget);
  const statisticsCandidates=demo?null:{fields:fields.filter(value=>!!r.candidateResult(value.id,sourceTarget)).map(value=>value.id),
    adoptable:statisticsAdoption?.state==="ready"||statisticsAdoption?.state==="running",actions:adoptionActions(sourceTarget)};
  const placeOf=(place:ReasonPlace)=>{if(place==="channels"){setMode("image");setAssignments(true);}else if(place==="experiment")changeMode("experiment");else if(place==="settings")showSettings();else chooseFiles();};
  // The 画像 and フォルダー buttons and a drop of files or folders add images the same way. A chosen list is read at once
  // (the input is cleared right after); a drop's files arrive once its folders are read.
  // ``target``: the cell of the experiment that they are added to.
  function add(list:FileList|Promise<Dropped>|null,target:IntakeTarget|null=null){
    setCancelled(false);setLocalError(previous=>DROP_PROBLEMS.includes(previous)?"":previous);
    if(demo){if(list)showcase.requestUpload("image");return;}
    setTaking(count=>count+1);
    void (list instanceof Promise?list:Promise.resolve({files:list?Array.from(list):[],unopened:[]})).then(async({files:chosen,unopened})=>{
      if(!chosen.length&&!unopened.length){setTaking(count=>count-1);return;}
      if(mode!=="image"&&mode!=="experiment")setMode("image");
      // The image on screen stays while others come.
      if(field)setSelected(field.id);
      chosenLast.current="";
      const added=imports.add(chosen,key=>{chosenLast.current=key;if(!target)return;
        const there=imports.getSnapshot().items.find(value=>value.key===key)?.view?.fields.map(value=>value.field_id)??[];
        setPlaces(previous=>addedTo(previous,key,target,there));},unopened);
      setTaking(count=>count-1);await added;
    });
  }
  /** Another way to read the image and all of its form. Their outlines are found again: a detection of the old ones ends, and the images
   * that keep their reading are looked at again. */
  const readAgain=(id:string,reading:ReadingChoice)=>void act(async()=>{setRegion(undefined);const how=fields.find(value=>value.id===id)?.read?.how,again=undetected();
    try{if(r.detecting||r.settingUp)await r.endDetection();await imports.read({field_id:id,scope:"form",reading},how?choiceOf(how):null);}finally{queueDetection(again);}});
  // The demo classifies nuclei only by the stains its scene names (positive and negative must mean something).
  // A scene that names none (or could not be read) classifies by no stain, and its metrics leave positivity out.
  const sceneGate=demo?showcase.dataset?.gateChannels??[]:null;
  const gateChannels=everyChannel.filter(value=>!sceneGate||sceneGate.includes(value.id));
  const metricOffered=(id:string,chosen:ReviewTarget=target)=>regionOffered(metricTarget(id,chosen))&&(!nucleusPositivity(id)||!sceneGate||sceneGate.length>0);
  // The demo's statistics offer only what its tour recorded: a choice without a recorded result would end without one
  // (genellect/cytellect#257 D-1, owner decision 2026-11-21). Elsewhere every choice is offered.
  const recordedStats=demo?showcase.statistics:null;
  // A nucleus filter in effect (positive or negative nuclei of a stain) is part of what was recorded: a measure recorded
  // only for all nuclei is not offered for the filtered ones (genellect/cytellect#257 review, 2026-11-21).
  // The classification's measured value (raw or background-corrected) is part of it: the same stain classified by
  // another value keeps other nuclei, and the tour may hold a result for one and not the other.
  const recordedGate=channelFilter?`cg:${gateKey(channelFilter)}`:"";
  const sameGate=(item:{gate?:string|null},id:string)=>id.startsWith("positive_")||recordedGateMatches(item.gate,recordedGate);
  /** Whether a metric was recorded for a region set (and the nucleus filter in effect); outside the demo every pair is. */
  const recordedPair=(id:string,region:ReviewTarget)=>!recordedStats||recordedStats.some(item=>item.metric===id&&sameGate(item,id)&&item.region===region);
  /** A metric of a subject is offered for the region set that subject gives it (M-01). */
  const resultMetricOffered=(id:string,subject:ReviewTarget=target)=>metricOffered(id,subject)&&recordedPair(id,metricTarget(id,subject));
  const resultRegionOffered=(id:ReviewTarget,forMetric:string=metric)=>regionOffered(id)&&recordedPair(forMetric,metricTarget(forMetric,id));
  const resultChannelOffered=(id:string)=>!recordedStats||!metricUsesChannel(metric)||recordedStats.some(item=>item.metric===metric&&sameGate(item,metric)&&item.region===metricTarget(metric,target)&&item.channel===id);
  // A metric chosen in the demo brings a recorded region and stain with it.
  const resultChoices=mode==="statistics"||mode==="figure";
  useEffect(()=>{if(!recordedStats||!resultChoices||!recordedStats.some(item=>item.metric===metric))return;
    if(!metricChoice(metric)?.target&&!resultRegionOffered(target)){const next=(Object.keys(targets) as ReviewTarget[]).find(id=>resultRegionOffered(id));if(next)changeTarget(next);return;}
    if(metricUsesChannel(metric)&&!resultChannelOffered(actualChannel)){const next=(field?.channels||data?.channels||[]).find(ch=>resultChannelOffered(ch.id));if(next)setStain({channel:next.id});}
  },[recordedStats,resultChoices,metric,target,actualChannel]);// eslint-disable-line react-hooks/exhaustive-deps -- the predicates read the same choice
  /** Statistics: the subject sets the region as the region choice did, when that region has the metric kept for it;
   *  a metric of the subject keeps that region (M-01). A choice made here is the researcher's: the opening result,
   *  read later, no longer sets the metric or the region. */
  /** The stain a measure of `subject` is asked for until one is chosen: the one that region opens on, as 統計 names it, not
   * the one the image shows for the region left behind (nucleoli were asked for on the nuclear stain). */
  const channelFor=(subject:ReviewTarget)=>demo||(mode==="image"&&subject===target)?colourHere(actualChannel)||null
    :chosenStain?resultChannel:(subject==="nucleoli"||subject==="nucleoplasm")&&colourHere(markerOf()??"")||resultChannel||null;
  function chooseSubject(subject:ReviewTarget){explicitMetric.current=true;if(subject===metricStructure(metric,target))return;const next=metricForSubject(metric,subject,id=>resultMetricOffered(id,subject));if(resultRegionOffered(subject,next))changeTarget(subject);setMetric(next);ask(next,subject);}
  /** A measure the researcher chose is the one the image shows (#317 B6, GD-05); one no nucleus has keeps the earlier. */
  function ask(id:string,subject:ReviewTarget,channel:string|null=channelFor(subject)){const value=requestedMetric(id,subject,channel);if(value)void r.requestMetric(value);}
  /** The variant a 核小体ストレス row chooses: the chosen measure when it is one of the row's variants, else the first one offered
   * here (with the row's stain in the demo, which offers only recorded combinations). */
  function themeVariant(row:ThemeRow){
    const offeredHere=(id:string)=>resultMetricOffered(id,row.subject)&&(row.channel===null||!recordedStats||recordedStats.some(item=>item.metric===id&&sameGate(item,id)&&item.region===metricTarget(id,row.subject)&&item.channel===row.channel));
    const variants=rowVariants(row);
    return variants.includes(metric)&&offeredHere(metric)?metric:variants.find(offeredHere)??null;
  }
  function chooseMetric(id:string,subject:ReviewTarget,channel:string|null=channelFor(subject)){explicitMetric.current=true;setMetric(id);if(!metricChoice(id)?.target&&target!==subject)changeTarget(subject);ask(id,subject,channel);}
  // The colour modes the shown field can be coloured by, and the one in effect (MV-01). They are per nucleus.
  const colorChoices=colorByChoices({nuclei:!!field&&!!r.currentResult(field.id,"nuclei"),gateChannels:gateChannels.length,
    nucleoli:!!field&&!!r.currentResult(field.id,"nucleoli"),nucleoplasm:!!field&&!!r.currentResult(field.id,"nucleoplasm"),saved:!!historicResult||!!candidate});
  const colorShown:ColorBy=target==="nuclei"?shownColorBy(colorBy,colorChoices):"outline";
  const stainName=(id:string)=>{const ch=(field?.channels||data?.channels||[]).find(value=>value.id===id);return ch?channelName(ch):id;};
  // What the nucleoli on screen were detected from (A02); two panes say it beside each count.
  const nameInAll=(id:string)=>{const ch=everyChannel.find(value=>value.id===id);return ch?channelName(ch):stainName(id);};
  const shownBasis=field&&target==="nucleoli"&&!historicResult&&(result||candidate)?nucleolarBasis(r.shownRecipe(field.id,"nucleoli"),stainName):"";
  const gateStain=channelFilter?(ch=>ch?channelName(ch):channelFilter.channel_id)(everyChannel.find(value=>value.id===channelFilter.channel_id)):"";
  /** Each region's state on one field's image: the saved channel decision in the positivity mode, the GFP decision on outlines. */
  function regionStates(fieldId:string):Record<number,RegionClassification>|undefined{
    if(colorShown==="positivity")return channelClassification?gateStates(channelClassification,fieldId):undefined;
    if(colorShown==="outline"&&classification&&(target==="nuclei"||target==="cell"))return Object.fromEntries(classification.filter(item=>item.field_id===fieldId)
      .map(item=>[item.region_id,item.gfp_positive===null?"unknown":item.gfp_positive?"positive":"negative"]));
    return undefined;
  }
  function legendFor(fieldId:string){
    if(colorShown==="positivity"){const states=regionStates(fieldId);return states?gateLegendItems(states as Record<number,GateStatus>,channelFilter?.method):undefined;}
    if(colorShown==="compartments")return [{key:"nucleoplasm",label:"核質"},{key:"nucleoli",label:"核小体"}];
    return undefined;
  }
  const fillsFor=(fieldId:string)=>colorShown==="compartments"?r.currentResult(fieldId,"nucleoli")?.masks.regions:undefined;
  function gateTableFor(fieldId:string):NucleusTableGate|undefined{
    if(colorShown!=="positivity"||!channelClassification)return undefined;
    return {stain:gateStain,nuclei:Object.fromEntries(channelClassification.filter(item=>item.field_id===fieldId)
      .map(item=>[item.region_id,{status:item.status,value:item.channel_mean,threshold:item.threshold,reason:item.reason}]))};
  }
  /** What the table under an image lists (MV-06). */
  function headingFor(nucleusTable:boolean,shownRows:MeasurementRow[],fieldId=field?.id){
    if(colorShown==="positivity"&&!channelFilter)return "核ごと · 陽性・陰性：未判定";
    const name=colorShown==="positivity"?tableHeading({colorBy:"positivity",stain:gateStain,method:channelFilter!.method,values:channelFilter!.values})
      :colorShown==="compartments"?tableHeading({colorBy:"compartments",stain:stainName(actualChannel),target:targets[partitionPair.target as ReviewTarget]??partitionPair.target,reference:targets[partitionPair.reference as ReviewTarget]??partitionPair.reference})
      :tableHeading({colorBy:"outline",target,stain:stainName(actualChannel),corrected:shownRows.some(row=>row.mean_corrected!=null),nucleusTable});
    return withReading(name,fields.find(value=>value.id===fieldId)?.read?.note);
  }
  // The one next step beside the table (MV-09), for a two-group design.
  // The nucleus table lists every stain; the region table lists the one above the image, which the step then compares.
  const nextChannel=nucleusTableSource?.shown?resultChannel:colourHere(actualChannel),nextName=(ch=>ch?channelName(ch):stainName(nextChannel))(everyChannel.find(value=>value.id===nextChannel));
  const nextStep=experiment?.layout==="pair"&&!historicResult&&!candidate&&!!result?nextComparison({colorBy:colorShown,metric,target,channel:nextChannel,stain:nextName,corrected:rows.some(row=>row.mean_corrected!=null),nucleusTable:nucleusTableSource?.shown?{nuclearStain:everyChannel.find(value=>value.id===nextChannel)?.role==="nuclear"||!colours.length&&nextChannel===field?.nuclearChannelId,calibrated:!!field?.pixelSizeUm,nucleoli:!!nucleusTableSource.nucleolarRevision}:undefined,
    // The nucleus table lists values of each nucleus, whatever region the image shows.
    ...(nucleusTableSource?.shown?{target:"nuclei" as const}:{})}):null;
  /** The partition table of one field (MV-05): nucleoli and nucleoplasm of its adopted nuclei, in the stain chosen above the image. */
  function partitionFor(value:ReviewField){
    const nuclear=r.currentResult(value.id,"nuclei"),own=channelOf(value)??(value.id===field?.id?actualChannel:markerOf()??actualChannel),ch=value.channels.find(item=>item.id===own);
    const sources=(["nucleoli","nucleoplasm"] as const).flatMap(name=>{const current=r.currentResult(value.id,name);return current?[{name,revisionId:current.revision,label:targets[name]}]:[];});
    return <ConnectedPartition key={`${value.id}:${nuclear?.revision??""}`} fieldId={value.id} fieldLabel={value.label} nuclearRevisionId={nuclear?.revision}
      sources={sources} pair={partitionPair} onPair={setPartitionPair} channel={{id:own,label:ch?channelLabel(ch,value.channels):own,stain:ch?.stain}}
      load={request=>explained(()=>r.adapter.regionPartition(request))} exportCsv={request=>explained(()=>r.adapter.saveRegionPartition(request))}
      selectedNucleus={value.id===field?.id?region:undefined} onSelectNucleus={id=>{setSelected(value.id);setRegion(id);}}/>;
  }
  const nextAction=nextStep?{...nextStep,disabled:colorShown==="positivity"&&!channelFilter,onClick:()=>compareGroups(nextStep)}:null;
  // A saved decision colours the image again after a reload, when it still matches the nuclei and fields (MV-10).
  const restoreKey=JSON.stringify([channelSignature,channelFilter]);
  const restoredFor=useRef("");
  const restoreGate=useEffectEvent(async()=>{
    if(!channelFilter||!data?.workspaceId||!channelFields.length)return;
    restoredFor.current=restoreKey;
    try{
      const result=await r.adapter.channelGate(data.workspaceId,channelGateRequest({...channelFilter,reference_sha256:null},channelFields));
      if(restoredFor.current!==restoreKey)return;
      const again=decisionAgain(channelFilter,result);
      if(again==="new"){await classifyChannel(result,recordedChannelGate(result));return;}
      if(again==="other"){setGateStale("保存した判定が現在の核・視野と一致しません。右の「陽性・陰性の判定」で再判定してください。");return;}
      setGateStale("");setChannelSaved({signature:channelSignature,result,filter:recordedChannelGate(result)});
    }catch(error){if(restoredFor.current===restoreKey&&!isShowcaseNotice(error instanceof Error?error.message:""))setGateStale(error instanceof Error?error.message:"保存した判定の記録を読み込めませんでした。");}
  });
  useEffect(()=>{if(colorShown!=="positivity"||busy||!channelFilter||channelClassification||restoredFor.current===restoreKey)return;void restoreGate();},[colorShown,busy,channelFilter,channelClassification,restoreKey]);
  // Two-group designs open side by side (V-01); the single view stays one click away.
  const [pairView,setPairView]=useState(true);
  const pairActive=pairView&&experiment?.layout==="pair"&&!compare&&!backgroundDraw;
  const pairMerged=pairComposite&&mergeable,shownMerged=pairActive?pairMerged:merged;
  // The pair's run, zoom link and per-pane measurements sit in the one image toolbar row.
  const [pairRun,setPairRun]=useState(""),[pairLinked,setPairLinked]=useState(true),[pairTables,setPairTables]=useState(true);
  const [pairDisplay,setPairDisplay]=useState<PairDisplay|null>(null);
  const runsShown=experiment?.layout==="pair"?pairRuns(experiment):[];
  // The fields on screen: a run reads their results first (#317 A2).
  const shownKey=JSON.stringify(pairActive?pairDisplay?.fields??(field?[field.id]:[]):[...new Set(visible.map(value=>value.field.id))]);
  const showFields=r.showFields;
  // The requested measure's values of the fields on screen (#317 B6): the nucleus tables they are read from (once each).
  const requestTables=useNucleusTables(r.adapter.nucleusTable,nucleusRequest?(JSON.parse(shownKey) as string[]).flatMap(id=>{const from=tableRevisions(id);
    return from?[{field:id,...from,exclusion:fields.find(value=>value.id===id)?.exclusionReason}]:[];}):[]);
  // While the results are candidates, the nucleus table leaves unadopted nucleoli without values (a saved table
  // holds confirmed nucleoli only). The requested measure of each nucleus is then shown on the image and the dots from
  // the candidate run's per-nucleus summary, computed by the worker and named as candidates (M23's identified preview),
  // so the value asked for appears as soon as a field is measured (#317 B6).
  const summaryValue=requested&&nucleusRequest?CANDIDATE_SUMMARY[requested.metric]:undefined;
  const summarySources=summaryValue?(JSON.parse(shownKey) as string[]).flatMap(id=>{const plasm=r.candidateResult(id,"nucleoplasm");
    return plasm&&r.currentResult(id,"nucleoplasm")?.revision!==plasm.revision?[{field:id,revision:plasm.revision}]:[];}):[];
  const summaries=useCandidateSummaries(r.adapter.compartmentSummary,summarySources);
  /** The requested measure of each candidate nucleus of a field, from its summary; none without one. */
  function candidateValues(id:string):RequestedValues|undefined{
    const summary=summaryValue&&summaries[id];
    // A row with a missing reason (a nucleus without nucleoli: `no_nucleolus`) is a missing observation, never a value
    // and never zero (docs/methods.md, Missingness): it shows 「—」 as the adopted table does, and draws no dot.
    return summary?new Map(summary.map(row=>{const value=row.missing_reason?null:summaryValue.value(row);return [row.nucleus_id,{value,text:value===null?"—":summaryValue.text(value),excluded:false}];})):undefined;
  }
  if(nucleusTableSource&&field)nucleusTableSource.candidates=candidateValues(field.id);
  /** The field's values of the requested nucleolar measure are of nucleoli not adopted yet: from the candidate run's
   * summary, or from the nucleus table, which says whose nucleoli it holds. */
  const nucleolarCandidates=(id:string)=>!!candidateValues(id)||nucleolarSummary(requested)&&requestTables[id]?.table?.nucleolar_source?.adopted===false;
  const requestName=requested?`${requestLabel(requested,nameInAll)}${summarySources.length||(JSON.parse(shownKey) as string[]).some(nucleolarCandidates)?"（候補）":""}`:"";
  /** What of the reading of images changes their brightness (「Z 14 枚の合計」): of these, or of all that are analysed. */
  const readingOf=(ids:readonly string[]=fields.filter(value=>!value.exclusionReason&&value.kind!=="reference").map(value=>value.id))=>{
    const own=ids.flatMap(id=>fields.find(value=>value.id===id)??[]);return own.length===ids.length?axisNote(own):null;};
  /** Each nucleus's (or region's) value of the requested measure, as its table shows it; none when the image cannot
   * show it (another region, a saved version of a figure). Values come from the API; nothing is computed here. */
  function requestedValues(id:string):RequestedValues|undefined{
    if(!requested||historical)return undefined;
    const candidates=candidateValues(id);
    if(candidates)return candidates;
    if(nucleusRequest){const table=requestTables[id]?.table,value=fields.find(item=>item.id===id);if(!table)return undefined;
      const view=nucleusTableView(table,(value?.channels??[]).map(ch=>({id:ch.id,stain:ch.stain})),undefined,requestedIn(id));
      // A measure the nucleus table has no column for (an area in pixels on a calibrated image, the mean of the nuclear
      // stain) is read from the region measurements below, which hold it.
      if(view.requested)return new Map(view.rows.map(row=>[row.id,{...row.requested!,excluded:row.excluded}]));}
    const column=requested.region_set_id===target?regionColumn(requested.metric):null,result=column?r.candidateResult(id,target)??r.currentResult(id,target):undefined;
    if(!column||!result)return undefined;
    const excluded=new Set(result.exclusions.filter(item=>item.field_id===id&&item.region_id!==null).map(item=>item.region_id));
    return new Map(result.rows.filter(row=>!requested.channel_id||row.channel_id===channelHere(id,requested.channel_id)).map(row=>{const value=row[column]??null;
      return [row.region_id,{value,text:value===null?"—":shownRegionValue(value),excluded:excluded.has(row.region_id)}];}));
  }
  const requestFirst=requested&&!nucleusMeasure(requested)&&requested.region_set_id===target&&(!requested.channel_id||!!field&&channelHere(field.id,requested.channel_id)===actualChannel)?regionColumn(requested.metric):null;
  const pairRequest=requested&&requestName?{selection:nucleusSelection,request:requestedIn,label:requestName,base:requestLabel(requested,nameInAll),nucleus:nucleusRequest,first:requestFirst,values:requestedValues,candidates:candidateValues,candidate:nucleolarCandidates,revisions:tableRevisions}:undefined;
  // The selected field decides what the pair shows (V-02): its run, in its group's pane. Choosing a run
  // selects that run's first field; selecting a field (the list, a pane, a figure's source) shows its run.
  const selectedRun=field?experiment?.fields?.[field.id]?.run_id:undefined;
  const pairRunId=selectedRun&&runsShown.some(run=>run.id===selectedRun)?selectedRun:runsShown.some(run=>run.id===pairRun)?pairRun:runsShown[0]?.id??"";
  function choosePairRun(id:string){
    if(!experiment)return;setPairRun(id);
    // The selected field (measurement, candidates, the side panel) follows the run shown (control first).
    const groups=[...experiment.groups].sort((a,b)=>(a.id===experiment.control_group_id?-1:0)-(b.id===experiment.control_group_id?-1:0));
    const first=groups.flatMap(group=>fieldsIn(experiment,group.id,id).map(([fid])=>fid))[0];
    if(first){setSelected(first);setRegion(undefined);}
  }
  // Another method's published objects for this scene's images (demo only, display only).
  async function explained<T>(task:()=>Promise<T>){try{return await r.together(task);}catch(error){throw new Error(error instanceof ApiError?errorMessage(error):error instanceof Error?errorCodeMessage(error.message):"処理を完了できませんでした。");}}
  // The primary measure (#257 RP-04): the condition chosen now, declared with the star beside the metric. The demo shows
  // neither the star nor the 主要／探索 marks, though its scene may record a declaration (implementation plan decision 26):
  // it reads no declaration at all, so nothing passed on from here can show one.
  const primary=(demo?null:storedSpec?.primary_outcome??null) as PrimaryOutcome|null;
  const chosenOutcome=primaryOutcome(metric,target,nucleusPositivity(metric)?channelFilter?.channel_id??null:metricUsesChannel(metric)?(demo?actualChannel:resultChannel)||null:null);
  const declaredNow=samePrimary(primary,{metric:chosenOutcome.metric,regionSet:chosenOutcome.region_set_id,channel:chosenOutcome.channel_id});
  const declare=()=>explained(async()=>{if(!r.workspaceId)await r.ensureWorkspace();await r.savePrimaryOutcome(declaredNow?null:chosenOutcome);}).catch(cause=>setLocalError(cause instanceof Error?cause.message:String(cause)));
  // The images that came for a cell and stood there when the researcher changed the experiment are placed by it, also one that it takes
  // out: it does not come back.
  const saveArranged=async(design:ExperimentDesign)=>{await r.saveExperiment(design);if(cells.length)setPlaces(previous=>withPlaced(previous,cells));};
  // Images that stood already can come elsewhere when more are added: that is said, and nothing is asked.
  const [remade,setRemade]=useState(false);
  const saveExperiment=(design:ExperimentDesign)=>explained(async()=>{setRemade(false);if(!r.workspaceId)await r.ensureWorkspace();await saveArranged(design);if(mode==="image"&&!fields.length)setMode("experiment");});
  const addToExperiment=(target:AddTarget,files:File[],design:ExperimentDesign)=>explained(async()=>{if(JSON.stringify(design)!==JSON.stringify(arranged))await saveArranged(design);
    add(Promise.resolve({files,unopened:[]}),{group_id:target.groupId,run_id:target.runId,sample:target.sample});});
  // Each field's adopted nuclei (null: not measured) and whether it is measured, for n and the summary figure.
  // The names each field was added with (folder-relative from a folder or a drop), for the W6 suggestions.
  const addedNames=new Map<string,string[]>([...(r.adapter.selection()?.entries??[]).flatMap((entry):Array<[string,string[]]>=>entry.field_id&&entry.intake?[[entry.field_id,[...entry.intake.names]]]:[]),
    ...fields.flatMap((value):Array<[string,string[]]>=>value.paths?[[value.id,[...value.paths]]]:[])]);
  // What the names tell of the groups, read once for all screens: again when an image, its name or the experiment changes.
  const namedKey=demo?"[]":JSON.stringify(fields.filter(value=>value.kind!=="reference").map(value=>({id:value.id,paths:addedNames.get(value.id)??[]})));
  const {placed,unused}=useMemo(()=>{const named=JSON.parse(namedKey) as Array<{id:string;paths:string[]}>;return {placed:named.length?placedBy(experiment,named):null,unused:named.length&&experiment?unusedMarks(named,experiment):[]};},[namedKey,experiment]);
  // What the files record about their acquisition, compared by the API: read again when a field is added.
  const [overview,setOverview]=useState<{key:string;value:AcquisitionOverview}|null>(null);
  const overviewKey=!demo&&!r.loading&&data?.workspaceId&&fields.length?`${data.workspaceId}:${fields.map(value=>value.id).sort().join()}`:"";
  const readOverview=r.adapter.acquisition;
  // (A correction that is one request changes nothing of it.)
  const working=r.busy&&!r.correcting;
  useEffect(()=>{if(!overviewKey||adding||working&&!r.detecting)return;let live=true;const key=overviewKey;
    readOverview(key.slice(0,key.indexOf(":"))).then(value=>{if(live)setOverview({key,value});},()=>{/* The images are used without the line. */});
    return()=>{live=false;};},[overviewKey,adding,working,r.detecting,readOverview]);
  const groupOf=(id:string)=>experiment?.groups.find(group=>group.id===experiment.fields?.[id]?.group_id)?.label;
  // Images that were added to a cell stand there as soon as they come; they are saved with what the names say, or with the
  // researcher's next change of the experiment.
  // What has stood in the saved experiment is not put there again: whoever took it out wants it out, in whatever order the answers come.
  const placedIds=JSON.stringify(Object.keys(experiment?.fields??{})),[stood,setStood]=useState<ReadonlySet<string>>(new Set()),viewed=JSON.stringify(imports.views.map(view=>[view.client_import_id,view.fields.length]));
  useEffect(()=>{const ids=JSON.parse(placedIds) as string[];setStood(previous=>ids.every(id=>previous.has(id))?previous:new Set([...previous,...ids]));},[placedIds]);
  const noteStanding=useEffectEvent(()=>setPlaces(previous=>noted(previous,imports.views,stood)));
  useEffect(()=>{noteStanding();},[stood,viewed]);
  const cells=demo?[]:toPlace(places,imports.views,experiment,new Set(fields.map(value=>value.id)),stood);
  const arranged=cells.reduce((design,cell)=>design&&assignFields(design,cell.fields,cell.target),experiment);
  const setup=<ExperimentSetup unused={unused} design={arranged} fields={fields.filter(value=>value.kind!=="reference").map(value=>{const ch=listChannel(value),nuclear=r.currentResult(value.id,"nuclei");return {id:value.id,label:value.label,preview:listImage(value,ch),nuclei:nuclear?adoptedNuclei(nuclear):null,measured:!!nuclear||!!r.currentResult(value.id,"cell"),excluded:!!value.exclusionReason,
      paths:addedNames.get(value.id)??[],channels:value.channels.map(channelName),acquiredOn:value.acquiredOn};})}
    settings={overview?.key===overviewKey?overview.value.settings:null}
    onNext={()=>changeMode("statistics")} source={demo?showcase.dataset:null} loading={r.loading} aiSuggestions={r.assignmentSuggestions}
    busy={designBusy} readOnly={demo} onSave={saveExperiment} onAdd={addToExperiment} onOpenField={id=>{setSelected(id);changeMode("image");}} onCsv={()=>changeMode("statistics")}/>;
  const setupShown=experimentSetupShown(mode);
  // What the names of the images settle is saved without asking (genellect/cytellect#337): a known nuclear stain, the runs
  // and groups of the folders and a control named as one. Each is shown with its source where it is changed (染色対応,
  // 実験, the panes' headers). Fields added in this session are also placed in a design that exists already.
  const [added,setAdded]=useState<ReadonlySet<string>>(new Set());
  // An image is placed by its names once: one that stood in the design and was taken out stays out.
  useEffect(()=>{const placed=new Set(JSON.parse(placedIds) as string[]);setAdded(previous=>[...previous].some(id=>placed.has(id))?new Set([...previous].filter(id=>!placed.has(id))):previous);},[placedIds]);
  // What another window brings is prepared by that one: two would save over each other.
  const theirs=new Set(imports.items.flatMap(item=>item.theirs?item.view?.fields.map(value=>value.field_id)??[]:[]));
  const savedNuclei=(value:ReviewField)=>value.channels.some(({role})=>role==="nuclear");
  // Whether an image is measured is what the record of the selection says, also when its result could not be read now.
  const isMeasured=(value:ReviewField)=>!!value.adopted||r.hasAnalysis(value.id);
  const setupFields:SetupField[]=fields.filter(value=>!theirs.has(value.id)).map(value=>({id:value.id,label:value.label,...rolesSaved(value,isMeasured(value)),paths:addedNames.get(value.id)??[],...takenAs(value),
    nuclearChannelId:value.nuclearChannelId,excluded:!!value.exclusionReason,reference:value.kind==="reference",added:added.has(value.id),measured:isMeasured(value),unread:!!value.adopted&&!r.hasAnalysis(value.id)}));
  const named=demo||r.loading||!data?.workspaceId||data.rolesUnread?null:automaticSetup(setupFields,arranged),pendingSetup=named||cells.length?{stains:named?.stains??[],design:named?.design??(cells.length?arranged:null)}:null;
  const setupKey=pendingSetup?JSON.stringify([data?.workspaceId,pendingSetup]):"";
  // One attempt per content: a setup that could not be saved is reported, and nothing waits for it any more.
  const [setupTried,setSetupTried]=useState(""),[placesTried,setPlacesTried]=useState("");
  const setupWaits=!!setupKey&&setupTried!==setupKey;
  // Which colour shows the nuclei is known, or guessed, and changed beside the image (核の色). Where nothing gives a guess, the choice
  // stands above the image, never in its place, and only once its detection waits for it; the list says which images do.
  const withSaved=new Set(fields.filter(savedNuclei).map(value=>value.id));
  const undecidedKinds=demo||r.loading||data?.rolesUnread?[]:undecidedNuclei(setupFields).flatMap(item=>{const fieldIds=item.fieldIds.filter(id=>!withSaved.has(id));return fieldIds.length?[{...item,fieldIds,fields:fieldIds.length}]:[];}),undecided=undecidedKinds.find(({fieldIds})=>!!field&&fieldIds.includes(field.id));
  const undecidedIds=new Set(undecidedKinds.flatMap(({fieldIds})=>fieldIds));
  // What is on screen is chosen, by the page until somebody chooses: an image that comes, also one that stands before it in the list,
  // does not take its place.
  const onScreen=r.loading?undefined:field?.id;
  useEffect(()=>{if(!selected&&onScreen)setSelected(onScreen);},[selected,onScreen]);
  useEffect(()=>{showFields(JSON.parse(shownKey) as string[]);},[showFields,shownKey]);
  // Nuclear detection after registration (requirements IN-05, owner decision 2026-12-21, plan C): the fields just
  // registered get nuclear candidates, so their outlines and each nucleus's values show without another action, as in
  // the public demo. It starts once the runtime is idle and the names are settled: saving a nuclear stain changes the
  // channel roles, which a candidate is bound to. Each field is tried once; adopting stays the
  // researcher's action (U05, L02). The public demo opens on its recorded results and never detects.
  // `found`: what the names and pixels say of the image, until it is saved. Where a colour is saved, that one is shown until another one
  // is: the outlines on the screen, 測定 and 採用 belong to it.
  const foundIn=(value:ReviewField)=>savedNuclei(value)?undefined:named?.stains.find(({fieldIds})=>fieldIds.includes(value.id)),found=field&&foundIn(field)?.assignments,shows=field?.channels.filter(({id})=>!throughTheSample(field).has(id))??[];
  const nuclearIn=(value:ReviewField)=>(foundIn(value)?.assignments??value.channels.map(ch=>({channel_id:ch.id,role:ch.role}))).find(({role})=>role==="nuclear")?.channel_id??value.nuclearChannelId??"";
  const nuclearRoles=(nuclear:string,value=field):ChannelAssignment[]=>{const own=value&&foundIn(value)?.assignments;return (value?.channels??[]).map(ch=>{const now=own?.find(one=>one.channel_id===ch.id);return {channel_id:ch.id,stain:now?now.stain:ch.stain,role:ch.id===nuclear?"nuclear":(now?.role??ch.role)==="unused"?"unused":"measure"};});};
  /** Nobody stands behind the colour that is shown: the choice says so, and picking the same one makes it the researcher's. */
  const guessedIn=(value:ReviewField)=>!!nuclearIn(value)&&(foundIn(value)?foundIn(value)!.decided==="image":standsBehind(value)==="guess");
  // Another colour is picked while the last one is being saved, or while something is measured: it waits for its turn, and only the last one counts.
  const [colour,setColour]=useState<{field:string;channel:string;at:number;started?:boolean}|null>(null);
  async function changeColour(value:ReviewField,channel:string){
    const open=undecidedKinds.find(({fieldIds})=>fieldIds.includes(value.id));
    if(open)await chooseNuclei(open,channel);
    else if(channel!==nuclearIn(value)||guessedIn(value))await saveStains(nuclearRoles(channel,value),value.id);
  }
  const nextColour=useEffectEvent(()=>{const value=fields.find(({id})=>id===colour?.field);if(!colour||!value){setColour(null);return;}
    setColour({...colour,started:true});void act(()=>changeColour(value,colour.channel)).finally(()=>setColour(now=>now?.at===colour.at?null:now));});
  const colourWaits=!!colour&&!colour.started,colourFree=!actionBusy&&!r.loading;
  useEffect(()=>{if(colourWaits&&colourFree)nextColour();},[colourWaits,colourFree]);
  /** 核の色 of the image on screen, beside it and in the settings. It says for how many others the choice holds before it is made. */
  function colourChoice(value:ReviewField){
    const open=undecidedKinds.find(({fieldIds})=>fieldIds.includes(value.id)),picked=colour?.field===value.id?colour.channel:undefined,others=(open?open.fields:r.stainedAlike(value.id))-1;
    const guess=picked===undefined&&!open&&guessedIn(value),reach=others>0?`ほか ${others} 枚も変わる`:"";
    return <label className={styles.inline} title={reach||undefined}>核の色<select data-colour disabled={editing||!transportAvailable} value={picked??(open?"?":guess?"guess":nuclearIn(value))} onChange={event=>setColour({field:value.id,channel:event.target.value,at:Date.now()})}>
      {open&&<option value="?" disabled>選ぶ</option>}{guess&&<option value="guess" disabled>{channelLabel(value.channels.find(({id})=>id===nuclearIn(value))!,value.channels)}（推測）</option>}
      {value.channels.filter(({id})=>!throughTheSample(value).has(id)).map(ch=><option key={ch.id} value={ch.id}>{channelLabel(ch,value.channels)}</option>)}<option value="">なし</option></select>{reach&&<small>{reach}</small>}</label>;
  }
  /** Leads the keyboard to it: beside the image, else in the settings. */
  function showColour(){r.dismissError();setLocalError("");setMode("image");const own=root.current?.querySelector<HTMLElement>("[data-colour]");if(own)own.focus();else showSettings();}
  const [detectQueue,setDetectQueue]=useState<string[]>([]);
  const asking=undecided&&!!field&&detectQueue.includes(field.id)?undecided:undefined;
  function queueDetection(ids:string[]){if(!demo)setDetectQueue(previous=>[...new Set([...previous,...ids])]);}
  // Images that an import has brought: their nuclei are detected once all of them are there, in one run that one action adopts.
  // So are those that were read while no page was open, and those of an earlier addition whose candidates wait: they come back.
  const waited=demo?{all:[],arrange:[]}:unattended(imports.items,r.looked,experiment);
  const taken=useRef(new Set<string>()),arrived=[...new Set([...imports.arrived,...waited.all.filter(id=>!r.hasAnalysis(id))])].filter(id=>fields.some(value=>value.id===id)).join("\n");
  const takeArrived=useEffectEvent((ids:string[])=>{const fresh=ids.filter(id=>!taken.current.has(id));if(!fresh.length)return;for(const id of fresh)taken.current.add(id);
    setAdded(previous=>new Set([...previous,...byNames(fresh.filter(id=>imports.arrived.includes(id)||waited.arrange.includes(id)),brought,previous).filter(id=>!stood.has(id))]));queueDetection(fresh);});
  const [settled,setSettled]=useState("");
  useEffect(()=>{if(arrived)takeArrived(arrived.split("\n"));setSettled(arrived);},[arrived]);
  /** The fields without a result whose nuclei were detected, or wait to be: a change of the stain detects them again. */
  const undetected=()=>fields.filter(value=>!r.hasAnalysis(value.id)&&(detectQueue.includes(value.id)||!!r.progress[value.id]||!!r.candidateResult(value.id,"nuclei"))).map(value=>value.id);
  /** The colour that shows the nuclei, by image, and the images that have another one now and no nuclei in use with it. */
  const nuclearColours=()=>new Map((r.getSnapshot().data?.fields??[]).map(value=>[value.id,value.channels.find(({role})=>role==="nuclear")?.id]));
  const recoloured=(before:ReturnType<typeof nuclearColours>)=>[...nuclearColours()].flatMap(([id,now])=>now&&before.has(id)&&before.get(id)!==now&&!r.currentResult(id,"nuclei")?[id]:[]);
  const recolouredIds=useRef(new Set<string>());
  /** An answer that is confirmed, applied or taken back can name another colour too. `only`: nothing is run with it, so that the nuclei are looked
   * for also where the answer is about another region. After a run they would take the place of what it found. */
  async function recolouring<T>(run:()=>Promise<T>,only=false){const before=nuclearColours();
    try{return await run();}finally{const others=recoloured(before);if(only)for(const id of others)recolouredIds.current.add(id);queueDetection(others);}}
  /** Another stain (染色対応, 核染色, the picked image) makes every field's candidates stale: those without a result go through
   * the detection again in one run, which one action still adopts, also when another view is opened meanwhile. So do those whose
   * result was in use: nothing is adopted or measured by itself, and what is in use stays saved, for when its colour is picked again. */
  async function saveStains(assignments:ChannelAssignment[],of:string|string[]|undefined=field?.id,alone=false){
    if(!of)return;const covers=(id:string)=>typeof of==="string"?id===of:of.includes(id);const again=undetected(),before=nuclearColours();
    // What was said before (a detection asked for without its stain) is answered by this, and would hold the next detection.
    setLocalError("");
    // Saving ends a running detection early; the queue starts the next one only after the stains are saved.
    setSavingStains(true);
    try{await r.saveAssignments(assignments,of,alone);}catch(error){queueDetection(again);throw error;}finally{setSavingStains(false);}
    const others=recoloured(before);for(const id of others)recolouredIds.current.add(id);
    const queued=[...new Set([...r.detectsNuclei()?again:[],...others])];queueDetection(queued);
    // An image that kept its own result needs nothing.
    if(!queued.some(covers)){if((!field||!r.hasAnalysis(field.id))&&(!r.detectsNuclei()||assignments.some(value=>value.role==="nuclear")))queuePreview("nuclei");}
    // The detection that follows is that of the present settings: a preview of the nuclei still waiting would repeat it, after
    // the outlines were adopted on a slow computer.
    else setPreviewRequest(current=>current?.target==="nuclei"&&queued.includes(current.field)?null:current);
  }
  /** A field whose nuclei are detected once the image that shows them is chosen (the list says so instead of 未測定). */
  const waitingDetection=(id:string)=>undecidedIds.has(id);
  // Only the fields whose nuclear stain is settled leave the queue; the others wait for their nuclear image.
  const listed=useMemo(()=>new Set(fields.map(value=>value.id)),[fields]);
  const detectable=detectQueue.filter(id=>listed.has(id)&&r.canDetectNuclei(id));
  const detectableKey=detectable.join("\n");
  // It never starts over the researcher's work: an outline being drawn, an AI request being sent or confirmed, or an error
  // still on screen (starting would clear it before it was read).
  const researcherBusy=adding||editing||!!sending||scopePending!==null||retryPending!==null||!!r.error||!!localError;
  const saveSetup=useEffectEvent((placesOnly:boolean)=>{if(!pendingSetup)return;(placesOnly?setPlacesTried:setSetupTried)(setupKey);
    // An image whose stains are others now loses its candidates and is looked at again; the others keep theirs. All are in the queue
    // before the runtime is free again: one run looks at them together.
    if(!placesOnly)queueDetection(undetected());
    void r.applySetup(placesOnly?{stains:[],design:pendingSetup.design}:pendingSetup).then(()=>{if(pendingSetup.design)setRemade(rearranged(experiment,pendingSetup.design));if(cells.length)setPlaces(previous=>withPlaced(previous,cells));}).catch(error=>{
      // Another action took the runtime first: it is saved once the runtime is free. Another failure is the error line's.
      if(error instanceof Error&&error.message==="現在の処理が終わるまでお待ちください。")(placesOnly?setPlacesTried:setSetupTried)("");});});
  // While the nuclei are being detected the groups and runs are saved beside it, as the researcher's own are; stains wait for its end.
  const placesWait=!!pendingSetup?.design&&r.detecting&&!savingStains&&placesTried!==setupKey,setupFree=setupWaits&&!r.busy;
  useEffect(()=>{if((setupFree||placesWait)&&!r.arranging&&!r.loading&&!researcherBusy)saveSetup(!setupFree);},[setupFree,placesWait,r.arranging,r.loading,researcherBusy]);
  // The groups and stains the opening proposes are saved before the message goes, which reads them.
  const settleHeld=useEffectEvent(()=>{if(!held)return;const same=held.text===instruction;
    if(!held.wait){if(!same||canSend&&!adding)setHeld(null);return;}
    // An adding that broke off left images out: a request over fewer of them is the researcher's to send, by sending again.
    const next=heldSend({same,failed:!!r.error||!!localError||!!imports.error||imports.items.some(item=>item.failed.length>0),available:aiAccess.available,adding,heldBack:!!held.images&&!!heldImport(imports.under),opening:isOpening(),free:canSend&&(!r.getSnapshot().busy||r.detecting)});
    if(next==="keep")return;
    setHeld(next==="explain"?{text:held.text,...blockedSend({opening:false,editing,answering:!!sending})}:null);if(next==="send")void send();});
  useEffect(()=>{settleHeld();},[held,instruction,canSend,adding,setupWaits,researcherBusy,r.operation,r.busy,r.error,localError,imports.error,aiAccess.available]);
  useEffect(()=>{
    if(demo||!detectable.length||r.busy||r.loading||savingStains||setupWaits||researcherBusy||!data?.workspaceId)return;
    const ids=detectable;setDetectQueue(previous=>previous.filter(id=>!ids.includes(id)));
    const asked=new Set(ids.filter(id=>recolouredIds.current.delete(id)));
    r.detectNuclei(ids,asked).catch(error=>{
      // Another action took the runtime first: the fields go back to the queue and start once it is free.
      if(error instanceof Error&&error.message==="現在の処理が終わるまでお待ちください。"){for(const id of asked)recolouredIds.current.add(id);setDetectQueue(previous=>[...new Set([...previous,...ids])]);return;}
      // Any other failure is reported by the runtime's error line; each field is tried once.
    });
  },[demo,detectableKey,r.busy,r.loading,savingStains,setupWaits,researcherBusy,data?.workspaceId]);// eslint-disable-line react-hooks/exhaustive-deps -- started by the queue and the runtime's state
  // This can stand behind another analysis, or the list of the Web service, and is closed there once it has nothing more to do by itself: its
  // images are sent and read, what was asked for is done, and the detection that follows is in the queue of the service, or does not start
  // without the researcher (no nuclear stain, an error). What waits in the queue is decided once the stains that are being saved are there.
  // What only the researcher can end stays: an outline that is drawn, an answer of the assistant to be applied that nobody has seen yet (this
  // page alone holds it: asked for again, it can cost once more), and in the PC edition, where no list tells of it, an error.
  const offered=demo?"":r.messages.filter(({id})=>r.canApply(id)||r.confirmationOf(id).length>0).map(({id})=>id).join(" "),[seen,setSeen]=useState("");
  if(place?.shown!==false&&seen!==offered)setSeen(offered);
  const reads=taking>0||untaken>0||coming||imports.items.some(item=>item.stage==="sending"||item.holds&&(item.stage!=="stopped"||!!item.error)),
    halted=[r.error,localError].some(text=>!!text&&text!==SESSION_ENDED),
    works=reads||editing||offered.split(" ").some(id=>!!id&&!seen.split(" ").includes(id))||colour!==null||!!held?.wait||r.unfinished()||(halted?!CLOUD_MODE:r.loading||arrived!==settled||setupWaits||savingStains||detectable.length>0||detectQueue.length>0&&r.busy||r.startingDetection);
  const {step:imagesStep,done:imagesDone,of:imagesOf}=imagesUnderWay(imports)??{step:"",done:0,of:0},onWork=place?.onWork;
  useEffect(()=>{onWork?.(works,imagesStep?{step:imagesStep,done:imagesDone,of:imagesOf}:null);},[onWork,works,imagesStep,imagesDone,imagesOf]);
  // The nucleus table step shows one field's nuclei (the table lists one field's nuclei) with its table open.
  // The view the visitor had before the guide's nucleus-table step, restored when the guide leaves that step or closes.
  const guideView=useRef<{pair:boolean;compare:boolean;target:ReviewTarget;nucleus:boolean}|null>(null);
  function restoreGuideView(){
    const saved=guideView.current;if(!saved)return;guideView.current=null;
    setPairView(saved.pair);setCompare(saved.compare);setNucleusView(saved.nucleus);if(saved.target!==target)changeTarget(saved.target);
  }
  function guideStep(next:DemoStep,openTable:boolean,nucleus=false){changeMode(next);if(openTable){setTable(true);setPairTables(true);}
    if(nucleus){guideView.current??={pair:pairView,compare,target,nucleus:nucleusView};setPairView(false);setCompare(false);changeTarget("nuclei");setNucleusView(true);}
    else if(guideView.current)restoreGuideView();else setNucleusView(false);}
  function closeGuide(){setGuide(false);restoreGuideView();}
  useEffect(()=>{folderInput.current?.setAttribute("webkitdirectory","");},[]);
  useEffect(()=>{const inputs=[fileInput.current,folderInput.current],closed=()=>setCancelled(true);for(const input of inputs)input?.addEventListener("cancel",closed);return()=>{for(const input of inputs)input?.removeEventListener("cancel",closed);};},[]);
  const chooseComparison=()=>{if(!picked.length&&field)setPicked(field.channels.map(ch=>`${field.id}:${ch.id}`));setCompare(true);setPicker(true);};

  // Files and folders dropped anywhere on the workspace; the demo explains that it cannot add them. While adding is
  // unavailable a drop is refused (never opened by the browser in place of the workspace).
  // In the Web service the page around it keeps the drop until then (entry/dropped.ts).
  const kept=CLOUD_MODE&&intakeDisabled;
  const dropFiles={onDragOver:(event:DragEvent)=>{if(kept||!event.dataTransfer.types.includes("Files"))return;event.preventDefault();event.dataTransfer.dropEffect=demo||!intakeDisabled?"copy":"none";},
    onDrop:(event:DragEvent)=>{if(kept||!event.dataTransfer.types.includes("Files"))return;event.preventDefault();if(demo)showcase.requestUpload("image");else if(!intakeDisabled)add(droppedFiles(event.dataTransfer));}};
  // The end of the session is said once, by the notice over the screen. Once the person is in again, what could not be read is
  // read; an outline being drawn is left alone.
  const signedOut=useSyncExternalStore(sessionTrouble.subscribe,sessionTrouble.get,()=>null)==="ended";
  const goOn=useEffectEvent(()=>{if(editing)r.dismissError();else void act(()=>r.reconnected());});
  useEffect(()=>{if(CLOUD_MODE&&!signedOut&&r.error===SESSION_ENDED)goOn();},[signedOut,r.error]);
  // Images and regions that did not come while the session was over are read now, also beside an outline that is drawn.
  const wasOver=useRef(false),readMissed=useEffectEvent(()=>{r.readMissed();void imports.reconnected();if(aiAccess.failed)aiAccess.refresh();});
  useEffect(()=>{if(signedOut&&CLOUD_MODE){wasOver.current=true;return;}if(!wasOver.current)return;wasOver.current=false;readMissed();},[signedOut]);
  const imageShown=(id:string)=>mode==="image"&&(pairActive?!!pairDisplay?.fields?.includes(id):field?.id===id);
  const imageAway=mode!=="image"||place?.shown===false;
  const refusedElsewhere=r.drawings.find(one=>one.state==="refused"&&!(imageShown(one.field)&&one.target===target&&(pairActive||visible.length===1)&&correctable(r,one.field,target,historical)));
  // The browser asks before a page is closed on which a correction is not saved yet.
  const unsaved=r.drawings.length>0;
  useEffect(()=>{if(!unsaved)return;const ask=(event:BeforeUnloadEvent)=>event.preventDefault();window.addEventListener("beforeunload",ask);return()=>window.removeEventListener("beforeunload",ask);},[unsaved]);
  /** Beside the region where there is little room: two short choices share a line, and both the eye and the keyboard meet them there. */
  const slim=useNarrow(620);
  const paint=<label className={styles.inline}>色分け<select data-paint disabled={editing} value={colorShown} onChange={e=>chooseColorBy(e.target.value as ColorBy)}>{colorChoices.map(choice=><option key={choice.id} value={choice.id} disabled={choice.reason!==null} title={choice.reason??undefined}>{choice.label}{choice.reason?`（${choice.reason}）`:""}</option>)}</select></label>;
  /** One button that leaves the image out or takes it back. It is not disabled while that is saved, so that the keyboard stays on it. The second
   * click of a double click is ignored: by then the button can already say the opposite. */
  const leaveOut=field&&field.kind!=="reference"&&(!demo||field.exclusionReason)&&<button aria-disabled={actionBusy||undefined} onClick={event=>{if(!actionBusy&&event.detail<2)void act(()=>r.excludeField(field.id,field.exclusionReason?null:LEFT_OUT));}}>{field.exclusionReason?"この視野を戻す":"この視野を除外"}</button>;
  const failure=[localError,r.error].find(text=>text&&!(CLOUD_MODE&&text===SESSION_ENDED))||"";
  // Images stay with all that was said of their files; an import without any is forgotten with what was sent.
  function putListAway(){const next=putAway(imports.items,told,stains);setTold(next.told);saveTold(next.told);for(const key of next.forget)void act(()=>imports.forget(key));}
  const report=intakeAny?<ImportReport state={imports} told={told} stains={stains} open unread={r.unread} onForgetUnread={()=>void act(()=>r.forgetUnread())} onForget={key=>void act(()=>imports.forget(key))} onPutAway={putListAway}
    onComplete={(key,chosen)=>void imports.complete(key,chosen)} onResume={key=>void imports.resume(key)} onUse={(key,pictures,used)=>void act(()=>imports.use(key,pictures,used))} onTakeOut={(key,numbers)=>void act(()=>imports.takeOut(key,numbers))}/>:null;
  // Stopped by the researcher: what did not come needs no explanation, and a request that waited for it stays unsent.
  function stopImports(){chosenLast.current=null;setHeld(null);void act(imports.cancel);}
  // The AI, and what came of the chosen files, lie beside every view; the settings belong to the image.
  const filesBeside=files&&intakeAny&&!starting,beside=ai||filesBeside;
  // The column goes with the last file that it named: the keyboard goes on beside where it was opened.
  const besideOpener=useRef<HTMLButtonElement>(null),wasBeside=useRef(false);
  useEffect(()=>{if(wasBeside.current&&!filesBeside&&document.activeElement===document.body)besideOpener.current?.focus();wasBeside.current=filesBeside;});
  // The question goes with the researcher's answer, and only then the keyboard goes on at the image below it.
  const imageBar=useRef<HTMLDivElement>(null),asked=useRef(false);
  // 測定 that cannot start without the answer leads to the question.
  useEffect(()=>{if(asking&&pickerAsked.current){pickerAsked.current=false;pickerArea.current?.querySelector<HTMLElement>("button:enabled")?.focus();}});
  useEffect(()=>{if(asking)return;
    if(!asked.current)return;if(document.activeElement===document.body)imageBar.current?.querySelector<HTMLElement>("select:enabled,button:enabled")?.focus();
    asked.current=document.activeElement===document.body;});
  return <CardsInView onChange={r.showCards}><main ref={root} className={styles.workspace} data-web={CLOUD_MODE||undefined} data-mode={mode} data-panel={beside||(mode==="image"&&!!field&&panel)} data-ai={beside} {...dropFiles}>
    <header className={styles.header}>{CLOUD_MODE?<Brand/>:<a className={styles.brand} href={demo?"/":"/workspace"}>cytellect</a>}{demo&&<DemoBadge dataset={showcase.dataset} onGuide={()=>setGuide(true)}/>}{demo&&<SceneSwitcher scenes={showcase.scenes} scene={showcase.scene}/>}{demo&&showcase.scene&&<SceneIntroButton intro={intro} dataset={showcase.dataset}/>}<nav aria-label="作業の切替">{([["experiment","実験"],["image","画像"],["statistics","統計"],["figure","グラフ"]] as const).filter(([value])=>value!=="experiment"||!demo||!!experiment).map(([value,label])=><button key={value} disabled={editing} aria-current={mode===value?"page":undefined} data-lp-event={demo?`demo_${value}`:undefined} onClick={()=>changeMode(value)}>{label}</button>)}</nav><span className={styles.status} role="status" aria-live={long?"off":undefined} data-held={heldLine?"":undefined} title={operationText||undefined}>{operationText}</span>{/* The line can stand still for seconds on dense or large fields (#317): the seconds since it last changed. A step that says its own seconds, and the AI panel's wait, are not counted twice. */}{!demo&&r.busy&&!!operationText&&!heldLine&&!/\d ?秒/.test(operationText)&&r.operation!=="AIに送信中"&&<small className={styles.elapsed}><Elapsed key={operationText} after={3}/></small>}<CloudPhase running={r.busy&&!r.loading&&cellposeChosen}/>{demo&&<LiveStatus/>}{r.busy&&!r.loading&&<button className={styles.icon} aria-label="実行を中止" onClick={()=>r.stop()}><Icon name="stop"/></button>}{mode==="image"&&!!field&&<><select className={styles.range} aria-label="測定する視野" value={range} onChange={e=>setRange(e.target.value)}><option value="selected">選択視野</option><option value="all">全視野</option></select><button className={styles.primary} disabled={actionBusy||!field||field.kind==="reference"} onClick={()=>void measure()}>測定</button></>}<AccountIndicator/><button className={styles.settingsButton} aria-label="設定パネル" title={settingsBelow?"この画面の設定へ":"検出と測定の設定"} aria-pressed={settingsBelow?undefined:panel} onClick={showSettings}><Icon name="settings"/><span>設定</span></button>{CLOUD_MODE&&signedIn&&<AccountLink from={r.workspaceId?`/workspace/?id=${r.workspaceId}`:"/"}/>}{demo&&<><button className={showcaseStyles.guideButton} aria-pressed={guide} data-lp-event="demo_guide" onClick={()=>guide?closeGuide():setGuide(true)}>使い方</button><a className={showcaseStyles.download} href={DOWNLOAD_HREF} data-lp-event="demo_download">ダウンロード</a></>}</header>
    <aside className={styles.sidebar} aria-label={mode==="image"||mode==="experiment"?"視野一覧":"解析対象"}><div className={styles.sideHeading}>{/* The demo keeps its registered example; a new workspace could not be filled without uploads. */}{!demo&&<button ref={newButton} className={styles.icon} title="新しいワークスペース" aria-label="新しいワークスペース" onClick={()=>place?.onNew()}><Icon name="plus"/></button>}<span ref={listHeading} tabIndex={-1}>{mode==="image"||mode==="experiment"?!demo&&(!data||r.loading)?"視野":`視野 ${fields.length}`:targets[checkedTarget]}</span></div>{mode==="image"||mode==="experiment"?<><input className={styles.search} aria-label="視野を検索" placeholder="検索" value={search} onChange={e=>setSearch(e.target.value)}/><div className={styles.fieldList}>{fields.filter(value=>value.label.toLowerCase().includes(search.toLowerCase())).map(value=>{const ch=listChannel(value);const current=r.currentResult(value.id,target),proposed=current?undefined:r.candidateResult(value.id,target);
      return <FieldCard key={value.id} id={value.id} label={value.label} name={shortName(value)} image={listImage(value,ch)} disabled={editing} selected={value.id===field?.id} shown={pairActive&&!!pairDisplay?.fields?.includes(value.id)} onOpen={openCard} candidate={!!proposed} atLimit={ch===undefined?undefined:atLimitMark(current??proposed,[{id:ch,name:""}],targets[target])?.said}
        text={value.kind==="reference"?"補助画像":value.exclusionReason?"除外":(proposed&&r.progressOf(value.id,target)==="候補を確認"?"":progressText(r.progressOf(value.id,target),r.stageOf(value.id)))||""}
        updating={r.updating(value.id)}
        count={current||proposed?`${targets[target]} ${regionCount(current||proposed!)}`:waitingDetection(value.id)?"核の色を選択":!demo&&r.loading?"":"未測定"}/>;})}</div>{demo&&showcase.dataset&&<SideCredit dataset={showcase.dataset}/>}{sample&&<SampleCredit set={sample}/>}<div className={styles.addMenu}><button disabled={intakeDisabled} onClick={()=>chooseFiles()}><Icon name="plus"/>画像</button><button disabled={intakeDisabled} onClick={()=>chooseFiles(true)}>フォルダー</button></div></>:<div className={styles.resultOptions}><SubjectMetricSelect metric={metric} target={target} calibrated={calibrated} offered={resultMetricOffered} onSubject={chooseSubject} onMetric={chooseMetric} declaration={demo?undefined:{declared:declaredNow,disabled:r.busy,onToggle:()=>void declare()}}/>{<NucleolarStressList stains={(demo?field?.channels||data?.channels||[]:everyChannel).map(ch=>({id:ch.id,name:channelName(ch)}))} marker={colourHere(r.settings.nucleolarDefinition.marker||"")||null} unavailable={demo?"公開デモに記録のない組み合わせです":"このワークスペースでは、まだ選べません"} chosen={row=>rowVariants(row).includes(metric)&&metricStructure(metric,target)===row.subject&&(row.channel===null||row.channel===(demo?actualChannel:resultChannel))} offered={row=>!!themeVariant(row)} onChoose={row=>{const chosenVariant=themeVariant(row);if(!chosenVariant)return;chooseMetric(chosenVariant,row.subject,row.channel??channelFor(row.subject));if(row.channel)setStain({channel:row.channel});}}/>}{metricUsesChannel(metric)&&<label>染色<select value={resultChannel} onChange={e=>{setStain({channel:e.target.value});ask(metric,metricStructure(metric,target),e.target.value);}}>{everyChannel.filter(ch=>resultChannelOffered(ch.id)).map(ch=><option value={ch.id} key={ch.id}>{channelLabel(ch,everyChannel)}</option>)}</select></label>}</div>}</aside>

    <div className={styles.body}>
      {/* The header has no room for it on a narrow screen, where this stands in its place, unless the image says it already.
          A run has no other place for the whole of the reason, and neither have two images side by side. */}
      {/* Always there, so that it is read out once; the seconds beside it, for a screen whose header has no room for them, are not. */}
      <div role="status">{long&&<p className={styles.heldLine} data-run><span aria-hidden="true">{strip.doing}。</span>{strip.why}{long}</p>}</div>
      {heldLine&&!long&&!(mode==="image"&&!pairActive&&!r.operation&&r.edits.every(edit=>!!field&&(r.waitingEdit(field.id,target)===edit||r.keptEdit(field.id,target)===edit)))&&<p className={styles.heldLine} data-run={heldRun||mode==="image"&&pairActive&&heldEdits!==operationText||undefined}>{heldRun?waitingInFull(operationText):heldEdits}</p>}
      {/* The start has a place of its own for it. */}
      {!starting&&heldReading&&<p className={styles.heldLine} data-run>{heldReading}</p>}
      {/* The empty workspace has a heading of its own (EmptyStart). */}
      {CLOUD_MODE&&(!!field||mode!=="image")&&<h1 className={styles.title}>画像解析</h1>}
      {demo&&showcase.scene&&<SceneIntro intro={intro} dataset={showcase.dataset}/>}
      <CloudNotices/>
      <ConnectionNotice onReconnected={()=>{void act(()=>r.reconnected());void imports.reconnected();}}/>
      {/* A drawing that was refused says why on its image. Where that is not on screen, this line leads there. */}
      {refusedElsewhere&&<div className={styles.error} role="alert">{shortNames.get(refusedElsewhere.field)}：{refusedElsewhere.operation==="delete"?"領域を削除できませんでした。":"輪郭を保存できませんでした。描画は保持しています。"}{!r.shownCandidate(refusedElsewhere.field,refusedElsewhere.target)&&<button disabled={editing} onClick={()=>{changeMode("image");openField(refusedElsewhere.field);changeTarget(refusedElsewhere.target);}}>開く</button>}<button onClick={()=>r.dropDrawing(refusedElsewhere.id)}>{refusedElsewhere.operation==="delete"?"閉じる":"描画を破棄"}</button></div>}
      {failure&&connected&&!(notOpened&&mode==="image"&&failure===r.error)&&(isShowcaseNotice(failure)?<div className={`${styles.error} ${showcaseStyles.notice}`} role="status">{failure}<button aria-label="案内を閉じる" onClick={()=>{setLocalError("");r.dismissError();}}>閉じる</button></div>:<div className={styles.error} role="alert">{failure}<ContactLink text={failure}/>{(failure===NUCLEAR_STAIN_REQUIRED||failure.includes(NUCLEAR_STAIN_MISSING))&&<button disabled={busy} onClick={showColour}>核の色</button>}{failure===aiStopped||DROP_PROBLEMS.includes(failure)?<button aria-label="案内を閉じる" onClick={()=>{setLocalError("");r.dismissError();}}>閉じる</button>:<button aria-label="保存状態を再読み込み" disabled={data?.corrections?r.busy:busy} onClick={()=>void act(()=>r.reload())}>再読み込み</button>}</div>)}
      {/* One instance for both views: the first save switches to the experiment view (E-01). */}
      <section hidden={!setupShown} className={styles.imageWork}>{setupShown&&setup}</section>
      <section hidden={mode!=="image"||setupShown} className={styles.imageWork}>
        {/* While a workspace is being read there is no field yet: the start (「画像を追加」) waits for the first answer
            (also in the prerendered page), so a workspace with fields never opens on it. */}
        {!field&&!fields.length&&!r.error&&(demo||r.loading||!opened)?<div className={styles.start}><p role="status">{untaken>0?`受け取り：${untaken}`:"読み込み中…"}</p></div>:CLOUD_MODE&&!data&&!notOpened?<div className={styles.start}><p role="status">{untaken>0?`受け取り：${untaken}`:""}</p></div>:notOpened?<NotOpened reason={r.error} disabled={busy} onAgain={()=>void act(()=>r.reload())}/>:!field&&!demo?<EmptyStart disabled={intakeDisabled} onFiles={()=>chooseFiles()} onFolder={()=>chooseFiles(true)} onExperiment={()=>changeMode("experiment")} onMeasured={()=>changeMode("statistics")} progress={heldReading||underWayLine||elsewhereLine} onStop={underWayLine?stopImports:undefined} report={coming?null:report}/>:!field?<div className={styles.start}><h1>画像解析</h1><div className={styles.startActions}><button className={styles.primary} disabled={intakeDisabled} onClick={()=>chooseFiles()}>画像を追加</button><button disabled={intakeDisabled} onClick={()=>chooseFiles(true)}>フォルダーを追加</button></div><button onClick={()=>changeMode("statistics")}>測定済みデータを使用</button></div>:<>
          {/* What the image shows on the left (region, stain, colour mode), how it is laid out on the right (MV-08). */}
          <div ref={imageBar} className={styles.channelBar} role="toolbar" aria-label="画像の表示">
            <div className={styles.barGroup} role="group" aria-label="表示対象">{returnMode&&<button className={styles.icon} aria-label="元の結果へ戻る" disabled={editing} onClick={returnToResult}><Icon name="back"/></button>}{!pairActive&&<strong title={field.label}>{shortName(field)}</strong>}
              <label className={styles.inline}>領域<select disabled={actionBusy} value={target} onChange={e=>changeTarget(e.target.value as ReviewTarget)}>{Object.entries(targets).filter(([id])=>regionOffered(id as ReviewTarget)).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
              {slim&&paint}
              <span className={styles.stains} role="group" aria-label="染色"><span aria-hidden="true">染色</span>{mergeable&&<button data-composite disabled={editing} aria-pressed={shownMerged} onClick={()=>{if(pairActive)setPairComposite(true);else setComposite(true);setCompare(false);}}>重ねて表示</button>}{mergeable&&shownMerged&&!demo&&<details className={styles.overlayPick} data-dismissible><summary title="重ねる染色を選びます（表示だけで、測定は変わりません）" aria-label="重ねる染色">{overlayShown.length}/{compositeLayers(field).length}</summary><fieldset disabled={editing}><legend>重ねる染色</legend>{compositeLayers(field).map(layer=>{const ch=field.channels.find(value=>value.id===layer.channel)!;return <label key={layer.channel}><input type="checkbox" checked={overlayShown.includes(layer.channel)} disabled={overlayShown.length===1&&overlayShown.includes(layer.channel)} onChange={event=>chooseOverlay(layer.channel,event.target.checked)}/><span className={styles.overlaySwatch} style={{background:layer.color}} aria-hidden="true"/>{channelLabel(ch,field.channels)}</label>;})}<small>表示だけで、測定値は変わりません。</small></fieldset></details>}{field.channels.map(ch=><button disabled={editing} aria-pressed={actualChannel===ch.id&&!compare&&!shownMerged} key={ch.id} title={ch.id} aria-label={channelChoice(ch)} data-channel={ch.id} onClick={()=>{setStain({channel:ch.id,field:field.id});setCompare(false);setComposite(false);setPairComposite(false);}}>{channelLabel(ch,field.channels)}</button>)}</span>
              {/* Side by side the bar is full: there it stands as long as the outlines are not used yet. */}
              {!demo&&!(pairActive&&r.hasAnalysis(field.id))&&field.kind!=="reference"&&!field.read?.how.bright_ground&&!asking&&(undecided||shows.length>1)&&colourChoice(field)}
              {!slim&&paint}</div>
            <div className={styles.barGroup} data-arrange role="group" aria-label="並べ方">
              {pairActive&&runsShown.length>0&&<label className={styles.inline}>実験回<select disabled={editing} value={pairRunId} onChange={e=>choosePairRun(e.target.value)}>{runsShown.map(run=><option key={run.id} value={run.id}>{run.label}</option>)}</select></label>}
              {pairActive&&<button className={styles.arrange} disabled={editing} aria-pressed={pairLinked} aria-label="拡大を連動" title="2 つの画像の拡大と位置を連動します" onClick={()=>setPairLinked(!pairLinked)}><Icon name="link"/><span>連動</span></button>}
              {pairActive&&pairDisplay&&<details className={styles.rangeInfo} data-shared={pairDisplay.shared}><summary>{pairDisplayText(pairDisplay).label}</summary><p>{pairDisplayText(pairDisplay).detail}</p></details>}
              {pairActive&&<button className={styles.arrange} disabled={editing} aria-pressed={pairTables} aria-label="測定値" title="各画像の表を表示します" onClick={()=>setPairTables(!pairTables)}><Icon name="table"/><span>測定値</span></button>}
              {experiment?.layout==="pair"&&<button className={styles.arrange} disabled={editing} aria-pressed={pairActive} aria-label="2 画面" title="2 つの群の視野を並べます" onClick={()=>{setPairView(!pairActive);setCompare(false);}}><Icon name="pair"/><span>2 画面</span></button>}
              {!pairActive&&<button className={styles.icon} disabled={editing} aria-label="画像を比較" title="視野・チャンネルを選択して並べて表示" aria-pressed={compare} onClick={chooseComparison}><Icon name="compare"/></button>}
              <details className={styles.fieldMenu} data-dismissible><summary aria-label="画像の設定">⋯</summary><div className={styles.menuPanel}><label>画像の用途<select disabled={busy} value={field.kind||"analysis"} onChange={e=>void act(()=>r.saveFieldLink(field.id,e.target.value as "analysis"|"reference"))}><option value="analysis">解析画像</option><option value="reference">補助画像</option></select></label>{field.kind==="reference"&&<label>対応する視野<select disabled={busy} value={field.referenceFor||""} onChange={e=>void act(()=>r.saveFieldLink(field.id,"reference",e.target.value||null))}><option value="">指定なし</option>{fields.filter(value=>value.id!==field.id&&value.kind!=="reference").map(value=><option key={value.id} value={value.id}>{value.label}</option>)}</select></label>}
                {/* Channel names and roles are set once per image set; they are kept here, out of the way of the work above (MV-08). */}
                <button className={styles.menuButton} disabled={actionBusy} onClick={event=>{(event.currentTarget.closest("details") as HTMLDetailsElement|null)?.removeAttribute("open");setAssignments(!assignments);}}>染色対応</button></div></details></div>
          </div>
          {asking&&<NuclearPicker ref={pickerArea} field={field} others={asking.fields-1} disabled={actionBusy} onChoose={channel=>{asked.current=true;void act(()=>chooseNuclei(asking,channel));}}/>}
          {assignments&&<AssignmentEditor key={field.id} field={field} found={found} runtime={r} onSave={(values,alone)=>saveStains(values,field.id,alone)} onDone={()=>setAssignments(false)} onError={setLocalError}/>}
          {picker&&<div className={styles.comparisonPicker}>{planes.map(value=><label key={value.key}><input type="checkbox" checked={picked.includes(value.key)} onChange={e=>setPicked(previous=>e.target.checked?[...previous,value.key]:previous.filter(key=>key!==value.key))}/>{value.field.label} · {channelName(value.channel)}</label>)}<button className={styles.icon} aria-label="比較対象を閉じる" onClick={()=>setPicker(false)}><Icon name="close"/></button></div>}
          {!pairActive&&<WaitingEditLine key={`edit:${field.id}`} runtime={r} field={field.id} target={target} onTarget={changeTarget}/>}
          {pairActive?<PairStage away={imageAway} shortName={shortName} design={experiment!} fields={fields} runtime={r} target={target} channelOf={shownIn} stains={pairStains} selectedField={field.id} region={region} historical={historical} onSelect={(id,ch,n)=>{const value=fields.find(value=>value.id===id);setSelected(id);if(!value||shownIn(value).chosen)setStain({channel:ch,field:id});setRegion(n);}} onEditing={setEditing} runId={pairRunId} linked={pairLinked} tables={pairTables} onDisplay={setPairDisplay} composite={pairMerged} overlay={overlayIn} demo={demo} requested={pairRequest} onControl={demo?undefined:id=>void act(()=>r.saveExperiment({...experiment!,control_group_id:id}))} controlDisabled={actionBusy} onTarget={changeTarget}
            colorBy={colorShown} states={regionStates} legend={legendFor} fills={fillsFor} gateTable={gateTableFor} heading={headingFor} next={nextAction} partition={partitionFor}/>:<ImageStage away={imageAway} planes={visible} target={target} fieldId={field.id} region={region} rows={rows} unread={unread} onRegion={setRegion} onSelect={(id,ch,n)=>{setSelected(id);setStain({channel:ch,field:id});setRegion(n);}} onOpen={openField} runtime={r} editing={editing} onEditing={setEditing} colorBy={colorShown} states={regionStates} legend={legendFor} fills={fillsFor} gateTable={gateTableFor} heading={headingFor} next={nextAction} partition={colorShown==="compartments"?partitionFor(field):undefined} historical={historical} backgrounds={backgrounds} backgroundDraw={backgroundDraw?{field:backgroundDraw.field,requestId:backgroundDraw.id,onSave:saveBackground,onCancel:()=>setBackgroundDraw(null)}:undefined} viewport={viewport} onViewport={(fid,value)=>setViewport(previous=>({...previous,[fid]:value}))} composite={merged} demo={demo} rowsField={rowsField} nucleusTable={nucleusTableSource} sideTable={!table&&(!!result||!!nucleusTableSource)} onSideTable={setSideRoom}
            requested={pairRequest} first={requestFirst} overlay={overlay}/>}
          {/* Side by side, each pane lists its own measurements; this row then only carries the selected field's actions. */}
          {(!demo||!pairActive||!!candidate||!!field.exclusionReason||!!field.error)&&<div className={styles.measureToggle}>{!demo&&<ImageFacts fields={fields} selected={field.id} limit={pairActive||shownMerged?null:limitText(result,actualChannel)} overview={overview?.key===overviewKey?overview.value:null} groupOf={groupOf} placed={placed} unused={unused} onPlaced={()=>changeMode("experiment")} disabled={actionBusy||adding} onPixelSize={(ids,x,y)=>act(()=>r.setPixelSize(ids,x,y))} onRead={readAgain}/>}<div className={styles.valuesAnd}>{pairActive?demo&&<strong title={field.label}>{shortName(field)}</strong>:!result&&!nucleusTableSource?null:<button aria-expanded={table} aria-label={sideRoom?`測定値${rows.length?` · ${rows.length}`:""}（${table?"画像の横に戻す":"画像の下に広げる"}）`:undefined} title={sideRoom?(table?"測定値を画像の横に戻します":"測定値を画像の下に広げます"):undefined} onClick={()=>setTable(!table)}>測定値{rows.length?` · ${rows.length}`:""}</button>}{leaveOut}{!pairActive&&(!!result||!!nucleusTableSource)&&<Updating now={r.updating(field.id)}/>}</div>{!pairActive&&!demo&&requestName&&(nucleusRequest||!!requestFirst)&&<span className={styles.valueCaption}>画像の値：{requested!.channel_id?withReading(requestName,readingOf([field.id])):requestName}</span>}<div className={styles.measureEnd}><span>{field.exclusionReason?"除外":<>{targets[target]}{shownBasis?`（${shownBasis}）`:""}{progressText(r.progressOf(field.id,target),r.stageOf(field.id))?` · ${progressText(r.progressOf(field.id,target),r.stageOf(field.id))}`:historicResult?" · 図の保存時の版":candidate?" · 検出候補":result?"":waitingDetection(field.id)?" · 核の色を選択":" · 未測定"}</>}</span>{r.progress[field.id]==="失敗"&&!field.exclusionReason&&<button disabled={busy} onClick={()=>void act(()=>r.run(runTarget,field.id))}>再試行</button>}{candidate&&!field.exclusionReason&&(imageAdoption?.fields.includes(field.id)?imageAdoption.state!=="running"&&adoptionActions(target):<button disabled={busy} onClick={()=>void act(()=>replacingQueuedPreview(()=>r.acceptCandidates(field.id,target)))}>{demo?"候補を採用":"この輪郭を使う"}</button>)}</div></div>}
          {table&&!pairActive&&(!!result||!!nucleusTableSource)&&<div className={styles.tableDrawer}><MeasurementsPanel updating={field&&r.updating(field.id)} follows={data?.corrections} heading={headingFor(!!nucleusTableSource?.shown,rows)} rowsField={rowsField} mode={colorShown} gate={field?gateTableFor(field.id):undefined} next={nextAction} partition={colorShown==="compartments"?partitionFor(field):undefined} rows={rows} unread={unread} region={region} onRegion={setRegion} editing={editing} nucleusTable={nucleusTableSource} first={requestFirst}/></div>}

        </>}
      </section>
      <section className={styles.resultWork} hidden={mode==="image"||mode==="experiment"}><ConnectedResults sample={sampleOnly} unused={unused.length?unusedText(unused):""} aiOpen={ai} sideSwitch={sideSwitch} goal={firstRunGoal(r.messages)} nucleolarBasis={["nucleoli","nucleoplasm"].includes(sourceTarget)?nextNucleolarBasis(r.settings.nucleolarDefinition,field?.nuclearChannelId,stainName):""} stainName={demo?stainName:nameInAll} stains={demo||!colours.length?undefined:colours.map(value=>value.channel_id)} channelIn={channelHere} recorded={recordedStats} primary={primary} loading={r.loading} reread={reread} measured={measured} compareRequest={compareRequest} onCompared={setCompared} adapter={r.adapter} workspace={data?.workspaceId||""} reading={readingOf} selection={r.adapter.selection()} items={sources} target={sourceTarget} metric={metric} channel={metricUsesChannel(metric)?resultChannel||null:null} mode={mode==="image"||mode==="experiment"?lastResultMode:mode} shown={(mode==="statistics"||mode==="figure")&&place?.shown!==false} onOpening={(opened,openedChannel)=>{if(explicitMetric.current)return;if(metric==="mean"){setMetric(opened);openedMetric.current=opened;}if(openedChannel&&!chosenStain)setStain({channel:openedChannel});}} reclassifyRequest={reclassifyRequest} experiment={experiment} experimentSha256={r.experimentSha256()} onEditExperiment={()=>changeMode("experiment")} onRunPreparation={value=>explained(()=>r.saveExperiment(withRunPreparation(experiment!,value)))} onImages={()=>changeMode("image")} onStatistics={()=>changeMode("statistics")} onSource={(id,n,revision,source,ch,structure)=>void openSource(id,n,revision,source,ch,structure)} onAnalysisTargetChange={setTarget} onOpeningTarget={opening=>{if(!explicitMetric.current)setTarget(opening);}} onPrepareMissing={ids=>replacingQueuedPreview(()=>r.run(sourceTarget,ids))} leavable={demo?undefined:fields.filter(value=>value.kind!=="reference"&&!detectable.includes(value.id)&&r.withoutMeasurement(value.id)).map(value=>value.id)}
        awaited={demo?undefined:fields.filter(value=>detectable.includes(value.id)||r.expectsOutlines(value.id)).map(value=>value.id)} onLeaveOut={ids=>r.leaveOutUnmeasured(ids)} onTakeBack={ids=>r.excludeField(ids,null)} leavingOff={heldUp} leavingWaits={running} onReadAgain={()=>r.reload()} candidates={statisticsCandidates} disabled={r.busy||r.saving} gfp={gfpFilter} channelGate={channelFilter} initialSpec={storedSpec||undefined} onSaveDraft={draft=>r.saveResultDraft(draft)} onMetricChange={(nextMetric,nextChannel,chosen)=>{if(chosen)explicitMetric.current=true;setMetric(nextMetric);if(nextChannel)setStain({channel:nextChannel});}}/></section>
    </div>

    {(beside||mode==="image"&&!!field&&panel)&&<aside className={styles.inspector} aria-label={ai?"AI":filesBeside?"取込":"画像解析"}><div className={styles.panelHeading}>{ai&&(mode==="statistics"||mode==="figure")&&sideSwitch}<h2>{ai?"AI":filesBeside?"取込":"画像解析"}</h2><button className={styles.icon} aria-label="パネルを閉じる" onClick={()=>dispatchPanel("close")}><Icon name="close"/></button></div><div className={styles.inspectorBody}>
      {ai?<>
        {/* The conversation comes first in the researcher's workspace (#326 U13); its settings follow it. The public
            demo keeps its recorded panel. */}
        {demo&&<><AiSettings/><button onClick={showSettings}>解析設定を表示</button></>}
        {scopePending!==null&&<section ref={reveal} tabIndex={-1} role="group" aria-label="AIに送る内容の確認"><p>{AI_SCOPE}</p>
          <div><button disabled={actionBusy} onClick={()=>{markProposalScopeSeen();void sendInstruction(scopePending.value,true,scopePending.retry,scopePending.message);}}>確認して送信</button>
            <button disabled={actionBusy} onClick={()=>{setIncludePreviews(false);markProposalScopeSeen();void sendInstruction(scopePending.value,true,scopePending.retry,scopePending.message);}}>縮小画像なしで送信</button>
            <button onClick={()=>{setScopePending(null);returnFocus();}}>キャンセル</button></div></section>}
        {retryPending!==null&&<section ref={reveal} tabIndex={-1} role="group" aria-label="AIへの再送の確認"><p>{retryPending.answered?"記録済みの回答の取り直し。":"前回の依頼：未完了。"}{CLOUD_MODE?"今月の枠を使う場合があります。":"再送は課金の対象になり得ます。"}</p>
          <div><button disabled={actionBusy} onClick={()=>void sendInstruction(retryPending.value,false,retryPending.retry,retryPending.message)}>再送</button>
            <button onClick={()=>{setRetryPending(null);returnFocus();}}>キャンセル</button></div></section>}
        {demoReply&&<p>{demoReply}</p>}
        <AssistantPanel field={field} messages={r.messages} busy={actionBusy} demo={demo} canApply={id=>r.canApply(id,field?.id)} canTry={id=>r.canTry(id,field?.id)}
          confirmationOf={id=>r.confirmationOf(id,field?.id)} onConfirm={(id,channel)=>void act(()=>recolouring(()=>r.confirmNuclear(id,channel,field?.id),true))}
          undoable={r.canUndoProposal()?appliedMessage:null} onApply={applyAnswer} onShowSettings={showSettings} onPlace={placeOf}
          onUndo={()=>void act(()=>recolouring(()=>r.undoProposal(),true))} onResend={message=>setRetryPending({value:message.text,message:message.id,retry:message.state!=="answered"||message.applicable===false,answered:message.state==="answered"})}
          onPropose={fields.length&&aiAccess.available?()=>void sendInstruction(""):undefined}
          answerOf={id=>r.answerOf(id)} runTargets={id=>r.runTargets(id,field?.id)} canRun={id=>r.canRun(id,field?.id)} figureOnly={id=>!demo&&r.figureOnly(id,compared,field?.id)} onRun={runAnswer}
          onChoose={option=>void sendInstruction(option)} sending={sending} adoption={demo?null:adoptionActions(r.activeTarget)}/>
        {!demo&&<><AiSettings/><button onClick={showSettings}>解析設定を表示</button></>}
        {!demo&&r.messages.some(message=>message.reply)&&<GeneratedContentReportLink/>}
        {demo&&<ProposalExamples examples={showcase.examples} disabled={busy} onChoose={value=>{setInstruction(value);void sendInstruction(value);}}/>}
      </>:filesBeside?report:<>
        {colorShown==="positivity"&&<section aria-label="陽性・陰性の判定"><h3>陽性・陰性の判定</h3>
          {gateStale&&<p role="status">{gateStale}</p>}
          <ConnectedChannelGate recorded={demo} note={thresholdNote(channelFilter)} adapter={r.adapter} workspace={data?.workspaceId||""} fields={channelFields} channels={gateChannels} disabled={busy}
            initialChannel={channelFilter?.channel_id??(gateChannels.some(ch=>ch.id===colourHere(actualChannel))?colourHere(actualChannel):"")} decision={channelClassification&&channelSaved?{result:channelSaved.result,filter:channelSaved.filter}:null}
            selected={field&&region!==undefined?{fieldId:field.id,regionId:region}:null} onClassified={classifyChannel}/>
          {channelFilter&&<button disabled={busy} onClick={()=>void act(async()=>{await r.saveSelection({field_ids:channelFields.map(value=>value.fieldId),gfp:null});setChannelSaved(null);setGateStale("");})}>チャンネルによる分類を解除</button>}</section>}
        <label>領域<select disabled={busy} value={target} onChange={e=>{changeTarget(e.target.value as ReviewTarget);}}>{Object.entries(targets).filter(([id])=>regionOffered(id as ReviewTarget)).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
        <section><h3>検出</h3>{demo?<RecordedDetection target={target} recipe={field?r.resultRecipe(field.id,target):undefined} settings={r.settings} channels={field?.channels||data?.channels||[]} nuclear={field?.channels.find(ch=>ch.role==="nuclear")?.id||field?.nuclearChannelId||""}/>:<fieldset className={styles.plain}>{target==="nuclei"?<>{field&&colourChoice(field)}<p className={styles.method}>StarDist 2D</p><details><summary>検出条件</summary><NumberSetting label="確率しきい値" value={r.settings.nuclearProbability} min={0} max={1} step={.05} onChange={v=>setSetting("nuclearProbability",v??.5)}/><NumberSetting label="NMS しきい値" value={r.settings.nuclearNms} min={0} max={1} step={.05} onChange={v=>setSetting("nuclearNms",v??.3)}/><NumberSetting label="検出用画像の長辺 / px" value={r.settings.nuclearMaxSide} min={64} max={2048} onChange={v=>setSetting("nuclearMaxSide",v)}/></details></>:target==="cell"?<><label>検出アルゴリズム<select disabled={busy} value={r.settings.cellDefinition?.source||"manual"} onChange={e=>setSetting("cellDefinition",{source:e.target.value as "manual"|"cellpose",channel:r.settings.cellDefinition?.channel||""})}><option value="manual">手描き</option><option value="cellpose">Cellpose-SAM</option></select></label>{r.settings.cellDefinition?.source==="cellpose"?<><label>細胞を検出する画像<select disabled={busy} value={r.settings.cellDefinition.channel} onChange={e=>{setSetting("cellDefinition",{source:"cellpose",channel:e.target.value});if(e.target.value)setStain({channel:e.target.value,field:field?.id});}}><option value="">チャンネルを指定</option>{(field?.channels||data?.channels)?.map(ch=><option key={ch.id} value={ch.id}>{channelChoice(ch)}</option>)}</select></label>{field&&<CellposeSettings runtime={r} field={field.id} target="cell" disabled={busy} onChanged={()=>queuePreview()}/>}</>:<p>細胞の輪郭は画像上で描画します。</p>}</>:target==="nucleoplasm"?<p>採用した核から、核小体を除いた領域です。</p>:<><label>核小体の定義<select value={r.settings.nucleolarDefinition.source} disabled={busy} onChange={e=>selectNucleolarSource(e.target.value as "dapi_poor"|"marker"|"ncl")}><option value="dapi_poor">核染色の低輝度領域</option><option value="marker">核小体マーカー</option><option value="ncl">NCL陽性領域</option></select></label>{r.settings.nucleolarDefinition.source!=="dapi_poor"&&<label>{r.settings.nucleolarDefinition.source==="ncl"?"NCL画像":"マーカー画像"}<select value={r.settings.nucleolarDefinition.marker} onChange={e=>{setSetting("nucleolarDefinition",{...r.settings.nucleolarDefinition,marker:e.target.value,...(r.settings.nucleolarDefinition.source==="ncl"?{algorithm:nclAlgorithm}:{})});setStain({channel:e.target.value,field:field?.id});}}><option value="">チャンネルを指定</option>{(field?.channels||data?.channels)?.map(ch=><option value={ch.id} key={ch.id}>{channelChoice(ch)}</option>)}</select></label>}{r.settings.nucleolarDefinition.source==="ncl"&&<label>検出アルゴリズム<select value={rawNclCellpose?"cellpose-raw":nclAlgorithm} disabled={busy} onChange={e=>{if(e.target.value==="cellpose-raw")return;r.selectNucleolarSource("ncl",r.settings.nucleolarDefinition.marker,e.target.value as "cellpose"|"objects"|"legacy");queuePreview();}}><option value="cellpose">Cellpose-SAM（局所背景除去）</option>{rawNclCellpose&&<option value="cellpose-raw">Cellpose-SAM（前処理なし）</option>}<option value="objects">局所輝度差・形状</option><option value="legacy">NCLしきい値</option></select></label>}{r.settings.nucleolarDefinition.source==="ncl"&&nclAlgorithm==="cellpose"?field&&<CellposeSettings runtime={r} field={field.id} target="nucleoli" disabled={busy} onChanged={()=>queuePreview()}/>:<details><summary>検出条件</summary>{r.settings.nucleolarDefinition.source==="dapi_poor"&&<NumberSetting label="核内中央値に対する輝度比" value={r.settings.nucleolarDefinition.relative} min={.01} max={.99} step={.05} onChange={v=>setSetting("nucleolarDefinition",{...r.settings.nucleolarDefinition,relative:v??.7})}/>}<NumberSetting label="平滑化 σ / px" value={r.settings.nucleolarSigma??(r.settings.nucleolarDefinition.source==="ncl"?nclDefaults.smoothing_sigma_px:null)} min={0} max={r.settings.nucleolarDefinition.source==="ncl"?10:20} step={.1} onChange={v=>{r.setNucleolarSigma(v);queuePreview();}}/>{r.settings.nucleolarDefinition.source!=="ncl"&&<NumberSetting label="核辺縁の除外 / px" value={r.settings.nucleolarRim} min={0} onChange={v=>setSetting("nucleolarRim",v)}/>}<NumberSetting label="最小面積 / px²" value={r.settings.nucleolarMinimumArea??(r.settings.nucleolarDefinition.source==="ncl"?nclDefaults.minimum_area_px:null)} min={1} onChange={v=>setSetting("nucleolarMinimumArea",v)}/><NumberSetting label="最大面積 / px²" value={r.settings.nucleolarMaximumArea??(r.settings.nucleolarDefinition.source==="ncl"?nclDefaults.maximum_area_px:null)} min={1} onChange={v=>setSetting("nucleolarMaximumArea",v)}/>{r.settings.nucleolarDefinition.source==="ncl"&&nclAlgorithm==="objects"&&field&&<>
  {([["core_contrast","候補中心の輝度差",0,65535,1],["minimum_peak_difference","局所背景との輝度差",0,65535,1],["minimum_peak_ratio","局所背景との輝度比",1,100,.1],["boundary_fraction","境界の輝度割合",.01,.99,.05],["minimum_solidity","充実度",0,1,.05],["minimum_circularity","円形度",0,1,.05]] as const).map(([key,label,min,max,step])=><NumberSetting key={key} label={label} value={nclDefaults[key]} min={min} max={max} step={step} onChange={v=>{if(v!==null){r.setNclParameter(field.id,key,v);queuePreview();}}}/>) }
</>}</details>}</>}</fieldset>}</section>
        {!demo&&<details><summary>GFPによる対象選別</summary>{thresholdNote(storedSelection?.gfp as {method?:string}|null)&&<p role="status">{thresholdNote(storedSelection?.gfp as {method?:string}|null)}</p>}<ConnectedGfp key={gfpUnit} unit={gfpUnit} adapter={r.adapter} workspace={data?.workspaceId||""} fields={nuclearFields} channels={field?.channels||data?.channels||[]} disabled={busy} onClassified={(result,filter)=>void classify(result,filter)}/>{gfpFilter&&<button disabled={busy} onClick={()=>void act(async()=>{await r.saveSelection({field_ids:nuclearFields.map(value=>value.fieldId),gfp:null});setGfpSaved(null);})}>GFPによる選別を解除</button>}</details>}
        <section><h3>測定</h3><MetricSelect value={metric} onChange={id=>{setMetric(id);ask(id,target);}} calibrated={calibrated} offered={metricOffered}/><label>背景補正<select value={r.settings.background} disabled={busy} onChange={e=>setSetting("background",e.target.value as RuntimeSettings["background"])}><option value="raw">なし（原値）</option><option value="automatic">自動推定</option><option value="confirmed_roi">背景ROI</option></select></label>{r.settings.background==="confirmed_roi"&&field&&<ConnectedBackground fieldId={field.id} fieldLabel={field.label} channels={field.channels.map(ch=>({...ch,role:ch.role||undefined}))} backgrounds={backgrounds} confirmedChannelIds={storedSpec?.confirmed_channel_ids||[]} disabled={r.busy} drawing={!!backgroundDraw} onDraw={channels=>{setCompare(false);setBackgroundDraw({field:field.id,channels,id:crypto.randomUUID()});}} onRemove={async channels=>{const updated={...backgrounds,[field.id]:{...backgrounds[field.id]}};for(const ch of channels)delete updated[field.id][ch];await r.saveBackgrounds(updated,storedSpec?.confirmed_channel_ids||[]);}}/>}</section>
      </>}
    </div></aside>}
    <footer className={styles.composer}><AiAvailabilityHint onSettings={()=>dispatchPanel("open-ai")}/>{(starting?(cancelled||!!apartLine)&&!underWayLine&&!elsewhereLine:intakeAny||!!(received||intakeLine))&&<div className={styles.intake} data-under-way={!!underWayLine}>{!starting&&intakeAny&&<button type="button" aria-expanded={filesBeside} onClick={()=>dispatchPanel("toggle-imports")}>取込{intakeCount>0&&` ${intakeCount}件`}</button>}{(received||intakeLine)&&<p role="status">{received||intakeLine}</p>}{underWayLine&&<button type="button" aria-label="取り込みを中止" onClick={stopImports}>中止</button>}</div>}<button ref={besideOpener} className={styles.icon} aria-label="AIの会話を開く" aria-pressed={ai} onClick={()=>dispatchPanel("toggle-ai")}><Icon name="ai"/></button><textarea ref={composer} disabled={!aiAccess.available} aria-label="AIへの指示" placeholder={demo&&showcase.examples.length?"AIに指示（例から選択）":"AIに指示"} value={instruction} onFocus={!ai?()=>dispatchPanel("open-ai"):undefined} onChange={e=>{setHeld(null);setInstruction(e.target.value);}} onKeyDown={e=>{if(!sendsText(e))return;e.preventDefault();submit();}} rows={1}/>{held?<p role="status" className={styles.heldNote}>{held.note}</p>:remade&&<p role="status" className={styles.heldNote}>群と実験回を作り直しました</p>}<button className={styles.send} aria-label="AIへ送信" disabled={!canSend} onClick={submit}><Icon name="send"/></button></footer>
    {demo&&<DemoGuide open={guide} onClose={closeGuide} onStep={guideStep} dataset={showcase.dataset}/>}
    <input hidden type="file" multiple ref={fileInput} data-testid="file-input" disabled={intakeDisabled} onChange={e=>{setCancelled(false);add(e.target.files);e.target.value="";}}/><input hidden type="file" multiple ref={folderInput} data-testid="folder-input" disabled={intakeDisabled} onChange={e=>{setCancelled(false);add(e.target.files);e.target.value="";}}/>
  </main></CardsInView>;
}


/** The requested measures a nucleoplasm run's per-nucleus summary holds, as each nucleus's value and its text. */
const CANDIDATE_SUMMARY:Record<string,{value:(row:CompartmentSummaryRow)=>number|null;text:(value:number)=>string}>={
  nucleolar_area_fraction:{value:row=>row.nucleolar_area_fraction,text:value=>`${(value*100).toLocaleString("ja-JP",{maximumFractionDigits:1,minimumFractionDigits:1})}%`},
  nucleolar_count:{value:row=>row.nucleolar_count,text:value=>String(value)},
};

/** The per-nucleus summaries of candidate nucleoplasm runs on screen, read once per field and revision. */
/** One field of the list: its image, its short name and its state, or how many regions it has. */
const FieldCard=memo(function FieldCard({id,label,name,image,text,count,updating,atLimit,candidate,disabled,selected,shown,onOpen}:{id:string;label:string;name:string;image?:string;text:string;count:string;updating?:boolean;atLimit?:string;candidate:boolean;disabled:boolean;selected:boolean;shown:boolean;onOpen:(id:string)=>void}){
  return <button className={styles.fieldCard} disabled={disabled} aria-pressed={selected} data-shown={shown} onClick={()=>onOpen(id)} title={label}><FieldImage id={id} src={image} alt={label}/>
    <span className={styles.fieldName}>{name.split(/(?<=_)/).map((part,index)=><Fragment key={index}>{index>0&&<wbr/>}{part}</Fragment>)}</span><small>{text||<>{count}{candidate&&<><wbr/>（候補）</>}</>}</small>{updating&&<i className={styles.cardUpdating}>更新中</i>}{atLimit&&!updating&&<i className={styles.atLimit} role="img" aria-label={atLimit}><AtLimitIcon/></i>}</button>;
});

function useCandidateSummaries(load:(revision:string,field:string)=>Promise<CompartmentSummaryFile>,sources:Array<{field:string;revision:string}>){
  const wanted=JSON.stringify(sources);
  const [state,setState]=useState<Record<string,{revision:string;rows:CompartmentSummaryRow[]}>>({});
  const loader=useRef(load);
  useEffect(()=>{loader.current=load;},[load]);
  useEffect(()=>{
    let current=true;
    for(const source of JSON.parse(wanted) as Array<{field:string;revision:string}>){
      loader.current(source.revision,source.field).then(file=>{
        // Areas and counts are the same in every channel's rows; the first channel's are read.
        const rows=Object.values(file.channels)[0]?.rows??[];
        if(current)setState(previous=>({...previous,[source.field]:{revision:source.revision,rows}}));
      },()=>{/* Without the summary the table's values (or 「—」 and its reason) are shown. */});
    }
    return()=>{current=false;};
  },[wanted]);
  return Object.fromEntries(sources.flatMap(source=>{const value=state[source.field];return value?.revision===source.revision?[[source.field,value.rows]]:[];}));
}

/**
 * The public demo measures with its recorded detection conditions: they are shown as the settings of
 * the adopted result (or the saved settings before one), not offered as choices that cannot answer.
 */
function RecordedDetection({target,recipe,settings,channels,nuclear}:{target:ReviewTarget;recipe?:{defining_channel_id?:string;detector?:object};settings:RuntimeSettings;channels:ReviewField["channels"];nuclear:string}){
  const stain=(id:string)=>{const ch=channels.find(value=>value.id===id);return ch?.stain?`${ch.stain} · ${ch.id}`:id||"—";};
  const detector=(recipe?.detector??{}) as Record<string,unknown>;
  const value=(key:string,fallback:number|null,none="自動")=>{const number=key in detector?detector[key]:fallback;return typeof number==="number"?number.toLocaleString(undefined,{maximumFractionDigits:6}):none;};
  const definition=settings.nucleolarDefinition;
  const items:Array<[string,string]>=target==="nuclei"?[["核染色",stain(recipe?.defining_channel_id||nuclear)],["検出","StarDist 2D"],["確率しきい値",value("probability",settings.nuclearProbability)],["NMS しきい値",value("nms",settings.nuclearNms)],["検出用画像の長辺 / px",value("detection_max_side_px",settings.nuclearMaxSide)]]
    :target==="nucleoli"?[["核小体の定義",{dapi_poor:"核染色の低輝度領域",marker:"核小体マーカー",ncl:"NCL陽性領域"}[definition.source]],
      ...(definition.source==="dapi_poor"?[["核内中央値に対する輝度比",value("relative_threshold",definition.relative)] as [string,string]]:[["マーカー画像",stain(recipe?.defining_channel_id||definition.marker)] as [string,string]]),
      ["平滑化 σ / px",value("smoothing_sigma_px",settings.nucleolarSigma)],["核辺縁の除外 / px",value("rim_exclusion_px",settings.nucleolarRim)],["最小面積 / px²",value("minimum_area_px",settings.nucleolarMinimumArea)],["最大面積 / px²",value("maximum_area_px",settings.nucleolarMaximumArea,"上限なし")]]
    :[];
  return <>
    <p className={styles.demoNote} title="条件を変えた検出には Windows 版が必要です。">記録した条件による検出結果です。条件変更の例は「AIに指示」にあります。</p>
    {target==="nucleoplasm"?<p>採用した核から、核小体を除いた領域です。</p>:<dl className={styles.recordedSettings}>{items.map(([label,text])=><div key={label}><dt>{label}</dt><dd>{text}</dd></div>)}</dl>}
  </>;
}
/** A detector value; the public demo shows its recorded conditions as text instead (RecordedDetection). */
function NumberSetting({label,value,onChange,min,max,step=1}:{label:string;value:number|null;onChange:(value:number|null)=>void;min?:number;max?:number;step?:number}){
  return <label>{label}<input type="number" value={value??""} placeholder="自動" min={min} max={max} step={step} onChange={e=>onChange(e.target.value===""?null:Number(e.target.value))}/></label>;
}
function CellposeSettings({runtime:r,field,target,disabled,onChanged}:{runtime:Runtime;field:string;target:"cell"|"nucleoli";disabled:boolean;onChanged:()=>void}){
  const settings=r.cellposeSettings(field,target);
  return <><GpuStatus/><details><summary>検出条件</summary><fieldset className={styles.detectorSettings} disabled={disabled}>
    {target==="nucleoli"&&settings.engine==="cellpose-sam-ncl-parent"&&settings.protocol_version==="4.3.0"&&<>
    <label>核小体の検出モデル<select value={settings.model} onChange={event=>{const model=event.target.value;if(model==="cpsam_v2"||model==="ncl-r1-step0375"||model==="ncl-r1-step0750"){r.selectNclModel(field,model);onChanged();}}}>
      <option value="cpsam_v2">Cellpose-SAM（標準）</option>
      <option value="ncl-r1-step0375">Cytellect R1 / 375</option>
      <option value="ncl-r1-step0750">Cytellect R1 / 750</option>
    </select></label>
    {settings.model!=="cpsam_v2"&&<p>核小体の輪郭で追加学習したモデルです。選択したモデルは解析条件とともに保存されます。</p>}
    </>}
    {target==="nucleoli"&&settings.engine==="cellpose-sam-ncl"&&<>
    <NumberSetting label="平滑化 σ / 原画像px" value={settings.smoothing_sigma_px} min={.1} max={16} step={.1} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"smoothing_sigma_px",value);onChanged();}}}/>
    <NumberSetting label="背景推定の半径 / 原画像px" value={settings.background_radius_px} min={1} max={128} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"background_radius_px",value);onChanged();}}}/>
    </>}
    {target==="nucleoli"&&settings.engine==="cellpose-sam-ncl-parent"&&<>
    <NumberSetting label="平滑化 σ / 原画像px" value={settings.smoothing_sigma_px} min={.1} max={16} step={.1} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"smoothing_sigma_px",value);onChanged();}}}/>
    <NumberSetting label="核内背景 / 百分位" value={settings.parent_background_percentile} min={0} max={99} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"parent_background_percentile",value);onChanged();}}}/>
    <NumberSetting label="対象径 / 核の直径比" value={settings.nuclear_diameter_fraction} min={.01} max={1} step={.05} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"nuclear_diameter_fraction",value);onChanged();}}}/>
    <NumberSetting label="最低信号 / ノイズ比" value={settings.minimum_contrast_snr} min={.1} max={100} step={.5} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"minimum_contrast_snr",value);onChanged();}}}/>
    </>}
    <NumberSetting label="対象の直径 / px" value={settings.diameter_px} min={1} max={4096} onChange={value=>{r.setCellposeParameter(field,target,"diameter_px",value);onChanged();}}/>
    <NumberSetting label="輪郭の整合性しきい値" value={settings.flow_threshold} min={.01} max={10} step={.05} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"flow_threshold",value);onChanged();}}}/>
    <NumberSetting label="検出スコアのしきい値" value={settings.cellprob_threshold} min={-20} max={20} step={.5} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"cellprob_threshold",value);onChanged();}}}/>
    <NumberSetting label="最小面積 / px²" value={settings.minimum_area_px} min={1} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"minimum_area_px",value);onChanged();}}}/>
    <NumberSetting label="検出用画像の下限 / 百分位" value={settings.normalization_percentile_low} min={0} max={99.9} step={1} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"normalization_percentile_low",value);onChanged();}}}/>
    <NumberSetting label="検出用画像の上限 / 百分位" value={settings.normalization_percentile_high} min={.1} max={100} step={.1} onChange={value=>{if(value!==null){r.setCellposeParameter(field,target,"normalization_percentile_high",value);onChanged();}}}/>
  </fieldset></details></>;
}
function AssignmentEditor({field,found,runtime:r,onSave,onDone,onError}:{field:ReviewField;/** What the names and pixels say of it, until it is saved. */found?:readonly ChannelAssignment[];runtime:Runtime;onSave:(assignments:ChannelAssignment[],alone:boolean)=>Promise<void>;onDone:()=>void;onError:(s:string)=>void}){
  // Only what the researcher changes is kept here. The rest is what is known of the image now: its stains can be found and saved while
  // this is open, and an old role is then neither shown nor saved over them.
  const [changed,setChanged]=useState<Record<string,Partial<ChannelAssignment>>>({});
  const change=(id:string,value:Partial<ChannelAssignment>)=>setChanged(previous=>({...previous,[id]:{...previous[id],...value}}));
  const chosen=Object.keys(changed).find(id=>changed[id].role==="nuclear");
  const draft=field.channels.map((ch):ChannelAssignment=>{const own=found?.find(value=>value.channel_id===ch.id),role=own?.role||ch.role||"measure";
    return {channel_id:ch.id,stain:own?own.stain:ch.stain,role:chosen&&chosen!==ch.id&&role==="nuclear"?"measure":role,...changed[ch.id]};});
  const alike=r.stainedAlike(field.id),[alone,setAlone]=useState(false);
  const fromFilename=new Map(field.channels.filter(ch=>ch.stainSource==="filename").map(ch=>[ch.id,ch.stain]));
  /** What the file calls a colour whose stain nobody has named (AF647). */
  const called=new Map(field.channels.filter(ch=>!ch.stain&&ch.label!==ch.id).map(ch=>[ch.id,ch.label]));
  return <div className={styles.assignments}>{draft.map(ch=><label key={ch.channel_id}>{field.previews[ch.channel_id]&&<img src={field.previews[ch.channel_id]} alt={ch.channel_id}/>}<strong>{ch.channel_id}{called.has(ch.channel_id)&&` · ${called.get(ch.channel_id)}`}</strong><input aria-label={`${ch.channel_id}の染色名`} placeholder="染色名" value={ch.stain||""} onChange={e=>change(ch.channel_id,{stain:e.target.value||null})}/>{ch.stain&&fromFilename.get(ch.channel_id)===ch.stain&&<small className={styles.stainHint}>ファイル名から読み取った名前です。撮影記録の染色名と照合してください。</small>}<select aria-label={`${ch.channel_id}の役割`} value={ch.role} onChange={e=>{const role=e.target.value as ChannelAssignment["role"];if(role==="nuclear"&&chosen&&chosen!==ch.channel_id)change(chosen,{role:"measure"});change(ch.channel_id,{role});}}><option value="nuclear">核検出</option><option value="measure">測定</option><option value="unused">使用しない</option></select></label>)}{alike>1&&<label className={styles.alone}><input type="checkbox" checked={alone} onChange={e=>setAlone(e.target.checked)}/>この画像だけ変える</label>}<button disabled={r.busy&&!r.detecting&&!r.settingUp} className={styles.primary} onClick={()=>{void onSave(draft,alone).then(onDone).catch(e=>onError(e instanceof Error?e.message:"保存できませんでした。"));}}>保存</button></div>;
}

function ImageStage({away,planes,target,fieldId,region,rows,unread,rowsField,onRegion,onSelect,onOpen,runtime:r,editing,onEditing,colorBy,states,legend,fills,gateTable,heading,next,partition,historical,backgrounds,backgroundDraw,viewport,onViewport,composite=false,demo=false,nucleusTable,sideTable=true,onSideTable,requested,first,overlay}:ColorView&{partition?:ReactNode;composite?:boolean;
  /** The stains of the colour merge (重ねる染色, #317 D5); every stain when null. */
  overlay?:string[]|null;/** It is not on the screen. */away:boolean;
  /** The measure asked for (#317 B6): its values on every nucleus of the image, and its column first. `nucleus`: a value
   *  of each nucleus, written at the nuclei of the same run when the image shows their nucleoplasm or nucleoli. */
  requested?:{label:string;values:(fieldId:string)=>RequestedValues|undefined;nucleus?:boolean;selection?:NucleusTableSource["selection"]};first?:ReturnType<typeof regionColumn>;demo?:boolean;sideTable?:boolean;onSideTable?:(shown:boolean)=>void;rowsField:string;nucleusTable?:NucleusTableSource;planes:Array<{field:ReviewField;channel:{id:string;label?:string;stain:string|null};key:string}>;target:ReviewTarget;fieldId:string;region?:number;rows:MeasurementRow[];unread?:string;onRegion:(n:number)=>void;onSelect:(field:string,ch:string,n?:number)=>void;onOpen:(field:string,ch:string)=>void;runtime:Runtime;editing:boolean;onEditing:(v:boolean)=>void;historical:Historical|null;backgrounds:WorkspaceBackgrounds;backgroundDraw?:{field:string;requestId:string;onSave:(polygon:Point[])=>Promise<void>;onCancel:()=>void};viewport:Record<string,ReviewImageViewport|null>;onViewport:(fid:string,value:ReviewImageViewport|null)=>void}){
  const ref=useRef<HTMLDivElement>(null),[size,setSize]=useState({width:800,height:600});
  useEffect(()=>{const node=ref.current;if(!node)return;const observer=new ResizeObserver(entries=>{const {width,height}=entries[0].contentRect;setSize({width,height});});observer.observe(node);return()=>observer.disconnect();},[]);
  const single=planes.length===1;const layout=imageStageLayout(planes.map(plane=>plane.field),size);
  const showTable=sideTable&&single&&size.width-(layout.tiles[0]?.width||0)>230;
  // The workspace names the 測定値 button by where the table is (beside the image or below it).
  const roomBeside=single&&size.width-(layout.tiles[0]?.width||0)>230;
  useEffect(()=>{onSideTable?.(roomBeside);},[roomBeside,onSideTable]);
  return <div ref={ref} className={styles.stage} data-single={single} style={{"--columns":layout.columns} as CSSProperties}>
    {planes.map((plane,index)=>{
      const savedView=historical?.target===target&&historical.result.field===plane.field.id?historical:undefined,old=savedView?.result;
      const nucleus=savedView?.context?.find(outline=>outline.id===savedView.nucleus);
      const candidate=old?undefined:r.shownCandidate(plane.field.id,target),value=old||candidate||r.currentResult(plane.field.id,target),tile=layout.tiles[index];
      const editable=single&&correctable(r,plane.field.id,target,historical);
      return <div className={styles.tile} key={plane.key} style={{width:tile.width,height:tile.height}}>
        {!single&&<div className={styles.tileCaption}>{plane.field.label} · {channelName(plane.channel)}</div>}
        {plane.field.previews[plane.channel.id]?<ReviewImageCanvas
          src={plane.field.previews[plane.channel.id]} width={plane.field.width} height={plane.field.height}
          contours={value?.masks.regions||[]} classification={old||candidate?undefined:states(plane.field.id)} colorBy={colorBy} legend={old||candidate?undefined:legend(plane.field.id)} fills={old||candidate?undefined:fills(plane.field.id)} selected={plane.field.id===fieldId?region:undefined}
          label={`${plane.field.label} ${channelName(plane.channel)}`} atLimit={atLimitMark(value,shownStains(plane.field,plane.channel.id,single&&composite?compositeLayers(plane.field,overlay):undefined),targets[target])}
          onSelect={n=>onSelect(plane.field.id,plane.channel.id,n)} onOpen={!single?()=>onOpen(plane.field.id,plane.channel.id):undefined}
          editingKey={`${plane.field.id}:${target}:${value?.revision||"none"}`} {...corrections(r,plane.field.id,target,!!editable)} away={away}
          onEdit={editable?(operation,polygon,n,merged)=>r.editMask(plane.field.id,target,value!.revision,operation,polygon,n,merged):undefined}
          onDelete={editable?n=>r.correct(plane.field.id,target,value!.revision,"delete",n):undefined}
          onUndo={editable?()=>r.undo(plane.field.id,target):undefined} onRedo={editable?()=>r.redo(plane.field.id,target):undefined}
          correction={old||candidate?undefined:r.drawnEdit(plane.field.id,target)} backgroundPolygon={backgrounds[plane.field.id]?.[plane.channel.id]?.polygon} backgroundEdit={single&&backgroundDraw?.field===plane.field.id?backgroundDraw:undefined} onEditingChange={onEditing} viewport={viewport[plane.field.id]} onViewportChange={value=>onViewport(plane.field.id,value)}
          style={{width:tile.width,height:tile.imageHeight,flex:"none"}}
          outlineTone={target==="nuclei"||target==="cell"?"nuclear":"marker"}
          layers={single&&composite?compositeLayers(plane.field,overlay):undefined}
          values={(()=>{const values=requested?.values(plane.field.id);return values&&requested?{label:requested.label,text:(id:number)=>values.get(id)?.text,excluded:(id:number)=>!!values.get(id)?.excluded,every:!demo}:undefined;})()}
          anchors={requested?.nucleus&&target!=="nuclei"?(r.shownCandidate(plane.field.id,"nuclei")??r.currentResult(plane.field.id,"nuclei"))?.masks.regions:undefined}
          // Nucleoli and nucleoplasm are seen within the adopted nuclei, outlined faintly (display only).
          context={savedView?.context??(target==="nucleoli"||target==="nucleoplasm"?((candidate||!value?r.shownCandidate(plane.field.id,"nuclei"):undefined)??r.currentResult(plane.field.id,"nuclei"))?.masks.regions:undefined)} contextSelected={savedView?.nucleus??requested?.selection?.selected(plane.field.id)} contextNames={target==="nucleoli"?NUCLEOLUS_CONTEXT:undefined} onDeselect={nucleus=>{if(requested?.selection)requested.selection.select(plane.field.id,nucleus);else onSelect(plane.field.id,plane.channel.id,undefined);}} active={plane.field.id===fieldId}
          initialZoom={demo&&single?1.8:undefined} initialFocus={demo&&single?nucleus?centre(nucleus.points):densestPoint(r.currentResult(plane.field.id,"nuclei")?.masks.regions||[],plane.field.width/4):undefined}/>:<p>画像を読み込み中…</p>}
      </div>;
    })}
    {showTable&&<div className={styles.sideMeasurements}><MeasurementsPanel updating={r.updating(fieldId)} follows={r.data?.corrections} heading={heading(!!nucleusTable?.shown,rows,fieldId)} rowsField={rowsField} mode={colorBy} gate={gateTable(fieldId)} next={next} partition={partition} rows={rows} unread={unread} region={region} onRegion={onRegion} editing={editing} nucleusTable={nucleusTable} first={first}/></div>}
  </div>;
}

/** The table of what the image shows (MV-06, MV-07): its heading names per what, which stain and which values; the
 * colour mode decides the rows. Values come from the API. Shown once, beside the image or below it, with the next step. */
function MeasurementsPanel({heading,updating,follows,mode,gate,next,rows,unread,rowsField,region,onRegion,editing,nucleusTable,partition,first}:{heading:string;updating?:boolean;follows?:boolean;mode:ColorBy;gate?:NucleusTableGate;next?:NextAction|null;first?:ReturnType<typeof regionColumn>;
  rows:MeasurementRow[];unread?:string;rowsField:string;region?:number;onRegion:(n:number)=>void;editing:boolean;nucleusTable?:NucleusTableSource;partition?:ReactNode}){
  // In a comparison of images the table may list another field than the one in view: its heading names it.
  const field=rowsField?`${rowsField} · `:"";
  const nucleusRows=mode==="positivity"||!!nucleusTable?.shown;
  return <>
    <TableHeading updating={nucleusRows?undefined:updating} heading={`${field}${heading}`} next={nucleusRows&&nucleusTable&&mode!=="compartments"?null:next}>
      {mode==="outline"&&nucleusTable&&<div className={styles.tableViews} role="group" aria-label="表の切り替え"><button aria-pressed={!nucleusTable.shown} onClick={()=>nucleusTable.onShow(false)}>このチャンネル</button><button aria-pressed={nucleusTable.shown} onClick={()=>nucleusTable.onShow(true)}>核ごとの表</button></div>}
    </TableHeading>
    {mode==="compartments"?partition
    :<>
    {nucleusRows&&nucleusTable?<ConnectedNucleusTable updating={updating} follows={follows} load={nucleusTable.load} save={nucleusTable.save} field={nucleusTable.field} nuclearRevision={nucleusTable.nuclearRevision} request={nucleusTable.request} nucleolarRevision={nucleusTable.nucleolarRevision} adoption={nucleusTable.adoption} candidates={nucleusTable.candidates} channels={nucleusTable.channels} exclusion={nucleusTable.exclusion} gate={mode==="positivity"?gate:undefined} selected={nucleusTable.selection?nucleusTable.selection.selected(nucleusTable.field):region} onSelect={nucleusTable.selection?n=>nucleusTable.selection!.select(nucleusTable.field,n):onRegion} aside={next?<NextStep next={next}/>:undefined}/>
    :mode==="positivity"?<p>核ごとの判定には、核の検出と採用が必要です。</p>
    :rows.length?<MeasurementTable rows={rows} selected={region} onSelect={onRegion} first={first}/>:<p>{unread??"測定値なし"}</p>}</>}
    {editing&&<p>描画を保存するか、取り消してください。</p>}
  </>;
}


/** Closes open menus of this screen (`details[data-dismissible]`) that do not contain the pointer target. */
function closeDismissible(root:HTMLElement|null,target:Node|null=null){
  for(const menu of root?.querySelectorAll<HTMLDetailsElement>("details[data-dismissible][open]")??[])if(!target||!menu.contains(target))menu.open=false;
}
