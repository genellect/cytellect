import {describe, expect, it} from "vitest";
import type {WorkspaceRun} from "./api-adapter";
import {completedFields, fieldProgress, fieldStages, progressLine, progressText, readableSteps} from "./run-progress";

type Step = WorkspaceRun["steps"][number];
const step = (field_id: string, target: Step["target"], state: Step["state"], extra: Partial<Step> = {}): Step =>
  ({field_id, target, state, revision_id: null, job_id: null, recipe: null, error: null, ...extra});
const labels = (id: string) => ({a9: "BBBC007-a9", f9620: "BBBC007-f9620"})[id] ?? id;
const targets = (target: string) => ({nuclei: "核", nucleoli: "核小体", nucleoplasm: "核質"})[target] ?? target;

describe("per-field progress of a run (#284 W8)", () => {
  it("counts fields, not steps, and a queued step is waiting, not detecting", () => {
    const run = {state: "running" as const, steps: [step("a9", "nuclei", "succeeded"), step("a9", "nucleoli", "queued"), step("f9620", "nuclei", "queued"), step("f9620", "nucleoli", "pending")]};
    expect(fieldProgress(run)).toEqual({a9: "検出中", f9620: "待機"});
    expect(progressLine(run, labels, targets)).toBe("核 1/2 · 核小体 0/2 · 開始待ち");
    expect(progressLine({...run, steps: run.steps.map(value => ({...value, state: "queued" as const}))}, labels, targets)).toBe("核 0/2 · 核小体 0/2 · 検出を開始中");
  });
  it("says what a run of one stage does, in fields (the detection after registration)", () => {
    const nuclei = (...states: Array<Step["state"]>) => states.map((state, index) => step(`f${index}`, "nuclei", state, state === "running" ? {started: 100} : {}));
    expect(progressLine({state: "queued", steps: nuclei("queued", "queued")}, labels, targets)).toBe("核の検出を開始中 · 0/2 視野");
    expect(progressLine({state: "running", steps: nuclei("succeeded", "running", "queued")}, labels, targets, 104)).toBe("核を検出中 · 1/3 視野 · 4 秒");
    // After the confirmation the outlines found stay, and are measured again.
    expect(progressLine({state: "queued", steps: nuclei("queued", "queued")}, labels, targets, 104, true)).toBe("核を再測定中 · 0/2 視野");
    expect(progressLine({state: "failed", steps: nuclei("succeeded", "failed")}, labels, targets)).toBe("核 · 1/2 視野 · 失敗：1 視野");
  });
  it("shows candidates to review, saved fields, reused steps and failures with their dependants", () => {
    const run = {state: "failed" as const, steps: [step("a9", "nuclei", "reused"), step("a9", "nucleoli", "succeeded"),
      step("f9620", "nuclei", "failed", {error: "x"}), step("f9620", "nucleoli", "blocked")]};
    expect(fieldProgress(run)).toEqual({a9: "候補を確認", f9620: "失敗"});
    expect(progressLine(run, labels, targets)).toBe("核 1/2 · 核小体 1/2 · 失敗：1 視野");
    expect(completedFields(run)).toEqual(["a9"]);
    expect(fieldProgress({...run, state: "adopted", steps: run.steps.slice(0, 2)})).toEqual({a9: "保存済み"});
    // A step waiting for its background is done computing; adoption checks the background separately.
    expect(fieldProgress({state: "succeeded", steps: [step("a9", "nuclei", "succeeded", {background_pending: true})]})).toEqual({a9: "候補を確認"});
  });
});

describe("the step a worker executes and the stages done (#317 A3)", () => {
  // Issue 317: the first field's nucleoli wait behind nine other fields' nuclei. The header names what runs, not the
  // first queued step, and counts each stage, so it changes as the nuclei finish.
  const run = {state: "running" as const, steps: [
    step("a9", "nuclei", "succeeded"), step("a9", "nucleoli", "queued"), step("a9", "nucleoplasm", "pending"),
    step("f9620", "nuclei", "running", {started: 20}), step("f9620", "nucleoli", "pending"), step("f9620", "nucleoplasm", "pending"),
    step("b1", "nuclei", "running", {started: 10}), step("b1", "nucleoli", "pending"), step("b1", "nucleoplasm", "pending"),
  ]};
  it("counts every stage and names the step that started first", () => {
    expect(progressLine(run, labels, targets)).toBe("核 1/3 · 核小体 0/3 · 核質 0/3 · b1：核（ほか 1）");
    expect(progressLine({...run, steps: run.steps.filter(value => value.field_id !== "b1")}, labels, targets)).toBe("核 1/2 · 核小体 0/2 · 核質 0/2 · BBBC007-f9620：核");
  });
  it("says the same per field in the list and on the image", () => {
    expect(fieldStages(run, targets)).toEqual({a9: "待機 · 核 済", f9620: "核を検出中", b1: "核を検出中"});
    expect(fieldProgress(run)).toEqual({a9: "検出中", f9620: "検出中", b1: "検出中"});
    // A finished or failed field is said by its state alone.
    expect(fieldStages({steps: [step("a9", "nuclei", "succeeded"), step("b1", "nuclei", "failed")]}, targets)).toEqual({});
  });
  it("words a field's state for the list, the image and a pane", () => {
    expect(progressText("検出中", "核小体を検出中")).toBe("核小体を検出中");
    expect(progressText("待機")).toBe("検出待ち");
    expect(progressText("候補を確認", "x")).toBe("検出候補");
    expect(progressText("保存済み")).toBe("");
    expect(progressText("失敗", "x")).toBe("失敗");
  });
  it("reads finished steps with a revision, the fields on screen first", () => {
    const recipe = {id: "region-2d"} as unknown as Step["recipe"];
    const finished = {steps: [step("a9", "nuclei", "succeeded", {revision_id: "r1", recipe}), step("b1", "nuclei", "reused", {revision_id: "r2", recipe}),
      step("b1", "nucleoli", "running", {revision_id: "r3", recipe}), step("f9620", "nuclei", "succeeded")]};
    expect(readableSteps(finished, new Set(["b1"])).map(value => value.revision_id)).toEqual(["r2", "r1"]);
  });
});


describe("elapsed time of the running step (#317 A3)", () => {
  const run = {state: "running" as const, steps: [
    {field_id: "a", target: "nuclei" as const, state: "running" as const, started: 100, revision_id: null, job_id: "j", recipe: null, error: null},
    {field_id: "a", target: "nucleoli" as const, state: "pending" as const, revision_id: null, job_id: null, recipe: null, error: null},
  ]};
  it("shows the seconds a step has run from 3 seconds on, and nothing without a clock", () => {
    expect(progressLine(run, () => "A01", value => value === "nuclei" ? "核" : "核小体", 108.6)).toBe("核 0/1 · 核小体 0/1 · A01：核 · 8 秒");
    expect(progressLine(run, () => "A01", value => value === "nuclei" ? "核" : "核小体", 102)).toBe("核 0/1 · 核小体 0/1 · A01：核");
    expect(progressLine(run, () => "A01", value => value === "nuclei" ? "核" : "核小体")).toBe("核 0/1 · 核小体 0/1 · A01：核");
  });
});
