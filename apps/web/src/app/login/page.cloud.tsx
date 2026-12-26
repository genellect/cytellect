import type { Metadata } from "next";
import LoginScreen from "@/components/workspace/WebLogin";

export const metadata: Metadata = { title: "ログイン | Cytellect", robots: { index: false, follow: false } };

export default function LoginPage() {
  return <LoginScreen />;
}
