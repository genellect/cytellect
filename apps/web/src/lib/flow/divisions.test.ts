import {describe, expect, it} from "vitest";
import {divideBy, namesOfParts, offerOf, waysFor} from "./divisions";
import {gridOf, moveTo, type Experiment} from "./experiment";
import {inOneTree, readNames, type NamedImage} from "./image-names";
import {told} from "./later-images";

const named = (paths: readonly string[], day: (path: string) => string | null = () => null): NamedImage[] => paths.map(path => ({id: path, paths: [path], day: day(path)}));
const files = (runs: readonly string[], groups: readonly string[], count = 2) => runs.flatMap(run => groups.flatMap(group => Array.from({length: count}, (_, index) => `${run}/${group}_${index + 1}.czi`)));
const offered = (images: readonly NamedImage[], experiment = told(images)) => offerOf(experiment, images, readNames(inOneTree(images)));
const rows = (experiment: Experiment) => gridOf(experiment, Object.keys(experiment.fields ?? {})).rows?.map(({unit, cells}) => `${unit?.label ?? "?"} ${cells.map(cell => cell.length).join("/")}`);
const run = (own: Experiment, folder: string, name = folder) => moveTo(own, Object.keys(own.fields!).filter(id => id.startsWith(folder)), "units", name);

describe("the one thing that is offered", () => {
  it("is what a mark most probably means, also where every image has a mark of its own", () => {
    for (const [paths, text] of [[files(["0512", "0519", "0602"], ["DMSO", "1uM"]), "0512、0519、0602 を、3 回の実験にする"], [files(["0512", "0519"], ["DMSO", "1uM", "10uM"], 1), "0512、0519 を、2 回の実験にする"],
      [files(["n1", "n2", "n3"], ["DMSO", "1uM", "10uM"], 1), "n1、n2、n3 を、3 回の実験にする"], [["DMSO", "Drug"].flatMap(group => ["n1", "n2", "n3"].map(mark => `x/${group}_${mark}.czi`)), "n1、n2、n3 を、3 回の実験にする"],
      // Somebody threw the first picture away.
      [["0512", "0519"].flatMap(day => ["DMSO", "10uM"].flatMap(group => [2, 3].map(image => `${day}/${group}_${image}.czi`))), "0512、0519 を、2 回の実験にする"],
      [["before", "after"].flatMap(group => [1, 2, 3, 4].map(patient => `biopsy/P${patient}_${group}.tif`)), "P1〜P4 を、4 つの個体にする"]] as const) expect([paths[0], offered(named(paths))?.text]).toEqual([paths[0], text]);
  });
  it("is nothing where only the pictures are counted, or a place on a plate", () => {
    for (const paths of [["control", "treated"].flatMap(group => [1, 2, 3].map(image => `ki67/${group}/Image ${image}.czi`)), ["DMSO", "Drug"].flatMap(group => [1, 2, 3].map(image => `x/${group}_${image}.czi`)), files(["Rep1", "Rep2"], ["DMSO", "Drug"]),
      ["B", "C"].flatMap(row => ["02", "03"].flatMap(column => [1, 2].map(site => `x/EdU_${row}${column}_s${site}_w1.tif`)))]) expect([paths[0], offered(named(paths))]).toEqual([paths[0], null]);
  });
  it("is the days that the files record, where the names say nothing", () => {
    const paths = ["DMSO", "Drug"].flatMap(group => [1, 2, 3, 4].map(image => `x/${group}_${image}.czi`)), offer = offered(named(paths, path => /[12]\./.test(path) ? "2024-05-12" : "2024-05-19"))!;
    expect(offer.text).toBe("撮った日 2024-05-12、2024-05-19 を、2 回の実験にする");
    expect(rows(offer.take(told(named(paths))))).toEqual(["2024-05-12 2/2", "2024-05-19 2/2"]);
    // One group on one day and the other on the next: nothing would be compared within a day.
    expect(offered(named(paths, path => path.includes("DMSO") ? "2024-05-12" : "2024-05-19"))).toBeNull();
  });
  it("speaks of the images without a run alone, and leaves the others where they are", () => {
    const images = named(files(["0512", "0519", "0602"], ["DMSO", "1uM"])), some = run(run(told(images), "0512", "1回目"), "0519"), offer = offered(images, some)!;
    expect(offer.text).toBe("0602 を、もう 1 回の実験にする");
    expect(rows(offer.take(some))).toEqual(["1回目 2/2", "0519 2/2", "0602 2/2"]);
    // The rest of a run that is there already.
    const rest = moveTo(told(images), files(["0512", "0519"], ["DMSO"]), "units", "0512"), more = offered(images, rest)!;
    expect(more.text).toBe("残りの 8 枚を、0512、0519、0602 の回に分ける");
    expect(rows(more.take(rest))).toEqual(["0512 4/2", "0519 0/2", "0602 2/2"]);
    expect(offered(images, run(some, "0602"))).toBeNull();
  });
  it("is a group where the names tell none, and takes its place among the doses", () => {
    const images = named(["C1", "C2", "C3", "T1", "T2", "T3"].flatMap(mark => [1, 2].map(image => `x/${mark}_${image}.tif`))), offer = offered(images)!;
    expect(offer.text).toBe("C、T を、2 つの群にする");
    expect(offer.take(told(images)).groups.map(({label}) => label)).toEqual(["C", "T"]);
  });
});

describe("what is offered for images that were chosen", () => {
  const ways = (images: readonly NamedImage[], chosen = images.map(({id}) => id), experiment = told(images)) => waysFor(chosen, images, experiment, readNames(inOneTree(images))).map(way => `${way.by}: ${namesOfParts(way).join(", ")}`);
  it("is their folders, the marks of their names and the days of their files, each division once", () => {
    // A dish may be a culture of its own, or not: it is there to be chosen, and never offered by itself.
    const dishes = named(files(["x/dish1", "x/dish2"], ["DMSO", "Drug"]), path => path.startsWith("x/dish1") ? "2024-05-12" : "2024-05-19");
    expect([ways(dishes), offered(named(files(["x/dish1", "x/dish2"], ["DMSO", "Drug"])))]).toEqual([["folder: dish1, dish2"], null]);
    expect(ways(named(["DMSO", "Drug"].flatMap(group => [1, 2, 3, 4].map(image => `x/${group}/${image}.czi`)), path => /[12]\./.test(path) ? "2024-05-12" : "2024-05-19"))).toEqual(["day: 2024-05-12, 2024-05-19"]);
    expect(ways(named(["ctrl", "drug"].flatMap(group => [1, 2, 3].flatMap(culture => [1, 2, 3].map(image => `ki67/${group}${culture}-${image}.czi`)))))).toEqual(["name: 1, 2, 3"]);
  });
  it("is the name of their folder, where the others lie in another one", () => {
    const images = named(files(["x/dish1", "x/dish2"], ["DMSO", "Drug"]));
    expect(ways(images, files(["x/dish2"], ["DMSO", "Drug"]))).toEqual(["folder: dish2"]);
  });
  it("is nothing that goes with the groups, or that all images have", () => {
    expect(ways(named(["DMSO", "Drug"].flatMap(group => [1, 2].map(image => `x/${group}/${image}.czi`))))).toEqual([]);
    // Two words for folders are a further difference already, such as two cell lines.
    expect(ways(named(files(["x/HeLa", "x/A549"], ["DMSO", "Drug"])))).toEqual([]);
  });
});

it("gives an animal of the same name in another group as another one", () => {
  const images = named(["WT", "KO"].flatMap(group => [1, 2].flatMap(mouse => [1, 2].map(image => `x/${group}_${mouse}_${image}.tif`)))), parts = new Map(images.map(({id}) => [id, {key: id.split("_")[1], label: id.split("_")[1]}]));
  const own = divideBy(told(images), {kind: "animal", by: "name", parts}, images.map(({id}) => id));
  expect([own.unit, own.units!.map(({label}) => label)]).toEqual(["animal", ["1", "1", "2", "2"]]);
});
