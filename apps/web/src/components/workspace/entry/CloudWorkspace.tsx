"use client";
/**
 * What the Web service opens for someone who is signed in. `/`: the laboratory's analyses, or the first start while there is
 * none. `/workspace/`: a new analysis, which begins with its images. `/workspace/?id=…`: that analysis.
 */
import {lazy, Suspense, useEffect, useState} from "react";
import {listAnalyses, newTitle, type Analysis} from "@/lib/analyses";
import {errorMessage} from "@/lib/api";
import {forgetNewIntake} from "@/lib/workspace/intake-list";
import AnalysisList from "./AnalysisList";
import {Bar} from "./Parts";
import StartScreen from "./StartScreen";
import styles from "./entry.module.css";

/** The analysis screen is large: the entry screens show first, and it is fetched while they are looked at. */
const load = () => import("../review/ConnectedWorkspace");
const ConnectedWorkspace = lazy(load);

function Waiting({error, onRetry}: {error?: string; onRetry?: () => void}) {
  return <div className={styles.page}><Bar/><main className={styles.home}>
    {error ? <><p role="alert" className={styles.problem}>{error}</p><p><button className={styles.second} onClick={onRetry}>再接続</button></p></> : <p role="status">読み込み中…</p>}</main></div>;
}

export default function CloudWorkspace() {
  const [open] = useState(() => {
    const asked = new URLSearchParams(window.location.search);
    return asked.has("id") || asked.has("step") ? "analysis" : window.location.pathname === "/" ? "home" : "new";
  });
  const [analyses, setAnalyses] = useState<Analysis[] | null>(null), [error, setError] = useState(""), [attempt, setAttempt] = useState(0);
  const [first, setFirst] = useState<{files: File[]; title: string} | null>(null);
  useEffect(() => {
    if (open !== "home") return;
    let current = true;
    listAnalyses().then(value => {if (current) setAnalyses(value);}, failure => {if (current) setError(errorMessage(failure));});
    return () => {current = false;};
  }, [open, attempt]);
  const starting = open === "new" || analyses?.length === 0;
  // A new analysis begins without the names chosen for an earlier one that was never added.
  useEffect(() => {if (starting) {forgetNewIntake(); void load().catch(() => undefined);}}, [starting]);
  function begin(files: File[]) {
    // The address of a new analysis, which the workspace completes with its number.
    window.history.replaceState(window.history.state, "", "/workspace/");
    setFirst({files, title: newTitle(files)});
  }
  if (open === "analysis" || first) return <Suspense fallback={<Waiting/>}><ConnectedWorkspace first={first ?? undefined}/></Suspense>;
  if (starting) return <StartScreen onFiles={begin}/>;
  if (analyses) return <AnalysisList analyses={analyses}/>;
  return <Waiting error={error} onRetry={() => {setError(""); setAttempt(value => value + 1);}}/>;
}
