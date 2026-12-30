import {readFileSync} from "node:fs";
import {describe, expect, it} from "vitest";
import {ApiError, errorCodeMessage} from "../api";
import {editOutcome, editRefusal, FieldFailure, sendEdit} from "./region-edit-refusal";

const sent = async (error: unknown) => sendEdit(async () => {throw error;}).then(() => "", (cause: Error) => cause.message);
const refused = async (error: unknown) => editOutcome(async () => {throw error;}).then(() => "", (cause: Error) => cause.message);

describe("why an edit of the outlines was not saved", () => {
  it("says every refusal of the edit itself in words, never as a code", () => {
    // The codes the shared edit functions raise. The three about broken arrays cannot come from a drawing.
    const source = readFileSync(new URL("../../../../../packages/analysis/src/cytellect_analysis/masks.py", import.meta.url), "utf8");
    const edits = [source.slice(source.indexOf("def polygon_mask"), source.indexOf("def validate_label_array")), source.slice(source.indexOf("def apply_label_edit"), source.indexOf("def apply_edit("))].join("\n");
    const codes = [...new Set([...edits.matchAll(/raise ValueError\("([a-z_]+)"\)/g)].map(match => match[1]))]
      .filter(code => !["invalid_edit_labels", "invalid_allowed_mask", "unsupported_label_operation", "label_outside_allowed_mask"].includes(code));
    expect(codes.length).toBeGreaterThanOrEqual(11);
    for (const code of codes) {expect(errorCodeMessage(code), code).not.toBe(code); expect(editRefusal(code)).not.toContain(code);}
  });
  it("speaks of the edit, not of a failed analysis", async () => {
    expect(await refused(new FieldFailure("nucleolus_outside_parent"))).toBe("編集を保存できませんでした。核の外や、2 つの核にまたがる核小体は保存できません。1 つの核の中に描いてください。");
    expect(await refused(new FieldFailure("region_background_overlaps_measured_regions"))).toContain("指定した背景の範囲と重なります");
    expect(await sent(new ApiError("field_failed", 409))).toContain("先に測定してください");
    // A measurement keeps its own words, and names the reason where it is known.
    expect(new FieldFailure("polygon_outside_image").message).toBe("この視野の解析に失敗しました（輪郭が画像の外に出ています。画像の中に描いてください）。");
    expect(new FieldFailure("no_nuclei").message).toBe("この視野の解析に失敗しました（no_nuclei）。");
  });
  it("keeps the code only where nothing else tells the reason, and leaves other answers as they are", async () => {
    const texts = [await refused(new FieldFailure("region_parent_mask_mismatch")), await refused(new Error("worker_process_failed")), await sent(new ApiError("region_set_mismatch", 422))];
    // The drawing is still there: saving again comes first, not a reload that loses it.
    for (const text of texts) {expect(text).toMatch(/^編集を保存できませんでした。もう一度保存してください。.*：[a-z_]+$/); expect(text).not.toContain("再読み込み");}
    for (const error of [new ApiError("stale_region_mask", 409), new ApiError("queue_full", 429), new ApiError("showcase_action_not_recorded", 409), new ApiError("api_unreachable", 0), new ApiError("request_failed", 502)])
      await expect(sendEdit(async () => {throw error;})).rejects.toBe(error);
    expect(errorCodeMessage("queue_full")).toContain("しばらく待って");
    // After the edit was accepted, a read that fails does not say that nothing was saved.
    for (const error of [new ApiError("request_failed", 502), new ApiError("revision_not_found", 404), new Error("採用した輪郭か除外が、画面に出ているものから変わっています。再読み込みしてください。")])
      await expect(editOutcome(async () => {throw error;})).rejects.toBe(error);
  });
});
