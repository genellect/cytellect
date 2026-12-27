/** The analyses of a laboratory as its first screen shows them: the newest first, each with its figure, groups and images. */
import {fetchBlob, request} from "./api";
import {intakePath} from "./workspace/dropped-files";

export interface Analysis {id: string; title: string; created: number}
interface Listed extends Analysis {deleted: boolean}
interface ListedField {id: string; image_info: {channels: {channel_id: string}[]}}
interface Saved {spec: {experiment?: {groups: {id: string}[]; fields?: Record<string, {group_id: string}>} | null} | null}
interface ListedJob {id: string; kind: string; state: string; created: number}

export async function listAnalyses(): Promise<Analysis[]> {
  const listed = await request<Listed[]>("/v1/workspaces");
  return listed.filter(value => !value.deleted).sort((a, b) => b.created - a.created).map(({id, title, created}) => ({id, title, created}));
}

/** What a card shows of an analysis beside its name. `picture`: the newest figure, or before there is one, its first image; null
 * where there is neither, and "unread" when it did not come, so that nobody is told there is none. */
export interface AnalysisFacts {groups: number; images: number; picture: {kind: "figure" | "image"; blob: Blob} | "unread" | null}
/** The service has no such picture. An ended session, too many requests and a service or a connection that is down pass. */
const gone = (failure: unknown) => {const status = (failure as {status?: number} | null)?.status ?? 0; return status >= 400 && status < 500 && ![401, 408, 409, 429].includes(status);};
export async function readFacts(id: string): Promise<AnalysisFacts> {
  const read = <T,>(what: string) => request<T>(`/v1/workspaces/${id}/${what}`);
  const [fields, jobs, saved] = await Promise.all([read<ListedField[]>("region-fields"), read<ListedJob[]>("jobs"), read<Saved>("analysis-spec")]);
  // The groups that hold images, as the researcher sees them in 「実験」.
  const groups = new Set(Object.values(saved.spec?.experiment?.fields ?? {}).map(field => field.group_id)).size;
  const facts = {groups, images: fields.length};
  const drawn = jobs.filter(job => job.state === "succeeded" && ["statistics", "figure-render", "table-statistics"].includes(job.kind)).sort((a, b) => b.created - a.created)[0];
  if (drawn) try {return {...facts, picture: {kind: "figure", blob: await fetchBlob(`/v1/jobs/${drawn.id}/files/figure.svg`)}};} catch (failure) {if (!gone(failure)) return {...facts, picture: "unread"};}
  const first = fields[0], channel = first?.image_info.channels[0]?.channel_id;
  if (channel) try {return {...facts, picture: {kind: "image", blob: await fetchBlob(`/v1/region-fields/${first.id}/preview?channel_id=${encodeURIComponent(channel)}&gain=1`)}};} catch (failure) {if (!gone(failure)) return {...facts, picture: "unread"};}
  return {...facts, picture: null};
}

/** 「今日」, 「12 月 24 日」, or with its year when that is another one. `created` is in seconds since 1970. */
export function dayText(created: number, now = new Date()): string {
  const day = new Date(created * 1000);
  if (day.toDateString() === now.toDateString()) return "今日";
  const text = `${day.getMonth() + 1} 月 ${day.getDate()} 日`;
  return day.getFullYear() === now.getFullYear() ? text : `${day.getFullYear()} 年 ${text}`;
}
export const factsText = ({groups, images}: Pick<AnalysisFacts, "groups" | "images">) => [...(groups ? [`${groups} 群`] : []), `画像 ${images} 枚`].join("、");

/** The name of a new analysis: the folder its images came in, else the day. */
export function newTitle(files: readonly File[], now = new Date()): string {
  const folders = new Set(files.map(file => {const path = intakePath(file).split("/"); return path.length > 1 ? path[0].trim() : "";}));
  const [folder] = folders, pad = (value: number) => String(value).padStart(2, "0");
  if (folders.size === 1 && folder) return [...folder].slice(0, 100).join("");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} の解析`;
}
