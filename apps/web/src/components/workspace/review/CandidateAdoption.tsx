"use client";
import type {CandidateAdoption} from "@/lib/workspace/use-workspace-runtime";

export type AdoptionAction = "adopt" | "rerun" | "failed" | "background" | "confirm";
export interface AdoptionView {text: string; actions: Array<{kind: AdoptionAction; label: string}>}

/**
 * What the screen says about the candidates one action adopts (#326 D4). Adoption stays the researcher's action (U05,
 * L02): the button that goes on with the outlines on screen adopts them (genellect/cytellect#337), naming how many
 * fields it takes: 「この輪郭で N 視野を比べる」, or 「この輪郭を使う」 where nothing is compared; one the server would
 * refuse says why and offers the next step instead, never a button that can only fail.
 */
export function adoptionView(adoption: CandidateAdoption, compare = false): AdoptionView {
  const n = adoption.fields.length, blocking = adoption.blocking.length;
  if (adoption.state === "ready") return {text: "", actions: [{kind: "adopt", label: compare ? `この輪郭で ${n} 視野を比べる` : n > 1 ? `この輪郭を使う · ${n} 視野` : "この輪郭を使う"}]};
  if (adoption.state === "running") return {text: "実行が済むと、輪郭を使えます。", actions: []};
  if (adoption.state === "background") return {text: `背景の領域がない視野があるため、輪郭を使えません（${blocking} 視野）。`, actions: [{kind: "background", label: "背景の領域を選ぶ"}]};
  if (adoption.state === "changed") return {text: "実行のあとで解析対象が変わったため、この輪郭は使えません。もう一度実行してください。", actions: [{kind: "rerun", label: "もう一度実行"}]};
  return blocking
    ? {text: `${blocking} 視野の解析に失敗したため、輪郭を使えません。失敗した視野を除外するか、もう一度実行してください。`, actions: [{kind: "failed", label: "失敗した視野を表示"}, {kind: "rerun", label: "もう一度実行"}]}
    : {text: "実行が途中で止まったため、輪郭を使えません。もう一度実行してください。", actions: [{kind: "rerun", label: "もう一度実行"}]};
}

/** The adoption's reason, when it cannot be adopted, and its actions, in the row or panel it is placed in. */
export function CandidateAdoptionActions({adoption, busy, compare = false, onAction}: {adoption: CandidateAdoption; busy: boolean; compare?: boolean; onAction: (kind: AdoptionAction) => void}) {
  const view = adoptionView(adoption, compare);
  return <>
    {view.text && <small role="status">{view.text}</small>}
    {view.actions.map(action => <button key={action.kind} type="button" data-primary={action.kind === "adopt" || undefined} disabled={busy} onClick={() => onAction(action.kind)}>{action.label}</button>)}
  </>;
}
