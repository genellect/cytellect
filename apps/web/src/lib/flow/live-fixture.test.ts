import {describe, expect, it} from "vitest";
import type {Experiment} from "./experiment";
import {layoutOf} from "./figure";
import {liveOf, unitsOf, type Cells} from "./live-fixture";
import {cases} from "./matched-cases.json";

const IMAGES = ["f1", "f2", "f3", "f4"];
/** tests/test_live_comparison.py holds the API and the calculation against the same cases. */
describe.each(cases)("$name", ({unit, groups, levels, units, of, kind, called, matched}) => {
  const experiment = {groups: ["A", "B"].map(id => ({id, label: id})), unit, units: units.map(([id, label]) => ({id, label})), fields: Object.fromEntries(IMAGES.map((image, at) => [image, {group_id: groups[at], level_id: levels?.[at] ?? null, unit_id: of[at]}])), ...levels ? {second: {label: "line", levels: ["X", "Y"].map(id => ({id, label: id}))}} : {}} as unknown as Experiment, own = unitsOf(experiment, IMAGES);
  it("is decided by the stand-in of the browser tests as by the API", () => {
    expect(Object.fromEntries(own.called)).toEqual(called);expect(own.matched).toEqual(matched);
  });
  it("is drawn with lines and colours of its own only for what is the same", () => {
    const cells: Cells = {}, stands = levels ? ["X", "Y"].flatMap(level => ["A", "B"].map(id => ({condition: `${level} · ${id}`, label: id, level}))) : ["A", "B"].map(id => ({condition: id, label: id, level: null})), at_ = (at: number) => `${levels ? `${levels[at]} · ` : ""}${groups[at]}`;
    for (const {condition} of stands) cells[condition] = {};
    IMAGES.forEach((image, at) => {((cells[at_(at)] ??= {})[own.called.get(of[at])!] ??= {})[image] = [at + 1, at + 2];});
    const live = liveOf(cells, {matched: own.matched.map(id => own.called.get(id)!)}), figure = layoutOf(live, {width: 400, height: 300, groups: stands, runs: units.map(([id]) => own.called.get(id)!), percent: false});
    expect(live.spec.design!.kind).toBe(kind);expect(figure.joins).toHaveLength(kind === "paired" ? 2 : 0);
    const colours = (group: string) => figure.units.filter(mark => live.units[mark.unit].condition.endsWith(group)).map(({colour}) => colour), shared = colours("A").some(colour => colours("B").includes(colour));
    expect(shared).toBe(kind === "paired");
  });
});
