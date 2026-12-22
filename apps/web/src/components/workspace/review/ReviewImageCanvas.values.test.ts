// @vitest-environment jsdom
import {act, createElement} from "react";
import {createRoot, type Root} from "react-dom/client";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {ReviewImageCanvas, type ReviewImageCanvasProps} from "./ReviewImageCanvas";

(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {observe() {} unobserve() {} disconnect() {}});
  // The view is 400 × 400 CSS px: the values are placed in the view as it is shown.
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(400);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks();});

const square = (x: number, y = 0, side = 10): [number, number][] => [[x, y], [x + side, y], [x + side, y + side], [x, y + side]];
const texts: Record<number, string> = {1: "9.8%", 2: "12.1%", 3: "—", 4: "7.0%"};
function draw(props: Partial<ReviewImageCanvasProps>) {
  const all: ReviewImageCanvasProps = {src: "blob:field", width: 400, height: 400, label: "対照 視野 1",
    contours: [{id: 1, points: square(0)}, {id: 2, points: square(100)}, {id: 3, points: square(200)}, {id: 4, points: square(300)}],
    onSelect: () => {}, values: {label: "核小体面積割合", text: id => texts[id], excluded: id => id === 4}, ...props};
  act(() => root.render(createElement(ReviewImageCanvas, all)));
}
const written = () => [...host.querySelectorAll<SVGTextElement>("text[data-value]")];

describe("the requested measure on the image (#317 B6, M24)", () => {
  it("writes the value of every nucleus that has one, and none on a nucleus without a value", () => {
    draw({});
    expect(written().map(text => [text.dataset.value, text.textContent])).toEqual([["1", "9.8%"], ["2", "12.1%"], ["4", "7.0%"]]);
    // The values never take a click: selecting, correcting and drawing act on the outlines below.
    expect(written().every(text => text.getAttribute("pointer-events") === "none")).toBe(true);
  });
  it("writes an excluded nucleus apart, as its outline is", () => {
    draw({});
    const excluded = written().find(text => text.dataset.value === "4")!;
    const included = written().find(text => text.dataset.value === "1")!;
    expect(excluded.getAttribute("class")).not.toBe(included.getAttribute("class"));
  });
  it("writes the selected nucleus once, with its number", () => {
    draw({selected: 2});
    expect(written().map(text => text.dataset.value)).toEqual(["1", "4"]);
    expect([...host.querySelectorAll("text")].map(text => text.textContent)).toContain("2 · 12.1%");
  });
  it("writes the nucleoli's measures at their nuclei while the image shows the nucleoli (#326 U19)", () => {
    const nuclei = [{id: 1, points: square(0, 0, 60)}, {id: 2, points: square(100, 0, 60)}], picked: Array<number | undefined> = [];
    const props: Partial<ReviewImageCanvasProps> = {contours: [{id: 7, points: square(120, 20)}, {id: 8, points: square(140, 20)}], anchors: nuclei, context: nuclei,
      contextNames: {outline: "核", region: "核小体"}, active: true, onDeselect: nucleus => picked.push(nucleus)};
    draw(props);
    expect(written().map(text => [text.dataset.value, text.textContent])).toEqual([["1", "9.8%"], ["2", "12.1%"]]);
    // Nucleolus 7 lies in nucleus 2: the number and the value are the nucleus's.
    draw({...props, selected: 7});
    expect(written().map(text => text.dataset.value)).toEqual(["1"]);
    expect([...host.querySelectorAll("text")].map(text => text.textContent)).toContain("2 · 12.1%");
    expect(host.querySelector("[data-cell]")?.textContent).toBe("核 2：核小体 2 · 核小体面積割合：12.1%");
    // A nucleus without nucleoli, chosen in the table, is named too.
    draw({...props, contextSelected: 1});
    expect(host.querySelector("[data-cell]")?.textContent).toBe("核 1：核小体 0 · 核小体面積割合：9.8%");
  });
  it("names the nucleus chosen in the table over the one picked on the image before (#326 U19)", () => {
    // Neither nucleus holds a nucleolus, so the selected region stays none through both choices.
    const nuclei = [{id: 1, points: square(0, 0, 60)}, {id: 2, points: square(100, 0, 60)}];
    const props: Partial<ReviewImageCanvasProps> = {contours: [], anchors: nuclei, context: nuclei, contextNames: {outline: "核", region: "核小体"}, active: true, onDeselect: () => undefined};
    draw(props);
    act(() => {host.querySelector("image")!.dispatchEvent(new Event("load"));});
    act(() => {host.querySelector<SVGPolygonElement>('[data-context-pick="1"]')!.dispatchEvent(new MouseEvent("click", {bubbles: true}));});
    const first = host.querySelector("[data-cell]")?.getAttribute("data-cell");
    expect(first).toBe("1");
    draw({...props, contextSelected: 1});
    draw({...props, contextSelected: 2});
    expect(host.querySelector("[data-cell]")?.getAttribute("data-cell")).toBe("2");
  });
  it("hides and shows the values with 値, which starts on", () => {
    draw({});
    const toggle = host.querySelector<HTMLButtonElement>('button[aria-label="核小体面積割合の値を画像に表示"]')!;
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    act(() => toggle.click());
    expect(written()).toHaveLength(0);
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    act(() => toggle.click());
    expect(written()).toHaveLength(3);
  });
  it("places each value beside its nucleus when the outlines on screen miss it", () => {
    // The nucleoplasm of nucleus 4 is empty: its value is written at the nucleus of the same run.
    draw({contours: [{id: 1, points: square(0)}, {id: 2, points: square(100)}], anchors: [{id: 1, points: square(0)}, {id: 2, points: square(100)}, {id: 4, points: square(300)}]});
    expect(written().map(text => text.dataset.value)).toEqual(["1", "2", "4"]);
    expect(Number(written()[2].getAttribute("x"))).toBeCloseTo(305);
  });
  it("writes each value beside its nucleus, not over it, and inside the image", () => {
    draw({contours: [{id: 1, points: square(0, 0, 40)}, {id: 2, points: square(100, 100, 40)}], values: {label: "核小体面積割合", text: id => texts[id]}});
    const [first, second] = written().map(text => ({x: Number(text.getAttribute("x")), y: Number(text.getAttribute("y"))}));
    // Nucleus 2 (100–140): its value stands above the outline; nucleus 1 touches the top edge, so its value is below.
    expect(second.y).toBeLessThan(100);
    expect(first.y).toBeGreaterThan(40);
    expect(first.x).toBeGreaterThan(0);
  });
  it("says how many values it shows when some are omitted", () => {
    const many = Array.from({length: 40}, (_, index) => ({id: index + 1, points: square((index % 8) * 12, Math.floor(index / 8) * 12, 10)}));
    draw({contours: many, values: {label: "核の面積", text: id => `${id * 10} px²`}});
    const count = host.querySelector("[data-value-count]")!;
    expect(written().length).toBeLessThan(40);
    expect(count.textContent).toBe(`${written().length}/40`);
    expect(host.querySelector('button[aria-label^="核の面積の値を画像に表示"]')!.getAttribute("aria-label")).toContain("拡大するとすべて出ます");
  });
  it("keeps the selected nucleus's number and value in view when the nucleus spans the view", () => {
    // A nucleus from top to bottom of the 400 px view: no room above or below, so the label stays at the nucleus.
    draw({selected: 1, contours: [{id: 1, points: square(100, 0, 398)}], values: {label: "核の面積", text: () => "12.1%"}});
    const label = [...host.querySelectorAll("text")].find(text => text.textContent === "1 · 12.1%")!;
    const y = Number(label.getAttribute("y"));
    expect(y).toBeGreaterThan(0);
    expect(y).toBeLessThan(400);
  });
  it("in the public demo, writes the value at the selected nucleus only, as recorded (no 値)", () => {
    draw({selected: 2, values: {label: "核小体面積割合", text: id => texts[id], every: false}});
    expect(written()).toHaveLength(0);
    expect(host.querySelector('button[aria-label$="の値を画像に表示"]')).toBeNull();
    const label = [...host.querySelectorAll("text")].find(text => text.textContent === "2 · 12.1%")!;
    // At the region, as before: the middle of its widest interior span.
    expect(Number(label.getAttribute("x"))).toBeCloseTo(105);
    expect(Number(label.getAttribute("y"))).toBeCloseTo(5);
  });
  it("shows no 値 without a requested measure", () => {
    draw({values: undefined});
    expect(host.querySelector('button[aria-label$="の値を画像に表示"]')).toBeNull();
    expect(written()).toHaveLength(0);
  });
});
