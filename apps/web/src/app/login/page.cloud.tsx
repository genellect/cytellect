import type { Metadata } from "next";
import LoginScreen from "@/components/workspace/entry/LoginScreen";

export const metadata: Metadata = { title: "ログイン | Cytellect", robots: { index: false, follow: false } };

export default function LoginPage() {
  return <LoginScreen />;
}
