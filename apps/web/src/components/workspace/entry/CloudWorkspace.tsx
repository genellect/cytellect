"use client";
/**
 * What the Web service opens for someone who is signed in. `/` and `/workspace/`: the analyses of the laboratory, and a new one.
 * `/workspace/?id=…`: that analysis.
 */
import {useCallback, useContext, useEffect, useEffectEvent, useLayoutEffect, useRef, useState, type ComponentType, type MouseEvent} from "react";
import {listAnalyses, newTitle, readFirstCards, type Analysis, type Progress} from "@/lib/analyses";
import {errorMessage} from "@/lib/api";
import {lookAt} from "@/lib/seen-figures";
import {SignedIn} from "@/lib/web-account";
import type {FirstImages, Place} from "../review/ConnectedWorkspace";
import type {Dropped} from "./dropped";
import HomeScreen, {PLACE} from "./HomeScreen";
import {Waiting} from "./Parts";
import styles from "./entry.module.css";

type ScreenProps = {first?: FirstImages; place: Place};
/** An analysis that is open in this page, with the images that were dropped or chosen here for it. `title`: it began with them. `works`: it has
 * something to do that nothing else does, such as sending them and asking for the detection: until then it stays open behind the list. */
interface Open {key: string; id?: string; title?: string; files: File[]; unopened: string[]; works: boolean; images: Progress | null}
/** Whether the page was loaded by 「戻る」 or 「進む」, as it is where nothing works. */
const cameBack = () => typeof window !== "undefined" && (performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined)?.type === "back_forward";
const opening = (key: string, id?: string): Open => ({key, id, files: [], unopened: [], works: false, images: null});
/** The entry of the browser's history that belongs to an analysis without a number yet. */
const ENTRY = "cytellectOpen";
const entryKey = () => (window.history.state as Record<string, unknown> | null)?.[ENTRY];
/** At `/` it is always the list. */
const asked = () => {
  if (typeof window === "undefined" || window.location.pathname === "/") return {id: undefined, any: false};
  const given = new URLSearchParams(window.location.search);
  return {id: given.get("id") ?? undefined, any: given.has("id") || given.has("step")};
};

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
  return {Screen, failed: Screen ? "" : failed};
}

type Says = {onId: (key: string, id: string) => void; onWork: (key: string, works: boolean, images: Progress | null) => void; onNew: () => void};
function OpenAnalysis({Screen, item: {key, id}, shown, steps, first, onId, onWork, onNew}: Says & {Screen: ComponentType<ScreenProps>; item: Open; shown: boolean; steps: number; first?: FirstImages}) {
  const named = useCallback((id: string) => onId(key, id), [onId, key]);
  const working = useCallback<Place["onWork"]>((works, images) => onWork(key, works, images), [onWork, key]);
  return <div className={styles.open} hidden={!shown}><Screen first={first} place={{id, shown, steps, onId: named, onWork: working, onNew}}/></div>;
}

/** Asks for the list and for the script of the analysis screen while it is still asked who is signed in, and shows nothing of a
 * laboratory before that is known. `unknown`: why nobody could say it. */
export default function CloudWorkspace({dropped, onFiles, unknown, failures, onRetry}: {dropped: Dropped; onFiles: (files: File[]) => void; unknown: string; failures: number; onRetry: () => void}) {
  const known = !!useContext(SignedIn);
  const [opened, setOpened] = useState<Open[]>(() => asked().any ? [opening("address", asked().id)] : []);
  // The one that is shown; null: the list.
  const [shown, setShown] = useState<string | null>(() => asked().any ? "address" : null);
  /** Another number for each step from one to another, which the keyboard goes with. */
  const [steps, setSteps] = useState(() => cameBack() ? 1 : 0);
  const [analyses, setAnalyses] = useState<Analysis[] | null>(null), [unread, setUnread] = useState({why: "", times: 0}), [attempt, setAttempt] = useState(0);
  const error = unknown || (known ? unread.why : "");
  const retry = () => {if (unknown) onRetry(); setAttempt(value => value + 1);};
  const {files, unopened} = dropped;
  // Images begin a new analysis where the list is, also before it has come; an analysis that is shown takes them.
  const [taken, setTaken] = useState({files: 0, unopened: 0});
  if (files.length !== taken.files || unopened.length !== taken.unopened) {
    setTaken({files: files.length, unopened: unopened.length});
    const come = {files: files.slice(taken.files), unopened: unopened.slice(taken.unopened)};
    if (shown !== null) setOpened(opened.map(item => item.key === shown ? {...item, files: [...item.files, ...come.files], unopened: [...item.unopened, ...come.unopened], works: true} : item));
    else if (come.files.length) {
      const key = crypto.randomUUID();
      setOpened([...opened, {...opening(key), ...come, title: newTitle(come.files), works: true}]);
      setShown(key);
    }
  } else if (opened.some(({key, works}) => key !== shown && !works)) setOpened(opened.filter(({key, works}) => key === shown || works));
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
    const read = () => listAnalyses().then(value => {if (current) {setAnalyses(value); setUnread({why: "", times: 0});}}, failure => {if (current) setUnread(({times}) => ({why: errorMessage(failure), times: times + 1}));});
    // Somebody comes back to a list that has stood since the morning.
    const back = () => {if (!document.hidden) void read();};
    void read(); readFirstCards();
    document.addEventListener("visibilitychange", back);
    return () => {current = false; document.removeEventListener("visibilitychange", back);};
  }, [atList, attempt, numbers]);
  const {Screen, failed} = useAnalysisScreen(shown !== null ? `now ${attempt}` : known && analyses ? "soon" : "");
  const isNew = opened.some(item => item.key === shown && item.title);
  // A new analysis has an entry of its own, with the address of one before the workspace looks at it; its number completes it.
  useLayoutEffect(() => {
    if (isNew && entryKey() !== shown && !asked().any) window.history.pushState({...window.history.state, [ENTRY]: shown, [PLACE]: undefined}, "", "/workspace/");
  }, [isNew, shown]);
  /** The numbers of those that began here, also after they were closed. */
  const numbered = useRef(new Map<unknown, string>());
  const onId = useCallback((key: string, id: string) => {
    numbered.current.set(key, id);
    setOpened(items => items.map(item => item.key === key ? {...item, id} : item));
    if (entryKey() === key) window.history.replaceState(window.history.state, "", `/workspace/?id=${id}`);
    lookAt();
  }, []);
  const onWork = useCallback((key: string, works: boolean, images: Progress | null) => setOpened(items => items.map(item => item.key === key ? {...item, works, images} : item)), []);
  // The address says what is shown: after 「戻る」 and 「進む」, and after a step of this page itself.
  const follow = useCallback(() => {
    const key = entryKey(), id = asked().id ?? numbered.current.get(key), any = asked().any || !!id;
    // Its number came while another was shown.
    if (id && !asked().id) window.history.replaceState(window.history.state, "", `/workspace/?id=${id}`);
    setSteps(Date.now());
    const item = opened.find(value => value.key === key) ?? opened.find(value => any && value.id === id);
    if (item || !any) return setShown(item?.key ?? null);
    const added = crypto.randomUUID();
    setOpened(items => [...items, opening(added, id)]);
    setShown(added);
  }, [opened]);
  // It is listened for all the time. Exchanged after each change of the analyses, the listener was taken away while the browser told of
  // 「戻る」, which was then lost: the address changed, and the list stayed.
  const moved = useEffectEvent(follow);
  useEffect(() => {
    const listen = () => moved();
    window.addEventListener("popstate", listen);
    return () => window.removeEventListener("popstate", listen);
  }, []);
  // While one of them works, a step to the list or to an analysis does not leave the page.
  const works = opened.some(item => item.works);
  const go = useCallback((address: string) => {
    if (!works) return window.location.assign(address);
    window.history.pushState({...window.history.state, [ENTRY]: undefined, [PLACE]: undefined}, "", address);
    follow();
  }, [works, follow]);
  function stay(event: MouseEvent) {
    const link = (event.target as Element).closest<HTMLAnchorElement>("a[href]");
    if (!works || !link || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target) return;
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
    {Screen && known && opened.map(item => <OpenAnalysis key={item.key} Screen={Screen} item={item} shown={item.key === shown} steps={item.key === shown ? steps : 0} first={firstOf(item)} onId={onId} onWork={onWork} onNew={onNew}/>)}
    {atList ? <HomeScreen steps={steps} analyses={known ? analyses : null} error={error} failures={`${failures} ${unread.times}`} onRetry={retry} working={new Map(opened.flatMap(({id, images}) => id ? [[id, images]] : []))} dropped={{...dropped, problem}} onFiles={onFiles}/>
      : !(Screen && known) && <Waiting error={unknown || (failed ? errorMessage(null) : "")} failures={`${failures} ${failed}`} held={opened.find(item => item.key === shown)?.files.length} problem={problem} onRetry={retry}/>}
  </div>;
}
