"use client";
/**
 * What the Web service opens for someone who is signed in. `/` and `/workspace/`: a new analysis and those of the laboratory.
 * `/workspace/?id=…`: that analysis.
 */
import {useEffect, useLayoutEffect, useState, type ComponentType} from "react";
import {listAnalyses, newTitle, type Analysis} from "@/lib/analyses";
import {errorMessage} from "@/lib/api";
import type {FirstImages} from "../review/ConnectedWorkspace";
import type {Dropped} from "./dropped";
import HomeScreen from "./HomeScreen";
import {Waiting} from "./Parts";

/** The analysis screen is large: the entry screens show first, and it is fetched while they are looked at. When it does not come,
 * the images that were chosen stay here, and it is asked for again. `wanted`: "" while nothing needs it, else a new value for each time. */
function useAnalysisScreen(wanted: string) {
  const [Screen, setScreen] = useState<ComponentType<{first?: FirstImages}> | null>(null), [failed, setFailed] = useState("");
  useEffect(() => {
    if (!wanted || Screen) return;
    let current = true;
    import("../review/ConnectedWorkspace").then(module => {if (current) setScreen(() => module.default);}, () => {if (current) setFailed(wanted);});
    return () => {current = false;};
  }, [wanted, Screen]);
  return {Screen, failed: failed === wanted};
}

export default function CloudWorkspace({dropped, onFiles}: {dropped: Dropped; onFiles: (files: File[]) => void}) {
  const [open] = useState(() => {
    const asked = new URLSearchParams(window.location.search);
    return asked.has("id") || asked.has("step");
  });
  const [analyses, setAnalyses] = useState<Analysis[] | null>(null), [error, setError] = useState(""), [attempt, setAttempt] = useState(0);
  const retry = () => {setError(""); setAttempt(value => value + 1);};
  const {files, unopened, problem} = dropped;
  // Images begin a new analysis wherever they arrive, also on the list and before it has come; an analysis that is open takes them.
  const [title, setTitle] = useState("");
  if (files.length && !title && !open) setTitle(newTitle(files));
  useEffect(() => {
    if (open) return;
    let current = true;
    listAnalyses().then(value => {if (current) setAnalyses(value);}, failure => {if (current) setError(errorMessage(failure));});
    return () => {current = false;};
  }, [open, attempt]);
  const inAnalysis = open || !!title;
  const {Screen, failed} = useAnalysisScreen(inAnalysis ? `now ${attempt}` : analyses ? "soon" : "");
  // A new analysis has the address of one before the workspace looks at it, which completes it with the number.
  useLayoutEffect(() => {
    if (!title) return;
    window.history.replaceState(window.history.state, "", "/workspace/");
  }, [title]);
  if (inAnalysis) return Screen ? <Screen first={files.length || problem ? {files, unopened, title: title || undefined, problem} : undefined}/>
    : <Waiting error={failed ? errorMessage(null) : ""} held={files.length} problem={problem} onRetry={retry}/>;
  if (analyses) return <HomeScreen analyses={analyses} dropped={dropped} onFiles={onFiles}/>;
  return <Waiting error={error} problem={problem} onRetry={retry}/>;
}
