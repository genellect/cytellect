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

/** How long the browser may take to say who holds a lock. It answers at once; one that never does holds nothing up. */
const ANSWER_MS = 5000;
const NAME = "cytellect.import.", KEPT = "cytellect.imports-taken";

/** What a tab remembers when its page is loaded again: the numbers of imports, and nothing of what they are. */
export interface Memory {read: () => string | null; write: (text: string) => void}
const ofTheTab: Memory = {
  read: () => {try {return sessionStorage.getItem(KEPT);} catch {return null;}},
  write: text => {try {sessionStorage.setItem(KEPT, text);} catch {/* Then what comes late is taken for that of another window for a while. */}},
};

/** `locks`: null where the browser has none, as on a page without HTTPS on another computer. */
export function browserClaims(locks: LockManager | null = typeof navigator === "undefined" ? null : navigator.locks ?? null, memory: Memory = ofTheTab): Claims {
  /** Those of this window, each with what ends it, and those that the browser has not answered yet: asked for twice, this window would find its
   * own lock, and take the import for that of another one. */
  const mine = new Map<string, () => void>(), asked = new Map<string, Promise<boolean>>(), told = memory.read(), before = new Set(told ? told.split(" ") : []), taken = new Set(before);
  const keep = () => memory.write([...taken].join(" "));
  const late = <T,>(answer: T) => new Promise<T>(resolve => {setTimeout(() => resolve(answer), ANSWER_MS);});
  const end = (id: string) => {mine.get(id)?.();mine.delete(id);};
  return {
    async take(id) {
      if (!taken.has(id)) {taken.add(id);keep();}
      if (!locks || mine.has(id)) return true;
      const earlier = asked.get(id);
      if (earlier) return earlier;
      const answer = new Promise<boolean>(resolve => {
        const unanswered = () => {/* nothing is held */};
        // Of this question alone, and until its answer: another window may have the import, and is asked for again and again.
        const timer = setTimeout(() => {if (taken.has(id) && !mine.has(id)) mine.set(id, unanswered);resolve(true);}, ANSWER_MS);
        // The lock is held for as long as the promise that its callback returns.
        locks.request(NAME + id, {ifAvailable: true}, lock => {
          clearTimeout(timer);
          // Refused after all: another window has it, but where the lock was given to an earlier question of this one.
          if (!lock) {if (mine.get(id) === unanswered) mine.delete(id);resolve(mine.has(id));return;}
          // Left before the browser answered.
          if (!taken.has(id)) {resolve(true);return;}
          return new Promise<void>(end => {mine.set(id, end);resolve(true);});
        }).catch(() => {clearTimeout(timer);resolve(true);});
      }).finally(() => asked.delete(id));
      asked.set(id, answer);
      return answer;
    },
    leave(id) {end(id);before.delete(id);if (taken.delete(id)) keep();},
    before: id => before.has(id),
    async others() {
      await Promise.all(asked.values());
      const held = locks && await Promise.race([locks.query().catch(() => null), late(null)]);
      return new Set((held?.held ?? []).flatMap(({name}) => name?.startsWith(NAME) && !mine.has(name.slice(NAME.length)) ? [name.slice(NAME.length)] : []));
    },
  };
}
