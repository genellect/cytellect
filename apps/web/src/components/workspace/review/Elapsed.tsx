"use client";
/** The seconds since this wait began, counted on this screen (#317 A6): a wait with no step to show still moves. */
import {useEffect, useState} from "react";

export const elapsedText = (milliseconds: number) => `${Math.max(0, Math.floor(milliseconds / 1000))} 秒`;

/** The milliseconds since the component was mounted, updated each second. */
export function useElapsed(): number {
  const [start] = useState(() => Date.now()), [now, setNow] = useState(start);
  useEffect(() => {const timer = setInterval(() => setNow(Date.now()), 1000);return () => clearInterval(timer);}, []);
  return now - start;
}

/** Mounted when the wait starts. Not read out each second: what waits announces its own end. `after`: seconds before it
 * shows, where most waits are short. */
export function Elapsed({after = 0}: {after?: number}) {
  const elapsed = useElapsed();
  return elapsed < after * 1000 ? null : <span aria-live="off" data-elapsed="">{elapsedText(elapsed)}</span>;
}
