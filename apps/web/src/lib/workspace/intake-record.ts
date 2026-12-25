/** The images that a comparison saved by an earlier version counts as technical missing data (#284 W1): files that it could
 * not read were rows of the selection without a field. Every count comes from the saved rows; nothing is estimated. */
import type {IntakeRecord, SelectionEntry} from "./api-adapter";
import type {ExperimentDesign} from "./experiment-design";

/** The bit depth that was refused as an image: a 32-bit integer label image (a mask), or an image with values of another
 * type, which had been found unreadable before it was sent (`stage: "inspect"`). */
const BIT_DEPTH_CODE = "region_image_bit_depth_unsupported";
const isMask = (intake:IntakeRecord|undefined):boolean => intake?.code === BIT_DEPTH_CODE && intake.stage !== "inspect";

/** Why an image did not become a field, as a short status value (UC-02). An unknown code is shown as a refusal with it. */
const REASONS:Record<string,string> = {
  unsupported_or_invalid_region_image: "不正または未対応の TIFF",
  region_image_not_2d: "2D 以外の画像",
  region_image_not_grayscale: "グレースケール以外の画像",
  region_image_multichannel_requires_ome: "複数チャンネルの TIFF · OME メタデータなし",
  region_image_pixel_limit: "画素数の上限を超過",
  region_channel_dimensions_mismatch: "チャンネル間の寸法の不一致",
  [BIT_DEPTH_CODE]: "8/16-bit 以外の画像",
  field_upload_limit: "1 視野の上限 256 MiB を超過",
  workspace_limit: "作業の容量または視野数の上限を超過",
  field_channel_limit: "チャンネル数の上限 4 を超過",
  field_input_modes_mixed: "グレースケールと RGB 表示画像の混在",
  ledger_full: "取り込みの記録が上限 100 件",
  file_unreadable: "ファイルの読み取り不可 · 選択後の移動または削除",
  region_upload_id_conflict: "登録済みの内容と不一致",
};
export function intakeReason(code:string|null):string {
  return !code ? "登録未完了" : REASONS[code] ?? `登録不可 · ${code}`;
}

export interface MissingImages {group:string; run:string|null; reason:string; count:number}

/**
 * The images that never became a field, by the group and run the researcher chose and by reason, from the selection
 * saved with a comparison. They are technical missing data: counted, never excluded by hand (#284 decision 2). A mask
 * (a 32-bit label image) is not missing data and is not counted. Rows that were removed are absent.
 */
export function missingImages(selection:{entries:readonly SelectionEntry[]}|null|undefined, design:ExperimentDesign|null|undefined):MissingImages[] {
  const groups = new Map((design?.groups ?? []).map(group => [group.id, group.label]));
  const runs = new Map((design?.runs ?? []).map(run => [run.id, run.label]));
  const counted = new Map<string, MissingImages>();
  for (const entry of selection?.entries ?? []) {
    if (entry.field_id) continue;
    const intake = entry.intake;
    if (isMask(intake)) continue;
    const group = intake?.target ? groups.get(intake.target.group_id) ?? "群の指定なし" : "群の指定なし";
    const run = intake?.target ? runs.get(intake.target.run_id) ?? null : null;
    const reason = !intake ? (entry.exclusion_reason ? `除外の理由：${entry.exclusion_reason}` : "理由の記録なし")
      : intakeReason(intake.state === "pending" ? null : intake.code ?? null);
    const key = `${group}\u0000${run ?? ""}\u0000${reason}`;
    const value = counted.get(key) ?? {group, run, reason, count: 0};
    value.count += 1;counted.set(key, value);
  }
  return [...counted.values()];
}
