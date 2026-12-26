// @vitest-environment jsdom
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it, vi} from "vitest";
import {listIn, refusedIn} from "../../../../scripts/flow-screen.mjs";
import type {IntakeItem, ItemState} from "@/lib/workspace/intake-list";
import type {IntakeOutcome, IntakeRow} from "@/lib/workspace/use-workspace-runtime";
import {IntakeList} from "./IntakeList";
import {UnfinishedImports} from "./UnfinishedImports";

/** The yardsticks of the researcher's flow (docs/flow-yardsticks.md) read these lists as they are drawn. When a list changes, this fails, and
 * flow-screen.mjs has to follow: a file that was refused and is not read would count as an image that is missing without a word. */
const drawn = (part: Parameters<typeof renderToStaticMarkup>[0]) => Object.assign(document.createElement("main"), {innerHTML: renderToStaticMarkup(part)});
const did = vi.fn();
const item = (name: string, state: ItemState, more: Partial<IntakeItem> = {}): IntakeItem => ({id: name, name, state, file: new File([], name), size: 1, code: null, found: null, shape: null, thumbnail: null,
  channelNames: [], sha256: null, sameAs: null, separate: false, selection: 1, target: null, ome: false, ...more});
const row = (entry: string, names: string[], more: Partial<IntakeRow> = {}) => ({entry, names, state: "rejected", code: "region_image_channel_limit", mask: false, ...more}) as IntakeRow;

describe("what the yardsticks read of the lists of images", () => {
  it("finds the images to add and, by reason, the files that cannot be used", () => {
    const items = [item("a/01_dapi.tif", "追加待ち"), item("b/02_dapi.tif", "追加待ち"), item("mask.tif", "マスクの候補"), item("copy.tif", "同一内容", {sameAs: "01_dapi"}),
      ...[1, 2, 3, 4].map(at => item(`KO 5h (${at}).jpg`, "対象外")), item("stack.tif", "読み取れない", {code: "region_image_not_2d", found: {z: 25, t: 1}})];
    const {rows, refused} = listIn(drawn(createElement(IntakeList, {items, registered: [], busy: false, targetLabel: () => "", onAdd: did, onMore: did, onUndoLast: did, onRemove: did, onReplace: did, onSeparate: did, onGuide: did, onClose: did})));
    expect(rows.map(({state}) => state)).toEqual(["追加待ち", "追加待ち", "マスクの候補：寸法の一致：なし", "同一内容：対応先：01_dapi"]);
    expect(rows.slice(2).map(({name}) => name)).toEqual(["mask.tif", "copy.tif"]);
    // Four files of one reason are folded, and read all the same.
    expect(refused.flatMap(refusedIn)).toEqual([...[1, 2, 3, 4].map(at => ({name: `KO 5h (${at}).jpg`, picture: null, why: "PNG・JPEG などの画像"})), {name: "stack.tif", picture: null, why: "Z スタック・タイムラプス"}]);
  });

  it("finds the images that were not registered", () => {
    const rows = [row("1", ["x_c1.tif", "x_c2.tif", "x_c3.tif", "x_c4.tif", "x_c5.tif"]), row("2", [], {state: "legacy"}), row("3", ["cells.tif"], {mask: true, code: "region_image_bit_depth_unsupported"})];
    const outcome = {registered: [], rejected: [{entry: null, names: ["y.tif"], code: "field_upload_limit", stage: "inspect"}], skipped: [{name: "note.txt"}], held: [{names: ["z_c1.tif", "z_c1 (2).tif"]}], duplicates: [{id: "d", name: "w.tif", sameAs: "v"}]} as unknown as IntakeOutcome;
    const list = listIn(drawn(createElement(UnfinishedImports, {rows, outcome, disabled: false, onReplace: did, onCancel: did, onSeparate: did, onChoose: did, onGuide: did}))), found = list.refused.flatMap(refusedIn);
    expect(list.rows).toEqual([]);
    // Of five files of one image the screen names three.
    expect(found.map(({name}) => name)).toEqual(["x_c1.tif", "x_c2.tif", "x_c3.tif", null, null, null, "y.tif", "note.txt", "cells.tif", "z_c1.tif", "z_c1 (2).tif", "w.tif"]);
    expect([...new Set(found.map(({why}) => why))]).toEqual(["チャンネル数の上限を超える画像", "登録未完了", "容量の上限を超える画像", "画像ではないファイル", "マスクの候補 · 32-bit 整数ラベル", "要確認 · 同じ視野・チャンネルに 2 枚", "同一内容 · v"]);
  });
});
