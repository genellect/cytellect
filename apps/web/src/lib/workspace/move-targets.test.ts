import {describe, expect, it} from "vitest";
import {addRun, assignEach, emptyDesign, type ExperimentDesign} from "./experiment-design";
import {placesFor} from "./move-targets";

const paths = ["0522", "0523"].flatMap(day => ["WT", "KO"].map(group => `${day}/${group}_1.tif`)), base = addRun(emptyDesign("pair"), {label: "0522"}), run = base.runs![0].id;
const design = assignEach(base, paths.map(id => [id, {run_id: run, group_id: id.includes("WT") ? "group-1" : "group-2", sample: "s"}])), unused = [{where: "□/", marks: ["0522", "0523"].map(mark => ({mark, ids: paths.filter(id => id.startsWith(mark))}))}];
const placed = (own: ExperimentDesign) => Object.fromEntries(Object.entries(own.fields!).map(([id, place]) => [id, `${own.runs!.find(({id: at}) => at === place.run_id)!.label} ${own.groups.find(({id: at}) => at === place.group_id)!.label}`]));
const target = (own: ExperimentDesign, ids: readonly string[], label: string) => placesFor(own, ids, unused).find(value => value.label === label)!;

describe("where picked images can be moved in one step", () => {
  it("a new run is called like the mark, and every image keeps its group and its sample", () => {
    const next = target(design, unused[0].marks[1].ids, "新しい実験回：0523").apply();
    expect(placed(next)).toEqual({"0522/WT_1.tif": "0522 対照", "0522/KO_1.tif": "0522 処理", "0523/WT_1.tif": "0523 対照", "0523/KO_1.tif": "0523 処理"});
    expect(next.fields!["0523/WT_1.tif"].sample).toBe("s");
  });
  it("several marks make a run each, and one that is there is used", () => {
    const next = target(design, paths, "新しい実験回：0522、0523").apply();
    expect(next.runs!.map(({label}) => label)).toEqual(["0522", "0523"]);expect(placed(next)["0523/KO_1.tif"]).toBe("0523 処理");
  });
  it("a new group comes where the design can hold one", () => {
    expect(placesFor(design, paths.slice(0, 1), unused).some(({label}) => label.startsWith("新しい群"))).toBe(false);
    const single = assignEach(addRun(emptyDesign("single"), {label: "R"}), paths.map(id => [id, {run_id: "R", group_id: "group-1"}])), next = target(single, unused[0].marks[1].ids, "新しい群：0523").apply();
    expect(next.layout).toBe("pair");expect(placed(next)["0523/WT_1.tif"]).toBe("R 0523");
    // All images of a group that move leave it empty: it takes the new name.
    expect(target(design, ["0522/KO_1.tif", "0523/KO_1.tif"], "新しい群：群 3").apply().groups.map(({label}) => label)).toEqual(["対照", "群 3"]);
  });
  it("without a mark the run has the next number, and thousands are taken out at once", () => {
    expect(placesFor(design, [paths[0], paths[3]], unused)[0].label).toBe("新しい実験回：実験回 2");
    const ids = Array.from({length: 5000}, (_, at) => `i${at}`), large = assignEach(base, ids.map(id => [id, {run_id: run, group_id: "group-1"}])), started = process.cpuUsage();
    expect(Object.keys(target(large, ids.slice(0, 2500), "割り当てを外す").apply().fields!)).toHaveLength(2500);
    const {user, system} = process.cpuUsage(started);expect((user + system) / 1000).toBeLessThan(1000);
  });
});
