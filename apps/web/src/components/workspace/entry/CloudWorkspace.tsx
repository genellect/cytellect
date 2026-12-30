"use client";
/**
 * What the Web service opens for someone who is signed in. `/` and `/workspace/`: the analyses of the laboratory, and a new one.
 * `/workspace/?id=…`: that analysis.
 */
import {useCallback, useEffect, useLayoutEffect, useState, type ComponentType, type MouseEvent} from "react";
import {listAnalyses, newTitle, type Analysis} from "@/lib/analyses";
import {errorMessage} from "@/lib/api";
import {lookAt} from "@/lib/seen-figures";
import type {FirstImages, Place} from "../review/ConnectedWorkspace";
import type {Dropped} from "./dropped";
import HomeScreen, {PLACE} from "./HomeScreen";
import {Waiting} from "./Parts";
import styles from "./entry.module.css";

type ScreenProps = {first?: FirstImages; place: Place};
/** An analysis that is open in this page, with the images that were dropped or chosen here for it. `title`: it began with them. */
interface Open {key: string; id?: string; title?: string; files: File[]; unopened: string[]}
/** The entry of the browser's history that belongs to an analysis without a number yet. */
const ENTRY = "cytellectOpen";
const entryKey = () => (window.history.state as Record<string, unknown> | null)?.[ENTRY];
const asked = () => {const given = new URLSearchParams(window.location.search); return {id: given.get("id") ?? undefined, any: given.has("id") || given.has("step")};};

/** The analysis screen is large: the entry screens show first, and it is fetched while they are looked at. When it does not come,
 * the images that were chosen stay here, and it is asked for again. `wanted`: "" while nothing needs it, else a new value for each time. */
function useAnalysisScreen(wanted: string) {
  const [Screen, setScreen] = useState<ComponentType<ScreenProps> | null>(null), [failed, setFailed] = useState("");
  useEffect(() => {
    if (!wanted || Screen) return;
    let current = true;
    import("../review/ConnectedWorkspace").then(module => {if (current) setScreen(() => module.default);}, () => {if (current) setFailed(wanted);});
    return () => {current = false;};
  }, [wanted, Screen]);
  return {Screen, failed: failed === wanted};
}

/** One of them. Those that are not shown go on: their images are still on the way. */
function OpenAnalysis({Screen, item: {key, id}, shown, first, onId}: {Screen: ComponentType<ScreenProps>; item: Open; shown: boolean; first?: FirstImages; onId: (key: string, id: string) => void}) {
  const named = useCallback((id: string) => onId(key, id), [onId, key]);
  return <div className={styles.open} hidden={!shown}><Screen first={first} place={{id, shown, onId: named}}/></div>;
}

export default function CloudWorkspace({dropped, onFiles}: {dropped: Dropped; onFiles: (files: File[]) => void}) {
  const [opened, setOpened] = useState<Open[]>(() => asked().any ? [{key: "address", id: asked().id, files: [], unopened: []}] : []);
  // The one that is shown; null: the list.
  const [shown, setShown] = useState<string | null>(() => asked().any ? "address" : null);
  const [analyses, setAnalyses] = useState<Analysis[] | null>(null), [error, setError] = useState(""), [attempt, setAttempt] = useState(0);
  const retry = () => {setError(""); setAttempt(value => value + 1);};
  const {files, unopened, problem} = dropped;
  // Images begin a new analysis where the list is, also before it has come; an analysis that is shown takes them.
  const [taken, setTaken] = useState({files: 0, unopened: 0});
  if (files.length !== taken.files || unopened.length !== taken.unopened) {
    setTaken({files: files.length, unopened: unopened.length});
    const come = files.slice(taken.files), closed = unopened.slice(taken.unopened);
    if (shown !== null) setOpened(opened.map(item => item.key === shown ? {...item, files: [...item.files, ...come], unopened: [...item.unopened, ...closed]} : item));
    else if (come.length) {
      const key = crypto.randomUUID();
      setOpened([...opened, {key, title: newTitle(come), files: come, unopened: closed}]);
      setShown(key);
    }
  }
  const atList = shown === null;
  useEffect(() => {
    if (!atList) return;
    let current = true;
    const read = () => listAnalyses().then(value => {if (current) setAnalyses(value);}, failure => {if (current) setError(errorMessage(failure));});
    // Somebody comes back to a list that has stood since the morning.
    const back = () => {if (!document.hidden) void read();};
    void read();
    document.addEventListener("visibilitychange", back);
    return () => {current = false; document.removeEventListener("visibilitychange", back);};
  }, [atList, attempt]);
  const {Screen, failed} = useAnalysisScreen(shown !== null ? `now ${attempt}` : analyses ? "soon" : "");
  const isNew = opened.some(item => item.key === shown && item.title);
  // A new analysis has an entry of its own, with the address of one before the workspace looks at it; its number completes it.
  useLayoutEffect(() => {
    if (isNew && entryKey() !== shown && !asked().any) window.history.pushState({...window.history.state, [ENTRY]: shown}, "", "/workspace/");
  }, [isNew, shown]);
  const onId = useCallback((key: string, id: string) => {
    setOpened(items => items.map(item => item.key === key ? {...item, id} : item));
    if (entryKey() === key) window.history.replaceState(window.history.state, "", `/workspace/?id=${id}`);
    lookAt();
  }, []);
  // The address says what is shown: after 「戻る」 and 「進む」, and after a step of this page itself.
  const follow = useCallback(() => {
    const {id, any} = asked(), key = entryKey();
    const item = opened.find(value => value.key === key) ?? opened.find(value => any && value.id === id);
    // Its number came while another was shown.
    if (item?.id && !id) window.history.replaceState(window.history.state, "", `/workspace/?id=${item.id}`);
    if (item || !any) return setShown(item?.key ?? null);
    const added = crypto.randomUUID();
    setOpened(items => [...items, {key: added, id, files: [], unopened: []}]);
    setShown(added);
  }, [opened]);
  useEffect(() => {
    window.addEventListener("popstate", follow);
    return () => window.removeEventListener("popstate", follow);
  }, [follow]);
  // Images live in this page alone until the service has them. With any, a way to the list or to an analysis does not leave the page.
  function stay(event: MouseEvent) {
    const link = (event.target as Element).closest<HTMLAnchorElement>("a[href]");
    if (!link || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target || !opened.some(item => item.files.length)) return;
    const {origin, pathname, search} = new URL(link.href);
    if (origin !== window.location.origin || !["/", "/workspace/"].includes(pathname)) return;
    event.preventDefault();
    window.history.pushState({...window.history.state, [ENTRY]: undefined, [PLACE]: undefined}, "", pathname + search);
    follow();
  }
  useEffect(() => {
    lookAt();
    const look = () => lookAt();
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, [shown]);
  const firstOf = ({key, files, unopened, title}: Open): FirstImages | undefined => {
    const own = key === shown ? problem : "";
    return files.length || own ? {files, unopened, title, problem: own} : undefined;
  };
  return <div className={styles.open} onClick={stay}>
    {Screen && opened.map(item => <OpenAnalysis key={item.key} Screen={Screen} item={item} shown={item.key === shown} first={firstOf(item)} onId={onId}/>)}
    {atList ? analyses ? <HomeScreen analyses={analyses} dropped={dropped} onFiles={onFiles}/> : <Waiting error={error} problem={problem} onRetry={retry}/>
      : !Screen && <Waiting error={failed ? errorMessage(null) : ""} held={opened.find(item => item.key === shown)?.files.length} problem={problem} onRetry={retry}/>}
  </div>;
}
