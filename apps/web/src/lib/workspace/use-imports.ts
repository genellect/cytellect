"use client";
import {useEffect, useState, useSyncExternalStore} from "react";
import {createImports, type ImportPlan, type Imports, type ImportsState} from "./imports";
import type {useWorkspaceRuntime} from "./use-workspace-runtime";

type Runtime = Pick<ReturnType<typeof useWorkspaceRuntime>, "workspaceForImages" | "takeFields" | "workspaceId" | "loading">;

/** The images on their way into the workspace of a screen: each is shown as soon as it is read. ``plan``: which files are
 * one image, read from their names. ``enabled``: the public demo takes none. */
export function useImports(r: Runtime, {plan, enabled = true}: {plan?: (paths: readonly string[]) => ImportPlan; enabled?: boolean} = {}): ImportsState & Imports {
  const [imports] = useState(() => createImports({plan, workspace: r.workspaceForImages, onFields: () => {void r.takeFields().catch(() => {/* They are shown when the workspace is read again. */});}}));
  const state = useSyncExternalStore(imports.subscribe, imports.getSnapshot, imports.getSnapshot), workspace = r.workspaceId ?? null;
  useEffect(() => () => imports.dispose(), [imports]);
  useEffect(() => {if (enabled && !r.loading) void imports.open(workspace);}, [enabled, imports, workspace, r.loading]);
  return {...imports, ...state};
}
