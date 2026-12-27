import type { Metadata } from "next";
import AccountScreen from "@/components/workspace/entry/AccountScreen";

export const metadata: Metadata = { title: "アカウント | Cytellect", robots: { index: false, follow: false } };

export default function AccountPage() {
  return <AccountScreen />;
}
