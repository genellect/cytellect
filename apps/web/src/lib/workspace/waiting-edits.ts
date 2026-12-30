/** What the screen says of corrections that the Web service has accepted and not adopted yet. */
import {waitingInFull} from "../cloud-messages";
import {heldBack, type WaitingEdit} from "./api-adapter";

const TARGETS: Record<string, string> = {nuclei: "核", nucleoli: "核小体", nucleoplasm: "核質", cell: "細胞"};
export const editName = (edit: WaitingEdit) => TARGETS[edit.target ?? ""] ?? "領域";

/** While nothing else is under way: why they wait, and of which fields they are; then the fields of those that were measured and are not
 * adopted. `whole`: with what helps and until when, for the line above the work; the header has room for the start alone. */
export function editsLine(edits: readonly WaitingEdit[], name: (field: string) => string, whole = false): string {
  const waits = edits.filter(edit => edit.state !== "kept"), kept = edits.filter(edit => edit.state === "kept"), held = waits.map(heldBack).find(Boolean);
  const of = (what: string, some: readonly WaitingEdit[]) => {const names = [...new Set(some.map(edit => name(edit.field_id)))];
    return `${what}：${names.slice(0, 2).join("、")}${names.length > 2 ? ` ほか ${names.length - 2} 視野` : ""}`;};
  const waiting = !waits.length ? "" : `${held && whole ? waitingInFull(held) : `${held ?? "測定中"} · `}${of("直し", waits)}`;
  return [waiting, kept.length ? of("未採用の直し", kept) : ""].filter(Boolean).join(" · ");
}
/** At the field itself: that the correction is saved, what is shown until it is measured, and why that waits. The service adopts it by
 * itself, so the page can be closed. `derived`: what the field has that was made from the corrected outlines. `brief`: for two
 * images side by side, where the line above the work says why it waits. `here`: the image shows the region that was corrected;
 * at another region of the field nothing is drawn, and a correction that was kept is adopted where it can be seen. */
export function editLine(edit: WaitingEdit, {derived = [], brief = false, here = true}: {derived?: readonly string[]; brief?: boolean; here?: boolean} = {}): string {
  const what = editName(edit), others = derived.map(target => TARGETS[target] ?? target).join("と"), held = heldBack(edit);
  const since = `（待つ間に${others ? `${others}を` : "ほかの領域を"}採用したため）`;
  if (edit.state === "kept") {
    if (!here) return `${what}の直しは測定済み、未採用です${brief ? "" : since}。`;
    return brief ? `${what}の直しは測定済み、未採用です。${others ? `採用すると、${others}は外れます。` : ""}`
      : `${what}の直しは測定済みです。画像の輪郭と測定値は、直す前のものです${since}。「採用」で、直した${what}に替わります。${others ? `${others}は採用から外れます。` : ""}`;
  }
  const saved = `${what}の直しを保存しました${here ? "（点線）" : ""}。`, before = "表の値は直す前のものです。";
  return brief ? `${saved}${before}` : `${saved}${held ? `${before}${waitingInFull(held, "correction")}` : `測定中のため、${before}`}この画面を閉じても進みます。`;
}
