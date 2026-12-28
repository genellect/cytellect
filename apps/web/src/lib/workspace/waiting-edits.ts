/** What the screen says of corrections that the Web service has accepted and not adopted yet. */
import {heldBack, type WaitingEdit} from "./api-adapter";

const TARGETS: Record<string, string> = {nuclei: "核", nucleoli: "核小体", nucleoplasm: "核質", cell: "細胞"};
const named = (edit: WaitingEdit) => TARGETS[edit.target ?? ""] ?? "領域";

/** The header line while nothing else is under way: why they wait, and of which fields they are. */
export function editsLine(edits: readonly WaitingEdit[], name: (field: string) => string): string {
  const waits = edits.filter(edit => edit.state !== "kept"), names = [...new Set(waits.map(edit => name(edit.field_id)))];
  if (!waits.length) return "";
  return `${waits.map(heldBack).find(Boolean) ?? "測定中"} · 直し：${names.slice(0, 2).join("、")}${names.length > 2 ? ` ほか ${names.length - 2} 視野` : ""}`;
}
/** The line at the field itself. */
export const editLine = (edit: WaitingEdit): string => edit.state === "kept" ? `直した${named(edit)}：測定済み（待つ間に採用した領域を残しています）`
  : `${named(edit)}の直し · ${heldBack(edit) ?? "測定中"}`;
