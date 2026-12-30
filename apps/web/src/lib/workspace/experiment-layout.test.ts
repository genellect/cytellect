import {describe, expect, it} from "vitest";
import {layoutOf} from "./experiment-layout";
import {readExperiment} from "./experiment-reading";

const layout = (...paths: string[]) => layoutOf(readExperiment(paths.map(path => ({id: path, paths: [path]}))));

describe("the names as an experiment design 2.0.0", () => {
  it("holds the groups with the control first, the further difference, the runs in their order and where they were read", () => {
    const paths = ["Rep10", "Rep2"].flatMap(run => ["24h", "48h"].flatMap(time => ["PTX", "DMSO"].map(group => `${run}/${time}/${group}_1.tif`))), own = layout(...paths);
    expect(own).toMatchObject({version: "2.0.0", groups: [{id: "DMSO", label: "DMSO"}, {id: "PTX", label: "PTX"}], control_group_id: "DMSO", second: {label: null, levels: [{label: "24h"}, {label: "48h"}]}, unit: "run"});
    expect(own.units).toEqual([{id: "Rep2", label: "Rep2", read_from: {place: "folder", text: "Rep2"}}, {id: "Rep10", label: "Rep10", read_from: {place: "folder", text: "Rep10"}}]);
    expect(own.fields["Rep10/48h/PTX_1.tif"]).toEqual({group_id: "PTX", level_id: "48h", unit_id: "Rep10"});
    expect(Object.keys(own.fields).sort()).toEqual([...paths].sort());
  });
  it("keeps animals of one name in two groups apart, and gives names without Latin letters an id of their own", () => {
    const own = layout(...["\u5bfe\u7167", "\u85ac"].flatMap(group => [1, 2].map(at => `${group}/mouse${at}/1.tif`)));
    expect(own.unit).toBe("animal");expect(own.units.map(({label}) => label)).toEqual(["mouse1", "mouse1", "mouse2", "mouse2"]);
    expect(new Set([...own.units, ...own.groups].map(({id}) => id)).size).toBeGreaterThanOrEqual(4);expect(new Set(own.units.map(({id}) => id)).size).toBe(4);
    expect(own.groups.map(({id}) => id)).toEqual(["item", "item-2"]);
  });
  it("fills nothing in: what the names leave open is null", () => {
    expect(layout("P1/1.tif", "P2/1.tif")).toEqual({version: "2.0.0", groups: [], control_group_id: null, second: null, unit: "run", units: [], fields: {"P1/1.tif": {group_id: null, level_id: null, unit_id: null}, "P2/1.tif": {group_id: null, level_id: null, unit_id: null}}});
  });
});
