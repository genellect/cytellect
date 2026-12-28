/**
 * Why an image did not become a field, and what to do next (WS-08): one entry for every code of the routes that take one TIFF
 * each, to which the pages under /legacy still send, and for those that earlier versions saved with a comparison;
 * intake-reasons.test.ts reads the codes from the API's source. The workspace sends every file to the import, which says in
 * words why a file gave no image. The reason is a status (UC-02), the next step is one sentence, and a limit is named with
 * its value.
 */
interface Refusal {
  reason: string;
  limit?: string;
  /** Left out where the code is only read from what was saved. */
  next?: string;
}

const ONE_PLANE = "使う 1 枚を取り出して、保存してください。", TOO_LARGE = {reason: "大きさの上限を超える画像", limit: "上限：4,096 × 4,096 画素"} as const;
const OTHER_NUMBERS = {reason: "8/16-bit 以外の画像", next: "撮影した時の 8/16-bit のファイルから保存してください。"} as const;
const UNREADABLE = {reason: "読めない TIFF", next: "Fiji で開けるか確かめ、保存し直してください。"} as const;
/** A file whose answer names no cause: something else went wrong while it was sent. */
const AGAIN = "画像を選び直してください。";

export const REFUSALS: Readonly<Record<string, Refusal>> = {
  region_image_not_2d: {reason: "Z スタック・タイムラプス", next: ONE_PLANE},
  region_image_pages_unnamed: {reason: "何枚も入った TIFF", next: ONE_PLANE},
  region_image_several_images: {reason: "複数の視野が入ったファイル", next: "視野ごとに保存してください。"},
  region_image_multichannel_requires_ome: {reason: "チャンネル名のない、複数チャンネルの TIFF", next: "チャンネル名が残る OME-TIFF で保存してください。"},
  region_image_channel_limit: {reason: "チャンネル数の上限を超える画像", limit: "上限：4 チャンネル", next: "使う 4 つまでを選んで、保存してください。"},
  region_image_colour: {reason: "カラー画像", next: "色を重ねる前の、元のファイルから保存してください。"},
  region_image_side_limit: {...TOO_LARGE, next: "解析する範囲を切り出して、保存してください。"},
  region_image_in_other_files: {reason: "ほかのファイルと組になった OME-TIFF", next: "視野ごとに 1 つのファイルにして、保存してください。"},
  region_image_sample_type_unsupported: OTHER_NUMBERS,
  region_image_bit_depth_unsupported: OTHER_NUMBERS,
  unsupported_or_invalid_region_image: UNREADABLE,
  unsupported_or_invalid_region_ome: UNREADABLE,
  region_channel_dimensions_mismatch: {reason: "チャンネル間の寸法の不一致", next: "同じ視野の画像か確かめて、選び直してください。"},
  field_upload_limit: {reason: "容量の上限を超える画像", limit: "上限：1 視野 256 MiB", next: "解析する範囲か、使うチャンネルだけを保存してください。"},
  workspace_limit: {reason: "1 つの作業に入る量を超えた画像", next: "残りの画像は、新しい作業に追加してください。"},
  region_upload_id_conflict: {reason: "登録済みの内容との不一致", next: AGAIN},
  region_labels_single_plane_required: {reason: "2D ではないラベル画像", next: "1 枚の 2D ラベル画像を選んでください。"},
  region_labels_shape_or_type_mismatch: {reason: "測る画像と合わないラベル画像", next: "測る画像と同じ寸法の、整数のラベル画像を選んでください。"},
  region_labels_incomplete: {reason: "途中で切れたラベル画像", next: "元のソフトで保存し直して、選んでください。"},
  region_channel_file_count_mismatch: {reason: "チャンネルと画像の数の不一致", next: AGAIN},
  invalid_region_field_specification: {reason: "視野の名前かチャンネルの記録の不備", next: "名前、染色、画素の大きさの入力を確かめてください。"},
  // What earlier versions decided before they sent a file, or called a file by. region_image_not_grayscale stood for TIFFs of
  // several pages, too.
  region_image_not_grayscale: {reason: "グレースケール以外の画像"},
  region_image_pixel_limit: TOO_LARGE,
  field_channel_limit: {reason: "1 視野のチャンネル数の上限を超える画像", limit: "上限：4 チャンネル"},
  field_input_modes_mixed: {reason: "グレースケールとカラーの混在"},
  file_unreadable: {reason: "開けなくなったファイル"},
};
/** The codes above that nothing gives any more. */
export const EARLIER_CODES = ["region_image_not_grayscale", "region_image_pixel_limit", "field_channel_limit", "field_input_modes_mixed", "file_unreadable"];

/** The reason alone, for a status line. */
export const refusalReason = (code: string | null): string => code === null ? "登録未完了" : REFUSALS[code]?.reason ?? `登録不可 · ${code}`;
/** Reason, limit and next step of a code in one text, for a message. */
export function refusalMessage(code: string): string | undefined {
  const refusal = REFUSALS[code];
  return refusal && `${refusal.reason}${refusal.limit ? ` · ${refusal.limit}` : ""}${refusal.next ? `。${refusal.next}` : ""}`;
}
