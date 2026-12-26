import type { Metadata } from "next";
import WebAccountScreen from "@/components/workspace/WebAccountScreen";

export const metadata: Metadata = { title: "アカウント | Cytellect", robots: { index: false, follow: false } };

export default function AccountPage() {
  return <WebAccountScreen />;
}
