import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it} from "vitest";
import {adoptionView, CandidateAdoptionActions} from "./CandidateAdoption";

// #326 D4: adoption stays the researcher's action; the action says how many fields it adopts, and a run the server
// would refuse says why and what to do next instead of offering a button that can only fail.
describe("the adoption of a run's candidates (#326 D4)", () => {
  it("names how many fields one action adopts, and keeps 「候補を採用」 for a single field", () => {
    expect(adoptionView({fields: Array.from({length: 18}, (_, index) => `f${index}`), state: "ready", blocking: []}))
      .toEqual({text: "", actions: [{kind: "adopt", label: "18 視野の候補を採用"}]});
    expect(adoptionView({fields: ["f1"], state: "ready", blocking: []}).actions).toEqual([{kind: "adopt", label: "候補を採用"}]);
  });
  it("offers no adoption while the run goes on or when it cannot be adopted, and says what to do next", () => {
    expect(adoptionView({fields: ["f1", "f2"], state: "running", blocking: []})).toEqual({text: "実行が済むと、候補を採用できます。", actions: []});
    const failed = adoptionView({fields: ["f1", "f2"], state: "failed", blocking: ["f3"]});
    expect(failed.text).toBe("1 視野の解析に失敗したため、候補を採用できません。失敗した視野を除外するか、もう一度実行してください。");
    expect(failed.actions.map(action => action.label)).toEqual(["失敗した視野を表示", "もう一度実行"]);
    expect(adoptionView({fields: ["f1"], state: "failed", blocking: []}).actions.map(action => action.kind)).toEqual(["rerun"]);
    const background = adoptionView({fields: ["f1", "f2"], state: "background", blocking: ["f2"]});
    expect(background).toEqual({text: "背景の領域が未確認の視野があるため、候補を採用できません（1 視野）。", actions: [{kind: "background", label: "背景の領域を確認"}]});
    expect(adoptionView({fields: ["f1", "f2"], state: "changed", blocking: ["f2"]}).actions).toEqual([{kind: "rerun", label: "もう一度実行"}]);
    for (const state of ["running", "failed", "background", "changed"] as const)
      expect(adoptionView({fields: ["f1", "f2"], state, blocking: ["f2"]}).actions.some(action => action.kind === "adopt")).toBe(false);
  });
  it("asks for the nuclear stain to be confirmed before nuclei detected on the proposed one are adopted (U02)", () => {
    expect(adoptionView({fields: ["f1", "f2"], state: "unconfirmed", blocking: ["f1", "f2"]}))
      .toEqual({text: "候補の採用には、核染色の確認が必要です。", actions: [{kind: "confirm", label: "核染色を確認"}]});
  });
  it("renders the reason as a status and each action as a button", () => {
    const html = renderToStaticMarkup(createElement(CandidateAdoptionActions, {adoption: {fields: ["f1", "f2"], state: "failed", blocking: ["f3"]}, busy: false, onAction: () => undefined}));
    expect(html).toContain('role="status"');
    expect(html).not.toContain("候補を採用</button>");
    expect(html).toContain(">もう一度実行</button>");
  });
});
