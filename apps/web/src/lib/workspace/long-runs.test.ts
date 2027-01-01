import {beforeEach, describe, expect, it, vi} from "vitest";
import type {WorkspaceRun} from "./api-adapter";

/** The search for the nuclei of one large image, which began at 100. */
const run = {state: "running", steps: [{field_id: "a", target: "nuclei", state: "running", started: 100, revision_id: null, job_id: "j", recipe: null, error: null}]} as unknown as WorkspaceRun;
async function screens(mode: string) {
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", mode);
  return {...await import("./run-progress"), ...await import("../cloud-messages")};
}
beforeEach(() => {vi.resetModules(); vi.unstubAllEnvs();});

describe("a detection that takes many minutes", () => {
  it("counts in minutes, and the Web service says that this can be so and goes on without the page", async () => {
    const {progressLine, longRun, LONG_WAIT, GOES_ON} = await screens("cloud");
    const line = (now: number) => progressLine(run, () => "A01", () => "核", now);
    expect(line(159)).toBe("核を検出中 · 0/1 視野 · 59 秒");
    expect(line(412)).toBe("核を検出中 · 0/1 視野 · 5 分 12 秒");
    const both = {...run, steps: [...run.steps, {...run.steps[0], target: "nucleoli", state: "pending"}]} as WorkspaceRun;
    expect(progressLine(both, () => "A01", value => value === "nuclei" ? "核" : "核小体", 412)).toBe("核 0/1 · 核小体 0/1 · A01：核 · 5 分 12 秒");
    // The service knows which search has the long limit: a slow detector does not make an image large.
    const large = (values: object) => longRun({...run, steps: [{...run.steps[0], ...values}]} as WorkspaceRun);
    expect([large({}), large({long: true}), large({long: true, state: "succeeded"})]).toEqual([false, true, false]);
    expect(LONG_WAIT + GOES_ON).toBe("大きい画像では、数十分かかることがあります。画面を閉じても続きます。");
  });
  it("says what runs and what the others wait for apart, so that the strip can hold both", async () => {
    const {progressLine, apart} = await screens("cloud");
    const some = {state: "running", steps: [{...run.steps[0], long: true}, {...run.steps[0], field_id: "b", state: "queued", waiting: "large"}]} as unknown as WorkspaceRun;
    expect(apart(progressLine(some, () => "A01", () => "核", 412))).toEqual({doing: "核を検出中 · 0/2 視野 · 5 分 12 秒", why: "待機中：ほかの大きい画像の解析が終わると、自動で始まります。"});
    expect(apart("核を検出中 · 0/1 視野")).toEqual({doing: "核を検出中 · 0/1 視野", why: ""});
  });
  it("says the time alone in the other editions", async () => {
    const {progressLine, LONG_WAIT, GOES_ON} = await screens("");
    const line = progressLine(run, () => "A01", () => "核", 412);
    expect([line, LONG_WAIT + GOES_ON]).toEqual(["核を検出中 · 0/1 視野 · 5 分 12 秒", ""]);
  });
  it("names what helps when the time was not enough, which another try does not", async () => {
    const {cloudMessage} = await screens("cloud");
    expect(cloudMessage("job_time_limit")).toBe("解析が制限時間内に終わりませんでした。大きい画像は、必要な部分を切り出して使ってください。");
  });
});
