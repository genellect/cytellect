import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it} from "vitest";
import type {AssistantMessage} from "@/lib/workspace/api-adapter";
import type {AnswerView, RunTargets} from "@/lib/workspace/use-workspace-runtime";
import {AssistantPanel, answerParts, resendable, targetText, waitingText, messageVersion} from "./AssistantPanel";

const message = (id: string): AssistantMessage => ({id, field_id: "f1", created: 1, text: "依頼", state: "answered", reply: "回答", applicable: true, reasons: [], stage: null, effect: "none"});
const none = () => undefined;

function render(view: AnswerView | null, targets: RunTargets | null = null, restored: Partial<AssistantMessage> = {}) {
  return renderToStaticMarkup(createElement(AssistantPanel, {
    messages: [{...message("m"), ...restored}], busy: false, demo: false, undoable: null,
    canApply: () => view?.intent !== "answer" && view !== null, canTry: () => view?.intent === null, canRun: () => view?.intent === "run",
    answerOf: () => view, runTargets: () => targets,
    onApply: none, onResend: none, onUndo: none, onShowSettings: none, onPlace: none, onRun: none, onChoose: none,
  }));
}

describe("the actions of an answer follow its kind of request (#284 W7, plan 5.6)", () => {
  it("a question shows its answer and the items to confirm, and no action that changes settings or runs", () => {
    const html = render({intent: "answer", scope: null, choices: [{question: "核染色のチャンネル", options: ["核染色は DRAQ", "核染色は GFP"]}], assignments: 2, applies: false});
    expect(html).toContain("核染色は DRAQ");
    expect(html).toContain("割付の案：2 視野");
    expect(html).not.toContain("設定を適用");
    expect(html).not.toContain("適用して実行");
    expect(html).not.toContain("適用して試行");
    // Answered in this session: nothing to send again.
    expect(html).not.toContain("再送");
  });
  it("a settings request offers 「設定を適用」 only", () => {
    const html = render({intent: "settings", scope: null, choices: [], assignments: 0, applies: true});
    expect(html).toContain("設定を適用");
    expect(html).not.toContain("適用して実行");
    expect(html).not.toContain("適用して試行");
  });
  it("a run request names its target fields and offers 「適用して実行」", () => {
    const html = render({intent: "run", scope: "all", choices: [], assignments: 0, applies: true}, {scope: "all", fields: [{id: "a", label: "A01"}, {id: "b", label: "A02"}], excluded: 1});
    expect(html).toContain("対象：全視野 · 2 視野 · 対象外 1");
    expect(html).toContain("適用して実行");
    expect(html).not.toContain("設定を適用");
  });
  it("an earlier draft keeps 「設定を適用」 and 「適用して試行」, and a restored answer offers 「再送」", () => {
    const earlier = render({intent: null, scope: null, choices: [], assignments: 0, applies: true});
    expect(earlier).toContain("設定を適用");
    expect(earlier).toContain("適用して試行");
    expect(render(null)).toContain("再送");
  });
  it("names the model that answered, also after a reload, and nothing where none is recorded or in the demo", () => {
    expect(render(null, null, {model: "claude-sonnet-5-6"})).toContain("AI 生成 · Claude Sonnet 5.6");
    expect(render(null, null, {state: "failed", reply: null, reasons: ["proposal_service_unavailable"], model: null})).not.toContain("AI 生成");
    const demo = renderToStaticMarkup(createElement(AssistantPanel, {messages: [{...message("m"), model: "showcase-preset"}], busy: false, demo: true, undoable: null,
      canApply: () => false, canTry: () => false, canRun: () => false, answerOf: () => null,
      onApply: none, onResend: none, onUndo: none, onShowSettings: none, onPlace: none}));
    expect(demo).not.toContain("showcase-preset");
  });
  it("a question's answer restored after a reload has nothing to apply, so it offers no 「再送」", () => {
    expect(render(null, null, {applicable: null})).not.toContain("再送");
    expect(render(null, null, {applicable: null, state: "failed", reply: null, reasons: ["proposal_service_unavailable"]})).toContain("再送");
  });
  it("applies an answer together with the one nuclear stain it names, and lets the researcher choose between several (#337)", () => {
    const html = (pending: string[], applies: boolean, canApply: boolean) => renderToStaticMarkup(createElement(AssistantPanel, {
      messages: [message("m")], busy: false, demo: false, undoable: null, canApply: () => canApply, canTry: () => false, canRun: () => false,
      answerOf: (): AnswerView => ({intent: "settings", scope: null, choices: [], assignments: 0, applies}),
      confirmationOf: () => pending.map(label => ({channel: label, label})),
      onApply: none, onResend: none, onUndo: none, onShowSettings: none, onPlace: none, onConfirm: none,
    }));
    const one = html(["DRAQ"], true, true);
    expect(one).toContain("核染色：DRAQ（AI の案）");
    expect(one).toContain(">設定を適用<");
    expect(one).not.toContain("を指定</button>");
    const several = html(["DRAQ", "DAPI"], true, false);
    expect(several).toContain("核染色に DRAQ を指定");
    expect(several).toContain("核染色に DAPI を指定");
    expect(several).not.toContain(">設定を適用<");
    // An answer that only names the stain has nothing to apply: naming it is its own action.
    const roleOnly = html(["DRAQ"], false, false);
    expect(roleOnly).toContain("核染色に DRAQ を指定");
    expect(roleOnly).toContain("核染色：未指定");
  });
  it("offers 「再送」 where sending again can help, and never for the request in flight or a question's answer", () => {
    const answered = message("m");
    // (service reason, held in this session, busy, demo)
    expect(resendable({...answered, state: "failed", applicable: null}, false, false, false, false)).toBe(true);
    // 送信中 left by a session that ended: offered once nothing is in flight.
    expect(resendable({...answered, state: "pending", applicable: null}, false, false, true, false)).toBe(false);
    expect(resendable({...answered, state: "pending", applicable: null}, false, false, false, false)).toBe(true);
    // Settings this session no longer holds (a reload); not while it holds them, and not once applied.
    expect(resendable(answered, false, false, false, false)).toBe(true);
    expect(resendable(answered, false, true, false, false)).toBe(false);
    expect(resendable({...answered, effect: "settings"}, false, false, false, false)).toBe(false);
    // Refused settings: only for a reason on the service's side; the researcher's own are changed in the workspace.
    expect(resendable({...answered, applicable: false}, true, false, false, false)).toBe(true);
    expect(resendable({...answered, applicable: false}, false, false, false, false)).toBe(false);
    expect(resendable({...answered, applicable: null}, false, false, false, false)).toBe(false);
    // A question's answer whose record holds choices or suggestions gets them back by a resend (from the record).
    expect(resendable({...answered, applicable: null, restorable: true}, false, false, false, false)).toBe(true);
    expect(resendable({...answered, applicable: null, restorable: true}, false, true, false, false)).toBe(false);
    // …and only as the latest message, where its choices are offered; settings are fetched again from any message.
    expect(resendable({...answered, applicable: null, restorable: true}, false, false, false, false, false)).toBe(false);
    expect(resendable(answered, false, false, false, false, false)).toBe(true);
    expect(resendable({...answered, applicable: null, restorable: true, suggests_assignments: true}, false, false, false, false, false)).toBe(true);
    expect(resendable({...answered, state: "failed"}, false, false, false, true)).toBe(false);
  });
  it("states the selected target as one value", () => {
    expect(targetText({scope: "selected", fields: [{id: "a", label: "A01"}], excluded: 0})).toBe("対象：選択した視野 · A01");
    expect(targetText({scope: "all", fields: [{id: "a", label: "A01"}], excluded: 0})).toBe("対象：全視野 · 1 視野");
  });
});

describe("an answer reads conclusion first (#317 B4, A6)", () => {
  const view: AnswerView = {intent: "run", scope: "all", choices: [], assignments: 0, applies: true};
  const targets: RunTargets = {scope: "all", fields: [{id: "a", label: "A01"}], excluded: 0};
  const reply = "全視野で核小体の面積割合を測ります。\nNPM1 で核小体を決めます。\n核染色は Hoechst です。";
  const base = {messages: [{...message("m"), reply}], busy: false, demo: false, undoable: null, canApply: () => true, canTry: () => false,
    canRun: () => true, answerOf: () => view, runTargets: () => targets, onApply: none, onResend: none, onUndo: none, onShowSettings: none, onPlace: none, onRun: none};
  it("orders request, conclusion, target, actions and 「詳細」 by paragraphs alone", () => {
    const html = renderToStaticMarkup(createElement(AssistantPanel, base));
    const at = (text: string) => html.indexOf(text);
    expect(at("依頼")).toBeLessThan(at("全視野で核小体の面積割合を測ります。"));
    expect(at("全視野で核小体の面積割合を測ります。")).toBeLessThan(at("対象：全視野 · 1 視野"));
    expect(at("対象：全視野 · 1 視野")).toBeLessThan(at("適用して実行"));
    expect(at("適用して実行")).toBeLessThan(at("<summary>詳細</summary>"));
    expect(at("<summary>詳細</summary>")).toBeLessThan(at("NPM1 で核小体を決めます。"));
    expect(answerParts(reply)).toEqual({conclusion: "全視野で核小体の面積割合を測ります。", details: ["NPM1 で核小体を決めます。", "核染色は Hoechst です。"]});
    expect(answerParts("一文だけ。")).toEqual({conclusion: "一文だけ。", details: []});
    expect(answerParts(null)).toEqual({conclusion: "", details: []});
    expect(renderToStaticMarkup(createElement(AssistantPanel, {...base, messages: [{...message("m"), reply: "一文だけ。"}]}))).not.toContain("詳細");
  });
  it("keeps the field's facts folded above the conversation", () => {
    const field = {id: "f1", label: "A01", width: 640, height: 640, previews: {}, results: {},
      channels: [{id: "c1", label: "Hoechst", stain: "Hoechst", role: "nuclear" as const, stainSource: "ome_metadata" as const}]};
    const html = renderToStaticMarkup(createElement(AssistantPanel, {...base, field}));
    expect(html).toMatch(/<details aria-label="選択した視野の情報"[^>]*><summary>視野：A01 · 核染色：Hoechst<\/summary>/);
  });
  it("shows the request being sent with the seconds since it was sent", () => {
    const html = renderToStaticMarkup(createElement(AssistantPanel, {...base, sending: {text: "全視野で測って", message: null}}));
    expect(html).toContain("全視野で測って");
    expect(html).toContain("状態：送信中 · 0 秒");
    // A resend counts on the message it sends again, not on a second line with the same request.
    const failed = {id: "m1", field_id: "f1", created: 1, text: "核の面積を測りたい", state: "failed" as const, reply: null, applicable: null,
      reasons: ["proposal_service_unavailable"], stage: null, effect: "none" as const};
    const resent = renderToStaticMarkup(createElement(AssistantPanel, {...base, messages: [failed], sending: {text: failed.text, message: "m1"}}));
    expect(resent.match(/核の面積を測りたい/g)).toHaveLength(1);
    expect(resent).toContain('data-state="pending"');
    expect(resent).toContain("状態：送信中 · 0 秒");
    expect(waitingText(12.7)).toBe("状態：送信中 · 12 秒");
    // Once the conversation holds the answer, the answer is shown and not the waiting line, even while the sender is
    // still finishing (main browser-e2e, 2026-12-20: both rows were on screen at once).
    const answered = {...failed, id: "m2", text: "全視野で測って", state: "answered" as const, reply: "回答。", reasons: []};
    const known = {m1: messageVersion(failed)};
    const arrived = renderToStaticMarkup(createElement(AssistantPanel, {...base, messages: [failed, answered],
      sending: {text: "全視野で測って", message: null, known}}));
    expect(arrived.match(/全視野で測って/g)).toHaveLength(1);
    expect(arrived).not.toContain("送信中");
    const waiting = renderToStaticMarkup(createElement(AssistantPanel, {...base, messages: [failed],
      sending: {text: "全視野で測って", message: null, known}}));
    expect(waiting).toContain("状態：送信中 · 0 秒");
    // A resend: the message shows its new state as soon as it has one.
    const resentAnswered = renderToStaticMarkup(createElement(AssistantPanel, {...base, messages: [{...failed, state: "answered" as const, reply: "回答。", reasons: []}],
      sending: {text: failed.text, message: "m1", known}}));
    expect(resentAnswered).not.toContain("送信中");
    expect(resentAnswered).toContain('data-state="answered"');
    // An answer resent and answered again keeps its state; its new reply still replaces the waiting line.
    const earlier = {...failed, state: "answered" as const, reply: "前の回答。", reasons: []};
    const reanswered = renderToStaticMarkup(createElement(AssistantPanel, {...base, messages: [{...earlier, reply: "新しい回答。"}],
      sending: {text: failed.text, message: "m1", known: {m1: messageVersion(earlier)}}}));
    expect(reanswered).not.toContain("送信中");
    expect(reanswered).toContain("新しい回答。");
    const stillSending = renderToStaticMarkup(createElement(AssistantPanel, {...base, messages: [earlier],
      sending: {text: failed.text, message: "m1", known: {m1: messageVersion(earlier)}}}));
    expect(stillSending).toContain("状態：送信中 · 0 秒");
    expect(waitingText(-1)).toBe("状態：送信中 · 0 秒");
  });
});
