import {describe, expect, it} from "vitest";
import {readExperiment} from "../workspace/experiment-reading";
import {gridOf} from "./experiment";
import {fromReading} from "./from-reading";
import {namesOf, offerOf, readNames} from "./image-names";

const read = (paths: readonly string[]) => readExperiment(paths.map(path => ({id: path, key: path.replace(/\.[^./]+$/, ""), paths: [path]})));
const DAYS = ["0512", "0519", "0602"].flatMap(day => ["DMSO", "1uM"].flatMap(group => [1, 2].map(image => `${day}/${group}_${image}.czi`)));

describe("the names of an image", () => {
  it("are its files, and the picture's own name in a file that holds several", () => {
    expect(namesOf(["Rep1/DMSO_1.tif"], null)).toEqual(["Rep1/DMSO_1.tif"]);
    expect(namesOf(["0612/IR.lif"], "siCtrl/Series003")).toEqual(["0612/IR/siCtrl/Series003.lif"]);
    expect(namesOf(["scan"], "Position 2")).toEqual(["scan/Position 2"]);
  });
  it("tell the groups of the pictures in one file", () => {
    const experiment = fromReading(read(["siCtrl", "siA"].flatMap(group => ["Rep1", "Rep2"].flatMap(run => [1, 2].map(image => namesOf(["IR.lif"], `${group}/${run}/Series00${image}`)[0])))));
    const grid = gridOf(experiment, Object.keys(experiment.fields ?? {}));
    expect(grid.columns.map(({group}) => group.label)).toEqual(["siCtrl", "siA"]);expect(grid.rows?.map(({unit}) => unit?.label)).toEqual(["Rep1", "Rep2"]);
  });
});

describe("the reading of all names", () => {
  it("is the same while the images come and get the ids of the service", () => {
    const coming = readNames(DAYS.map(path => ({id: `coming ${path}`, paths: [path]}))), here = readNames([...DAYS].reverse().map((path, index) => ({id: `f${index}`, paths: [path]})));
    expect(here.groups).toBe(coming.groups);
    expect(here.fields.get("f0")).toBe(coming.fields.get(`coming ${DAYS.at(-1)}`));
    expect([...here.proposal!.units.keys()]).toEqual(DAYS.map((_, index) => `f${index}`));
  });
  it("is another one when an image is added", () => {
    const before = readNames(DAYS.map(path => ({id: path, paths: [path]}))), after = readNames([...DAYS, "0512/10uM_1.czi", "0519/10uM_1.czi"].map(path => ({id: path, paths: [path]})));
    expect(before.groups).toHaveLength(2);expect(after.groups).toHaveLength(3);
  });
});

describe("what a mark most probably means", () => {
  it("is offered in words, and done when it is taken", () => {
    const reading = read(DAYS), experiment = fromReading(reading), offer = offerOf(reading.proposal, experiment)!;
    expect(gridOf(experiment, DAYS).rows?.map(({unit}) => unit)).toEqual([null]);
    expect(offer.text).toBe("0512、0519、0602 を、3 回の実験にする");
    const next = offer.take(experiment);
    expect(next).toMatchObject({unit: "run", units: [{label: "0512", read_from: {place: "folder", text: "0512"}}, {label: "0519"}, {label: "0602"}]});
    expect(gridOf(next, DAYS).rows?.map(({unit, cells}) => [unit?.label, cells.map(cell => cell.length)])).toEqual([["0512", [2, 2]], ["0519", [2, 2]], ["0602", [2, 2]]]);
    // It stands there once: the images have a run now.
    expect(offerOf(reading.proposal, next)).toBeNull();
  });
  it("is not offered where nothing was proposed", () => {
    const reading = read(DAYS.map(path => path.replace("0512", "Rep1").replace("0519", "Rep2").replace("0602", "Rep3")));
    expect(offerOf(reading.proposal, fromReading(reading))).toBeNull();
  });
});
