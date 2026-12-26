"use client";
/** The analyses of the laboratory, from the second time on: each is a card with its figure. */
import {useEffect, useRef, useState} from "react";
import {dayText, factsText, readFacts, type Analysis, type AnalysisFacts} from "@/lib/analyses";
import {AccountLink, Bar, Problem} from "./Parts";
import styles from "./entry.module.css";

/** Reads what it shows when it comes near the window: a laboratory can have hundreds. What did not come is asked for again, after
 * 4 seconds, then ever more slowly, and at once when the connection is back. */
function Card({analysis}: {analysis: Analysis}) {
  const card = useRef<HTMLAnchorElement>(null);
  const [facts, setFacts] = useState<AnalysisFacts | null>(null), [picture, setPicture] = useState(""), [attempt, setAttempt] = useState(0), [wide, setWide] = useState(false);
  useEffect(() => {
    let current = true, url = "", timer: ReturnType<typeof setTimeout> | undefined;
    const again = () => {
      const next = () => {if (current) setAttempt(value => value + 1);};
      timer = setTimeout(next, Math.min(60_000, 4000 * 2 ** attempt));
      window.addEventListener("online", next, {signal: gone.signal});
    }, gone = new AbortController();
    const near = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      near.disconnect();
      readFacts(analysis.id).then(value => {
        if (!current) return;
        setFacts(value);
        if (value.picture === "unread") again();
        else if (value.picture) {url = URL.createObjectURL(value.picture.blob); setPicture(url);}
      }, () => {if (current) again();});
    }, {rootMargin: "400px"});
    near.observe(card.current!);
    return () => {current = false; near.disconnect(); gone.abort(); clearTimeout(timer); if (url) URL.revokeObjectURL(url);};
  }, [analysis.id, attempt]);
  const shown = facts?.picture;
  return <li className={wide ? styles.wide : undefined}><a ref={card} className={styles.card} href={`/workspace/?id=${encodeURIComponent(analysis.id)}`}>
    <span className={styles.shown} data-kind={shown === null ? "none" : shown === "unread" ? undefined : shown?.kind}>
      {picture ? <img src={picture} alt="" onLoad={({currentTarget: {naturalWidth, naturalHeight}}) => setWide(typeof shown === "object" && shown?.kind === "figure" && naturalWidth > 2 * naturalHeight)}/>
        : shown === null ? "図：なし" : null}</span>
    <strong className={styles.name}>{analysis.title}</strong>
    <span>{facts && `${factsText(facts)}、`}{dayText(analysis.created)}</span>
  </a></li>;
}

export default function AnalysisList({analyses, problem}: {analyses: Analysis[]; problem: string}) {
  return <div className={styles.page}>
    <Bar><AccountLink from="/"/></Bar>
    <main className={styles.home}>
      <div className={styles.head}><h1>解析</h1><a className={styles.main} href="/workspace/">新しい解析</a></div>
      <Problem text={problem}/>
      <ul className={styles.list}>{analyses.map(analysis => <Card key={analysis.id} analysis={analysis}/>)}</ul>
    </main>
  </div>;
}
