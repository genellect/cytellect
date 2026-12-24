import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
import {expect, it} from "vitest";
import {Elapsed, elapsedText} from "./Elapsed";

it("counts whole seconds from the start of the wait and never below zero (#317 A6)", () => {
  expect([0, 999, 1000, 12_700, -5].map(elapsedText)).toEqual(["0 秒", "0 秒", "1 秒", "12 秒", "0 秒"]);
});
it("starts at zero and is not read out each second", () => {
  expect(renderToStaticMarkup(createElement(Elapsed))).toBe('<span aria-live="off" data-elapsed="">0 秒</span>');
  // Beside the progress line, a short wait shows no count.
  expect(renderToStaticMarkup(createElement(Elapsed, {after: 3}))).toBe("");
});
