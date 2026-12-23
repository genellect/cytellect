import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it} from "vitest";
import {adoptionView, CandidateAdoptionActions} from "./CandidateAdoption";

// #326 D4: adoption stays the researcher's action; the action says how many fields it adopts, and a run the server
// would refuse says why and what to do next instead of offering a button that can only fail.
describe("the adoption of a run's candidates (#326 D4)", () => {
  it("names how many fields one action adopts, and that it goes on to the comparison (#337)", () => {
    expect(adoptionView({fields: Array.from({length: 18}, (_, index) => `f${index}`), state: "ready", blocking: []}, true))
      .toEqual({text: "", actions: [{kind: "adopt", label: "この輪郭で 18 視野を比べる"}]});
    // Without two groups there is nothing to compare: the same action only takes the outlines.
    expect(adoptionView({fields: ["f1", "f2"], state: "ready", blocking: []}).actions).toEqual([{kind: "adopt", label: "この輪郭を使う · 2 視野"}]);
    expect(adoptionView({fields: ["f1"], state: "ready", blocking: []}).actions).toEqual([{kind: "adopt", label: "この輪郭を使う"}]);
  });
  it("offers no adoption while the run goes on or when it cannot be adopted, and says what to do next", () => {
    expect(adoptionView({fields: ["f1", "f2"], state: "running", blocking: []})).toEqual({text: "実行が済むと、輪郭を使えます。", actions: []});
    const failed = adoptionView({fields: ["f1", "f2"], state: "failed", blocking: ["f3"]});
    expect(failed.text).toBe("1 視野の解析に失敗したため、輪郭を使えません。失敗した視野を除外するか、もう一度実行してください。");
    expect(failed.actions.map(action => action.label)).toEqual(["失敗した視野を表示", "もう一度実行"]);
    expect(adoptionView({fields: ["f1"], state: "failed", blocking: []}).actions.map(action => action.kind)).toEqual(["rerun"]);
    const background = adoptionView({fields: ["f1", "f2"], state: "background", blocking: ["f2"]});
    expect(background).toEqual({text: "背景の領域がない視野があるため、輪郭を使えません（1 視野）。", actions: [{kind: "background", label: "背景の領域を選ぶ"}]});
    expect(adoptionView({fields: ["f1", "f2"], state: "changed", blocking: ["f2"]}).actions).toEqual([{kind: "rerun", label: "もう一度実行"}]);
    for (const state of ["running", "failed", "background", "changed"] as const)
      expect(adoptionView({fields: ["f1", "f2"], state, blocking: ["f2"]}).actions.some(action => action.kind === "adopt")).toBe(false);
  });
  it("renders the reason as a status and each action as a button", () => {
    const html = renderToStaticMarkup(createElement(CandidateAdoptionActions, {adoption: {fields: ["f1", "f2"], state: "failed", blocking: ["f3"]}, busy: false, onAction: () => undefined}));
    expect(html).toContain('role="status"');
    expect(html).not.toContain("この輪郭");
    expect(html).toContain(">もう一度実行</button>");
  });
});
