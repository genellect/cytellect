"use client";
import {useSyncExternalStore} from "react";

/** Whether the window is no wider than this. For what stands in another place on a small screen: the page itself has it there, so that the
 * keyboard and a screen reader find it where the eye does. (Order given by a style sheet moves only the picture.) Where there is no window
 * to measure, as in the prerendered page and in jsdom, there is room. */
export function useNarrow(pixels: number): boolean {
  const list = () => typeof matchMedia === "function" ? matchMedia(`(max-width:${pixels}px)`) : null;
  return useSyncExternalStore(changed => {const own = list();own?.addEventListener("change", changed);return () => own?.removeEventListener("change", changed);},
    () => list()?.matches ?? false, () => false);
}
