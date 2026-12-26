/** The side of the one screen of images and figure (flow-view.mjs), without a browser: what it makes of the answers of the API and of the
 * sentences that this screen writes. Made-up answers (live-fixture.ts); no image is needed. */
import assert from "node:assert/strict";
import {registerHooks} from "node:module";
import test from "node:test";
import {besideIt, figureOf, openScreen} from "./flow-view.mjs";
import {checked, together} from "./flow-shape.mjs";

// The sources of the screen name each other without an ending, which only the bundler reads.
registerHooks({resolve: (name, context, next) => next(name.startsWith(".") && !/\.\w+$/.test(name) ? `${name}.ts` : name, context)});
const {wordsOf} = await import("../src/lib/flow/words.ts"), {liveOf} = await import("../src/lib/flow/live-fixture.ts");

const CELLS = {DMSO: {Rep1: {a: [1, 2]}, Rep2: {b: [3]}, Rep3: {c: [4]}}, Drug: {Rep1: {d: [2]}, Rep2: {e: [5, 6]}, Rep3: {f: [7]}}};
const image = (id, group, run) => ({id, group, run}), IMAGES = [..."abc"].map((id, index) => image(id, "DMSO", `Rep${index + 1}`)).concat([..."def"].map((id, index) => image(id, "Drug", `Rep${index + 1}`)));
const TABLES = Object.fromEntries([..."abcdefg"].map((id, index) => [id, {region_set: {defining_channel_id: "dapi"}, rows: Array.from({length: index + 1}, (_, region) => [{region_id: region}, {region_id: region}]).flat()}]));
/** The answer that the figure was drawn from, with the lines that the screen writes beside it. */
function shownOf(more = {}, {cells = CELLS, groups = ["DMSO", "Drug"], images = IMAGES, words = {}, asked = images.map(({id}) => id), otherwise = []} = {}) {
  const live = liveOf(cells, {matched: true, control: groups[0] ?? null, more}), said = wordsOf(live, words), lines = [said.headline, said.points, ...said.lines, ...said.more].map(line => line.text ?? line).filter(Boolean);
  return figureOf({asked: {measures: [{selection: live.spec.selection, p_from: 3}], images: asked.map(field_id => ({field_id}))}, answer: {groups: groups.length ? groups.map(name => ({condition: name, group_id: name, level_id: null})) : [{condition: "All images", group_id: null, level_id: null}], comparisons: [live], measured_otherwise: otherwise}}, TABLES, images, lines);
}
const note = (code, more = {}) => ({code, conditions: [], units: [], needed: null, fields: null, ...more}), about = (notes, more, words) => shownOf({notes, ...more}, {words}).beside.filter(line => line.about !== "value");

test("a figure stands on the runs of the answer and their images", () => {
  const figure = shownOf();
  assert.deepEqual([figure.measure, figure.colour, figure.fields], ["nuclear_mean", "c2", [..."abcdef"]]);
  assert.deepEqual(figure.units[1], {group: "DMSO", unit: "Rep2", paired: true, counted: true, fields: ["b"]});
  assert.deepEqual([figure.nuclei.a, figure.nuclei.f], [{colour: "dapi", count: 1}, {colour: "dapi", count: 6}]);
  assert.deepEqual(figure.beside.map(line => line.about), ["value", "value"]);
  // While no image has a group, all of them stand by themselves.
  const alone = shownOf({}, {cells: {"All images": {"": {a: [1], b: [2]}}}, groups: []});
  assert.deepEqual([alone.units, alone.fields, Object.keys(alone.nuclei)], [[], ["a", "b"], ["a", "b"]]);
});

test("the runs of the figure are those of the answer, never made from the groups of the images", () => {
  // A measure that has no value in these results: the answer holds an error code in its place. Nothing is said of groups or n.
  const images = IMAGES.map(image => ({...image, group: "DMSO"}));
  const none = figureOf({asked: {measures: [{selection: {metric: "mean", channel_id: "c2"}, p_from: 3}], images: []}, answer: {groups: [{condition: "DMSO", group_id: "g", level_id: null}], comparisons: ["no_value"]}}, TABLES, images, []);
  assert.deepEqual([none.units, none.fields, none.nuclei], [[], [], {}]);
  // Two runs of one group never bear one name: the figure's own n would not be seen (flow-shape.mjs).
  const names = shownOf().units.filter(({group}) => group === "DMSO").map(({unit}) => unit);
  assert.equal(new Set(names).size, names.length);
});

test("a run that is only drawn is not counted, and the line about it names its images", () => {
  const live = liveOf(CELLS, {matched: true, control: "DMSO"}), units = live.units.map(unit => ({...unit, compared: unit.unit !== "Rep3" || unit.condition !== "Drug"}));
  const figure = shownOf({units, notes: [note("units_not_compared", {units: ["Rep3"], conditions: ["Drug"]})]});
  assert.deepEqual(figure.units.filter(({counted}) => !counted).map(({group, unit}) => [group, unit]), [["Drug", "Rep3"]]);
  assert.deepEqual(figure.beside.find(line => line.about === "uncounted").fields, ["f"]);
});

test("every sentence beside the figure is known, with the number it speaks of", () => {
  const one = (code, more, answer) => {const [line] = about([note(code, more)], answer);return line ? [line.about, line.count, line.fields] : null;};
  assert.deepEqual(one("one_unit"), ["n", 1, null]);
  assert.deepEqual(one("units_needed", {conditions: ["DMSO", "Drug"], needed: 1}), ["n", 2, null]);
  assert.deepEqual(one("units_needed", {conditions: ["Drug"], needed: 2}), ["n", 1, [..."def"]]);
  assert.deepEqual(one("groups_not_tested", {conditions: ["Drug"]}, {left_out: [{condition: "Drug", units: 1, needed: 2}]}), ["n", 1, [..."def"]]);
  for (const code of ["settings_differ", "settings_differ_in_units", "settings_differ_in_part", "storage_differs"]) assert.deepEqual([code, one(code, {conditions: ["Drug"], units: ["Rep2"]})], [code, ["exposure", null, null]]);
  for (const code of ["pixel_sizes_differ", "pixel_sizes_differ_in_part"]) assert.deepEqual([code, one(code, {conditions: ["Drug"]})], [code, ["pixels", null, null]]);
  assert.deepEqual(one("days_differ", {conditions: ["Drug"]}), ["dates", null, null]);
  assert.deepEqual(one("not_recorded", {conditions: ["Drug"]}), ["caution", null, null]);
  for (const code of ["without_pixel_size", "images_without_unit"]) assert.deepEqual([code, one(code, {fields: 4})], [code, ["missing", 4, null]]);
  assert.deepEqual(one("exposure_differs", {units: ["Rep2"]}), ["exposure", null, null]);
  assert.deepEqual([one("exported_pictures"), one("exported_pictures", {fields: 2})], [["exported", null, null], ["exported", null, null]]);
  for (const code of ["no_variation", "one_population"]) assert.equal(one(code), null, "it speaks of the values");
  // So does what is said without a code of the answer: no pair was chosen, or the differences are not those of the lines.
  const none = liveOf({a: CELLS.DMSO, b: CELLS.Drug, c: CELLS.Drug}, {chosen: [], tested: false, more: {p_value: {shown: false, reason: "none_chosen", from_two: false}}}), within = liveOf(CELLS, {matched: true, control: "DMSO"});
  within.comparisons = within.comparisons.map(row => ({...row, mean_a: 2 * row.mean_a, estimate: 2 * row.mean_a - row.mean_b, percent_change: 9}));
  for (const live of [none, within]) for (const {text} of wordsOf(live).lines) assert.deepEqual(figureOf({asked: {measures: [{selection: live.spec.selection, p_from: 3}], images: []}, answer: {groups: [], comparisons: [live]}}, {}, [], [text]).beside.map(line => line.about), ["value"], text);
  // A run without a value is not in the answer: its images are those that were asked for.
  const empty = shownOf({notes: [note("units_without_value", {units: ["Rep4"], conditions: ["Drug"]})]}, {images: [...IMAGES, image("g", "Drug", "Rep4")]});
  assert.deepEqual(empty.beside.filter(line => line.about === "missing").map(line => line.fields), [["g"]]);
  assert.deepEqual(about([], {}, {loose: ["x", "y"], unmeasured: ["u", "v", "w"]}).map(line => [line.about, line.count]), [["missing", 3], ["missing", 2]]);
  assert.deepEqual(figureOf({asked: {measures: [{selection: {metric: "mean", channel_id: "c2"}, p_from: 3}]}, answer: {groups: [], comparisons: ["no_value"]}}, {}, [], ["新しい文"]).beside, [{text: "新しい文", about: "unknown", count: null, fields: null}]);
});

/** A page that shows nothing and answers what `held` says of the API. */
async function sideOf(held) {
  const events = {}, nothing = new Proxy(function () {}, {get: (_, name) => ({count: async () => 0, isVisible: async () => false, waitFor: async () => {}, allInnerTexts: async () => [], then: undefined})[name] ?? (() => nothing)});
  const page = {on: (name, call) => {events[name] = call;}, url: () => "http://web/workspace?view=flow&id=w", waitForTimeout: async () => {}, goto: async () => {const request = {url: () => "http://api/v1/x", method: () => "GET"};events.request(request);await events.requestfinished(request);}, getByRole: () => nothing, getByLabel: () => nothing, keyboard: {press: async () => {}},
    request: {get: async url => ({ok: () => true, json: async () => held[url.split("/w/")[1]]})}};
  return checked(await openScreen(page, {origin: "http://web", act: async (kind, what, work) => work()}));
}

test("images keep the shape that both screens have", async () => {
  const reading = more => ({sources: [{path: "b/01.lif", sha256: "s1"}], position: null, number: 0, of: 1, exported: null, colours: [{channel_id: "dapi", number: 0, name: "DAPI"}, {channel_id: "yap", number: 1, name: "594"}], ...more});
  const field = (id, own, channels = ["dapi", "yap"]) => ({id, display_name: id, image_info: {reading: own, channels: channels.map(name => ({channel_id: name, label: name, stain: null})), channel_arrays: {dapi: {sha256: "values"}}}});
  const experiment = {groups: [{id: "g", label: "KO"}], units: [{id: "u", label: "Rep1"}], second: {levels: [{id: "l", label: "24h"}]}, stains: {yap: "YAP"}, fields: {one: {group_id: "g", unit_id: "u", level_id: "l"}, two: {group_id: null, unit_id: null, level_id: null}}};
  const side = await sideOf({"region-fields": [field("one", reading({position: "Series003", number: 2, of: 36})), field("two", reading({exported: "largest", colours: [{channel_id: "yap", number: 0}]}), ["yap"]),
    field("three", reading({sources: [{path: "b/xy1_dapi.tif", sha256: "s1"}, {path: "b/xy1_594.tif", sha256: "s2"}], colours: [{channel_id: "yap", number: 0, name: "594"}, {channel_id: "dapi", number: 1, name: "dapi"}]})),
    field("four", reading({sources: [{path: "a.tif", sha256: "s1"}, {path: "b.tif", sha256: "s2"}], exported: "one_hue"}))], "analysis-spec": {spec: {experiment}}});
  const [one, two, three, four] = await side.fields();
  assert.deepEqual([one.position, one.group, one.run, one.colours], [{name: "Series003", number: 2, of: 36}, "24h · KO", "Rep1", [{id: "dapi", label: "dapi", file: "s1", at: 0, values: "values"}, {id: "yap", label: "YAP", file: "s1", at: 1, values: null}]]);
  assert.deepEqual([two.position, two.group, two.run, two.colours[0].at], [null, null, null, null]);
  assert.deepEqual([three.files, three.colours.map(({id, file, at}) => [id, file, at])], [["s1", "s2"], [["dapi", "s1", 0], ["yap", "s2", 0]]]);
  assert.deepEqual(four.colours.map(({file, at}) => [file, at]), [["s1", null], ["s2", null]]);
  together(shownOf({}, {images: IMAGES}), IMAGES.map(own => ({...own, colours: [{id: "dapi"}, {id: "c2"}]})));
});

test("an image goes from the level that it has, and to no other one", async () => {
  const experiment = {second: {levels: [{id: "l", label: "24 h"}]}, fields: {a: {level_id: "l"}, b: {level_id: null}}}, side = await sideOf({"analysis-spec": {spec: {experiment}}});
  const wanted = (id, right) => ({id, name: id, nth: 0, group: "KO 48h", levels: ["KO", "48h"], unit: "Rep1", right});
  for (const id of ["a", "b"]) await assert.rejects(side.place([wanted(id, {group: false, unit: true})]), /does not know how to move an image from the level/);
  assert.equal(await side.place([wanted("a", {group: true, unit: true})]), true);
});

test("the answers to the small figures do not take the place of the figure's", () => {
  const measure = (metric, p_from = 3) => ({selection: {metric}, p_from}), asked = (measures, more = {}) => ({experiment: {groups: []}, images: [], measures, ...more});
  const first = asked([measure("mean")]);
  assert.equal(besideIt(null, first), false);
  assert.equal(besideIt(first, asked([measure("area"), measure("count")])), true);
  // The same figure again, another measure (which the experiment keeps), or p from two runs: each is a figure of its own.
  assert.equal(besideIt(first, first), false);
  assert.equal(besideIt(first, asked([measure("area")], {experiment: {groups: [], measure: "area"}})), false);
  assert.equal(besideIt(first, asked([measure("mean", 2)])), false);
});

test("a line that says how many images are missing is given the images that it means", () => {
  const images = [...IMAGES, image("g", "Drug", "Rep3"), image("h", null, null), image("i", "Drug", null), image("j", "DMSO", "Rep1")], asked = [..."abcdefhij"];
  const said = words => shownOf({notes: [note("images_without_unit", {fields: 1})]}, {images, asked, otherwise: ["j"], words}).beside.filter(line => line.about === "missing").map(({text, count, fields}) => [text.slice(0, 9), count, fields]);
  assert.deepEqual(said({unmeasured: ["g"], otherwise: ["j"], loose: ["h"]}), [["輪郭を検出できなか", 1, ["g"]], ["ほかと違う設定で検", 1, ["j"]], ["群の分からない画像", 1, ["h"]], ["実験回の分からない", 1, ["i"]]]);
  // Another number than the records have: which images it means is not known, and a wrong number is no telling.
  assert.deepEqual(said({unmeasured: ["g", "x", "y"]})[0], ["輪郭を検出できなか", 3, null]);
});

test("a line about n that names a group speaks of the images of that group", () => {
  const cells = {DMSO: CELLS.DMSO, Drug: {Rep1: {d: [2]}}}, live = {notes: [note("units_needed", {conditions: ["Drug"], needed: 2})], p_value: {shown: false, reason: "units_needed", from_two: false}};
  assert.deepEqual(shownOf(live, {cells}).beside.filter(line => line.about === "n").map(({count, fields}) => [count, fields]), [[1, ["d"]]]);
});
