"use client";
import {useEffect, useEffectEvent, useState} from "react";
import {askedTwice} from "./unanswered";
import {sessionTrouble} from "./web-session";

/** Asks `again` for what was `lost`, once somebody has signed in again whose session was over. */
export function useSignedInAgain(lost: boolean, again: () => void) {
  const back = useEffectEvent(() => {if (lost) again();});
  useEffect(() => {
    let over = sessionTrouble.get() === "ended";
    return sessionTrouble.subscribe(() => {const now = sessionTrouble.get() === "ended"; if (over && !now) back(); over = now;});
  }, []);
}

/** What a part of the screen reads for itself, by `key`. An answer that does not come is asked for once more, and then on `again`; `lost`: it did
 * not come, also while it is asked for again (`asking`). The screen says so with OnItsWay, and takes it for no answer. */
export function useAnswer<T>(key: string | null, ask: (signal: AbortSignal) => Promise<T>): {value: T | undefined; lost: boolean; /** Why it did not come. */ error: unknown; asking: boolean; again: () => void} {
  const [held, setHeld] = useState<{key: string | null; turn: number; value?: T; lost: boolean; error?: unknown} | null>(null), [turn, setTurn] = useState(0);
  const read = useEffectEvent(ask);
  useEffect(() => {
    if (key === null) return;
    const left = new AbortController(), {signal} = left;
    askedTwice(async () => {signal.throwIfAborted();return read(signal);}).then(
      value => {if (!signal.aborted) setHeld({key, turn, value, lost: false});},
      error => {if (!signal.aborted) setHeld({key, turn, lost: true, error});});
    return () => left.abort();
  }, [key, turn]);
  const own = held?.key === key ? held : null;
  const again = () => setTurn(before => before + 1);
  useSignedInAgain(!!own?.lost, again);
  return {value: own?.value, lost: !!own?.lost, error: own?.error, asking: own?.turn !== turn, again};
}
