import {describe, expect, it, vi} from "vitest";
import {drawMarks, markAt, MARKS_AS_ELEMENTS, type Draw} from "./figure-marks";

const DISC = '<defs>\n     <path id="C0" d="M 0 0.6  C 0.2 0.6 0.6 0.2 0.6 0  z " />\n    </defs>', RUN = '<defs>\n     <path id="m1" d="M 0 2.5  z " style="stroke: #1a1a1a; stroke-width: 0.5" />\n    </defs>';
/** A mark as the analysis package writes it: Matplotlib's element with the saved identity of its nucleus. */
const mark = (x: number, y: number, field: string, region: number) => `<g clip-path="url(#axes)">\n     <use xlink:href="#C0" x="${x}" y="${y}" style="fill: #009e73; fill-opacity: 0.55" data-cytellect-source="{&quot;field_id&quot;:&quot;${field}&quot;,&quot;region_id&quot;:${region}}" />\n    </g>`;
const run = '<g clip-path="url(#axes)">\n     <use xlink:href="#m1" x="5" y="5" style="fill: #e69f00" data-cytellect-source="{&quot;experimental_unit&quot;:&quot;Rep1&quot;}" tabindex="0" role="button" aria-label="元データを表示" />\n    </g>';
const figure = (rows: string[][]) => `<svg xmlns="http://www.w3.org/2000/svg"><g id="axis"><text>Area</text></g>${rows.map((marks, index) => `<g id="cytellect-source-points-${index}">${DISC}${marks.join("\n    ")}</g>`).join("")}<g id="runs">${RUN}${run}</g></svg>`;
const row = (count: number, field: string) => Array.from({length: count}, (_, index) => mark(index % 100, Math.floor(index / 100), field, index + 1));

describe("the marks of a figure of very many nuclei", () => {
  it("shows a figure as it is saved up to the number the earlier limit of 100 fields could reach", () => {
    const draw = vi.fn<Draw>(() => "");
    expect(drawMarks(figure([row(MARKS_AS_ELEMENTS - 1, "f1")]), draw)).toBeNull();
    expect(draw).not.toHaveBeenCalled();
  });
  it("draws each row of marks as one picture in its place and keeps everything else", () => {
    const draw = vi.fn<Draw>(() => "data:image/png;base64,AAAA"), saved = figure([row(9000, "f1"), row(3000, "f2"), row(3, "f3")]);
    const drawn = drawMarks(saved, draw)!;
    expect(draw.mock.calls.map(([marks]) => marks.length)).toEqual([9000, 3000]);
    expect(draw.mock.calls[0][0][101]).toMatchObject({x: 1, y: 1, shape: "C0", style: "fill: #009e73; fill-opacity: 0.55"});
    // The picture covers the marks with the reach of their shape around them.
    expect(draw.mock.calls[0][2]).toEqual({left: -1.6, top: -1.6, width: 102.2, height: 92.2});
    expect(drawn.svg.match(/<image /g)).toHaveLength(2);
    // The axis, the run's mark, which takes the keyboard's focus, and a row of three stay elements, in their order.
    expect(drawn.svg.match(/<use /g)).toHaveLength(4);expect(drawn.svg).toContain(run);expect(drawn.svg).toContain("<text>Area</text>");
    expect(drawn.svg.indexOf("<image ")).toBeLessThan(drawn.svg.indexOf('id="cytellect-source-points-1"'));
    expect(drawn.svg.replaceAll(/<g clip-path="url\(#axes\)"><image [^>]*\/><\/g>/g, "")).toBe(figure([[], [], row(3, "f3")]));
  });
  it("finds the nucleus under a click, the one drawn last where marks overlap", () => {
    const rows = [row(10_000, "f1"), [...row(8, "f2").slice(0, 7), mark(50, 50, "f2", 77)]], drawn = drawMarks(figure(rows), () => "data:image/png;base64,AAAA")!;
    expect(JSON.parse(markAt(drawn, 50.1, 49.9)!)).toEqual({field_id: "f2", region_id: 77});
    expect(JSON.parse(markAt(drawn, 30, 20)!)).toEqual({field_id: "f1", region_id: 2031});
    expect(markAt(drawn, 130, 20)).toBeUndefined();
  });
});
