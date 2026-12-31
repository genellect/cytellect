import type {createWorkspaceRuntime} from "./use-workspace-runtime";

type Runtime = Pick<ReturnType<typeof createWorkspaceRuntime>, "getSnapshot" | "load" | "leave" | "workspaceForImages" | "takeFields">;

/**
 * Which analysis a screen shows. Every new analysis has a runtime of its own: what still answers for the one that was left (a detection,
 * its progress, a save, an error) writes into its own state, which no screen shows any more, and cannot reach the new one. `make`: true
 * for an analysis that begins here, empty; false for one that the address opens.
 */
export function createWorkspaceScreen<R extends Runtime>(make: (begun: boolean) => R) {
  let shown = {runtime: make(false), count: 0}, beside: {address: string | undefined} | null = null;
  const listeners = new Set<() => void>();
  return {
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
    getSnapshot: () => shown,
    /** Opens what the address names. A new analysis began beside the address of the one before it, which is taken away a moment later:
     * neither that address nor its going opens anything. Only another one does. */
    visit(address: string | undefined) {
      if (beside) {
        if (address === undefined || address === beside.address) return;
        beside = null;
      }
      // The ID of a new workspace that is written into the address must not reload its live inputs, settings or candidate masks.
      const current = shown.runtime.getSnapshot().data;
      if (current && (current.workspaceId || undefined) === address) return;
      void shown.runtime.load(address).catch(() => {/* The screen shows why. */});
    },
    /** Shows a new, empty analysis from now on. What the service does for the one before goes on there. */
    beginNew(address: string | undefined) {
      shown.runtime.leave();
      beside = {address};
      shown = {runtime: make(true), count: shown.count + 1};
      for (const listener of listeners) listener();
    },
    // The imports outlive an analysis that is left: they ask the one that is shown when they ask.
    workspaceForImages: (title?: string) => shown.runtime.workspaceForImages(title),
    takeFields: () => shown.runtime.takeFields(),
  };
}
