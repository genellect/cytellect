/**
 * A read of the workbench that never answers (genellect/cytellect#317, browser-e2e): the statistics screen still shows
 * the job it requested, and the action's refresh ends, so the screen accepts input again.
 */
import {afterEach, describe, expect, it, vi} from "vitest";
import {QueryClient, QueryObserver, environmentManager} from "@tanstack/react-query";
import {ApiError} from "./api";
import {boundedRead, jobPollInterval, workbenchReads} from "./workbench-reads";

const json = (body: unknown) => new Response(JSON.stringify(body), {status: 200, headers: {"Content-Type": "application/json"}});
const job = (id: string, state: string) => ({id, kind: "statistics", state, created: 1, revision_id: "r", workspace_id: "w"});

/** The API as the browser met it: the reads sent right after the comparison was accepted never answer, later ones do. */
function api() {
  let stalled = 0, jobs = [job("independent", "succeeded")];
  const fetch = vi.fn((url: string, init: RequestInit = {}) => {
    if (stalled > 0) {
      stalled -= 1;
      // No answer: only an abort ends the request, as in the browser.
      return new Promise<Response>((_, reject) => init.signal?.addEventListener("abort", () => reject(init.signal!.reason), {once: true}));
    }
    const path = new URL(url).pathname;
    if (path.endsWith("/jobs")) return Promise.resolve(json(jobs));
    if (path.endsWith("/region-fields") || path.endsWith("/revisions")) return Promise.resolve(json([]));
    return Promise.resolve(json({id: "w"}));
  });
  vi.stubGlobal("fetch", fetch);
  return {
    fetch,
    /** The comparison is accepted and the worker finishes it; the next `count` reads never answer. */
    accept(count: number) {jobs = [...jobs, job("paired", "succeeded")]; stalled = count;},
  };
}

/** Resolves with `promise`, or with "timeout" after `ms`. */
const within = <T,>(promise: Promise<T>, ms: number) => Promise.race([promise, new Promise<"timeout">(resolve => setTimeout(() => resolve("timeout"), ms))]);

afterEach(() => {vi.unstubAllGlobals(); environmentManager.setIsServer(() => typeof window === "undefined");});

describe("workbench reads", () => {
  it("recover from reads that never answer: the refresh ends and the job list shows the requested job", async () => {
    environmentManager.setIsServer(() => false); // Polling timers run only in a browser; this suite runs in Node.
    const server = api();
    // The workspace's own client options (WorkspaceApp).
    const client = new QueryClient({defaultOptions: {queries: {retry: false, gcTime: 0, refetchOnWindowFocus: false}}});
    const reads = workbenchReads("w", {limitMs: 100, pollMs: 20});
    const observers = [new QueryObserver(client, reads.workspace), new QueryObserver(client, reads.fields), new QueryObserver(client, reads.revisions)];
    const jobs = new QueryObserver(client, reads.jobs);
    const stop = [...observers, jobs].map(observer => observer.subscribe(() => {}));
    try {
      await vi.waitFor(() => expect(jobs.getCurrentResult().data?.map(item => item.id)).toEqual(["independent"]));
      server.accept(4);
      // GenericWorkbench's refresh after an action: the screen accepts input again only when it ends.
      const refresh = Promise.all(["workspace", "region-fields", "revisions", "jobs"].map(key => client.invalidateQueries({queryKey: [key, "w"]})));
      expect(await within(refresh, 2000)).not.toBe("timeout");
      await vi.waitFor(() => expect(jobs.getCurrentResult().data?.find(item => item.id === "paired")?.state).toBe("succeeded"), {timeout: 2000});
      // The unanswered reads were sent again, so none failed: a failed field list replaces the whole workspace screen.
      expect(observers.map(observer => observer.getCurrentResult().status)).toEqual(["success", "success", "success"]);
    } finally {
      stop.forEach(unsubscribe => unsubscribe());
      client.clear();
    }
  });

  it("fail a read that never answers as unanswered after the last attempt, and never resend a cancelled read", async () => {
    const server = api();
    server.accept(3);
    await expect(boundedRead("/v1/workspaces/w/jobs", undefined, {limitMs: 20, attempts: 3})).rejects.toEqual(new ApiError("api_unreachable", 0));
    expect(server.fetch).toHaveBeenCalledTimes(3);
    server.fetch.mockClear();
    server.accept(1);
    const cancel = new AbortController();
    const cancelled = boundedRead("/v1/workspaces/w/jobs", cancel.signal, {limitMs: 1000, attempts: 3});
    cancel.abort();
    await expect(cancelled).rejects.toMatchObject({name: "AbortError"});
    expect(server.fetch).toHaveBeenCalledTimes(1);
  });

  it("poll the job list while a job waits or runs, and after a read that went unanswered", () => {
    expect(jobPollInterval({status: "success", data: [{state: "succeeded"}, {state: "running"}]})).toBe(1500);
    expect(jobPollInterval({status: "success", data: [{state: "queued"}]})).toBe(1500);
    expect(jobPollInterval({status: "success", data: [{state: "succeeded"}, {state: "failed"}]})).toBe(false);
    // An unanswered read keeps the list it had, which may not hold the job just requested.
    expect(jobPollInterval({status: "error", error: new ApiError("api_unreachable", 0), data: [{state: "succeeded"}]})).toBe(1500);
    // A read the API refused is not repeated on a timer.
    expect(jobPollInterval({status: "error", error: new ApiError("unauthorized", 401), data: [{state: "succeeded"}]})).toBe(false);
    expect(jobPollInterval({status: "pending"})).toBe(false);
  });
});
