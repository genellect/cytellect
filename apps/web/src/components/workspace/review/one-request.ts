import type {useWorkspaceRuntime} from "@/lib/workspace/use-workspace-runtime";
import type {ReviewTarget} from "@/lib/workspace/review-preview";
import {isStep} from "@/lib/workspace/corrections";
import {isPartial} from "@/lib/workspace/result-regions";
import type {ReviewImageCanvasProps} from "./ReviewImageCanvas";

type Runtime = Pick<ReturnType<typeof useWorkspaceRuntime>, "data" | "busy" | "correcting" | "changing" | "drawings" | "waitingEdit" | "canUndo" | "canRedo" | "stepsLeft" | "saveDrawing" | "dropDrawing" | "updating" | "reload" | "shownCandidate" | "currentResult">;
/** Whether the outlines of a field are corrected on its image: those in use are shown, and no candidate or earlier version. */
export const correctable = (r: Pick<Runtime, "shownCandidate" | "currentResult">, field: string, target: ReviewTarget, historical?: {target: ReviewTarget; result: {field: string}} | null) =>
  target !== "nucleoplasm" && !!r.currentResult(field, target) && !r.shownCandidate(field, target) && !(historical?.target === target && historical.result.field === field);
/** How the image of a field takes corrections. Where each is one request (K13-3), the next one is drawn while one is saved; else nothing is
 * corrected until the job has ended. */
export function corrections(r: Runtime, field: string, target: ReviewTarget, editable: boolean): Pick<ReviewImageCanvasProps, "place" | "editDisabled" | "canUndo" | "canRedo" | "onSave" | "drawings" | "onDrop" | "onReload" | "changing"> {
  const waits = !!r.waitingEdit(field, target), free = !r.busy && !waits && !r.updating(field);
  const own = {canUndo: free && r.canUndo(field, target), canRedo: free && r.canRedo(field, target)};
  if (!r.data?.corrections) return {...own, editDisabled: r.busy || !editable || waits};
  // Until its outlines are read there is nothing to correct.
  editable &&= !isPartial(r.currentResult(field, target));
  // Undo and redo are taken as often as they are pressed; not over a correction that may still be refused.
  const waiting = r.drawings.filter(one => one.field === field && one.state !== "refused"), left = r.stepsLeft(field, target), steps = !waits && (free || waiting.length > 0 && waiting.every(one => one.target === target && isStep(one.operation)));
  return {canUndo: steps && left.undo > 0, canRedo: steps && left.redo > 0, editDisabled: r.busy && !r.correcting || !editable || waits, place: `${field}:${target}`, onSave: editable ? drawing => r.saveDrawing(field, target, drawing) : undefined,
    drawings: r.drawings.filter(one => one.field === field && one.target === target), onDrop: r.dropDrawing, onReload: () => void r.reload().catch(() => undefined),
    changing: r.correcting === field && r.changing?.target === target ? r.changing : null};
}
