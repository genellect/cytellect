"use client";
import {useEffect,useLayoutEffect,useRef,useState,type ReactNode} from "react";
import {channelName,unreadRows,type ReviewField,type ReviewTarget} from "@/lib/workspace/review-preview";
import {NUCLEOLUS_CONTEXT} from "@/lib/workspace/context-pick";
import {progressText} from "@/lib/workspace/run-progress";
import type {SavedResult} from "@/lib/workspace/api-adapter";
import type {useWorkspaceRuntime} from "@/lib/workspace/use-workspace-runtime";
import {fieldsIn,pairPanes,paneKey,stratumLabel,type ExperimentDesign,type FieldAssignment} from "@/lib/workspace/experiment-design";
import {decodedPreview,percentileRange,planeRange,redrawnPreview,remapTable,sharedRange} from "@/lib/shared-display";
import {regionCount} from "@/lib/workspace/result-regions";
import {ReviewImageCanvas,type ReviewImageViewport} from "./ReviewImageCanvas";
import {nucleolarBasis} from "@/lib/workspace/nucleolar-definition";
import {NoImage} from "./FieldImage";
import {compositeLayers,compositeReady,compositeStains} from "./composite-layers";
import {RequestedStrip,stripDomain,type RequestedValues} from "./RequestedStrip";
import {MeasurementTable,regionColumn} from "./MeasurementTable";
import type {RequestedMetric} from "@/lib/workspace/requested-metric";
import {ConnectedNucleusTable,type NucleusTableSource} from "./NucleusTable";
import {pairPaneLayout} from "./image-stage-layout";
import {NextStep,TableHeading,type ColorView} from "./ColorView";
import {WaitingEditLine} from "./WaitingEditLine";
import styles from "./pair-stage.module.css";

type Runtime=ReturnType<typeof useWorkspaceRuntime>;
/** How the two panes are drawn: one shared brightness range, or each image's own when that fails or the stains are
 * merged (`composite`: each stain in its own preview's range). */
export type PairDisplay={shared:boolean;/** The images are not all there yet, and none is shown. */waiting?:boolean;black?:number;white?:number;fields?:string[];composite?:boolean;stains?:Array<{name:string;black:number;white:number}>};
interface Props {
  /** The part of a field's name that differs from the others' (#326 U09). */
  shortName?:(field:{id:string;label:string})=>string;
  design:ExperimentDesign;fields:ReviewField[];runtime:Runtime;target:ReviewTarget;
  /** Which channel shows the chosen stain in an image, and whether it is that stain: an image without it (`missing`) shows another one, on its own range. */
  channelOf:(field:ReviewField)=>{channel:string;chosen:boolean;missing?:string};
  /** The stains of all images: what one is called there, and which channel shows it in an image (one_colour.py). */
  stains:{of:(fieldId:string,channel:string)=>string;in:(fieldId:string,stain:string)=>string|null};
  /** The selected field shows in its group's pane, with the selected region (the workspace's one selection). */
  selectedField?:string;region?:number;onSelect:(fieldId:string,channel:string,region?:number)=>void;
  /** A figure's source: the saved version of that field, shown instead of the adopted one (read-only). */
  historical?:Historical|null;
  onEditing:(value:boolean)=>void;
  /** Makes a group the control (genellect/cytellect#337); absent in the recorded demo, which only names it. */
  onControl?:(groupId:string)=>void;controlDisabled?:boolean;
  /** Shows another region, as the choice in the toolbar does. */
  onTarget:(target:ReviewTarget)=>void;
  /** The run shown (the toolbar chooses it), whether zoom is linked and whether each pane lists its measurements. */
  runId:string;linked:boolean;tables:boolean;onDisplay?:(value:PairDisplay|null)=>void;
  /** Both panes show the colour merge of their stains (重ねて表示, #317 B7), display only. */
  composite?:boolean;
  /** The stains of the merge (重ねる染色, #317 D5) in an image; every stain when null. */
  overlay?:(field:ReviewField)=>string[]|null;
  /** The public demo: its images show the requested value at the selected and the pointed nucleus only, as recorded. */
  demo?:boolean;
  /** The measure asked for (#317 B6): its column first in each pane's table, its values beside the selected and the
   *  pointed nucleus, and each pane's nuclei on one range shared by the panes. */
  requested?:PairRequest;
  /** The partition table of a pane's field, in the nucleolus-and-nucleoplasm colour mode (MV-05). */
  partition?:(field:ReviewField)=>ReactNode;
}

/** The requested measure as the panes show it (#317 B6). `nucleus`: a value of each nucleus, read from the nucleus table
 * of the nuclei and nucleoli on screen (`revisions`, candidates included); otherwise the region table's `first` column. */
export interface PairRequest {request:(fieldId:string)=>RequestedMetric|null;label:string;
  /** The measure's name without 「（候補）」: each pane names its own values candidates (#317 B6). */
  base?:string;
  /** The nucleus chosen while the image shows its nucleoli (U19). */
  selection?:NucleusTableSource["selection"];
  nucleus:boolean;first:ReturnType<typeof regionColumn>;
  values:(fieldId:string)=>RequestedValues|undefined;candidates?:(fieldId:string)=>RequestedValues|undefined;
  /** Whether the field's values are of nucleoli not adopted yet. */candidate?:(fieldId:string)=>boolean;revisions:(fieldId:string)=>{nuclearRevision:string;nucleolarRevision?:string;adoption?:string}|undefined}

/** Runs in which at least one group has a field, in the design's order. */
export const pairRuns=(design:ExperimentDesign)=>(design.runs??[]).filter(run=>design.groups.some(group=>fieldsIn(design,group.id,run.id).length));

/** Two groups of one independent run side by side (requirements V-01–V-04, N-08): each pane shows its
 * whole field with outlines at the scale shared by both panes and, beside or below it, that field's
 * measurements. Fields of different groups are different cells: no position correspondence is assumed,
 * and zoom is linked only on request. */
/** A saved version shown in place of the current one (「図の保存時の版」). A per-nucleus value is checked on
 * that version's structures, with its nucleus (`nucleus`) outlined among the nuclei of the same analysis (`context`). */
export interface Historical {target:ReviewTarget;result:SavedResult;context?:SavedResult["masks"]["regions"];nucleus?:number}

export function PairStage({design,fields,runtime:r,target,channelOf,stains:named,selectedField,region,historical,onSelect,onEditing,runId,linked,tables,onDisplay,composite=false,overlay=()=>null,demo=false,requested,shortName=value=>value.label,onControl,controlDisabled=false,onTarget,
  colorBy,states,legend,fills,gateTable,heading,next,partition}:Props&ColorView){
  const runs=pairRuns(design);
  const run=runs.find(value=>value.id===runId)??runs[0];
  const [chosen,setChosen]=useState<Record<string,string>>({});
  const [viewport,setViewport]=useState<Record<string,ReviewImageViewport|null>>({});
  // A field selected anywhere (the list, a pane, a figure's source) is also remembered for its group, so its
  // pane keeps showing it after the selection moves to the other pane.
  useEffect(()=>{
    const assignment:FieldAssignment|undefined=selectedField?design.fields?.[selectedField]:undefined;
    if(!assignment||!selectedField)return;
    // Remembered per group, and for a stratified design per run and stratum too.
    const key=paneKey(design,assignment.run_id,assignment.group_id,assignment.stratum_id??null);
    setChosen(previous=>previous[key]===selectedField?previous:{...previous,[key]:selectedField});
  },[selectedField,design]);
  // Control first, so the reading order matches the comparison (treatment − control). A stratified design
  // pairs the fields of the selected field's stratum only; an unassigned field is never paired.
  const layoutPanes=pairPanes(design,run?.id,selectedField,chosen);
  const stratumName=layoutPanes.stratumId?stratumLabel(design,layoutPanes.stratumId):null;
  const panes=layoutPanes.panes.map(pane=>({group:design.groups.find(value=>value.id===pane.groupId)!,ids:pane.ids,key:pane.key,
    field:fields.find(value=>value.id===pane.fieldId)}));
  const {urls,failed,range,own,shared}=usePairChannel(panes,panes.map(pane=>pane.field&&channelOf(pane.field).channel),panes.every(pane=>!pane.field||channelOf(pane.field).chosen));
  const shownFields=panes.flatMap(pane=>pane.field?[pane.field.id]:[]);
  // The colour merge (重ねて表示, #317 B7): each stain of both panes is drawn on that stain's range shared by the two
  // images (V-03), as the single stain is; a stain without a shared range is drawn on each image's own.
  const merged=composite&&panes.some(pane=>pane.field&&compositeStains(pane.field).length>1);
  const stains=merged?[...new Set(panes.flatMap(pane=>pane.field?compositeStains(pane.field,overlay(pane.field)).map(layer=>named.of(pane.field!.id,layer.channel)):[]))]:[];
  const channelsOf=(stain:string|undefined)=>panes.map(pane=>stain===undefined||!pane.field?undefined:named.in(pane.field.id,stain)??undefined);
  const layerSlots=[usePairChannel(panes,channelsOf(stains[0])),usePairChannel(panes,channelsOf(stains[1])),usePairChannel(panes,channelsOf(stains[2])),usePairChannel(panes,channelsOf(stains[3]))];
  const layersOf=(field:ReviewField,index:number)=>compositeLayers(field,overlay(field)).map(layer=>{const slot=layerSlots[stains.indexOf(named.of(field.id,layer.channel))];return {...layer,src:slot?.urls[index]??layer.src};});
  const layerRanges=stains.map((id,position)=>{const slot=layerSlots[position];return slot&&slot.shared.status==="shared"&&!slot.failed&&!slot.own?{channel:id,black:(slot.range??slot.shared).black,white:(slot.range??slot.shared).white}:null;});
  // The two images open together: one alone would stand on its own range first, and change its brightness when the other one comes.
  const there=(field:ReviewField)=>[channelOf(field).channel,...(merged?compositeStains(field,overlay(field)).map(layer=>layer.channel):[])].every(id=>!!field.previews[id]||!!field.missing?.includes(id));
  const together=panes.every(pane=>!pane.field||there(pane.field))&&!(merged?layerSlots.some(slot=>slot.own):own),[opened,setOpened]=useState("");
  if(run&&together&&opened!==run.id)setOpened(run.id);
  // For a moment at most: after it each image stands as it is, and the line above says that the ranges are not the same.
  const waiting=!!run&&!together&&opened!==run.id,opening=run?.id,someThere=panes.some(pane=>pane.field&&there(pane.field));
  useEffect(()=>{if(!waiting||!opening||!someThere)return;const timer=setTimeout(()=>setOpened(opening),TOGETHER_MS);return()=>clearTimeout(timer);},[waiting,opening,someThere]);
  const display:PairDisplay|null=!run?null:waiting?{shared:false,waiting,fields:shownFields}:merged?{shared:stains.length<=4&&layerRanges.every(Boolean),composite:true,fields:shownFields,
      stains:layerRanges.flatMap(value=>value?[{name:channelName(panes.flatMap(pane=>pane.field?.channels.filter(item=>named.of(pane.field!.id,item.id)===value.channel)??[])[0]??{id:value.channel}),black:value.black,white:value.white}]:[])}
    :shared.status==="shared"&&!failed&&!own?{shared:true,black:(range??shared).black,white:(range??shared).white,fields:shownFields}:{shared:false,fields:shownFields};
  const displayValue=JSON.stringify(display);
  // Both panes have the same size; the first one's body is measured for the shared layout.
  const body=useRef<HTMLDivElement>(null),[size,setSize]=useState({width:0,height:0}),stacked=useNarrow();
  // Measured before the first picture of the screen, so that the images have their places in it.
  useLayoutEffect(()=>{const node=body.current;if(!node)return;setSize({width:node.clientWidth,height:node.clientHeight});const observer=new ResizeObserver(entries=>{const {width,height}=entries[0].contentRect;setSize({width,height});});observer.observe(node);return()=>observer.disconnect();},[run?.id]);
  // A table is shown only where it has something to list (owner decision 2026-12-21, plan C; V-04): while no pane
  // has a result yet (registered, nuclei still being detected), the images take the whole pane.
  // A requested measure of each nucleus is read from the nuclei on screen (candidates or adopted), also on a region
  // not measured yet (the nucleoplasm before its run): its per-nucleus table counts as values.
  const perNucleus=(field:ReviewField)=>!!requested?.nucleus&&!!requested.revisions(field.id);
  const reused=(field:ReviewField)=>!demo&&r.busy&&(target==="nucleoli"||target==="nucleoplasm")?r.shownCandidate(field.id,"nuclei"):undefined;
  const listed=(field?:ReviewField)=>!!field&&(historical?.target===target&&historical.result.field===field.id||!!r.shownCandidate(field.id,target)||!!r.currentResult(field.id,target)||perNucleus(field)||!!reused(field));
  const tablesShown=tables&&panes.some(pane=>listed(pane.field));
  const layout=pairPaneLayout(panes.map(pane=>pane.field),size,tablesShown,stacked,demo?undefined:5);
  // Beside the image on a low screen the next step shares the heading's line, so the table keeps its rows (N-08).
  const lowTable=layout.placement==="side"&&size.height<LOW_PANE;
  useEffect(()=>{onDisplay?.(display);},[displayValue]);// eslint-disable-line react-hooks/exhaustive-deps
  useEffect(()=>()=>onDisplay?.(null),[]);// eslint-disable-line react-hooks/exhaustive-deps

  // Each pane shows its field's nucleus table (every stain and the confirmed nucleoli per nucleus) by default.
  const [nucleusView,setNucleusView]=useState(true);
  // The requested measure's nuclei of both panes on one range (#317 B6).
  const paneValues=panes.map(pane=>pane.field&&!(historical?.target===target&&historical.result.field===pane.field.id)?requested?.values(pane.field.id):undefined);
  const domain=stripDomain(paneValues);
  if(!run)return <p className={styles.empty}>2 つの群に画像がある実験回がありません。「実験」で群と実験回に画像を割り当ててください。</p>;
  return <div className={styles.pair} data-placement={layout.placement} data-compact={demo?undefined:""}>
    {panes.map((pane,index)=>{
      const field=pane.field,channel=field?channelOf(field).channel:"";
      // The merge shows the stains together, each in its colour.
      const absent=field&&!(merged&&compositeStains(field).length>1)?channelOf(field).missing:undefined,shownName=field?channelName(field.channels.find(ch=>ch.id===channel)??{id:channel}):"";
      // A detection preview (for example an AI proposal) is shown as in one field, read-only until adopted.
      const savedView=field&&historical?.target===target&&historical.result.field===field.id?historical:undefined,saved=savedView?.result;
      const candidate=field&&!saved?r.shownCandidate(field.id,target):undefined,value=field?saved||candidate||r.currentResult(field.id,target):undefined;
      // Outlines are corrected in each pane as in one field (the public demo explains that it does not record corrections).
      const editable=!!field&&!!value&&!saved&&!candidate&&target!=="nucleoplasm";
      const shown=field&&field.id===selectedField?region:undefined;
      const view=linked?viewport.shared:field?viewport[field.id]:undefined;
      const rows=value?.rows.filter(row=>row.channel_id===channel)??[];
      const count=value?regionCount(value):null;
      // What the nucleoli were detected from, beside their count (A02).
      const basis=field&&value&&!saved&&target==="nucleoli"?nucleolarBasis(r.shownRecipe(field.id,target),id=>channelName(field.channels.find(ch=>ch.id===id)??{id})):"";
      const select=(n:number)=>{if(field)onSelect(field.id,channel,n);};
      // The table's rows and the dots are nuclei; the image's regions are too, except while it shows nucleoli (U19).
      const selectNucleus=requested?.selection&&field?(n:number)=>requested.selection!.select(field.id,n):select;
      const shownNucleus=requested?.selection&&field?requested.selection.selected(field.id):shown;
      // The table's areas in µm² follow the field's pixel size.
      const sizeKey=field?.pixelSizeUm?`:${field.pixelSizeUm.x}x${field.pixelSizeUm.y}`:"";
      // The nucleus table: of the adopted nuclei, or, for a requested measure of each nucleus, of the nuclei on screen
      // (candidates too) when the image shows nuclei or their nucleoplasm, whose regions are numbered by nucleus.
      const nuclear=!field||saved?undefined:requested?.nucleus?requested.revisions(field.id)
        :target==="nuclei"&&!candidate&&r.currentResult(field.id,"nuclei")?{nuclearRevision:r.currentResult(field.id,"nuclei")!.revision,nucleolarRevision:r.currentResult(field.id,"nucleoli")?.revision,adoption:`aa${sizeKey}`}
        // Candidate nuclei (detected right after registration, U03) list every stain per nucleus too, as the public demo
        // opens (owner, 2026-12-21: every calculated value is shown as in the demo); they say they are candidates.
        :target==="nuclei"&&candidate&&!demo?{nuclearRevision:candidate.revision,adoption:`c-${sizeKey}`}
        // While another region is being detected in them, the nuclei's own table stays.
        :!value&&reused(field)?{nuclearRevision:reused(field)!.revision,adoption:`c-${sizeKey}`}:undefined;
      const values=paneValues[index];
      // Each pane says whether its own values are candidates (the two panes may differ).
      const requestName=requested?requested.base!==undefined&&field?`${requested.base}${requested.candidate?.(field.id)?"（候補）":""}`:requested.label:"";
      const label=`${pane.group.label}${pane.group.id===design.control_group_id?"（対照）":""}`;
      // The run's state of the field, as the header and the field list say it (#317 A3).
      const progress=field?progressText(r.progressOf(field.id,target),r.stageOf(field.id)):"";
      return <section key={pane.group.id} className={styles.pane} aria-label={label} data-strip={domain&&requested?"":undefined}>
        <div><header className={styles.paneHead}>
          <strong title={pane.group.label}>{pane.group.label}</strong>{onControl?<button type="button" className={styles.control} aria-pressed={pane.group.id===design.control_group_id} disabled={controlDisabled||pane.group.id===design.control_group_id} title="差は、処理 − 対照で示します" onClick={()=>onControl(pane.group.id)}>{pane.group.id===design.control_group_id?"対照":"対照にする"}</button>:pane.group.id===design.control_group_id&&<span className={styles.badge}>対照</span>}
          {field&&absent&&<span className={styles.absent} title={`この画像には${absent}がないため、${shownName}を表示しています`}>{absent}なし：{shownName}を表示</span>}
          {stratumName&&<span className={styles.badge} title="この実験回・この層の視野のみ表示">層：{stratumName}</span>}
          {pane.ids.length>1&&<select title={field?.label} aria-label={`${pane.group.label} の視野`} value={field?.id} onChange={event=>{const id=event.target.value;setChosen(previous=>({...previous,[pane.key]:id}));
            // The chosen field is also the selected one, so measuring and candidates act on what is shown.
            const next=fields.find(value=>value.id===id);onSelect(id,next?channelOf(next).channel:channel);}}>
            {pane.ids.map((id,position)=>{const known=fields.find(item=>item.id===id);return <option key={id} value={id} disabled={!known}>{known?shortName(known):`視野 ${position+1}（読み込み中）`}</option>;})}</select>}
          <small>{pane.ids.length} 視野{count===null?progress?"":" · 未測定":` · ${targets[target]} ${count}${basis?`（${basis}）`:""}`}{saved?" · 図の保存時の版":progress?` · ${progress}`:candidate?" · 検出候補":""}</small>
        </header>
        {field&&<WaitingEditLine key={field.id} runtime={r} field={field.id} target={target} onTarget={onTarget} brief/>}</div>
        {domain&&requested&&(values?<RequestedStrip label={requestName} values={values} domain={domain} selected={shownNucleus} onSelect={selectNucleus}/>:<div className={styles.strip}><span className={styles.stripLabel}>{requestName}</span><span>{field?"値なし":""}</span></div>)}
        <div className={styles.paneBody} ref={index===0?body:undefined}>
        <div className={styles.paneImage} style={field&&layout.scale>0?{minHeight:field.height*layout.scale}:undefined}>{!field?<p className={styles.empty}>{layoutPanes.unassigned?"選択した視野は層が未設定のため、並べて表示しません。「実験」で層を設定してください。":stratumName?`この実験回の層「${stratumName}」には、この群の画像がありません。`:"この実験回の画像がありません。"}</p>:!waiting&&urls[index]&&(!merged||compositeReady(field,overlay(field)))&&layout.scale>0?<ReviewImageCanvas
          src={urls[index]!} width={field.width} height={field.height} contours={value?.masks.regions||[]}
          values={values&&requested?{label:requestName,text:id=>values.get(id)?.text,excluded:id=>!!values.get(id)?.excluded,every:!demo}:undefined}
          // Values of each nucleus are written at the nuclei of the same run (candidates or adopted), also where the
          // nucleoplasm on screen has no region (#317 B6).
          anchors={requested?.nucleus&&target!=="nuclei"?(r.shownCandidate(field.id,"nuclei")??r.currentResult(field.id,"nuclei"))?.masks.regions:undefined}
          layers={merged&&compositeStains(field).length>1?layersOf(field,index):undefined}
          // The colour mode applies to both panes, so the two groups are read the same way (MV-01, MV-03).
          classification={saved||candidate?undefined:states(field.id)} colorBy={colorBy} legend={saved||candidate?undefined:legend(field.id)} fills={saved||candidate?undefined:fills(field.id)}
          selected={shown} label={`${pane.group.label} ${field.label}`}
          onSelect={select} editingKey={`${field.id}:${target}:${value?.revision||"none"}`}
          correction={saved||candidate?undefined:r.drawnEdit(field.id,target)} editDisabled={r.busy||!editable||!!r.waitingEdit(field.id,target)}
          onEdit={editable?(operation,polygon,n,merged)=>r.editMask(field.id,target,value!.revision,operation,polygon,n,merged):undefined}
          onDelete={editable?n=>r.correct(field.id,target,value!.revision,"delete",n):undefined}
          onUndo={editable?()=>r.undo(field.id,target):undefined} onRedo={editable?()=>r.redo(field.id,target):undefined}
          canUndo={!r.busy&&!r.waitingEdit(field.id,target)&&r.canUndo(field.id,target)} canRedo={!r.busy&&!r.waitingEdit(field.id,target)&&r.canRedo(field.id,target)} onEditingChange={onEditing}
          viewport={view??null} onViewportChange={next=>setViewport(previous=>linked?{...previous,shared:next}:{...previous,[field.id]:next})}
          outlineTone={target==="nuclei"||target==="cell"?"nuclear":"marker"}
          // The whole field at the scale both panes share (V-01), so neither view is chosen by its content.
          margin={!stacked&&layout.placement!=="side"?(size.width-field.width*layout.scale)/2:0}
          style={{width:field.width*layout.scale,height:field.height*layout.scale,flex:"none"}}
          context={savedView?.context??(target==="nucleoli"||target==="nucleoplasm"?((candidate||!value?r.shownCandidate(field.id,"nuclei"):undefined)??r.currentResult(field.id,"nuclei"))?.masks.regions:undefined)}
          contextSelected={savedView?.nucleus??requested?.selection?.selected(field.id)} contextNames={target==="nucleoli"?NUCLEOLUS_CONTEXT:undefined} onDeselect={nucleus=>{if(requested?.selection)requested.selection.select(field.id,nucleus);else onSelect(field.id,channel,undefined);}} active={!!field&&field.id===selectedField}/>:<NoImage className={styles.empty} field={field} channel={channel} onAgain={r.readMissed}/>}</div>
        {tablesShown&&field&&!value&&!nuclear&&<div className={styles.paneTable}><p className={styles.tableEmpty}>{progress||"未測定"}</p></div>}
        {tablesShown&&field&&(!!value||!!nuclear)&&<div className={styles.paneTable} role="region" aria-label={`${pane.group.label} の測定値`} tabIndex={0}>
          {/* Each table names what it lists; the next step sits once, beside the last group's table (MV-06, MV-09). */}
          {/* The next step sits once, beside the last group's table: on its summary line when the nucleus table is shown. */}
          <TableHeading heading={heading(colorBy==="positivity"||(!!nuclear&&nucleusView),rows,field.id)} short={lowTable} next={index===panes.length-1&&(lowTable||!(colorBy!=="compartments"&&nuclear&&(nucleusView||colorBy==="positivity")))?next:null}>
            {colorBy==="outline"&&nuclear&&<div className={styles.tableViews} role="group" aria-label={`${pane.group.label} の表の切り替え`}><button aria-pressed={!nucleusView} onClick={()=>setNucleusView(false)}>このチャンネル</button><button aria-pressed={nucleusView} onClick={()=>setNucleusView(true)}>核ごとの表</button></div>}
          </TableHeading>
          {colorBy==="compartments"?partition?.(field)
          :<>
          {nuclear&&(nucleusView||colorBy==="positivity")?<ConnectedNucleusTable load={r.nucleusTable} save={r.adapter.saveNucleusTable} field={field.id} nuclearRevision={nuclear.nuclearRevision} request={requested?.request(field.id)}
            nucleolarRevision={nuclear.nucleolarRevision} adoption={nuclear.adoption} candidates={requested?.candidates?.(field.id)} exclusion={field.exclusionReason} channels={field.channels} gate={colorBy==="positivity"?gateTable(field.id):undefined} selected={shownNucleus} onSelect={selectNucleus}
            aside={index===panes.length-1&&next&&!lowTable?<NextStep next={next}/>:undefined}/>
          :rows.length?<MeasurementTable rows={rows} selected={shown} onSelect={select} first={requested&&!requested.nucleus?requested.first:null}/>:<p className={styles.tableEmpty}>{unreadRows(value,field.error)??(value?"この染色の測定値はありません。":"未測定")}</p>}</>}</div>}
        </div>
      </section>;
    })}
  </div>;
}

/** So long the first of two images waits for the second one. */
const TOGETHER_MS=2000;
/** A pane lower than this (CSS px) has room for the rows only when its table's controls take no extra line. */
const LOW_PANE=400;
const targets:Record<ReviewTarget,string>={nuclei:"核",nucleoli:"核小体",nucleoplasm:"核質",cell:"細胞ROI"};

/** One stain of both panes, redrawn on the range the two previews share (V-03); with no stain, nothing is redrawn.
 * `channels`: what shows it in each pane; `same`: whether they are one stain. What is shown: the same fields, channels and display ranges are the same images, even when the runtime re-creates
 * their preview URLs (for example when the remaining fields have loaded). */
function usePairChannel(panes:Array<{field?:ReviewField}>,channels:Array<string|undefined>,same=true){
  const receipts=panes.map((pane,index)=>channels[index]?pane.field?.previewDisplay?.[channels[index]]:undefined);
  const shared=sharedRange(same?receipts:[]);
  const displayKey=JSON.stringify([panes.map(pane=>pane.field?.id??null),channels,shared,receipts.map(planeRange)]);
  return {...useSharedPreviews(panes.map((pane,index)=>channels[index]?pane.field?.previews[channels[index]]:undefined),receipts.map(planeRange),channels.some(Boolean)&&shared.status==="shared",displayKey),shared};
}

/** Phones stack the panes and scroll (the stylesheet's narrow layout). */
function useNarrow(){
  const query="(max-width:620px)";
  const [narrow,setNarrow]=useState(()=>typeof window!=="undefined"&&window.matchMedia(query).matches);
  useEffect(()=>{const media=window.matchMedia(query),update=()=>setNarrow(media.matches);update();media.addEventListener("change",update);return()=>media.removeEventListener("change",update);},[]);
  return narrow;
}

/** Pair toolbar text for the brightness transform (V-03): the shared range, or why each image uses its own. */
export function pairDisplayText(value:PairDisplay):{label:string;detail:string}{
  // Its place is kept: the row does not break anew when the images stand.
  if(value.waiting)return {label:"共通の表示範囲",detail:""};
  if(value.composite)return value.shared
    ?{label:"共通の表示範囲（染色ごと）",detail:`重ね表示の各染色を、2 画像に共通の表示範囲（${(value.stains??[]).map(stain=>`${stain.name} ${format(stain.black)}–${format(stain.white)}`).join("、")}。各染色の 2 画像の画素の 0.5〜99.5 パーセンタイル）で描画しています。範囲外の値は黒または白で表示するため、その差と表示の階調による差は、この表示では比較できません。露光・ゲインなど撮影条件の差は補正していません。`}
    :{label:"表示範囲：画像ごと",detail:"重ね表示の一部の染色は表示範囲を揃えられないため、各画像の範囲で描画しています。明るさではなく測定値で比較してください。"};
  return value.shared
    ?{label:"共通の表示範囲",detail:`2 画像を共通の表示範囲（保存値 ${format(value.black!)}–${format(value.white!)}、2 画像の画素の 0.5〜99.5 パーセンタイル）で描画しています。範囲外の値は黒または白で表示するため、その差と表示の階調による差は、この表示では比較できません。露光・ゲインなど撮影条件の差は補正していません。拡大は画素単位で揃えています。`}
    :{label:"表示範囲：画像ごと",detail:"表示範囲を揃えられないため、各画像の範囲で描画しています。明るさではなく測定値で比較してください。"};
}

const format=(value:number)=>Number.isInteger(value)?String(value):value.toPrecision(4);

/** Object URLs of previews redrawn on one shared scale (shared display range 1.1.0: percentiles of both
 * previews' stored values), with that range; the originals (and failed) when redrawing fails. */
function useSharedPreviews(sources:Array<string|undefined>,ranges:Array<{black:number;white:number}|null>,verified:boolean,key:string):{urls:Array<string|undefined>;failed:boolean;range:{black:number;white:number}|null;own?:boolean}{
  const sourceKey=sources.join("\n")+key;
  const [state,setState]=useState<{key:string;identity:string;urls:Array<string|undefined>;owned:string[];failed:boolean;range:{black:number;white:number}|null}>({key:"",identity:"",urls:[],owned:[],failed:false,range:null});
  // A redrawn pair is released only once the next one is on screen (or on unmount).
  useEffect(()=>{const owned=state.owned;return()=>owned.forEach(url=>URL.revokeObjectURL(url));},[state]);
  useEffect(()=>{
    if(!verified){return;}
    let live=true,committed=false;const created:string[]=[];
    void (async()=>{
      const shown=sources.map((src,index)=>src&&ranges[index]?{src,range:ranges[index]!}:null);
      const decoded=await Promise.all(shown.map(item=>item?decodedPreview(item.src):Promise.resolve(null)));
      const present=shown.flatMap((item,index)=>item&&decoded[index]?[{range:item.range,histogram:decoded[index]!.histogram}]:[]);
      const range=percentileRange(present.map(item=>item.histogram),present.map(item=>item.range));
      const urls=await Promise.all(decoded.map(async(value,index)=>{if(!value||!shown[index])return sources[index];const url=await redrawnPreview(value,remapTable(shown[index]!.range,range));created.push(url);return url;}));
      return {urls,range};
    })().then(({urls,range})=>{if(live){committed=true;setState({key:sourceKey,identity:key,urls,owned:created,failed:false,range});}else created.forEach(url=>URL.revokeObjectURL(url));})
      .catch(()=>{if(live)setState({key:sourceKey,identity:key,urls:sources,owned:[],failed:true,range:null});});
    return()=>{live=false;if(!committed)created.forEach(url=>URL.revokeObjectURL(url));};
  },[sourceKey]);// eslint-disable-line react-hooks/exhaustive-deps
  if(!verified)return {urls:sources,failed:false,range:null};
  if(state.key===sourceKey)return {urls:state.urls,failed:state.failed,range:state.range};
  // The same images under re-created URLs stay on screen while they are redrawn. Otherwise each image is
  // shown in its own range until the shared one is ready, and the view says so (own), so nothing blanks
  // and no image is shown under the wrong label.
  return state.identity===key?{urls:state.urls,failed:state.failed,range:state.range}:{urls:sources,failed:false,range:null,own:true};
}
