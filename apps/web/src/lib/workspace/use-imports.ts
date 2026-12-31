"use client";
import {useEffect, useEffectEvent, useState, useSyncExternalStore} from "react";
import {createImports, type ImportPlan, type Imports, type ImportsState} from "./imports";
import type {useWorkspaceRuntime} from "./use-workspace-runtime";

type Runtime = Pick<ReturnType<typeof useWorkspaceRuntime>, "workspaceForImages" | "takeFields" | "workspaceId" | "loading" | "data">;
/** A window that is looked at again hears of it twice, and of a closed file dialog as well. */
const AGAIN_MS = 2000;

/** The images on their way into the workspace of a screen: each is shown as soon as it is read. ``plan``: which files are
 * one image, read from their names. ``enabled``: the public demo takes none. */
export function useImports(r: Runtime, {plan, enabled = true}: {plan?: (paths: readonly string[]) => ImportPlan; enabled?: boolean} = {}): ImportsState & Imports {
  // (Each analysis makes its own workspace: this is the first, and `beginNew` is told the others.)
  const [imports] = useState(() => createImports({plan, workspace: r.workspaceForImages, onFields: () => {void r.takeFields().catch(() => {/* They are shown when the workspace is read again. */});}}));
  const state = useSyncExternalStore(imports.subscribe, imports.getSnapshot, imports.getSnapshot), workspace = r.workspaceId ?? null;
  const open = useEffectEvent(() => imports.open(workspace, new Set(r.data?.fields.map(({id}) => id))));
  useEffect(() => () => imports.dispose(), [imports]);
  useEffect(() => {if (enabled && !r.loading) void open();}, [enabled, imports, workspace, r.loading]);
  // What other windows did meanwhile.
  useEffect(() => {
    if (!enabled) return;
    let looked = 0;
    const look = () => {if (document.visibilityState !== "visible" || Date.now() - looked < AGAIN_MS) return;looked = Date.now();void imports.refresh();};
    window.addEventListener("focus", look);document.addEventListener("visibilitychange", look);
    return () => {window.removeEventListener("focus", look);document.removeEventListener("visibilitychange", look);};
  }, [enabled, imports]);
  return {...imports, ...state};
}
