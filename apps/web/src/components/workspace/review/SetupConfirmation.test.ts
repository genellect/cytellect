import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it} from "vitest";
import type {GroupingItem, NuclearItem} from "@/lib/workspace/setup-confirmation";
import {SetupConfirmation, confirmLabel, confirmationNeeded, missingText} from "./SetupConfirmation";

const nuclear: NuclearItem = {fieldId: "f1", fieldIds: ["f1"], fields: 18, proposed: "c1", basis: "OME の名前", fixed: false,
  channels: [{id: "c1", label: "Hoechst"}, {id: "c2", label: "NPM1"}]};
const grouping: GroupingItem = {suggestions: [{fieldId: "f1", runLabel: "Rep1", groupLabel: "未処理", source: "rules"}, {fieldId: "f2", runLabel: "Rep1", groupLabel: "ActD", source: "rules"}],
  groups: ["未処理", "ActD"], runs: 1, fields: 2, basis: "フォルダー名", controlChoice: ["未処理", "ActD"]};
const none = () => undefined;
const render = (props: Partial<Parameters<typeof SetupConfirmation>[0]>) => renderToStaticMarkup(createElement(SetupConfirmation,
  {nuclear: [nuclear], grouping, design: null, busy: false, onConfirm: none, onPlace: none, ...props}));

describe("the one confirmation (#317 B1, B2)", () => {
  it("states each item as 項目：値 with its source, and the control group as a choice", () => {
    const html = render({});
    expect(html).toContain("<dt>核染色</dt>");
    expect(html).toContain('<option value="c1" selected="">Hoechst</option>');
    expect(html).toContain(" · OME の名前");
    expect(html).toContain("2 群 × 実験回 1 · 2 視野");
    expect(html).toContain(" · フォルダー名");
    expect(html).toContain('aria-label="対照の群"');
    // The control is not chosen for the researcher: nothing is selected, and the action waits for it.
    expect(html).toContain('<option value="" selected="">未選択</option>');
    expect(html).toContain("適用には、対照の群の選択が必要です。");
    expect(html).toMatch(/<button type="button" disabled="">確認して適用<\/button>/);
  });
  it("under a run request names the target and the metric and offers 「確認して実行」", () => {
    const html = render({grouping: null, run: {target: "全視野 · 18 視野", metric: "核小体の面積割合"}});
    expect(html).toContain("<dt>対象</dt><dd>全視野 · 18 視野</dd>");
    expect(html).toContain("<dt>指標</dt><dd>核小体の面積割合</dd>");
    expect(html).toMatch(/<button type="button">確認して実行<\/button>/);
    expect(html).not.toContain("確認して適用");
  });
  it("shows an answer's proposed nuclear stain as fixed, and offers 後で only where it is given", () => {
    const html = render({nuclear: [{...nuclear, basis: "AI の案", fixed: true}], grouping: null});
    expect(html).toContain("<dd>Hoechst<small> · AI の案</small></dd>");
    expect(html).not.toContain("後で");
    expect(render({onLater: none})).toContain("後で");
  });
  it("is needed only while something is unconfirmed, and says what is missing in one sentence", () => {
    expect(confirmationNeeded([], null)).toBe(false);
    expect(confirmationNeeded([nuclear], null)).toBe(true);
    expect(confirmationNeeded([], grouping)).toBe(true);
    expect(missingText([{...nuclear, proposed: ""}], {}, grouping, "", true)).toBe("実行には、核染色と対照の群の選択が必要です。");
    expect(missingText([nuclear], {}, grouping, "ActD", false)).toBe("");
    expect([confirmLabel(true), confirmLabel(false)]).toEqual(["確認して実行", "確認して適用"]);
  });
});
