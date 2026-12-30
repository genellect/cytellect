/** The analyses of a laboratory as its first screen shows them: the last used first, each with its figure, groups and images. */
import {fetchBlob, request} from "./api";
import {drawsFigure, newestFigure, newestOf} from "./seen-figures";
import type {WorkspaceRun} from "./workspace/api-adapter";
import {intakePath} from "./workspace/dropped-files";
import {progressLine} from "./workspace/run-progress";

/** `used`: when it was last worked in, in seconds since 1970. */
export interface Analysis {id: string; title: string; used: number}
interface Listed {id: string; title: string; created: number; updated?: number | null; deleted: boolean}
interface Label {id: string; label: string}
interface Saved {spec: {
  /** The design of 「実験」. Its version 2.0.0 has units, which can be animals, in place of runs, and leaves open what is not known. */
  experiment?: {groups: Label[]; unit?: "run" | "animal"; fields?: Record<string, {group_id: string | null; run_id?: string; unit_id?: string | null}>} | null;
  /** The groups that were named in 「統計」, of any number. */
  statistics?: {conditions?: string[]; field_metadata?: Record<string, {condition?: string | null; experimental_unit?: string | null}>} | null;
} | null}
interface ListedJob {id: string; kind: string; state: string; created: number}

export async function listAnalyses(): Promise<Analysis[]> {
  const listed = await request<Listed[]>("/v1/workspaces");
  return listed.filter(value => !value.deleted).map(({id, title, created, updated}) => ({id, title, used: updated ?? created})).sort((a, b) => b.used - a.used);
}

const plain = (text: string) => text.normalize("NFKC").toLowerCase();
/** The analyses whose name holds what was typed, in capitals or not, in full or half width. */
export const searched = (analyses: Analysis[], text: string) => analyses.filter(({title}) => plain(title).includes(plain(text.trim())));

const midnight = (day: Date, back = 0) => new Date(day.getFullYear(), day.getMonth(), day.getDate() - back).getTime();
/** Under which heading an analysis stands (「今日」, 「今週」 from Sunday on, 「12 月」, 「2025 年 11 月」), and its time there. */
export function placeInTime(used: number, now = new Date()): {heading: string; when: string} {
  const day = new Date(used * 1000), month = `${day.getMonth() + 1} 月`;
  if (day.getTime() >= midnight(now)) return {heading: "今日", when: `${day.getHours()}:${String(day.getMinutes()).padStart(2, "0")}`};
  if (day.getTime() >= midnight(now, now.getDay())) return {heading: "今週", when: `${"日月火水木金土"[day.getDay()]}曜日`};
  return {heading: day.getFullYear() === now.getFullYear() ? month : `${day.getFullYear()} 年 ${month}`, when: `${month} ${day.getDate()} 日`};
}
/** The analyses under their headings, in their order. */
export function byTime(analyses: Analysis[], now = new Date()): {heading: string; analyses: (Analysis & {when: string})[]}[] {
  const sections: ReturnType<typeof byTime> = [];
  for (const analysis of analyses) {
    const {heading, when} = placeInTime(analysis.used, now);
    if (sections.at(-1)?.heading !== heading) sections.push({heading, analyses: []});
    sections.at(-1)!.analyses.push({...analysis, when});
  }
  return sections;
}

/** What is under way, in the words of the analysis screen, and how many of its images are done. */
export interface Progress {step: string; done?: number; of?: number}
/** What a card shows of an analysis beside its name. `groups`: the names of those that hold images. `runs`: how
 * many runs, or `animals`. `figure`: the newest one.
 * `state`: why there is none, or that a later detection failed, while nothing runs. `unread`: something did not come, so that it is asked for again. */
export interface AnalysisFacts {groups: string[]; runs: number; animals: boolean; images: number; running: Progress | null; state: string; figure: {url: string; id: string; created: number} | null; unread: boolean}
/** The service has no such figure. An ended session, too many requests and a service or a connection that is down pass. */
export const gone = (failure: unknown) => {const status = (failure as {status?: number} | null)?.status ?? 0; return status >= 400 && status < 500 && ![401, 408, 409, 429].includes(status);};
const TARGETS: Record<string, string> = {nuclei: "核", nucleoli: "核小体", nucleoplasm: "核質", cell: "細胞ROI"};
const active = (job: ListedJob) => job.state === "queued" || job.state === "running";
const DONE = ["succeeded", "reused"];

const named = (target: string) => TARGETS[target] ?? target;

/** How far the detection is; else, where it has not left what a figure is made from, how it ended. */
async function detection(id: string, jobs: ListedJob[]): Promise<{running: Progress | null; state: string}> {
  const run = await request<WorkspaceRun | null>(`/v1/workspaces/${id}/runs/current`), ended = (state: string) => ({running: null, state});
  if (!run && !jobs.length) return ended("核の検出：未実行");
  // No run belongs to the settings as they are now, or it was made in another way.
  if (!run) return ended(jobs.some(job => job.state === "succeeded") ? "" : jobs.some(job => job.state === "failed") ? "検出：失敗" : "検出：中止");
  const open = run.steps.filter(step => !DONE.includes(step.state));
  if (run.state === "queued" || run.state === "running") {
    // The stage that a worker is on, else the first that is not through.
    const at = open.find(step => step.state === "running") ?? open[0], steps = run.steps.filter(step => step.target === at?.target);
    return at ? {running: {step: progressLine({state: run.state, steps}, () => "", named).split(" · ")[0], done: steps.length - open.filter(step => step.target === at.target).length, of: steps.length}, state: ""} : ended("");
  }
  const failed = open.filter(step => step.state === "failed"), [first] = failed;
  if (run.state === "failed" && first) {
    const of = run.steps.filter(step => step.target === first.target).length, count = failed.filter(step => step.target === first.target).length;
    return ended(`${named(first.target)}の検出：失敗${count < of ? ` ${count} / ${of} 視野` : ""}`);
  }
  if (run.state === "cancelled" && open.length) return ended(`${named(open[0].target)}の検出：中止`);
  return ended(run.state === "succeeded" && run.steps.length ? `${named(run.steps[0].target)}：未採用` : "");
}
/** Files are still to come, from this browser or another: whether anybody sends them now, the service does not know. */
const receiving = async (id: string) => (await request<{state: string}[]>(`/v1/workspaces/${id}/imports`)).some(({state}) => state === "receiving");
/** What is under way, or `state`: why there is no figure. Where one is `drawn`, it says only that a later detection failed. */
async function standing(id: string, jobs: ListedJob[], images: number, drawn: ListedJob | undefined): Promise<{running: Progress | null; state: string}> {
  const detections = jobs.filter(job => job.kind === "analysis"), drawing = newestOf(jobs.filter(drawsFigure));
  const later = !!drawn && detections.some(job => job.state === "failed" && job.created > drawn.created);
  const found = detections.some(active) || images && !drawn || later ? await detection(id, detections) : null;
  if (found?.running) return found;
  if (jobs.some(job => job.kind === "import" && active(job))) return {running: {step: "画像を読み取り中"}, state: ""};
  if (drawing && active(drawing)) return {running: {step: "図を作成中"}, state: ""};
  if (!images && await receiving(id)) return {running: {step: "画像の取り込み：途中"}, state: ""};
  const last = newestOf(detections);
  return {running: null, state: drawn ? later && found?.state.includes("失敗") ? found.state : "" : !images ? "画像：なし" : found?.state || (drawing?.state === "failed" && drawing.created >= (last?.created ?? 0) ? "図の作成：失敗" : "図：未作成")};
}
const readJobs = (id: string) => request<ListedJob[]>(`/v1/workspaces/${id}/jobs`);
/** `images`: how many there were. */
export async function readProgress(id: string, images: number): Promise<Progress | null> {
  const jobs = await readJobs(id);
  return (await standing(id, jobs, images, newestFigure(jobs))).running;
}

/** Asks for the images, the jobs and the saved settings, then for the figure, and for the run while one is under way or there is no figure. */
export async function readFacts(id: string): Promise<AnalysisFacts> {
  const [fields, jobs, saved] = await Promise.all([request<unknown[]>(`/v1/workspaces/${id}/region-fields`), readJobs(id), request<Saved>(`/v1/workspaces/${id}/analysis-spec`)]);
  const drawing = newestFigure(jobs);
  let unread = false;
  // What does not come keeps nothing else back.
  const lost = (failure: unknown) => {unread ||= !gone(failure);};
  const draw = async ({id: job, created}: ListedJob) => {
    try {return {url: URL.createObjectURL(await fetchBlob(`/v1/jobs/${job}/files/figure.svg`)), id: job, created};} catch (failure) {lost(failure); return null;}
  };
  const [{running, state}, figure] = await Promise.all([standing(id, jobs, fields.length, drawing).catch(failure => {lost(failure); return {running: null, state: ""};}), drawing ? draw(drawing) : null]);
  return {...arrangement(saved.spec), images: fields.length, running, state: drawing && !figure && !unread && !running ? "図：なし" : state, figure, unread};
}
/** The names of the groups that hold images, in their order, and the number of runs. */
function arrangement(spec: Saved["spec"]): Pick<AnalysisFacts, "groups" | "runs" | "animals"> {
  const design = spec?.experiment, placed = Object.values(design?.fields ?? {});
  if (design && placed.length) {
    const held = new Set(placed.map(field => field.group_id)), units = new Set(placed.flatMap(field => field.run_id ?? field.unit_id ?? []));
    return {groups: design.groups.filter(group => held.has(group.id)).map(group => group.label), runs: units.size, animals: design.unit === "animal"};
  }
  const units = new Map<string, Set<string>>();
  for (const {condition, experimental_unit: unit} of Object.values(spec?.statistics?.field_metadata ?? {})) if (condition) units.set(condition, (units.get(condition) ?? new Set()).add(unit ?? ""));
  const order = spec?.statistics?.conditions ?? [], at = (name: string) => order.includes(name) ? order.indexOf(name) : order.length;
  // A run may have a name of its own in each group.
  return {groups: [...units.keys()].sort((a, b) => at(a) - at(b)), runs: Math.max(0, ...[...units.values()].map(own => own.size)), animals: false};
}
export const factsText = ({groups, runs, animals, images}: Pick<AnalysisFacts, "groups" | "runs" | "animals" | "images">) =>
  !images ? "" : [...(groups.length ? [`${groups.length} 群`] : []), ...(runs > 1 ? [animals ? `${runs} 匹` : `実験 ${runs} 回`] : []), `画像 ${images} 枚`].join("・");

/** The plot is 340 × 200, its letters are 11.5 px. About how wide one is: a Japanese one, a narrow, a broad and a usual one. */
const LETTER = 11.5, SPAN = 300, SLANTED = 82;
const letters = (text: string) => [...text].map(letter => LETTER * (letter.codePointAt(0)! > 0x2e7f ? 1 : /[ iIjlftr.,:;'|!()[\]]/.test(letter) ? .35 : /[mwMW%@]/.test(letter) ? .92 : .61));
const wide = (text: string) => letters(text).reduce((sum, width) => sum + width, 0);
function shortened(text: string, room: number) {
  if (wide(text) <= room) return text;
  let used = LETTER;
  return `${[...text].slice(0, letters(text).findIndex(width => (used += width) > room)).join("").trimEnd()}…`;
}
/** A name in one line, or its words in two, none wider than `room`; null where that is not enough. */
function lines(name: string, room: number): string[] | null {
  if (wide(name) <= room) return [name];
  const words = name.split(" ");
  for (let first = words.length - 1; first > 0; first--) {
    const two = [words.slice(0, first).join(" "), words.slice(first).join(" ")];
    if (two.every(line => wide(line) <= room)) return two;
  }
  return null;
}
/** The names under an empty axis, none over another: side by side, else slanted, and of very many only some. `base`: where the axis stands;
 * `at`: the middle of a group. */
export function axisNames(groups: readonly string[]): {slanted: boolean; base: number; names: {text: string[]; at: number}[]} {
  const each = SPAN / groups.length, level = groups.map(name => lines(name, each - 4)), slanted = level.includes(null);
  const every = slanted ? Math.ceil(LETTER * 1.5 / each) : 1;
  return {slanted, base: slanted ? 130 : level.some(name => name!.length > 1) ? 156 : 170,
    names: groups.flatMap((name, index) => index % every ? [] : [{text: level[index] && !slanted ? level[index] : [shortened(name, SLANTED)], at: 36 + each * (index + .5)}])};
}

/** The name of a new analysis: the folder its images came in, else the day. */
export function newTitle(files: readonly File[], now = new Date()): string {
  const folders = new Set(files.map(file => {const path = intakePath(file).split("/"); return path.length > 1 ? path[0].trim() : "";}));
  const [folder] = folders, pad = (value: number) => String(value).padStart(2, "0");
  if (folders.size === 1 && folder) return [...folder].slice(0, 100).join("");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} の解析`;
}
