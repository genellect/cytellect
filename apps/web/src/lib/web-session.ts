/**
 * Whose page this is, on the Web service. A browser has one session for all its tabs: another person can sign in in one of
 * them while an older tab still holds the work of the person before. So every tab knows whom it was opened for. It says so
 * with each request (the entry refuses one meant for somebody else), hears from the other tabs who comes and goes, and what
 * a browser keeps of one person is gone before the next one's screens open.
 *
 * It loads nothing and does nothing until `openFor` is called, which only the Web service's screens do.
 */

/** Person and laboratory of this tab, "" before anyone is known. */
let opened = "";
/** Goes with every request of this tab; the entry compares it with the session. */
export const ACCOUNT_HEADER = "X-Cytellect-Account";
export const openedFor = () => opened;
/** The part of a stored setting's name that makes it the person's own; nothing in the other editions. */
export const personal = (name: string) => opened ? `${name}@${opened}` : name;

const MARK = "cytellect.account", OURS = "cytellect.";
/** What a person has decided about the AI stays for their next sign-in. It is a yes or no, and holds nothing of the research. */
const DECISIONS = /^cytellect\.ai\.(?:include-previews|(?:discussion|proposal)-scope-seen\.v\d+)@/;
const storages = () => ["sessionStorage", "localStorage"].flatMap(name => {
  try {return [window[name as "sessionStorage" | "localStorage"]];} catch {return [];} // Blocked storage keeps nothing.
});
function clear(storage: Storage) {
  for (const key of Object.keys(storage)) if (key.startsWith(OURS) && !DECISIONS.test(key)) storage.removeItem(key);
}
/** Forgets the work of whoever was here, such as the names of chosen files. */
export function forgetWork() {
  for (const storage of storages()) try {clear(storage);} catch {}
}

/** What another tab, or an answer of the service, says: who is signed in now, or nobody. */
type Heard = {who: string | null};
let channel: BroadcastChannel | null = null;
const listeners = new Set<(heard: Heard) => void>();
function tell(heard: Heard) {channel?.postMessage(heard);}
function listen() {
  if (channel || typeof BroadcastChannel === "undefined") return;
  channel = new BroadcastChannel("cytellect.session");
  channel.onmessage = (event: MessageEvent<Heard>) => {if (opened && event.data.who === opened) noteAnswer(); for (const listener of [...listeners]) listener(event.data);};
}
/** Hears of a sign-in or a sign-out in another tab. */
export function onSessionChange(listener: (heard: Heard) => void): () => void {
  listen(); listeners.add(listener);
  return () => {listeners.delete(listener);};
}

/** Whom this browser last opened a screen for, if they have not signed out since. */
export function lastOpened(): string | null {try {return window.localStorage.getItem(MARK);} catch {return null;}}

/** This tab is `who`'s from here on. */
export function openFor(who: string) {
  for (const storage of storages()) try {
    if (storage.getItem(MARK) !== who) {clear(storage); storage.setItem(MARK, who);}
  } catch {}
  opened = who;
  listen(); tell({who});
}
/** Nobody is signed in any more, in any tab. */
export function closeForAll() {
  forgetWork(); opened = "";
  listen(); tell({who: null});
}

/** How far the clock of this computer is from the service's, in milliseconds. */
let behind = 0;
/** `date`: the header of an answer that has just come. */
export function noteTime(date: string | null) {const time = Date.parse(date ?? ""); if (time) behind = time - Date.now();}
/** Now by the clock of the service, in seconds since 1970: what it writes down is compared with this. */
export const serviceNow = () => (Date.now() + behind) / 1000;

/** `ended`: the service no longer knows the session. `other`: it is somebody else's now. */
export type Trouble = "ended" | "other" | null;
let trouble: Trouble = null;
const troubled = new Set<() => void>();
export const sessionTrouble = {
  get: () => trouble,
  subscribe: (listener: () => void) => {troubled.add(listener); return () => {troubled.delete(listener);};},
};
/** Called with every refusal of a request: two of them are about who is signed in. */
export function noteRefusal(status: number, code: string) {
  const next = status === 401 && code === "session_required" ? "ended" : status === 409 && code === "account_changed" ? "other" : null;
  if (opened && next) setTrouble(next);
}
/** The service has answered this tab's person, or they have signed in again in another tab: their session is alive. */
export function noteAnswer() {if (trouble === "ended") setTrouble(null);}
function setTrouble(next: Trouble) {
  if (next === trouble) return;
  trouble = next;
  for (const listener of [...troubled]) listener();
}
