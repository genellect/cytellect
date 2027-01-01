import {formatNumber, formatP, isFractionMetric} from "../result-summary";
import {imagesOf, type Live} from "./figure";

/** The words beside the figure (docs/drafts/researcher-flow/plan.md §3 and §4.2): what came out in one sentence, what the
 * points are, and at most two lines about what the researcher may want to know or change. Every number is the API's. */
export interface Change {name: string; text: string; p: string | null}
export interface Line {
  text: string;
  /** What can be done about it, beside the line: divide the images into runs, show the p value of two runs, or see the
   * images that could not be measured, leave the runs out whose groups were taken with other settings, or detect the images
   * again that were detected with other settings. */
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
  /** Why none of them has a p value, where one reason holds for all: 「DMSO は 2 回なので p 値なし」. */
  untested: string | null;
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

type Difference = Live["changes"][number];
type Size = NonNullable<Difference["change"]>;
const SIZES: Record<Size["kind"], {write: (value: number) => string; unit: string}> = {
  percent: {write: percent, unit: ""}, times: {write: amount, unit: " 倍"}, points: {write: rounded, unit: " ポイント"}, plain: {write: value => signed(value, amount(Math.abs(value))), unit: ""}};
/** How a difference is read, in the way that the comparison says; with its interval where it has one. Null where the images were
 * taken so differently that the values cannot be compared. */
function change({change: size}: Pick<Difference, "change">, interval = true): string | null {
  if (!size) return null;
  const {write, unit} = SIZES[size.kind], middle = `${write(size.value)}${unit}`;
  return !interval || size.low == null || size.high == null ? middle : `${middle}、95% 信頼区間 ${write(size.low)}〜${write(size.high)}${size.kind === "times" ? unit : ""}`;
}
/** The words for what the comparison can say about the images in one line. A code that this page does not know yet is no word for
 * a biologist: it gets the line that is true of all of them, and the legend has the reason. */
const APART: Record<string, string> = {settings_differ: "差が、撮影の設定によるかもしれない", storage_differs: "画像の数値の形式が違うので、明るさは比べられない",
  nuclear_stains_differ: "核の染色が違うので、明るさは比べられない",
  threshold_types_differ: "しきい値を決めた画像と数値の形式が違うので、陽性は比べられない"};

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
  const inBrackets = (text: string | null) => text ? `（${text}）` : "";
  const one = animal ? "個体" : "回の実験", times = animal ? "匹" : "回", each = animal ? "個体" : "回";
  /** Both means with the change. Values on different scales have no mean: then the change within the experiments alone, where there is one. */
  const between = (from: number | null, to: number | null, size: string | null) => from === null || to === null ? size ? `差 ${size}` : ""
    : `平均 ${amount(from, fraction)} → ${amount(to, fraction)}${inBrackets(size)}`;
  /** The groups that have too few runs for a p value, with their number. */
  const few = new Map(live.left_out.map(row => [row.condition, row.units])), told = new Set<string>();
  const why = (names: readonly string[]) => {for (const name of names) told.add(name);return `${list(names)} は ${[...new Set(names.map(name => few.get(name)))].join("、")} ${times}なので p 値なし`;};
  let headline = "", against: string | null = null, changes: Change[] = [], untested: string | null = null, shown: readonly Difference[] = rows;
  if (rows.length === 1 && groups.length === 2) {
    const row = rows[0];
    headline = `${between(row.mean_b, row.mean_a, change(row))}、${formatP(row.p_value)}`;
  } else if (groups.length === 2) {
    // The control may have no value yet, or none at all.
    const control = groups.find(name => name === live.spec.control) ?? groups[0], other = groups.find(name => name !== control)!, of = (name: string) => means.find(({condition}) => condition === name)!.mean;
    const own = live.changes.find(row => row.group_a === other && row.group_b === control);
    headline = between(of(control), of(other), own ? change(own) : null);
  } else {
    if (live.omnibus) {
      // The groups that it compares, unless these are all that are shown.
      const own = groups.filter(name => live.omnibus!.conditions.includes(name)), out = groups.filter(name => !own.includes(name));
      headline = `${!out.length ? "群" : own.length <= 4 ? `${own.join("・")} ` : `${list(out)} を除く群`}の間の差：${formatP(live.omnibus.p_value)}`;
    }
    // Every wanted difference has its size, also where there is no p value: the reason stands beside it.
    shown = live.changes;
    against = shown.length && new Set(shown.map(row => row.group_b)).size === 1 ? shown[0].group_b : null;
    const missing = new Map(shown.filter(row => !rows.some(own => own.group_a === row.group_a && own.group_b === row.group_b)).map(row => [row, [row.group_b, row.group_a].filter(name => few.has(name))]));
    const lone = live.notes.some(({code}) => code === "one_unit"), causes = [...missing.values()], common = causes.length && !lone ? causes[0].filter(name => causes.every(names => names.includes(name))) : [];
    if (missing.size === shown.length && common.length) untested = groups.every(name => few.has(name)) && new Set(few.values()).size === 1 ? `どの群も ${few.get(common[0])} ${times}なので p 値なし` : why(common);
    changes = shown.map(row => {
      const tested = rows.find(own => own.group_a === row.group_a && own.group_b === row.group_b), names = missing.get(row) ?? [];
      return {name: against === null ? `${row.group_b} → ${row.group_a}` : row.group_a, text: change(row, false) ?? "",
        p: tested ? formatP(tested.p_holm) : untested || lone ? null : names.length ? why(names) : rows.length ? "p 値なし" : null};
    });
  }

  const value = metric === "positive_fraction" ? "陽性の割合" : "平均";
  const points = `大きい点：1 ${one}の${value}（${numberOf(live)}）。小さい点：${perImage ? "画像 1 枚" : `${SMALL[live.spec.selection.region_set_id ?? "nuclei"] ?? "領域"} 1 個`}`;

  const lines: Line[] = [], of = (names: readonly string[]) => names.length && names.length < groups.length - 1 ? `${list(names)}：` : "";
  const say = (text: string, action: Line["action"] = null, images: readonly string[] = []) => lines.push({text, action, images});
  /** The runs that a line speaks of, unless it speaks of all. */
  const every = new Set(live.units.map(({unit}) => unit)).size, runs = (units: readonly string[]) => units.length && units.length < every ? `${list(units)}：` : "";
  /** These groups were taken in another way than some of the others, and between those there is no p value. A group may have one all
   * the same, with those that were taken like it: ``what`` differs. ``so``: what that means where there is none. */
  const tested = new Set(rows.flatMap(row => [row.group_a, row.group_b])), apart = (names: readonly string[], what: string, so: string) => {
    const without = names.filter(name => !tested.has(name)), others = names.filter(name => tested.has(name));
    if (without.length || !names.length) say(`${of(without)}${so}（p 値なし）`);
    if (others.length) say(`${list(others)}：${what}が違う群がある（その群とは比べない）`);
  };
  if (!rows.length && live.p_value.reason === "none_chosen") say("比べる組を選ぶと p 値が出る");
  if (unmeasured.length) say(`輪郭を検出できなかった画像 ${unmeasured.length} 枚は、入っていない`, "failed", unmeasured);
  if (otherwise.length) say(`ほかと違う設定で検出した画像 ${otherwise.length} 枚は、入っていない`, "again", otherwise);
  if (loose.length) say(`群の分からない画像 ${loose.length} 枚は、入っていない`, "divide", loose);
  // One stain is compared: images that have another one in its place are told, and not mixed in.
  for (const {stain, unnamed, field_ids: own} of live.other_stains) say(`${stain ? `${stain} を染めた画像` : unnamed ? "どの色がこの染色か分からない画像" : "この染色がない画像"} ${own.length} 枚は、入っていない`, "failed", own);
  let unknown: string | null = null;
  for (const note of live.notes) {
    const conditions = note.conditions ?? [], units = note.units ?? [];
    if (note.code === "one_unit") say(animal ? "1 匹ずつなので、p 値は出していない" : "1 回の実験とみて、p 値は出していない。何回かの実験なら、画像を選んで回ごとに分ける", "divide", live.images);
    else if (note.code === "units_needed") say(`${conditions.length < groups.length ? `${list(conditions)}：` : ""}あと ${note.needed ?? 1} ${times}で p 値が出る`, live.p_value.from_two ? "two" : null);
    else if (note.code === "one_population") say(`${units.length ? `${list(units)}：` : ""}核の明るさが、陽性と陰性の 2 つに分かれない${note.limit_from === "other_units" ? `。境目は、ほかの${animal ? "個体" : "回"}に合わせた` : note.limit_from === "control" ? "。境目は、一次抗体のない対照に合わせた" : ""}`);
    else if (note.code === "settings_differ_in_units") {
      const without = live.without_other_settings, own = without?.changes.length === 1 ? change(without.changes[0], false) : null;
      say(`${runs(units)}群で撮影の設定が違う（白抜き）${own ? `。外すと ${own}` : ""}`, without ? "others" : null, without ? imagesOf(live, without.units) : []);
    }
    else if (note.code === "exported_pictures") say(`書き出した画像${note.fields && note.fields < live.images.length ? `（${note.fields} 枚）` : ""}なので、明るさは画像ごとに変えられているかもしれない。顕微鏡のファイルで測り直すと確かめられる`);
    else if (note.code === "exposure_differs") say(`${runs(units) || "画像によって"}露光が違う${live.brightness?.exposure_ms ? `（${amount(live.brightness.exposure_ms)} ms にそろえた）` : ""}`);
    else if (note.code === "settings_differ") apart(conditions, "撮影の設定", APART[note.code]);
    else if (note.code === "settings_differ_in_part") say(`${of(conditions)}一部の画像だけ、撮影の設定が違う`);
    else if (note.code === "storage_differs") apart(conditions, "数値の形式", APART[note.code]);
    else if (note.code === "nuclear_stains_differ") apart(conditions, "核の染色", APART[note.code]);
    else if (note.code === "threshold_types_differ") apart(conditions, "しきい値を決めた画像と数値の形式", APART[note.code]);
    else if (note.code === "not_recorded") say(`${list(conditions)}：撮り方の記録がファイルにないので、ほかの群と同じかは分からない`);
    else if (note.code === "days_differ") say(`${of(conditions)}比べる群とは別の日に撮っている`);
    else if (note.code === "pixel_sizes_differ" || note.code === "pixel_sizes_differ_in_part") {
      const size = perImage ? "写っている広さ" : "画素の大きさ";
      if (note.code === "pixel_sizes_differ") apart(conditions, size, `${size}が違うので、比べられない`); else say(`${of(conditions)}一部の画像だけ、${size}が違う`);
    }
    else if (note.code === "without_pixel_size") say(`画素の大きさが分からない画像 ${note.fields ?? 0} 枚は、入っていない`);
    else if (note.code === "images_without_unit") say(`${animal ? "どの個体か" : "実験回の"}分からない画像 ${note.fields ?? 0} 枚は、入っていない`, "divide", runless);
    else if (note.code === "groups_not_tested") {const others = conditions.filter(name => !told.has(name));if (others.length || !conditions.length) say(`p 値のない群：${list(others)}（${times}数が足りない）`);}
    else if (note.code === "no_variation") say(`${of(conditions)}どの${animal ? "個体" : "回"}も値か変化が同じなので、p 値は出ない`);
    else if (note.code === "units_not_compared") say(`${list(units)}（${list(conditions)}）：比べる群の値が同じ${animal ? "個体" : "回"}にないので、平均と n に入れていない（薄い点）`);
    else if (note.code === "units_without_value") say(`${list(units)}（${list(conditions)}）：測れたものがない`);
    else unknown = note.code;
  }
  if (unknown) say(APART[unknown] ? `${APART[unknown]}（p 値なし）` : rows.length ? "一部の画像は、そのままでは比べられない（理由は図の説明）" : "そのままでは比べられない（p 値なし。理由は図の説明）");
  const lineless = means.filter(row => row.mean === null).map(row => row.condition);
  if (lineless.length) say(`${lineless.length < groups.length ? `${list(lineless)}：` : ""}画像どうしで明るさを比べられないので、平均の線はない`);
  for (const row of live.changes.filter(row => row.through.length)) say(`${row.group_b} と ${row.group_a}：両方がある${each}が足りないので、${list(row.through)} を通して比べた`);
  // The size of a difference is that within the runs, or of a mean of ratios: where it does not follow from the two means that are
  // written beside it or drawn, one line says so.
  const line = new Map(means.map(row => [row.condition, row.mean])), read = (row: Difference): Difference => {
    const kind = row.change?.kind, a = line.get(row.group_a) ?? row.mean_a, b = line.get(row.group_b) ?? row.mean_b;
    if (a === null || b === null) return row;
    return {...row, change: kind ? {kind, value: kind === "percent" ? 100 * (a / b - 1) : kind === "times" ? a / b : kind === "points" ? 100 * (a - b) : a - b} : null};
  };
  if ((changes.length || rows.length === 1) && shown.some(row => !row.through.length && row.change && change(row, false) !== change(read(row))))
    say(live.spec.design?.kind === "paired" ? `差は、両方の群がある${each}の中で比べた値` : "差は、対数などの目盛りで比べた値");
  return {headline, against, changes, untested, points, lines: lines.slice(0, 2), more: lines.slice(2)};
}
const SMALL: Record<string, string> = {nuclei: "核", nucleoli: "核小体", nucleoplasm: "核", cell: "細胞"};
