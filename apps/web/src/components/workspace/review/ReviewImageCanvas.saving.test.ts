// @vitest-environment jsdom
/** A drawing from the moment it is saved until the answer (K13-3). */
import {act, createElement} from "react";
import {createRoot, type Root} from "react-dom/client";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {ReviewImageCanvas, type ReviewImageCanvasProps} from "./ReviewImageCanvas";

(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;
let host: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {observe() {} unobserve() {} disconnect() {}});
  host = document.createElement("div");document.body.append(host);root = createRoot(host);
  // jsdom lays nothing out: the image is shown at its own size.
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(64);vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(64);
  HTMLElement.prototype.setPointerCapture = () => {};HTMLElement.prototype.releasePointerCapture = () => {};HTMLElement.prototype.hasPointerCapture = () => false;
});
afterEach(() => {act(() => root.unmount());host.remove();vi.restoreAllMocks();vi.unstubAllGlobals();});

const square = (x: number): [number, number][] => [[x, 0], [x + 10, 0], [x + 10, 10], [x, 10]];
function draw(props: Partial<ReviewImageCanvasProps>) {
  const all: ReviewImageCanvasProps = {src: "blob:a", width: 64, height: 64, label: "視野 1", contours: [{id: 1, points: square(0)}, {id: 2, points: square(20)}], selected: 1, onSelect: () => {}, editingKey: "f:nuclei:r1", shownAtOnce: true, ...props};
  act(() => root.render(createElement(ReviewImageCanvas, all)));
  act(() => {host.querySelector("image")!.dispatchEvent(new Event("load"));});
}
const press = (name: string) => act(async () => {host.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!.click();});
const point = (x: number, y: number) => act(() => {const event = new MouseEvent("pointerdown", {bubbles: true, button: 0, clientX: x, clientY: y});Object.assign(event, {pointerId: 1});host.querySelector("[data-drawing]")!.dispatchEvent(event);});
const outline = async (tool: string) => {await press(tool);for (const [x, y] of [[30, 30], [40, 30], [40, 40]]) point(x, y);};
const sent = () => host.querySelector("[data-sent]")?.getAttribute("points"), leaving = () => [...host.querySelectorAll("[data-leaving]")].map(node => node.getAttribute("data-region"));
/** An answer that comes when it is told to. */
function answer() {let yes = () => {}, no = (_error: Error) => {void _error;};const save = vi.fn(() => new Promise<void>((resolve, reject) => {yes = resolve;no = reject;}));return {save, yes: () => act(async () => yes()), no: () => act(async () => no(new Error("refused")))};}

describe("a correction that is being saved", () => {
  it("shows the drawing as an outline at once, and leaves it to the answer", async () => {
    const {save, yes} = answer();draw({onEdit: save});await outline("領域を描画");
    expect(sent()).toBeUndefined();await press("描画を保存");
    expect(save).toHaveBeenCalledWith("add", [[30, 30], [40, 30], [40, 40]], 1, []);expect(sent()).toBe("30,30 40,30 40,40");expect(leaving()).toEqual([]);
    await yes();expect(sent()).toBeUndefined();expect(host.querySelector('button[aria-label="領域を描画"]')).not.toBeNull();
  });
  it("gives a drawing back to be saved again when it is refused", async () => {
    const {save, no} = answer();draw({onEdit: save});await outline("領域を描画");await press("描画を保存");await no();
    expect(sent()).toBeUndefined();expect(host.querySelector("[role=alert]")!.textContent).toBe("保存できませんでした。描画は保持しています。");
    await press("描画を保存");expect(save).toHaveBeenCalledTimes(2);expect(save.mock.calls[1]).toEqual(save.mock.calls[0]);
  });
  it("keeps a new outline that was refused when the others are read again, and never a drawing for one of them", async () => {
    const {save, no} = answer(), own = {onEdit: save, newOutlineKey: "f:nuclei"};draw(own);await outline("領域を描画");await press("描画を保存");await no();
    draw({...own, editingKey: "f:nuclei:r2", contours: [{id: 1, points: square(0)}, {id: 3, points: square(40)}]});
    expect(host.querySelector("polygon")!.getAttribute("points")).toBe("30,30 40,30 40,40");await press("描画を保存");expect(save).toHaveBeenCalledTimes(2);await no();
    // Another image or region is another place.
    draw({...own, editingKey: "g:nuclei:r2", newOutlineKey: "g:nuclei"});expect(host.querySelector("polygon")).toBeNull();await press("描画の取り消し");
    draw(own);await outline("輪郭を再描画");draw({...own, editingKey: "f:nuclei:r2"});
    expect(host.querySelector("polygon")).toBeNull();expect(host.querySelector("[role=alert]")!.textContent).toContain("描画を取り消してから再編集してください");
  });
  it("fades what is taken away: the region that is drawn anew, those that are joined, the one that is deleted", async () => {
    const drawn = answer();draw({onEdit: drawn.save});await outline("輪郭を再描画");await press("描画を保存");expect(leaving()).toEqual(["1"]);await drawn.yes();expect(leaving()).toEqual([]);
    const joined = answer();draw({onEdit: joined.save});await press("領域を結合");await act(async () => {host.querySelector('[data-region="2"]')!.dispatchEvent(new MouseEvent("click", {bubbles: true}));});await press("描画を保存");expect(leaving()).toEqual(["1", "2"]);await joined.yes();
    const deleted = answer();draw({onDelete: deleted.save});await press("選択領域を削除");expect(deleted.save).toHaveBeenCalledWith(1);expect(leaving()).toEqual(["1"]);
    await deleted.no();expect(leaving()).toEqual([]);expect(host.querySelector("[role=alert]")!.textContent).toBe("操作を完了できませんでした。");
  });
  it("shows what an undo or a redo changes, also on an image that is opened again meanwhile, and no value of before", async () => {
    const values = {label: "核の面積", text: (id: number) => `${id}00`}, named = () => [...host.querySelectorAll("[data-region]")].map(node => node.getAttribute("aria-label"));
    const own = {values, changing: null};draw(own);expect(named()[0]).toBe("領域 1 · 核の面積：100");
    draw({...own, changing: {ids: [2], outlines: [square(40)]}});
    expect(leaving()).toEqual(["2"]);expect(sent()).toBe("40,0 50,0 50,10 40,10");expect(named()).toEqual(["領域 1", "領域 2"]);
    draw(own);expect(leaving()).toEqual([]);expect(sent()).toBeUndefined();expect(named()[1]).toBe("領域 2 · 核の面積：200");
    // The one that is drawn here is not shown twice.
    const {save, yes} = answer();draw({...own, onEdit: save});await outline("領域を描画");await press("描画を保存");draw({...own, onEdit: save, changing: {ids: [], outlines: [[[30, 30], [40, 30], [40, 40]]]}});
    expect(host.querySelectorAll("[data-sent]")).toHaveLength(1);await yes();
  });
  it("looks as before where a correction is a job", async () => {
    const {save} = answer();draw({onEdit: save, shownAtOnce: false});await outline("領域を描画");const drawing = () => host.querySelector("polygon")!.outerHTML, before = drawing();
    await press("描画を保存");expect(drawing()).toBe(before);expect(leaving()).toEqual([]);
  });
});
