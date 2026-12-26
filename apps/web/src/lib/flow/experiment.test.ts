import {describe, expect, it} from "vitest";
import {EMPTY, apart, gridOf, idFor, move, moveTo, nameOf, putBefore, rename, setControl, together, type Experiment} from "./experiment";

/** An experiment from the group and run of every image; "" where one is not known. Without a control, which the names of these
 * groups would tell (settle.test.ts). */
const experiment = (fields: Record<string, [group: string, unit?: string, level?: string]>, more: Partial<Experiment> = {}): Experiment => {
  let value: Experiment = {...EMPTY, ...more};
  for (const [id, [group, unit]] of Object.entries(fields)) {
    value = {...value, fields: {...value.fields, [id]: {group_id: null, level_id: null, unit_id: null}}};
    if (group) value = moveTo(value, [id], "groups", group);
    if (unit) value = moveTo(value, [id], "units", unit);
  }
  value = {...value, control_group_id: more.control_group_id ?? null};
  const levels = [...new Set(Object.values(fields).flatMap(([, , level]) => level ? [level] : []))];
  return levels.length ? {...value, second: {label: null, levels: levels.map(id => ({id, label: id.toUpperCase()}))},
    fields: Object.fromEntries(Object.entries(fields).map(([id, [, , level]]) => [id, {...value.fields![id], level_id: level ?? null}]))} : value;
};
/** The grid as text: every row or stack with its images. */
const shown = (value: Experiment, images = Object.keys(value.fields ?? {})) => {
  const grid = gridOf(value, images);
  return {columns: grid.columns.map(({level, group, control}) => `${level ? `${level.label} · ` : ""}${group.label}${control ? " *" : ""}`),
    rows: grid.rows?.map(({unit, cells}) => `${unit?.label ?? "?"}: ${cells.map(cell => cell.join(" ")).join(" | ")}`),
    stacks: grid.rows ? undefined : grid.stacks.map(stack => stack.map(({unit, images}) => `${unit?.label ?? "?"}: ${images.join(" ")}`)), loose: grid.loose};
};

describe("moving images", () => {
  const start = experiment({a: ["DMSO", "Rep1"], b: ["Drug", "Rep1"], c: ["DMSO", "Rep2"], d: ["Drug", "Rep2"]});

  it("puts images by group and run, the runs side by side", () => {
    expect(shown(setControl(start, start.groups[0].id))).toEqual({columns: ["DMSO *", "Drug"], rows: ["Rep1: a | b", "Rep2: c | d"], stacks: undefined, loose: []});
  });

  it("does not count what no image has yet, as the comparison does not", () => {
    // A further difference was added, and no image has a level.
    expect(shown({...start, second: {label: null, levels: [{id: "hela", label: "HeLa"}]}})).toEqual(shown(start));
    // The first image gets one: the others wait for theirs.
    const first = {...start, second: {label: null, levels: [{id: "hela", label: "HeLa"}]}, fields: {...start.fields, a: {...start.fields!.a, level_id: "hela"}}};
    expect(shown(first)).toMatchObject({columns: ["HeLa · DMSO"], loose: ["b", "c", "d"]});
    // Only the cell lines are known: they are the columns.
    expect(shown(experiment({a: ["", "Rep1", "hela"], b: ["", "Rep1", "a549"]}))).toMatchObject({columns: ["HELA", "A549"], rows: ["Rep1: a | b"], loose: []});
    expect(shown(experiment({a: ["", "Rep1"], b: ["", "Rep2"]}))).toMatchObject({columns: [], loose: ["a", "b"]});
  });

  it("makes a new group from a new name, and joins the group that has the name", () => {
    expect(shown(moveTo(start, ["b"], "groups", " Drug +  rescue ")).columns).toEqual(["DMSO", "Drug", "Drug + rescue"]);
    const back = moveTo(moveTo(start, ["b"], "groups", "Drug + rescue"), ["b"], "groups", "Drug");
    expect(shown(back)).toEqual(shown(start));
  });

  it("forgets a group that has no image, and with it the control", () => {
    const moved = moveTo(setControl(start, start.groups[0].id), ["a", "c"], "groups", "Washout");
    expect(shown(moved).columns).toEqual(["Drug", "Washout"]);
    expect(moved.control_group_id).toBeNull();
  });

  it("keeps an image whose place is not known", () => {
    expect(shown(move(start, ["d"], {group_id: null})).loose).toEqual(["d"]);
    expect(shown(move(start, ["d"], {unit_id: null})).rows).toEqual(["Rep1: a | b", "Rep2: c | ", "?:  | d"]);
    expect(shown(start, ["a", "b", "new"]).loose).toEqual(["new"]);
  });

  it("does nothing without a name or without images", () => {
    expect(moveTo(start, ["a"], "groups", "  ")).toBe(start);
    expect(moveTo(start, [], "groups", "New")).toBe(start);
  });
});

describe("names", () => {
  const start = experiment({a: ["DMSO", "Rep1"], b: ["Drug", "Rep1"], c: ["dmso", "Rep2"]});

  it("renames in place, and joins two groups that get one name", () => {
    expect(shown(rename(start, "groups", start.groups[1].id, "Drug 1 µM")).columns).toEqual(["DMSO", "Drug 1 µM", "dmso"]);
    const joined = rename(setControl(start, start.groups[2].id), "groups", start.groups[2].id, "DMSO");
    expect(shown(joined)).toMatchObject({columns: ["DMSO *", "Drug"], rows: ["Rep1: a | b", "Rep2: c | "]});
  });

  it("joins two runs of one name, and two animals of one name only within a group", () => {
    expect(shown(rename(start, "units", start.units![1].id, "Rep1")).rows).toEqual(["Rep1: a | b | c"]);
    const mice: Experiment = {...experiment({a: ["WT", "m1"], b: ["WT", "m2"], c: ["KO", "m3"]}), unit: "animal"}, [first, second, third] = mice.units!;
    expect(shown(rename(mice, "units", second.id, first.label)).stacks).toEqual([["m1: a b"], ["m3: c"]]);
    expect(shown(rename(mice, "units", third.id, first.label)).stacks).toEqual([["m1: a", "m2: b"], ["m1: c"]]);
  });

  it("makes names that can be saved, and ids of their own", () => {
    expect(nameOf(" a\t b\u0000 ")).toBe("a b");
    expect(nameOf("\ud83d x")).toBe("x");
    expect([...nameOf("核".repeat(200))].length).toBe(80);
    expect(idFor("Drug 1 µM", new Set())).toBe("Drug-1-M");
    expect(idFor("対照", new Set(["item", "item-2"]))).toBe("item-3");
  });

  it("puts a group elsewhere", () => {
    const [dmso, drug, other] = start.groups.map(({id}) => id);
    expect(putBefore(start, other, drug).groups.map(({id}) => id)).toEqual([dmso, other, drug]);
    expect(putBefore(start, dmso, null).groups.map(({id}) => id)).toEqual([drug, other, dmso]);
  });
});

describe("animals", () => {
  const start = experiment({a: ["WT"], b: ["WT"], c: ["KO"], d: ["KO"]});

  it("counts every image as an animal, numbered within its group", () => {
    const mice = apart(start, ["a", "b", "c", "d"]);
    expect(mice.unit).toBe("animal");
    expect(shown(mice).stacks).toEqual([["1: a", "2: b"], ["1: c", "2: d"]]);
  });

  it("puts images of one animal together, side by side when it holds several groups", () => {
    const sides = together(together(start, ["a", "c"], "animal", "mouse 1"), ["b", "d"], "animal", "mouse 2");
    expect(shown(sides)).toMatchObject({rows: ["mouse 1: a | c", "mouse 2: b | d"]});
  });
});

describe("a further difference", () => {
  const start = experiment({a: ["DMSO", "Rep1", "hela"], b: ["Drug", "Rep1", "hela"], c: ["DMSO", "Rep1", "a549"], d: ["Drug", "Rep1", "a549"]});

  it("gives every level its own groups", () => {
    expect(shown(start)).toMatchObject({columns: ["HELA · DMSO", "HELA · Drug", "A549 · DMSO", "A549 · Drug"], rows: ["Rep1: a | b | c | d"]});
    expect(shown(move(start, ["d"], {level_id: null})).loose).toEqual(["d"]);
  });

  it("is gone when one level is left", () => {
    const one = rename(start, "levels", "a549", "HELA");
    expect(one.second).toBeNull();
    expect(shown(one)).toMatchObject({columns: ["DMSO", "Drug"], rows: ["Rep1: a c | b d"]});
  });
});

it("lays out thousands of images at once", () => {
  const ids = Array.from({length: 5000}, (_, index) => `f${index}`), started = performance.now();
  const value = apart({...EMPTY, groups: [{id: "g", label: "WT"}, {id: "h", label: "KO"}], fields: Object.fromEntries(ids.map((id, index) => [id, {group_id: index % 2 ? "g" : "h", level_id: null, unit_id: null}]))}, ids);
  expect(gridOf(value, ids).stacks.map(stack => stack.length)).toEqual([2500, 2500]);
  expect(performance.now() - started).toBeLessThan(5000);
});
