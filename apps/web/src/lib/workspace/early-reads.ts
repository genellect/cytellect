/**
 * What the analysis screen reads first, asked for together as soon as the page knows which analysis it opens: while it is still asked who
 * is signed in, and while the script of that screen is on its way. `request` gives an answer to nobody but the person it is about. The
 * screen takes each answer once; what it reads after that it asks for anew.
 */
import {request} from "../api";
import {unanswered} from "../unanswered";

/** An answer that nobody took for so long says too little about now. */
const KEPT_MS = 20_000;
let early = new Map<string, {answer: Promise<unknown>; at: number}>();

/** Asks for all that opens the analysis `id`, and for its saved results where it opens on them (`result`). What was asked for before, for
 * whoever was here then, is forgotten; so it is without `id`. */
export function readEarly(id?: string, result = false) {
  early = new Map();
  if (!id) return;
  const analysis = `/v1/workspaces/${encodeURIComponent(id)}`;
  for (const path of [analysis, ...["region-fields", "adopted-results", "selection", "channel-assignments", "field-links", "analysis-spec", "assistant-messages", ...(result ? ["jobs"] : [])].map(part => `${analysis}/${part}`)]) {
    const answer = request(path);
    answer.catch(() => undefined); // Whoever takes it hears why it failed.
    early.set(path, {answer, at: Date.now()});
  }
}
/** The answer that was asked for early, or else a new one, also where the service could give none then. */
export function read<T>(path: string): Promise<T> {
  const held = early.get(path);
  early.delete(path);
  if (!held || Date.now() - held.at >= KEPT_MS) return request<T>(path);
  return (held.answer as Promise<T>).catch(error => {if (unanswered(error)) return request<T>(path); throw error;});
}
