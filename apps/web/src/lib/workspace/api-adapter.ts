/** Real workspace transport. Pixels, masks, summaries and figures remain server-owned. */
import type {AcquisitionOverview} from "./acquisition";
import { API, API_CONFIGURED, ApiError, CLOUD_MODE, errorCodeMessage, fetchBlob, post, request } from "../api";
import { showcaseActive } from "../showcase";
import { descriptiveFigureView, type DescriptiveResult } from "../descriptive-view";
import type { components } from "../generated";
import type { Job, Point, Workspace } from "../types";
import {WAITING_MESSAGES} from "../cloud-messages";
import {editOutcome, FieldFailure, sendEdit} from "./region-edit-refusal";
import { includePreviews } from "./ai-settings";
import type { ChannelDefinition, GroupedField, Grouping } from "./grouping";
import type {NclObjectProcessingDetector} from "./nucleolar-definition";
import type {AnyCellposeProcessingDetector} from "./cellpose-settings";
import type { ProposalProcessing, NuclearProcessingDetector, SignalProcessingDetector } from "./proposal-processing";
import {localProposal, type ProposalChannelLink} from "./proposal-mapping";
import type {FieldResult, ResultSummary} from "./result-regions";

/** Where the researcher asked an image to go (a run and group of the experiment design). */
export interface IntakeTarget {run_id: string; group_id: string; sample: string | null}
/** What the app recorded about one attempted field (#284): its files, how far it got and why it stopped. Values
 * that do not apply are omitted, as the API stores them. File names are research data and stay on this PC. */
export interface IntakeRecord {names: string[]; state: "pending" | "rejected" | "registered"; stage?: "inspect" | "register"; code?: string; target?: IntakeTarget; separate?: true}
/** What registration would make of one selected file (#284 W4): image, 32-bit integer label image or unreadable, with
 * registration's reason code, the shape, type, OME channel names, SHA-256 and a small display PNG. The API stores nothing. */
export type IntakeInspection = components["schemas"]["IntakeInspection"];
/** The registration route a file would take: grayscale, RGB display image or OME (`tiffInputMode`, `tiffHasOmeMetadata`). */
export type IntakeKind = IntakeInspection["kind"];
export interface SelectionEntry {id: string; field_id: string | null; revision_id: string | null; exclusion_reason: string | null; target_revisions?: Partial<Record<"nuclei" | "gfp" | "ncl" | "nucleoli" | "nucleoplasm" | "cell", string>>; intake?: IntakeRecord}
export interface WorkspaceSelection {version: number; entries: SelectionEntry[]}
export interface ChannelAssignment {channel_id: string; stain: string | null; role: "nuclear" | "measure" | "unused"}
export interface ChannelAssignmentGroup {id:string;field_ids:string[];channel_ids:string[];assignments:ChannelAssignment[]}
export interface ChannelAssignments {version: number; assignments: ChannelAssignment[];groups?:ChannelAssignmentGroup[];global_field_ids?:string[]}
export interface FieldLinks {version:number;entries:Array<{field_id:string;kind:"analysis"|"reference";reference_for_field_id:string|null;previous_exclusion?:string|null}>}
/** Where a registered channel's stain name came from (region field ChannelSpec.identity_source). */
export type StainSource = "filename" | "ome_metadata" | "user_entered" | "unresolved";
export interface ImportedField {
  id: string; workspace_id: string;
  /** The researcher-visible name saved at registration (figure labels use it); null for older fields. */
  display_name?: string | null;
  metadata: Record<string, string | number | null>;
  image_info: {input_mode?: "native" | "display-rgb"; shape: [number, number];
    /** The stored input files (hashes of the bytes sent), compared with new files to find copies (#284 control A). */
    inputs?: Record<string, {sha256: string; bytes: number}>; channels: Array<{channel_id: string; label: string; stain: string | null; identity_source?: StainSource}>; /** The pixel size, with where it came from; one saved before 2026-12 says `confirmed` instead. */
    calibration?: {pixel_size_x_um: number; pixel_size_y_um: number; confirmed?: boolean; source?: "file" | "entered"} | null;
    /** What the file records about its acquisition (acquisition-record/1.0.0). */
    acquisition?: {acquired_on?: string | null} | null;
    /** The pixel size an OME file records, kept also after another one is entered. */
    calibration_proposal?: {pixel_size_x_um: number; pixel_size_y_um: number; source: "ome_metadata" | "imagej_metadata" | "metamorph_metadata"} | null};
}
export interface MeasurementRow {
  region_id: number; channel_id: string; area_px: number; area_um2: number | null;
  mean: number | null; median: number | null; integrated: number | null;
  mean_corrected?: number | null; median_corrected?: number | null; integrated_corrected?: number | null;
  area_missing_reason?: string | null; intensity_missing_reason?: string | null; correction_missing_reason?: string | null;
  storage_limit_fraction?: number; acquisition_saturation_fraction?: number | null;
}
export interface SavedResult {
  regionSet?: string; revision: string; field: string; rows: MeasurementRow[];
  masks: {regions: Array<{id: number; points: Point[]}>; metadata: {mask_revision_id: string}};
  exclusions: Array<{field_id: string; region_id: number | null; reason: string}>;
  /** Measurement protocol of the saved table; "4.0.0" carries automatic-background corrections. */
  protocol?: string;
  measurement?: MeasurementPolicy | {version:"1.0.0";mode:"area_only"} | null;
  backgrounds?: Record<string,Record<string,{polygon:Point[];confirmed:true}>>;
  confirmedChannelIds?:string[];
  /** Each measured channel's provenance as the table recorded it, with the background its values were corrected by. */
  channelProvenance?: MeasuredChannelProvenance[];
  /** Set while the regions are not read: `rows` and `masks.regions` are empty then (result-regions.ts). */
  summary?: ResultSummary;
}
/** A measured channel's provenance in a region table (and in a result's source fields): protocol 1.0.0 names the
 * confirmed background ROI by its mask, pixel count and median; later protocols keep a `background` record. */
export interface MeasuredChannelProvenance {
  channel?: {channel_id?: string} | null;
  background?: unknown;
  background_mask_sha256?: string; background_pixel_count?: number; background_median?: number;
}
/** Raw values (3.0.0) or raw values plus an automatic, unconfirmed background candidate (4.0.0). */
/** Mask corrections the workspace offers; delete goes through the exclusion/delete path. */
export type MaskOperation = "add" | "replace" | "split" | "merge";
export type MeasurementPolicy = {version: "1.1.0"; mode: "raw_intensity"} | {version: "1.2.0"; mode: "automatic_background"};
export const rawMeasurement: MeasurementPolicy = {version: "1.1.0", mode: "raw_intensity"};
export const automaticBackground: MeasurementPolicy = {version: "1.2.0", mode: "automatic_background"};
/** The name the workspace list shows for a registered field: the last segment of its grouping key or file name.
 * It is saved only as a label (1–120 characters, no control characters); nothing is inferred from it. */
export function displayNameOf(key: string): {display_name?: string} {
  const name = (key.split("/").at(-1) ?? "").trim();
  const control = [...name].some(char => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127);
  return name && name.length <= 120 && !control ? {display_name: name} : {};
}
const measurementOf = (result: SavedResult) => result.measurement !== undefined ? result.measurement : result.protocol === "1.0.0" ? null : result.protocol === "2.0.0" ? {version:"1.0.0",mode:"area_only"} : result.protocol === "4.0.0" ? automaticBackground : rawMeasurement;
interface Report {
  revision_id: string; protocol_version?: string; field_tables: Record<string, {rows: MeasurementRow[]; channel_provenance?: MeasuredChannelProvenance[]}>;
  field_failures: Array<{field_id: string; reason: string}>;
  exclusions: SavedResult["exclusions"];
}
export interface FigureChoice {metric: string; channel: string | null; width: number; height: number; label: string; xLabel?: string; fontSize?: number; language?: "ja" | "en"; yMin?: number | null; yMax?: number | null; yTickStep?: number | null; pointSize?: number | null}
export interface SavedFigure {job: string; revision: string; choice: FigureChoice; result: DescriptiveResult}
export interface Recipe {
  id: "region-2d"; version: "1.0.0" | "1.2.0" | "1.3.0" | "1.4.0" | "1.5.0" | "1.7.0" | "1.8.0" | "1.9.0"; region_set_id: string; label: string;
  source: "manual" | "stardist_nuclear" | "fiji_positive_regions" | "fiji_nuclear_compartment" | "cellpose_cell"; defining_channel_id: string;
  compartment?: "nucleoli" | "nucleoplasm"; nuclear_revision_id?: string; nuclear_channel_id?: string;
  detector?: AnyCellposeProcessingDetector | NclObjectProcessingDetector | NuclearProcessingDetector | SignalProcessingDetector | {engine?: "fiji-nucleolar-compartments"; protocol_version?: "1.0.0" | "1.1.0"; threshold_method?: "otsu" | "manual"; threshold?: number | null; smoothing_sigma_px: number; minimum_area_px: number; maximum_area_px?: number | null; split_touching: boolean}
    | {engine: "cytellect-nucleolar-v2"; protocol_version: "2.0.0" | "2.1.0" | "2.2.0"; source: "dapi_poor" | "marker"; smoothing_sigma_px: number; rim_exclusion_px: number; relative_threshold: number; marker_fraction: number; background_radius_px: number; minimum_area_px: number; maximum_area_px: number | null; minimum_solidity: number; minimum_area_um2?: number | null; minimum_contrast_snr?: number};
  nucleolar_revision_id?: string;
  nuclear_role_source?: "recorded_stain" | "user_selected_role";
  detection_max_side_px?: number; detection_scale?: "nuclear-size/1.0.0" | "nuclear-size/1.1.0" | "nuclear-size/1.2.0"; nucleus_diameter_px?: number | null;
}
export interface ProposalMetric {metric:string;channel:string|null;region?:string|null}
export interface ProposalStatistics {kind:"descriptive"|"comparison"|"association";test:string|null;omnibus:string|null;association:string|null;x?:ProposalMetric|null;y?:ProposalMetric|null}
export interface ProposalDraft {
  recipe: "nuclear-intensity" | "nuclear-ncl" | "supplied-regions" | "measured-table" | "none";
  channels: Array<{token: string; stain: string | null; role: "nuclear" | "measure" | "unused"; reason: string}>;
  metrics: Array<{metric: string; channel: string | null; region?: string | null}>;
  statistics: ProposalStatistics;
  additional_analyses?: ProposalStatistics[];
  figures: Array<{kind: string; metric: string; channel: string | null;region?:string|null;analysis_index?:number}>;
  missing_information: string[]; reference_ids: string[]; rationale: string;
  processing?: ProposalProcessing | null;
  background?:{mode:"raw"|"automatic"|"confirmed_roi"}|null;
  gfp_selection?:{channel:string;unit:"nucleus"|"cell_roi";method:"manual"|"batch_otsu"|"negative_control";threshold:number|null;values:"raw"|"corrected";keep:"positive"|"negative";percentile:number}|null;
  /** Prompt 2026-11-26.1 (#284 W7): the kind of request chooses the actions shown; absent in earlier drafts. */
  intent?: "answer" | "settings" | "run" | null;
  answer?: string | null;
  scope?: "selected" | "all" | null;
  choices?: Array<{question: string; options: string[]}>;
  /** Run and group suggestions; `field` is the context's identifier (`f1`…), resolved through the response's `fields`. */
  assignments?: Array<{field: string; run: string; group: string}>;
}
export interface ValidatedProposal {draft: ProposalDraft; needs_confirmation: string[]}
/** The context's field identifier and the workspace field it names (context 1.3.0). */
export interface ProposalFieldLink {token: string; field_id: string}
export interface GfpGateResult {unit?: "nucleus" | "cell_roi"; objects?: Array<{field_id:string;region_id:number;gfp_mean:number|null;gfp_positive:boolean|null;gfp_gate_reason:string}>; protocol?: string; method?: "negative_control" | "manual" | "batch_otsu"; nuclei?: Array<{field_id:string;region_id:number;gfp_mean:number|null;gfp_positive:boolean|null;gfp_gate_reason:string}>; percentile: number; dates: Record<string, {threshold: number | null; control_nuclei: number; missing_reason: string | null}>; field_counts: Record<string, {positive: number; negative: number; control: number; unselected: number}>}
export type NucleusTableData = components["schemas"]["NucleusTable"];
export type RegionPartitionData = components["schemas"]["RegionPartitionTable"];
export interface RegionPartitionRequest {
  fieldId:string; nuclearRevisionId:string; targetRevisionId:string; referenceRevisionId:string; channelId:string;
}
function partitionPath(value:RegionPartitionRequest, csv=false) {
  const query=new URLSearchParams({field_id:value.fieldId,target_revision_id:value.targetRevisionId,
    reference_revision_id:value.referenceRevisionId,channel_id:value.channelId});
  return `/v1/revisions/${encodeURIComponent(value.nuclearRevisionId)}/region-partition${csv?".csv":""}?${query}`;
}
export interface CompartmentSummaryRow {nucleus_id: number; nucleolar_count: number; nucleolar_area_fraction: number | null; nucleolar_mean: number | null; nucleoplasm_mean: number | null; log2_nucleoplasm_over_nucleolus: number | null; missing_reason: string | null; values: "raw" | "background_corrected"}
export interface CompartmentSummaryFile {
  channels: Record<string, {protocol: string; rows: CompartmentSummaryRow[]}>;
  /** Present for automatic-background measurements; a channel without a background has no rows and a reason. */
  corrected_channels?: Record<string, {protocol: string; rows: CompartmentSummaryRow[]; missing_reason?: string | null}>;
}
export type RunTarget = "nuclei" | "nucleoli" | "nucleoplasm" | "cell";
export interface WorkspaceRun {id:string; workspace_id:string;spec_version:number;/** From the run list: the run answers the saved specification (same version, or same content apart from the primary-measure declaration). */spec_current?:boolean;target:RunTarget;state:"queued"|"running"|"succeeded"|"failed"|"cancelled"|"adopted";created:number;updated:number;/** Which changes of the steps this reading holds; asked with, the API answers with the later ones. */sequence?:number;steps:Array<{field_id:string;target:RunTarget;/** What a finished step measured, without its regions. */result?:FieldResult|null;/** `running`: a worker is executing the step's job (#317 A3). */state:"pending"|"queued"|"running"|"succeeded"|"reused"|"failed"|"blocked";revision_id:string|null;job_id:string|null;recipe:Recipe|null;error:string|null;background_pending?:boolean;/** When the step's job started and when the run recorded its end (epoch seconds). */started?:number;finished?:number}>}
export interface RevisionRecord {id: string; state: string; created: number; config: {recipe: Recipe; field_ids: string[]; exclusions?: SavedResult["exclusions"];measurement?:SavedResult["measurement"];backgrounds?:SavedResult["backgrounds"];confirmed_channel_ids?:string[]}}
export interface Transport {
  /** Waits before the next poll: `ms` when given (a followed run), otherwise the usual 1.2 s. */
  request: typeof request; post: typeof post; blob: typeof fetchBlob; wait: (ms?: number) => Promise<void>;
}
const defaults: Transport = {request, post, blob: fetchBlob, wait: (ms = 1200) => new Promise(resolve => setTimeout(resolve, ms))};
/** How often a followed run is read (#317 A4): its finished steps are shown as they finish, so it is read more often
 * than a single job. The Web service, where every read crosses the internet to a shared API, reads it once a second. */
export const RUN_POLL_MS = CLOUD_MODE ? 1000 : 500;
/** How long to wait before a comparison's job is checked again: often in the seconds it usually takes, so its result is
 * shown as soon as it is there (#347), then every 0.5 s. */
export const comparisonPollDelay = (elapsed: number) => elapsed < 6000 ? 150 : 500;
/** One field of a revision in one request (`region-result`, #317 A4): the report `region-measurements` returns, the
 * field's contours as `region-masks` returns them (null for a failed field) and the measurement settings recorded. */
interface RegionResult {report: Report; masks: SavedResult["masks"] | null;
  config: {recipe: Recipe | null; measurement?: SavedResult["measurement"]; backgrounds?: SavedResult["backgrounds"]; confirmed_channel_ids?: string[]}}
export interface SavedWorkspace {record: Workspace; fields: ImportedField[]; revisions: RevisionRecord[]; results?: FieldResult[]; selection: WorkspaceSelection}
/** A run as it was read last, with the steps that changed since. */
function withChanges(run: WorkspaceRun | undefined, read: WorkspaceRun): WorkspaceRun {
  if (!run || read.sequence === undefined) return read;
  const key = (step: WorkspaceRun["steps"][number]) => `${step.field_id}\u0000${step.target}`, changed = new Map(read.steps.map(step => [key(step), step]));
  return {...read, steps: run.steps.map(step => changed.get(key(step)) ?? step)};
}
/** The public demo answers a request by its path, as it was recorded: it keeps the reads of its recording. */
export const recorded = () => !API_CONFIGURED && showcaseActive();
/** Where a statistics result is read. Its observations, one row for every nucleus, are read when they are opened. */
export const resultPath = (job: string) => `/v1/jobs/${job}/result${recorded() ? "" : "?observations=false"}`;
/** A job by its ID, undefined when there is none: the list of a workspace holds a job for every field. */
export async function readJob(client: Pick<Transport, "request">, workspace: string, id: string): Promise<Job | undefined> {
  if (recorded()) return (await client.request<Job[]>(`/v1/workspaces/${workspace}/jobs`)).find(job => job.id === id);
  return client.request<Job>(`/v1/jobs/${id}`).catch(error => {if (error instanceof ApiError && error.status === 404) return undefined; throw error;});
}
/** Why the Web service holds a job back (`waiting`), in the words that a held step of a run has; undefined where it only
 * waits for its turn, and always in the other editions. */
export const heldBack = (job: {state: string; waiting?: string | null}): string | undefined => job.state === "queued" ? WAITING_MESSAGES[String(job.waiting)] : undefined;
/** How often a job that is held back is read: it can be for days, until the month's budget is back. */
export const HELD_POLL_MS = 5000;
const unanswered = (error: unknown) => connectionLost(error) || error instanceof ApiError && error.status >= 500;
/** Follows a job to its end; undefined when there is none. The next request of the screen can depend on it, so one that is
 * held back is followed as well, however long, and a read that got no answer meanwhile (the computer slept, the service was
 * replaced) is repeated. `onJob` gets each reading, `delay` the wait before the next one. */
export async function followJob(client: Pick<Transport, "request" | "wait">, workspace: string, id: string, onJob?: (job: Job) => void, delay?: () => number): Promise<Job | undefined> {
  for (let held = false;;) {
    let job: Job | undefined;
    try {job = await readJob(client, workspace, id);}
    catch (error) {
      if (!held || !unanswered(error)) throw error;
      await client.wait(HELD_POLL_MS);
      continue;
    }
    if (!job) return undefined;
    onJob?.(job);
    if (job.state !== "queued" && job.state !== "running") return job;
    held = !!heldBack(job);
    await client.wait(held ? HELD_POLL_MS : delay?.());
  }
}
class TerminalJobError extends Error {}
/** A correction that was accepted: its job, the revision it makes and the field it is of; and one that waits, as the API lists it. */
export type AcceptedEdit = Pick<WaitingEdit, "job_id" | "revision_id" | "field_id">;
export type WaitingEdit = components["schemas"]["WaitingEdit"];
const adoptedIn = (row: SelectionEntry | undefined): Array<string | null> => row ? [row.revision_id, ...Object.values(row.target_revisions ?? {})] : [];
const ADOPTED_BY_API = CLOUD_MODE ? "?adopt=true" : "";
/** The server answered and refused the write (4xx), so nothing was accepted and it may be sent again. */
export const refusedWrite = (error: unknown) => error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408;
export function assertWorkspaceConnection(host: string, origin: string) {
  const loopback = (name: string) => ["localhost", "127.0.0.1", "[::1]", "::1"].includes(name);
  if (origin && loopback(new URL(origin, `https://${host}`).hostname) && !loopback(host)) throw new Error("公開サイトからはローカルの解析サーバーに接続できません。デスクトップの「Cytellect」から開いてください。");
}

export function channelSpecification(channel: ChannelDefinition) {
  return {channel_id: channel.token, label: channel.stain || channel.token, stain: channel.stain,
    identity_source: channel.evidence === "ome" ? "ome_metadata" : channel.evidence === "user" ? "user_entered" : channel.evidence === "filename" || channel.evidence === "folder" ? "filename" : "unresolved",
    acquisition_saturation_value: null, acquisition_saturation_confirmed: false};
}

export function nuclearRecipe(channel: ChannelDefinition, detectionMaxSide?: number | null): Recipe {
  if (channel.role !== "nuclear") throw new Error("核検出に使うチャンネルを選択してください。");
  if (detectionMaxSide != null && (!Number.isInteger(detectionMaxSide) || detectionMaxSide < 64 || detectionMaxSide > 2048)) throw new Error("検出用画像の長辺は64〜2048pxで指定してください。");
  // Without an explicit size the detection copy follows the size of the nuclei (nuclear-size/1.2.0): high-resolution
  // nuclei are not split into their texture, and touching ones in tissue are not taken for one.
  return {id: "region-2d", version: detectionMaxSide == null ? "1.9.0" : "1.5.0", region_set_id: "nuclei", label: "核", source: "stardist_nuclear",
    ...(detectionMaxSide == null ? {detection_scale: "nuclear-size/1.2.0" as const} : {detection_max_side_px: detectionMaxSide}),
    defining_channel_id: channel.token, nuclear_role_source: channel.evidence === "user" ? "user_selected_role" : "recorded_stain"};
}

/** Figure identity includes both the saved revision and every editable setting. */
export function figureIdentity(revision: string, choice: FigureChoice) { return JSON.stringify([revision, choice.metric, choice.channel, choice.width, choice.height, choice.label, choice.xLabel ?? "", choice.fontSize ?? 7, choice.language ?? "ja", choice.yMin ?? null, choice.yMax ?? null, choice.yTickStep ?? null, choice.pointSize ?? null]); }

export interface DistributionPoint { field: string; region: number; value: number; state: "included" | "excluded" }
export interface FieldSummary { field: string; n: number; excluded: number; median: number | null; q1: number | null; q3: number | null }

/** Map saved values for interactive selection; never calculate summaries in the browser. */
export function savedDistribution(figure: SavedFigure): {points: DistributionPoint[]; summaries: FieldSummary[]} {
  const points = (figure.result.plot_data ?? []).map(row => {
    if (typeof row.field_id !== "string" || !Number.isInteger(row.region_id) || typeof row.value !== "number" || !Number.isFinite(row.value)) throw new Error("図の出典を確認できません。");
    return {field: row.field_id, region: row.region_id as number, value: row.value, state: "included" as const};
  });
  return {points, summaries: figure.result.field_summary.map(row => ({field: row.field_id, n: row.selected_rows,
    excluded: figure.result.selection.excluded, median: row.median, q1: row.q1, q3: row.q3}))};
}

/** No answer reached the browser (the service stopped or the network failed), as opposed to a refusal. */
export const connectionLost = (error: unknown) => error instanceof TypeError || (error instanceof ApiError && (error.status === 0 || error.code === "network_unavailable"));

export function createApiAdapter(overrides: Partial<Transport> = {}) {
  const transport = {...defaults, ...overrides};
  const check = () => {if (typeof window !== "undefined") assertWorkspaceConnection(window.location.hostname, API);};
  const client: Transport = {...transport,
    request: (path, options) => {check(); return transport.request(path, options);},
    post: (path, body) => {check(); return transport.post(path, body);},
    blob: (path, signal) => {check(); return transport.blob(path, signal);},
  };
  const uploadKeys = new Map<string, string>();
  let selection: WorkspaceSelection | null = null;
  /** `settleImport` changed the rows held here, and they are not saved yet. */
  let unsaved = false;
  async function loadSelection(workspace: string) {selection = await client.request<WorkspaceSelection>(`/v1/workspaces/${workspace}/selection`); unsaved = false; return selection;}
  async function saveSelection(workspace: string, entries: SelectionEntry[]) {
    if (!selection) throw new Error("保存状態を再読み込みしてください。");
    selection = await client.post<WorkspaceSelection>(`/v1/workspaces/${workspace}/selection`, {version: selection.version, entries}); unsaved = false;
    return selection;
  }
  /** Joins an accepted upload to its row, here: the API joins them by the row's ID itself whenever it is asked, and
   * `saveImports` writes it. A resend of an already registered field keeps that field's row only. */
  async function settleImport(workspace: string, entryId: string, field: string) {
    if (!selection) await loadSelection(workspace);
    const {version, entries} = selection!;
    if (entries.some(entry => entry.field_id === field && entry.id !== entryId)) {
      if (entries.some(entry => entry.id === entryId)) {selection = {version, entries: entries.filter(entry => entry.id !== entryId)}; unsaved = true;}
      return;
    }
    const row = entries.find(entry => entry.id === entryId);
    if (row?.field_id === field && (!row.intake || row.intake.state === "registered")) return;
    unsaved = true;
    selection = {version, entries: entries.map(entry => {
      if (entry.id !== entryId) return entry;
      if (!entry.intake) return {...entry, field_id: field};
      const intake: IntakeRecord = {...entry.intake, state: "registered"};delete intake.stage;delete intake.code;
      return {...entry, field_id: field, intake};
    })};
  }
  async function assertSelection(workspace: string) {
    if (!selection) await loadSelection(workspace);
    const current = await client.request<WorkspaceSelection>(`/v1/workspaces/${workspace}/selection`);
    if (JSON.stringify(current) !== JSON.stringify(selection)) throw new Error("別のタブで採用状態が更新されました。再読み込みしてください。");
  }
  async function adopt(workspace: string, result: SavedResult) {
    // Re-adopting the already adopted revision is not a change and writes nothing.
    if (selection!.entries.every(entry => entry.field_id !== result.field || entry.revision_id === result.revision)) return result;
    await saveSelection(workspace, selection!.entries.map(entry => entry.field_id === result.field ? {...entry, revision_id: result.revision} : entry));
    return result;
  }
  const revisionRecipes = new Map<string, Recipe>();
  const runs = new Map<string, {job_id: string; revision_id: string; recipe: string} | "uncertain">();
  async function waitJob(workspace: string, id: string, onJob?: (job: Job) => void): Promise<Job> {
    // Polling reads do not extend retention. A lost connection never resubmits a job.
    const job = await followJob(client, workspace, id, onJob);
    if (!job) throw new Error(`処理が見つかりません。${CLOUD_MODE ? "画面を再読み込みしてください。" : "作業の保存期限を確認してください。"}`);
    if (job.state !== "succeeded") throw new TerminalJobError(job.error ? errorCodeMessage(job.error) : "処理を中止しました。");
    return job;
  }
  /** What a correction made, once it is measured. */
  const measured = (workspace: string, edit: AcceptedEdit, recipe?: Recipe, onJob?: (job: Job) => void) =>
    editOutcome(async () => {await waitJob(workspace, edit.job_id, onJob); return readResult(edit.revision_id, edit.field_id, recipe);});
  /** The corrected field once it is measured and adopted. In the Web service the correction can wait for days, also with no
   * screen open: the API adopts it as it finishes (`adopt=true`), if what was corrected is adopted then, and only that is read here. */
  async function corrected(workspace: string, edit: AcceptedEdit, recipe: Recipe, onJob?: (job: Job) => void): Promise<SavedResult> {
    const saved = await measured(workspace, edit, recipe, onJob);
    if (!CLOUD_MODE) return adopt(workspace, saved);
    const row = (await loadSelection(workspace)).entries.find(entry => entry.field_id === saved.field);
    if (!adoptedIn(row).includes(saved.revision)) throw new Error("別のタブで採用状態が更新されました。再読み込みしてください。");
    return saved;
  }
  async function readResult(revision: string, field: string, recipe?: Recipe): Promise<SavedResult> {
    if (recipe) revisionRecipes.set(revision, recipe);
    const saved = await client.request<RegionResult>(`/v1/revisions/${revision}/region-result?field_id=${encodeURIComponent(field)}`);
    const report = saved.report;
    if (report.revision_id !== revision) throw new Error("保存された測定値と解析版が一致しません。");
    const failure = report.field_failures.find(item => item.field_id === field);
    if (failure) throw new FieldFailure(failure.reason);
    const table = report.field_tables[field];
    if (!table || !saved.masks) throw new Error("この視野の測定値がありません。");
    if (!revisionRecipes.has(revision) && saved.config.recipe) revisionRecipes.set(revision, saved.config.recipe);
    const config = saved.config;
    return {regionSet: revisionRecipes.get(revision)?.region_set_id || "nuclei", revision, field, rows: table.rows, masks: saved.masks, exclusions: report.exclusions, protocol: report.protocol_version,
      ...(table.channel_provenance ? {channelProvenance: table.channel_provenance} : {}),
      measurement: config.measurement ?? null, backgrounds: config.backgrounds ?? {}, confirmedChannelIds: config.confirmed_channel_ids ?? []};
  }
  return {
    async create(title = "画像解析") {const record = await client.post<Workspace>("/v1/workspaces", {title}); await loadSelection(record.id); return record;},
    selection: () => selection,
    /** The selection saved with a comparison (null for a comparison made without one). */
    async comparisonSelection(revision: string) {
      try {return await client.request<WorkspaceSelection>(`/v1/revisions/${revision}/workspace-selection`);}
      catch (error) {if (error instanceof ApiError && error.status === 404) return null; throw error;}
    },
    getFieldLinks(workspace:string){return client.request<FieldLinks>(`/v1/workspaces/${workspace}/field-links`);},
    /** Another pixel size for these fields, before or after they are measured (M-02): only areas in µm² change. */
    setPixelSize(workspace:string,fields:readonly string[],x:number,y:number){return client.request<ImportedField[]>(`/v1/workspaces/${workspace}/calibration`,{method:"PUT",body:JSON.stringify({field_ids:fields,pixel_size_x_um:x,pixel_size_y_um:y})});},
    /** What the files record about their acquisition, compared by the API. */
    acquisition(workspace:string){return client.request<AcquisitionOverview>(`/v1/workspaces/${workspace}/acquisition`);},
    async saveFieldLink(workspace:string,field:string,value:{version:number;selection_version:number;kind:"analysis"|"reference";reference_for_field_id:string|null}){const result=await client.request<FieldLinks>(`/v1/workspaces/${workspace}/field-links/${field}`,{method:"PUT",body:JSON.stringify(value)});await loadSelection(workspace);return result;},
    getChannelAssignments(workspace: string) {
      return client.request<ChannelAssignments>(`/v1/workspaces/${workspace}/channel-assignments`);
    },
    saveChannelAssignments(workspace: string, assignments: {version:number;assignments:ChannelAssignment[];field_ids?:string[]}) {
      return client.request<ChannelAssignments>(`/v1/workspaces/${workspace}/channel-assignments`, {method: "PUT", body: JSON.stringify(assignments)});
    },
    async isSelectionCurrent(workspace: string) {
      const expected = JSON.stringify(selection);
      const current = await client.request<WorkspaceSelection>(`/v1/workspaces/${workspace}/selection`);
      return JSON.stringify(current) === expected;
    },
    /** Writes the rows of the fields sent next, before their images are, so an interruption keeps their names; in one save,
     * with what `settleImport` joined since the last one. */
    async registerImports(workspace: string, rows: ReadonlyArray<{id: string; intake?: IntakeRecord}>) {
      if (!selection) await loadSelection(workspace);
      const known = new Map(selection!.entries.map(entry => [entry.id, entry]));
      const changed = new Map(rows.flatMap(({id, intake}) => {const entry = known.get(id);
        return intake && entry && !entry.field_id && JSON.stringify(entry.intake) !== JSON.stringify(intake) ? [[id, {...entry, intake}] as const] : [];}));
      const added = rows.filter(({id}) => !known.has(id)).map(({id, intake}) => ({id, field_id: null, revision_id: null, exclusion_reason: null, ...(intake ? {intake} : {})}));
      if (unsaved || changed.size || added.length) await saveSelection(workspace, [...selection!.entries.map(entry => changed.get(entry.id) ?? entry), ...added]);
    },
    /** Saves the uploads joined to their rows, and takes back the rows of fields that were not sent after all. */
    async saveImports(workspace: string, unsent: readonly string[] = []) {
      if (!selection) return;
      const left = new Set(unsent), entries = selection.entries.filter(entry => entry.field_id || !left.has(entry.id));
      if (unsaved || entries.length !== selection.entries.length) await saveSelection(workspace, entries);
    },
    /** Writes one row for each file that was refused before anything was sent, in one save. */
    async recordRefusals(workspace: string, refused: IntakeRecord[]) {
      if (!selection) await loadSelection(workspace);
      await saveSelection(workspace, [...selection!.entries, ...refused.map(intake => ({id: crypto.randomUUID(), field_id: null, revision_id: null, exclusion_reason: null, intake}))]);
    },
    /** Records why an attempted field was not registered; the row keeps its names and target. */
    async recordImport(workspace: string, id: string, change: Pick<IntakeRecord, "state"> & Partial<IntakeRecord>) {
      if (!selection) await loadSelection(workspace);
      const existing = selection!.entries.find(entry => entry.id === id);
      // A registered row only forgets its target once the field is placed; its state never goes back.
      if (!existing?.intake || (existing.field_id ? change.state !== "registered" : change.state === "registered")) return;
      const intake: IntakeRecord = {...existing.intake, ...change};
      for (const key of ["stage", "code", "target"] as const) if (intake[key] === undefined) delete intake[key];
      await saveSelection(workspace, selection!.entries.map(entry => entry.id === id ? {...entry, intake} : entry));
    },
    /** Forgets the run and group of rows whose fields are placed, in one save. */
    async clearTargets(workspace: string, ids: string[]) {
      if (!selection) await loadSelection(workspace);
      const chosen = new Set(ids);
      if (!selection!.entries.some(entry => chosen.has(entry.id) && entry.intake?.target)) return;
      await saveSelection(workspace, selection!.entries.map(entry => {
        if (!chosen.has(entry.id) || !entry.intake?.target) return entry;
        const intake: IntakeRecord = {...entry.intake};delete intake.target;return {...entry, intake};
      }));
    },
    /** Removes the row of an image that never became a field ("記録から削除"); a field's row is never removed. */
    async removeImport(workspace: string, id: string) {
      if (!selection) await loadSelection(workspace);
      if (!selection!.entries.some(entry => entry.id === id && !entry.field_id)) return;
      await saveSelection(workspace, selection!.entries.filter(entry => entry.id !== id));
    },
    async excludeField(workspace: string, id: string, reason: string | null) {
      return saveSelection(workspace, selection!.entries.map(entry => entry.id === id ? {...entry, exclusion_reason: reason} : entry));
    },
    async recoverField(workspace: string, field: string) {
      await assertSelection(workspace);
      const existing = selection!.entries.find(entry => entry.field_id === field);
      if (existing) return existing;
      const entry: SelectionEntry = {id: crypto.randomUUID(), field_id: field, revision_id: null, exclusion_reason: null};
      await saveSelection(workspace, [...selection!.entries, entry]);
      return entry;
    },
    async upload(workspace: string, field: GroupedField, channels: Grouping["channels"], files: Map<string, File>, entryId?: string) {
      if (channels.length > 4) throw new Error("1視野のチャンネルは4つまでです。");
      const data = new FormData();
      const presentChannels = channels.filter(channel => field.files[channel.token]);
      const modes = new Set(presentChannels.map(channel => field.files[channel.token].inputMode || "native"));
      if (modes.size > 1) throw new Error("同じ視野にグレースケール画像とRGB表示画像が混在しています。画像ごとに取り込むか、同じ形式で書き出してください。");
      presentChannels.forEach((channel, index) => {
        const added = field.files[channel.token];
        const file = added && files.get(added.path);
        if (!file) throw new Error(`チャンネル ${channel.stain || channel.token} の画像がありません。`);
        data.set(`ch${index}`, file);
      });
      const key = `${workspace}:${field.key}`;
      if (!uploadKeys.has(key)) uploadKeys.set(key, crypto.randomUUID());
      data.set("specification", JSON.stringify({version: "1.1.0", client_upload_id: entryId || uploadKeys.get(key),
        channels: presentChannels.map(channelSpecification), input_mode: modes.has("display-rgb") ? "display-rgb" : "native", metadata: {}, calibration: null,
        ...displayNameOf(field.key)}));
      const uploaded = await client.request<ImportedField>(`/v1/workspaces/${workspace}/region-fields`, {method: "POST", body: data});
      if (entryId) await settleImport(workspace, entryId, uploaded.id);
      return uploaded;
    },
    async uploadOme(workspace:string,file:File,entryId:string){
      const data=new FormData();data.set("ome",file);data.set("client_upload_id",entryId);
      const name=displayNameOf(file.name).display_name;if(name)data.set("display_name",name);
      const uploaded=await client.request<ImportedField>(`/v1/workspaces/${workspace}/region-fields/ome`,{method:"POST",body:data});
      await settleImport(workspace,entryId,uploaded.id);
      return uploaded;
    },
    /** Judges one file before registration with registration's own readers; nothing is saved and no workspace is needed. */
    async inspect(file: File, kind: IntakeKind, signal?: AbortSignal) {
      const data = new FormData(); data.set("kind", kind); data.set("file", file);
      return client.request<IntakeInspection>("/v1/intake/inspect", {method: "POST", body: data, signal});
    },
    async preview(field: string, channel: string) { return client.blob(`/v1/region-fields/${field}/preview?channel_id=${encodeURIComponent(channel)}&gain=1`); },
    async run(workspace: string, field: string, recipe: Recipe, onState?: (state: string) => void, measurement: MeasurementPolicy = rawMeasurement, options: {adopt?: boolean} = {}) {
      await assertSelection(workspace);
      const key = `${workspace}:${field}:${JSON.stringify(recipe)}:${measurement.mode}:${options.adopt !== false}`;
      let created = runs.get(key);
      if (created === "uncertain") throw new Error("受付状態を確認できません。再読み込みして処理状態を確認してください。");
      if (created && created.recipe !== JSON.stringify(recipe)) throw new Error("受付済みの解析条件が異なります。再読み込みして処理状態を確認してください。");
      if (!created) {
        runs.set(key, "uncertain");
        const accepted = await client.post<{job_id: string; revision_id: string}>(`/v1/workspaces/${workspace}/region-analyses`, {
          field_ids: [field], recipe, measurement, backgrounds: {}, exclusions: [],
        }).catch(error => {if (refusedWrite(error)) runs.delete(key); throw error;});
        created = {...accepted, recipe: JSON.stringify(recipe)}; runs.set(key, created);
      }
      try {await waitJob(workspace, created.job_id, job => onState?.(job.state)); onState?.("reading_results"); const saved = await readResult(created.revision_id, field, recipe); return options.adopt === false ? saved : await adopt(workspace, saved);}
      catch (error) {if (error instanceof TerminalJobError) runs.delete(key); throw error;}
    },
    startWorkspaceRun(workspace:string,body:{request_id:string;spec_version:number;target:RunTarget;field_ids:string[];purpose?:"preview"|"measurement";nuclear_channels?:Record<string,string>}){return client.post<WorkspaceRun>(`/v1/workspaces/${workspace}/runs`,body);},
    /** The newest run of the saved conditions (`version`: theirs): its candidates can be recovered, unless it was adopted. */
    async currentRun(workspace:string,version:number):Promise<WorkspaceRun|undefined>{
      if(!recorded())return await client.request<WorkspaceRun|null>(`/v1/workspaces/${workspace}/runs/current`)??undefined;
      return (await client.request<WorkspaceRun[]>(`/v1/workspaces/${workspace}/runs`)).filter(run=>run.spec_current??run.spec_version===version).sort((a,b)=>b.created-a.created)[0];
    },
    /** Follows a run. The run continues in the API, so a lost connection while reading it is retried with a growing
     * wait (up to about two minutes) before it is reported; the same run is never started again (#284 W8). */
    async waitWorkspaceRun(workspace:string,id:string,onState?:(run:WorkspaceRun)=>void,onRetry?:(attempt:number)=>void){
      let failures=0,run:WorkspaceRun|undefined;
      for(;;){
        // After the first reading, only the steps that changed since are asked for, each finished one with its summary.
        const query=recorded()?"":`?results=true${run?.sequence===undefined?"":`&since=${run.sequence}`}`;
        try{run=withChanges(run,await client.request<WorkspaceRun>(`/v1/workspaces/${workspace}/runs/${id}${query}`));failures=0;}
        catch(error){if(!connectionLost(error)||++failures>8)throw error;onRetry?.(failures);for(let wait=0;wait<Math.min(failures,4);wait++)await client.wait();continue;}
        onState?.(run);if(run.state!=="queued"&&run.state!=="running")return run;await client.wait(RUN_POLL_MS);
      }
    },
    async acceptWorkspaceRun(workspace:string,id:string){const run=await client.post<WorkspaceRun>(`/v1/workspaces/${workspace}/runs/${id}/accept`,{});await loadSelection(workspace);return run;},
    cancelWorkspaceRun(workspace:string,id:string){return client.post<WorkspaceRun>(`/v1/workspaces/${workspace}/runs/${id}/cancel`,{});},
    readResult,
    /** What is saved of a workspace. `results`: the summary of every result its fields use; the recorded demo has the
     * `revisions` instead, whose results are read one by one. */
    async restore(workspace: string): Promise<SavedWorkspace> {
      const [record, fields, revisions, results] = await Promise.all([
        client.request<Workspace>(`/v1/workspaces/${workspace}`),
        client.request<ImportedField[]>(`/v1/workspaces/${workspace}/region-fields`),
        recorded() ? client.request<RevisionRecord[]>(`/v1/workspaces/${workspace}/revisions`) : [],
        recorded() ? undefined : client.request<FieldResult[]>(`/v1/workspaces/${workspace}/adopted-results`),
      ]);
      for (const revision of revisions) revisionRecipes.set(revision.id, revision.config.recipe);
      for (const result of results ?? []) revisionRecipes.set(result.revision_id, result.recipe);
      const adopted = await loadSelection(workspace);
      return {record, fields, revisions, results, selection: adopted};
    },
    /** Reads the corrections that wait, are measured or were kept (`WaitingEdit`), again and again until `told` says no. The other
     * editions have none: their screen adopts a correction itself. */
    async followEdits(workspace: string, told: (edits: WaitingEdit[]) => boolean | Promise<boolean>) {
      if (!CLOUD_MODE) return;
      for (let edits: WaitingEdit[] = [];;) {
        try {edits = await client.request<WaitingEdit[]>(`/v1/workspaces/${workspace}/waiting-edits`); if (!await told(edits)) return;}
        catch (error) {if (!unanswered(error)) throw error;}
        await client.wait(edits.some(edit => edit.state !== "kept" && !heldBack(edit)) ? undefined : HELD_POLL_MS);
      }
    },
    /** Why a correction that has ended is not there, in the words for an edit; undefined where it was measured, or withdrawn. */
    async editFailure(workspace: string, edit: AcceptedEdit): Promise<unknown> {
      if ((await readJob(client, workspace, edit.job_id))?.state === "cancelled") return undefined;
      try {await measured(workspace, edit); return undefined;} catch (error) {return error;}
    },
    /** Whether what is saved differs from what is held here by nothing but these corrections, which the API has adopted since. */
    async changedByEdits(workspace: string, edits: readonly WaitingEdit[]) {
      const now = await client.request<WorkspaceSelection>(`/v1/workspaces/${workspace}/selection`), known = new Map(selection?.entries.map(entry => [entry.id, entry]));
      return now.entries.length === known.size && now.entries.every(entry => JSON.stringify(entry) === JSON.stringify(known.get(entry.id))
        || edits.some(edit => edit.field_id === entry.field_id && adoptedIn(entry).includes(edit.revision_id)));
    },
    /** Whether it was still to be cancelled: false for one that has ended. */
    async cancelJob(id: string) {return (await client.post<{cancelled: boolean}>(`/v1/jobs/${id}/cancel`, {})).cancelled;},
    async correct(workspace: string, result: SavedResult, kind: "exclude" | "delete", region: number, recipe: Recipe, onJob?: (job: Job) => void) {
      await assertSelection(workspace);
      await client.post(`/v1/workspaces/${workspace}/current`, {revision_id: result.revision});
      const created = await sendEdit(() => kind === "delete"
        ? client.post<{job_id: string; revision_id: string}>(`/v1/revisions/${result.revision}/region-edits${ADOPTED_BY_API}`, {
          field_id: result.field, region_set_id: recipe.region_set_id, operation: "delete", ids: [region], polygon: [], expected_mask_revision_id: result.masks.metadata.mask_revision_id,
        })
        : client.post<{job_id: string; revision_id: string}>(`/v1/revisions/${result.revision}/region-reconfigure${ADOPTED_BY_API}`, {
          field_ids: [result.field], recipe, measurement: measurementOf(result), backgrounds: result.backgrounds??{},
          ...(result.confirmedChannelIds?.length?{confirmed_channel_ids:result.confirmedChannelIds}:{}),
          exclusions: [...result.exclusions, {field_id: result.field, region_id: region, reason: "ワークスペースで対象から除外（利用者の操作）"}],
        }));
      return corrected(workspace, {...created, field_id: result.field}, recipe, onJob);
    },
    async selectRevision(workspace: string, revision: string, field: string) {
      await assertSelection(workspace);
      return adopt(workspace, await readResult(revision, field));
    },
    /** Selects each field's revision. A field that already has it is neither written nor read again (#347): its
     * measurements are on screen, and the comparison checks every source itself. */
    async selectRevisions(workspace: string, sources: readonly {revision: string; field: string}[]) {
      await assertSelection(workspace);
      for (const {revision, field} of sources) {
        const row = selection!.entries.find(entry => entry.field_id === field);
        if (row?.revision_id === revision) continue;
        // A correction that was adopted since these sources were read is not taken back.
        if (CLOUD_MODE && row?.target_revisions && !adoptedIn(row).includes(revision)) throw new Error("別のタブで採用状態が更新されました。再読み込みしてください。");
        await assertSelection(workspace);
        await adopt(workspace, await readResult(revision, field));
      }
      return selection;
    },
    async editMask(workspace: string, result: SavedResult, recipe: Recipe, operation: MaskOperation, polygon: Point[], region?: number, merged: number[] = [], onJob?: (job: Job) => void) {
      if (operation === "merge" ? merged.length < 2 : polygon.length < 3 || (operation !== "add" && !region)) throw new Error("修正する領域と輪郭を指定してください。");
      await assertSelection(workspace);
      await client.post(`/v1/workspaces/${workspace}/current`, {revision_id: result.revision});
      const created = await sendEdit(() => client.post<{job_id: string; revision_id: string}>(`/v1/revisions/${result.revision}/region-edits${ADOPTED_BY_API}`, {
        field_id: result.field, region_set_id: recipe.region_set_id, operation,
        ids: operation === "add" ? [] : operation === "merge" ? merged : [region], polygon: operation === "merge" ? [] : polygon,
        expected_mask_revision_id: result.masks.metadata.mask_revision_id,
      }));
      return corrected(workspace, {...created, field_id: result.field}, recipe, onJob);
    },
    async gfpGate(workspace: string, body: {gfp_channel_id: string; percentile: number; unit?: "nucleus" | "cell_roi"; method?: "negative_control" | "manual" | "batch_otsu"; threshold?: number; values?: "raw" | "corrected"; fields: Array<{field_id: string; revision_id: string; control: boolean}>}) {
      return client.post<GfpGateResult>(`/v1/workspaces/${workspace}/gfp-gate`, body);
    },
    async channelGate(workspace:string, body:components["schemas"]["ChannelGateRequest"]){
      return client.post<components["schemas"]["ChannelGateResult"]>(`/v1/workspaces/${workspace}/channel-gate`,body);
    },
    /** One row per nucleus of a nuclear revision with every channel, and the adopted nucleoli of
     * `nucleolarRevision` when given (computed by the API from saved rows and labels). */
    async nucleusTable(revision: string, field: string, nucleolarRevision?: string) {
      const query = `field_id=${encodeURIComponent(field)}${nucleolarRevision ? `&nucleolar_revision_id=${encodeURIComponent(nucleolarRevision)}` : ""}`;
      return client.request<NucleusTableData>(`/v1/revisions/${revision}/nucleus-table?${query}`);
    },
    /** Saves the same nucleus table as a ZIP: the CSV, each column's unit and definition, and the JSON. */
    async saveNucleusTable(revision: string, field: string, nucleolarRevision?: string) {
      const query = `field_id=${encodeURIComponent(field)}${nucleolarRevision ? `&nucleolar_revision_id=${encodeURIComponent(nucleolarRevision)}` : ""}`;
      const blob = await client.blob(`/v1/revisions/${revision}/nucleus-table.zip?${query}`);
      const url = URL.createObjectURL(blob), anchor = document.createElement("a");
      anchor.href = url; anchor.download = `nucleus-table-${field}.zip`; anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
    async regionPartition(value:RegionPartitionRequest) {
      return client.request<RegionPartitionData>(partitionPath(value));
    },
    async saveRegionPartition(value:RegionPartitionRequest) {
      const blob=await client.blob(partitionPath(value,true));
      const url=URL.createObjectURL(blob),anchor=document.createElement("a");
      anchor.href=url;anchor.download=`region-partition-${value.fieldId}.csv`;anchor.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    },
    async compartmentSummary(revision: string, field: string) {
      return client.request<CompartmentSummaryFile>(`/v1/revisions/${revision}/compartment-summary?field_id=${encodeURIComponent(field)}`);
    },
    async figure(workspace: string, result: SavedResult, choice: FigureChoice): Promise<SavedFigure> {
      const created = await client.post<{job_id: string}>(`/v1/revisions/${result.revision}/descriptive-preview`, {
        mode: "descriptive", selection: {source: "region", region_set_id: result.regionSet || "nuclei", metric: choice.metric, channel_id: choice.channel},
        group_by: "field", plot: {kind: "distribution", preset: "custom", width_inches: choice.width / 25.4, height_inches: choice.height / 25.4, language: choice.language ?? "en", y_label: choice.label, x_label: choice.xLabel ?? "", font_size: choice.fontSize ?? 7, y_min: choice.yMin ?? null, y_max: choice.yMax ?? null, y_tick_step: choice.yTickStep ?? null, point_size: choice.pointSize ?? null},
      });
      await waitJob(workspace, created.job_id);
      const saved = await client.request<DescriptiveResult>(`/v1/jobs/${created.job_id}/result`);
      if (saved.revision_id !== result.revision) throw new Error("図と測定値の解析版が一致しません。");
      return {job: created.job_id, revision: result.revision, choice, result: saved};
    },
    figureFiles(figure: SavedFigure) {
      const view = descriptiveFigureView(figure.result);
      return {view, files: figure.result.figure.source_files};
    },
    /** The stored discussion of one saved comparison, or null when none was made (AC-06). */
    async discussion(job: string): Promise<DiscussionView | null> {
      return client.request<DiscussionView | null>(`/v1/jobs/${job}/discussion`);
    },
    async discussionHistory(job: string): Promise<components["schemas"]["DiscussionHistory"]> {
      return client.request<components["schemas"]["DiscussionHistory"]>(`/v1/jobs/${job}/discussion-history`);
    },
    /** Sends the saved result with the summary the screen shows above it (never images, file names or paths), after
     * the researcher confirmed it (AC-02, AC-03). */
    async draftDiscussion(job: string, experiment: ExperimentNote, retryFailed = false, summary?: ShownSummary): Promise<DiscussionView> {
      return client.post<DiscussionView>(`/v1/jobs/${job}/discussion`, {transmission_confirmed: true, experiment, ...(summary ? {summary} : {}), ...(retryFailed ? {retry_failed: true} : {})});
    },
    async draft(workspace: string, goal: string, retryFailed = false, continuation?: {current_processing: ProposalProcessing | null; previous_goal: string; previous_proposal: ProposalDraft | null;field_id?:string}, messageId?: string): Promise<{proposal: ValidatedProposal | null; message: AssistantMessage; fields: ProposalFieldLink[]}> {
      // Called only after the one-time scope notice has been accepted in this workspace. Previews are on by
      // default in the API; only turning them off is sent, so the default request body is unchanged.
      const response = await client.post<{proposal: ValidatedProposal | null; channels: ProposalChannelLink[]; message?: AssistantMessage | null; fields?: ProposalFieldLink[]}>(`/v1/workspaces/${workspace}/proposal-drafts`, {goal, transmission_confirmed: true, ...(includePreviews() ? {} : {include_previews: false}), ...(retryFailed ? {retry_failed: true} : {}), ...continuation, ...(messageId ? {message_id: messageId} : {})});
      const proposal = response.proposal ? localProposal(response.proposal,response.channels) : null;
      // A recorded demo answer (the earlier response shape) carries no message: it is shown as answered and applicable.
      const message: AssistantMessage = response.message ?? {id: `local-${crypto.randomUUID()}`, field_id: continuation?.field_id ?? null, created: Date.now() / 1000, text: goal,
        state: "answered", reply: proposal ? [proposal.draft.rationale, ...(proposal.draft.missing_information ?? [])].join("\n") : null, applicable: !!proposal, reasons: [], stage: null, effect: "none"};
      return {proposal, message, fields: response.fields ?? []};
    },
    /** Asks the worker to start the workspace's analysis engine before a run (#317 SP-10): sent when the first field of
     * an addition is registered, again at the end of an addition (also a stopped or interrupted one) that took more
     * than a minute, so a warm engine is kept, and when a message goes to the AI. A hint only: never awaited for
     * anything, its failure is ignored and never shown, and the public demo (which answers recorded reads only) does
     * not send it. */
    async warmEngine(workspace: string): Promise<void> {
      if (!workspace || (!API_CONFIGURED && showcaseActive())) return;
      try {await client.request<void>(`/v1/workspaces/${workspace}/engine/warm`, {method: "POST"});} catch {/* a hint only */}
    },
    /** The researcher's messages to the AI in this workspace, oldest first. The public demo records none. */
    async listMessages(workspace: string): Promise<AssistantMessage[]> {
      if (!API_CONFIGURED && showcaseActive()) return [];
      return (await client.request<{messages: AssistantMessage[]}>(`/v1/workspaces/${workspace}/assistant-messages`)).messages;
    },
    /** Records what the researcher did with an answer (applied its settings, or applied and ran them). */
    async recordEffect(workspace: string, id: string, effect: "none" | "settings" | "run") {
      if (id.startsWith("local-") || (!API_CONFIGURED && showcaseActive())) return null;
      return client.request<AssistantMessage>(`/v1/workspaces/${workspace}/assistant-messages/${id}`, {method: "PATCH", body: JSON.stringify({effect})});
    },
  };
}
export type ApiAdapter = ReturnType<typeof createApiAdapter>;
/** One message to the AI and what came back (#284 W2); see the API's AssistantMessage. */
export type AssistantMessage = Omit<components["schemas"]["AssistantMessage"], "restorable" | "suggests_assignments"> & {restorable?: boolean; suggests_assignments?: boolean};
export type DiscussionView = components["schemas"]["DiscussionView"];
export type ExperimentNote = components["schemas"]["ExperimentNote"];
export type ShownSummary = components["schemas"]["ShownSummary"];
