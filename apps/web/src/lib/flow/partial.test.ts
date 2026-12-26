import {expect, it} from "vitest";
import {layoutOf, type AxisGroup, type Live} from "./figure";
import {liveOf, positiveOf, type Cells} from "./live-fixture";
import {basisOf, wordsOf} from "./words";

/** The same numbers in every run of the test (mulberry32). */
function numbers(seed: number) {
  return () => {seed = seed + 0x6d2b79f5 | 0;let own = Math.imul(seed ^ seed >>> 15, 1 | seed);own = own + Math.imul(own ^ own >>> 7, 61 | own) ^ own;return ((own ^ own >>> 14) >>> 0) / 4294967296;};
}
const CODES: ReadonlyArray<Live["notes"][number]["code"]> = ["one_unit", "units_needed", "one_population", "settings_differ_in_units", "exported_pictures", "exposure_differs", "settings_differ", "settings_differ_in_part",
  "storage_differs", "not_recorded", "days_differ", "pixel_sizes_differ", "pixel_sizes_differ_in_part", "without_pixel_size", "images_without_unit", "groups_not_tested", "no_variation", "units_not_compared", "units_without_value"];

it("shows every answer that can come while images are still measured, moved or left out", () => {
  const next = numbers(7), some = <T,>(all: readonly T[]) => all.filter(() => next() < .5), one = <T,>(all: readonly T[]) => all[Math.floor(next() * all.length)];
  for (let round = 0; round < 400; round++) {
    const names = ["DMSO", "0.1 µM", "1 µM", "10 µM", "HeLa · KO"].slice(0, 1 + Math.floor(next() * 5)), cells: Cells = {};
    for (const name of names) for (const unit of ["0512", "0519", "0602"]) if (next() < .7) ((cells[name] ??= {})[unit] ??= {})[`${name} ${unit}`] = Array.from({length: Math.floor(next() * 4) + 1}, () => next() * 1000 - 100);
    if (!Object.keys(cells).length) continue;
    // The control, and groups that were asked for, may have no value yet.
    const held = Object.keys(cells), control = next() < .3 ? null : one(names), whole = liveOf(cells, {matched: next() < .5, control: control && held.includes(control) ? control : null, tested: next() < .5});
    const live: Live = {...whole, spec: {...whole.spec, conditions: names, control}, notes: some(CODES).map(code => ({code, conditions: some(names), units: some(["0512", "0519"]), needed: next() < .5 ? 2 : null, fields: next() < .5 ? 3 : null}))};
    const shown = next() < .3 ? positiveOf(live, "c2", next() * 4 - 2) : live, groups: AxisGroup[] = held.map(condition => ({condition, label: condition, level: null}));
    const missing = () => ["a", "b"].slice(Math.floor(next() * 3)), words = wordsOf(shown, {loose: missing(), runless: missing(), unmeasured: missing(), otherwise: missing()});
    expect([words.headline, words.points, ...words.lines.map(({text}) => text), ...words.more.map(({text}) => text), ...words.changes.map(({text}) => text)].join(" "), JSON.stringify(shown.notes)).not.toMatch(/undefined|NaN|null|Infinity/);
    basisOf(shown);
    const small = round % 2 > 0;
    expect(JSON.stringify(layoutOf(shown, {width: 560, height: small ? 90 : 360, groups, runs: ["0512", "0519", "0602"], percent: false, small}))).not.toMatch(/NaN/);
  }
}, 30000);
