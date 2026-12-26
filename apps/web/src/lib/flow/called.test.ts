import {describe, expect, it} from "vitest";
import {calledApart, inFolders, sourcesOf, whyCopied, type CalledImage} from "./called";
import {EMPTY, gridOf, rename, type Experiment} from "./experiment";
import {fromReading} from "./from-reading";
import {readNames} from "./image-names";
import {divideBy, waysFor} from "./divisions";

const image = (path: string, day: string | null = null): CalledImage => ({id: path, paths: [path], label: path.split("/").at(-1)!.replace(/\.[^.]*$/, ""), day});
const names = (...paths: string[]) => [...calledApart(paths.map(path => image(path))).values()];

describe("what images are called", () => {
  it("tells images of one name apart by the nearest folder that does it, and leaves the others as they are", () => {
    expect(names("x/0512/DMSO_1.czi", "x/0519/DMSO_1.czi", "x/0519/DMSO_2.czi")).toEqual(["0512/DMSO_1", "0519/DMSO_1", "DMSO_2"]);
    // The nearest folder is called alike in both runs.
    expect(names("a/Rep1/raw/01.czi", "a/Rep2/raw/01.czi")).toEqual(["Rep1/01", "Rep2/01"]);
    // One folder is not enough.
    expect(names("Rep1/DMSO/01.czi", "Rep1/ActD/01.czi", "Rep2/DMSO/01.czi", "Rep2/ActD/01.czi")).toEqual(["Rep1/DMSO/01", "Rep1/ActD/01", "Rep2/DMSO/01", "Rep2/ActD/01"]);
    expect(names("0512/DMSO_1.czi", "0512/DMSO_1.tif")).toEqual(["DMSO_1.czi", "DMSO_1.tif"]);
    // One of them was chosen without its folder.
    expect(names("DMSO_1.czi", "0519/DMSO_1.czi")).toEqual(["DMSO_1", "0519/DMSO_1"]);
  });
  it("puts them in the order of folder and name, as people count, however the browser handed them over", () => {
    const own = ["0519/DMSO_1", "0512/DMSO_10", "0602/a", "0512/DMSO_2", "0519/10uM_1", "0512/1uM_1"].map(path => image(path));
    expect(inFolders(own).map(({id}) => id)).toEqual(["0512/1uM_1", "0512/DMSO_2", "0512/DMSO_10", "0519/10uM_1", "0519/DMSO_1", "0602/a"]);
  });
});

describe("where a run has its name from", () => {
  const told = (experiment: Experiment, images: readonly CalledImage[]) => {const from = sourcesOf(gridOf(experiment, images.map(({id}) => id)).rows ?? [], images);return experiment.units!.map(({id, label}) => `${label}: ${from.get(id) ?? ""}`);};
  const files = (runs: string[], form: (run: string, group: string) => string) => runs.flatMap(run => ["DMSO", "10uM"].flatMap(group => [1, 2].map(at => image(`${form(run, group)}_${at}.czi`))));
  it("says whether it was the folder or the file", () => {
    const folders = files(["Rep1", "Rep2"], (run, group) => `exp/${run}/${group}`), single = files(["Rep1", "Rep2"], (run, group) => `exp/${group}_${run}`);
    expect(told(fromReading(readNames(folders)), folders)).toEqual(["Rep1: フォルダー名", "Rep2: フォルダー名"]);
    expect(told(fromReading(readNames(single)), single)).toEqual(["Rep1: ファイル名", "Rep2: ファイル名"]);
  });
  it("names the folder of a run that was called otherwise, so that two that were mixed up are seen", () => {
    const own = files(["0512", "0519"], (run, group) => `${run}/${group}`), reading = readNames(own), way = waysFor(own.map(({id}) => id), own, fromReading(reading), reading)[0];
    let experiment = divideBy(fromReading(reading), way, own.map(({id}) => id));
    expect(told(experiment, own)).toEqual(["0512: フォルダー名", "0519: フォルダー名"]);
    const [first, second] = experiment.units!;
    experiment = rename(rename(rename(experiment, "units", first.id, "x"), "units", second.id, "0512"), "units", first.id, "0519");
    expect(told(experiment, own).sort()).toEqual(["0512: フォルダー：0519", "0519: フォルダー：0512"]);
  });
  it("does not take a number that happens to be in the folder for its name", () => {
    const own = files(["0512", "0519"], (run, group) => `${run}/${group}`), experiment: Experiment = {...EMPTY, groups: [{id: "g", label: "g"}], units: [{id: "a", label: "1"}, {id: "b", label: "2"}], fields: Object.fromEntries(own.map(({id}) => [id, {group_id: "g", level_id: null, unit_id: id.startsWith("0512") ? "a" : "b"}]))};
    expect(told(experiment, own)).toEqual(["1: フォルダー：0512", "2: フォルダー：0519"]);
  });
});

describe("a picture with the content of another one", () => {
  const aside = (path: string, of: string) => ({id: "a", path, picture: null, why: "copy" as const, reason: `「${of}」と同じ中身`, count: 1, of, used: false}), here = ["0512/1uM_1.czi", "0519/1uM_1.czi", "0512/DMSO_1.czi"].map(path => image(path)), called = calledApart(here);
  it("is an image that is here already where its file was chosen again, also with a folder more", () => {
    expect(whyCopied(aside("0519/1uM_1.czi", "1uM_1"), here, called)).toBe("もう入っている画像");
    expect(whyCopied(aside("inhibitor/0519/1uM_1.czi", "1uM_1"), here, called)).toBe("もう入っている画像");
  });
  it("names the other one where two files are the same picture, and guesses nothing", () => {
    expect(whyCopied(aside("0602/DMSO_1.czi", "DMSO_1"), here, called)).toBe("「DMSO_1」と同じ中身");
    expect(whyCopied(aside("0602/1uM_1.czi", "1uM_1"), here, called)).toBe("「1uM_1」と同じ中身");
  });
});
