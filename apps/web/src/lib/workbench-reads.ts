/**
 * The workbench's reads of a workspace: the workspace, its fields, analysis versions and jobs (GenericWorkbench).
 *
 * A read that never answers must not hold the screen (genellect/cytellect#317, browser-e2e). An action waits for its
 * refresh of these reads before the screen accepts input again, and the job poll waits for the read in flight, so
 * one unanswered read left the statistics screen at 「処理状態を確認中…」 with its form blocked, and never showed the
 * figure of a comparison that had finished. These reads answer in milliseconds, so one that has not answered in
 * READ_LIMIT_MS is sent again, READ_ATTEMPTS times in all, before it fails as an unanswered request
 * (`api_unreachable`); a read the screen cancels is not sent again. The job list is also read again after a read
 * that went unanswered, as while a job is queued or running: the list it keeps may not hold the job just requested.
 * A read the API refused (a deleted workspace, an ended sign-in) is not read again on a timer.
 */
import {ApiError, UNREACHABLE_CODE, request} from "./api";
import type {Job, Workspace} from "./types";
import type {RegionField, RegionRevision} from "./region-types";

export const READ_LIMIT_MS = 10000;
export const READ_ATTEMPTS = 3;
export const JOB_POLL_MS = 1500;

type ReadContext = {signal?: AbortSignal};
type ReadLimits = {limitMs?: number; attempts?: number};

/** GET `path`, sent again while it does not answer within `limitMs` (at most `attempts` times in all). */
export async function boundedRead<T>(path: string, signal?: AbortSignal, {limitMs = READ_LIMIT_MS, attempts = READ_ATTEMPTS}: ReadLimits = {}): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    // One controller ends the request on either signal (AbortSignal.any is missing from older browsers).
    const controller = new AbortController();
    let unanswered = false;
    const timer = setTimeout(() => {unanswered = true; controller.abort(new DOMException("The read did not answer in time", "TimeoutError"));}, limitMs);
    const cancel = () => controller.abort(signal?.reason);
    if (signal?.aborted) cancel(); else signal?.addEventListener("abort", cancel, {once: true});
    try {
      return await request<T>(path, {signal: controller.signal});
    } catch (error) {
      if (!unanswered || signal?.aborted || attempt >= attempts) throw error;
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener("abort", cancel);
    }
  }
}

/** How often the job list is read again: while a job is queued or running, and after a read that went unanswered. */
export function jobPollInterval(state: {data?: ReadonlyArray<Pick<Job, "state">>; status: string; error?: unknown}, interval = JOB_POLL_MS): number | false {
  const unanswered = state.status === "error" && state.error instanceof ApiError && state.error.code === UNREACHABLE_CODE;
  return unanswered || state.data?.some(job => job.state === "queued" || job.state === "running") ? interval : false;
}

/** The query options of the workbench's four reads of workspace `id`. */
export function workbenchReads(id: string, {pollMs = JOB_POLL_MS, ...limits}: ReadLimits & {pollMs?: number} = {}) {
  const read = <T,>(path: string) => ({signal}: ReadContext) => boundedRead<T>(path, signal, limits);
  return {
    workspace: {queryKey: ["workspace", id], queryFn: read<Workspace>(`/v1/workspaces/${id}`)},
    fields: {queryKey: ["region-fields", id], queryFn: read<RegionField[]>(`/v1/workspaces/${id}/region-fields`)},
    revisions: {queryKey: ["revisions", id], queryFn: read<RegionRevision[]>(`/v1/workspaces/${id}/revisions`)},
    jobs: {queryKey: ["jobs", id], queryFn: read<Job[]>(`/v1/workspaces/${id}/jobs`),
      refetchInterval: (query: {state: {data?: Job[]; status: string; error?: unknown}}) => jobPollInterval(query.state, pollMs)},
  };
}
