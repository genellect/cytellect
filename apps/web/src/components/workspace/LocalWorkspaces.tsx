"use client";
/**
 * The analyses that the PC edition holds in one page: the one on the screen, and those that were left while something of them is still under
 * way, such as files being sent, a measurement or an outline being drawn. Each has a screen, a runtime and imports of its own, as in the Web
 * service (entry/CloudWorkspace.tsx): nothing of one can come into another, and 「戻る」 shows the same one again. The one that was left last
 * stays as it was too, with its image, its zoom and its settings; another one that has nothing more to do is closed, and read anew when
 * somebody goes back to it.
 */
import {useSearchParams} from "next/navigation";
import {Suspense, useCallback, useEffect, useEffectEvent, useRef, useState, type MouseEvent} from "react";
import {newestWorkspaceId} from "@/lib/workspace/review-preview";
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
/** The one on the screen, the one before it, and how often 「戻る」, 「進む」 or the name of the product led to one; 0 after the button. */
interface Shown {key: string; last: string; steps: number}
type Says = {onId: (key: string, id: string) => void; onWork: (key: string, works: boolean) => void; onNew: () => void};
function OpenAnalysis({item: {key, id, begun, pressed}, shown, steps, onId, onWork, onNew}: Says & {item: Open; shown: boolean; steps: number}) {
  const named = useCallback((id: string) => onId(key, id), [onId, key]), working = useCallback((works: boolean) => onWork(key, works), [onWork, key]);
  return <div hidden={!shown} style={{display: shown ? "contents" : "none"}}><ConnectedWorkspace place={{id, shown, begun, pressed, steps, onId: named, onWork: working, onNew}}/></div>;
}
function Opened() {
  // (Read by the browser alone: a page that is made beforehand knows no address.)
  useSearchParams();
  const [opened, setOpened] = useState<Open[]>(() => [asked()]), [{key: shown, last, steps}, setShown] = useState<Shown>({key: opened[0].key, last: "", steps: 0});
  const stays = ({key, works}: Open) => works || key === shown || key === last;
  if (!opened.every(stays)) setOpened(opened.filter(stays));
  const show = (key: string, steps: number) => setShown(now => ({key, last: now.key === key ? now.last : now.key, steps}));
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
    setOpened([...opened, {key, begun: true, pressed: true, works: false}]);show(key, 0);
    // An empty one that is left for another empty one has nothing to go back to.
    write({[ENTRY]: key, [BEGUN]: true}, url => {url.searchParams.delete("id");url.searchParams.delete("step");}, left?.begun && !left.id && !left.works ? "replaceState" : "pushState");
  }
  /** After 「戻る」 and 「進む」. */
  const follow = useEffectEvent(() => {
    const at = entryKey(), id = addressed() ?? (at && numbers.current.get(at)), item = opened.find(({key}) => key === at) ?? opened.find(value => id && value.id === id) ?? asked(id);
    if (id && !addressed()) write({}, url => url.searchParams.set("id", id));
    if (!opened.includes(item)) setOpened([...opened, item]);
    show(item.key, Date.now());
  });
  useEffect(() => {const moved = () => follow();window.addEventListener("popstate", moved);return () => window.removeEventListener("popstate", moved);}, []);
  /** The name of the product leads to the newest analysis without another start of the page: what is under way goes on, and an analysis that
   * the page still holds is there as it was left. */
  const home = useEffectEvent((id: string | undefined) => {
    if (!id) return;
    const item = opened.find(value => value.id === id) ?? {key: crypto.randomUUID(), id, begun: false, works: false};
    if (!opened.includes(item)) setOpened([...opened, item]);
    if (item.key !== shown) write({[ENTRY]: item.key, [BEGUN]: undefined}, url => {url.search = "";url.searchParams.set("id", id);}, "pushState");
    show(item.key, Date.now());
  });
  const [asks, setAsks] = useState(0), works = useEffectEvent(() => opened.some(item => item.works));
  useEffect(() => {
    if (!asks) return;
    let current = true;
    // Where the service does not answer, the page is asked for, which says it; not while something would end with it.
    void newestWorkspaceId().then(id => {if (current) home(id);}, () => {if (current && !works()) window.location.assign("/workspace");});
    return () => {current = false;};
  }, [asks]);
  function stay(event: MouseEvent) {
    const link = (event.target as Element).closest<HTMLAnchorElement>("a[href]");
    if (!link || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target) return;
    const {origin, pathname, search} = new URL(link.href);
    if (origin !== window.location.origin || !/^\/workspace\/?$/.test(pathname) || search) return;
    event.preventDefault();
    setAsks(value => value + 1);
  }
  return <div style={{display: "contents"}} onClick={stay}>{opened.map(item => <OpenAnalysis key={item.key} item={item} shown={item.key === shown} steps={item.key === shown ? steps : 0} onId={onId} onWork={onWork} onNew={onNew}/>)}</div>;
}
export default function LocalWorkspaces() {
  return <Suspense fallback={<p>読み込み中…</p>}><Opened/></Suspense>;
}
