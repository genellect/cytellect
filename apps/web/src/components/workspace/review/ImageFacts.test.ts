import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it} from "vitest";
import type {ReviewField} from "@/lib/workspace/review-preview";
import type {AcquisitionOverview} from "@/lib/workspace/acquisition";
import {ImageFacts} from "./ImageFacts";

const field = () => ({id: "f", label: "f", channels: [], previews: {}, results: {}, read: {lines: [], how: {}}}) as unknown as ReviewField;
const same = {settings: {state: "same", field_count: 6, recorded_field_ids: [], differences: []}} as unknown as AcquisitionOverview;
const absent = {settings: {state: "absent", field_count: 6, recorded_field_ids: [], differences: []}} as unknown as AcquisitionOverview;
/** What is read out: the words without the elements that only place them. */
const said = (overview: AcquisitionOverview, limit: {limit: string; from: string | null} | null) =>
  /撮影設定：.*/.exec(renderToStaticMarkup(createElement(ImageFacts, {fields: [field()], selected: "f", overview, limit, groupOf: () => null, disabled: false,
    onPixelSize: async () => undefined, onRead: () => undefined})).replace(/<span data-blank="true">.*?<\/span><\/span>/, "").split(/<[^>]*>/).join(""))![0];

describe("the limit of the brightness below the image", () => {
  const limit = {limit: "4,095", from: "画素の値から"};
  it("stands in the item of the acquisition, in place of 記録なし and after what the files say", () => {
    expect(said(absent, limit)).toBe("撮影設定：明るさの上限 4,095（画素の値から）");
    expect(said(same, limit)).toBe("撮影設定：6 視野で同じ、明るさの上限 4,095（画素の値から）");
    expect(said({settings: {...absent.settings, state: "partial"}} as AcquisitionOverview, limit)).toBe("撮影設定：明るさの上限 4,095（画素の値から）");
    expect(said(absent, {limit: "不明", from: null})).toBe("撮影設定：明るさの上限 不明");
    expect([said(absent, null), said(same, null)]).toEqual(["撮影設定：記録なし", "撮影設定：6 視野で同じ"]);
  });
});
