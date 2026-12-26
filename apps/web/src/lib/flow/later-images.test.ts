import {describe, expect, it} from "vitest";
import {EMPTY, gridOf, move, moveTo, rename, setControl, shift, type Experiment} from "./experiment";
import type {NamedImage} from "./image-names";
import {told, withImages} from "./later-images";
import {sameExperiment} from "./merge";

/** Every image with its path for a name; `day`: the day that the files of a folder record. */
const named = (paths: readonly string[], day: (path: string) => string | null = () => null): NamedImage[] => paths.map(path => ({id: path, paths: [path], day: day(path)}));
const files = (runs: readonly string[], groups: readonly string[], count = 2) => runs.flatMap(run => groups.flatMap(group => Array.from({length: count}, (_, index) => `${run}/${group}_${index + 1}.czi`)));
/** The steps in which folders are added, one after the other, with what the researcher does in between. */
const inSteps = (steps: ReadonlyArray<readonly NamedImage[] | ((own: Experiment) => Experiment)>) => {
  const images: NamedImage[] = [];
  return steps.reduce<Experiment>((own, step) => {if (typeof step === "function") return step(own);images.push(...step);return withImages(images, own);}, EMPTY);
};
const shown = (experiment: Experiment) => {
  const grid = gridOf(experiment, Object.keys(experiment.fields ?? {}).sort());
  return {columns: grid.columns.map(({group, level, control}) => `${level ? `${level.label} · ` : ""}${group.label}${control ? " *" : ""}`), rows: grid.rows?.map(({unit, cells}) => `${unit?.label ?? "?"} ${cells.map(cell => cell.length).join("/")}`), loose: grid.loose.length};
};

describe("a folder that is added a week later", () => {
  it("gives the run of the first week its name as well: one date alone had told nothing", () => {
    const first = named(files(["20240512"], ["DMSO", "10uM"])), second = named(files(["20240519"], ["DMSO", "10uM"]));
    expect(shown(inSteps([first]))).toEqual({columns: ["DMSO *", "10uM"], rows: ["? 2/2"], loose: 0});
    expect(shown(inSteps([first, second]))).toEqual({columns: ["DMSO *", "10uM"], rows: ["20240512 2/2", "20240519 2/2"], loose: 0});
  });
  it("gives the group of the first images as well, and the control", () => {
    const own = inSteps([named(files(["x"], ["DMSO"])), named(files(["x"], ["Drug"]))]);
    expect(shown(own)).toMatchObject({columns: ["DMSO *", "Drug"], loose: 0});
    expect(shown(inSteps([named(files(["x"], ["Drug"])), named(files(["x"], ["DMSO"]))]))).toMatchObject({columns: ["DMSO *", "Drug"], loose: 0});
  });
  it("stands where its dose belongs, unless the researcher put the groups in an order of their own", () => {
    const first = named(files(["Rep1", "Rep2"], ["DMSO", "10uM"])), more = named(files(["Rep1", "Rep2"], ["1uM"]));
    expect(shown(inSteps([first, more])).columns).toEqual(["DMSO *", "1uM", "10uM"]);
    expect(shown(inSteps([first, own => shift(own, own.groups[0].id, 1), more])).columns).toEqual(["10uM", "DMSO *", "1uM"]);
  });
  it("is the same as all folders chosen at once, however they are cut", () => {
    const folders = (["20240512", "20240519", "20240602"] as const).map(day => named(files([day], ["DMSO", "0.1uM", "1uM"], 2)));
    const whole = inSteps([folders.flat()]);
    for (const order of [[0, 1, 2], [2, 1, 0], [1, 0, 2]]) expect(shown(inSteps(order.map(at => folders[at])))).toEqual(shown(whole));
    const lines = ["HeLa", "A549"].map(line => named(files(["Rep1", "Rep2"], ["DMSO", "ActD"]).map(path => path.replace("/", `/${line}/`))));
    expect(shown(inSteps(lines))).toEqual(shown(inSteps([lines.flat()])));
    // The times were the groups while there was one genotype; with two they are the further difference.
    const times = ["WT", "KO"].map(line => named(["24h", "48h"].flatMap(time => [1, 2].map(image => `x/${line}_${time}_${image}.tif`))));
    expect(shown(inSteps(times))).toEqual(shown(inSteps([times.flat()])));
    expect(shown(inSteps(times)).columns).toEqual(["24h · WT *", "24h · KO", "48h · WT *", "48h · KO"]);
  });
  it("may be chosen alone, where the ones before were chosen with the folder around them", () => {
    const day = (path: string) => `2024-${/(\d\d)(\d\d)\//.exec(path)!.slice(1).join("-")}`, first = named(files(["inhibitor/0512", "inhibitor/0519"], ["DMSO", "10uM"]), day), later = named(files(["0602"], ["DMSO", "10uM"]), day);
    expect(shown(inSteps([first, later]))).toEqual({columns: ["DMSO *", "10uM"], rows: ["0512 2/2", "0519 2/2", "0602 2/2"], loose: 0});
  });
});

describe("a number that the days in the files explain", () => {
  const day = (path: string) => ({"0512": "2024-05-12", "0519": "2024-05-19"})[path.split("/")[0]] ?? null, paths = files(["0512", "0519"], ["DMSO", "0.1uM", "1uM"], 1);
  it("is the day of a run", () => {
    expect(shown(told(named(paths, day))).rows).toEqual(["0512 1/1/1", "0519 1/1/1"]);
    expect(told(named(paths, day)).units).toEqual([{id: "0512", label: "0512", read_from: {place: "folder", text: "0512"}}, {id: "0519", label: "0519", read_from: {place: "folder", text: "0519"}}]);
  });
  it("stays open where the files say another day, none, or the same one", () => {
    for (const other of [() => null, () => "2024-05-12", (path: string) => day(path)!.replace("05-19", "05-20")]) expect(shown(told(named(paths, other))).rows).toEqual(["? 2/2/2"]);
    // Every group on a day of its own: nothing is compared within a day.
    expect(shown(told(named(["0512/DMSO_1.czi", "0512/DMSO_2.czi", "0519/Drug_1.czi", "0519/Drug_2.czi"], day))).rows).toEqual(["? 2/2"]);
  });
});

describe("what the researcher has given", () => {
  const week = (day: string) => named(files([day], ["DMSO", "10uM"]));
  it("stays: runs, groups, names, and an image that was taken out of its run", () => {
    const own = inSteps([week("20240512"), all => moveTo(all, Object.keys(all.fields!), "units", "1回目"), week("20240519")]);
    expect(shown(own).rows).toEqual(["1回目 2/2", "20240519 2/2"]);
    const corrected = inSteps([[...week("20240512"), ...week("20240519")], all => move(all, ["20240512/DMSO_1.czi"], {unit_id: null}), all => move(all, ["20240519/DMSO_1.czi"], {group_id: "10uM"}), all => rename(all, "groups", "10uM", "10 µM"), week("20240602")]);
    expect(shown(corrected)).toEqual({columns: ["DMSO *", "10 µM"], rows: ["20240512 1/2", "20240519 1/3", "20240602 2/2", "? 1/0"], loose: 0});
  });
  it("holds for later images: a group that was joined to another, a run that was called otherwise", () => {
    const own = inSteps([named(files(["Rep1", "Rep2"], ["DMSO", "Vehicle", "Drug"])), all => rename(all, "groups", "Vehicle", "DMSO"), all => rename(all, "units", "Rep1", "May"), named(files(["Rep3"], ["DMSO", "Vehicle", "Drug"])), named(["Rep1/Drug_3.czi"])]);
    expect(shown(own)).toEqual({columns: ["DMSO", "Drug"], rows: ["May 4/3", "Rep2 4/2", "Rep3 4/2"], loose: 0});
  });
  it("is asked for nothing twice: the control that was taken away does not come back", () => {
    const own = inSteps([week("20240512"), all => setControl(all, null), week("20240519")]);
    expect(own.control_group_id).toBeNull();
  });
  it("divides the later images like the ones before", () => {
    const by = (runs: Record<string, string>) => (all: Experiment) => Object.entries(runs).reduce((own, [folder, name]) => moveTo(own, Object.keys(own.fields!).filter(id => id.startsWith(folder)), "units", name), all);
    const weeks = (folders: readonly string[], count = 1) => named(files(folders, ["DMSO", "1uM", "10uM"], count));
    expect(shown(inSteps([weeks(["n1", "n2"]), by({n1: "n1", n2: "n2"}), weeks(["n3"])])).rows).toEqual(["n1 1/1/1", "n2 1/1/1", "n3 1/1/1"]);
    expect(shown(inSteps([weeks(["0512", "0519"], 2), by({"0512": "May 12", "0519": "May 19"}), weeks(["0602"], 2)])).rows).toEqual(["0602 2/2/2", "May 12 2/2/2", "May 19 2/2/2"]);
    // One run says too little, unless it is called like its folder.
    expect(shown(inSteps([weeks(["0512"]), by({"0512": "first"}), weeks(["0519"])])).rows).toEqual(["first 1/1/1", "? 1/1/1"]);
    expect(shown(inSteps([weeks(["0512"]), by({"0512": "0512"}), weeks(["0519"])])).rows).toEqual(["0512 1/1/1", "0519 1/1/1"]);
    // A folder that is not called like the others may hold more pictures of one of them.
    expect(shown(inSteps([weeks(["n1", "n2"]), by({n1: "n1", n2: "n2"}), weeks(["box3"])])).rows).toEqual(["n1 1/1/1/0/0/0", "n2 1/1/1/0/0/0", "? 0/0/0/1/1/1"]);
  });
  it("keeps the groups of a finished figure when a file comes that is called otherwise", () => {
    const first = named(files(["Rep1", "Rep2", "Rep3"], ["DMSO", "10uM"])), before = inSteps([first]);
    for (const path of ["Rep3/overview.czi", "scale bar.tif", "old/2019/HeLa mock 3.lif", "Rep3/DMSO_1_crop.czi"]) {
      const {fields = {}} = inSteps([first, named([path])]);
      expect([path, Object.fromEntries(Object.entries(fields).filter(([id]) => id !== path))]).toEqual([path, before.fields]);
    }
  });
});

it("changes nothing when nothing comes", () => {
  for (const paths of [files(["Rep1", "Rep2"], ["DMSO", "Drug"]), files(["0512", "0519"], ["DMSO", "Drug"], 1), ["WT/mouse1/1.tif", "WT/mouse2/1.tif", "KO/mouse1/1.tif", "KO/mouse2/1.tif"], ["a.tif", "b.tif"]]) {
    const own = inSteps([named(paths)]), corrected = moveTo(own, [paths[0]], "groups", "Rescue");
    for (const experiment of [own, corrected]) expect(sameExperiment(withImages(named(paths), experiment), experiment)).toBe(true);
  }
});
