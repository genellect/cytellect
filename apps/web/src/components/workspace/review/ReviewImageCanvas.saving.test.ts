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
const BASE: ReviewImageCanvasProps = {src: "blob:a", width: 64, height: 64, label: "視野 1", contours: [{id: 1, points: square(0)}, {id: 2, points: square(20)}], selected: 1, onSelect: () => {}, editingKey: "f:nuclei:r1", place: "f:nuclei"};
function draw(props: Partial<ReviewImageCanvasProps>) {
  const all: ReviewImageCanvasProps = {...BASE, ...props};
  act(() => root.render(createElement(ReviewImageCanvas, all)));
  act(() => {host.querySelector("image")!.dispatchEvent(new Event("load"));});
}
const press = (name: string) => act(async () => {host.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!.click();});
const point = (x: number, y: number) => act(() => {const event = new MouseEvent("pointerdown", {bubbles: true, button: 0, clientX: x, clientY: y});Object.assign(event, {pointerId: 1});host.querySelector("[data-drawing]")!.dispatchEvent(event);});
const outline = async (tool: string) => {await press(tool);for (const [x, y] of [[30, 30], [40, 30], [40, 40]]) point(x, y);};
const sent = () => host.querySelector("[data-sent]")?.getAttribute("points"), leaving = () => [...host.querySelectorAll("[data-leaving]")].map(node => node.getAttribute("data-region"));
/** The runtime's list of what was sent, as the workspace hands it to the image. */
type Sent = NonNullable<ReviewImageCanvasProps["drawings"]>[number];
const waitingFor = (own: Partial<Sent>): Sent => ({id: 1, operation: "add", ids: [], polygon: [], merged: [], on: {}, state: "saving", reason: "", reload: false, ...own});
const polygon = () => host.querySelector("polygon:not([data-sent]):not([data-kept])")?.getAttribute("points"), alert = () => host.querySelector("[role=alert]")?.textContent, box = () => host.querySelector<HTMLElement>("[data-review-frame] > [tabindex]")!;
const triangle: [number, number][] = [[30, 30], [40, 30], [40, 40]], TRIANGLE = "30,30 40,30 40,40";

describe("a correction that is being saved", () => {
  it("is let go of at once, shown as it will be, and the next one is drawn meanwhile", async () => {
    const onSave = vi.fn(), onEditingChange = vi.fn(), own = {onEdit: vi.fn(), onSave, onEditingChange};
    draw(own);await outline("領域を描画");await press("描画を保存");
    expect(onSave).toHaveBeenCalledWith({operation: "add", polygon: triangle, region: 1, merged: [], on: {}});expect(own.onEdit).not.toHaveBeenCalled();expect(onEditingChange.mock.calls).toEqual([[true], [false]]);
    const drawings = [waitingFor({polygon: triangle})];draw({...own, drawings});expect(sent()).toBe(TRIANGLE);expect(alert()).toBeUndefined();
    await press("領域を描画");for (const [x, y] of [[10, 30], [20, 30], [20, 40]]) point(x, y);
    // The answer comes while it is drawn: the outlines are others, and the drawing goes on.
    draw({...own, editingKey: "f:nuclei:r2", contours: [{id: 1, points: square(0)}, {id: 2, points: square(20)}, {id: 3, points: triangle}], drawings: []});
    expect(sent()).toBeUndefined();expect(polygon()).toBe("10,30 20,30 20,40");await press("描画を保存");expect(onSave).toHaveBeenCalledTimes(2);
  });
  it("fades what is taken away, and holds no value of before", () => {
    const atLimit = {stain: null, text: "核の 50% が飽和", said: "飽和（明るさが上限）した画素を含む核：1 個（50%）"}, share = () => host.querySelectorAll("[data-at-limit]").length;
    const values = {label: "核の面積", text: (id: number) => `${id}00`}, named = () => [...host.querySelectorAll("[data-region]")].map(node => node.getAttribute("aria-label")), own = {values, atLimit, onEdit: vi.fn(), onSave: vi.fn()};
    draw(own);expect(share()).toBe(1);expect(named()).toEqual(["領域 1 · 核の面積：100", "領域 2 · 核の面積：200"]);
    const taking: Array<[Partial<Sent>, string[]]> = [[{operation: "replace", ids: [1], polygon: triangle}, ["1"]], [{operation: "merge", ids: [1, 2], merged: [1, 2]}, ["1", "2"]], [{operation: "delete", ids: [2]}, ["2"]]];
    for (const [drawing, gone] of taking) {
      draw({...own, drawings: [waitingFor(drawing)]});expect(leaving()).toEqual(gone);expect(named()).toEqual(["領域 1", "領域 2"]);expect(share()).toBe(0);}
    // An undo and a redo.
    draw({...own, drawings: [], changing: {ids: [2], outlines: [square(40)]}});expect(leaving()).toEqual(["2"]);expect(sent()).toBe("40,0 50,0 50,10 40,10");expect(named()[0]).toBe("領域 1");expect(share()).toBe(0);
    draw(own);expect(leaving()).toEqual([]);expect(named()[1]).toBe("領域 2 · 核の面積：200");expect(share()).toBe(1);
  });
  it("comes back with its reason when it is refused, with the keys of a drawing, and can be saved again or given up", async () => {
    const onSave = vi.fn(), onDrop = vi.fn((_id: number) => {void _id;again([]);}), onReload = vi.fn(), own = {onEdit: vi.fn(), onSave, onDrop, onReload}, again = (drawings: Sent[]) => act(() => root.render(createElement(ReviewImageCanvas, {...BASE, ...own, drawings}))), refused = waitingFor({polygon: triangle, state: "refused", reason: "ほかの領域と重なっています。"});
    draw({...own, drawings: [refused]});
    expect(polygon()).toBe(TRIANGLE);expect(alert()).toBe("保存できませんでした。ほかの領域と重なっています。");expect(document.activeElement).toBe(box());
    await act(async () => {box().dispatchEvent(new KeyboardEvent("keydown", {key: "Backspace", bubbles: true}));});expect(polygon()).toBe("30,30 40,30");await act(async () => {await new Promise(resolve => setTimeout(resolve, 520));});point(40, 40);
    await press("描画を保存");expect(onDrop).toHaveBeenCalledWith(1);expect(onSave).toHaveBeenCalledTimes(1);
    draw({...own, drawings: [{...refused, id: 2, reload: true, reason: "再読み込みしてください。"}]});const again_ = host.querySelector<HTMLButtonElement>("[role=alert] button")!, was = polygon();
    // The box lies on the image: a press on it, or Enter, is none on the image.
    act(() => {again_.dispatchEvent(Object.assign(new MouseEvent("pointerdown", {bubbles: true, button: 0, clientX: 5, clientY: 5}), {pointerId: 1}));again_.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true}));});
    expect(polygon()).toBe(was);expect(onSave).toHaveBeenCalledTimes(1);await act(async () => {again_.click();});expect(onReload).toHaveBeenCalledTimes(1);
    await act(async () => {box().dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true}));});expect(onDrop).toHaveBeenLastCalledWith(2);
  });
  it("waits where the image is not on the screen: another screen is not held up by it", () => {
    const onEditingChange = vi.fn(), own = {onEdit: vi.fn(), onSave: vi.fn(), onEditingChange, drawings: [waitingFor({polygon: triangle, state: "refused", reason: "ほかの領域と重なっています。"})]};
    draw({...own, away: true});expect(onEditingChange).not.toHaveBeenCalled();draw(own);expect(onEditingChange.mock.calls).toEqual([[true]]);expect(polygon()).toBe(TRIANGLE);
  });
  it("comes back also after a deletion that was refused, and both are said", async () => {
    const onDrop = vi.fn(), changed = {state: "refused" as const, reload: true, reason: "再読み込みしてください。"}, gone = waitingFor({...changed, id: 1, operation: "delete", ids: [2]}), own = {onEdit: vi.fn(), onSave: vi.fn(), onDrop, onReload: vi.fn()};
    draw({...own, drawings: [gone, waitingFor({...changed, id: 2, polygon: triangle})]});
    expect(polygon()).toBe(TRIANGLE);expect(alert()).toBe("削除できませんでした。保存できませんでした。再読み込みしてください。再読み込み");
    draw({...own, drawings: [{...gone, reload: false, reason: "ほかの理由。"}, waitingFor({id: 2, state: "refused", reason: "ほかの領域と重なっています。", polygon: triangle})]});expect(alert()).toBe("削除できませんでした。ほかの理由。保存できませんでした。ほかの領域と重なっています。");
  });
  it("does not come back on an image that takes no correction now", () => {
    const onEditingChange = vi.fn(), drawings = [waitingFor({polygon: triangle, state: "refused", reason: "ほかの領域と重なっています。"})];
    draw({onEditingChange, drawings});expect(onEditingChange).not.toHaveBeenCalled();expect(polygon()).toBeUndefined();expect(alert()).toBeUndefined();
    draw({onEdit: vi.fn(), onSave: vi.fn(), onEditingChange, drawings});expect(polygon()).toBe(TRIANGLE);
  });
  it("leaves a region alone whose correction is not saved yet, says so, and lets the others be corrected", async () => {
    const onSave = vi.fn(), own = {onEdit: vi.fn(), onDelete: vi.fn(), onSave}, tool = (name: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`)!, SAVING = "この領域は保存中です。";
    for (const waiting of [{operation: "replace" as const, ids: [1], polygon: triangle}, {operation: "split" as const, ids: [1], polygon: triangle}, {operation: "merge" as const, ids: [1, 3], merged: [1, 3]}]) {
      draw({...own, drawings: [waitingFor(waiting)]});
      for (const name of ["輪郭を再描画", "領域を分割", "領域を結合", "選択領域を削除"]) {expect([tool(name).getAttribute("aria-disabled"), tool(name).title]).toEqual(["true", SAVING]);await press(name);}
      await act(async () => {box().dispatchEvent(new KeyboardEvent("keydown", {key: "Delete", bubbles: true}));});
      expect(onSave).not.toHaveBeenCalled();expect(host.querySelector("[data-drawing=true]")).toBeNull();expect(alert()).toBe(SAVING);expect(tool("領域を描画").getAttribute("aria-disabled")).toBeNull();
    }
    // It is no part of a merge either.
    draw({...own, selected: 2, drawings: [waitingFor({operation: "replace", ids: [1], polygon: triangle})]});await press("領域を結合");await act(async () => {host.querySelector('[data-region="1"]')!.dispatchEvent(new MouseEvent("click", {bubbles: true}));});
    expect(tool("描画を保存").disabled).toBe(true);await press("描画の取り消し");await press("選択領域を削除");expect(onSave).toHaveBeenCalledTimes(1);
    draw({...own, drawings: []});expect(alert()).toBeUndefined();expect(tool("輪郭を再描画").getAttribute("aria-disabled")).toBeNull();
  });
  it("holds nothing up any more when its image goes away while it is open", async () => {
    const onEditingChange = vi.fn(), own = {onEdit: vi.fn(), onEditingChange};
    for (const props of [own, {...own, onSave: vi.fn(), drawings: [waitingFor({polygon: triangle, state: "refused", reason: "ほかの領域と重なっています。"})]}]) {
      draw(props);if (props === own) await press("領域を描画");expect(onEditingChange.mock.calls).toEqual([[true]]);
      act(() => root.render(null));expect(onEditingChange.mock.calls).toEqual([[true], [false]]);onEditingChange.mockClear();
    }
    // With nothing open there is nothing to be said.
    draw(own);act(() => root.render(null));expect(onEditingChange).not.toHaveBeenCalled();
  });
  it("is not bound to the picture under it: that of another image can still stand there, and another one comes", () => {
    const own = {onEdit: vi.fn(), onSave: vi.fn(), drawings: [waitingFor({polygon: triangle, state: "refused", reason: "ほかの領域と重なっています。"})]};
    draw({...own, src: "blob:before"});draw({...own, src: "blob:own"});expect(polygon()).toBe(TRIANGLE);expect(alert()).toBe("保存できませんでした。ほかの領域と重なっています。");
  });
  it("says that a region is being saved only as long as it is the one that is chosen", async () => {
    const own = {onEdit: vi.fn(), onSave: vi.fn(), drawings: [waitingFor({operation: "replace", ids: [1], polygon: triangle})]};draw(own);await press("輪郭を再描画");expect(alert()).toBe("この領域は保存中です。");
    draw({...own, selected: 2});expect(alert()).toBeUndefined();draw(own);expect(alert()).toBeUndefined();
  });
  it("takes no point in the moment in which it comes back: that press was meant for something else", async () => {
    vi.useFakeTimers({toFake: ["performance"]});
    try {
      const own = {onEdit: vi.fn(), onSave: vi.fn()};draw({...own, drawings: [waitingFor({polygon: triangle, state: "refused", reason: "ほかの領域と重なっています。"})]});
      point(5, 50);expect(polygon()).toBe(TRIANGLE);vi.advanceTimersByTime(600);point(5, 50);expect(polygon()).toBe(`${TRIANGLE} 5,50`);
      // Another drawing begins at once, also in that moment.
      draw({...own, drawings: []});await press("描画の取り消し");draw({...own, drawings: [waitingFor({id: 2, polygon: triangle, state: "refused"})]});draw({...own, drawings: []});await press("描画の取り消し");
      await press("領域を描画");point(5, 50);expect(polygon()).toBe("5,50");
    } finally {vi.useRealTimers();}
  });
  it("leaves the drawing that goes on alone when the one before is refused, says so, and brings that one after it", async () => {
    const onSave = vi.fn(), own = {onEdit: vi.fn(), onSave, onDrop: vi.fn()}, first = waitingFor({polygon: square(20)});
    draw({...own, drawings: [first]});await press("領域を描画");point(1, 40);point(5, 40);
    draw({...own, drawings: [{...first, state: "refused", reason: "ほかの領域と重なっています。"}]});
    expect(polygon()).toBe("1,40 5,40");expect(host.querySelector("[data-kept]")).not.toBeNull();expect(alert()).toBe("前の描画を保存できませんでした。ほかの領域と重なっています。");
    point(5, 45);await press("描画を保存");expect(onSave.mock.calls[0][0].polygon).toEqual([[1, 40], [5, 40], [5, 45]]);
    expect(polygon()).toBe("20,0 30,0 30,10 20,10");expect(host.querySelector("[data-kept]")).toBeNull();
  });
  it("can be saved after the outlines were read again, unless the region that it corrects is another one now", async () => {
    const onSave = vi.fn(), own = {onEdit: vi.fn(), onSave};draw(own);await outline("輪郭を再描画");
    draw({...own, editingKey: "f:nuclei:r2", contours: [{id: 1, points: square(0)}]});expect(polygon()).toBe(TRIANGLE);expect(alert()).toBeUndefined();
    draw({...own, editingKey: "f:nuclei:r3", contours: [{id: 1, points: square(5)}]});expect(polygon()).toBeUndefined();expect(alert()).toContain("描画を取り消してから再編集してください");
    await press("描画の取り消し");await outline("輪郭を再描画");draw({...own, editingKey: "g:nuclei:r3", place: "g:nuclei", contours: [{id: 1, points: square(5)}]});expect(polygon()).toBeUndefined();
  });
  it("is deleted at once as well, also while another correction is saved", async () => {
    const onSave = vi.fn();draw({onEdit: vi.fn(), onDelete: vi.fn(), onSave, drawings: [waitingFor({polygon: triangle})]});await press("選択領域を削除");
    expect(onSave).toHaveBeenCalledWith({operation: "delete", polygon: [], region: 1, merged: [], on: {1: JSON.stringify([square(0)])}});
  });
  it("looks as before where a correction is a job", async () => {
    const save = vi.fn(() => new Promise<void>(() => {}));draw({onEdit: save});await outline("領域を描画");const drawing = () => host.querySelector("polygon")!.outerHTML, before = drawing();
    await press("描画を保存");expect(drawing()).toBe(before);expect(leaving()).toEqual([]);
  });
});
