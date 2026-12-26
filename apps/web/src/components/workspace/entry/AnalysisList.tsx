"use client";
/** The analyses of the laboratory, from the second time on: each is a card with its figure. */
import {useEffect, useRef, useState} from "react";
import {dayText, factsText, readFacts, type Analysis, type AnalysisFacts} from "@/lib/analyses";
import {AccountLink, Bar} from "./Parts";
import styles from "./entry.module.css";

/** Reads what it shows when it comes near the window: a laboratory can have hundreds. */
function Card({analysis}: {analysis: Analysis}) {
  const card = useRef<HTMLAnchorElement>(null);
  const [facts, setFacts] = useState<AnalysisFacts | null>(null), [failed, setFailed] = useState(false), [picture, setPicture] = useState("");
  useEffect(() => {
    let current = true, url = "";
    const near = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      near.disconnect();
      readFacts(analysis.id).then(value => {
        if (!current) return;
        setFacts(value);
        if (value.picture) {url = URL.createObjectURL(value.picture.blob); setPicture(url);}
      }, () => {if (current) setFailed(true);});
    }, {rootMargin: "400px"});
    near.observe(card.current!);
    return () => {current = false; near.disconnect(); if (url) URL.revokeObjectURL(url);};
  }, [analysis.id]);
  return <a ref={card} className={styles.card} href={`/workspace/?id=${encodeURIComponent(analysis.id)}`}>
    <span className={styles.shown} data-kind={facts ? facts.picture?.kind ?? "none" : failed ? "none" : undefined}>
      {picture ? <img src={picture} alt=""/> : facts || failed ? "図：なし" : null}</span>
    <strong className={styles.name}>{analysis.title}</strong>
    <span>{facts && `${factsText(facts)}、`}{dayText(analysis.created)}</span>
  </a>;
}

export default function AnalysisList({analyses}: {analyses: Analysis[]}) {
  return <div className={styles.page}>
    <Bar><AccountLink from="/"/></Bar>
    <main className={styles.home}>
      <div className={styles.head}><h1>解析</h1><a className={styles.main} href="/workspace/">新しい解析</a></div>
      <ul className={styles.list}>{analyses.map(analysis => <li key={analysis.id}><Card analysis={analysis}/></li>)}</ul>
    </main>
  </div>;
}
