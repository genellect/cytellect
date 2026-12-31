"use client";
/** An analysis in the list: its figure, or the empty axis on which it will stand, its name, and what it holds. */
import {useEffect, useRef, useState} from "react";
import {axisNames, factsText, gone, readFacts, readProgress, type Analysis, type AnalysisFacts, type Progress} from "@/lib/analyses";
import {isNew} from "@/lib/seen-figures";
import styles from "./entry.module.css";

/** How often the progress of what is running is read. */
const PROGRESS_MS = 15_000;

const EmptyAxis = ({axis: {slanted, base, names}}: {axis: ReturnType<typeof axisNames>}) =>
  <svg viewBox="0 0 340 200" aria-hidden="true" data-slanted={slanted || undefined}>
    {[0, 1, 2, 3, 4].map(line => <path key={line} d={`M36 ${10 + line * (base - 10) / 4}H336`}/>)}
    {names.map(({text, at}) => <text key={at} transform={slanted ? `translate(${at + 4} ${base + 14}) rotate(-45)` : `translate(${at} ${base + 20})`}>
      {text.map((line, index) => <tspan key={index} x={0} y={14 * index}>{line}</tspan>)}</text>)}
  </svg>;
/** What is under way, or the state of what is not. Its bar stands just below the line in the middle of the axis, whose foot is at `base`. */
const Running = ({id, base, quiet, progress: {step, done, of}}: {id: string; base: number; quiet: boolean; progress: Progress}) => <span className={styles.running} data-quiet={quiet || undefined} data-alone={of === undefined || undefined} style={{top: `${44 - (170 - base) * .225}%`}}>
  <span id={id}>{step}{of !== undefined && <span>{done} / {of}</span>}</span>
  {of !== undefined && <i style={{backgroundSize: `${100 * done! / of}% 100%`}}/>}</span>;

/** What was read of an analysis when it was `used` last, and at which `stage` of the work of this page. */
interface Read {used: number; stage: string; facts: AnalysisFacts}
/** `closed`: the list is gone, and with it what it kept. */
export class Kept {
  readonly read = new Map<string, Read>();
  closed = false;
  open() {this.closed = false;}
  close() {this.closed = true; for (const {facts} of this.read.values()) release(facts); this.read.clear();}
}
const release = ({figure}: AnalysisFacts) => {if (figure) URL.revokeObjectURL(figure.url);};
/** Who only passes by on the way down the list is not asked for. */
const STAYS_MS = 150;

/** Reads what it shows when it comes near the window: a laboratory can have hundreds. What did not come is asked for again, after
 * 4 seconds, then ever more slowly, and at once when the connection is back. */
export default function AnalysisCard({analysis: {id, title, used, when}, kept, working}: {analysis: Analysis & {when: string}; kept: Kept; working?: Progress | null}) {
  const card = useRef<HTMLAnchorElement>(null);
  const [facts, setFacts] = useState<AnalysisFacts | null>(() => kept.read.get(id)?.facts ?? null), [attempt, setAttempt] = useState(0);
  // Read anew when its images have arrived, when their reading begins and ends, and when its detection is in the queue.
  const stage = working === undefined ? "" : working?.step ?? "read";
  useEffect(() => {
    const {read} = kept;
    let current = true, near = false, timer: ReturnType<typeof setTimeout> | undefined;
    const ended = new AbortController(), next = () => {if (current) setAttempt(value => value + 1);};
    const again = () => {
      timer = setTimeout(next, Math.min(60_000, 4000 * 2 ** attempt));
      window.addEventListener("online", next, {signal: ended.signal});
    };
    const show = (value: AnalysisFacts) => {
      if (kept.closed) return release(value);
      const before = read.get(id)?.facts;
      read.set(id, {used, stage, facts: value});
      if (current) setFacts(value);
      if (before && before.figure?.url !== value.figure?.url) release(before);
    };
    // What is running goes on while the list is looked at. Once it is done, there may be a figure.
    const follow = () => {timer = setTimeout(() => {
      if (document.hidden || !near) follow();
      else readProgress(id).then(running => {
        if (!current) return;
        if (!running) return next();
        const {facts} = read.get(id)!;
        show({...facts, running});
        follow();
      }, () => {if (current) follow();});
    }, PROGRESS_MS);};
    const last = read.get(id), stands = !attempt && last?.used === used && last.stage === stage && !last.facts.unread;
    if (stands && last.facts.running) follow();
    // The first cards that somebody sees do not pass by.
    let asked = stands, stays = attempt || last ? STAYS_MS : 0;
    const observer = new IntersectionObserver(entries => {
      near = entries.at(-1)!.isIntersecting;
      if (asked) return;
      clearTimeout(timer);
      if (near) timer = setTimeout(() => {
        asked = true;
        readFacts(id, read.get(id)?.facts.figure, show).then(value => {
          show(value);
          if (!current) return;
          if (value.unread) again();
          else if (value.running) follow();
          // An analysis that is gone leaves the list when that is read again.
        }, failure => {if (current && !gone(failure)) again();});
      }, stays);
      stays = STAYS_MS;
    }, {rootMargin: "400px"});
    observer.observe(card.current!);
    return () => {current = false; observer.disconnect(); ended.abort(); clearTimeout(timer);};
  }, [id, used, stage, attempt, kept]);
  const figure = facts?.figure;
  const fresh = !!figure && isNew(id, figure), running = working ?? facts?.running, said = !figure && (running ?? (facts && !facts.unread && {step: facts.state})), axis = axisNames(facts?.groups ?? []);
  return <a ref={card} className={styles.card} href={`/workspace/?id=${encodeURIComponent(id)}`} aria-labelledby={`name-${id}`} aria-describedby={[fresh && `new-${id}`, said && `run-${id}`, `facts-${id}`].filter(Boolean).join(" ")}>
    <span className={styles.plate}>{figure ? <img src={figure.url} alt=""/> : facts && !facts.unread && <EmptyAxis axis={axis}/>}{said && <Running id={`run-${id}`} base={axis.base} quiet={!running} progress={said}/>}</span>
    <strong>{fresh && <i id={`new-${id}`} role="img" aria-label="新しい図"/>}<span id={`name-${id}`} className={styles.name} title={title}>{title}</span></strong>
    <small id={`facts-${id}`}><span>{figure && running ? running.of === undefined ? running.step : `${running.step} ${running.done} / ${running.of}` : facts && (figure && facts.state || factsText(facts))}</span> <span>{when}</span></small>
  </a>;
}
