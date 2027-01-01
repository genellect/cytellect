import {describe, expect, it} from "vitest";
import {readExperiment} from "../workspace/experiment-reading";
import {gridOf} from "./experiment";
import {fromReading} from "./from-reading";
import {inOneTree, namesOf, readNames} from "./image-names";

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

describe("a folder that is chosen alone", () => {
  const tree = (...folders: string[]) => inOneTree(folders.map(folder => ({id: folder, paths: [`${folder}/DMSO_1.czi`]}))).map(({paths}) => paths[0].replace("/DMSO_1.czi", ""));
  it("goes to the place of those that are called like it", () => {
    expect(tree("inhibitor/0512", "inhibitor/0519", "0602")).toEqual(["inhibitor/0512", "inhibitor/0519", "inhibitor/0602"]);
    expect(tree("lab/ki67/n1", "lab/ki67/n2", "n3", "ki67/n4")).toEqual(["lab/ki67/n1", "lab/ki67/n2", "lab/ki67/n3", "lab/ki67/n4"]);
    // First the folder of one day, a week later the one around it with the next day in it.
    expect(tree("0512", "inhibitor/0519")).toEqual(["inhibitor/0512", "inhibitor/0519"]);
  });
  it("stays as it is where it is called like the folder around the others, or like none", () => {
    for (const folders of [["exp1/n1", "exp1/n2", "exp2"], ["exp/HeLa", "A549"], ["0512", "0519"], ["a/0512", "b/0519", "0602"], ["inhibitor/0512", "7"], ["inhibitor/0512", ""]]) expect(tree(...folders)).toEqual(folders);
  });
});
