import {errorCodeMessage, post, request} from "../api";
import type {components} from "../generated";
import type {Live} from "./figure";

type Selection = components["schemas"]["WorkspaceSelection"];
type Job = Pick<components["schemas"]["JobView"], "state" | "error">;
/** A figure that is kept: the comparison was calculated by the statistics job from a set of results that never changes. */
export interface KeptFigure {job: string; revision: string; files: string[]}
export interface KeptImage {field: string; revision: string}
export interface Transport {read: <T>(path: string) => Promise<T>; send: <T>(path: string, body: unknown) => Promise<T>; wait: () => Promise<void>}
const TRANSPORT: Transport = {read: request, send: post, wait: () => new Promise(resolve => setTimeout(resolve, 400))};

export async function ended(job: string, {read, wait}: Pick<Transport, "read" | "wait"> = TRANSPORT): Promise<void> {
  for (;;) {
    const {state, error} = await read<Job>(`/v1/jobs/${job}`);
    if (state === "succeeded") return;
    if (state === "failed" || state === "cancelled") throw new Error(error ? errorCodeMessage(error) : "処理を中止した。");
    await wait();
  }
}

/** Keeps the figure of the screen. The answer it was drawn from holds the request that was calculated, with the design and
 * the test that were found; the job calculates the same from the same results and draws it for a paper.
 * ``experiment``: the hash of the design that the figure was shown with, so that it cannot be made of another one.
 * ``selection``: which result of every image counts, and which images are left out. */
export async function keepFigure(workspace: string, live: Live, experiment: string, images: readonly KeptImage[], selection: Selection | null, transport: Transport = TRANSPORT): Promise<KeptFigure> {
  const {read, send} = transport, {active_revision} = await read<{active_revision: string | null}>(`/v1/workspaces/${workspace}`);
  const set = await send<{job_id: string; revision_id: string}>(`/v1/workspaces/${workspace}/region-cohorts`, {expected_active_revision_id: active_revision, experiment_sha256: experiment,
    ...(selection ? {workspace_selection: selection} : {}), sources: images.map(({field, revision}) => ({field_id: field, revision_id: revision}))});
  await ended(set.job_id, transport);
  await send(`/v1/revisions/${set.revision_id}/review`, {accept_invalidated_fields: []});
  const {job_id: job} = await send<{job_id: string}>(`/v1/revisions/${set.revision_id}/common-statistics`, live.spec);
  await ended(job, transport);
  const {figure} = await read<{figure: {source_files: string[]}}>(`/v1/jobs/${job}/common-statistics`);
  return {job, revision: set.revision_id, files: figure.source_files};
}

/** The figure with its legend, the methods and every value, as one file. */
export async function packageOf({job, revision}: KeptFigure, transport: Transport = TRANSPORT): Promise<string> {
  const {job_id: values} = await transport.send<{job_id: string}>(`/v1/revisions/${revision}/export`, {});
  await ended(values, transport);
  const {job_id: whole} = await transport.send<{job_id: string}>(`/v1/jobs/${job}/publication-package`, {analysis_job_id: values, request_id: crypto.randomUUID()});
  await ended(whole, transport);
  return `/v1/jobs/${whole}/files/publication.zip`;
}
export const fileOf = ({job, files}: KeptFigure, ending: string): string | null => {const name = files.find(own => own.endsWith(ending));return name ? `/v1/jobs/${job}/files/${encodeURIComponent(name)}` : null;};
