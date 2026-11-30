import { useId } from "react";

/** Polished metal for the two awards: shadow, body, light, highlight, rim, the inside of the bowl, the handles. */
const METALS = {
  gold: { shadow: "#6b4512", body: "#b98a34", light: "#f2cf7c", glint: "#fff4d1", rim: "#fff7de", well: ["#4a300a", "#9c7028"], handle: ["#f5d98f", "#86601f"] },
  silver: { shadow: "#4a4f5a", body: "#9aa1ad", light: "#d9dee6", glint: "#ffffff", rim: "#ffffff", well: ["#3a3f49", "#8a919d"], handle: ["#eef1f5", "#6c7380"] },
} as const;

const BOWL = "M8.4 5.6h15.2v3.5c0 4.9-3.2 8.7-7.6 9.1-4.4-.4-7.6-4.2-7.6-9.1V5.6Z";
const PLINTH = "M10.6 25.1h10.8l.5 3.1H10.1l.5-3.1Z";

/** A cup trophy in polished metal, drawn as a vector so it stays sharp at any size and pixel density. The light
    runs across the turned body (a highlight left of centre, a softer one on the right) and shades towards the foot. */
export function AwardTrophy({ metal, className }: { metal: keyof typeof METALS; className?: string }) {
  const c = METALS[metal], id = useId().replace(/:/g, "");
  const url = (name: string) => `url(#${id}${name})`;
  return <svg className={className} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient id={`${id}b`} x1="0" x2="1"><stop offset="0" stopColor={c.shadow} /><stop offset=".16" stopColor={c.body} /><stop offset=".32" stopColor={c.glint} /><stop offset=".44" stopColor={c.light} /><stop offset=".7" stopColor={c.body} /><stop offset=".86" stopColor={c.light} /><stop offset="1" stopColor={c.shadow} /></linearGradient>
      <linearGradient id={`${id}s`} x1="0" x2="0" y1="0" y2="1"><stop offset=".45" stopColor={c.shadow} stopOpacity="0" /><stop offset="1" stopColor={c.shadow} stopOpacity=".55" /></linearGradient>
      <linearGradient id={`${id}r`} x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={c.rim} /><stop offset="1" stopColor={c.body} /></linearGradient>
      <linearGradient id={`${id}w`} x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={c.well[0]} /><stop offset="1" stopColor={c.well[1]} /></linearGradient>
      <linearGradient id={`${id}h`} x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={c.handle[0]} /><stop offset="1" stopColor={c.handle[1]} /></linearGradient>
    </defs>
    <g fill="none" stroke={url("h")} strokeWidth="1.3" strokeLinecap="round"><path d="M9 7.4H5.9c-.9 0-1.5.7-1.4 1.6.4 3.3 2.3 5.6 5.4 6.6" /><path d="M23 7.4h3.1c.9 0 1.5.7 1.4 1.6-.4 3.3-2.3 5.6-5.4 6.6" /></g>
    <path d={BOWL} fill={url("b")} /><path d={BOWL} fill={url("s")} />
    <ellipse cx="16" cy="5.6" rx="7.6" ry="1.15" fill={url("r")} />
    <ellipse cx="16" cy="5.7" rx="6.6" ry=".66" fill={url("w")} />
    <path d="M15 18.1h2l-.25 2.1h-1.5L15 18.1Z" fill={url("b")} />
    <ellipse cx="16" cy="20.5" rx="1.5" ry=".62" fill={url("b")} />
    <path d="M15.25 20.9h1.5l.2 1.2c.2 1 1.4 1.7 3.2 2H11.85c1.8-.3 3-1 3.2-2l.2-1.2Z" fill={url("b")} />
    <rect x="10.2" y="24.1" width="11.6" height="1" rx=".3" fill={url("r")} />
    <path d={PLINTH} fill={url("b")} /><path d={PLINTH} fill={url("s")} />
    <rect x="9.6" y="28.2" width="12.8" height=".9" rx=".35" fill={url("b")} />
  </svg>;
}
