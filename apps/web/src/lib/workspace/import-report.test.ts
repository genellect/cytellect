// @vitest-environment jsdom
import {beforeEach, describe, expect, it} from "vitest";
import {importsReport, putAway, savedTold, saveTold} from "./import-report";
import type {ImportItem, ImportView} from "./imports";

type Row = ImportView["without_picture"][number];
const row = (why: Row["why"], ...files: string[]): Row => ({why, reason: `理由 ${why}`, next: "次", files, numbers: files.map((_, at) => at), needs: [], kept: false}), NOT_RECEIVED = "not_received" as const;
const copy = (path: string, of: string, used = false): ImportView["aside"][number] => ({id: `a:${path}`, path, picture: null, why: "copy", reason: `「${of}」と同じ中身`, count: 1, of, used});
function item(key: string, {fields = [], without = [], aside = [], state = "done", ...more}: Partial<Omit<ImportItem, "view">> & {fields?: string[]; without?: Row[]; aside?: ImportView["aside"]; state?: ImportView["state"]} = {}): ImportItem {
  const view: ImportView = {id: `i-${key}`, client_import_id: key, version: 1, created: 1, state, job_id: null, piece_bytes: 1, progress: {files: 12, bytes: 1, read: 5, fields: fields.length, now: null},
    fields: fields.map(path => ({field_id: `f:${key}:${path}`, name: path, path, form: "f", replaces: []})), aside, without_picture: without, problem: null};
  return {key, stage: "done", view, error: "", failed: [], left: [], missing: [], holds: false, theirs: false, ...more};
}
const files = (items: ImportItem[]) => importsReport(items).lines.map(line => [line.key, line.why, ...line.files]);

describe("the list of what gave no image", () => {
  it("names a file of one import although another import brought an image of that name", () => {
    const items = [item("day1", {fields: ["1.tif", "2.tif"], without: [row("cut_off", "3.tif")]}), item("day2", {fields: ["3.tif"]})];
    expect(files(items)).toEqual([["day1", "cut_off", "3.tif"]]);expect(importsReport(items).count).toBe(1);
  });
  it("says of a file that does not fit what makes room, and offers to send it once more", () => {
    const why = (code: string) => importsReport([item("a", {fields: ["1.tif"], failed: [{path: "big.tif", why: code, number: 1}]})]).lines[0];
    expect(why("disk_full")).toMatchObject({reason: "ディスクの空きが足りず、保存できなかったファイル", help: "send"});
    expect(why("workspace_limit")).toMatchObject({reason: "1 つの解析に入る量を超えて、保存できなかったファイル", next: "使わない画像を外して、もう一度送る。", help: "send"});
  });
  it("names a file that this page could not send once, with the reason that this page knows", () => {
    const one = item("a", {fields: ["1.tif"], failed: [{path: "gone.tif", why: "unreadable", number: 0}, {path: "big.tif", why: "disk_full", number: 1}, {path: "odd.tif", why: "internal_error", number: 2}], without: [row(NOT_RECEIVED, "gone.tif", "big.tif", "odd.tif", "other.tif")]});
    expect(importsReport([one]).lines.map(({why, files: own, help}) => [why, help, ...own])).toEqual([["unreadable", "folder", "gone.tif"], ["disk_full", "send", "big.tif"], ["internal_error", "send", "odd.tif"], ["not_received", "folder", "other.tif"]]);
    expect(importsReport([one]).count).toBe(4);
    // Two files that are called the same are two.
    expect(files([item("a", {failed: [{path: "a.tif", why: "unreadable", number: 0}], without: [row(NOT_RECEIVED, "a.tif", "a.tif")]})])).toEqual([["a", "unreadable", "a.tif"], ["a", "not_received", "a.tif"]]);
  });
  it("says what stopped, and what has not arrived only there", () => {
    const report = importsReport([item("w", {stage: "waiting", state: "receiving", missing: ["b.tif"], without: [row(NOT_RECEIVED, "b.tif")]}), item("c", {stage: "stopped", state: "cancelled", fields: ["1.tif"]}), item("e", {stage: "stopped", error: "api_unreachable", state: "receiving"}),
      item("s", {stage: "stopping", error: "api_unreachable"}), item("r", {stage: "reading", state: "reading"}), item("o", {stage: "elsewhere", state: "receiving"})]);
    expect(report.halted.map(({item: {key}}) => key)).toEqual(["w", "c", "e", "s"]);expect(report.count).toBe(4);expect(report.lines).toEqual([]);
    expect(report.halted[1].says).toBe("読み取りを中止した。まだ読んでいないファイルが 7 個ある。");expect(report.halted[0].says).toContain("同じファイルをもう一度選ぶと、続きから始まる");
  });
  it("tells of files that are no images, and does not count them", () => {
    const report = importsReport([item("a", {fields: ["1.tif"], left: ["memo.docx"], without: [row("not_an_image", "notes.txt")]})]);
    expect(report).toMatchObject({count: 0, lines: [], notSent: ["memo.docx"], noImages: [{key: "a", files: ["notes.txt"], numbers: [0]}]});
  });
  it("lets files be taken out that the service has, but none of which there is an image", () => {
    const numbers = (own: ImportItem) => importsReport([own]).lines.map(line => [line.why, line.numbers]);
    expect(numbers(item("a", {failed: [{path: "gone.tif", why: "unreadable", number: 1}], without: [{...row("cut_off", "3.tif", "4.tif"), numbers: [2, 7]}, {...row(NOT_RECEIVED, "gone.tif", "b.tif"), numbers: [1, 4]}, {...row("held", "5.tif"), kept: true}]}))).toEqual([["unreadable", [1]], ["cut_off", [2, 7]], ["not_received", [4]], ["held", []]]);
    // (What a drop could not open is not there.)
    expect(numbers(item("b", {failed: [{path: "lost.tif", why: "unreadable"}, {path: "gone.tif", why: "unreadable", number: 1}]}))).toEqual([["unreadable", []]]);
  });
  it("offers another copy of a file that is broken, and to read again what could not be opened just now", () => {
    expect(importsReport([item("a", {without: [row("cut_off", "1"), row("damaged", "2"), row("empty", "3"), row("held", "4"), row("too_large", "5"), row("too_many_colours", "6")]})]).lines.map(({help}) => help)).toEqual(["file", "file", "file", "read", null, null]);
  });
  it("is short when the same images were chosen again", () => {
    const many = Array.from({length: 96}, (_, at) => copy(`${at}.tif`, `${at}`));
    const [line, ...more] = importsReport([item("again", {aside: many})]).aside;
    expect(more).toEqual([]);expect(line.pictures).toHaveLength(96);expect(line.reason).toBe("ほかの画像と同じ中身");
    // So are pictures that would take the place of others.
    const stacks = Array.from({length: 7}, (_, at) => ({...copy(`${at}.tif`, `sum ${at}`), why: "instead" as const, reason: `先に入れた「sum ${at}」と同じところの画像。こちらを使うと、「sum ${at}」は外れる`}));
    expect(importsReport([item("later", {aside: stacks})]).aside.map(({reason, pictures}) => [reason, pictures.length])).toEqual([["先に入れた画像と同じところの画像。こちらを使うと、先の画像は外れる", 7]]);
    // A few are named with the picture that each of them repeats.
    expect(importsReport([item("few", {aside: many.slice(0, 2)})]).aside.map(({reason}) => reason)).toEqual(["「0」と同じ中身", "「1」と同じ中身"]);
  });
  it("names images that lack a stain which others of their import have, and does not count them", () => {
    const items = [item("a", {fields: ["A01", "A02", "A03"]}), item("b", {fields: ["B01"]})], of = (stains: Record<string, string[]>) => new Map(Object.entries(stains));
    const some = of({"f:a:A01": ["DAPI", "GFP"], "f:a:A02": ["DAPI"], "f:a:A03": ["DAPI", "GFP"], "f:b:B01": ["DAPI"]});
    expect(importsReport(items, {}, some)).toMatchObject({count: 0, lacks: [{key: "a", stains: ["GFP"], images: ["A02"]}]});
    // Other stains are no missing ones, a stain that few have is not expected of the others, and one without a name says nothing.
    expect(importsReport(items, {}, of({"f:a:A01": ["DAPI", "GFP"], "f:a:A02": ["DAPI", "RFP"], "f:a:A03": []})).lacks).toEqual([]);
    expect(importsReport(items, {}, of({"f:a:A01": ["DAPI", "GFP"], "f:a:A02": ["DAPI"], "f:a:A03": ["DAPI"]})).lacks).toEqual([]);
    // It can be put away like the rest, and an import that is not at its end says nothing of it yet.
    expect(importsReport(items, putAway(items, {}, some).told, some).lacks).toEqual([]);
    expect(importsReport([item("a", {fields: ["A01", "A02"], stage: "reading", state: "reading"})], {}, some).lacks).toEqual([]);
  });
  it("stays away once it was put away, until there is more to say; an import without an image is forgotten", () => {
    const some = item("some", {fields: ["1.tif"], without: [row("cut_off", "2.tif")]}), none = item("none", {without: [row("damaged", "3.tif")]}), halted = item("halted", {stage: "waiting", state: "receiving"});
    const {told, forget} = putAway([some, none, halted], {});
    expect(forget).toEqual(["none"]);expect(importsReport([some, halted], told)).toMatchObject({count: 1, lines: []});
    expect(importsReport([{...some, view: {...some.view!, without_picture: [row("cut_off", "2.tif", "4.tif")]}}], told).count).toBe(2);
    // One that is still being read may have more to say: until then there is nothing to put away.
    expect([some, {...some, stage: "reading" as const}, halted].map(one => importsReport([one]).settled)).toEqual([true, false, false]);expect(importsReport([some], told).settled).toBe(false);
  });
});
describe("what was put away", () => {
  beforeEach(() => localStorage.clear());
  it("is kept without the name of any file, and what cannot be read is nothing", () => {
    saveTold({});expect(localStorage).toHaveLength(0);
    saveTold(putAway([item("a", {fields: ["secret.tif"], without: [row("cut_off", "patient.tif")]})], {}).told);
    expect(savedTold()).toEqual({a: 1});expect(JSON.stringify({...localStorage})).not.toMatch(/secret|patient/);
    localStorage.setItem("cytellect.imports-told", "{");expect(savedTold()).toEqual({});
  });
});
