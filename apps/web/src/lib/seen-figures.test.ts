// @vitest-environment jsdom
import {beforeEach, expect, it, vi} from "vitest";

let {isNew, lookAt, noteFigures} = await import("./seen-figures");
const figure = (id: string, created: number, state = "succeeded") => ({id, kind: "statistics", state, created});
const show = (analysis: string | null, sight: DocumentVisibilityState = "visible") => {
  window.history.replaceState(null, "", analysis ? `/workspace/?id=${analysis}` : "/");
  Object.defineProperty(document, "visibilityState", {value: sight, configurable: true});
  lookAt();
};
/** Another tab or a later visit: what this module knows is gone, what the browser keeps stays. */
async function anotherTab() {vi.resetModules(); (await import("./web-session")).openFor("a.lab"); ({isNew, lookAt, noteFigures} = await import("./seen-figures"));}
beforeEach(async () => {localStorage.clear(); await anotherTab();});

it("calls nothing new that was never opened here", () => {
  show(null);
  expect(isNew("w", figure("a", 1))).toBe(false);
});

it("marks the first figure of an analysis that was opened before it had one", async () => {
  show("w");
  noteFigures("w", [figure("x", 9, "failed"), {...figure("y", 9), kind: "analysis"}]);
  await anotherTab(); show(null);
  expect(isNew("w", figure("a", 1))).toBe(true);
});

it("marks no figure that was drawn while the analysis was in sight, also in another window", async () => {
  show("w");
  noteFigures("w", [figure("a", 1)]);
  noteFigures("w", [figure("b", 5)]);
  await anotherTab(); show(null);
  expect([isNew("w", figure("b", 5)), isNew("w", figure("a", 1)), isNew("w", figure("c", 6))]).toEqual([false, false, true]);
});

it("marks a figure that was asked for before the person left and finished afterwards", async () => {
  show("w");
  noteFigures("w", [figure("a", 1), figure("b", 5, "running")]);
  await anotherTab(); show(null);
  expect(isNew("w", figure("b", 5))).toBe(true);
});

it("marks a figure that came while its tab or its analysis was out of sight, until somebody looks", () => {
  show("w");
  noteFigures("w", [figure("a", 1)]);
  show("w", "hidden");
  noteFigures("w", [figure("b", 5)]);
  expect(isNew("w", figure("b", 5))).toBe(true);
  // The list, or another analysis, in the same tab.
  show(null); show("other");
  expect(isNew("w", figure("b", 5))).toBe(true);
  show("w");
  expect(isNew("w", figure("b", 5))).toBe(false);
});

it("is each person's own, and goes with their sign-out", async () => {
  show("w");
  noteFigures("w", [figure("a", 1)]);
  expect(Object.keys(localStorage).filter(key => key.includes("seen"))).toEqual(["cytellect.seen@a.lab"]);
  const session = await import("./web-session");
  session.closeForAll();
  noteFigures("w", [figure("b", 5)]);
  expect(Object.keys(localStorage).filter(key => key.includes("seen"))).toEqual([]);
});
