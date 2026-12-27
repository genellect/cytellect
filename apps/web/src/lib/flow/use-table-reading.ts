"use client";
import {useEffect, useEffectEvent, useMemo, useRef, useState} from "react";
import {ApiError, request as send} from "../api";
import type {components} from "../generated";
import {TABLE_SCOPE_VERSION} from "../table-ai";
import {divided, dividedBy, knownBefore, madeBySame, type Divided} from "./by-table";
import type {Cells} from "./cells";
import {EMPTY, setControl, type Experiment} from "./experiment";
import {fromReading} from "./from-reading";
import {readNames} from "./image-names";
import {readTable} from "./table";
import {takeAnswer} from "./table-answer";
import {askedOf, keyOf, type Asked} from "./table-asked";
import {alike, dividedLike, divisionOf} from "./table-division";
import {columnsSaid} from "./table-said";
import type {NamedImage} from "./table-key";

type Schemas = components["schemas"];
export type ReadingStatus = Schemas["TableReadingStatus"];
/** A p value waits so long for the table to be read, and no longer: then the division by the rules counts (§2). */
const WAIT_MS = 15_000;
/** The same where nothing is sent, and only what is known of such a table is looked for. */
const LOOK_MS = 2_000;
/** Another page reads the same table: asked again until its answer must be there. */
const AGAIN_MS = 2_000, AGAIN = 75;
/** A press or a key so shortly before means that a hand is on the screen. */
const HAND_MS = 1_000;

/** What stands in the line about the reading, always in the same place (§2). */
export type Slot =
  | {kind: "asks"} | {kind: "reading"}
  /** By which columns the images are divided now, and who said it. */
  | {kind: "said"; by: "rules" | "ai" | "same" | "before"; text: string}
  /** The model reads the table in another way than it is divided now. */
  | {kind: "other"; by: "ai" | "before"; text: string; take: () => void};
export interface TableReading {
  status: ReadingStatus | null;
  slot: Slot | null;
  /** The p value waits for the table. `fresh`: the figure is about the groups that there are now. */
  holds: (fresh: boolean) => boolean;
  /** An answer is still awaited, so that the figure can say why it has no p value. */
  waits: boolean;
  /** 「AI で読む」, and the same in the settings; `false` takes it back. */
  allow: (allowed: boolean) => Promise<void>;
  /** The line is closed, until another table comes. */
  close: () => void;
}
/** A table that was pasted, and what was asked about it. */
interface Pasted {after: Experiment; made: Divided; asked: Asked; key: string | null}
/** What a model or the researcher had said of such a table, as a division of the experiment as it is. */
interface Found {by: "ai" | "before"; divide: (now: Experiment) => Experiment | null; taken: boolean}

const statusOf = () => send<ReadingStatus>("/v1/ai/table-reading");
const put = <T,>(path: string, body: unknown) => send<T>(path, {method: "PUT", body: JSON.stringify(body)});
const pause = (milliseconds: number) => new Promise(resolve => setTimeout(resolve, milliseconds));

/** Whether a hand is on the line about the table or on any button, or was just now anywhere: then nothing moves. */
function useHand() {
  const last = useRef(-Infinity), down = useRef(false);
  useEffect(() => {
    const press = () => {down.current = true;last.current = performance.now();}, release = () => {down.current = false;last.current = performance.now();}, key = (event: KeyboardEvent) => {if (!["Control", "Meta", "Shift", "Alt"].includes(event.key) && !event.ctrlKey && !event.metaKey) last.current = performance.now();};
    const all = [["pointerdown", press], ["pointerup", release], ["pointercancel", release], ["keydown", key]] as const;
    for (const [name, does] of all) window.addEventListener(name, does as EventListener, true);
    return () => {for (const [name, does] of all) window.removeEventListener(name, does as EventListener, true);};
  }, []);
  return () => down.current || performance.now() - last.current < HAND_MS || !!document.querySelector("[data-table-note]:hover, [data-table-note]:focus-within, [role=menu], button:hover");
}

/**
 * Reading a pasted table with AI (docs/drafts/researcher-flow/table-reading.md): asks once, keeps the p value back while it reads, divides
 * the images anew when the answer comes in time and nobody has touched anything, and offers it in one line otherwise. The table and what its
 * columns are used for are kept with the analysis. While the service says that it is off, nothing of it happens.
 */
export function useTableReading({workspace, experiment, images, ready, change, attach, selecting}: {
  workspace: string | undefined; experiment: Experiment; images: readonly NamedImage[]; ready: boolean;
  change: (next: Experiment) => void;
  /** Puts the table that was kept beside the experiment that came of it. */
  attach: (next: Experiment) => void;
  /** Images are chosen: something is about to be done with them. */
  selecting: boolean;
}): TableReading & {onTaken: (next: Experiment, cells: Cells) => void} {
  const [status, setStatus] = useState<ReadingStatus | null>(null), [pasted, setPasted] = useState<Pasted | null>(null), [phase, setPhase] = useState<"none" | "looks" | "asks" | "reading" | "done">("none"), [found, setFound] = useState<Found | null>(null);
  // "wait": until the answer or the time is there; "figure": until the figure has the groups that came of it.
  const [hold, setHold] = useState<"wait" | "figure" | null>(null), [closed, setClosed] = useState<Pasted | null>(null), turn = useRef(0), kept = useRef({workspace: "", text: "", by: "rules"}), before = useRef<Pasted | null>(null), hand = useHand(), ids = useMemo(() => images.map(({id}) => id), [images]), latest = useRef({experiment, ids, change, selecting});
  const enabled = !!status?.enabled;
  // An answer finds the screen as it is when it comes.
  useEffect(() => {latest.current = {experiment, ids, change, selecting};});
  useEffect(() => {
    if (!workspace) return;
    let live = true;
    statusOf().then(own => {if (live) setStatus(own);}).catch(() => {/* An API that does not know it: it is off. */});
    return () => {live = false;};
  }, [workspace]);
  // Another analysis has its own table.
  useEffect(() => () => {turn.current++;before.current = null;setPasted(null);setPhase("none");setFound(null);setHold(null);}, [workspace]);

  const settle = (own: Pasted, next: Found, held: boolean) => {
    const {experiment: here, ids: all, change: put_, selecting: chosen} = latest.current, divided_ = next.divide(here);
    setPhase("done");
    // What the researcher did meanwhile stays. A hand on the screen finds everything where it was.
    if (held && divided_ && !alike(divided_, here, all) && alike(here, own.after, all) && !hand() && !chosen) {
      setFound({...next, taken: true});setHold("figure");put_(divided_);
    } else {setFound(next);setHold(null);}
  };
  const read = async (own: Pasted, at: number, ask: boolean, wait: number) => {
    if (!own.key) {setPhase("done");setHold(null);return;}
    let held = wait > 0;
    const release = () => {if (turn.current === at) {held = false;setHold(null);}}, timer = setTimeout(release, wait), body = JSON.stringify({key: own.key, context: ask ? own.asked.context : null});
    try {
      for (let count = 0; ; count++) {
        const answer = await send<Schemas["TableKnown"]>(`/v1/workspaces/${workspace}/table-reading`, {method: "POST", body}).catch(async (error: unknown) => {
          if (!(error instanceof ApiError && error.code === "table_reading_in_progress") || count >= AGAIN) throw error;
          await pause(AGAIN_MS);return null;
        });
        if (turn.current !== at) return;
        if (!answer) continue;
        const {answer: said, correction} = answer;
        if (correction) settle(own, {by: "before", divide: here => withControlOf(here, dividedLike(here, own.made, own.asked, correction, "researcher"), own.after), taken: false}, held);
        else if (said) settle(own, {by: "ai", divide: here => {const taken = takeAnswer(here, own.made, own.asked, said);return taken.refused === null ? withControlOf(here, taken.experiment, own.after) : null;}, taken: false}, held);
        else {
          const offers = status?.state === "available" && !status.allowed && !status.asked;
          setPhase(offers ? "asks" : "done");release();
          // It stands there once for an account; from then on it is in the settings.
          if (offers) void put("/v1/ai/table-reading", {allowed: false, scope: TABLE_SCOPE_VERSION}).catch(() => {});
        }
        break;
      }
    } catch {
      // No failure is told: the division by the rules counts. A limit that was reached stands in the settings.
      if (turn.current !== at) return;
      setPhase("done");release();
      if (ask) statusOf().then(setStatus).catch(() => {});
    } finally {clearTimeout(timer);}
  };
  const onTaken = (after: Experiment, cells: Cells) => {
    const made = dividedBy(after), at = ++turn.current, ask = !!status?.allowed && status.state === "available";
    if (!enabled || !made) return;
    const asked = askedOf({made, images, cells, earlier: before.current && {table: before.current.made.table, uses: before.current.made.uses}});
    setPasted(null);setFound(null);setPhase(ask ? "reading" : "looks");setHold("wait");
    void keyOf(asked, status!.prompt_version).then(key => {
      if (turn.current !== at) return;
      const own = {after, made, asked, key};
      before.current = own;kept.current = {workspace: workspace!, text: "", by: "rules"};cellsOf.set(asked, cells);setPasted(own);
      void read(own, at, ask, ask ? WAIT_MS : LOOK_MS);
    });
  };
  const allow = async (allowed: boolean) => {
    const own = await put<ReadingStatus>("/v1/ai/table-reading", {allowed, scope: TABLE_SCOPE_VERSION});
    setStatus(own);
    // The figure has its p value already: from here on nothing changes by itself.
    if (own.allowed && phase === "asks" && pasted) {setPhase("reading");void read(pasted, turn.current, true, 0);}
  };

  // What the columns are used for is kept whenever it changes. Whoever takes back what came of an answer has corrected it.
  const made = dividedBy(experiment), division = useMemo(() => made && pasted && divisionOf(made, pasted.asked), [made, pasted]);
  const keep = useEffectEvent(() => {
    const text = JSON.stringify([pasted!.key, division]), {current} = kept, by = made!.by === "rules" && current.by !== "rules" ? "researcher" : made!.by;
    if (current.workspace !== workspace || current.text === text) return;
    kept.current = {workspace: workspace!, text, by};
    void put(`/v1/workspaces/${workspace}/table`, {key: pasted!.key, cells: cellsOf.get(pasted!.asked), division, by}).catch(() => {/* The images are divided all the same. */});
  });
  useEffect(() => {if (enabled && division && pasted?.key) keep();}, [enabled, division, pasted]);

  // An analysis that is opened again has its table, as long as the images still stand as it divided them.
  const reopen = useEffectEvent(async () => {
    const at = turn.current, saved = await send<Schemas["KeptTable"] | null>(`/v1/workspaces/${workspace}/table`).catch(() => null);
    if (!saved || turn.current !== at) return;
    const table = readTable(saved.cells as Cells, images);
    if (!table) return;
    const reading = readNames(images), names = fromReading(reading, EMPTY), after = divided(names, table, knownBefore(names, reading)), first = dividedBy(after)!, asked = askedOf({made: first, images, cells: saved.cells as Cells}), key = await keyOf(asked, status!.prompt_version), here = latest.current.experiment;
    const again = key === saved.key ? dividedLike(here, first, asked, saved.division, saved.by) : null;
    if (!again || turn.current !== at || dividedBy(here) || !alike(again, here, images.map(({id}) => id))) return;
    kept.current = {workspace: workspace!, text: JSON.stringify([key, saved.division]), by: saved.by};
    const own = {after, made: first, asked, key};
    cellsOf.set(asked, saved.cells as Cells);before.current = own;setPasted(own);setPhase("done");setFound(null);
    attach(madeBySame(again, {...here}));
  });
  const opens = enabled && ready && images.length > 0 && !!workspace;
  useEffect(() => {if (opens) void reopen();}, [opens, workspace]);

  const other = useMemo(() => {const own = phase === "done" && found && !found.taken ? found.divide(experiment) : null;return own && !alike(own, experiment, ids) ? own : null;}, [phase, found, experiment, ids]);
  // The table itself was taken back: nothing is open about it any more, and nothing waits.
  const gone = useMemo(() => !made && !!pasted && alike(experiment, pasted.made.before, ids), [made, pasted, experiment, ids]);
  const slot = ((): Slot | null => {
    if (!enabled || !pasted || phase === "none" || closed === pasted || gone) return null;
    if (phase === "asks" || phase === "reading") return {kind: phase};
    if (other) return {kind: "other", by: found!.by, text: columnsSaid(other, dividedBy(other)!, ids), take: () => {setFound({...found!, taken: true});change(other);}};
    return made ? {kind: "said", by: found && !found.taken ? found.by === "ai" ? "same" : "before" : made.by === "ai" ? "ai" : found?.by === "before" && made.by === "researcher" ? "before" : "rules", text: columnsSaid(experiment, made, ids)} : null;
  })();
  return {status, slot, holds: fresh => !gone && (hold === "wait" || hold === "figure" && !fresh), waits: !gone && hold !== null, allow, onTaken, close: () => setClosed(pasted)};
}
/** What was copied, for as long as the table is known. */
const cellsOf = new WeakMap<Asked, Cells>();
/** The control that the researcher chose meanwhile stays the control, where there still is a group of its name. */
function withControlOf(here: Experiment, next: Experiment | null, after: Experiment): Experiment | null {
  const name = (own: Experiment) => own.groups.find(({id}) => id === own.control_group_id)?.label ?? null, chosen = name(here);
  if (!next || chosen === name(after)) return next;
  const group = next.groups.find(({label}) => label === chosen);
  return group ? madeBySame(next, setControl(next, group.id)) : next;
}
