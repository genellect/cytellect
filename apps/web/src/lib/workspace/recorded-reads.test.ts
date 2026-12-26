/** The public demo answers a request by its path, as it was recorded: it keeps the reads its recording holds. */
import {describe, expect, it, vi} from "vitest";
vi.mock("../api", async original => ({...await original<typeof import("../api")>(), API_CONFIGURED: false}));
vi.mock("../showcase", async original => ({...await original<typeof import("../showcase")>(), showcaseActive: () => true}));
import {createApiAdapter, readJob, resultPath, type Transport} from "./api-adapter";

describe("the reads of the recorded demo", () => {
  const answers: Record<string, unknown> = {
    "/v1/workspaces/w": {id: "w"}, "/v1/workspaces/w/region-fields": [], "/v1/workspaces/w/revisions": [], "/v1/workspaces/w/selection": {version: 0, entries: []},
    "/v1/workspaces/w/jobs": [{id: "j", state: "succeeded"}], "/v1/workspaces/w/runs/run": {id: "run", state: "succeeded", steps: []},
    "/v1/workspaces/w/runs": [{id: "old", spec_version: 1, created: 1, steps: []}, {id: "new", spec_version: 1, created: 2, steps: []}, {id: "other", spec_version: 1, spec_current: false, created: 3, steps: []}],
  };
  const request = vi.fn(async (path: string) => {if (!(path in answers)) throw new Error(`not recorded: ${path}`);return answers[path];}) as unknown as Transport["request"];
  it("opens, follows a run and a job, and finds the newest run by the recorded paths", async () => {
    const adapter = createApiAdapter({request, wait: async () => {}});
    expect((await adapter.restore("w")).results).toBeUndefined();
    expect((await adapter.waitWorkspaceRun("w", "run")).state).toBe("succeeded");
    expect((await readJob({request}, "w", "j"))?.state).toBe("succeeded");
    expect((await adapter.currentRun("w", 1))?.id).toBe("new");
    expect(resultPath("j")).toBe("/v1/jobs/j/result");
  });
});
