/** Per-field progress of an analysis run (#284 W8, #317 A3). A run's steps are field × target; the researcher reads
 * fields, so each field has one state, shown the same way in the header, the field list and beside the image. The
 * header counts the finished steps of each stage and names the step a worker is executing. Every value comes from
 * the run's own steps; nothing is estimated. */
import {waitingInFull,WAITING_MESSAGES} from "../cloud-messages";
import type {WorkspaceRun} from "./api-adapter";

/** 準備中: requested, the run not yet accepted by the API. 待機: accepted, no step of the field running or done.
 * 検出中: a step of the field is running, or some are done and the others wait. 候補を確認: every step done, the
 * candidates wait for the researcher. 採用中: being adopted. 保存済み: adopted. 失敗: a step failed or could not start
 * because one it depends on failed. */
export type FieldProgress = "準備中" | "待機" | "検出中" | "候補を確認" | "採用中" | "保存済み" | "失敗";

type Step = WorkspaceRun["steps"][number];
const DONE = new Set<Step["state"]>(["succeeded", "reused"]);
const WAITING = new Set<Step["state"]>(["pending", "queued"]);
/** The order of the stages in a run (parents first). */
const STAGES: Step["target"][] = ["nuclei", "nucleoli", "nucleoplasm", "cell"];

function byField(steps: readonly Step[]) {
  const fields = new Map<string, Step[]>();
  for (const step of steps) fields.set(step.field_id, [...(fields.get(step.field_id) ?? []), step]);
  return fields;
}

/** Why the Web service holds back one of these steps (`waiting`, which its API alone puts beside a step that waits), or
 * undefined where none is held or the reason has no text: such a step reads as any other that waits. */
function heldBack(steps: readonly Step[]): string | undefined {
  for (const step of steps) {
    const text = WAITING.has(step.state) && "waiting" in step ? WAITING_MESSAGES[String(step.waiting)] : undefined;
    if (text) return text;
  }
  return undefined;
}
/** The parts of the header line with that reason: it opens the line while nothing runs, and closes it beside a step that does. */
const withReason = (parts: string[], held: string | undefined, running: boolean) => !held ? parts : running ? [...parts, held] : [held, ...parts];

/** How long a step has run, as a part of the line: nothing before 3 seconds, and minutes from the first one on. */
const spent = (seconds: number): string[] => seconds < 3 ? [] : [seconds < 60 ? `${seconds} 秒` : `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`];
/** A line in two: what is done, and why the service holds the rest back, in full ("" where it does not). */
export function apart(line: string): {doing: string; why: string} {
  const parts = line.split(" · "), why = parts.find(part => Object.values(WAITING_MESSAGES).includes(part));
  return {doing: parts.filter(part => part !== why).join(" · "), why: why ? waitingInFull(why) : ""};
}
/** Whether a worker searches the nuclei of a large image, which the service says. */
export const longRun = (run: Pick<WorkspaceRun, "steps">) => run.steps.some(step => step.state === "running" && !!step.long);

/** The state of each field in the run (fields outside the run are absent). */
export function fieldProgress(run: Pick<WorkspaceRun, "state" | "steps">): Record<string, FieldProgress> {
  const result: Record<string, FieldProgress> = {};
  for (const [field, steps] of byField(run.steps)) {
    if (steps.some(step => step.state === "failed" || step.state === "blocked")) result[field] = "失敗";
    else if (steps.every(step => DONE.has(step.state))) result[field] = run.state === "adopted" ? "保存済み" : "候補を確認";
    else if (steps.every(step => WAITING.has(step.state))) result[field] = "待機";
    else result[field] = "検出中";
  }
  return result;
}

/** What a field of an unfinished run is doing, in the words of the header (PG-03): the stage a worker is executing
 * for it (「核小体を検出中」), or, while it waits, why the service holds it back, or the stages already done
 * (「待機 · 核 済」). Finished, failed and untouched fields have no entry: their state says it. */
export function fieldStages(run: Pick<WorkspaceRun, "steps">, targetLabel: (target: string) => string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const [field, steps] of byField(run.steps)) {
    if (steps.some(step => step.state === "failed" || step.state === "blocked") || steps.every(step => DONE.has(step.state))) continue;
    const running = steps.find(step => step.state === "running");
    if (running) {result[field] = `${targetLabel(running.target)}を検出中`; continue;}
    const held = heldBack(steps);
    if (held) {result[field] = held; continue;}
    const done = STAGES.filter(stage => steps.some(step => step.target === stage && DONE.has(step.state)));
    if (done.length) result[field] = `待機 · ${done.map(targetLabel).join("・")} 済`;
  }
  return result;
}

/** The header line (PG-01): finished steps of each stage, then the step a worker is executing and where
 * (「核 12/18 · 核小体 11/18 · 核質 11/18 · A01：核小体」). Several running steps name the one that started first and
 * count the others. No step running yet: 検出を開始中, and between two steps 開始待ち. A run of one stage says what it does
 * in words (「核を検出中 · 3/18 視野」): the field is named in the list. With `now` (epoch seconds), a step running for 3 seconds or more
 * shows how long it has run (「A01：核 · 8 秒」), so the first field, which also starts the detector, never looks
 * stalled; the time is measured, not an estimate. While the Web service holds steps back, the line says why. */
export function progressLine(run: Pick<WorkspaceRun, "state" | "steps">, label: (field: string) => string, targetLabel: (target: string) => string, now?: number): string {
  const stages = STAGES.filter(stage => run.steps.some(step => step.target === stage));
  if (stages.length === 1) return singleStage(run, targetLabel(stages[0]), now);
  const parts = stages.map(stage => {
    const steps = run.steps.filter(step => step.target === stage);
    return `${targetLabel(stage)} ${steps.filter(step => DONE.has(step.state)).length}/${steps.length}`;
  });
  const pending = run.steps.some(step => WAITING.has(step.state)) && (run.state === "queued" || run.state === "running");
  const held = pending ? heldBack(run.steps) : undefined;
  const running = run.steps.filter(step => step.state === "running").sort((a, b) => (a.started ?? Infinity) - (b.started ?? Infinity));
  if (running.length) {
    const elapsed = now !== undefined && running[0].started !== undefined ? Math.floor(now - running[0].started) : 0;
    parts.push(`${label(running[0].field_id)}：${targetLabel(running[0].target)}${running.length > 1 ? `（ほか ${running.length - 1}）` : ""}`, ...spent(elapsed));
  }
  else if (pending && !held) parts.push(run.steps.some(step => DONE.has(step.state)) ? "開始待ち" : "検出を開始中");
  const failed = Object.values(fieldProgress(run)).filter(state => state === "失敗").length;
  if (failed) parts.push(`失敗：${failed} 視野`);
  return withReason(parts, held, running.length > 0).join(" · ");
}

function singleStage(run: Pick<WorkspaceRun, "state" | "steps">, target: string, now?: number): string {
  const count = (state: (step: Step) => boolean) => run.steps.filter(state).length;
  const done = count(step => DONE.has(step.state)), failed = count(step => step.state === "failed" || step.state === "blocked");
  const active = (run.state === "queued" || run.state === "running") && done + failed < run.steps.length;
  const running = count(step => step.state === "running") > 0, held = active ? heldBack(run.steps) : undefined;
  const started = run.steps.flatMap(step => step.state === "running" && step.started !== undefined ? [step.started] : []);
  const elapsed = now !== undefined && started.length ? Math.floor(now - Math.min(...started)) : 0;
  return withReason([!active || held && !running ? target : done || running ? `${target}を検出中` : `${target}の検出を開始中`, `${done}/${run.steps.length} 視野`,
    ...spent(elapsed), ...(failed ? [`失敗：${failed} 視野`] : [])], held, running).join(" · ");
}

/** The header line while an action chosen during the detection of the nuclei waits for it (#347): that it follows and how
 * many fields are done, after the reason when the Web service holds the detection back. */
export function followingLine(line: string, action: "実行" | "続行"): string {
  return `${line.match(/待機中：[^·]+ · /)?.[0] ?? ""}核の検出が終わりしだい${action}します${line.match(/ · \d+\/\d+ 視野/)?.[0] ?? ""}`;
}

/** The fields whose steps all succeeded or were reused (they can be adopted although another field failed). */
export function completedFields(run: Pick<WorkspaceRun, "steps">): string[] {
  const states = fieldProgress({state: "failed", steps: run.steps});
  return Object.keys(states).filter(field => states[field] === "候補を確認");
}

/** A field's run state as the list, the image and a pane show it (#284 W8, #317 A3): candidates keep the screen's term
 * 「検出候補」, a saved field shows its saved count instead (nothing here), and a field the run is working on says
 * which stage, as the header does. */
export function progressText(progress: FieldProgress | undefined, stage?: string): string {
  if (!progress || progress === "保存済み") return "";
  if (progress === "候補を確認") return "検出候補";
  return (progress === "検出中" || progress === "待機") && stage ? stage : progress === "待機" ? "検出待ち" : progress;
}

/** The finished steps whose results can be read (a revision and its recipe), in the order they should be read: the
 * fields on screen first, then the run's order (#317 A2). */
export function readableSteps(run: Pick<WorkspaceRun, "steps">, shown: ReadonlySet<string>): Step[] {
  const ready = run.steps.filter(step => DONE.has(step.state) && !!step.revision_id && !!step.recipe);
  return [...ready.filter(step => shown.has(step.field_id)), ...ready.filter(step => !shown.has(step.field_id))];
}
