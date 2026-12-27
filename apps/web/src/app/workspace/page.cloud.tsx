import type { Metadata } from "next";
import CloudScreen from "@/components/workspace/entry/CloudScreen";

export const metadata: Metadata = { title: "画像解析 | Cytellect", robots: { index: false, follow: false } };

export default function WorkspacePage() {
  return <CloudScreen />;
}
