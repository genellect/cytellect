/** The side of today's screen (flow-screen.mjs), without a browser: what it makes of the answers of the API and of the sentences that the
 * product writes. The list of the chosen files is tested where the product draws it (src/components/workspace/imports/import-yardsticks.test.ts). */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {resultAcquisition, settingsLine, withheldText} from "../src/lib/workspace/acquisition.ts";
import {NeverAtRest} from "./flow-shape.mjs";
import {HOME, deleted, figureOf, openScreen, linesOf} from "./flow-screen.mjs";

const TABLES = Object.fromEntries(["a", "b", "c", "d"].map((id, index) => [id, {region_set: {region_set_id: "nuclei", defining_channel_id: "ch0"}, rows: Array.from({length: index + 1}, (_, n) => [{region_id: `r${n}`}, {region_id: `r${n}`}]).flat()}]));
const row = (id, status = "selected") => ({field_id: id, status}), unit = (condition, name, ids, more = {}) => ({condition, experimental_unit: name, field_ids: ids, status: "selected", ...more});
const about = text => linesOf([text], {out: [], open: []})[0].about;

test("a figure stands only on what the ledger has selected", () => {
  const result = {metric: "mean", channel: {channel_id: "ch1"}, source_field_ledger: [row("a"), row("b", "excluded"), row("c"), row("d")], unit_ledger: [unit("WT", "1", ["a", "b"]), unit("KO", "1", ["c"], {pair: "p1"}), unit("KO", "2", ["d"], {status: "excluded"})]};
  assert.deepEqual(figureOf(result, TABLES, {all: ["a", "b", "c", "d"], out: []}, ["実験回が 2 回のため、p 値なし"]), {measure: "nuclear_mean", colour: "ch1", fields: ["a", "c"], nuclei: {a: {colour: "ch0", count: 1}, c: {colour: "ch0", count: 3}},
    units: [{group: "WT", unit: "1", paired: false, counted: true, fields: ["a"]}, {group: "KO", unit: "p1", paired: true, counted: true, fields: ["c"]}], beside: [{text: "実験回が 2 回のため、p 値なし", about: "n", count: 2, fields: null}]});
});

test("a result without runs of its own claims no groups, whatever the images know", () => {
  // A distribution: every image by itself, because the product refuses to compare the groups. The figure says neither groups nor n.
  const alone = {metric: "area_um2", selection: {by_field: [row("a"), row("b", "failed"), row("c")]}};
  const shown = figureOf(alone, TABLES, {all: ["a", "b", "c", "d"], out: []}, ["この染色はすべての比較に飽和した画素を含む群があるため、群間比較はできません。"]);
  assert.deepEqual([shown.units, shown.fields, shown.colour, shown.measure], [[], ["a", "c"], null, "nuclear_area"]);
  assert.deepEqual(shown.beside.map(({about: kind}) => kind), ["saturation"], "its sentence speaks of the saturated pixels, not of groups");
});

test("a sentence about images that are not in the figure names them where their number fits", () => {
  const lines = (texts, images) => linesOf(texts, images).map(({about: kind, count, fields}) => [kind, count, fields]);
  // 「検出した輪郭」 and 「測定が未完了」 are the images without a table; 「除外」 those the researcher left out. Together they are all of them.
  assert.deepEqual(lines(["検出した輪郭：2 視野", "1 視野の測定が未完了です。"], {out: [], open: ["a", "b", "c"]}), [["missing", 2, ["a", "b"]], ["missing", 1, ["c"]]]);
  assert.deepEqual(lines(["検出した輪郭：2 視野"], {out: [], open: ["a", "b", "c"]}), [["missing", 2, null]], "one of the three is spoken of by neither");
  assert.deepEqual(lines(["15 視野 · 除外 2", "検出した輪郭：1 視野"], {out: ["a", "b"], open: ["c"]}), [["missing", 2, ["a", "b"]], ["missing", 1, ["c"]]]);
  assert.deepEqual(lines(["15 視野 · 除外 1"], {out: ["a", "b"], open: []}), [["missing", 1, null]]);
});

test("the sentences of the product are known by what they speak of", () => {
  const where = ids => `ActD の ${ids.length} 視野`, difference = (item, first, second, sizes = [1, 2]) => ({item, channel_id: null, values: [{value: first, field_ids: Array(sizes[0]).fill("a")}, {value: second, field_ids: Array(sizes[1]).fill("b")}]});
  const settings = (state, differences = [], recorded = 3) => ({state, field_count: 3, recorded_field_ids: Array(recorded).fill("a"), differences});
  // The product writes these itself: when it changes them, this test fails and LINES has to follow.
  assert.deepEqual(["acquisition_settings_differ", "acquisition_dates_disjoint", "acquisition_pair_dates_differ", "acquisition_pixel_sizes_differ"].map(code => about(withheldText([code]))), ["exposure", "dates", "dates", "pixels"]);
  const alerts = (codes, differences) => resultAcquisition({test_withheld: codes, settings: settings("different", differences)}, where).alerts.map(about);
  assert.deepEqual(alerts(["acquisition_dates_disjoint", "acquisition_pair_dates_differ", "acquisition_pixel_sizes_differ"]), ["dates", "dates", "pixels"]);
  for (const [item, first, second] of [["exposure_ms", 500, 1000], ["gain", 1, 2], ["digital_gain", 1, 2], ["binning", 1, 2], ["detector", "A", "B"], ["light_power", 1, 2], ["pinhole_um", 30, 60], ["scanned", false, true], ["objective_na", 0.8, 1.4], ["objective_magnification", 20, 63]]) for (const sizes of [[1, 2], [2, 2]]) {
    assert.deepEqual([item, alerts(["acquisition_settings_differ"], [difference(item, first, second, sizes)])], [item, ["exposure"]]);
    assert.deepEqual([item, about(settingsLine(settings("different", [difference(item, first, second, sizes)]), where))], [item, "exposure"]);
  }
  const notes = [settings("same"), settings("absent", [], 0), settings("partial", [], 2), settings("partial", [], 0)].map(own => about(resultAcquisition({test_withheld: [], settings: own}, where).note));
  assert.deepEqual(notes, ["value", "caution", "caution", "caution"]);
  const known = {n: ["実験回が 1 回のため、p 値なし"], missing: ["検出した輪郭：3 視野（未適用）", "2 視野の測定が未完了です。", "15 視野 · 除外 3"], saturation: ["飽和した画素があります。", "明るさが上限に達した核：WT 3 個（1% 未満）、KO 0 個"],
    value: ["18 視野", "実験回 3", "対応あり", "平均：WT 1.2、KO 2.3", "実験回ごとの変化：＋1.1", "核の面積", "平均輝度"], unknown: ["今日はいい天気です。"]};
  for (const [kind, texts] of Object.entries(known)) for (const text of texts) assert.deepEqual([text, about(text)], [text, kind]);
  assert.deepEqual(["実験回が 1 回のため、p 値なし", "検出した輪郭：3 視野（未適用）", "2 視野の測定が未完了です。", "15 視野 · 除外 3"].map(text => linesOf([text], {out: [], open: []})[0].count), [1, 3, 2, 3]);
});

test("what could not be deleted is named, and does not keep the rest from being deleted", async () => {
  const asked = [], answers = {a: 503, b: 204, c: 404, d: null, e: 200};
  const ask = async id => {asked.push(id);if (!answers[id]) throw new Error("socket hang up");return {status: () => answers[id]};};
  assert.deepEqual([await deleted(Object.keys(answers), ask), asked], [["a", "d"], ["a", "b", "c", "d", "e"]]);
});

test("the first screen of the Web service still has the buttons by which it is known", () => {
  const source = readFileSync(new URL("../src/components/workspace/entry/NewAnalysis.tsx", import.meta.url), "utf8");
  assert.deepEqual([...source.matchAll(/>([^<>{}]+)<\/button>/g)].map(([, name]) => name).filter(name => HOME.test(name)), ["フォルダーを選ぶ", "新しい解析"]);
});

/** As much of a page as openScreen needs: the first screen of the Web service, or an analysis without a number yet, over the text of `main`. */
function pageOf(text, request = {get: async () => ({ok: () => true, json: async () => []})}, url = () => "https://app.example/workspace/") {
  const shown = there => {const one = {count: async () => there ? 1 : 0, isVisible: async () => there, first: () => one, innerText: async () => text, setInputFiles: async () => {}, locator: () => shown(true), getByRole: () => shown(false), getByText: () => shown(false),
    or: other => shown(there || other.there), there, waitFor: async () => {if (!there) throw new Error("not there");}};return one;};
  return {on() {}, goto: async () => {}, url, waitForTimeout: () => new Promise(done => {setTimeout(done, 1);}), request,
    getByLabel: () => shown(false), locator: () => shown(true), getByRole: (role, {name} = {}) => shown(role === "main" || name === HOME)};
}
test("what goes on in the other analyses of the laboratory keeps nobody waiting; what goes on in the own one does", async () => {
  for (const others of ["画像を読み取り中", "図を作成中"]) {
    const screen = await openScreen(pageOf(others), {origin: "https://app.example", act: (what, name, does) => does(), until: Date.now() + 300});
    await assert.rejects(screen.choose(["a.tif"]), NeverAtRest);
  }
});
test("the tool keeps to the account that it asked for, and does not take a refusal for a deletion", async () => {
  const asked = [], now = {account: {user: "u1", lab: {id: "l1"}}}, given = {origin: "https://app.example", account: "u1.l1", act: (what, name, does) => does(), until: Date.now() + 300};
  const refused = headers => headers["x-cytellect-account"] !== `${now.account.user}.${now.account.lab.id}`;
  const request = {
    get: async (url, {headers = {}} = {}) => {asked.push([url, headers]);return {ok: () => true, json: async () => url.endsWith("/me") ? now.account : []};},
    delete: async (url, {headers}) => ({status: () => refused(headers) ? 409 : 404}),
  };
  let id = "";
  const screen = await openScreen(pageOf("解析", request, () => `https://app.example/workspace/${id}`), given);
  id = "?id=w";await screen.fields();
  assert.ok(asked.filter(([url]) => !url.endsWith("/me")).every(([, headers]) => headers["x-cytellect-account"] === "u1.l1"));
  now.account = {user: "u2", lab: {id: "l2"}};
  await assert.rejects(openScreen(pageOf("解析", request), given), /somebody else/);
  assert.deepEqual(await screen.leave(), ["w"]);  // Without the account it would be a 404 there, as if it were gone.
  now.account = {user: "u1", lab: {id: "l1"}};
  assert.deepEqual(await screen.leave(), []);
});
