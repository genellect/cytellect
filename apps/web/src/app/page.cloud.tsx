import type { Metadata } from "next";
import CloudScreen from "@/components/workspace/entry/CloudScreen";

export const metadata: Metadata = { title: "解析 | Cytellect", robots: { index: false, follow: false } };

/** The Web service opens on the laboratory's analyses; the landing page and the demo belong to the public site (`page.site.tsx`). */
export default function Page() {
  return <CloudScreen />;
}
