"use client";
/** An analysis in the list: its figure, or the empty axis on which it will stand, its name, and what it holds. */
import {useEffect, useRef, useState} from "react";
import {axisNames, factsText, isNew, readFacts, readProgress, type Analysis, type AnalysisFacts, type Progress} from "@/lib/analyses";
import styles from "./entry.module.css";

/** How often the progress of what is running is read. */
const PROGRESS_MS = 15_000;

const EmptyAxis = ({axis: {slanted, base, names}}: {axis: ReturnType<typeof axisNames>}) =>
  <svg viewBox="0 0 340 200" aria-hidden="true" data-slanted={slanted || undefined}>
    {[0, 1, 2, 3, 4].map(line => <path key={line} d={`M36 ${10 + line * (base - 10) / 4}H336`}/>)}
    {names.map(({text, at}) => <text key={at} transform={slanted ? `translate(${at + 4} ${base + 14}) rotate(-45)` : `translate(${at} ${base + 20})`}>
      {text.map((line, index) => <tspan key={index} x={0} y={14 * index}>{line}</tspan>)}</text>)}
  </svg>;
/** Its bar stands just below the line in the middle of the axis, whose foot is at `base`. */
const Running = ({id, base, progress: {step, done, of}}: {id: string; base: number; progress: Progress}) => <span className={styles.running} style={{top: `${44 - (170 - base) * .225}%`}}>
  <span id={id}>{step}{of !== undefined && <span>{done} / {of}</span>}</span>
  {of !== undefined && <i style={{backgroundSize: `${100 * done! / of}% 100%`}}/>}</span>;

/** Reads what it shows when it comes near the window: a laboratory can have hundreds. What did not come is asked for again, after
 * 4 seconds, then ever more slowly, and at once when the connection is back. */
export default function AnalysisCard({analysis: {id, title, used, when}}: {analysis: Analysis & {when: string}}) {
  const card = useRef<HTMLAnchorElement>(null);
  const [facts, setFacts] = useState<AnalysisFacts | null>(null), [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true, timer: ReturnType<typeof setTimeout> | undefined;
    const ended = new AbortController(), next = () => {if (current) setAttempt(value => value + 1);};
    const again = () => {
      timer = setTimeout(next, Math.min(60_000, 4000 * 2 ** attempt));
      window.addEventListener("online", next, {signal: ended.signal});
    };
    // What is running goes on while the list is looked at. Once it is done, there may be a figure.
    const follow = () => {timer = setTimeout(() => {
      if (document.hidden) follow();
      else readProgress(id).then(running => {
        if (!current) return;
        if (!running) return next();
        setFacts(value => value && {...value, running});
        follow();
      }, () => {if (current) follow();});
    }, PROGRESS_MS);};
    const near = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      near.disconnect();
      readFacts(id).then(value => {
        if (!current) {if (value.figure) URL.revokeObjectURL(value.figure.url); return;}
        setFacts(value);
        if (value.unread) again();
        else if (value.running) follow();
      }, () => {if (current) again();});
    }, {rootMargin: "400px"});
    near.observe(card.current!);
    return () => {current = false; near.disconnect(); ended.abort(); clearTimeout(timer);};
  }, [id, used, attempt]);
  const figure = facts?.figure;
  useEffect(() => () => {if (figure) URL.revokeObjectURL(figure.url);}, [figure]);
  const fresh = !!figure && isNew(id, figure.drawn), running = !figure && facts?.running, axis = axisNames(facts?.groups ?? []);
  return <a ref={card} className={styles.card} href={`/workspace/?id=${encodeURIComponent(id)}`} aria-labelledby={`name-${id}`} aria-describedby={[fresh && `new-${id}`, running && `run-${id}`, `facts-${id}`].filter(Boolean).join(" ")}>
    <span className={styles.plate}>{figure ? <img src={figure.url} alt=""/> : facts && !facts.unread && <EmptyAxis axis={axis}/>}{running && <Running id={`run-${id}`} base={axis.base} progress={running}/>}</span>
    <strong>{fresh && <i id={`new-${id}`} role="img" aria-label="新しい図"/>}<span id={`name-${id}`} className={styles.name} title={title}>{title}</span></strong>
    <small id={`facts-${id}`}><span>{facts && factsText(facts)}</span> <span>{when}</span></small>
  </a>;
}
