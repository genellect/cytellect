/**
 * Which figure of each analysis this person has seen in this browser, so that the list can mark a new one. It is the newest finished figure
 * that the analysis had while it was open and in sight, and no time of this computer is compared with one of the service. Kept per person,
 * with nothing of the research in it, and gone with their sign-out (web-session.ts). The other editions keep nothing.
 */
import {openedFor, personal} from "./web-session";

export interface FigureJob {id: string; kind: string; state: string; created: number}
const DRAWN = ["statistics", "figure-render", "table-statistics"];
export const drawsFigure = ({kind}: Pick<FigureJob, "kind">) => DRAWN.includes(kind);
export const newestOf = <Job extends FigureJob>(jobs: readonly Job[]) => jobs.reduce<Job | undefined>((last, job) => last && last.created > job.created ? last : job, undefined);
export const newestFigure = <Job extends FigureJob>(jobs: readonly Job[]) => newestOf(jobs.filter(job => job.state === "succeeded" && drawsFigure(job)));

/** `id` is "" where there was none. */
type Seen = {id: string; created: number};
const KEY = "cytellect.seen", known = new Map<string, Seen>();
function seen(): Record<string, Seen> {
  try {return JSON.parse(window.localStorage.getItem(personal(KEY)) ?? "{}") as Record<string, Seen>;} catch {return {};}
}
/** The analysis that this tab shows, and somebody looks at. */
const inSight = () => document.visibilityState === "visible" ? new URLSearchParams(window.location.search).get("id") : null;

/** The open analysis comes into sight, or its figures change. */
export function lookAt(analysis = inSight() ?? "") {
  const figure = known.get(analysis);
  if (!figure || !openedFor() || analysis !== inSight()) return;
  try {window.localStorage.setItem(personal(KEY), JSON.stringify({...seen(), [analysis]: figure}));} catch {}
}
/** What an open analysis knows of its jobs: all of them, or one that has just ended. */
export function noteFigures(analysis: string, jobs: readonly FigureJob[]) {
  if (!openedFor()) return;
  const {id, created} = newestFigure(jobs) ?? {id: "", created: 0}, before = known.get(analysis);
  if (!before || created > before.created) known.set(analysis, {id, created});
  lookAt(analysis);
}
/** Whether this is a later figure than the one that was seen. Where nothing is remembered, nothing is new. */
export function isNew(analysis: string, figure: {id: string; created: number}): boolean {
  const last = seen()[analysis];
  return !!last && last.id !== figure.id && figure.created > last.created;
}
