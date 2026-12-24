import type { Metadata } from "next";
import WorkspaceScreen from "@/components/workspace/WorkspaceScreen";

export const metadata: Metadata = { title: "画像解析 | Cytellect", robots: { index: false, follow: false } };

/** The Web service opens on the analysis screen; the landing page and the demo belong to the public site (`page.site.tsx`). */
export default function Page() {
  return <WorkspaceScreen />;
}
