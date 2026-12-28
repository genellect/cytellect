import {describe, expect, it} from "vitest";
import {liveOf, type Cells} from "./live-fixture";
import {amount, basisOf, leftOut, wordsOf, type Missing} from "./words";
import type {Live} from "./figure";

const cells = (values: Record<string, number[]>): Cells => Object.fromEntries(Object.entries(values).map(([group, runs]) => [group, Object.fromEntries(runs.map((value, index) => [`Rep${index + 1}`, {[`${group}${index}`]: [value]}]))]));
const note = (code: Live["notes"][number]["code"], more: Partial<Live["notes"][number]> = {}) => ({code, conditions: [], units: [], needed: null, fields: null, ...more});
const two = cells({Untreated: [1400, 1420, 1440], ActD: [1740, 1760, 1780]});

describe("what came out", () => {
  it("says both means, the change and the p value for two groups", () => {
    expect(wordsOf(liveOf(two, {matched: true, control: "Untreated", more: {}})).headline).toBe("平均 1,420 → 1,760（+24%、95% 信頼区間 +23%〜+25%）、p = 0.01");
    const live = liveOf(two, {matched: true, control: "Untreated"});
    live.comparisons[0] = {...live.comparisons[0], change: {kind: "percent", value: 23.94, low: -79, high: 127}, p_value: .4312};
    expect(wordsOf(live).headline).toBe("平均 1,420 → 1,760（+24%、95% 信頼区間 −79%〜+127%）、p = 0.43");
  });
  it("leaves the interval out for a test of ranks", () => {
    const live = liveOf(two, {control: "Untreated"});
    live.comparisons[0] = {...live.comparisons[0], change: {kind: "percent", value: 23.94}};
    expect(wordsOf(live).headline).toBe("平均 1,420 → 1,760（+24%）、p = 0.01");
  });
  it("says a proportion in percent and its change in points", () => {
    const live = liveOf(cells({DMSO: [.4, .42, .38], drug: [.1, .12, .08]}), {matched: true, control: "DMSO"});
    live.spec = {...live.spec, selection: {source: "field-summary", region_set_id: "nuclei", metric: "positive_fraction"} as unknown as Live["spec"]["selection"]};
    live.comparisons[0] = {...live.comparisons[0], change: {kind: "points", value: -30, low: -35, high: -25}};
    const words = wordsOf(live);
    expect(words.headline).toBe("平均 40% → 10%（−30 ポイント、95% 信頼区間 −35〜−25）、p = 0.01");
    expect(words.points).toBe("大きい点：1 回の実験の陽性の割合（n = 3）。小さい点：画像 1 枚");
  });
  it("says a large change as how many times, a difference near zero in its unit, and none where the values cannot be compared", () => {
    const live = liveOf(two, {control: "Untreated"}), said = (change: Live["changes"][number]["change"]) => wordsOf({...live, comparisons: [{...live.comparisons[0], change}]}).headline;
    expect(said({kind: "times", value: 2.914, low: 1.41, high: 6.02})).toBe("平均 1,420 → 1,760（2.91 倍、95% 信頼区間 1.41〜6.02 倍）、p = 0.01");
    expect(said({kind: "plain", value: -12.5, low: -20, high: -5})).toBe("平均 1,420 → 1,760（−12.5、95% 信頼区間 −20〜−5）、p = 0.01");
    const apart = {...live, comparisons: [], changes: [{...live.changes[0], change: null}], notes: [note("settings_differ", {conditions: ["ActD"]})]};
    expect(wordsOf(apart)).toMatchObject({headline: "平均 1,420 → 1,760", lines: [{text: "差が、撮影の設定によるかもしれない（p 値なし）"}]});
  });
  it("compares several groups with the control, one by one", () => {
    const words = wordsOf(liveOf(cells({DMSO: [100, 100, 100], A: [124, 124, 124], B: [94, 94, 94]}), {matched: true, control: "DMSO"}));
    expect(words).toMatchObject({headline: "群の間の差：p = 0.004", against: "DMSO", changes: [{name: "A", text: "+24%", p: "p = 0.01"}, {name: "B", text: "−6%", p: "p = 0.02"}]});
  });
  it("names the groups that are tested together where others are shown, and gives every difference its size, with the reason for no p value once beside them", () => {
    const four = {DMSO: [100, 100], "0.1uM": [113, 113, 113], "1uM": [92, 92, 92], "10uM": [2, 2, 2]}, live = liveOf(cells(four), {matched: true, control: "DMSO"});
    const lacks = (names: string[], units = 2) => ({left_out: names.map(condition => ({condition, units, needed: 3 - units})), notes: [note("groups_not_tested", {conditions: names})]});
    const omnibus = {method: "block ANOVA", p_value: .03, conditions: ["0.1uM", "1uM", "10uM"]}, words = wordsOf({...live, ...lacks(["DMSO"]), comparisons: [], omnibus});
    expect(words).toMatchObject({headline: "0.1uM・1uM・10uM の間の差：p = 0.03", against: "DMSO", untested: "DMSO は 2 回なので p 値なし",
      changes: [{name: "0.1uM", text: "+13%", p: null}, {name: "1uM", text: "−8%", p: null}, {name: "10uM", text: "−98%", p: null}], lines: [], more: []});
    // One treated group alone lacks runs: the reason stands in its row.
    const one = wordsOf({...live, ...lacks(["1uM"], 1), comparisons: live.comparisons.filter(row => row.group_a !== "1uM"), omnibus: {...omnibus, conditions: ["DMSO", "0.1uM", "10uM"]}});
    expect(one).toMatchObject({headline: "DMSO・0.1uM・10uM の間の差：p = 0.03", untested: null, changes: [{p: "p = 0.01"}, {name: "1uM", text: "−8%", p: "1uM は 1 回なので p 値なし"}, {p: "p = 0.03"}], lines: []});
    // Nothing is tested: the sizes are there all the same.
    const all = wordsOf({...live, ...lacks(Object.keys(four)), notes: [note("units_needed", {conditions: Object.keys(four), needed: 1})], comparisons: [], omnibus: null});
    expect(all).toMatchObject({headline: "", untested: "どの群も 2 回なので p 値なし", lines: [{text: "あと 1 回で p 値が出る"}]});
    // A single run of everything is said in its own line.
    expect(wordsOf({...live, ...lacks(Object.keys(four), 1), notes: [note("one_unit")], comparisons: [], omnibus: null})).toMatchObject({untested: null, changes: [{p: null}, {p: null}, {p: null}], lines: [{action: "divide"}]});
    const many = liveOf(cells(Object.fromEntries(["DMSO", "a", "b", "c", "d", "e"].map((name, index) => [name, [index + 1, index + 1, index + 1]]))), {control: "DMSO"});
    expect(wordsOf({...many, omnibus: {...omnibus, conditions: ["a", "b", "c", "d", "e"]}}).headline).toBe("DMSO を除く群の間の差：p = 0.03");
  });
  it("names both groups when they are not all compared with one", () => {
    const live = liveOf(cells({a: [1, 1, 1], b: [2, 2, 2], c: [3, 3, 3]}), {control: "a"});
    live.changes[1] = live.comparisons[1] = {...live.comparisons[1], group_b: "b", mean_b: 2, change: {kind: "percent", value: 50}};
    expect(wordsOf(live)).toMatchObject({against: null, changes: [{name: "a → b"}, {name: "b → c", text: "+50%"}]});
  });
  it("says the change also without a test, and nothing for one group", () => {
    expect(wordsOf(liveOf(two, {control: "Untreated", tested: false})).headline).toBe("平均 1,420 → 1,760（+24%）");
    expect(wordsOf(liveOf(cells({WT: [1, 2, 3]}), {tested: false}))).toMatchObject({headline: "", changes: [], points: "大きい点：1 回の実験の平均（n = 3）。小さい点：核 1 個"});
  });
  it("says n for animals, and from the smallest to the largest group", () => {
    const live = liveOf(cells({WT: [1, 2, 3, 4], KO: [1, 2, 3]}), {});
    live.spec = {...live.spec, unit: "animal"};
    expect(wordsOf(live).points).toBe("大きい点：1 個体の平均（n = 3〜4）。小さい点：核 1 個");
  });
});

describe("the lines beside the figure", () => {
  const untested = (notes: Live["notes"], more: Partial<Live> = {}, missing: Missing = {}) => wordsOf(liveOf(two, {control: "Untreated", tested: false, more: {notes, ...more}}), missing), all = ["Untreated0", "Untreated1", "Untreated2", "ActD0", "ActD1", "ActD2"];
  it("says why there is no p value and what can be done", () => {
    expect(untested([note("one_unit")]).lines).toEqual([{text: "1 回の実験とみて、p 値は出していない。何回かの実験なら、画像を選んで回ごとに分ける", action: "divide", images: all}]);
    expect(untested([note("units_needed", {conditions: ["Untreated", "ActD"], needed: 1})], {p_value: {shown: false, reason: "units_needed", from_two: true}}).lines).toEqual([{text: "あと 1 回で p 値が出る", action: "two", images: []}]);
    expect(untested([note("units_needed", {conditions: ["ActD"], needed: 2})]).lines).toEqual([{text: "ActD：あと 2 回で p 値が出る", action: null, images: []}]);
    expect(untested([note("settings_differ", {conditions: ["ActD"]})]).lines[0].text).toBe("差が、撮影の設定によるかもしれない（p 値なし）");
    expect(untested([note("storage_differs", {conditions: ["ActD"]})]).lines[0].text).toBe("画像の数値の形式が違うので、明るさは比べられない（p 値なし）");
  });
  it("says which groups are not compared with some of the others, although they have a p value", () => {
    const four = liveOf(cells({DMSO: [1, 2, 3], A: [2, 3, 4], B: [3, 4, 5], C: [4, 5, 6]}), {control: "DMSO"}), notes = [note("settings_differ", {conditions: ["B", "C"]})];
    const lines = (rows: Live["comparisons"]) => wordsOf({...four, comparisons: rows, notes}).lines.map(({text}) => text);
    expect(lines(four.comparisons)).toEqual(["B、C：撮影の設定が違う群がある（その群とは比べない）"]);
    expect(lines(four.comparisons.slice(0, 2))).toEqual(["C：差が、撮影の設定によるかもしれない（p 値なし）", "B：撮影の設定が違う群がある（その群とは比べない）"]);
    expect(lines(four.comparisons.slice(0, 1))).toEqual(["B、C：差が、撮影の設定によるかもしれない（p 値なし）"]);
    expect(wordsOf({...four, notes: [note("pixel_sizes_differ", {conditions: ["C"]})]}).lines[0].text).toBe("C：画素の大きさが違う群がある（その群とは比べない）");
  });
  it("says what to do where no pair was chosen, and nothing where all groups are tested together", () => {
    const none = liveOf(cells({a: [1, 2, 3], b: [2, 3, 4], c: [3, 4, 5]}), {chosen: [], tested: false, more: {p_value: {shown: false, reason: "none_chosen", from_two: false}}});
    expect(wordsOf(none)).toMatchObject({headline: "", changes: [], lines: [{text: "比べる組を選ぶと p 値が出る", action: null}]});
    expect(wordsOf({...none, omnibus: {method: "one-way ANOVA", p_value: .004, conditions: ["a", "b", "c"]}, p_value: {shown: true, reason: null, from_two: false}})).toMatchObject({headline: "群の間の差：p = 0.004", lines: []});
  });
  it("says once that a difference is that within the runs, where the lines of the figure stand otherwise", () => {
    const live = liveOf(cells({DMSO: [100, 100, 100], A: [124, 124, 124], B: [94, 94, 94]}), {matched: true, control: "DMSO"});
    expect(wordsOf(live).lines).toEqual([]);
    // Another pair rests on other runs, or the size is a mean of ratios: it is not that of the two lines.
    live.changes = live.comparisons = live.comparisons.map((row, index) => index ? row : {...row, change: {kind: "percent", value: 10}});
    expect(wordsOf(live)).toMatchObject({changes: [{name: "A", text: "+10%"}, {name: "B"}], lines: [{text: "差は、両方の群がある回の中で比べた値", action: null}]});
    live.spec = {...live.spec, unit: "animal"};
    expect(wordsOf(live).lines[0].text).toBe("差は、両方の群がある個体の中で比べた値");
    live.changes = live.comparisons = live.comparisons.map((row, index) => index ? row : {...row, through: ["B"]});
    expect(wordsOf(live).lines.map(({text}) => text)).toEqual(["DMSO と A：両方がある個体が足りないので、B を通して比べた"]);
  });
  it("names the group only where there are several to tell apart", () => {
    const live = liveOf(cells({DMSO: [1, 2, 3], A: [2, 3, 5], B: [3, 3, 4]}), {control: "DMSO"}), untested = (name: string) => ({comparisons: live.comparisons.filter(row => row.group_a !== name)});
    const three = (notes: Live["notes"], more: Partial<Live> = {}) => wordsOf({...live, notes, ...more}).lines[0].text;
    expect(three([note("settings_differ", {conditions: ["A"]})], untested("A"))).toBe("A：差が、撮影の設定によるかもしれない（p 値なし）");
    expect(three([note("settings_differ_in_part", {conditions: ["A"]})])).toBe("A：一部の画像だけ、撮影の設定が違う");
    expect(three([note("not_recorded", {conditions: ["A"]})])).toBe("A：撮り方の記録がファイルにないので、ほかの群と同じかは分からない");
    expect(three([note("days_differ", {conditions: ["A", "B"]})])).toBe("比べる群とは別の日に撮っている");
    expect(three([note("units_not_compared", {units: ["Rep4"], conditions: ["DMSO"]})])).toBe("Rep4（DMSO）：比べる群の値が同じ回にないので、平均と n に入れていない（薄い点）");
    expect(three([note("units_without_value", {units: ["Rep4"], conditions: ["B"]})])).toBe("Rep4（B）：測れたものがない");
    expect(three([note("pixel_sizes_differ", {conditions: ["B"]})], untested("B"))).toBe("B：画素の大きさが違うので、比べられない（p 値なし）");
    expect(three([note("pixel_sizes_differ_in_part", {conditions: ["B"]})])).toBe("B：一部の画像だけ、画素の大きさが違う");
  });
  it("shows two lines and keeps the others", () => {
    const words = wordsOf(liveOf(two, {more: {notes: [note("settings_differ_in_units", {units: ["Rep2"]}), note("without_pixel_size", {fields: 3}), note("groups_not_tested", {conditions: ["B"]})]}}), {loose: ["a", "b", "c", "d"]});
    expect(words.lines.map(({text}) => text)).toEqual(["群の分からない画像 4 枚は、入っていない", "Rep2：群で撮影の設定が違う（白抜き）"]);
    expect(words.more.map(({text}) => text)).toEqual(["画素の大きさが分からない画像 3 枚は、入っていない", "p 値のない群：B（回数が足りない）"]);
  });
  it("says what the other settings of a run make of the difference, and offers to leave it out", () => {
    const changes = [{group_a: "ActD", group_b: "Untreated", mean_a: 108, mean_b: 100, through: [], change: {kind: "percent" as const, value: 8, low: 2, high: 14}}];
    expect(wordsOf(liveOf(two, {control: "Untreated", more: {notes: [note("settings_differ_in_units", {units: ["Rep2"]})], without_other_settings: {units: ["Rep2"], changes}}})).lines)
      .toEqual([{text: "Rep2：群で撮影の設定が違う（白抜き）。外すと +8%", action: "others", images: ["Untreated1", "ActD1"]}]);
    const text = (own: Live["notes"][number], more: Partial<Live> = {}) => wordsOf(liveOf(two, {more: {notes: [own], ...more}})).lines[0].text;
    expect(text(note("exposure_differs", {units: ["Rep3"]}))).toBe("Rep3：露光が違う");
    // No run is known, or all are meant.
    expect(text(note("exposure_differs", {units: ["Rep1", "Rep2", "Rep3"]}))).toBe("画像によって露光が違う");
    const basis = (basis: "above_background" | "as_recorded", without_background: string[]) => basisOf({brightness: {basis, without_background, exposure_ms: null}, images: ["a", "b", "c"]} as unknown as Live);
    expect([basis("above_background", []), basis("as_recorded", ["b"]), basis("as_recorded", ["a", "b", "c"]), basisOf({brightness: null} as Live)])
      .toEqual(["背景を引いた値", "記録のままの値（背景を決められない画像 1 枚）", "記録のままの値", null]);
    expect(text(note("exposure_differs", {units: ["Rep3"]}), {brightness: {basis: "above_background", without_background: [], exposure_ms: 100}})).toBe("Rep3：露光が違う（100 ms にそろえた）");
  });
  it("says where the limit is from when the nuclei do not divide", () => {
    const text = (more: Partial<Live["notes"][number]>) => wordsOf(liveOf(two, {more: {notes: [note("one_population", more)]}})).lines[0].text;
    // Nothing is advised: a stain that is not in the nucleus divides them at no place of the limit.
    expect(text({limit_from: "negatives"})).toBe("核の明るさが、陽性と陰性の 2 つに分かれない");
    expect(text({units: ["Rep3"], limit_from: "other_units"})).toBe("Rep3：核の明るさが、陽性と陰性の 2 つに分かれない。境目は、ほかの回に合わせた");
  });
  it("never writes a code that this page does not know, and says once that there is no p value", () => {
    const newer = (...codes: string[]) => codes.map(code => note(code as Live["notes"][number]["code"]));
    expect(untested(newer("something_new", "something_else")).lines).toEqual([{text: "そのままでは比べられない（p 値なし。理由は図の説明）", action: null, images: []}]);
    expect(untested(newer("threshold_types_differ")).lines[0].text).toBe("しきい値を決めた画像と数値の形式が違うので、陽性は比べられない（p 値なし）");
    expect(wordsOf(liveOf(two, {control: "Untreated", more: {notes: newer("something_new")}})).lines[0].text).toBe("一部の画像は、そのままでは比べられない（理由は図の説明）");
  });
  it("has no mean for values on different scales: no line, the change within the experiments, and one sentence", () => {
    const live = liveOf(two, {control: "Untreated", matched: true}), none = {mean: null, mean_missing_reason: "values_on_different_scales" as const};
    const [first, second] = live.means, row = {mean_a: null, mean_b: null, mean_missing_reason: "values_on_different_scales" as const};
    const apart: Live = {...live, means: [{...first, ...none}, {...second, ...none}], changes: live.changes.map(own => ({...own, ...row})), comparisons: live.comparisons.map(own => ({...own, ...row}))};
    const words = wordsOf(apart), said = [...words.lines, ...words.more].map(({text}) => text);
    expect(words.headline).toMatch(/^差 [+−].*%、95% 信頼区間 .*、p = 0\.01$/);
    expect(said).toEqual(["画像どうしで明るさを比べられないので、平均の線はない", "差は、両方の群がある回の中で比べた値"]);
    expect(wordsOf({...apart, comparisons: [], changes: apart.changes.map(own => ({...own, change: null}))}).headline).toBe("");
    // One group alone: the other keeps its line.
    const one = wordsOf({...live, means: [first, {...second, ...none}], omnibus: null});
    expect([...one.lines, ...one.more].map(({text}) => text)).toContain(`${second.condition}：画像どうしで明るさを比べられないので、平均の線はない`);
  });
  it("has words for everything the API can say", () => {
    const codes = ["one_unit", "units_needed", "settings_differ", "settings_differ_in_units", "pixel_sizes_differ", "without_pixel_size", "images_without_unit", "groups_not_tested", "no_variation",
      "units_not_compared", "units_without_value", "storage_differs", "days_differ", "settings_differ_in_part", "pixel_sizes_differ_in_part", "not_recorded",
      "one_population", "exported_pictures", "exposure_differs", "threshold_types_differ", "nuclear_stains_differ"] as const;
    // Fails to compile when the API gets a further code.
    const complete: Record<Live["notes"][number]["code"], true> = Object.fromEntries(codes.map(code => [code, true])) as Record<(typeof codes)[number], true>;
    for (const code of Object.keys(complete) as Array<keyof typeof complete>) expect(untested([note(code)]).lines, code).toHaveLength(1);
  });
});

it("writes three digits with thousands apart", () => {
  expect([1420.4, 0, -12345, .1234, 1234567, .134].map(value => amount(value))).toEqual(["1,420", "0", "−12,300", "0.123", "1.23e+6", "0.134"]);
  expect([.134, 1, 0].map(value => amount(value, true))).toEqual(["13.4%", "100%", "0%"]);
});

it("names the images whose stain is another one, or missing", () => {
  const live = liveOf({A: {Rep1: {a: [1]}, Rep2: {b: [2]}}, B: {Rep1: {c: [3]}, Rep2: {d: [4]}}}, {more: {other_stains: [{channel_id: "c2", stain: "NPM1", field_ids: ["x"]}, {channel_id: "c2", stain: null, field_ids: ["y", "z"]}, {channel_id: "c2", stain: null, unnamed: true, field_ids: ["w"]}] as Live["other_stains"]}}), {lines, more} = wordsOf(live, {});
  expect([...lines, ...more].map(({text, images}) => [text, images])).toEqual([["NPM1 を染めた画像 1 枚は、入っていない", ["x"]], ["この染色がない画像 2 枚は、入っていない", ["y", "z"]], ["どの色がこの染色か分からない画像 1 枚は、入っていない", ["w"]]]);
});

it("names images that could not be measured before everything else, and every line has its own", () => {
  const live = liveOf({A: {Rep1: {a: [1]}, Rep2: {b: [2]}}, B: {Rep1: {c: [3]}, Rep2: {d: [4]}}}, {more: {notes: [note("images_without_unit", {fields: 2}), note("one_unit")]}});
  const {lines, more} = wordsOf(live, {loose: ["x"], runless: ["e", "f"], unmeasured: ["g", "h"], otherwise: ["i", "j", "k"]});
  expect(lines).toEqual([{text: "輪郭を検出できなかった画像 2 枚は、入っていない", action: "failed", images: ["g", "h"]}, {text: "ほかと違う設定で検出した画像 3 枚は、入っていない", action: "again", images: ["i", "j", "k"]}]);
  expect(more.map(({text, images}) => [text.slice(0, 11), images])).toEqual([["群の分からない画像 1", ["x"]], ["実験回の分からない画像", ["e", "f"]], ["1 回の実験とみて、p", ["a", "b", "c", "d"]]]);
});

describe("what was left out", () => {
  const runs: Record<string, string | null> = {a: "0512", b: "0512", c: "0519", d: "0519", e: "0602", f: null}, told = (out: string[], used: string[]) => leftOut(out, used, id => runs[id], id => `image ${id}`);
  it("names the runs that are out as a whole, one or two images by their names, and the runs of more", () => {
    expect(told(["c", "d"], ["a", "b", "e"])).toBe("外した画像 2 枚（0519）");
    expect(told(["c"], ["a", "b", "d"])).toBe("外した画像 1 枚（image c）");
    expect(told(["a", "c", "e"], ["b", "d"])).toBe("外した画像 3 枚（0512、0519、0602）");
    expect(told(["a", "c", "f"], ["b"])).toBe("外した画像 3 枚");
  });
});
