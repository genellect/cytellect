/** The side of today's screen (flow-screen.mjs), without a browser: what it makes of the answers of the API and of the sentences that the
 * product writes. The list of the chosen files is tested where the product draws it (src/components/workspace/review/intake-yardsticks.test.ts). */
import assert from "node:assert/strict";
import test from "node:test";
import {resultAcquisition, settingsLine, withheldText} from "../src/lib/workspace/acquisition.ts";
import {figureOf, lineOf} from "./flow-screen.mjs";

test("a figure stands only on what the ledger has selected", () => {
  const row = (id, status = "selected") => ({field_id: id, status}), tables = Object.fromEntries(["a", "b", "c", "d"].map((id, index) => [id, {region_set: {region_set_id: "nuclei", defining_channel_id: "ch0"}, rows: Array.from({length: index + 1}, (_, n) => [{region_id: `r${n}`}, {region_id: `r${n}`}]).flat()}]));
  const unit = (condition, name, ids, more = {}) => ({condition, experimental_unit: name, field_ids: ids, status: "selected", ...more}), images = ["a", "b", "c", "d"].map((id, index) => ({id, group: index < 2 ? "WT" : "KO", run: String(index)}));
  const result = {metric: "mean", channel: {channel_id: "ch1"}, source_field_ledger: [row("a"), row("b", "excluded"), row("c"), row("d")], unit_ledger: [unit("WT", "1", ["a", "b"]), unit("KO", "1", ["c"], {pair: "p1"}), unit("KO", "2", ["d"], {status: "excluded"})]};
  assert.deepEqual(figureOf(result, tables, images, ["実験回が 2 回のため、p 値なし"]), {measure: "nuclear_mean", colour: "ch1", fields: ["a", "c"], nuclei: {a: {colour: "ch0", count: 1}, c: {colour: "ch0", count: 3}},
    units: [{group: "WT", unit: "1", paired: false, counted: true, fields: ["a"]}, {group: "KO", unit: "p1", paired: true, counted: true, fields: ["c"]}], beside: [{text: "実験回が 2 回のため、p 値なし", about: "n", count: 2, fields: null}]});
  // Every image by itself: the groups are those of the images, once all have one.
  const alone = {metric: "area_um2", selection: {by_field: [row("a"), row("b", "failed"), row("c")]}};
  assert.deepEqual(figureOf(alone, tables, images, []).units, [{group: "WT", unit: "0", paired: false, counted: true, fields: ["a"]}, {group: "KO", unit: "2", paired: false, counted: true, fields: ["c"]}]);
  const open = figureOf(alone, tables, images.map(image => ({...image, group: image.id === "a" ? "WT" : null})), []);
  assert.deepEqual([open.units, open.fields, open.colour, open.measure], [[], ["a", "c"], null, "nuclear_area"]);
});

test("the sentences of the product are known by what they speak of", () => {
  const where = ids => `ActD の ${ids.length} 視野`, difference = (item, first, second, sizes = [1, 2]) => ({item, channel_id: null, values: [{value: first, field_ids: Array(sizes[0]).fill("a")}, {value: second, field_ids: Array(sizes[1]).fill("b")}]});
  const settings = (state, differences = [], recorded = 3) => ({state, field_count: 3, recorded_field_ids: Array(recorded).fill("a"), differences}), about = text => lineOf(text).about;
  // The product writes these itself: when it changes them, this test fails and LINES has to follow.
  assert.deepEqual(["acquisition_settings_differ", "acquisition_dates_disjoint", "acquisition_pair_dates_differ", "acquisition_pixel_sizes_differ"].map(code => about(withheldText([code]))), ["exposure", "dates", "dates", "pixels"]);
  const alerts = (codes, differences) => resultAcquisition({test_withheld: codes, settings: settings("different", differences)}, where).alerts.map(about);
  assert.deepEqual(alerts(["acquisition_dates_disjoint", "acquisition_pair_dates_differ", "acquisition_pixel_sizes_differ"]), ["dates", "dates", "pixels"]);
  for (const [item, first, second] of [["exposure_ms", 500, 1000], ["gain", 1, 2], ["binning", 1, 2], ["detector", "A", "B"], ["objective_na", 0.8, 1.4], ["objective_magnification", 20, 63]]) for (const sizes of [[1, 2], [2, 2]]) {
    assert.deepEqual([item, alerts(["acquisition_settings_differ"], [difference(item, first, second, sizes)])], [item, ["exposure"]]);
    assert.deepEqual([item, about(settingsLine(settings("different", [difference(item, first, second, sizes)]), where))], [item, "exposure"]);
  }
  const notes = [settings("same"), settings("absent", [], 0), settings("partial", [], 2), settings("partial", [], 0)].map(own => about(resultAcquisition({test_withheld: [], settings: own}, where).note));
  assert.deepEqual(notes, ["value", "caution", "caution", "caution"]);
  const known = {n: ["実験回が 1 回のため、p 値なし"], missing: ["検出した輪郭：3 視野（未適用）", "2 視野の測定が未完了です。", "15 視野 · 除外 3"], saturation: ["飽和した画素があります。"],
    value: ["18 視野", "実験回 3", "対応あり", "平均：WT 1.2、KO 2.3", "実験回ごとの変化：＋1.1", "核の面積", "平均輝度"], unknown: ["今日はいい天気です。"]};
  for (const [kind, texts] of Object.entries(known)) for (const text of texts) assert.deepEqual([text, about(text)], [text, kind]);
  assert.deepEqual(["実験回が 1 回のため、p 値なし", "検出した輪郭：3 視野（未適用）", "2 視野の測定が未完了です。", "15 視野 · 除外 3"].map(text => lineOf(text).count), [1, 3, 2, 3]);
});
