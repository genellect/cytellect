// @vitest-environment jsdom
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {expect, it, vi} from "vitest";
import {listIn, refusedIn} from "../../../../scripts/flow-screen.mjs";
import type {ImportItem, ImportView} from "@/lib/workspace/imports";
import {ImportReport} from "./ImportReport";

/** The yardsticks of the researcher's flow (docs/flow-yardsticks.md) read this list as it is drawn. When it changes, this fails, and
 * flow-screen.mjs has to follow: a file that gave no image and is not read would count as an image that is missing without a word. */
it("the yardsticks find every file that gave no image, by its reason", () => {
  const did = vi.fn(), line = (why: string, reason: string, files: string[]) => ({why, reason, next: null, files, numbers: files.map((_, at) => at), kept: false});
  const view = {
    fields: [{field_id: "f1", name: "x", path: "x.tif"}, {field_id: "f2", name: "y", path: "y.tif"}],
    aside: [{id: "a", path: "copy.tif", picture: null, why: "copy", reason: "x と同じ画像", of: "x", used: false}, {id: "b", path: "slide.lif", picture: "Series 2", why: "overview", reason: "全体の小さな画像", of: null, used: false}],
    without_picture: [line("damaged", "壊れているファイル", ["cut.tif"]), line("unknown_format", "まだ読めない形式", [1, 2, 3, 4, 5, 6, 7, 8].map(at => `KO (${at}).abc`)), line("not_an_image", "画像ではない", ["log.txt"])],
    progress: {files: 14, received: 14, read: 14},
  } as unknown as ImportView;
  const item = {key: "k", stage: "done", view, missing: [], failed: [], left: ["report.docx"], error: ""} as unknown as ImportItem;
  // An image that lacks a stain is an image.
  const stains = new Map([["f1", ["DAPI", "NPM1"]], ["f2", ["DAPI"]]]);
  const drawn = Object.assign(document.createElement("main"), {innerHTML: renderToStaticMarkup(createElement(ImportReport, {state: {items: [item], error: ""}, stains, onComplete: did, onResume: did, onUse: did, onTakeOut: did, onForget: did, onPutAway: did}))});
  expect(drawn.textContent).toContain("NPM1 がない");
  expect(listIn(drawn).flatMap(refusedIn)).toEqual([
    {name: "cut.tif", picture: null, why: "壊れているファイル"},
    ...[1, 2, 3, 4, 5, 6].map(at => ({name: `KO (${at}).abc`, picture: null, why: "まだ読めない形式"})), ...[7, 8].map(() => ({name: null, picture: null, why: "まだ読めない形式"})),
    {name: "copy.tif", picture: null, why: "x と同じ画像"}, {name: "slide.lif", picture: "Series 2", why: "全体の小さな画像"},
    {name: "report.docx", picture: null, why: "画像ではないので送っていない"}, {name: "log.txt", picture: null, why: "送ったファイルのうち、画像ではなかったもの"}]);
});

it("counts a picture that the researcher took from the list no more among those that are not used", () => {
  const picture = (id: string, why: string, used: boolean) => ({id, path: `${id}.tif`, picture: null, why, reason: why, of: null, used});
  const view = {fields: [], aside: [picture("a_mask", "regions", true), picture("b_mask", "regions", true), picture("copy", "copy", false)], without_picture: [], progress: {files: 3, received: 3, read: 3}} as unknown as ImportView;
  const item = {key: "k", stage: "done", view, missing: [], failed: [], left: [], error: ""} as unknown as ImportItem, did = vi.fn();
  const text = renderToStaticMarkup(createElement(ImportReport, {state: {items: [item], error: ""}, onComplete: did, onResume: did, onUse: did} as never));
  // The yardsticks count what is not used, each file by itself; two of one reason stand below each other.
  const refused = (used: boolean) => {const now = {...view, aside: view.aside.map(own => ({...own, used: own.why === "regions" && used}))} as ImportView;
    const main = Object.assign(document.createElement("main"), {innerHTML: renderToStaticMarkup(createElement(ImportReport, {state: {items: [{...item, view: now}], error: ""}, onComplete: did, onResume: did, onUse: did} as never))});
    return listIn(main).flatMap(refusedIn).map(({name}: {name: string | null}) => name);};
  expect(refused(false)).toEqual(["a_mask.tif", "b_mask.tif", "copy.tif"]);expect(refused(true)).toEqual(["copy.tif"]);
  expect(text).toContain("使わなかった画像 1 枚");expect(text).toContain("一覧から選んで使った画像 2 枚");
});

it("asks nobody to choose files of 「見本の画像で試す」 that did not arrive: it fetches them again", () => {
  const without = (path: string) => ({why: "not_received", reason: "送り終わっていないファイル", next: "同じファイルを選ぶと、続きから送る。", files: [path], numbers: [0], kept: false}), did = vi.fn();
  const buttons = (path: string) => {
    const view = {fields: [], aside: [], without_picture: [without(path)], progress: {files: 6, received: 5, read: 5}} as unknown as ImportView;
    const item = {key: "k", stage: "done", view, missing: [], failed: [], left: [], error: ""} as unknown as ImportItem;
    const main = Object.assign(document.createElement("main"), {innerHTML: renderToStaticMarkup(createElement(ImportReport, {state: {items: [item], error: ""}, onComplete: did, onResume: did, onUse: did, onTakeOut: did}))});
    return {buttons: [...main.querySelectorAll("button")].map(button => button.textContent), text: main.textContent};
  };
  const sample = buttons("見本：EdU と Palbociclib/PBS_Rep1.ome.tif"), own = buttons("EdU/PBS_Rep1.ome.tif");
  expect(sample.buttons).toEqual(["見本の画像をもう一度取る", "取り込みから外す"]); expect(sample.text).not.toContain("同じファイルを選ぶ");
  expect(own.buttons).toEqual(["フォルダーを選ぶ", "ファイルを選ぶ", "取り込みから外す"]); expect(own.text).toContain("同じファイルを選ぶ");
});
