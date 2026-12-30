"use client";
/** An analysis in the list: its image and its figure, or its images while there is no figure. */
import {useEffect, useRef, useState} from "react";
import {dayText, factsText, readFacts, readProgress, type Analysis, type AnalysisFacts} from "@/lib/analyses";
import styles from "./entry.module.css";

/** How often the progress of what is running is read. */
const PROGRESS_MS = 15_000;

type Shown = Pick<AnalysisFacts, "figure" | "pictures">;
const NOTHING: Shown = {figure: "", pictures: []};
const release = ({figure, pictures}: Shown) => {for (const url of [figure, ...pictures.flat().map(layer => layer.url)]) if (url) URL.revokeObjectURL(url);};

/** Reads what it shows when it comes near the window: a laboratory can have hundreds. What did not come is asked for again, after
 * 4 seconds, then ever more slowly, and at once when the connection is back. */
export default function AnalysisSheet({analysis}: {analysis: Analysis}) {
  const sheet = useRef<HTMLAnchorElement>(null);
  const [facts, setFacts] = useState<AnalysisFacts | null>(null), [attempt, setAttempt] = useState(0), [wide, setWide] = useState(false);
  useEffect(() => {
    let current = true, timer: ReturnType<typeof setTimeout> | undefined;
    const gone = new AbortController(), next = () => {if (current) setAttempt(value => value + 1);};
    const again = () => {
      timer = setTimeout(next, Math.min(60_000, 4000 * 2 ** attempt));
      window.addEventListener("online", next, {signal: gone.signal});
    };
    // What is running goes on while the list is looked at. Once it is done, there may be a figure.
    const follow = () => {timer = setTimeout(() => {
      if (document.hidden) follow();
      else readProgress(analysis.id).then(running => {
        if (!current) return;
        if (!running) return next();
        setFacts(value => value && {...value, running});
        follow();
      }, () => {if (current) follow();});
    }, PROGRESS_MS);};
    const near = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      near.disconnect();
      readFacts(analysis.id).then(value => {
        if (!current) return release(value);
        setFacts(value);
        if (value.unread) again();
        else if (value.running) follow();
      }, () => {if (current) again();});
    }, {rootMargin: "400px"});
    near.observe(sheet.current!);
    return () => {current = false; near.disconnect(); gone.abort(); clearTimeout(timer);};
  }, [analysis.id, attempt]);
  const {figure, pictures} = facts ?? NOTHING;
  useEffect(() => () => release({figure, pictures}), [figure, pictures]);
  return <a ref={sheet} className={`${styles.sheet} ${styles.analysis}`} href={`/workspace/?id=${encodeURIComponent(analysis.id)}`}>
    <span className={styles.media} data-wide={wide || undefined} data-empty={!figure && !pictures.length || undefined}>
      {pictures.map((layers, index) => <span key={index} className={styles.picture}>{layers.map(({url, color}) => <i key={url} style={{background: color, maskImage: `url(${url})`}}/>)}</span>)}
      {figure && <img src={figure} alt="" onLoad={({currentTarget: {naturalWidth, naturalHeight}}) => setWide(naturalWidth > 2 * naturalHeight)}/>}
    </span>
    <span className={styles.caption}>
      <strong className={styles.name}>{analysis.title}</strong><span>{dayText(analysis.created)}</span>
      <span>{facts && factsText(facts)}</span>{facts?.running && <b>{facts.running}</b>}
    </span>
  </a>;
}
