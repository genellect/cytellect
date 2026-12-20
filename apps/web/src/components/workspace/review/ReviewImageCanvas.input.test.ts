// @vitest-environment jsdom
import {act, createElement} from "react";
import {createRoot, type Root} from "react-dom/client";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {ReviewImageCanvas, type ReviewImageCanvasProps} from "./ReviewImageCanvas";

// React reports state updates outside act() unless the environment says it is a test.
(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement, root: Root;
beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class {observe() {} unobserve() {} disconnect() {}});
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {act(() => root.unmount()); host.remove(); vi.unstubAllGlobals();});

const square = (x: number): [number, number][] => [[x, 0], [x + 10, 0], [x + 10, 10], [x, 10]];
function draw(props: Partial<ReviewImageCanvasProps>) {
  const all: ReviewImageCanvasProps = {src: "blob:own-range", width: 64, height: 64, label: "対照 視野 1",
    contours: [{id: 1, points: square(0)}, {id: 2, points: square(20)}], selected: 1, onSelect: () => {}, editingKey: "field-1:nuclei:revision-1", ...props};
  act(() => root.render(createElement(ReviewImageCanvas, all)));
}
const remove = () => host.querySelector<HTMLButtonElement>('button[aria-label="選択領域を削除"]')!;
const loadImage = () => act(() => {host.querySelector("image")!.dispatchEvent(new Event("load"));});

describe("review image input while its image is redrawn", () => {
  it("keeps a deletion that is clicked while the same field's image is redrawn under another URL", async () => {
    const onDelete = vi.fn(async () => {});
    draw({onDelete});
    // A new image takes no input until it has loaded (the tools stay disabled while the opening fields load).
    expect(remove().disabled).toBe(true);
    loadImage();
    expect(remove().disabled).toBe(false);
    // The pair's shared display range replaces each image's own: the same field, revision and size under a new URL.
    draw({onDelete, src: "blob:shared-range"});
    expect(remove().disabled).toBe(false);
    await act(async () => {remove().click();});
    expect(onDelete).toHaveBeenCalledWith(1);
  });
  it("waits for the load of another field's image, or of any new URL without an editing identity", () => {
    draw({onDelete: async () => {}});
    loadImage();
    draw({onDelete: async () => {}, src: "blob:field-2", editingKey: "field-2:nuclei:revision-1"});
    expect(remove().disabled).toBe(true);
    loadImage();
    expect(remove().disabled).toBe(false);
    draw({onDelete: async () => {}, src: "blob:field-2-again", width: 128, editingKey: "field-2:nuclei:revision-1"});
    expect(remove().disabled).toBe(true);
    draw({onDelete: async () => {}, src: "blob:unnamed", editingKey: undefined});
    loadImage();
    expect(remove().disabled).toBe(false);
    draw({onDelete: async () => {}, src: "blob:unnamed-redrawn", editingKey: undefined});
    expect(remove().disabled).toBe(true);
  });
});
