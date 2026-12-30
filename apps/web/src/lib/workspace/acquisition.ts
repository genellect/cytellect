/** What the image files record about their acquisition, in words (genellect/cytellect#337). The comparison itself is the
 * API's (acquisition-record/1.0.0): the screen only names what it found. "The same settings in the records" is never
 * called comparable. */
export interface SettingDifference {item: string; channel_id: string | null; values: Array<{value: number | string | boolean; field_ids: string[]}>}
export interface SettingsComparison {state: "same" | "different" | "partial" | "absent"; field_count: number; recorded_field_ids: string[]; channel_ids?: string[]; differences: SettingDifference[]}
export interface PixelSizes {state: SettingsComparison["state"]; field_count: number; known_field_ids: string[]}
/** GET /v1/workspaces/{wid}/acquisition. */
export interface AcquisitionOverview {settings: SettingsComparison; channels: Record<string, SettingsComparison>; pixel_sizes: PixelSizes; dates: Record<string, string | null>}
/** The acquisition a saved result holds; one calculated before the records were read has no `test_withheld`. */
export interface ResultAcquisition {settings?: SettingsComparison | null; pixel_sizes?: PixelSizes; test_withheld?: string[]; field_batches?: Record<string, string | null>}

const ITEMS: Record<string, string> = {exposure_ms: "露光", gain: "ゲイン", digital_gain: "デジタルゲイン", binning: "ビニング", detector: "検出器", light_power: "光の強さ", pinhole_um: "ピンホール", scanned: "顕微鏡の種類", objective_na: "対物レンズの NA", objective_magnification: "対物レンズの倍率"};
const rounded = (value: number) => Number(value.toPrecision(3));
const valueText = (item: string, value: number | string | boolean) => typeof value === "string" ? value
  : typeof value === "boolean" ? (value ? "レーザー走査" : "カメラ")
    : item === "exposure_ms" ? `${rounded(value)} ms` : item === "pinhole_um" ? `${rounded(value)} µm`
      : item === "objective_magnification" ? `${rounded(value)} 倍` : String(rounded(value));

/** 「撮影設定：18 視野で同じ」 below the images: one line for the whole workspace, whatever is on screen. `where` names the
 * fields that differ (「ActD の 3 視野」). */
export function settingsLine(settings: SettingsComparison, where: (fieldIds: string[]) => string): string {
  if (settings.state === "same") return `撮影設定：${settings.field_count} 視野で同じ`;
  if (settings.state === "absent") return "撮影設定：記録なし";
  if (settings.state === "partial") return settings.recorded_field_ids.length
    ? `撮影設定：${settings.field_count} 視野中 ${settings.recorded_field_ids.length} 視野に記録` : "撮影設定：露光の記録なし";
  const items = [...new Set(settings.differences.map(row => ITEMS[row.item] ?? row.item))];
  const minority = settings.differences.length ? minorityOf(settings.differences[0]) : null;
  return items.length === 1 && minority ? `撮影設定：${where(minority.field_ids)}だけ${items[0]}が違う` : `撮影設定：${items.join("・")}が違う視野あり`;
}

/** The fewer fields of a difference between two values; null when neither is the exception. */
function minorityOf(row: SettingDifference) {
  if (row.values.length !== 2 || row.values[0].field_ids.length === row.values[1].field_ids.length) return null;
  return row.values[0].field_ids.length < row.values[1].field_ids.length ? row.values[0] : row.values[1];
}

/** One difference in a sentence: 「ActD の 3 視野だけ露光が 500 ms（ほかは 1000 ms）」. */
export function differenceText(row: SettingDifference, where: (fieldIds: string[]) => string): string {
  const item = ITEMS[row.item] ?? row.item, minority = minorityOf(row);
  if (minority) return `${where(minority.field_ids)}だけ${item}が ${valueText(row.item, minority.value)}（ほかは ${valueText(row.item, row.values.find(value => value !== minority)!.value)}）`;
  return `${item}が違う：${row.values.map(value => `${valueText(row.item, value.value)}（${value.field_ids.length} 視野）`).join("、")}`;
}

const WITHHELD: Record<string, string> = {
  acquisition_dates_disjoint: "群の撮影日が 1 日も重なりません。処理の差と日の差を分けられません",
  acquisition_pair_dates_differ: "同じ実験回の中で、群の撮影日が違います。処理の差と日の差を分けられません",
  acquisition_pixel_sizes_differ: "画素の大きさが違う視野があります。µm² で比べてください",
  acquisition_value_types_differ: "数値の種類が違う画像（16 ビットと小数など）があります。明るさの目盛りが同じとは限りません",
  acquisition_nuclear_stains_differ: "核の染色が画像によって違います（DAPI と Hoechst など）。明るさは比べられません",
};

const NO_P: Record<string, string> = {
  acquisition_settings_differ: "差が、撮影の設定によるかもしれない（p 値なし）", acquisition_dates_disjoint: "群の撮影日が重ならないため、p 値なし",
  acquisition_pair_dates_differ: "同じ実験回で群の撮影日が違うため、p 値なし", acquisition_pixel_sizes_differ: "画素の大きさが違うため、p 値なし",
  acquisition_value_types_differ: "画像の数値の種類が違うため、p 値なし", acquisition_nuclear_stains_differ: "核の染色が違うため、p 値なし",
};
/** Said in place of the choice about the runs when no answer to it could give a p value: a question whose answer changes
 * nothing is not asked. */
export const withheldText = (codes: readonly string[]): string => NO_P[codes[0]] ?? "p 値なし";

/** What the reader of a result needs to know about its acquisition. `alerts`: facts that keep a test from being made;
 * `note`: what the records say otherwise. */
export function resultAcquisition(value: ResultAcquisition | null | undefined, where: (fieldIds: string[]) => string): {alerts: string[]; note: string} {
  if (!value?.test_withheld) return {alerts: [], note: ""};
  const end = "。p 値は出しません。";
  const settings = value.settings ?? null;
  const alerts = value.test_withheld.flatMap(code => code === "acquisition_settings_differ"
    ? (settings?.differences ?? []).map(row => `${differenceText(row, where)}。輝度の差に影響します${end}`) : [`${WITHHELD[code] ?? code}${end}`]);
  const note = !settings || settings.state === "different" ? "" : settings.state === "same" ? `撮影設定は ${settings.field_count} 視野で同じ（ファイルの記録）。`
    : settings.state === "absent" ? "撮影設定の記録なし。"
      : settings.recorded_field_ids.length ? `撮影設定は、記録のある ${settings.recorded_field_ids.length} 視野で同じ。${settings.field_count - settings.recorded_field_ids.length} 視野は記録なし。`
        : "露光の記録なし。";
  return {alerts, note};
}

/** Which images a result does not hold because the colour that it reads is another stain there, a line for each. */
export const otherStainsText = (others: ReadonlyArray<{stain: string | null; unnamed?: boolean; unpaired?: boolean; field_ids: string[]}> | undefined): string[] =>
  (others ?? []).map(({stain, unnamed, unpaired, field_ids}) => unpaired ? `${field_ids.length} 枚は、同じ実験回の相手の群にこの染色がないので、この図に入らない。` : stain ? `${field_ids.length} 枚は ${stain} なので、この図に入らない。` : unnamed ? `${field_ids.length} 枚は、どの色がこの染色か分からないので、この図に入らない。` : `${field_ids.length} 枚にはこの染色がないので、この図に入らない。`);

/** The fields by their group: 「ActD の 3 視野」, or 「3 視野」 when they belong to several groups or to none. */
export function fieldsText(fieldIds: string[], groupOf: (fieldId: string) => string | null | undefined): string {
  const groups = [...new Set(fieldIds.map(groupOf))];
  return groups.length === 1 && groups[0] ? `${groups[0]} の ${fieldIds.length} 視野` : `${fieldIds.length} 視野`;
}

/** The acquisition dates beside the choice about the runs: 「3 回とも 2021-12-01」, or each run's. They are shown, never
 * used to answer it (E-05). */
export function runDatesText(runs: Array<{label: string; dates: Array<string | null | undefined>}>): string {
  const own = runs.map(run => ({label: run.label, dates: [...new Set(run.dates.filter((date): date is string => !!date))].sort()}));
  const known = own.filter(run => run.dates.length);
  if (!known.length) return "記録なし";
  const all = new Set(known.flatMap(run => run.dates));
  if (known.length === own.length && all.size === 1 && own.length > 1) return `${own.length} 回とも ${[...all][0]}`;
  return own.map(run => `${run.label} ${run.dates.join("・") || "記録なし"}`).join("、");
}

/** 「0.1625 µm」 to four significant digits, or 「0.1625 × 0.2 µm」; the saved value is kept as recorded. */
export function pixelSizeText(size: {x: number; y: number}): string {
  const text = (value: number) => String(Number(value.toPrecision(4)));
  return text(size.x) === text(size.y) ? `${text(size.x)} µm` : `${text(size.x)} × ${text(size.y)} µm`;
}
