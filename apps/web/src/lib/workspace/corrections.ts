/** A correction of the outlines as one request (K13-3 of the cloud migration plan): what is sent, and what its answer changes of
 * what is on screen. Nothing of the workspace is read again. */
import type {components} from "../generated";
import {ApiError} from "../api";
import type {Point} from "../types";
import type {MaskOperation, Recipe, SavedResult, WorkspaceSelection} from "./api-adapter";

type Answer = components["schemas"]["RegionCorrectionView"];
type Corrected = Omit<Answer["results"][number], "report" | "config" | "masks">;
/** The answer, with the report, the settings and the outlines in the types in which the workspace holds them. */
export type CorrectionAnswer = Omit<Answer, "results" | "selection"> & {selection: WorkspaceSelection; results: Array<Corrected & {
  report: {revision_id: string; protocol_version?: string; field_tables: Record<string, {rows: SavedResult["rows"]; channel_provenance?: SavedResult["channelProvenance"]}>;
    field_failures: Array<{field_id: string; reason: string}>; exclusions: SavedResult["exclusions"]};
  config: {recipe: Recipe | null; measurement?: SavedResult["measurement"]; backgrounds?: SavedResult["backgrounds"]; confirmed_channel_ids?: string[]};
  masks: {changed: Outline[]; removed_ids: number[]; metadata: SavedResult["masks"]["metadata"]}}>};
type Outline = SavedResult["masks"]["regions"][number];
/** What is changed: the regions, what was drawn, and why regions are left out (`exclude` only). */
export type CorrectionChange = Required<Pick<components["schemas"]["RegionCorrection"], "operation" | "ids" | "polygon">> & {reason?: string};

/** The regions that a drawing changes: none for a new one, the chosen ones for a merge, else the selected one. */
export function drawnChange(operation: MaskOperation, polygon: Point[], region?: number, merged: readonly number[] = []): CorrectionChange {
  if (operation === "merge" ? merged.length < 2 : polygon.length < 3 || (operation !== "add" && !region)) throw new Error("修正する領域と輪郭を指定してください。");
  return {operation, ids: operation === "add" ? [] : operation === "merge" ? [...merged] : [region!], polygon: operation === "merge" ? [] : polygon};
}

/** The outlines after a correction, in the order in which the service lists them. A region can have several outlines; those that did not
 * change stay the same objects, so that nothing is drawn again for them. */
export function correctedMasks(before: readonly Outline[], {changed, removed_ids, metadata}: CorrectionAnswer["results"][number]["masks"]): SavedResult["masks"] {
  const touched = new Set([...removed_ids, ...changed.map(({id}) => id)]);
  return {regions: [...before.filter(({id}) => !touched.has(id)), ...changed].sort((one, other) => one.id - other.id), metadata};
}

/** What was drawn or chosen on an image, to be saved: `on` are the outlines of the regions that it corrects, as they were then. */
export interface Drawing {operation: MaskOperation | "delete"; polygon: Point[]; region?: number; merged: number[]; on: Record<number, string>}
/** One that is on its way, or that was refused and is kept until it is saved again or given up. `ids`: the regions that it corrects;
 * `reload`: something else was saved elsewhere, and is to be read first. */
export interface SentDrawing extends Omit<Drawing, "operation"> {/** An undo or a redo waits for its turn as well. */ operation: Drawing["operation"] | "undo" | "redo"; id: number; ids: number[]; state: "waiting" | "saving" | "refused"; reason: string; reload: boolean}
export const isStep = (operation: SentDrawing["operation"]): operation is "undo" | "redo" => operation === "undo" || operation === "redo";
export const drawnIds = ({operation, region, merged}: Pick<Drawing, "operation" | "region" | "merged">) => operation === "add" || region === undefined ? operation === "merge" ? [...merged] : [] : operation === "merge" ? [...merged] : [region];
/** The outlines of these regions, by which it is told whether they are still the same. */
export const outlinesOf = (regions: readonly Outline[], ids: readonly number[]): Record<number, string> =>
  Object.fromEntries(ids.map(id => [id, JSON.stringify(regions.filter(region => region.id === id).map(({points}) => points))]));
export const sameOutlinesOn = (on: Drawing["on"], regions: readonly Outline[]) => Object.entries(outlinesOf(regions, Object.keys(on).map(Number))).every(([id, value]) => on[Number(id)] === value);

/** What another adopted result changes on the image: the regions of before that go or look otherwise, and how those look that come. */
export function outlineChange(before: readonly Outline[], after: readonly Outline[]): {ids: number[]; outlines: Point[][]} {
  const by = (regions: readonly Outline[]) => {const all = new Map<number, Point[][]>();for (const {id, points} of regions) all.set(id, [...all.get(id) ?? [], points]);return all;};
  const one = by(before), other = by(after), same = (id: number) => JSON.stringify(one.get(id)) === JSON.stringify(other.get(id));
  return {ids: [...one.keys()].filter(id => !same(id)), outlines: [...other].flatMap(([id, points]) => same(id) ? [] : points)};
}

/** Of a field's results, those that the saved selection uses. What was made from outlines that changed is not among them. */
export function stillAdopted<T extends {result: {revision: string}}>(results: Partial<Record<string, T>>, selection: WorkspaceSelection | null, field: string): Partial<Record<string, T>> {
  const entry = selection?.entries.find(value => value.field_id === field), used = new Set([entry?.revision_id, ...Object.values(entry?.target_revisions ?? {})]);
  return Object.fromEntries(Object.entries(results).filter(([, value]) => !!value && used.has(value.result.revision)));
}

const CHANGED = ["workspace_selection_changed", "channel_assignments_changed", "stale_region_mask"];
/** What is said where the saved outlines or stains are no longer those on screen, whoever changed them. */
export const CONTENT_CHANGED = "保存されている内容が、画面に出ているものと違います。再読み込みしてください。";
/** Why a drawing was not saved, as short as it stands on the image; `reload`: what is saved is to be read first. */
export function whyRefused(error: unknown, text: string): {reason: string; reload: boolean} {
  const code = error instanceof ApiError ? error.code : "", reload = text.includes("再読み込み");
  return {reason: text === CONTENT_CHANGED ? "保存されている内容が、画面と違います。" : code === "overlap_requires_explicit_merge" ? "ほかの領域と重なっています。" : text, reload};
}
export const contentChanged = (error: unknown) => error instanceof ApiError && CHANGED.includes(error.code);
export const said = (error: unknown) => contentChanged(error) ? new Error(CONTENT_CHANGED) : error;
