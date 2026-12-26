import {describe, expect, it} from "vitest";
import {readExperiment} from "../workspace/experiment-reading";
import {gridOf, move, rename} from "./experiment";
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
  it("puts images that come later beside the others, and leaves what was corrected", () => {
    const before = fromReading(read(images(RUNS.slice(0, 2), ["DMSO", "ActD"])));
    const corrected = move(rename(before, "groups", before.groups[1].id, "Actinomycin D"), ["Rep1-DMSO-DMSO_1-tif"], {group_id: before.groups[1].id});
    const after = fromReading(read(images(RUNS, ["DMSO", "ActD"])), corrected);
    expect(shown(after)).toEqual({columns: ["DMSO *", "Actinomycin D"], rows: ["Rep1 1/3", "Rep2 2/2", "Rep3 2/2"], stacks: undefined, loose: 0});
    expect(after.units!.map(({label}) => label)).toEqual(RUNS);
  });
  it("gives the images placed before their side of a further difference that comes later", () => {
    const paths = ["HeLa", "A549"].flatMap(line => images(RUNS, ["DMSO", "ActD"]).map(path => path.replace("/", `/${line}/`)));
    const before = fromReading(read(paths.filter(path => path.includes("HeLa")))), after = fromReading(read(paths), before);
    expect(before.second).toBeNull();
    expect(shown(after)).toMatchObject({columns: expect.arrayContaining(["HeLa DMSO *", "A549 ActD"]), rows: ["Rep1 2/2/2/2", "Rep2 2/2/2/2", "Rep3 2/2/2/2"], loose: 0});
  });
  it("leaves empty what the names do not tell", () => {
    expect(fromReading(read(["a.tif", "b.tif"]))).toMatchObject({groups: [], control_group_id: null, second: null});
  });
});
