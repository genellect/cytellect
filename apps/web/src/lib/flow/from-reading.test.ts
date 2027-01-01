import {describe, expect, it} from "vitest";
import {readExperiment} from "../workspace/experiment-reading";
import {gridOf} from "./experiment";
import {fromReading} from "./from-reading";

const read = (paths: readonly string[]) => readExperiment(paths.map(path => ({id: path.replace(/\W+/g, "-"), key: path.replace(/\.tif$/, ""), paths: [path]})));
const shown = (experiment: ReturnType<typeof fromReading>) => {
  const grid = gridOf(experiment, Object.keys(experiment.fields ?? {}).sort());
  return {columns: grid.columns.map(({group, level, control}) => `${level ? `${level.label} ` : ""}${group.label}${control ? " *" : ""}`),
    rows: grid.rows?.map(({unit, cells}) => `${unit?.label ?? "?"} ${cells.map(cell => cell.length).join("/")}`), stacks: grid.rows ? undefined : grid.stacks.map(stack => stack.map(({unit, images}) => `${unit?.label ?? "?"} ${images.length}`)), loose: grid.loose.length};
};
const RUNS = ["Rep1", "Rep2", "Rep3"], images = (runs: readonly string[], groups: readonly string[], count = 2) => runs.flatMap(run => groups.flatMap(group => Array.from({length: count}, (_, index) => `${run}/${group}/${group}_${index + 1}.tif`)));

describe("the experiment that the names tell", () => {
  it("puts the images by group and run, with the control and where the run was read", () => {
    const experiment = fromReading(read(images(RUNS, ["DMSO", "ActD"])));
    expect(shown(experiment)).toEqual({columns: ["DMSO *", "ActD"], rows: ["Rep1 2/2", "Rep2 2/2", "Rep3 2/2"], stacks: undefined, loose: 0});
    expect(experiment).toMatchObject({version: "2.0.0", unit: "run", second: null, units: [{label: "Rep1", read_from: {place: "folder", text: "Rep1"}}, {label: "Rep2"}, {label: "Rep3"}]});
  });
  it("puts the runs in the order in which their names count, however the images came", () => {
    const runs = ["Rep10", "Rep2", "Rep1"], experiment = fromReading(readExperiment(images(runs, ["DMSO", "ActD"]).map((path, index) => ({id: `f${99 - index}`, key: path.replace(/\.tif$/, ""), paths: [path]}))));
    expect(experiment.units!.map(({label}) => label)).toEqual(["Rep1", "Rep2", "Rep10"]);
  });
  it("keeps animals of one number in different groups apart", () => {
    const experiment = fromReading(read(["WT", "KO"].flatMap(group => [1, 2, 3].flatMap(mouse => [1, 2].map(image => `${group}/mouse${mouse}/${image}.tif`)))));
    expect(experiment.unit).toBe("animal");
    expect(experiment.units).toHaveLength(6);
    expect(shown(experiment)).toMatchObject({rows: undefined, stacks: [["mouse1 2", "mouse2 2", "mouse3 2"], ["mouse1 2", "mouse2 2", "mouse3 2"]]});
  });
  it("leaves empty what the names do not tell", () => {
    expect(fromReading(read(["a.tif", "b.tif"]))).toMatchObject({groups: [], control_group_id: null, second: null});
  });
});
