/** The researcher's AI settings on this PC (docs/drafts/llm-assistant/plan.md, 4.5 and 8): whether proposals
 * also send display-scaled previews, whether the discussion's transmission scope has been acknowledged once,
 * and the goal last written to the AI per workspace, which a discussion starts from as its purpose.
 * Stored per browser profile; a blocked storage falls back to the defaults (previews on, scope not yet seen,
 * no goal). On the Web service, where several people may share a browser, each has their own (`personal`). */
import {personal} from "../web-session";

const PREVIEWS_SETTING = "cytellect.ai.include-previews";
export const AI_SCOPE = "AI への相談では、書いた目的、チャンネル名、視野の名前と記録、画像を追加したときに選んだフォルダーの名前と、その中のフォルダー名・ファイル名、実験回と群の名前、代表的な視野の縮小画像（設定で止められます）を送ります。";
export const DISCUSSION_SCOPE = "送信内容：保存済みの結果（上のまとめの見出しと要点、指標とその定義、領域・チャネル・群・実験回の名前、群の値、差と信頼区間、実験回ごとの値、n とその内訳、集計と検定の方法、警告）と実験の目的。";
// v3: the scope grew (the summary, n breakdown and method, 2026-11-17); it is shown in full once again.
const DISCUSSION_SCOPE_SETTING = "cytellect.ai.discussion-scope-seen.v3";
const PURPOSE_SETTING = "cytellect.ai.purpose.";
// The proposal scope grew on 2026-11-17 (labels, field records, previews) and again with #284 W7 (the folder-relative
// names fields were added with, the design's run and group names); installations that agreed to an earlier scope
// confirm it once more before their next proposal (requirement L03).
const PROPOSAL_SCOPE_SETTING = "cytellect.ai.proposal-scope-seen.v3";

// A choice this page could not store (storage blocked or full). It holds until the page closes, so an opt-out of
// previews is never lost to a failed write; a choice that was stored is read back from storage, so a change made in
// another tab of the same browser takes effect here too.
const unsaved = new Map<string, string>();
const SETTINGS_EVENT = "cytellect-ai-settings";
export function subscribeAiSettings(listener:()=>void):()=>void {
  if(typeof window==="undefined")return ()=>{};
  window.addEventListener("storage",listener);window.addEventListener(SETTINGS_EVENT,listener);
  return ()=>{window.removeEventListener("storage",listener);window.removeEventListener(SETTINGS_EVENT,listener);};
}

function read(name: string): string | null {
  const key = personal(name);
  if (unsaved.has(key)) return unsaved.get(key)!;
  try {return globalThis.localStorage?.getItem(key) ?? null;} catch {return null;}
}
function write(name: string, value: string) {
  const key = personal(name);
  try {
    const storage = globalThis.localStorage;
    if (!storage) throw new Error("storage_unavailable");
    storage.setItem(key, value);
    unsaved.delete(key);
  } catch {unsaved.set(key, value);}
  if(typeof window!=="undefined")window.dispatchEvent(new Event(SETTINGS_EVENT));
}

export function includePreviews(): boolean {return read(PREVIEWS_SETTING) !== "0";}
export function setIncludePreviews(value: boolean) {write(PREVIEWS_SETTING, value ? "1" : "0");}
export function discussionScopeSeen(): boolean {return read(DISCUSSION_SCOPE_SETTING) === "1";}
export function markDiscussionScopeSeen() {write(DISCUSSION_SCOPE_SETTING, "1");}
export function proposalScopeSeen(): boolean {return read(PROPOSAL_SCOPE_SETTING) === "1";}
export function markProposalScopeSeen() {write(PROPOSAL_SCOPE_SETTING, "1");}
/** The purpose the researcher wrote for this workspace's discussions on this PC, or null when they wrote none (#347). */
export function writtenPurpose(workspace: string): string | null {return workspace ? read(PURPOSE_SETTING + workspace) : null;}
export function rememberPurpose(workspace: string, purpose: string) {if (workspace) write(PURPOSE_SETTING + workspace, purpose);}
/** What the conversation says the study asks: the first request that was run. Later ones ask for a figure or one more
 * measure (「論文の図にして」), which is no purpose. An answer to a question of the AI (a choice sent as 「NPM1」) continues the
 * request before it, so that one is taken; `restorable` marks a message whose answer offered choices. */
export function firstRunGoal(messages: ReadonlyArray<{text: string; effect: string; created: number; restorable?: boolean; suggests_assignments?: boolean}>): string {
  const ordered = messages.filter(message => message.text.trim()).sort((a, b) => a.created - b.created);
  let index = ordered.findIndex(message => message.effect === "run");
  while (index > 0 && ordered[index - 1].restorable && !ordered[index - 1].suggests_assignments && ordered[index - 1].effect === "none") index--;
  return ordered[index]?.text.trim() ?? "";
}
