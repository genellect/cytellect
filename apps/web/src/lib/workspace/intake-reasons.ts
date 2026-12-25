/**
 * Why a chosen file cannot be used, and what to do next (WS-08). One entry for every code with which registration, the
 * judgement before it and the list itself refuse an image; intake-reasons.test.ts reads the codes from the API's source.
 * The reason is a status (UC-02) and the next step is one sentence. A limit is named with its value, and the file's own
 * numbers stand beside its name.
 */
import type {Found} from "./intake-list";

interface Refusal {
  reason: string;
  /** The file's own numbers behind the reason. */
  value?: (found: Found) => string;
  limit?: string;
  next: string;
  /** The image has to be saved in another way: 「保存のしかた」 is offered. */
  save?: true;
}

const count = (value: number) => value.toLocaleString("ja-JP");
const ONE_PLANE = "使う 1 枚を取り出して、保存してください。", TOO_LARGE = {
  reason: "大きさの上限を超える画像", limit: "上限：4,096 × 4,096 画素", next: "解析する範囲を切り出して、保存してください。", save: true} as const;
const OTHER_NUMBERS = {reason: "8/16-bit 以外の画像", next: "撮影した時の 8/16-bit のファイルから保存してください。", save: true} as const;
const UNREADABLE = {reason: "読めない TIFF", next: "Fiji で開けるか確かめ、保存し直してください。", save: true} as const;
/** A file whose answer names no cause: something else went wrong while it was sent. */
const AGAIN = "画像を選び直してください。";

export const REFUSALS: Readonly<Record<string, Refusal>> = {
  region_image_not_2d: {reason: "Z スタック・タイムラプス", next: ONE_PLANE, save: true,
    value: ({z, t}) => [z > 1 && `Z：${count(z)}`, t > 1 && `時刻：${count(t)}`].filter(Boolean).join(" · ")},
  region_image_pages_unnamed: {reason: "何枚も入った TIFF", value: ({pages}) => `${count(pages)} 枚`, next: ONE_PLANE, save: true},
  region_image_several_images: {reason: "複数の視野が入ったファイル", value: ({images}) => `${count(images)} 視野`,
    next: "視野ごとに保存してください。", save: true},
  region_image_multichannel_requires_ome: {reason: "チャンネル名のない、複数チャンネルの TIFF", value: ({channels}) => `${count(channels)} チャンネル`,
    next: "チャンネル名が残る OME-TIFF で保存してください。", save: true},
  region_image_channel_limit: {reason: "チャンネル数の上限を超える画像", value: ({channels}) => `${count(channels)} チャンネル`,
    limit: "上限：4 チャンネル", next: "使う 4 つまでを選んで、保存してください。", save: true},
  region_image_colour: {reason: "カラー画像", next: "色を重ねる前の、元のファイルから保存してください。", save: true},
  region_image_side_limit: {...TOO_LARGE, value: ({width, height}) => `${count(width)} × ${count(height)} 画素`},
  region_image_in_other_files: {reason: "ほかのファイルと組になった OME-TIFF", next: "視野ごとに 1 つのファイルにして、保存してください。", save: true},
  region_image_sample_type_unsupported: OTHER_NUMBERS,
  region_image_bit_depth_unsupported: OTHER_NUMBERS, // A mask candidate has a text of its own (intake-record.ts).
  unsupported_or_invalid_region_image: UNREADABLE,
  unsupported_or_invalid_region_ome: UNREADABLE,
  region_channel_dimensions_mismatch: {reason: "チャンネル間の寸法の不一致", next: "同じ視野の画像か確かめて、選び直してください。"},
  field_upload_limit: {reason: "容量の上限を超える画像", value: ({bytes}) => `${count(Math.ceil(bytes / 1024 ** 2))} MiB`, limit: "上限：1 視野 256 MiB",
    next: "解析する範囲か、使うチャンネルだけを保存してください。", save: true},
  workspace_limit: {reason: "1 つの作業に入る量を超えた画像", next: "残りの画像は、新しい作業に追加してください。"},
  field_channel_limit: {reason: "1 視野のチャンネル数の上限を超える画像", limit: "上限：4 チャンネル", next: "1 視野の画像を、使う 4 枚までにしてください。"},
  field_input_modes_mixed: {reason: "グレースケールとカラーの混在", next: "同じ視野の画像を、グレースケールにそろえてください。", save: true},
  ledger_full: {reason: "取り込みの記録の上限を超える画像", limit: "上限：100 件", next: "使わない行を「記録から削除」で消し、もう一度追加してください。"},
  file_unreadable: {reason: "開けなくなったファイル", next: "移動や削除をしていないか確かめて、選び直してください。"},
  region_upload_id_conflict: {reason: "登録済みの内容との不一致", next: AGAIN},
  region_labels_single_plane_required: {reason: "2D ではないラベル画像", next: "1 枚の 2D ラベル画像を選んでください。"},
  region_labels_shape_or_type_mismatch: {reason: "測る画像と合わないラベル画像", next: "測る画像と同じ寸法の、整数のラベル画像を選んでください。"},
  region_labels_incomplete: {reason: "途中で切れたラベル画像", next: "元のソフトで保存し直して、選んでください。"},
  region_channel_file_count_mismatch: {reason: "チャンネルと画像の数の不一致", next: AGAIN},
  invalid_region_field_specification: {reason: "視野の名前かチャンネルの記録の不備", next: "名前、染色、画素の大きさの入力を確かめてください。"},
  // Rows saved by earlier versions keep these codes; the first also stood for TIFFs of several pages.
  region_image_not_grayscale: {reason: "グレースケール以外の画像", next: "元のファイルから、1 枚ずつ保存してください。", save: true},
  region_image_pixel_limit: TOO_LARGE,
};
/** The codes above that no version gives any more. */
export const EARLIER_CODES = ["region_image_not_grayscale", "region_image_pixel_limit"];

/** The formats of the makers of microscopes and slide scanners, by the ending of the file's name. */
const MAKERS = ["czi", "lsm", "nd2", "lif", "oib", "oif", "oir", "vsi", "ets", "ims", "stk", "dv", "zvi", "xlif", "mvd2",
  "flex", "dm3", "dm4", "sldy", "svs", "ndpi", "scn", "qptiff", "bif"];
/** Fiji does not open these. */
const OWN_PROGRAM = ["mrxs"];
const PICTURES = ["png", "jpg", "jpeg", "bmp", "gif", "webp", "heic", "heif", "jp2"];
/** What the file picker offers: also the files that are answered with how to save them, not only those that are read. */
export const SELECTABLE = [".tif", ".tiff", ...[...MAKERS, ...OWN_PROGRAM, ...PICTURES].map(ending => `.${ending}`)].join(",");
const endingOf = (name: string) => /\.([^./\\]+)$/.exec(name)?.[1].toLowerCase() ?? "";

/** A file that is not a TIFF, by its name alone. */
function otherFile(name: string): Refusal {
  const ending = endingOf(name);
  if (MAKERS.includes(ending)) return {reason: "顕微鏡の会社の形式", next: "Fiji で OME-TIFF に保存してください。", save: true};
  if (OWN_PROGRAM.includes(ending)) return {reason: "撮影したソフトだけが開ける形式", next: "そのソフトで TIFF に保存してください。", save: true};
  if (PICTURES.includes(ending)) return {reason: "PNG・JPEG などの画像", next: "撮影した時のファイルから保存してください。", save: true};
  return {reason: "画像ではないファイル", next: "解析には使いません。"};
}

const refusalOf = (code: string | null): Refusal => code === null ? {reason: "登録未完了", next: "もう一度選んで、追加してください。"}
  : REFUSALS[code] ?? {reason: `登録不可 · ${code}`, next: AGAIN};

/** The reason alone, for a status line. */
export const refusalReason = (code: string | null): string => refusalOf(code).reason;
/** Reason, limit and next step of a code in one text, for a message. */
export function refusalMessage(code: string): string | undefined {
  const refusal = REFUSALS[code];
  return refusal && `${refusal.reason}${refusal.limit ? ` · ${refusal.limit}` : ""}。${refusal.next}`;
}

/** A file that is not used. `code`: why; left out for a file that is not a TIFF. */
export interface RefusedFile {id: string; name: string; code?: string | null; found?: Found | null; /** The run and group it goes to. */ place?: string}
export interface RefusedGroup<File extends RefusedFile> {
  reason: string; limit?: string; next: string; save: boolean;
  files: Array<{file: File; value: string}>;
}

/** The files by reason, in the order in which the reasons first appear: twelve Z stacks are one thing to do. */
export function refusedGroups<File extends RefusedFile>(files: readonly File[]): Array<RefusedGroup<File>> {
  const groups = new Map<string, RefusedGroup<File>>();
  for (const file of files) {
    const {reason, limit, next, save, value} = file.code === undefined ? otherFile(file.name) : refusalOf(file.code);
    const group = groups.get(reason) ?? {reason, limit, next, save: !!save, files: []};
    group.files.push({file, value: value && file.found ? value(file.found) : ""});
    groups.set(reason, group);
  }
  return [...groups.values()];
}
