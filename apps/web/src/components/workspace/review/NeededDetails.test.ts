// @vitest-environment jsdom
import {act, createElement} from "react";
import {createRoot, type Root} from "react-dom/client";
import {afterEach, beforeEach, describe, expect, it} from "vitest";
import {NeededDetails} from "./NeededDetails";

// React reports state updates outside act() unless the environment says it is a test.
(globalThis as {IS_REACT_ACT_ENVIRONMENT?: boolean}).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement, root: Root;
beforeEach(() => {host = document.createElement("div");document.body.append(host);root = createRoot(host);});
afterEach(() => {act(() => root.unmount());host.remove();});
const show = (needed: boolean, arrived?: string) => act(() => root.render(createElement(NeededDetails, {needed, arrived, summary: "実験情報"}, createElement("input"))));
const part = () => host.querySelector("details")!, input = () => host.querySelector("input")!;

describe("a part that opens while it is needed", () => {
  it("follows the need while nobody is in it", () => {
    show(false);expect(part().open).toBe(false);
    show(true);expect(part().open).toBe(true);
    show(false);expect(part().open).toBe(false);
  });
  it("stays open under the hands of whoever fills it in", () => {
    show(true);input().focus();
    show(false, "first");expect(part().open).toBe(true);expect(document.activeElement).toBe(input());
    show(false, "second");expect(part().open).toBe(true);
    // The next result is not to arrive below a table that nobody is in any more.
    input().blur();show(false, "second");expect(part().open).toBe(true);
    show(false, "third");expect(part().open).toBe(false);
  });
  it("leaves alone what the researcher opened or closed while the need did not change", () => {
    show(false);part().open = true;
    show(false, "next");expect(part().open).toBe(true);
    show(true);part().open = false;
    show(true);expect(part().open).toBe(false);
  });
});
