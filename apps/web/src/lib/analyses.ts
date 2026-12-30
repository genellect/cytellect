/** The analyses of a laboratory as its first screen shows them: the newest first, each with its figure, images and groups. */
import {compositeLayers, overlayChannels} from "@/components/workspace/review/composite-layers";
import {fetchBlob, request} from "./api";
import type {ChannelAssignments, ImportedField, WorkspaceRun} from "./workspace/api-adapter";
import {intakePath} from "./workspace/dropped-files";
import {stainOf} from "./workspace/grouping";
import {reviewField} from "./workspace/review-preview";
import {progressLine} from "./workspace/run-progress";

export interface Analysis {id: string; title: string; created: number}
interface Listed extends Analysis {deleted: boolean}
interface Saved {spec: {experiment?: {fields?: Record<string, {group_id: string; run_id: string}>} | null} | null}
interface ListedJob {id: string; kind: string; state: string; created: number}

export async function listAnalyses(): Promise<Analysis[]> {
  const listed = await request<Listed[]>("/v1/workspaces");
  return listed.filter(value => !value.deleted).sort((a, b) => b.created - a.created).map(({id, title, created}) => ({id, title, created}));
}

/** An image is its stains, each a grey picture and its colour. */
export type Picture = {url: string; color: string}[];
/** What a sheet shows of an analysis beside its name: its newest figure with its first image, or before there is one, up to three
 * of its images. `running`: how far the run is. `unread`: a picture did not come, so that it is asked for again. */
export interface AnalysisFacts {groups: number; runs: number; images: number; running: string; figure: string; pictures: Picture[]; unread: boolean}
/** The service has no such picture. An ended session, too many requests and a service or a connection that is down pass. */
const gone = (failure: unknown) => {const status = (failure as {status?: number} | null)?.status ?? 0; return status >= 400 && status < 500 && ![401, 408, 409, 429].includes(status);};
const DRAWN = ["statistics", "figure-render", "table-statistics"], TARGETS: Record<string, string> = {nuclei: "核", nucleoli: "核小体", nucleoplasm: "核質", cell: "細胞ROI"};

/** How far the detection is, in the words of the analysis screen; "" when none is under way. */
export async function readProgress(id: string): Promise<string> {
  const run = await request<WorkspaceRun | null>(`/v1/workspaces/${id}/runs/current`);
  return run?.state === "queued" || run?.state === "running" ? progressLine(run, () => "", target => TARGETS[target] ?? target) : "";
}

/** Asks for the fields, the jobs, the saved settings and the stains; for the run while one is under way; then for the figure and
 * the small picture of at most two stains of one image, or of three images. */
export async function readFacts(id: string): Promise<AnalysisFacts> {
  const read = <T,>(what: string) => request<T>(`/v1/workspaces/${id}/${what}`);
  const [fields, jobs, saved, stains] = await Promise.all([read<ImportedField[]>("region-fields"), read<ListedJob[]>("jobs"), read<Saved>("analysis-spec"), read<ChannelAssignments>("channel-assignments")]);
  const active = jobs.some(job => job.kind === "analysis" && ["queued", "running"].includes(job.state));
  const drawn = jobs.filter(job => job.state === "succeeded" && DRAWN.includes(job.kind)).sort((a, b) => b.created - a.created)[0];
  let unread = false;
  const picture = async (path: string) => {
    try {return URL.createObjectURL(await fetchBlob(path));} catch (failure) {if (!gone(failure)) unread = true; return "";}
  };
  const [running, figure] = await Promise.all([active ? readProgress(id) : "", drawn ? picture(`/v1/jobs/${drawn.id}/files/figure.svg`) : ""]);
  // From one end to the other: the first images are often of one group.
  const chosen = figure ? fields.slice(0, 1) : [...new Set([0, Math.floor((fields.length - 1) / 2), fields.length - 1])].flatMap(index => fields[index] ?? []);
  const pictures = await Promise.all(chosen.map(async input => {
    // The stains and their colours are those with which the image opens.
    const field = reviewField(input, 0, stains), nuclearChannelId = field.channels.find(channel => channel.role === "nuclear")?.id ?? field.read?.how.nuclei
      // Left before its stains were settled: by the name, as they will be.
      ?? field.channels.find(channel => channel.stain && stainOf(channel.stain)?.role === "nuclear")?.id;
    const named = {...field, nuclearChannelId, previews: Object.fromEntries(field.channels.map(channel => [channel.id, channel.id]))};
    const layers = compositeLayers(named, overlayChannels(named, null)).slice(0, 2);
    // One or two images are shown large.
    const size = figure || chosen.length > 2 ? "small" : "reduced&low=0.2&high=99.8";
    const read = await Promise.all(layers.map(async ({channel, color}) => ({url: await picture(`/v1/region-fields/${field.id}/preview?channel_id=${encodeURIComponent(channel)}&gain=1&size=${size}`), color: layers.length > 1 ? color : "#fff"})));
    return read.filter(layer => layer.url);
  }));
  const placed = Object.values(saved.spec?.experiment?.fields ?? {}), count = (values: string[]) => new Set(values).size;
  // The groups and runs that hold images, as the researcher sees them in 「実験」.
  return {groups: count(placed.map(field => field.group_id)), runs: count(placed.map(field => field.run_id)), images: fields.length, running, figure, pictures: pictures.filter(layers => layers.length), unread};
}

/** 「今日」, 「12 月 24 日」, or with its year when that is another one. `created` is in seconds since 1970. */
export function dayText(created: number, now = new Date()): string {
  const day = new Date(created * 1000);
  if (day.toDateString() === now.toDateString()) return "今日";
  const text = `${day.getMonth() + 1} 月 ${day.getDate()} 日`;
  return day.getFullYear() === now.getFullYear() ? text : `${day.getFullYear()} 年 ${text}`;
}
export const factsText = ({groups, runs, images}: Pick<AnalysisFacts, "groups" | "runs" | "images">) => [...(groups ? [`${groups} 群`, `実験 ${runs} 回`] : []), `画像 ${images} 枚`].join("、");

/** The name of a new analysis: the folder its images came in, else the day. */
export function newTitle(files: readonly File[], now = new Date()): string {
  const folders = new Set(files.map(file => {const path = intakePath(file).split("/"); return path.length > 1 ? path[0].trim() : "";}));
  const [folder] = folders, pad = (value: number) => String(value).padStart(2, "0");
  if (folders.size === 1 && folder) return [...folder].slice(0, 100).join("");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} の解析`;
}
