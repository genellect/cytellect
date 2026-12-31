"use client";
/**
 * The analyses that the PC edition holds in one page: the one on the screen, and those that were left while something of them is still under
 * way, such as files being sent, a measurement or an outline being drawn. Each has a screen, a runtime and imports of its own, as in the Web
 * service (entry/CloudWorkspace.tsx): nothing of one can come into another, and 「戻る」 shows the same one again. One that has nothing more
 * to do is closed, and read anew when somebody goes back to it.
 */
import {useSearchParams} from "next/navigation";
import {Suspense, useCallback, useEffect, useEffectEvent, useRef, useState} from "react";
import ConnectedWorkspace from "./review/ConnectedWorkspace";

/** `begun`: it began here, empty. `pressed`: just now, by the button. */
interface Open {key: string; id?: string; begun: boolean; pressed?: boolean; works: boolean}
/** Of the browser's history: the analysis that an entry belongs to, also before it has a number, and whether it began empty. */
const ENTRY = "cytellectOpen", BEGUN = "cytellectBegun";
const entry = () => window.history.state as Record<string, unknown> | null;
const entryKey = () => entry()?.[ENTRY] as string | undefined;
const addressed = () => new URLSearchParams(window.location.search).get("id") || undefined;
/** What the entry of the browser's history says that is on the screen. Without a number, it is the newest one that is saved. */
const asked = (id = addressed()): Open => ({key: entryKey() ?? crypto.randomUUID(), id, begun: !id && entry()?.[BEGUN] === true, works: false});
const write = (state: Record<string, unknown>, change: (url: URL) => void, as: "pushState" | "replaceState" = "replaceState") => {
  const url = new URL(window.location.href);
  change(url);
  window.history[as]({...entry(), ...state}, "", url);
};
type Says = {onId: (key: string, id: string) => void; onWork: (key: string, works: boolean) => void; onNew: () => void};
function OpenAnalysis({item: {key, id, begun, pressed}, shown, onId, onWork, onNew}: Says & {item: Open; shown: boolean}) {
  const named = useCallback((id: string) => onId(key, id), [onId, key]), working = useCallback((works: boolean) => onWork(key, works), [onWork, key]);
  return <div hidden={!shown} style={{display: shown ? "contents" : "none"}}><ConnectedWorkspace place={{id, shown, begun, pressed, onId: named, onWork: working, onNew}}/></div>;
}
function Opened() {
  // (Read by the browser alone: a page that is made beforehand knows no address.)
  useSearchParams();
  const [opened, setOpened] = useState<Open[]>(() => [asked()]), [shown, setShown] = useState(opened[0].key);
  if (opened.some(({key, works}) => key !== shown && !works)) setOpened(opened.filter(({key, works}) => key === shown || works));
  /** The numbers of all that were here, also after they were closed. */
  const numbers = useRef(new Map<string, string>());
  useEffect(() => {if (!entryKey()) write({[ENTRY]: opened[0].key}, () => {});}, []); // eslint-disable-line react-hooks/exhaustive-deps -- the first one
  const onId = useCallback((key: string, id: string) => {
    numbers.current.set(key, id);
    setOpened(items => items.map(item => item.key === key ? {...item, id} : item));
    // (The address of another one is not touched.)
    if (entryKey() === key) write({}, url => url.searchParams.set("id", id));
  }, []);
  const onWork = useCallback((key: string, works: boolean) => setOpened(items => items.map(item => item.key === key ? {...item, works} : item)), []);
  function onNew() {
    const key = crypto.randomUUID(), left = opened.find(item => item.key === shown);
    setOpened([...opened, {key, begun: true, pressed: true, works: false}]);setShown(key);
    // An empty one that is left for another empty one has nothing to go back to.
    write({[ENTRY]: key, [BEGUN]: true}, url => {url.searchParams.delete("id");url.searchParams.delete("step");}, left?.begun && !left.id && !left.works ? "replaceState" : "pushState");
  }
  /** After 「戻る」 and 「進む」. */
  const follow = useEffectEvent(() => {
    const at = entryKey(), id = addressed() ?? (at && numbers.current.get(at)), item = opened.find(({key}) => key === at) ?? opened.find(value => id && value.id === id) ?? asked(id);
    if (id && !addressed()) write({}, url => url.searchParams.set("id", id));
    if (!opened.includes(item)) setOpened([...opened, item]);
    setShown(item.key);
  });
  useEffect(() => {const moved = () => follow();window.addEventListener("popstate", moved);return () => window.removeEventListener("popstate", moved);}, []);
  return opened.map(item => <OpenAnalysis key={item.key} item={item} shown={item.key === shown} onId={onId} onWork={onWork} onNew={onNew}/>);
}
export default function LocalWorkspaces() {
  return <Suspense fallback={<p>読み込み中…</p>}><Opened/></Suspense>;
}
