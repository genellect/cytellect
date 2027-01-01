"use client";
import {useCallback, useEffect, useEffectEvent, useRef, useState} from "react";

/** What the researcher does, one after the other: each waits for the one before it and for what the screen does by
 * itself, and none is refused because something else is under way. ``clear``: the workspace can take the next one.
 * ``acting``: some wait or are under way, and the screen starts nothing by itself meanwhile. */
export function useActions(clear: boolean): {act: <T>(task: () => Promise<T>) => Promise<T>; acting: boolean} {
  const queue = useRef<Array<() => Promise<void>>>([]), under = useRef(false), [left, setLeft] = useState(0), [done, setDone] = useState(0);
  const act = useCallback(<T,>(task: () => Promise<T>) => new Promise<T>((resolve, reject) => {
    queue.current.push(() => Promise.resolve().then(task).then(resolve, reject));
    setLeft(count => count + 1);
  }), []);
  const next = useEffectEvent(async () => {
    const task = queue.current.shift();
    if (!task) return;
    under.current = true;
    await task();
    under.current = false;
    // One that was asked for in the same moment as this one ended leaves the number of them as it was: its turn has come all the same.
    setLeft(count => count - 1);setDone(count => count + 1);
  });
  useEffect(() => {if (left && clear && !under.current) void next();}, [left, done, clear]);
  return {act, acting: left > 0};
}
