/** What the screen says of corrections that the Web service has accepted and not adopted yet. */
import {waitingInFull} from "../cloud-messages";
import {heldBack, type WaitingEdit} from "./api-adapter";

const TARGETS: Record<string, string> = {nuclei: "核", nucleoli: "核小体", nucleoplasm: "核質", cell: "細胞"};
const named = (edit: WaitingEdit) => TARGETS[edit.target ?? ""] ?? "領域";

/** The header line while nothing else is under way: why they wait, and of which fields they are. */
export function editsLine(edits: readonly WaitingEdit[], name: (field: string) => string): string {
  const waits = edits.filter(edit => edit.state !== "kept"), names = [...new Set(waits.map(edit => name(edit.field_id)))];
  if (!waits.length) return "";
  return `${waits.map(heldBack).find(Boolean) ?? "測定中"} · 直し：${names.slice(0, 2).join("、")}${names.length > 2 ? ` ほか ${names.length - 2} 視野` : ""}`;
}
/** At the field itself: that the correction is saved, what is shown until it is measured, and why that waits. The service adopts it by
 * itself, so the page can be closed. `derived`: what the field has that was made from the outlines on screen. `brief`: for two
 * images side by side, where the header says why it waits. */
export function editLine(edit: WaitingEdit, derived: readonly string[] = [], brief = false): string {
  const what = named(edit), others = derived.map(target => TARGETS[target] ?? target).join("と"), held = heldBack(edit);
  if (brief) return edit.state === "kept" ? `${what}の直しは測定済み、未採用です。${others ? `採用すると、${others}は外れます。` : ""}` : `${what}の直しを保存しました（点線）。表の値は直す前のものです。`;
  if (edit.state === "kept") return `${what}の直しは測定済みです。画像の輪郭と測定値は、直す前のものです（待つ間に${others ? `${others}を` : "ほかの領域を"}採用したため）。「採用」で、直した${what}に替わります。${others ? `${others}は採用から外れます。` : ""}`;
  return `${what}の直しを保存しました（点線）。測定${held ? "待ち" : "中"}のため、表の値は直す前のものです。${held ? waitingInFull(held) : ""}この画面を閉じても進みます。`;
}
