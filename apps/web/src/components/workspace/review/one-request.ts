import type {useWorkspaceRuntime} from "@/lib/workspace/use-workspace-runtime";
import type {ReviewTarget} from "@/lib/workspace/review-preview";
import type {ReviewImageCanvasProps} from "./ReviewImageCanvas";

type Runtime = Pick<ReturnType<typeof useWorkspaceRuntime>, "data" | "busy" | "correcting" | "changing" | "drawings" | "waitingEdit" | "canUndo" | "canRedo" | "saveDrawing" | "dropDrawing" | "updating" | "reload">;
/** How the image of a field takes corrections. Where each is one request (K13-3), the next one is drawn while one is saved; else nothing is
 * corrected until the job has ended. */
export function corrections(r: Runtime, field: string, target: ReviewTarget, editable: boolean): Pick<ReviewImageCanvasProps, "place" | "editDisabled" | "canUndo" | "canRedo" | "onSave" | "drawings" | "onDrop" | "onReload" | "changing"> {
  const waits = !!r.waitingEdit(field, target), free = !r.busy && !waits && !r.updating(field);
  const own = {canUndo: free && r.canUndo(field, target), canRedo: free && r.canRedo(field, target)};
  if (!r.data?.corrections) return {...own, editDisabled: r.busy || !editable || waits};
  return {...own, editDisabled: r.busy && !r.correcting || !editable || waits, place: `${field}:${target}`, onSave: editable ? drawing => r.saveDrawing(field, target, drawing) : undefined,
    drawings: r.drawings.filter(one => one.field === field && one.target === target), onDrop: r.dropDrawing, onReload: () => void r.reload().catch(() => undefined),
    changing: r.correcting === field && r.changing?.target === target ? r.changing : null};
}
