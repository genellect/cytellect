import type { Metadata } from "next";
import CloudScreen from "@/components/workspace/entry/CloudScreen";
import {FIRST_CARDS} from "@/lib/first-cards";

export const metadata: Metadata = { title: "解析 | Cytellect", robots: { index: false, follow: false } };

/** What the first screen shows, asked for with its scripts and not after them, each as the script asks for it: `me` as same-origin, the
 * rest as `request` does (lib/api.ts). */
const FIRST = [["/v1/auth/web/me", "anonymous"], ["/v1/workspaces", "use-credentials"], [FIRST_CARDS, "use-credentials"]] as const;

/** The Web service opens on the laboratory's analyses; the landing page and the demo belong to the public site (`page.site.tsx`). */
export default function Page() {
  return <>{FIRST.map(([href, from]) => <link key={href} rel="preload" as="fetch" href={href} crossOrigin={from}/>)}<CloudScreen list/></>;
}
