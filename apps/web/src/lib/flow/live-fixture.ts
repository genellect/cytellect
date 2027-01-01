import {ticksOf, type Live} from "./figure";
import {formatNumber} from "../result-summary";

/** {group: {run or animal: {image: [values of its cells]}}} */
export type Cells = Record<string, Record<string, Record<string, number[]>>>;
const mean = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / values.length;

/** An answer of the live comparison for the tests of the figure and its words. The p values are made up: 0.01, 0.02, …;
 * the calculation is tested where it is done (tests/test_live_comparison.py). */
export function liveOf(cells: Cells, {matched = false, control = null, tested = true, chosen = null, more = {}}: {matched?: boolean; control?: string | null; tested?: boolean; chosen?: string[][] | null; more?: Partial<Live>} = {}): Live {
  const conditions = Object.keys(cells), units: Live["units"] = [], images: string[] = [], points: Live["points"] = {unit: [], image: [], region: [], value: []};
  for (const condition of conditions) for (const [unit, own] of Object.entries(cells[condition])) {
    const values = Object.values(own).flat();
    units.push({condition, unit, pair: matched ? unit : null, value: mean(values), observations: values.length, images: Object.keys(own).length, compared: true, other_settings: false});
    for (const [image, list] of Object.entries(own)) {
      images.push(image);
      list.forEach((value, index) => {points.unit.push(units.length - 1);points.image.push(images.length - 1);points.region!.push(index + 1);points.value.push(value);});
    }
  }
  const means = conditions.map(condition => ({condition, mean: mean(units.filter(unit => unit.condition === condition).map(({value}) => value)), mean_missing_reason: null, n: units.filter(unit => unit.condition === condition).length, ci_low: null, ci_high: null}));
  const all = [0, ...points.value, ...units.map(({value}) => value)], ticks = ticksOf(Math.min(...all), Math.max(...all));
  const pairs = chosen ?? (control ? conditions.filter(name => name !== control).map(name => [name, control]) : conditions.length === 2 ? [[conditions[1], conditions[0]]] : []);
  const changes = pairs.map(([a, b]) => {const [mean_a, mean_b] = [a, b].map(name => means.find(({condition}) => condition === name)!.mean);return {group_a: a, group_b: b, mean_a, mean_b, mean_missing_reason: null, through: [], change: mean_a > 0 && mean_b > 0 ? {kind: "percent" as const, value: 100 * mean_a / mean_b - 100} : {kind: "plain" as const, value: mean_a - mean_b}};});
  return {
    axis: {bottom: ticks[0], top: ticks[ticks.length - 1], ticks: ticks.map(value => ({value, text: formatNumber(value)})), multiplier: ""}, runs: matched ? [...new Set(units.map(({unit}) => unit))] : [],
    // As in the saved figure: up to three differences, with p values or without.
    brackets: changes.length > 3 ? [] : changes.map(({group_a, group_b}, index) => ({left: group_b, right: group_a, lines: [tested ? `P = ${(index + 1) / 100}` : "+1%"]})),
    spec: {mode: "region-experimental-unit", version: "3.0.0", selection: {source: "region", region_set_id: "nuclei", metric: "mean_corrected", channel_id: "c2"}, conditions, control, contrasts: chosen, unit: "run",
      design: {kind: matched ? "paired" : "independent", units: "run", unit_definition: "independent experiment", pairing_basis: null}} as unknown as Live["spec"],
    measured_in: "a.u.", images, units, points, means, changes,
    counts: conditions.map(condition => {const own = units.filter(unit => unit.condition === condition);return {condition, observations: own.reduce((sum, unit) => sum + unit.observations, 0), selected_fields: own.reduce((sum, unit) => sum + unit.images, 0), experimental_units: own.length, cut_observations: 0};}),
    comparisons: tested ? changes.map((row, index) => ({...row, n_a: 3, n_b: 3, change: {...row.change, low: row.change.value - 1, high: row.change.value + 1}, p_value: (index + 1) / 100, p_holm: (index + 1) / 100})) : [],
    omnibus: tested && conditions.length > 2 ? {method: "one-way ANOVA", p_value: .004, conditions} : null, left_out: [], saturated_observations: 0, saturated_fields: 0, brightness: null, other_stains: [], without_other_settings: null, positive: null, legend: ["Test: made up"],
    p_value: {shown: tested, reason: tested ? null : "units_needed", from_two: false}, notes: [], ...more};
}

/** The share of positive nuclei of the same images: of two nuclei in each, the second is positive until its limit is twice as
 * bright as the one that was found, the first when it is less than half. */
export function positiveOf(live: Live, channel: string, shift: number): Live {
  const judged = live.images.flatMap((_, image) => [1, 2].map(region => ({image, region, positive: region === 2 ? shift < 1 : shift < -1}))), share = judged.filter(({positive}) => positive).length / judged.length;
  const runs = [...new Set(live.units.map(({unit, pair}) => pair ?? unit))], place = 30 + 6 * shift;
  return {...live, spec: {...live.spec, selection: {source: "field-summary", version: "1.0.0", region_set_id: "nuclei", metric: "positive_fraction", positivity: {gate_protocol: "positive-nuclei/1.0.0", channel_id: channel, shift}}}, measured_in: "fraction",
    units: live.units.map(unit => ({...unit, value: share})), means: live.means.map(({condition}) => ({condition, mean: share, mean_missing_reason: null, n: live.units.filter(unit => unit.condition === condition).length, ci_low: null, ci_high: null})), brackets: [], axis: {bottom: 0, top: 1, ticks: [{value: 0, text: "0%"}, {value: 1, text: "100%"}], multiplier: ""}, changes: [], comparisons: [], omnibus: null,
    points: {...live.points, value: live.points.value.map(() => share)},
    positive: {shift, axis: {edges: Array.from({length: 61}, (_, index) => index * 10), ticks: [{value: 0, at: 0}, {value: 300, at: 30}]},
      units: runs.map(unit => ({unit, conditions: live.spec.conditions, nuclei: judged.length / runs.length, positive: judged.length / runs.length * share, limit: 300 * 2 ** shift, limit_at: Math.min(60, Math.max(0, place)), counts: Array.from({length: 60}, (_, bin) => bin === 18 || bin === 42 ? 6 : 0), divided: true, found_from: "own" as const})),
      nuclei: {image: judged.map(({image}) => image), region: judged.map(({region}) => region), positive: judged.map(({positive}) => positive)}}};
}
