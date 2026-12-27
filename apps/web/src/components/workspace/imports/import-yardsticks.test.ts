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
