import type {createWorkspaceRuntime} from "./use-workspace-runtime";

type Runtime = Pick<ReturnType<typeof createWorkspaceRuntime>, "getSnapshot" | "load" | "leave" | "takeFields">;

/**
 * Which analysis a screen shows. Every one that is begun or gone back to here has a runtime of its own: what still answers for the one that
 * was left (a detection, its progress, a save, an error) writes into its own state, which no screen shows any more, and cannot reach the one
 * that is shown. `make`: true for an analysis that begins here, empty; false for one that is opened.
 */
export function createWorkspaceScreen<R extends Runtime>(make: (begun: boolean) => R) {
  let shown = {runtime: make(false), count: 0, begun: false};
  const listeners = new Set<() => void>();
  const open = (address: string | undefined) => void shown.runtime.load(address).catch(() => {/* The screen shows why. */});
  function next(begun: boolean, address?: string) {
    shown.runtime.leave();
    shown = {runtime: make(begun), count: shown.count + 1, begun};
    if (!begun) open(address);
    for (const listener of listeners) listener();
    return shown.runtime;
  }
  return {
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
    getSnapshot: () => shown,
    /** Opens what the address names, until an analysis was begun or gone back to here: from then on the screen says itself what it shows, and
     * the address, which can be read late, only follows it. */
    visit(address: string | undefined) {
      if (shown.count) return;
      // The ID of a new workspace that is written into the address must not reload its live inputs, settings or candidate masks.
      const current = shown.runtime.getSnapshot().data;
      if (current && (current.workspaceId || undefined) === address) return;
      open(address);
    },
    /** Shows a new, empty analysis from now on, and gives it. What the service does for the one before goes on there. */
    beginNew: () => next(true),
    /** Shows the analysis that 「戻る」 or 「進む」 leads to: read anew, or the empty one. */
    goTo: (address: string | undefined) => next(!address, address),
    // The imports outlive an analysis that is left: images that came are shown by the one that is there then.
    takeFields: () => shown.runtime.takeFields(),
  };
}
