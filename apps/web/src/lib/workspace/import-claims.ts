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
}

const NAME = "cytellect.import.";

/** `locks`: null where the browser has none, as on a page without HTTPS on another computer. */
export function browserClaims(locks: LockManager | null = typeof navigator === "undefined" ? null : navigator.locks ?? null): Claims {
  /** Those of this window, each with what ends it. */
  const mine = new Map<string, () => void>();
  return {
    async take(id) {
      if (!locks || mine.has(id)) return true;
      return new Promise<boolean>(resolve => {
        // The lock is held for as long as the promise that its callback returns.
        locks.request(NAME + id, {ifAvailable: true}, lock => {
          if (!lock) {resolve(false);return;}
          return new Promise<void>(end => {mine.set(id, end);resolve(true);});
        }).catch(() => resolve(true));
      });
    },
    leave(id) {mine.get(id)?.();mine.delete(id);},
    async others() {
      const held = await locks?.query().catch(() => null);
      return new Set((held?.held ?? []).flatMap(({name}) => name?.startsWith(NAME) && !mine.has(name.slice(NAME.length)) ? [name.slice(NAME.length)] : []));
    },
  };
}
