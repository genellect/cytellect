/** Comparison transport uses immutable server cohorts and explicit research decisions. */
import type {StratumRequest} from "./experiment-design";
import {API, errorCodeMessage, fetchBlob, post, request} from "../api";
import {defaultFigureEdits} from "../figure-controls";
import {comparisonMethod, type CommonComparisonRequest, type CommonPlotKind} from "../common-statistics";
import type {components} from "../generated";
import type {Job} from "../types";
import {assertWorkspaceConnection, refusedWrite, type SavedResult, type Transport, type WorkspaceSelection} from "./api-adapter";
import type {ChannelGateFilter} from "./channel-gate";

/** The stratum a cohort holds, bound to the saved design by its hash (experiment design 1.1.0). */
export type CohortStratum = StratumRequest;
export type ComparisonResult = components["schemas"]["CommonComparisonView"];
export type Metadata = components["schemas"]["RegionFieldMetadata"];
export interface ComparisonSource {field: string; revision: string; label: string; result: SavedResult; metadata: Metadata}
type Selection = CommonComparisonRequest["selection"];
export type RegionComparisonMetric = Extract<Selection, {source: "region"}>["metric"];
/** Per-nucleus values from a nucleoplasm revision's compartment-summary.json (selection 1.0.0). */
export type CompartmentComparisonMetric = Extract<Selection, {source: "compartment-summary"}>["metric"];
export const COMPARTMENT_METRICS: readonly CompartmentComparisonMetric[] = ["log2_nucleoplasm_over_nucleolus", "nucleolar_area_fraction", "nucleolar_count", "nucleolar_area_px", "nucleolar_area_um2", "nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_circularity"];
/** Nucleolar total area and shape need compartment-summary selection 1.1.0; the others keep 1.0.0. */
const NUCLEOLAR_V11: readonly string[] = ["nucleolar_area_px", "nucleolar_area_um2", "nucleolar_eccentricity", "largest_nucleolus_fraction", "nucleolar_circularity"];
/** Nuclear shape (nuclear-features/1.0.0) changes with the pixel grid: compared only with confirmed spatial sampling. */
const NUCLEAR_SHAPE: readonly string[] = ["solidity", "axis_ratio", "eccentricity", "circularity"];
/** The descriptive contract accepts the metrics exposed by this workspace. */
export function descriptiveSupported(metric:string){void metric;return true;}
const isCompartmentMetric = (metric: string): metric is CompartmentComparisonMetric => (COMPARTMENT_METRICS as readonly string[]).includes(metric);
/** One value per field from adopted nuclei, with the recorded gate for positivity. */
export type FieldSummaryMetric = "nucleus_count" | "nucleus_density_per_mm2" | "positive_count" | "positive_fraction";
export const FIELD_SUMMARY_METRICS: readonly FieldSummaryMetric[] = ["nucleus_count", "nucleus_density_per_mm2", "positive_count", "positive_fraction"];
export const isFieldSummaryMetric = (metric: string): metric is FieldSummaryMetric => (FIELD_SUMMARY_METRICS as readonly string[]).includes(metric);
export type ComparisonMetric = RegionComparisonMetric | CompartmentComparisonMetric | FieldSummaryMetric;
export type GfpGateFilter = components["schemas"]["GfpGateFilter"];
/** The researcher's GFP nucleus filter decision: the GFP channel and the designated negative-control fields. */
export interface GfpChoice {channel: string; controls: string[]; keep?: GfpGateFilter["keep"]; percentile?: number}
export type GfpSelectionChoice = GfpChoice | GfpGateFilter | {version:"1.1.0";gate_protocol:"gfp-gate/3.0.0";gfp_channel_id:string;method:"manual"|"batch_otsu";threshold:number|null;values:"raw"|"corrected";keep:"positive"|"negative";unit?:"nucleus"|"cell_roi"};
/** GFP nucleus filter 1.0.0 (gfp-gate/2.0.0). The percentile is recorded as chosen, never searched. */
/** Unresolved-nucleoli policy 1.0.0 (requirements Q-05): nuclei without an established nucleolus stay as missing. */
export const MISSING_POLICY = "unresolved-as-missing/1.0.0" as const;
export interface CompartmentLedgerEntry {nuclei: number; resolved: number; missing: Record<string, number>; excluded: number}
interface CompartmentLedger {policy: typeof MISSING_POLICY; fields: Record<string, CompartmentLedgerEntry>}

export function gfpGateFilter(choice: GfpSelectionChoice): GfpGateFilter | components["schemas"]["ExploratoryGfpGateFilter"] {
  if("version" in choice){
    if(!choice.gfp_channel_id)throw new Error("GFP のチャンネルを選んでください。");
    if(choice.version==="1.1.0"){
      if(choice.method==="manual"&&(choice.threshold===null||!Number.isFinite(choice.threshold)))throw new Error("GFP のしきい値を入力してください。");
      return {...choice,unit:choice.unit??"nucleus"};
    }
    return gfpGateFilter({channel:choice.gfp_channel_id,controls:choice.control_field_ids,percentile:choice.percentile,keep:choice.keep});
  }
  const controls = [...new Set(choice.controls)];
  if (!choice.channel || !controls.length) throw new Error("GFP のチャンネルと陰性対照の視野を選んでください。");
  const percentile = choice.percentile ?? 99;
  if (!Number.isFinite(percentile) || percentile < 50 || percentile >= 100) throw new Error("陰性対照の percentile は 50 以上 100 未満で指定してください。");
  return {version: "1.0.0", gate_protocol: "gfp-gate/2.0.0", gfp_channel_id: choice.channel, percentile, control_field_ids: controls, keep: choice.keep ?? "positive"};
}
export function comparisonSelection(regionSet: string, metric: ComparisonMetric, channel: string | null, gfp: GfpSelectionChoice | null = null, channelGate:ChannelGateFilter|null=null): Selection {
  if(gfp&&channelGate)throw new Error("核の分類を一つ選んでください。");
  if (isFieldSummaryMetric(metric)) {
    if(metric.startsWith("positive_")){
      if(!channelGate)throw new Error("陽性核数・陽性率には、チャンネルによる核の分類が必要です。");
      return {source:"field-summary",version:"1.0.0",region_set_id:regionSet,metric,positivity:channelGate};
    }
    if (gfp) throw new Error("視野あたりの核数には、GFP による核の選別を使えません。");
    if(channelGate)throw new Error("視野あたりの全核数には選別を使えません。分類を解除するか、陽性核数を選んでください。");
    return {source: "field-summary", version: "1.0.0", region_set_id: regionSet, metric};
  }
  // Without a GFP decision the selection is sent exactly as before (no gfp_gate key).
  const gate = gfp ? {gfp_gate: gfpGateFilter(gfp)} : channelGate ? {channel_gate:channelGate} : {};
  if(isCompartmentMetric(metric)&&gate.gfp_gate?.version==="1.1.0"&&gate.gfp_gate.unit==="cell_roi")throw new Error("細胞ROIのGFP分類は、核小体数・面積割合・核質／核小体比の選別には使用できません。");
  // The ratio is per channel; nucleolar count and area fraction are channel-neutral.
  if (isCompartmentMetric(metric)) {
    const channel_id = metric === "log2_nucleoplasm_over_nucleolus" ? channel : null;
    return NUCLEOLAR_V11.includes(metric)
      ? {source: "compartment-summary", version: "1.1.0", region_set_id: regionSet, metric, channel_id, ...gate}
      : {source: "compartment-summary", version: "1.0.0", region_set_id: regionSet, metric: metric as "log2_nucleoplasm_over_nucleolus" | "nucleolar_area_fraction" | "nucleolar_count", channel_id, ...gate};
  }
  return {source: "region", region_set_id: regionSet, metric, channel_id: channel, ...gate};
}
export interface ComparisonChoices {
  metric: ComparisonMetric; channel: string | null; regionSet: string; design: "independent" | "paired";
  method: "parametric" | "rank"; unitDefinition: string; pairingBasis: string;
  contrasts: string[][]; independence: boolean; acquisition: boolean; sampling: boolean; missingness: boolean;
  kind: CommonPlotKind; width: number; height: number; yLabel: string;
  /** Optional GFP nucleus filter; absent or null compares every nucleus. */
  gfp?: GfpSelectionChoice | null;
  channelGate?:ChannelGateFilter|null;
  /** Treatment − control estimates for one declared contrast [treatment, control] (comparison-estimates/1.0.0). */
  estimates?: boolean;
  /** False: a descriptive comparison (test "none") while the runs are not known to be separate (E-05). */
  inference?: boolean;
  /** How the runs were prepared (request 2.1.0, genellect/cytellect#337): the API then compares the files' acquisition
   * records and nothing is attested. Absent only for the public demo, which replays its recorded 2.0.0 requests. */
  runs?: "separate" | "shared" | "unknown" | "not_stated";
}
export function comparisonRequest(choices: ComparisonChoices): CommonComparisonRequest {
  // A declared contrast [treatment, control] is drawn control first; the contrast keeps its direction.
  const conditions = choices.estimates && choices.contrasts.length === 1 ? [choices.contrasts[0][1], choices.contrasts[0][0]] : [...new Set(choices.contrasts.flat())];
  const inference = choices.inference !== false && (choices.runs === undefined || choices.runs === "separate");
  if (choices.runs === undefined) recordedStatements(choices, inference);
  if (!choices.unitDefinition.trim()) throw new Error("実験回の情報がありません。");
  if (conditions.length < 2 || choices.contrasts.some(pair => pair.length !== 2 || pair[0] === pair[1])) throw new Error("比較する群の組を指定してください。");
  if (choices.design === "paired" && !choices.pairingBasis.trim()) throw new Error("対応の根拠を指定してください。");
  const settings = inference ? comparisonMethod(choices.method, choices.design, conditions.length)! : {version: "2.0.0" as const, test: "none" as const, omnibus: null};
  const design = {kind: choices.design, unit_definition: choices.unitDefinition.trim(), pairing_basis: choices.design === "paired" ? choices.pairingBasis.trim() : null};
  return {mode: "region-experimental-unit", ...settings, ...(choices.runs ? {version: "2.1.0" as const} : {}),
    selection: comparisonSelection(choices.regionSet, choices.metric, choices.channel, choices.gfp ?? null,choices.channelGate??null),
    design: choices.runs ? {...design, runs: choices.runs} : {...design, confirmed: true},
    conditions, comparison_family: {family_id: "workspace-planned", kind: "planned", control: null, contrasts: choices.contrasts},
    ...(choices.runs ? {acquisition_review: {basis: "file-records" as const, version: "acquisition-record/1.0.0" as const}}
      : {acquisition_review: {confirmed: true, basis: choices.metric === "area_um2" ? "calibrated-area" as const : "same-settings" as const, field_batches: {}, spatial_sampling_confirmed: choices.sampling}, missingness_confirmed: true as const}),
    aggregation: "field-median_sample-mean_unit-mean-v1", missingness_policy: "available-observations_require-unexcluded-units-v1",
    plot: {...defaultFigureEdits(), kind: choices.kind, preset: "custom", language: "en", histogram_bins: 10,
      width_inches: choices.width / 25.4, height_inches: choices.height / 25.4, y_label: choices.yLabel},
    ...(choices.estimates && conditions.length === 2 && choices.contrasts.length === 1 ? {estimates: "comparison-estimates/1.0.0" as const} : {}),
  };
}
/** The statements a recorded 2.0.0 request holds; the demo states them as its tour did. */
function recordedStatements(choices: ComparisonChoices, inference: boolean) {
  if ((inference && !choices.independence) || !choices.acquisition || !choices.missingness || !choices.unitDefinition.trim()) throw new Error("独立性・撮影条件・採否を確認してください。");
  if ((choices.metric === "area_px" || choices.metric.includes("integrated") || choices.metric === "nucleolar_count" || choices.metric === "nucleolar_area_fraction" || NUCLEOLAR_V11.includes(choices.metric) || NUCLEAR_SHAPE.includes(choices.metric) || isFieldSummaryMetric(choices.metric)) && !choices.sampling) throw new Error("画素の大きさと空間サンプリングを確認してください。");
}
export function createComparisonAdapter(overrides: Partial<Transport> = {}) {
  // A statistics job ends within seconds: its completion is checked every 0.5 s (genellect/cytellect#317 A5).
  const client = {request, post, blob: fetchBlob, wait: () => new Promise<void>(resolve => setTimeout(resolve, 500)), ...overrides};
  const pending = new Map<string, {job_id: string; revision_id?: string} | "uncertain">();
  const check = () => {if (typeof window !== "undefined") assertWorkspaceConnection(window.location.hostname, API);};
  async function accepted(workspace: string, path: string, body: unknown, identity: unknown = body) {
    check(); const key = JSON.stringify([path, identity]); let record = pending.get(key);
    if (record === "uncertain") throw new Error("受付状態が不明です。再読み込みで保存済みの処理を確認してください。");
    if (!record) {
      pending.set(key, "uncertain");
      record = await client.post<{job_id: string; revision_id?: string}>(path, body).catch(error => {if (refusedWrite(error)) pending.delete(key); throw error;});
      pending.set(key, record);
    }
    for (;;) {
      const jobs = await client.request<Job[]>(`/v1/workspaces/${workspace}/jobs`);
      const job = jobs.find(value => value.id === record.job_id);
      if (!job) throw new Error("保存された処理が見つかりません。");
      if (job.state === "succeeded") return record;
      if (job.state === "failed" || job.state === "cancelled") {pending.delete(key); throw new Error(job.error ? errorCodeMessage(job.error) : "処理を中止しました。");}
      await client.wait();
    }
  }
  return {
    async metadata(workspace: string, sources: ComparisonSource[], selection: WorkspaceSelection | null = null) {
      check();
      const revisions = await client.request<Array<{id: string; state: string; created: number; config: {workspace_selection?: WorkspaceSelection; cohort_sources?: Record<string, {revision_id: string}>; field_snapshot?: Record<string, {metadata: Metadata}>}}>>(`/v1/workspaces/${workspace}/revisions`);
      const match = revisions.filter(revision => revision.state === "succeeded" && (!selection || JSON.stringify(revision.config.workspace_selection) === JSON.stringify(selection)) && revision.config.cohort_sources && Object.keys(revision.config.cohort_sources).length === sources.length && sources.every(source => revision.config.cohort_sources?.[source.field]?.revision_id === source.revision)).toSorted((a,b) => b.created - a.created)[0];
      if (!match || !sources.every(source => match.config.field_snapshot?.[source.field])) return null;
      return {revision: match.id, fields: Object.fromEntries(sources.map(source => [source.field, match.config.field_snapshot![source.field].metadata]))};
    },
    async history(workspace: string) {
      check(); const jobs = await client.request<Job[]>(`/v1/workspaces/${workspace}/jobs`);
      return jobs.filter(job => job.kind === "statistics" && job.analysis_mode === "region-experimental-unit" && (job.analysis_version === "2.0.0" || job.analysis_version === "2.1.0") && job.state === "succeeded").toSorted((a,b) => b.created - a.created);
    },
    async saved(job: Job) {
      check(); const result = await client.request<ComparisonResult>(`/v1/jobs/${job.id}/common-statistics`);
      if (result.revision_id !== job.revision_id || result.region_comparison_version !== "2.0.0") throw new Error("保存された比較の出典が一致しません。");
      return {job: job.id, result};
    },
    /** Per field: all nuclei, those with an established nucleolus, the missing ones by reason (Q-05). */
    async compartmentLedger(revision: string, field: string) {
      check(); return (await client.request<CompartmentLedger>(`/v1/revisions/${revision}/compartment-ledger?field_id=${encodeURIComponent(field)}`)).fields;
    },
    /** ``stratum``: the one declared stratum of a stratified design (experiment design 1.1.0); the API checks it against the saved design. */
    async cohort(workspace: string, sources: ComparisonSource[], metadata: Record<string, Metadata>, selection: WorkspaceSelection | null = null, missingPolicy: typeof MISSING_POLICY | null = null, allowSingle=false, stratum: CohortStratum | null = null) {
      if (sources.length < (allowSingle?1:2) || new Set(sources.map(source => source.field)).size !== sources.length) throw new Error(allowSingle?"採用した視野を選択してください。":"異なる視野を2件以上選択してください。");
      check(); const current = await client.request<{active_revision: string | null}>(`/v1/workspaces/${workspace}`);
      const result = await accepted(workspace, `/v1/workspaces/${workspace}/region-cohorts`, {expected_active_revision_id: current.active_revision, ...(selection ? {workspace_selection: selection} : {}), sources: sources.map(source => ({field_id: source.field, revision_id: source.revision})), metadata, ...(missingPolicy ? {compartment_missing: missingPolicy} : {}), ...(stratum ? {stratum} : {})}, {sources: sources.map(source => [source.field, source.revision]), metadata, selection, missingPolicy, stratum});
      if (!result.revision_id) throw new Error("集合の解析版がありません。");
      return result.revision_id;
    },
    /** ``missing``: the confirmed per-field missing nuclei by reason, when unresolved nucleoli stay as missing. */
    async review(revision: string, confirmed: boolean, missing: Record<string, Record<string, number>> | null = null) {
      if (!confirmed) throw new Error("画像・領域と採否の確認が必要です。");
      check(); await client.post(`/v1/revisions/${revision}/review`, {accept_invalidated_fields: [], ...(missing ? {compartment_missing: {policy: MISSING_POLICY, confirmed: missing}} : {})});
    },
    async compare(workspace: string, revision: string, spec: CommonComparisonRequest) {
      const job = await accepted(workspace, `/v1/revisions/${revision}/common-statistics`, spec);
      const result = await client.request<ComparisonResult>(`/v1/jobs/${job.job_id}/common-statistics`);
      if (result.revision_id !== revision || result.analysis_kind !== "region-comparison" || result.region_comparison_version !== "2.0.0") throw new Error("比較結果の出典が一致しません。");
      return {job: job.job_id, result};
    },
  };
}
