import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {createInView} from "./use-in-view";

beforeEach(() => {vi.useFakeTimers();});
afterEach(() => {vi.useRealTimers();});

it("tells the images in view together, with the open one", () => {
  const show = vi.fn(), view = createInView(show, 60);
  view.note("a", true);view.note("b", true);view.note("c", true);view.note("a", false);
  expect(show).not.toHaveBeenCalled();
  vi.advanceTimersByTime(60);
  expect(show.mock.calls).toEqual([[["b", "c"]]]);
  view.open("z");view.open("z");vi.advanceTimersByTime(60);
  expect(show.mock.calls.slice(1)).toEqual([[["b", "c", "z"]]]);
  view.open(null);view.note("b", false);view.stop();vi.advanceTimersByTime(60);
  expect(show).toHaveBeenCalledTimes(2);
});
