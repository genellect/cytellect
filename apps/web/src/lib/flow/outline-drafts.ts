import type {Unsaved} from "./outline-queue";

/**
 * Corrections of outlines that are seen and not saved yet: numbers and corners. This tab keeps them for the seconds that saving takes, like the
 * list of images that were not taken (intake-list.ts), so that a page that is loaded again goes on with them. They go with the tab.
 */
export function draftsOf(workspace: string, storage: Storage | undefined = safely(() => globalThis.sessionStorage)) {
  const name = `cytellect-outlines ${workspace}`;
  return {
    keep(left: readonly Unsaved[]) {safely(() => left.length ? storage?.setItem(name, JSON.stringify(left)) : storage?.removeItem(name));},
    left: () => safely(() => JSON.parse(storage?.getItem(name) ?? "[]") as Unsaved[]) ?? [],
  };
}
/** Where the browser keeps nothing, the corrections are saved all the same. */
function safely<T>(work: () => T): T | undefined {try {return work();} catch {return undefined;}}
