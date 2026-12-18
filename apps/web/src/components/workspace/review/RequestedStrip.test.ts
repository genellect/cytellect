import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {describe, expect, it} from "vitest";
import {RequestedStrip, stripDomain, stripDots, type RequestedValues} from "./RequestedStrip";
import {MeasurementTable} from "./MeasurementTable";
import {ReviewImageCanvas} from "./ReviewImageCanvas";

const values = (entries: Array<[number, number | null, string, boolean?]>): RequestedValues =>
  new Map(entries.map(([id, value, text, excluded]) => [id, {value, text, excluded: !!excluded}]));
const control = values([[1, 0.1, "10.0%"], [2, 0.12, "12.0%"], [3, null, "—"]]);
const treated = values([[4, 0.02, "2.0%"], [5, 0.3, "30.0%", true]]);

describe("the requested measure's nuclei side by side (#317 B6)", () => {
  it("places both panes on one range from the values shown, with their texts as the table shows them", () => {
    const domain = stripDomain([control, treated, undefined])!;
    expect([domain.low.text, domain.high.text]).toEqual(["2.0%", "30.0%"]);
    const dots = stripDots(control, domain);
    // A nucleus without a value is not drawn (the table says why); the others are ordered by their value.
    expect(dots.map(dot => dot.id)).toEqual([1, 2]);
    expect(dots[0].x).toBeLessThan(dots[1].x);
    const ends = stripDots(treated, domain);
    expect(ends[0].x).toBeLessThan(dots[0].x);
    expect(ends[1]).toMatchObject({id: 5, excluded: true});
    expect(stripDomain([values([[1, null, "—"]])])).toBeNull();
  });
  it("stacks nuclei of the same value instead of hiding one behind another", () => {
    const same = values([[1, 0.5, "50%"], [2, 0.5, "50%"], [3, 0.5, "50%"]]);
    const dots = stripDots(same, stripDomain([same])!);
    expect(new Set(dots.map(dot => dot.x)).size).toBe(1);
    expect(new Set(dots.map(dot => dot.y)).size).toBe(3);
  });
  it("names the measure, the range and each nucleus, and marks the selected one", () => {
    const page = renderToStaticMarkup(createElement(RequestedStrip, {label: "核小体面積割合", values: control, domain: stripDomain([control, treated])!, selected: 2, onSelect: () => undefined}));
    expect(page).toContain("核小体面積割合：核 2 個（2.0%–30.0%）");
    expect(page).toContain("<title>核 2：12.0%</title>");
    expect(page).not.toContain("核 3：");
  });
});

describe("the requested measure on the region table and the image (#317 B6)", () => {
  const row = {region_id: 7, channel_id: "c2", area_px: 40, area_um2: null, mean: 12.5, median: 12, integrated: 500};
  it("lists the requested column first", () => {
    const page = renderToStaticMarkup(createElement(MeasurementTable, {rows: [row], onSelect: () => undefined, first: "integrated"}));
    expect(page.match(/<th[^>]*>([^<]*)<\/th>/g)!.map(cell => cell.replace(/<[^>]+>/g, ""))).toEqual(["番号", "積算輝度", "面積 / px²", "平均輝度"]);
  });
  it("writes the selected region's value beside it and says what it is", () => {
    const page = renderToStaticMarkup(createElement(ReviewImageCanvas, {src: "blob:x", width: 20, height: 20, label: "A01", selected: 7, onSelect: () => undefined,
      contours: [{id: 7, points: [[2, 2], [12, 2], [12, 12], [2, 12]]}], values: {label: "核小体面積割合", text: (id: number) => id === 7 ? "13.4%" : undefined}}));
    expect(page).toContain("7 · 13.4%");
    expect(page).toContain('aria-label="領域 7 · 核小体面積割合：13.4%"');
    expect(page).toContain("7 · 核小体面積割合：13.4%");
  });
});
