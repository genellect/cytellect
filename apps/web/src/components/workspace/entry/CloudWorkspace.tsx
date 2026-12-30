"use client";
/**
 * What the Web service opens for someone who is signed in. `/` and `/workspace/`: the analyses of the laboratory, and a new one.
 * `/workspace/?id=…`: that analysis.
 */
import {useCallback, useEffect, useLayoutEffect, useRef, useState, type ComponentType, type MouseEvent} from "react";
import {listAnalyses, newTitle, type Analysis, type Progress} from "@/lib/analyses";
import {errorMessage} from "@/lib/api";
import {lookAt} from "@/lib/seen-figures";
import type {FirstImages, Place} from "../review/ConnectedWorkspace";
import type {Dropped} from "./dropped";
import HomeScreen, {PLACE} from "./HomeScreen";
import {Waiting} from "./Parts";
import styles from "./entry.module.css";

type ScreenProps = {first?: FirstImages; place: Place};
/** An analysis that is open in this page, with the images that were dropped or chosen here for it. `title`: it began with them. `sends`: the
 * service lacks some of them, and they are nowhere else: such an analysis stays open behind the list until it has sent them. */
interface Open {key: string; id?: string; title?: string; files: File[]; unopened: string[]; sends: boolean; images: Progress | null}
const opening = (key: string, id?: string): Open => ({key, id, files: [], unopened: [], sends: false, images: null});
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

type Says = {onId: (key: string, id: string) => void; onSending: (key: string, sends: boolean, images: Progress | null) => void; onNew: () => void};
function OpenAnalysis({Screen, item: {key, id}, shown, first, onId, onSending, onNew}: Says & {Screen: ComponentType<ScreenProps>; item: Open; shown: boolean; first?: FirstImages}) {
  const named = useCallback((id: string) => onId(key, id), [onId, key]);
  const sending = useCallback<Place["onSending"]>((sends, images) => onSending(key, sends, images), [onSending, key]);
  return <div className={styles.open} hidden={!shown}><Screen first={first} place={{id, shown, onId: named, onSending: sending, onNew}}/></div>;
}

export default function CloudWorkspace({dropped, onFiles}: {dropped: Dropped; onFiles: (files: File[]) => void}) {
  const [opened, setOpened] = useState<Open[]>(() => asked().any ? [opening("address", asked().id)] : []);
  // The one that is shown; null: the list.
  const [shown, setShown] = useState<string | null>(() => asked().any ? "address" : null);
  const [analyses, setAnalyses] = useState<Analysis[] | null>(null), [error, setError] = useState(""), [attempt, setAttempt] = useState(0);
  const retry = () => {setError(""); setAttempt(value => value + 1);};
  const {files, unopened} = dropped;
  // Images begin a new analysis where the list is, also before it has come; an analysis that is shown takes them.
  const [taken, setTaken] = useState({files: 0, unopened: 0});
  if (files.length !== taken.files || unopened.length !== taken.unopened) {
    setTaken({files: files.length, unopened: unopened.length});
    const come = {files: files.slice(taken.files), unopened: unopened.slice(taken.unopened)};
    if (shown !== null) setOpened(opened.map(item => item.key === shown ? {...item, files: [...item.files, ...come.files], unopened: [...item.unopened, ...come.unopened], sends: true} : item));
    else if (come.files.length) {
      const key = crypto.randomUUID();
      setOpened([...opened, {...opening(key), ...come, title: newTitle(come.files), sends: true}]);
      setShown(key);
    }
  } else if (opened.some(({key, sends}) => key !== shown && !sends)) setOpened(opened.filter(({key, sends}) => key === shown || sends));
  // What was said of a drop goes with the screen that said it.
  const [before, setBefore] = useState({shown, problem: ""});
  if (before.shown !== shown || before.problem && !dropped.problem) setBefore({shown, problem: before.shown === shown ? "" : dropped.problem});
  const problem = dropped.problem === before.problem ? "" : dropped.problem;
  const atList = shown === null;
  // An analysis that has just got its number belongs to the list.
  const numbers = opened.map(({id}) => id).join();
  useEffect(() => {
    if (!atList) return;
    let current = true;
    const read = () => listAnalyses().then(value => {if (current) setAnalyses(value);}, failure => {if (current) setError(errorMessage(failure));});
    // Somebody comes back to a list that has stood since the morning.
    const back = () => {if (!document.hidden) void read();};
    void read();
    document.addEventListener("visibilitychange", back);
    return () => {current = false; document.removeEventListener("visibilitychange", back);};
  }, [atList, attempt, numbers]);
  const {Screen, failed} = useAnalysisScreen(shown !== null ? `now ${attempt}` : analyses ? "soon" : "");
  const isNew = opened.some(item => item.key === shown && item.title);
  // A new analysis has an entry of its own, with the address of one before the workspace looks at it; its number completes it.
  useLayoutEffect(() => {
    if (isNew && entryKey() !== shown && !asked().any) window.history.pushState({...window.history.state, [ENTRY]: shown, [PLACE]: undefined}, "", "/workspace/");
  }, [isNew, shown]);
  /** The numbers of those that began here, also after they were closed. */
  const known = useRef(new Map<unknown, string>());
  const onId = useCallback((key: string, id: string) => {
    known.current.set(key, id);
    setOpened(items => items.map(item => item.key === key ? {...item, id} : item));
    if (entryKey() === key) window.history.replaceState(window.history.state, "", `/workspace/?id=${id}`);
    lookAt();
  }, []);
  const onSending = useCallback((key: string, sends: boolean, images: Progress | null) => setOpened(items => items.map(item => item.key === key ? {...item, sends, images} : item)), []);
  // The address says what is shown: after 「戻る」 and 「進む」, and after a step of this page itself.
  const follow = useCallback(() => {
    const key = entryKey(), id = asked().id ?? known.current.get(key), any = asked().any || !!id;
    // Its number came while another was shown.
    if (id && !asked().id) window.history.replaceState(window.history.state, "", `/workspace/?id=${id}`);
    const item = opened.find(value => value.key === key) ?? opened.find(value => any && value.id === id);
    if (item || !any) return setShown(item?.key ?? null);
    const added = crypto.randomUUID();
    setOpened(items => [...items, opening(added, id)]);
    setShown(added);
  }, [opened]);
  useEffect(() => {
    window.addEventListener("popstate", follow);
    return () => window.removeEventListener("popstate", follow);
  }, [follow]);
  // While images are on their way, a step to the list or to an analysis does not leave the page.
  const sends = opened.some(item => item.sends);
  const go = useCallback((address: string) => {
    if (!sends) return window.location.assign(address);
    window.history.pushState({...window.history.state, [ENTRY]: undefined, [PLACE]: undefined}, "", address);
    follow();
  }, [sends, follow]);
  function stay(event: MouseEvent) {
    const link = (event.target as Element).closest<HTMLAnchorElement>("a[href]");
    if (!sends || !link || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target) return;
    const {origin, pathname, search} = new URL(link.href);
    if (origin !== window.location.origin || !["/", "/workspace/"].includes(pathname)) return;
    event.preventDefault();
    go(pathname + search);
  }
  const onNew = useCallback(() => go("/workspace/?new"), [go]);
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
    {Screen && opened.map(item => <OpenAnalysis key={item.key} Screen={Screen} item={item} shown={item.key === shown} first={firstOf(item)} onId={onId} onSending={onSending} onNew={onNew}/>)}
    {atList ? analyses ? <HomeScreen analyses={analyses} sending={new Map(opened.flatMap(({id, images}) => id && images ? [[id, images]] : []))} dropped={{...dropped, problem}} onFiles={onFiles}/> : <Waiting error={error} problem={problem} onRetry={retry}/>
      : !Screen && <Waiting error={failed ? errorMessage(null) : ""} held={opened.find(item => item.key === shown)?.files.length} problem={problem} onRetry={retry}/>}
  </div>;
}
