import {describe, expect, it} from "vitest";
import {errorCodeMessage} from "../api";
import {liveOf} from "./live-fixture";
import {fileOf, keepFigure, packageOf, type Transport} from "./save-figure";

const LIVE = liveOf({DMSO: {Rep1: {a: [1]}, Rep2: {b: [2]}}, ActD: {Rep1: {c: [3]}, Rep2: {d: [4]}}});
/** The API as these steps see it: every job runs once more before it ends. */
function service(failing = "") {
  const sent: Array<[string, unknown]> = [], asked = new Map<string, number>();
  const transport = {
    async read(path: string) {
      const job = /^\/v1\/jobs\/([^/]+)$/.exec(path)?.[1];
      if (job) {const times = asked.get(job) ?? 0;asked.set(job, times + 1);return {state: times ? job === failing ? "failed" : "succeeded" : "running", error: job === failing ? "worker_error" : null};}
      if (path === "/v1/workspaces/w") return {active_revision: "before"};
      if (path === "/v1/jobs/statistics/common-statistics") return {figure: {source_files: ["figure.svg", "figure.pdf", "figure.png"]}};
      throw new Error(path);
    },
    async send(path: string, body: unknown) {
      sent.push([path, body]);
      if (path.endsWith("/region-cohorts")) return {job_id: "set", revision_id: "all"};
      return {job_id: path.endsWith("/common-statistics") ? "statistics" : path.endsWith("/export") ? "values" : "whole"};
    },
    async wait() {},
  } as unknown as Transport;
  return {transport, sent};
}
const IMAGES = [{field: "a", revision: "r1"}, {field: "b", revision: "r2"}], SELECTION = {version: 4, entries: []};

describe("keeping the figure of the screen", () => {
  it("joins the results as they are shown, and lets the job calculate the request the figure was drawn from", async () => {
    const {transport, sent} = service(), kept = await keepFigure("w", LIVE, "5".repeat(64), IMAGES, SELECTION, transport);
    expect(sent).toEqual([
      ["/v1/workspaces/w/region-cohorts", {expected_active_revision_id: "before", experiment_sha256: "5".repeat(64), workspace_selection: SELECTION, sources: [{field_id: "a", revision_id: "r1"}, {field_id: "b", revision_id: "r2"}]}],
      ["/v1/revisions/all/review", {accept_invalidated_fields: []}], ["/v1/revisions/all/common-statistics", LIVE.spec]]);
    expect(fileOf(kept, ".pdf")).toBe("/v1/jobs/statistics/files/figure.pdf");
    expect(fileOf(kept, ".tiff")).toBeNull();
    expect(await packageOf(kept, transport)).toBe("/v1/jobs/whole/files/publication.zip");
    expect(sent.at(-1)).toEqual(["/v1/jobs/statistics/publication-package", {analysis_job_id: "values", request_id: expect.any(String)}]);
  });
  it("says why a step failed, and starts none after it", async () => {
    const {transport, sent} = service("set");
    await expect(keepFigure("w", LIVE, "5".repeat(64), IMAGES, SELECTION, transport)).rejects.toThrow(errorCodeMessage("worker_error"));
    expect(sent).toHaveLength(1);
  });
});
