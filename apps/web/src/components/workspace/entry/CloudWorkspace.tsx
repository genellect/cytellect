"use client";
/**
 * What the Web service opens for someone who is signed in. `/`: the laboratory's analyses, or the first start while there is
 * none. `/workspace/`: a new analysis, which begins with its images. `/workspace/?id=…`: that analysis.
 */
import {useEffect, useLayoutEffect, useState, type ComponentType} from "react";
import {listAnalyses, newTitle, type Analysis} from "@/lib/analyses";
import {errorMessage} from "@/lib/api";
import {forgetNewIntake} from "@/lib/workspace/intake-list";
import type {FirstImages} from "../review/ConnectedWorkspace";
import AnalysisList from "./AnalysisList";
import type {Dropped} from "./dropped";
import {Waiting} from "./Parts";
import StartScreen from "./StartScreen";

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
    return asked.has("id") || asked.has("step") ? "analysis" : window.location.pathname === "/" ? "home" : "new";
  });
  const [analyses, setAnalyses] = useState<Analysis[] | null>(null), [error, setError] = useState(""), [attempt, setAttempt] = useState(0);
  const retry = () => {setError(""); setAttempt(value => value + 1);};
  const {files, problem} = dropped;
  // Images begin a new analysis wherever they arrive, also on the list and before it has come; an analysis that is open takes them.
  const [title, setTitle] = useState("");
  if (files.length && !title && open !== "analysis") setTitle(newTitle(files));
  useEffect(() => {
    if (open !== "home") return;
    let current = true;
    listAnalyses().then(value => {if (current) setAnalyses(value);}, failure => {if (current) setError(errorMessage(failure));});
    return () => {current = false;};
  }, [open, attempt]);
  const starting = open === "new" || analyses?.length === 0, inAnalysis = open === "analysis" || !!title;
  const {Screen, failed} = useAnalysisScreen(inAnalysis ? `now ${attempt}` : starting ? "soon" : "");
  // A new analysis begins without the names chosen for an earlier one that was never added, and has the address of a new
  // analysis, which the workspace completes with its number. Both come before the workspace looks at them.
  useLayoutEffect(() => {
    if (!title) return;
    forgetNewIntake();
    window.history.replaceState(window.history.state, "", "/workspace/");
  }, [title]);
  if (inAnalysis) return Screen ? <Screen first={files.length || problem ? {files, title: title || undefined, problem} : undefined}/>
    : <Waiting error={failed ? errorMessage(null) : ""} held={files.length} problem={problem} onRetry={retry}/>;
  if (starting) return <StartScreen dropped={dropped} onFiles={onFiles}/>;
  if (analyses) return <AnalysisList analyses={analyses} problem={problem}/>;
  return <Waiting error={error} problem={problem} onRetry={retry}/>;
}
