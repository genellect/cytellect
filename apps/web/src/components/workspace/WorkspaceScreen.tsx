"use client";
import {useSearchParams} from "next/navigation";
import {Suspense} from "react";
import {FlowWorkspace} from "../flow/FlowWorkspace";
import ConnectedWorkspace from "./review/ConnectedWorkspace";
import WorkspaceAccess from "./WorkspaceAccess";

/** The analysis workspace of an installation with an analysis API; the public demo lives at /demo. */
export default function WorkspaceScreen() {
  return <WorkspaceAccess><Suspense fallback={<p>読み込み中…</p>}><Screen/></Suspense></WorkspaceAccess>;
}

/** `?view=flow` opens the screen that is being built (docs/drafts/researcher-flow/plan.md); nothing links to it yet. */
function Screen() {
  return useSearchParams().get("view") === "flow" ? <FlowWorkspace/> : <ConnectedWorkspace/>;
}
