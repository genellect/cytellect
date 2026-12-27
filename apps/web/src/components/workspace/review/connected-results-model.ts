import type {MeasurementRow} from "../../../lib/workspace/api-adapter";
import {comparisonRequest, comparisonSelection, FIELD_SUMMARY_METRICS, type ComparisonChoices, type ComparisonMetric, type Metadata, type GfpSelectionChoice} from "../../../lib/workspace/comparison-adapter";
import {metricUsesChannel} from "../../../lib/workspace/metric-catalog";
import {defaultFigureEdits} from "../../../lib/figure-controls";
import type {AssociationRequest} from "../../../lib/common-statistics";
import type {ChannelGateFilter} from "../../../lib/workspace/channel-gate";

export type ResultOperation = "distribution" | "comparison" | "association";
export const emptyMetadata: Metadata = {condition:null,sample:null,experimental_unit:null,pair:null,acquisition_date:null,repeat_length:null};
/** The metric a saved statistics block names, in the selector's terms; null when none was named (a proposal with no metrics). */
export function restoredMetric(statistics:{metric?:string|null}):string|null{
  if(!statistics.metric)return null;
  return statistics.metric==="ncl_log2_nucleoplasm_over_nucleoli"?"log2_nucleoplasm_over_nucleolus":statistics.metric;
}
/** The numeric renderer names its explicitly declared formats figure.<format>. */
export function numericFigureFiles(figure:{source_files?:string[];formats?:string[]}):string[]{
  return [...new Set([...(figure.source_files||[]),...(figure.formats||[]).filter(format=>["svg","pdf","png"].includes(format)).map(format=>`figure.${format}`)])];
}
/** The finished jobs that show each saved result: its figures drawn again and its own statistics job, newest first, and
 * the results by their newest. A result redrawn many times is one of them, and its newest job that can be read shows it. */
export function savedResultJobs<T extends {id:string;kind:string;state:string;created:number;source_job_id?:string|null}>(jobs:T[]):T[][]{
  const results=new Map<string,T[]>();
  for(const job of jobs.filter(value=>value.state==="succeeded"&&(value.kind==="statistics"||value.kind==="figure-render")).sort((a,b)=>b.created-a.created)){
    const result=job.source_job_id??job.id;results.set(result,[...results.get(result)??[],job]);
  }
  return [...results.values()];
}
/** The figure's drawings on screen, one per page. The fields behind a comparison (fields.svg) are a check inside the
 * result, not a page (owner decisions 15, 19). */
export function figurePages(sourceFiles:string[]):string[]{
  return sourceFiles.filter(name=>name.endsWith(".svg")&&name!=="fields.svg");
}
/** The saved PNG of the page shown as `svg`, by the saved list (figure.png, or figure-002.png for a page of
 * distributions). Undefined while that page has no PNG yet: another page's is never taken for it. */
export function pagePng(sourceFiles:string[],svg?:string):string|undefined{
  const name=svg?svg.replace(/\.svg$/,".png"):"figure.png";
  return sourceFiles.includes(name)?name:undefined;
}
/** One field of the saved mask-correction ledger (server-computed from the recorded edits). */
export interface MaskCorrectionRow {field_id:string;status:"recorded"|"not_recorded";initial_regions:number|null;deleted_regions:number;added_regions:number;redrawn_regions:number;split_regions:number;merged_regions:number}
const corrections=[["deleted_regions","削除"],["added_regions","追加"],["redrawn_regions","描き直し"],["split_regions","分割"],["merged_regions","結合"]] as const;
/** The saved hand edits of one field in one cell (「最初 350 · 削除 1」), so the table keeps one column for them. */
export function maskCorrectionText(row:MaskCorrectionRow):string{
  if(row.status!=="recorded")return "記録なし";
  const parts=corrections.filter(([key])=>row[key]>0).map(([key,label])=>`${label} ${row[key]}`);
  return parts.length?[`最初 ${row.initial_regions}`,...parts].join(" · "):"なし";
}
/** Field rows with the saved hand edits beside the exclusion counts; a deletion is not an exclusion. */
export function withMaskCorrections(rows:Record<string,unknown>[],saved?:{fields:MaskCorrectionRow[]}|null):Record<string,unknown>[]{
  if(!saved)return rows;
  const byField=new Map(saved.fields.map(row=>[row.field_id,row]));
  return rows.map(row=>{const field=byField.get(String(row.field_id));return field?{...row,manual_edits:maskCorrectionText(field)}:row;});
}
export interface ResultDesign {
  operation: ResultOperation; metric: string; channel: string | null; regionSet: string;
  paired: boolean; rank: boolean; unit: string; pairing: string;
  /** What the request says (statistics-readiness.ts); 統計 asks for none of it. */
  independence: boolean; acquisition: boolean; sampling: boolean; missingness: boolean;
  contrasts: string[][]; xMetric: string; xChannel: string | null;
  gfp?: GfpSelectionChoice | null;
  channelGate?:ChannelGateFilter|null;
  /** Request treatment − control estimates (a declared two-group design). */
  estimates?: boolean;
  /** False while the runs are not known to be separate: compare descriptively, without a test. */
  inference?: boolean;
  /** The runs' preparation (request 2.1.0 and 1.2.0); absent for the recorded demo. */
  runs?: "separate" | "shared" | "unknown" | "not_stated";
}
export type RenderPlot = ReturnType<typeof defaultFigureEdits> & {
  kind: "distribution" | "paired" | "box" | "violin" | "scatter" | "histogram" | "superplot" | "unit-mean-bar";
  preset: "custom"; language: "en"; y_min?: number; y_max?: number;point_size?:number;
  style?:{version:"1.0.0";series_colors:Record<string,string>;show_legend:boolean};
  y_tick_step?:number|null;
  /** The publication figure's presentation (common-statistics figure 2.0.0); omitted values follow the result. */
  presentation?:{version:"1.0.0";observations?:"points"|"violin"|"box"|"none"|null;color_by?:"run"|"group"|null;annotation:"value"|"stars"|"none";size:"panel"|"single-column"|"double-column"|"custom";composition:"quantification"|"images-quantification";image_fields?:Record<string,string>;outlines:boolean};
  axes?:{version:"1.0.0";x_scale:"linear"|"log10"|"log2";y_scale:"linear"|"log10"|"log2";x_min:number|null;x_max:number|null;x_tick_step:number|null};
};
const metrics = new Set(["area_px","area_um2","mean","median","integrated","mean_corrected","median_corrected","integrated_corrected","nucleolar_count","nucleolar_area_fraction","log2_nucleoplasm_over_nucleolus","nucleolar_area_px","nucleolar_area_um2","nucleolar_eccentricity","nucleolar_circularity","largest_nucleolus_fraction","solidity","axis_ratio","eccentricity","circularity",...FIELD_SUMMARY_METRICS]);
export function resultSelection(design: Pick<ResultDesign,"regionSet"|"metric"|"channel"|"gfp"|"channelGate">) {
  if (!metrics.has(design.metric)) throw new Error("対応する測定項目を選択してください。");
  return comparisonSelection(design.regionSet, design.metric as ComparisonMetric, metricUsesChannel(design.metric) ? design.channel : null, design.gfp??null,design.channelGate??null);
}
/** An association plots two region measurements; per-nucleus nucleolar summaries cannot be an axis. */
export function associationSupported(design: Pick<ResultDesign,"regionSet"|"metric"|"channel"|"gfp"|"channelGate">) {
  try {return resultSelection(design).source === "region";} catch {return false;}
}
/** Horizontal-axis measurements that differ from the vertical one. */
export function associationAxes(metric: string, channel: string|null, xChannel: string|null) {
  return ["area_px","mean","median","integrated"].filter(value=>value!==metric||(!value.startsWith("area_")&&xChannel!==channel));
}
/** How many of a group's adopted regions reach the highest brightness that their image can hold in a channel: what lies above it was cut
 * off, so they are at least as bright as measured. It is said beside the choice and holds back no analysis. `unknown`: regions of
 * images whose files do not say where that limit lies. */
export interface AtLimit {group: string; count: number; of: number; unknown: number}
export function regionsAtLimit(sources: Array<{field: string; result?: {rows: MeasurementRow[]; exclusions?: Array<{region_id: number | null}>}}>, fields: Record<string, {condition?: string | null}>, metric: string, channel: string | null, channelIn: (field: string, stain: string) => string | null = (_field, stain) => stain): AtLimit[] {
  const groups = new Map<string, AtLimit>();
  if (!channel || !metricUsesChannel(metric)) return [];
  for (const source of sources) {
    const group = fields[source.field]?.condition?.trim(), measured = channelIn(source.field, channel), excluded = new Set((source.result?.exclusions ?? []).map(item => item.region_id));
    if (!group || measured === null) continue;
    const own = groups.get(group) ?? {group, count: 0, of: 0, unknown: 0};
    for (const row of source.result?.rows ?? []) if (row.channel_id === measured && !excluded.has(row.region_id)) {
      own.of++;
      if ((row.storage_limit_fraction ?? 0) > 0 || (row.acquisition_saturation_fraction ?? 0) > 0) own.count++;
      else if (row.storage_limit_fraction == null && row.acquisition_saturation_fraction == null) own.unknown++;
    }
    groups.set(group, own);
  }
  return [...groups.values()];
}
/** The same of the regions that a saved result analysed, as the service counted them, in the order of its groups. */
export interface Saturation {condition: string | null; regions: number; saturated: number; unknown: number}
export const resultAtLimit = (saturation: readonly Saturation[] | null | undefined, order: readonly string[] = []): AtLimit[] => [...saturation ?? []].sort((one, other) => order.indexOf(one.condition ?? "") - order.indexOf(other.condition ?? "")).map(({condition, regions, saturated, unknown}) => ({group: condition ?? "", count: saturated, of: regions, unknown}));
/** 「明るさが上限に達した核：DMSO 3 個（1%）、ActD 0 個」; empty when no group has any. Of a group whose limit is known for some
 * regions alone, both are said, as in the figure's Methods: 「DMSO 3 個（1%）と不明 150 個（50%）」. */
export function atLimitLine(groups: readonly AtLimit[], region: string): string {
  if (!groups.some(({count, unknown}) => count > 0 || unknown > 0)) return "";
  const share = (count: number, of: number) => count * 100 < of ? "1% 未満" : `${Math.round(count * 100 / of)}%`;
  const number = (count: number, of: number) => count ? `${count} 個（${share(count, of)}）` : "0 個";
  return `明るさが上限に達した${region}：${groups.map(({group, count, of, unknown}) => `${group && `${group} `}${unknown && unknown === of ? "不明" : `${number(count, of)}${unknown ? `と不明 ${number(unknown, of)}` : ""}`}`).join("、")}`;
}
/** Figure series are exactly the analysed groups: fields for a distribution, the
 * checked groups for a comparison (as sent in the request), all groups for an association. */
export function resultSeries(operation: ResultOperation, sourceFields: string[], conditions: string[], contrasts: string[][]): string[] {
  if (operation === "distribution") return sourceFields;
  if (operation === "association") return conditions;
  const compared = new Set(contrasts.flat());
  return [...conditions.filter(value => compared.has(value)), ...[...compared].filter(value => !conditions.includes(value))];
}
/** An edited order never adds or keeps a series outside the analysed groups. */
export function seriesOrder(order: string[], series: string[]): string[] {
  return order.length ? [...new Set([...order.filter(key => series.includes(key)), ...series.filter(key => !order.includes(key))])] : [];
}
/** The first figure of a comparison: a declared two-group experiment is drawn by run (fields, run
 * values, lines per run, mean and 95% CI; requirements F-01); other comparisons keep their default. */
/** Every comparison opens on the run hierarchy: each observation, each run, the mean of runs (F-01, FQ-01). */
export function comparisonKind(): "superplot" {
  return "superplot";
}
export function resultRequest(design: ResultDesign, fields: Record<string, Metadata>, plot: RenderPlot) {
  const selection = resultSelection(design);
  if (design.operation === "distribution") return {mode:"descriptive",selection,group_by:"field",figure_policy:{version:"2.0.0",layout:"field-pages"},plot:{...plot,kind:"distribution"}};
  // A request without the runs' preparation is a recorded one of the demo: it holds the statements of its recording.
  if (!design.runs && (!design.acquisition || !design.missingness)) throw new Error("記録された撮影条件がありません。");
  if (!design.runs && design.operation === "association" && !design.independence) throw new Error("記録された実験回の独立性がありません。");
  const compared=Object.entries(fields).filter(([fid])=>!(design.channelGate?.control_field_ids??[]).includes(fid)).map(([,value])=>value);
  const conditions = [...new Set(compared.map(value=>value.condition?.trim()).filter((value):value is string=>!!value))];
  if (compared.some(value=>!value.condition?.trim() || !value.sample?.trim() || !value.experimental_unit?.trim()
    // The recorded demo's requests name a date for every stain; elsewhere the API reads it from the files (#337).
    || (!design.runs && (metricUsesChannel(design.metric) || design.metric.startsWith("positive_") || (design.operation === "association" && metricUsesChannel(design.xMetric))) && !value.acquisition_date?.trim())
    || (design.operation === "comparison" && design.paired && !value.pair?.trim()))) throw new Error(design.runs?"視野の群と実験回を入力してください。":"視野の群・試料・実験回と、必要な撮影日・対応ペアを入力してください。");
  if (design.operation === "comparison") {
    const choices: ComparisonChoices = {metric:design.metric as ComparisonMetric,channel:design.channel,regionSet:design.regionSet,
      design:design.paired?"paired":"independent",method:design.rank?"rank":"parametric",unitDefinition:design.unit,pairingBasis:design.pairing,
      contrasts:design.contrasts,independence:design.independence,acquisition:design.acquisition,sampling:design.sampling,missingness:design.missingness,
      kind:comparisonKind(),width:plot.width_inches*25.4,height:plot.height_inches*25.4,yLabel:plot.y_label,gfp:design.gfp,channelGate:design.channelGate,estimates:design.estimates,runs:design.runs,inference:design.inference!==false&&!exploratoryPositivity(design.metric,design.channelGate)};
    const request = comparisonRequest(choices);
    return {...request,plot:{...request.plot,...plot,kind:comparisonKind()}};
  }
  const x = resultSelection({...design,metric:design.xMetric,channel:design.xChannel});
  if (selection.source !== "region" || x.source !== "region") throw new Error("相関には同じ領域の面積・輝度を選択してください。");
  if (JSON.stringify(x) === JSON.stringify(selection)) throw new Error("横軸と縦軸に異なる測定項目を選択してください。");
  const unit = design.unit.trim(), method = design.rank ? "spearman" as const : "pearson" as const;
  const request: AssociationRequest = {mode:"region-association",x_selection:x,y_selection:selection,conditions,
    // Runs not known to be separate, or too few of them, are drawn without a coefficient or a test (1.2.0).
    ...(design.runs ? {version:"1.2.0" as const,design:{kind:"independent" as const,runs:design.runs,unit_definition:unit,pairing_basis:null},
      acquisition_review:{basis:"file-records" as const,version:"acquisition-record/1.0.0" as const},method:design.runs==="separate"&&design.inference!==false?method:"none" as const}
    : {version:design.gfp||design.channelGate?"1.1.0" as const:"1.0.0" as const,design:{kind:"independent" as const,confirmed:true as const,unit_definition:unit,pairing_basis:null},
      acquisition_review:{confirmed:true as const,basis:"same-settings" as const,field_batches:{},spatial_sampling_confirmed:design.sampling},missingness_confirmed:true as const,method}),
    scope:"per-condition",pooling_confirmed:false,
    aggregation:"field-median_sample-mean_unit-mean-v1",missingness_policy:"require-matched-unexcluded-units-v1",plot:{...plot,kind:"scatter"}};
  return request;
}

/** The size in mm a figure is drawn at while none is chosen: a page of distributions, or one publication figure. */
export const pageSize = (page: string) => page === "distribution" ? {width:183,height:100} : {width:89,height:60};
/** The size chosen for a saved figure, or null when it was drawn at a page's own size: that size belongs to its kind of
 * figure, so a comparison calculated after a distribution is not drawn as wide as the page (its text would shrink). */
export function chosenSize(plot: {width_inches:number;height_inches:number}): {width:number|null;height:number|null} {
  const width = plot.width_inches * 25.4, height = plot.height_inches * 25.4;
  return ["distribution", "comparison"].some(page => Math.abs(pageSize(page).width - width) < .05 && Math.abs(pageSize(page).height - height) < .05)
    ? {width:null,height:null} : {width,height};
}
export function checkedPlot(width:number,height:number,fontSize:number,xLabel:string,yLabel:string,yMin:string,yMax:string): RenderPlot {
  const min=yMin.trim()?Number(yMin):undefined, max=yMax.trim()?Number(yMax):undefined;
  if (![width,height,fontSize].every(Number.isFinite) || width<30 || width>406.4 || height<25.4 || height>170 || fontSize<5 || fontSize>24
    || (min!==undefined&&!Number.isFinite(min)) || (max!==undefined&&!Number.isFinite(max)) || (min!==undefined&&max!==undefined&&min>=max)) throw new Error("図の寸法・文字サイズ・縦軸の範囲を確認してください。");
  return {...defaultFigureEdits(),kind:"distribution",preset:"custom",language:"en",width_inches:width/25.4,height_inches:height/25.4,font_size:fontSize,x_label:xLabel,y_label:yLabel,
    ...(min!==undefined?{y_min:min}:{}),...(max!==undefined?{y_max:max}:{})};
}

/** Saved per-field medians laid out by independent run and group (control first). Presentation
 * only: no value is combined, so a design whose independence is unconfirmed can still be read. */
export interface RunTable {groups:Array<{id:string;label:string}>;runs:Array<{id:string;label:string;cells:Array<Array<number|null>>}>}
export function runTable(design:{groups:Array<{id:string;label:string}>;control_group_id?:string|null;runs?:Array<{id:string;label:string}>|null;fields?:Record<string,{group_id:string;run_id:string}>|null},
  summary:Array<Record<string,unknown>>):RunTable|null{
  const groups=[...design.groups].sort((a,b)=>Number(b.id===design.control_group_id)-Number(a.id===design.control_group_id));
  const assigned=design.fields??{};
  const runs=(design.runs??[]).map(run=>({id:run.id,label:run.label,cells:groups.map(group=>summary
    .filter(row=>typeof row.field_id==="string"&&assigned[row.field_id]?.run_id===run.id&&assigned[row.field_id]?.group_id===group.id)
    .map(row=>typeof row.median==="number"&&Number.isFinite(row.median)?row.median:null))})).filter(run=>run.cells.some(cell=>cell.length));
  return groups.length>1&&runs.length?{groups,runs}:null;
}

/** A positive count or fraction judged by a threshold that no negative control fixed (manual, Otsu) is
 * exploratory: it is described (test "none"), never tested. The API refuses a test for it. */
export function exploratoryPositivity(metric:string,gate:{method:string}|null|undefined){
  return metric.startsWith("positive_")&&!!gate&&gate.method!=="negative_control";
}

export type FigureComposition = "quantification" | "images-quantification";
/** The figure part of a saved specification, as far as it decides how the figure opens. */
export interface SavedFigureDraft {composition_by?: "researcher" | "proposal" | null; plot?: {kind: string; width_inches: number; height_inches: number; presentation?: {composition?: FigureComposition} | null} | null}
/** A plot nobody chose: the API used to write its defaults (a 7 × 3 inch distribution) where none was sent (#347). */
export function defaultPlot(plot: SavedFigureDraft["plot"]): boolean {
  return !!plot && plot.kind === "distribution" && !plot.presentation && Math.abs(plot.width_inches - 7) < .001 && Math.abs(plot.height_inches - 3) < .001;
}
/** The composition a saved specification asks for (#347): what the researcher chose, else the applied AI answer's, else
 * what was saved with the figure; undefined when nothing decides it. A draft saved before `composition_by` keeps its
 * saved composition until the next answer is applied. */
export function draftComposition(figure: SavedFigureDraft | null | undefined, proposed: FigureComposition | null | undefined): FigureComposition | undefined {
  const saved = figure?.plot?.presentation?.composition;
  if (figure?.composition_by === "proposal" && proposed) return proposed;
  return saved ?? proposed ?? undefined;
}
