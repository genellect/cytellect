"use client";
import type {CandidateAdoption} from "@/lib/workspace/use-workspace-runtime";

export type AdoptionAction = "adopt" | "rerun" | "failed" | "background" | "confirm";
export interface AdoptionView {text: string; actions: Array<{kind: AdoptionAction; label: string}>}

/**
 * What the screen says about the candidates one action adopts (#326 D4). Adoption stays the researcher's action (U05,
 * L02): a run that can be adopted offers 「N 視野の候補を採用」, naming how many fields it adopts; one the server would
 * refuse says why and offers the next step instead, never a button that can only fail.
 */
export function adoptionView(adoption: CandidateAdoption): AdoptionView {
  const n = adoption.fields.length, blocking = adoption.blocking.length;
  if (adoption.state === "ready") return {text: "", actions: [{kind: "adopt", label: n > 1 ? `${n} 視野の候補を採用` : "候補を採用"}]};
  if (adoption.state === "unconfirmed") return {text: "候補の採用には、核染色の確認が必要です。", actions: [{kind: "confirm", label: "核染色を確認"}]};
  if (adoption.state === "running") return {text: "実行が済むと、候補を採用できます。", actions: []};
  if (adoption.state === "background") return {text: `背景の領域が未確認の視野があるため、候補を採用できません（${blocking} 視野）。`, actions: [{kind: "background", label: "背景の領域を確認"}]};
  if (adoption.state === "changed") return {text: "実行のあとで解析対象が変わったため、候補を採用できません。もう一度実行してください。", actions: [{kind: "rerun", label: "もう一度実行"}]};
  return blocking
    ? {text: `${blocking} 視野の解析に失敗したため、候補を採用できません。失敗した視野を除外するか、もう一度実行してください。`, actions: [{kind: "failed", label: "失敗した視野を表示"}, {kind: "rerun", label: "もう一度実行"}]}
    : {text: "実行が途中で止まったため、候補を採用できません。もう一度実行してください。", actions: [{kind: "rerun", label: "もう一度実行"}]};
}

/** The adoption's reason, when it cannot be adopted, and its actions, in the row or panel it is placed in. */
export function CandidateAdoptionActions({adoption, busy, onAction}: {adoption: CandidateAdoption; busy: boolean; onAction: (kind: AdoptionAction) => void}) {
  const view = adoptionView(adoption);
  return <>
    {view.text && <small role="status">{view.text}</small>}
    {view.actions.map(action => <button key={action.kind} type="button" data-primary={action.kind === "adopt" || undefined} disabled={busy} onClick={() => onAction(action.kind)}>{action.label}</button>)}
  </>;
}
