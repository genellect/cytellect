import {workspaceNotExpired} from "../retention";
/** Stage-one review: read saved inputs/adoptions only; never run or adopt an analysis. */
import {effectiveChannelAssignments} from "./channel-assignments";
import {ApiError, fetchPrivateResponse, post, request} from "../api";
import {PREVIEW_DISPLAY_HEADER, readPreviewDisplay, type DisplayReceipt} from "../preview-display";
import type {Workspace} from "../types";
import {createApiAdapter, type ChannelAssignments, type ImportedField, type Recipe, type SavedResult, type StainSource} from "./api-adapter";

export type ReviewTarget = "nuclei" | "nucleoli" | "nucleoplasm" | "cell";
export interface ReviewChannel {
  id: string;
  label: string;
  stain: string | null;
  role: "nuclear" | "measure" | "unused" | null;
  /** Where `stain` came from: a saved assignment, or the registered channel's identity source. */
  stainSource?: StainSource | "assignment";
}
export interface ReviewField {
  id: string;
  label: string;
  /** Defining channel of the loaded, adopted nucleus revision; never a stain inference. */
  nuclearChannelId?: string;
  metadata?: Record<string,string|number|null>;
  kind?:"analysis"|"reference";referenceFor?:string|null;
  width: number;
  height: number;
  /** XY pixel size in µm, or null when neither the file nor the researcher gives one (I04). */
  pixelSizeUm?: {x: number; y: number} | null;
  /** Where the size comes from: the file, or the researcher's entry (also a size confirmed before 2026-12). */
  pixelSizeSource?: "file" | "entered";
  /** The acquisition date the file records, as it writes it. */
  acquiredOn?: string | null;
  /** The files that it was read from, with the folders above them; none for an image added before there were imports. */
  paths?: readonly string[];
  /** How it was read from them (an import), in words and as it can be changed. ``note``: what of it changes the values. */
  read?: {lines: readonly string[]; note: string | null; how: NonNullable<ImportedField["image_info"]["reading"]>};
  channels: ReviewChannel[];
  previews: Record<string, string>;
  previewDisplay?: Record<string, DisplayReceipt>;
  results: Partial<Record<ReviewTarget, SavedResult>>;
  error?: string;
  exclusionReason?: string;
}
export interface ReviewData {
  workspaceId: string;
  title: string;
  fields: ReviewField[];
  channels: ReviewChannel[];
  warnings?: string[];
}

function biologicalTarget(recipe: Recipe): ReviewTarget | null {
  if (recipe.source === "stardist_nuclear") return "nuclei";
  if (recipe.source === "fiji_nuclear_compartment" && (recipe.compartment === "nucleoli" || recipe.compartment === "nucleoplasm")) return recipe.compartment;
  if (recipe.source === "manual" && recipe.region_set_id === "cell") return "cell";
  // Other named region sets or a
  // bright connected component must never be promoted to a cell/nucleolus.
  return null;
}

async function ensureSession() {
  try {
    const session = await request<{authenticated: boolean}>("/v1/session");
    if (!session.authenticated) throw new Error("session_required");
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401 && process.env.NEXT_PUBLIC_CYTELLECT_DESKTOP_OWNER === "true")) throw error;
    // The existing Desktop owner bootstrap is the sole permitted mutation.
    await post("/v1/desktop/session");
  }
}

/** Revokes the preview URLs of `data`, except those `kept` still shows (previews reused by a reload). */
export function releaseReviewPreview(data: ReviewData, kept?: ReviewData | null) {
  const shown = new Set(kept?.fields.flatMap(field => Object.values(field.previews)) ?? []);
  for (const url of new Set(data.fields.flatMap(field => Object.values(field.previews)))) if (!shown.has(url)) URL.revokeObjectURL(url);
}

/** The workspaces that are neither deleted nor expired, the newest first. */
export async function savedWorkspaces(): Promise<Array<Workspace & {created: number}>> {
  await ensureSession();
  // API returns a bare, unsorted list; created is in WorkspaceView's response.
  const saved = await request<Array<Workspace & {created: number; deleted: boolean}>>("/v1/workspaces");
  return saved.filter(value => !value.deleted && workspaceNotExpired(value.expires)).sort((left, right) => right.created - left.created);
}
export const renameWorkspace = (id: string, title: string) => request<Workspace>(`/v1/workspaces/${encodeURIComponent(id)}`, {method: "PATCH", body: JSON.stringify({title})});
export const removeWorkspace = (id: string) => request(`/v1/workspaces/${encodeURIComponent(id)}`, {method: "DELETE"});
export const newestWorkspaceId = async (): Promise<string | undefined> => (await savedWorkspaces())[0]?.id;

/** `reuse`: data already shown for this workspace; a field's channel preview found there is kept
 * instead of fetched again (a field's image never changes). `read`: how a saved result is read (the workspace keeps
 * the results it has read, since a revision's result never changes, #317 A4); by default it is read again.
 * `pictures` false: without the channel previews, for a screen that loads its pictures when they come into view. */
export async function loadReviewPreview(workspaceId?: string, fieldIds?: readonly string[], options: {limit?: number; reuse?: ReviewData | null; pictures?: boolean;
  read?: (revision: string, field: string, recipe?: Recipe) => Promise<SavedResult>} = {}): Promise<ReviewData> {
  await ensureSession();
  if (!workspaceId) {
    workspaceId = await newestWorkspaceId();
    if (!workspaceId) throw new Error("no_saved_workspace");
  }
  const reused = options.reuse?.workspaceId === workspaceId ? new Map(options.reuse.fields.map(field => [field.id, field])) : new Map<string, ReviewField>();
  const adapter = createApiAdapter();
  const saved = await adapter.restore(workspaceId);
  const data: ReviewData = {workspaceId, title: saved.record.title, fields: [], channels: [], warnings: []};
  let assignments: ChannelAssignments = {version: 0, assignments: []};
  try {assignments = await adapter.getChannelAssignments(workspaceId);}
  catch {data.warnings!.push("保存した染色設定を取得できません。登録時の名称を表示しています。");}
  let links:import("./api-adapter").FieldLinks={version:0,entries:[]};
  try{links=await adapter.getFieldLinks(workspaceId);}catch{data.warnings!.push("補助画像の対応を取得できません。");}
  // Fields, their saved results and their channel previews load concurrently; the order of
  // fields, channels and warnings stays the registered order (the workspace lists fields by group, run and name,
  // orderedFields). `limit` loads only the first fields.
  const inputs = [...saved.fields.entries()].filter(([, input]) => !fieldIds || fieldIds.includes(input.id)).slice(0, options.limit);
  const loaded: Array<{field: ReviewField; channels: ReviewField["channels"]}> = [];
  async function loadField(index: number, input: (typeof saved.fields)[number]) {
      const errors: string[] = [];
      const assigned=new Map(effectiveChannelAssignments(assignments,input.id).map(value=>[value.channel_id,value]));
      const link=links.entries.find(value=>value.field_id===input.id);
      const channels = input.image_info.channels.map(channel => {
        const assignment = assigned.get(channel.channel_id);
        // Without a stain a channel is called as its file calls it (AF647, Cy3); a stain that was taken away is not named again.
        return {id: channel.channel_id, label: assignment ? assignment.stain || (channel.stain ? channel.channel_id : channel.label) : channel.label,
          stain: assignment ? assignment.stain : channel.stain, role: assignment?.role ?? null,
          stainSource: assignment ? "assignment" as const : channel.identity_source};
      });
      const displayName = input.display_name;
      const field: ReviewField = {id: input.id, label: typeof displayName === "string" && displayName.trim() ? displayName : `視野 ${index + 1}`,
        metadata: input.metadata,kind:link?.kind??"analysis",referenceFor:link?.reference_for_field_id??null, width: input.image_info.shape[1], height: input.image_info.shape[0],
        pixelSizeUm: input.image_info.calibration ? {x: input.image_info.calibration.pixel_size_x_um, y: input.image_info.calibration.pixel_size_y_um} : null,
        pixelSizeSource: input.image_info.calibration?.source === "file" ? "file" : "entered", acquiredOn: input.image_info.acquisition?.acquired_on ?? null,
        ...(input.image_info.reading ? {paths: input.image_info.reading.sources.map(({path}) => path), read: {lines: input.reading_lines ?? [], note: input.axis_note ?? null, how: input.image_info.reading}} : {}),
        channels, previews: {}, previewDisplay: {}, results: {}};
      const entry = saved.selection.entries.find(value => value.field_id === input.id);
      if (entry?.exclusion_reason) field.exclusionReason = entry.exclusion_reason;
      const selectedIds = new Set(Object.values(entry?.target_revisions ?? {}));
      if (entry?.revision_id) selectedIds.add(entry.revision_id);
      const recipes: Partial<Record<ReviewTarget, Recipe>> = {};
      const results = [...selectedIds].map(async id => {
        const revision = saved.revisions.find(value => value.id === id);
        if (!revision || !revision.config.field_ids.includes(input.id)) {errors.push("採用した解析版の出典を確認できません。"); return;}
        const target = biologicalTarget(revision.config.recipe);
        if (!target) return;
        const mapped = entry?.target_revisions?.[target];
        if (mapped && mapped !== id) return;
        if (revision.state !== "succeeded") {errors.push("採用した解析版が未完了です。"); return;}
        try {
          field.results[target] = await (options.read ?? adapter.readResult)(id, input.id, revision.config.recipe);
          recipes[target] = revision.config.recipe;
        } catch {errors.push("採用した領域または測定値を読み込めません。");}
      });
      const previous = reused.get(input.id);
      const previews = (options.pictures === false ? [] : channels).map(async channel => {
        const known = previous?.previews[channel.id];
        if (known && previous?.previewDisplay?.[channel.id] !== undefined) {field.previews[channel.id] = known; field.previewDisplay![channel.id] = previous.previewDisplay[channel.id]; return;}
        try {
          const response = await fetchPrivateResponse(`/v1/region-fields/${encodeURIComponent(input.id)}/preview?channel_id=${encodeURIComponent(channel.id)}&gain=1`);
          const receipt = readPreviewDisplay(response.headers.get(PREVIEW_DISPLAY_HEADER), {fieldId: input.id, channel: channel.id, gain: 1, composite: false});
          field.previews[channel.id] = URL.createObjectURL(await response.blob());
          field.previewDisplay![channel.id] = receipt;
        } catch {errors.push("画像プレビューを読み込めません。");}
      });
      loaded.push({field, channels});
      await Promise.all([...results, ...previews]);
      for (const target of ["nucleoli", "nucleoplasm"] as const) {
        const recipe = recipes[target];
        if (recipe && (recipe.nuclear_revision_id !== field.results.nuclei?.revision ||
          recipe.nuclear_channel_id !== recipes.nuclei?.defining_channel_id ||
          (target === "nucleoplasm" && recipe.nucleolar_revision_id && recipe.nucleolar_revision_id !== field.results.nucleoli?.revision))) {
          delete field.results[target];
          errors.push("保存した子領域と採用中の親領域の版が一致しません。");
        }
      }
      if (field.results.nuclei && recipes.nuclei?.defining_channel_id &&
        channels.some(channel => channel.id === recipes.nuclei!.defining_channel_id)) {
        field.nuclearChannelId = recipes.nuclei.defining_channel_id;
      }
      if (errors.length) field.error = [...new Set(errors)].join(" ");
  }
  try {
    const settled = await Promise.allSettled(inputs.map(([index, input]) => loadField(index, input)));
    const order = new Map(inputs.map(([, input], position) => [input.id, position]));
    loaded.sort((left, right) => order.get(left.field.id)! - order.get(right.field.id)!);
    data.fields = loaded.map(value => value.field);
    const failed = settled.find(value => value.status === "rejected");
    if (failed) throw (failed as PromiseRejectedResult).reason;
    for (const {channels} of loaded) for (const channel of channels) {
      const existing = data.channels.find(value => value.id === channel.id);
      if (!existing) data.channels.push(channel);
      else if (existing.stain !== channel.stain) data.warnings!.push("同じチャンネルの登録名称が視野間で異なります。各画像の名称を確認してください。");
    }
    data.warnings = [...new Set(data.warnings)];
    return data;
  } catch (error) {
    releaseReviewPreview(data, options.reuse);
    throw error;
  }
}
