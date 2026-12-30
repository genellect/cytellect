/**
 * Which window takes care of an import: sends its files, follows its reading and prepares its images. The windows of one browser tell
 * each other through locks (Web Locks API), which end by themselves when a window is closed or breaks down. A window on another
 * computer has none; what it sends shows in what arrives (imports.ts).
 */
export interface Claims {
  /** Takes an import over. False when another window has it. */
  take(id: string): Promise<boolean>;
  leave(id: string): void;
  /** The imports that other windows take care of. */
  others(): Promise<ReadonlySet<string>>;
  /** Whether this tab took care of it before its page was loaded again, and had not come to an end. */
  before(id: string): boolean;
}

const NAME = "cytellect.import.", KEPT = "cytellect.imports-taken";

/** What a tab remembers when its page is loaded again: the numbers of imports, and nothing of what they are. */
export interface Memory {read: () => string | null; write: (text: string) => void}
const ofTheTab: Memory = {
  read: () => {try {return sessionStorage.getItem(KEPT);} catch {return null;}},
  write: text => {try {sessionStorage.setItem(KEPT, text);} catch {/* Then what comes late is taken for that of another window for a while. */}},
};

/** `locks`: null where the browser has none, as on a page without HTTPS on another computer. */
export function browserClaims(locks: LockManager | null = typeof navigator === "undefined" ? null : navigator.locks ?? null, memory: Memory = ofTheTab): Claims {
  /** Those of this window, each with what ends it. */
  const mine = new Map<string, () => void>(), told = memory.read(), before = new Set(told ? told.split(" ") : []), taken = new Set(before);
  const keep = () => memory.write([...taken].join(" "));
  return {
    async take(id) {
      if (!taken.has(id)) {taken.add(id);keep();}
      if (!locks || mine.has(id)) return true;
      return new Promise<boolean>(resolve => {
        // The lock is held for as long as the promise that its callback returns.
        locks.request(NAME + id, {ifAvailable: true}, lock => {
          if (!lock) {resolve(false);return;}
          return new Promise<void>(end => {mine.set(id, end);resolve(true);});
        }).catch(() => resolve(true));
      });
    },
    leave(id) {mine.get(id)?.();mine.delete(id);before.delete(id);if (taken.delete(id)) keep();},
    before: id => before.has(id),
    async others() {
      const held = await locks?.query().catch(() => null);
      return new Set((held?.held ?? []).flatMap(({name}) => name?.startsWith(NAME) && !mine.has(name.slice(NAME.length)) ? [name.slice(NAME.length)] : []));
    },
  };
}
