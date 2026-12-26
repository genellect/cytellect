import {formatNumber, formatP, isFractionMetric} from "../result-summary";
import {imagesOf, type Live} from "./figure";

/** The words beside the figure (docs/drafts/researcher-flow/plan.md §3 and §4.2): what came out in one sentence, what the
 * points are, and at most two lines about what the researcher may want to know or change. Every number is the API's. */
export interface Change {name: string; text: string; p: string | null}
export interface Line {
  text: string;
  /** What can be done about it, beside the line: divide the images into runs, show the p value of two runs, or see the
   * images that could not be measured, leave the runs out that were taken with other settings, or detect the images again
   * that were detected with other settings. */
  action: "divide" | "two" | "failed" | "others" | "again" | null;
  /** The images that it speaks of: what is done about it is done with these and with no others. */
  images: readonly string[];
}
/** The images that are not in the figure, by the reason that a line gives. */
export interface Missing {
  /** Without a group, and with a group but without a run or an animal. */
  loose?: readonly string[]; runless?: readonly string[];
  /** Their nuclei could not be found, or were found with other settings than those of most images. */
  unmeasured?: readonly string[]; otherwise?: readonly string[];
}
export interface FigureWords {
  /** Two groups: both means, the change and the p value. More: the p value over all groups. Empty for one group. */
  headline: string;
  /** With more than two groups: every group against the one it is compared with. */
  against: string | null; changes: Change[];
  points: string;
  lines: Line[]; more: Line[];
}

/** What the researcher left out, in a few words: the runs or animals where all of their images are out, one or two images by their
 * names, else the runs that they are of. `images`: those that are used. */
export function leftOut(out: readonly string[], used: readonly string[], runOf: (image: string) => string | null, nameOf: (image: string) => string): string {
  const runs = [...new Set(out.map(runOf))], whole = runs.every(run => run !== null && !used.some(id => runOf(id) === run)), known = runs.filter(run => run !== null);
  const names = whole || out.length > 2 ? runs.length === known.length ? known : [] : out.map(nameOf);
  return `外した画像 ${out.length} 枚${names.length ? `（${list(names)}）` : ""}`;
}

const MINUS = "−";
/** Three significant digits with thousands apart: 1,420. */
export function amount(value: number, fraction = false): string {
  const own = Math.abs(fraction ? value * 100 : value), text = formatNumber(own);
  return `${value < 0 && text !== "0" ? MINUS : ""}${/^\d+(\.\d+)?$/.test(text) ? Number(text).toLocaleString("en-US", {maximumFractionDigits: 10}) : text}${fraction ? "%" : ""}`;
}
const signed = (value: number, text: string) => value > 0 ? `+${text}` : value < 0 ? `${MINUS}${text}` : text;
/** A change in percent or in points: whole numbers from ten on, else one digit behind the point. */
const rounded = (value: number) => {const own = Math.abs(value), text = own >= 10 ? Math.round(own).toLocaleString("en-US") : own.toFixed(1).replace(/\.0$/, "");return signed(text === "0" ? 0 : value, text);};
const percent = (value: number) => `${rounded(value)}%`;

type Difference = Live["comparisons"][number];
/** How a difference is written: in percent of the mean it is compared with, in points for a proportion, else as it is. */
function change(row: Pick<Difference, "mean_a" | "mean_b" | "percent_change"> & Partial<Difference>, fraction: boolean): string {
  const estimate = row.estimate ?? row.mean_a - row.mean_b;
  const write = row.percent_change != null ? (value: number) => percent(100 * value / row.mean_b)
    : fraction ? (value: number) => rounded(100 * value) : (value: number) => signed(value, amount(Math.abs(value)));
  const middle = row.percent_change != null ? percent(row.percent_change) : `${write(estimate)}${fraction ? " ポイント" : ""}`;
  return row.ci_low == null || row.ci_high == null ? middle : `${middle}、95% 信頼区間 ${write(row.ci_low)}〜${write(row.ci_high)}`;
}

/** What the brightness of a figure is, beside its title: above the background of every image, or as it was recorded. */
export function basisOf({brightness, images}: Live): string | null {
  if (!brightness) return null;
  const without = brightness.without_background.length;
  return brightness.basis === "above_background" ? "背景を引いた値" : `記録のままの値${without && without < images.length ? `（背景を決められない画像 ${without} 枚）` : ""}`;
}

const list = (names: readonly string[], most = 3) => names.length > most ? `${names.slice(0, most).join("、")} ほか ${names.length - most} つ` : names.join("、");

/** `n = 3`, or the smallest and the largest where the groups differ. */
function numberOf(live: Live): string {
  const own = live.counts.map(row => row.experimental_units).filter(count => count > 0), low = Math.min(...own), high = Math.max(...own);
  return own.length ? `n = ${low === high ? low : `${low}〜${high}`}` : "n = 0";
}

export function wordsOf(live: Live, {loose = [], runless = [], unmeasured = [], otherwise = []}: Missing = {}): FigureWords {
  const {metric} = live.spec.selection, fraction = isFractionMetric(metric), perImage = live.spec.selection.source === "field-summary", animal = live.spec.unit === "animal";
  const rows = live.comparisons, means = live.means, groups = live.spec.conditions.filter(name => means.some(({condition}) => condition === name));
  const one = animal ? "個体" : "回の実験", times = animal ? "匹" : "回";
  let headline = "", against: string | null = null, changes: Change[] = [];
  if (rows.length === 1 && groups.length === 2) {
    const row = rows[0];
    headline = `平均 ${amount(row.mean_b, fraction)} → ${amount(row.mean_a, fraction)}（${change(row, fraction)}）、${formatP(row.p_value)}`;
  } else if (rows.length) {
    if (live.omnibus) headline = `群の間の差：${formatP(live.omnibus.p_value)}`;
    against = new Set(rows.map(row => row.group_b)).size === 1 ? rows[0].group_b : null;
    changes = rows.map(row => ({name: against === null ? `${row.group_b} → ${row.group_a}` : row.group_a, text: change({...row, ci_low: null, ci_high: null}, fraction), p: formatP(row.p_holm)}));
  } else if (live.changes.length && live.spec.contrasts?.length && groups.length > 2) {
    // The pairs that were chosen, without a p value.
    against = new Set(live.changes.map(row => row.group_b)).size === 1 ? live.changes[0].group_b : null;
    changes = live.changes.map(row => ({name: against === null ? `${row.group_b} → ${row.group_a}` : row.group_a, text: change(row, fraction), p: null}));
  } else if (groups.length === 2) {
    // The control may have no value yet, or none at all.
    const control = groups.find(name => name === live.spec.control) ?? groups[0], other = groups.find(name => name !== control)!, of = (name: string) => means.find(({condition}) => condition === name)!.mean;
    const own = live.changes.find(row => row.group_a === other && row.group_b === control);
    headline = `平均 ${amount(of(control), fraction)} → ${amount(of(other), fraction)}${own ? `（${change(own, fraction)}）` : ""}`;
  } else if (live.omnibus) headline = `群の間の差：${formatP(live.omnibus.p_value)}`;

  const value = metric === "positive_fraction" ? "陽性の割合" : "平均";
  const points = `大きい点：1 ${one}の${value}（${numberOf(live)}）。小さい点：${perImage ? "画像 1 枚" : `${SMALL[live.spec.selection.region_set_id ?? "nuclei"] ?? "領域"} 1 個`}`;

  const lines: Line[] = [], of = (names: readonly string[]) => names.length && names.length < groups.length - 1 ? `${list(names)}：` : "";
  const say = (text: string, action: Line["action"] = null, images: readonly string[] = []) => lines.push({text, action, images});
  /** The runs that a line speaks of, unless it speaks of all. */
  const every = new Set(live.units.map(({unit}) => unit)).size, runs = (units: readonly string[]) => units.length && units.length < every ? `${list(units)}：` : "";
  /** These groups were taken in another way than some of the others, and between those there is no p value. A group may have one all
   * the same, with those that were taken like it. */
  const tested = new Set(rows.flatMap(row => [row.group_a, row.group_b])), apart = (names: readonly string[], what: string, so = "") => {
    const without = names.filter(name => !tested.has(name)), others = names.filter(name => tested.has(name));
    if (without.length || !names.length) say(`${of(without) ? `${of(without)}ほかの群と` : "群の間で"}${what}が違${so ? `い、${so}` : "う"}（p 値なし）`);
    if (others.length) say(`${list(others)}：${what}が違う群がある（その群とは比べない）`);
  };
  if (!rows.length && live.p_value.reason === "none_chosen") say("比べる組を選ぶと p 値が出る");
  if (unmeasured.length) say(`輪郭を検出できなかった画像 ${unmeasured.length} 枚は、入っていない`, "failed", unmeasured);
  if (otherwise.length) say(`ほかと違う設定で検出した画像 ${otherwise.length} 枚は、入っていない`, "again", otherwise);
  if (loose.length) say(`群の分からない画像 ${loose.length} 枚は、入っていない`, "divide", loose);
  for (const note of live.notes) {
    const conditions = note.conditions ?? [], units = note.units ?? [];
    if (note.code === "one_unit") say(animal ? "1 匹ずつなので、p 値は出していない" : "1 回の実験とみて、p 値は出していない。何回かの実験なら、画像を選んで回ごとに分ける", "divide", live.images);
    else if (note.code === "units_needed") say(`${conditions.length < groups.length ? `${list(conditions)}：` : ""}あと ${note.needed ?? 1} ${times}で p 値が出る`, live.p_value.from_two ? "two" : null);
    else if (note.code === "one_population") say(`${units.length ? `${list(units)}：` : ""}核の明るさが、陽性と陰性の 2 つに分かれない${note.limit_from === "other_units" ? `。境目は、ほかの${animal ? "個体" : "回"}に合わせた` : note.limit_from === "control" ? "。境目は、一次抗体のない対照に合わせた" : ""}`);
    else if (note.code === "settings_differ_in_units") {
      const without = live.without_other_settings, own = without?.changes.length === 1 ? `。外すと ${change(without.changes[0], fraction)}` : "";
      say(`${runs(units)}群で撮影の設定が違う（白抜き）${own}`, without ? "others" : null, without ? imagesOf(live, without.units) : []);
    } else if (note.code === "exported_pictures") say(`書き出した画像${note.fields && note.fields < live.images.length ? `（${note.fields} 枚）` : ""}なので、明るさは画像ごとに変えられているかもしれない。顕微鏡のファイルで測り直すと確かめられる`);
    else if (note.code === "exposure_differs") say(`${runs(units) || "画像によって"}露光が違う${live.brightness?.exposure_ms ? `（${amount(live.brightness.exposure_ms)} ms にそろえた）` : ""}`);
    else if (note.code === "settings_differ") apart(conditions, "撮影の設定", "差がそのせいかもしれない");
    else if (note.code === "settings_differ_in_part") say(`${of(conditions)}一部の画像だけ、撮影の設定が違う`);
    else if (note.code === "storage_differs") apart(conditions, "値の型（8-bit と 16-bit など）", "明るさを比べられない");
    else if (note.code === "not_recorded") say(`${list(conditions)}：撮り方の記録がファイルにないので、ほかの群と同じかは分からない`);
    else if (note.code === "days_differ") say(`${of(conditions)}比べる群とは別の日に撮っている`);
    else if (note.code === "pixel_sizes_differ" || note.code === "pixel_sizes_differ_in_part") {
      const size = perImage ? "写っている広さ" : "画素の大きさ";
      if (note.code === "pixel_sizes_differ") apart(conditions, size); else say(`${of(conditions)}一部の画像だけ、${size}が違う`);
    }
    else if (note.code === "without_pixel_size") say(`画素の大きさが分からない画像 ${note.fields ?? 0} 枚は、入っていない`);
    else if (note.code === "images_without_unit") say(`${animal ? "どの個体か" : "実験回の"}分からない画像 ${note.fields ?? 0} 枚は、入っていない`, "divide", runless);
    else if (note.code === "groups_not_tested") say(`p 値のない群：${list(conditions)}（${times}数が足りない）`);
    else if (note.code === "no_variation") say(`${of(conditions)}どの${animal ? "個体" : "回"}も値か変化が同じなので、p 値は出ない`);
    else if (note.code === "units_not_compared") say(`${list(units)}（${list(conditions)}）：比べる群の値が同じ${animal ? "個体" : "回"}にないので、平均と n に入れていない（薄い点）`);
    else if (note.code === "units_without_value") say(`${list(units)}（${list(conditions)}）：測れたものがない`);
  }
  // A difference is that of the values that it compares; the lines of the figure hold those of the other pairs, too.
  const line = new Map(means.map(row => [row.condition, row.mean])), drawn = (row: Difference): Difference => {
    const mean_a = line.get(row.group_a) ?? row.mean_a, mean_b = line.get(row.group_b) ?? row.mean_b;
    return {...row, mean_a, mean_b, estimate: mean_a - mean_b, percent_change: row.percent_change == null ? null : 100 * (mean_a - mean_b) / mean_b, ci_low: null, ci_high: null};
  };
  if (changes.length && rows.some(row => row.estimate !== null && change({...row, ci_low: null, ci_high: null}, fraction) !== change(drawn(row), fraction)))
    say(`差は、両方の群がある${animal ? "個体" : "回"}の中の差`);
  return {headline, against, changes, points, lines: lines.slice(0, 2), more: lines.slice(2)};
}
const SMALL: Record<string, string> = {nuclei: "核", nucleoli: "核小体", nucleoplasm: "核", cell: "細胞"};
