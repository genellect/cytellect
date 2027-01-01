import {describe, expect, it, vi} from "vitest";
import {EMPTY, moveTo, rename, tidy, type Experiment} from "./experiment";
import {createKeeper} from "./keeper";
import {labelsOf} from "./merge";

const place = (group_id: string, unit_id: string) => ({group_id, unit_id, level_id: null});
const START: Experiment = {...EMPTY, groups: [{id: "c", label: "DMSO"}, {id: "t", label: "10uM"}], units: [{id: "r1", label: "Rep1"}, {id: "r2", label: "Rep2"}], fields: {a: place("c", "r1"), b: place("t", "r1"), d: place("t", "r2")}};
const named = (experiment: Experiment, kind: "groups" | "units" = "groups") => labelsOf(experiment, kind).map(({label}) => label);
const opened = () => {const keeper = createKeeper();keeper.open("w", START, 3);return keeper;};

describe("the experiment that is open in two windows", () => {
  it("takes in what was saved elsewhere and puts the change made here on top of it", () => {
    const keeper = opened();
    keeper.keep(rename(START, "units", "r2", "20 May"));
    const saved = keeper.take(rename(START, "groups", "t", "ActD"), 4);
    expect(named(saved)).toEqual(["DMSO", "ActD"]);expect(named(saved, "units")).toContain("20 May");
    expect(keeper.getSnapshot()).toMatchObject({moves: 1, note: null, experiment: saved});
    // Saved, and read once more: nothing has changed since.
    keeper.kept(saved, 5);keeper.receive({...saved}, 5);expect(keeper.getSnapshot().moves).toBe(1);
  });
  it("counts the change made here where both changed the same, and says so; also when what was changed is gone", () => {
    const keeper = opened();
    keeper.keep(rename(START, "groups", "t", "mine"));keeper.receive(rename(START, "groups", "t", "theirs"), 4);
    expect(named(keeper.getSnapshot().experiment)).toEqual(["DMSO", "mine"]);expect(keeper.getSnapshot().note).toBe("over");
    const other = opened();
    other.keep(moveTo(START, ["d"], "groups", "DMSO"));other.receive(tidy({...START, fields: {a: START.fields!.a, b: START.fields!.b}}), 4);
    expect(other.getSnapshot().note).toBe("lost");
  });
  it("ignores a reading that is older than what was saved since", () => {
    const keeper = opened(), next = rename(START, "groups", "t", "ActD");
    keeper.keep(next);keeper.kept(next, 4);keeper.receive(START, 3);
    expect(keeper.getSnapshot()).toMatchObject({experiment: next, moves: 0});
  });
  it("keeps the same object where nothing changed, so that nothing is drawn or saved again", () => {
    const keeper = opened(), before = keeper.getSnapshot().experiment, heard = vi.fn();
    keeper.subscribe(heard);keeper.receive(JSON.parse(JSON.stringify(START)), 9);
    expect(keeper.getSnapshot().experiment).toBe(before);expect(heard).not.toHaveBeenCalled();
  });
  it("has nothing of an older design", () => {
    const keeper = createKeeper();keeper.open("w", {version: "1.0.0", groups: []}, 1);
    expect(keeper.getSnapshot().experiment).toBe(EMPTY);
  });
});
