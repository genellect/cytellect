"use client";
import {useEffect, useEffectEvent, useState} from "react";
import {askedTwice} from "./unanswered";

/** What a part of the screen reads for itself, by `key`. An answer that does not come is asked for once more, and then on `again`; `lost`: it did
 * not come, also while it is asked for again (`asking`). The screen says so with OnItsWay, and takes it for no answer. */
export function useAnswer<T>(key: string | null, ask: (signal: AbortSignal) => Promise<T>): {value: T | undefined; lost: boolean; asking: boolean; again: () => void} {
  const [held, setHeld] = useState<{key: string | null; turn: number; value?: T; lost: boolean} | null>(null), [turn, setTurn] = useState(0);
  const read = useEffectEvent(ask);
  useEffect(() => {
    if (key === null) return;
    const left = new AbortController(), {signal} = left;
    askedTwice(async () => {signal.throwIfAborted();return read(signal);}).then(
      value => {if (!signal.aborted) setHeld({key, turn, value, lost: false});},
      () => {if (!signal.aborted) setHeld({key, turn, lost: true});});
    return () => left.abort();
  }, [key, turn]);
  const own = held?.key === key ? held : null;
  return {value: own?.value, lost: !!own?.lost, asking: own?.turn !== turn, again: () => setTurn(before => before + 1)};
}
