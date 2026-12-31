import {unanswered} from "../unanswered";
import {workspaceNotExpired} from "../retention";
/** Stage-one review: read saved inputs/adoptions only; never run or adopt an analysis. */
import {decidedBy, effectiveChannelAssignments} from "./channel-assignments";
import {ApiError, CLOUD_MODE, fetchPrivateResponse, post, request} from "../api";
import {PREVIEW_DISPLAY_HEADER, readPreviewDisplay, type DisplayReceipt} from "../preview-display";
import type {Workspace} from "../types";
import {createApiAdapter, recorded, type ChannelAssignments, type Decided, type FieldLinks, type ImportedField, type Recipe, type SavedResult, type SavedWorkspace, type StainSource} from "./api-adapter";
import {isPartial, summarised} from "./result-regions";

export type ReviewTarget = "nuclei" | "nucleoli" | "nucleoplasm" | "cell";
export interface ReviewChannel {
  id: string;
  label: string;
  stain: string | null;
  role: "nuclear" | "measure" | "unused" | null;
  /** Where `stain` came from: a saved assignment, or the registered channel's identity source. */
  stainSource?: StainSource | "assignment";
  /** By what the service knows that it is the colour of this ID in the other images (an import). */
  matched?: NonNullable<ImportedField["image_info"]["reading"]>["colours"][number]["matched"];
}
/** What a colour is called: by its stain, else as its file calls it (AF647, Cy3), else by its ID. */
export const channelName = ({id, label, stain}: {id: string; label?: string; stain?: string | null}): string => stain || label || id;
/** The same with the ID, where one of several is chosen and the ID says more than the name: "DNA · c2", and "DAPI" for dapi. */
export const channelChoice = (channel: Parameters<typeof channelName>[0]): string => {const name = channelName(channel), plain = (text: string) => text.normalize("NFKC").toLowerCase().replace(/[\s_-]/g, "");return plain(name) === plain(channel.id) ? name : `${name} · ${channel.id}`;};
export interface ReviewField {
  id: string;
  label: string;
  /** Defining channel of the loaded, adopted nucleus revision; never a stain inference. */
  nuclearChannelId?: string;
  /** How its stain roles were found, when no person chose them; `fileChannels`: where it has roles, its channels as its own file has them. */
  decided?: Decided; fileChannels?: ReviewChannel[];
  /** It has adopted results, as the record of the selection says, also when they could not be read now. */
  adopted?: boolean;
  /** The colours that show the nuclei which these results rest on, as the record says, whatever could be read or is hidden now. */
  restsOn?: string[];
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
  /** The channels whose image could not be read. One that is in neither is still to come. */
  missing?: string[];
  /** Those of them that are asked for again. */
  again?: string[];
  previewDisplay?: Record<string, DisplayReceipt>;
  /** Small images of its channels, for the lists of fields (`listImage`). */
  listImages?: Record<string, string>;
  /** Channels whose small image has one brightness everywhere: a colour of a picture that holds nothing. */
  blank?: readonly string[];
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
  /** What the fields were read from, so that the runtime does not read it again. */
  source?: {saved: SavedWorkspace; assignments: ChannelAssignments};
  /** The roles of the colours could not be read: the fields show those of their files. That is no word of a person having said nothing. */
  rolesUnread?: boolean;
}

/** The colour that shows the nuclei which a result has, or was found with (nucleoli, cells). */
const nucleiOf = (recipe: Recipe): string | undefined => recipe.source === "stardist_nuclear" ? recipe.defining_channel_id : recipe.nuclear_channel_id ?? undefined;
function biologicalTarget(recipe: Recipe): ReviewTarget | null {
  if (recipe.source === "stardist_nuclear") return "nuclei";
  if (recipe.source === "fiji_nuclear_compartment" && (recipe.compartment === "nucleoli" || recipe.compartment === "nucleoplasm")) return recipe.compartment;
  if ((recipe.source === "manual" || recipe.source === "cellpose_cell") && recipe.region_set_id === "cell") return "cell";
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

/** The URLs of the images a field holds. */
export const heldImages = (field: Pick<ReviewField, "previews" | "listImages">) => [...Object.values(field.previews), ...Object.values(field.listImages ?? {})];
/** Revokes the preview URLs of `data`, except those `kept` still shows (previews reused by a reload). */
export function releaseReviewPreview(data: ReviewData, kept?: ReviewData | null) {
  const shown = new Set(kept?.fields.flatMap(heldImages) ?? []);
  for (const url of new Set(data.fields.flatMap(heldImages))) if (!shown.has(url)) URL.revokeObjectURL(url);
}

/** The newest workspace that is neither deleted nor expired, or undefined when there is none. The Web service opens an analysis
 * only by its number: without one, a new analysis begins. */
export async function newestWorkspaceId(): Promise<string | undefined> {
  if (CLOUD_MODE) return undefined;
  await ensureSession();
  // API returns a bare, unsorted list; created is in WorkspaceView's response.
  const saved = await request<Array<Workspace & {created: number; deleted: boolean}>>("/v1/workspaces");
  return saved.filter(value => !value.deleted && workspaceNotExpired(value.expires))
    .sort((left, right) => right.created - left.created)[0]?.id;
}

export const ROLES_UNREAD = "保存した染色設定を取得できません。登録時の名称を表示しています。";
/** A registered image as the workspace lists it: its name, its channels and its pixel size. Its pixels and its results are
 * read apart. `position`: its place in the order of registration, which names a field without a name. */
export function reviewField(input: ImportedField, position: number, assignments: ChannelAssignments, link?: FieldLinks["entries"][number]): ReviewField {
  const displayName = input.display_name;
  return {id: input.id, label: typeof displayName === "string" && displayName.trim() ? displayName : `視野 ${position + 1}`,
    metadata: input.metadata, kind: link?.kind ?? "analysis", referenceFor: link?.reference_for_field_id ?? null, width: input.image_info.shape[1], height: input.image_info.shape[0],
    pixelSizeUm: input.image_info.calibration ? {x: input.image_info.calibration.pixel_size_x_um, y: input.image_info.calibration.pixel_size_y_um} : null,
    pixelSizeSource: input.image_info.calibration?.source === "file" ? "file" : "entered", acquiredOn: input.image_info.acquisition?.acquired_on ?? null,
    ...(input.image_info.reading ? {paths: input.image_info.reading.sources.map(({path}) => path), read: {lines: input.reading_lines ?? [], note: input.axis_note ?? null, how: input.image_info.reading}} : {}),
    ...rolesRead(input, assignments), previews: {}, previewDisplay: {}, results: {}};
}
/** What is saved of the colours of a field, and who said it. */
export function rolesRead(input: ImportedField, assignments: ChannelAssignments): Pick<ReviewField, "channels" | "decided" | "fileChannels"> {
  const assigned = new Map(effectiveChannelAssignments(assignments, input.id).map(value => [value.channel_id, value]));
  const matched = new Map(input.image_info.reading?.colours.map(colour => [colour.channel_id, colour.matched]));
  const channels = input.image_info.channels.map(channel => {
    const assignment = assigned.get(channel.channel_id);
    // Without a stain a channel is called as its file calls it (AF647, Cy3); a stain that was taken away is not named again.
    return {id: channel.channel_id, label: assignment ? assignment.stain || (channel.stain ? channel.channel_id : channel.label) : channel.label,
      stain: assignment ? assignment.stain : channel.stain, role: assignment?.role ?? null,
      stainSource: assignment ? "assignment" as const : channel.identity_source, ...(matched.has(channel.channel_id) ? {matched: matched.get(channel.channel_id)} : {})};
  });
  const decided = decidedBy(assignments, input.id);
  const fileChannels = assigned.size ? input.image_info.channels.map((channel, at): ReviewChannel => ({...channels[at], label: channel.label, stain: channel.stain, role: null, stainSource: channel.identity_source})) : undefined;
  return {channels, ...(decided ? {decided} : {}), ...(fileChannels ? {fileChannels} : {})};
}
/** Reads the image of a channel of a field. */
export async function readPreview(field: string, channel: string): Promise<{url: string; display: DisplayReceipt}> {
  const response = await fetchPrivateResponse(`/v1/region-fields/${encodeURIComponent(field)}/preview?channel_id=${encodeURIComponent(channel)}&gain=1`);
  const display = readPreviewDisplay(response.headers.get(PREVIEW_DISPLAY_HEADER), {fieldId: field, channel, gain: 1, composite: false});
  return {url: URL.createObjectURL(await response.blob()), display};
}
/** Reads the images of all channels of a field that it does not hold yet. Whether every one could be read. */
async function readPreviews(field: Pick<ReviewField, "id" | "channels" | "previews" | "previewDisplay" | "missing">): Promise<boolean> {
  await Promise.all(field.channels.filter(({id}) => !hasPreview(field, id)).map(async ({id}) => {
    try {const {url, display} = await readPreview(field.id, id); field.previews[id] = url; field.previewDisplay![id] = display;}
    catch {field.missing = [...field.missing ?? [], id];}
  }));
  return !field.missing;
}
export const hasPreview = (field: Pick<ReviewField, "previews" | "previewDisplay">, channel: string) => !!field.previews[channel] && field.previewDisplay?.[channel] !== undefined;
export const PREVIEW_FAILED = "画像プレビューを読み込めません。", RESULTS_FAILED = "採用した領域または測定値を読み込めません。";
/** What a field says is wrong, with `reason` while it holds and without it once it does not. */
export function withReason(error: string | undefined, reason: string, holds: boolean): string | undefined {
  if (!!error?.includes(reason) === holds) return error;
  if (holds) return [reason, error].filter(Boolean).join("\n");
  // Several reasons may share a line; each step of a run that failed has a line of its own.
  return error!.split("\n").map(line => line.split(reason).map(part => part.trim()).filter(Boolean).join(" ")).filter(Boolean).join("\n") || undefined;
}
/** What stands in place of the rows of a field's result that is not read whole; nothing for one that is. */
export const unreadRows = (result: SavedResult | undefined, error: string | undefined) =>
  !isPartial(result) ? undefined : error?.includes(RESULTS_FAILED) ? "測定値を読み込めません。" : "読み込み中…";
/** A field's image in a list: its small one, else the one it is open with. */
export const listImage = (field: Pick<ReviewField, "previews" | "listImages">, channel: string | undefined) =>
  channel === undefined ? undefined : field.listImages?.[channel] ?? field.previews[channel];
/** The channel that a list shows of a field: the nuclei where they are known, else the first stain that shows anything. */
export function listChannel(field: Pick<ReviewField, "channels" | "nuclearChannelId" | "read" | "blank">): string | undefined {
  const known = field.nuclearChannelId || field.channels.find(channel => channel.role === "nuclear")?.id || field.read?.how.nuclei;
  if (known) return known;
  const light = throughTheSample(field), order = [...field.channels.filter(({id}) => !light.has(id)), ...field.channels.filter(({id}) => light.has(id))];
  return (order.find(({id}) => !field.blank?.includes(id)) ?? order[0])?.id;
}
/** The channels in light through the sample (bright field, DIC), as the file records them: pictures to look at, and no stain. */
export const throughTheSample = (field: Pick<ReviewField, "read">): ReadonlySet<string> => new Set(field.read?.how.colours.flatMap(colour => colour.transmitted ? [colour.channel_id] : []));
/** Reads the small image of a channel, and whether it has one brightness everywhere; the recorded demo has the whole one alone. */
export async function readListImage(field: string, channel: string): Promise<{url: string; blank: boolean}> {
  const response = await fetchPrivateResponse(`/v1/region-fields/${encodeURIComponent(field)}/preview?channel_id=${encodeURIComponent(channel)}&gain=1${recorded() ? "" : "&size=small"}`);
  let shown: {percentile_low_value?: number; percentile_high_value?: number} | undefined;
  try {shown = (JSON.parse(response.headers.get(PREVIEW_DISPLAY_HEADER) ?? "{}") as {planes?: Array<typeof shown>}).planes?.[0];} catch {/* An image without its range is shown all the same. */}
  return {url: URL.createObjectURL(await response.blob()), blank: shown?.percentile_low_value !== undefined && shown.percentile_low_value === shown.percentile_high_value};
}

/** Reads a saved workspace. Every field is listed at once with what is known of its results, and no image is waited for: the
 * runtime reads those of the fields that come on the screen (`showFields`), with their regions. The regions of the fields that are there
 * already (`shown`) are read here, so that they stay. The recorded demo has no such summary: it reads each field whole, all of
 * them, or `fieldIds`, or the first `limit`.
 * `reuse`: data already shown for this workspace; the images found there are kept (a field's image never changes).
 * `read`: how a result is read with its regions (the workspace keeps those it has read, #317 A4); by default it is read
 * again. */
export async function loadReviewPreview(workspaceId?: string, fieldIds?: readonly string[], options: {limit?: number; reuse?: ReviewData | null; adapter?: Pick<ReturnType<typeof createApiAdapter>, "restore" | "getChannelAssignments" | "getFieldLinks" | "readResult">;
  shown?: ReadonlySet<string>; read?: (revision: string, field: string, recipe?: Recipe) => Promise<SavedResult>} = {}): Promise<ReviewData> {
  // On the Web service it is known who is there before an analysis opens.
  if (!CLOUD_MODE) await ensureSession();
  if (!workspaceId) {
    workspaceId = await newestWorkspaceId();
    if (!workspaceId) throw new Error("no_saved_workspace");
  }
  const reused = options.reuse?.workspaceId === workspaceId ? new Map(options.reuse.fields.map(field => [field.id, field])) : new Map<string, ReviewField>();
  const adapter = options.adapter ?? createApiAdapter(), read = options.read ?? adapter.readResult;
  // Asked for together: none of them needs another one's answer.
  const [restored, roles, linked] = await Promise.allSettled([adapter.restore(workspaceId), adapter.getChannelAssignments(workspaceId), adapter.getFieldLinks(workspaceId)]);
  if (restored.status === "rejected") throw restored.reason;
  const saved = restored.value;
  const data: ReviewData = {workspaceId, title: saved.record.title, fields: [], channels: [], warnings: []};
  const assignments: ChannelAssignments = roles.status === "fulfilled" ? roles.value : {version: 0, assignments: []};
  if (roles.status === "fulfilled") data.source = {saved, assignments}; else {data.rolesUnread = true;data.warnings!.push(ROLES_UNREAD);}
  const links: FieldLinks = linked.status === "fulfilled" ? linked.value : {version: 0, entries: []};
  if (linked.status === "rejected") data.warnings!.push("補助画像の対応を取得できません。");
  const linkOf = new Map(links.entries.map(value => [value.field_id, value])), entryOf = new Map(saved.selection.entries.map(value => [value.field_id, value]));
  const revisions = new Map(saved.revisions.map(value => [value.id, value]));
  const summaries = saved.results && new Map(saved.results.map(value => [`${value.revision_id}\u0000${value.field_id}`, value]));
  // The order of fields, channels and warnings stays the registered order (the workspace lists fields by group, run and
  // name, orderedFields).
  const inputs = [...saved.fields.entries()].filter(([, input]) => !!summaries || !fieldIds || fieldIds.includes(input.id)).slice(0, summaries ? undefined : options.limit);
  const listed = inputs.map(([position, input]) => reviewField(input, position, assignments, linkOf.get(input.id)));
  const onScreen = (id: string) => !summaries || !!options.shown?.has(id);
  async function loadField(field: ReviewField) {
      const errors: string[] = [];
      const entry = entryOf.get(field.id), previous = reused.get(field.id);
      if (entry?.exclusion_reason) field.exclusionReason = entry.exclusion_reason;
      const selectedIds = new Set(Object.values(entry?.target_revisions ?? {}));
      if (entry?.revision_id) selectedIds.add(entry.revision_id);
      if (selectedIds.size) field.adopted = true;
      const recipes: Partial<Record<ReviewTarget, Recipe>> = {};
      const results = [...selectedIds].map(async id => {
        const summary = summaries?.get(`${id}\u0000${field.id}`), revision = revisions.get(id);
        const recipe = summary?.recipe ?? (revision?.config.field_ids.includes(field.id) ? revision.config.recipe : undefined);
        if (!recipe) {errors.push("採用した解析版の出典を確認できません。"); return;}
        const target = biologicalTarget(recipe);
        if (!target) return;
        const mapped = entry?.target_revisions?.[target];
        if (mapped && mapped !== id) return;
        const nuclei = nucleiOf(recipe);if (nuclei) field.restsOn = [...new Set([...field.restsOn ?? [], nuclei])];
        if (revision && revision.state !== "succeeded") {errors.push("採用した解析版が未完了です。"); return;}
        try {
          if (summary?.failure) throw new Error(summary.failure);
          // Of a result that does not come now it stays known that there is one: the runtime reads its regions again.
          field.results[target] = summary && !onScreen(field.id) ? summarised(summary) : await read(id, field.id, recipe).catch(error => {if (!summary || !unanswered(error)) throw error; return summarised(summary);});
          recipes[target] = recipe;
        } catch {errors.push(RESULTS_FAILED);}
      });
      // The images already shown are kept, whichever field they are of.
      for (const {id} of previous ? field.channels : []) if (hasPreview(previous!, id)) {field.previews[id] = previous!.previews[id]; field.previewDisplay![id] = previous!.previewDisplay![id];}
      if (previous?.listImages) field.listImages = previous.listImages;
      if (previous?.blank) field.blank = previous.blank;
      const previews = !summaries ? readPreviews(field) : Promise.resolve(true);
      data.fields.push(field);
      await Promise.all(results);
      if (!await previews) errors.push(PREVIEW_FAILED);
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
        field.channels.some(channel => channel.id === recipes.nuclei!.defining_channel_id)) {
        field.nuclearChannelId = recipes.nuclei.defining_channel_id;
      }
      if (errors.length) field.error = [...new Set(errors)].join(" ");
  }
  try {
    const settled = await Promise.allSettled(listed.map(loadField));
    const failed = settled.find(value => value.status === "rejected");
    if (failed) throw (failed as PromiseRejectedResult).reason;
    const known = new Map<string, ReviewChannel>();
    for (const {channels} of data.fields) for (const channel of channels) {
      const existing = known.get(channel.id);
      if (!existing) {known.set(channel.id, channel); data.channels.push(channel);}
      else if (existing.stain !== channel.stain) data.warnings!.push("同じチャンネルの登録名称が視野間で異なります。各画像の名称を確認してください。");
    }
    data.warnings = [...new Set(data.warnings)];
    return data;
  } catch (error) {
    releaseReviewPreview(data, options.reuse);
    throw error;
  }
}
