import {useCallback, useSyncExternalStore} from "react";

/** Whether the screen is such a one now, followed when it changes; no before the first drawing. */
export function useMedia(query: string): boolean {
  const follow = useCallback((changed: () => void) => {const list = window.matchMedia(query);list.addEventListener("change", changed);return () => list.removeEventListener("change", changed);}, [query]);
  return useSyncExternalStore(follow, () => window.matchMedia(query).matches, () => false);
}
