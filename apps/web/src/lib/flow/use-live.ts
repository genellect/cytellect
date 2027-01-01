"use client";
import {useEffect, useRef, useState} from "react";
import {ApiError, errorMessage, request as send} from "../api";
import type {components} from "../generated";

export type LiveRequest = components["schemas"]["LiveComparisonRequest"];
export type LiveAnswer = components["schemas"]["LiveComparisonAnswer"];
type Answered = LiveAnswer["comparisons"][number] | null;
export interface LiveState {
  /** One for each measure asked for; null where a small figure has no answer yet. */
  answer: Omit<LiveAnswer, "comparisons"> & {comparisons: Answered[]} | null;
  /** An answer to the images as they are now is on its way; the one on the screen is that before. */
  pending: boolean;
  /** The answer was asked for while further images were still measured. */
  part: boolean;
  error: string;
  /** What the caller called the question of this answer; "" before the first one. */
  of: string;
}
const NONE: LiveState = {answer: null, pending: false, part: false, error: "", of: ""};
/** Several corrections in a row are one question. */
const WAIT_MS = 120;

/** The answer to a question that changes while a slider moves: one is under way at a time, and the next one asks for where
 * the slider stands then. Null before the first answer, and when nothing is asked. */
export function useFollowing(workspace: string | undefined, request: LiveRequest | null): LiveAnswer | null {
  const [answer, setAnswer] = useState<LiveAnswer | null>(null), under = useRef(false), latest = useRef<{workspace: string; body: string} | null>(null);
  const body = workspace && request ? JSON.stringify(request) : "";
  useEffect(() => {
    latest.current = workspace && body ? {workspace, body} : null;
    if (!latest.current) {setAnswer(null);return;}
    if (under.current) return;
    under.current = true;
    void (async () => {
      for (let own = latest.current, asked = ""; own && own.body !== asked; own = latest.current) {
        asked = own.body;
        const got = await send<LiveAnswer>(`/v1/workspaces/${own.workspace}/live-comparison`, {method: "POST", body: own.body}).catch(() => null);
        if (got && latest.current) setAnswer(got);
      }
      under.current = false;
    })();
  }, [workspace, body]);
  return answer;
}

/** The comparison of the images as they are now (POST …/live-comparison), asked anew after every change: first the measure of
 * the figure, then those of the small figures beside it, which keep what they show until theirs are there. `part`: further images are still
 * measured. `of`: what the figure is about; the answer that is there may still be about something else. */
export function useLive(workspace: string | undefined, request: LiveRequest | null, part = false, of = ""): LiveState {
  const [state, setState] = useState<LiveState>(NONE), latest = useRef(request), among = useRef(part), about = useRef(of), known = useRef({workspace, answers: new Map<string, Answered>()}), key = workspace && request ? `${workspace} ${JSON.stringify(request)}` : "";
  useEffect(() => {latest.current = request;among.current = part;about.current = of;});
  useEffect(() => {
    if (!key) {setState(NONE);return;}
    const stop = new AbortController();
    setState(previous => ({...previous, pending: true}));
    if (known.current.workspace !== workspace) known.current = {workspace, answers: new Map()};
    const timer = setTimeout(async () => {
      const part = among.current, of = about.current, {measures, ...rest} = latest.current!, marks = measures.map(({selection}) => JSON.stringify(selection)), before = known.current.answers;
      const ask = (own: typeof measures) => send<LiveAnswer>(`/v1/workspaces/${workspace}/live-comparison`, {method: "POST", body: JSON.stringify({...rest, measures: own}), signal: stop.signal});
      try {
        const answer = await ask(measures.slice(0, 1));
        const show = (comparisons: Answered[]) => {
          if (stop.signal.aborted) return;
          known.current.answers = new Map(marks.map((mark, index) => [mark, comparisons[index]]));
          setState({answer: {...answer, comparisons}, pending: false, part, error: "", of});
        };
        show([answer.comparisons[0], ...marks.slice(1).map(mark => before.get(mark) ?? null)]);
        if (measures.length > 1 && !stop.signal.aborted) {
          const others = await ask(measures.slice(1)).catch(() => null);
          if (others) show([answer.comparisons[0], ...others.comparisons]);
        }
      } catch (error) {
        if (stop.signal.aborted) return;
        // Nothing is measured yet: that is no failure.
        setState(error instanceof ApiError && error.code === "analysis_not_ready" ? {...NONE, of} : previous => ({...previous, ...previous.of === of ? {} : {answer: null, of}, pending: false, error: errorMessage(error)}));
      }
    }, WAIT_MS);
    return () => {clearTimeout(timer);stop.abort();};
  }, [workspace, key]);
  return state;
}
