"use client";

import { useEffect } from "react";
import { API_CONFIGURED, LOCAL_MODE } from "@/lib/api";

const origin = "https://cytellect.app";
// The demo's step tabs and download link send only these fixed names; never what was analysed.
const events = new Set(["download", "store", "download_section", "example", "planning", "guide", "quickstart", "methods", "setup", "figures", "launch", "workspace", "demo_experiment", "demo_image", "demo_statistics", "demo_figure", "demo_download", "demo_guide", "consult", "contact", "install_guide"]);
/** Public pages without research content. The private analysis workspace is never measured; /demo shows public images only. */
export type MeasuredPage = "/" | "/demo" | "/plan" | "/download";

/**
 * True where this browser is left out of the count. The owner opens /?measure=off once per browser
 * and /?measure=on to return; the notice reads the stored value back, so it never confirms a failed change.
 */
function optedOut() {
  const choice = new URLSearchParams(location.search).get("measure");
  let stored: string | null = null;
  try {
    if (choice === "off") localStorage.setItem("measure", "off");
    if (choice === "on") localStorage.removeItem("measure");
    stored = localStorage.getItem("measure");
  } catch {}
  if (choice === "off") alert(stored === "off" ? "このブラウザーを計測から外しました。" : "設定を保存できませんでした。このブラウザーは計測されます。");
  if (choice === "on" && stored !== "off") alert("このブラウザーを計測に戻しました。");
  return choice === "off" || stored === "off";
}

/** The Google tag lives in a disposable document, never the application shell. */
export function LandingAnalytics({ page }: { page: MeasuredPage }) {
  useEffect(() => {
    if (LOCAL_MODE || API_CONFIGURED || location.origin !== origin || location.pathname !== page
      || navigator.webdriver || navigator.doNotTrack === "1" || (navigator as Navigator & { globalPrivacyControl?: boolean }).globalPrivacyControl
      || optedOut()) return;

    const frame = document.createElement("iframe");
    frame.src = "/lp-metrics.html";
    frame.tabIndex = -1;
    frame.style.cssText = "position:fixed;left:-10000px;top:0;width:1px;height:1px;border:0;pointer-events:none";
    frame.title = "LP analytics";
    frame.referrerPolicy = "no-referrer";
    frame.setAttribute("aria-hidden", "true");
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin");
    let ready = false;
    let sequence = 0;
    const queued: string[] = [];
    const pending = new Map<number, () => void>();
    const timers = new Set<ReturnType<typeof setTimeout>>();
    const receive = (event: MessageEvent) => {
      if (event.origin !== origin || event.source !== frame.contentWindow) return;
      if (event.data?.type === "cytellect-lp-ready") {
        ready = true;
        let referrer = "";
        try { const url = new URL(document.referrer); if (url.protocol === "https:") referrer = url.origin; } catch {}
        frame.contentWindow?.postMessage({ type: "cytellect-lp-init", referrer }, origin);
        queued.splice(0).forEach(id => frame.contentWindow?.postMessage({ type: "cytellect-lp-event", id, sequence: ++sequence }, origin));
      }
      if (event.data?.type === "cytellect-lp-sent") pending.get(event.data.sequence)?.();
    };
    const click = (event: MouseEvent) => {
      const target = event.target instanceof Element ? event.target.closest<HTMLElement>("a[data-lp-event],button[data-lp-event]") : null;
      const id = target?.dataset.lpEvent;
      if (!target || !id || !events.has(id)) return;
      if (!ready) { if (queued.length < 20) queued.push(id); return; }
      const serial = ++sequence;
      // An in-page control (the demo's step tabs) never navigates.
      if (!(target instanceof HTMLAnchorElement)) {
        frame.contentWindow?.postMessage({ type: "cytellect-lp-event", id, sequence: serial }, origin);
        return;
      }
      const anchor = target;
      const url = new URL(anchor.href);
      // Preserve normal modified-click, hash navigation and new-tab behavior.
      const navigating = !event.defaultPrevented && event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey
        && (!anchor.target || anchor.target === "_self") && !anchor.hasAttribute("download")
        && (url.origin !== location.origin || url.pathname !== location.pathname);
      if (navigating) {
        event.preventDefault();
        // The download link keeps its own handler (the guide shown after it); others must not route twice.
        if (id !== "download") event.stopPropagation();
        const finish = () => {
          if (!pending.delete(serial)) return;
          location.assign(anchor.href);
        };
        pending.set(serial, finish);
        timers.add(setTimeout(finish, 350));
      }
      frame.contentWindow?.postMessage({ type: "cytellect-lp-event", id, sequence: serial }, origin);
    };
    // GA4 cannot see the LP's scrolling from its own document, so reaching 90% is reported once from here.
    const scroll = () => {
      if (window.scrollY + window.innerHeight < document.documentElement.scrollHeight * 0.9) return;
      window.removeEventListener("scroll", scroll);
      if (ready) frame.contentWindow?.postMessage({ type: "cytellect-lp-event", id: "scroll", sequence: ++sequence }, origin);
      else queued.push("scroll");
    };
    if (page === "/") window.addEventListener("scroll", scroll, { passive: true });
    window.addEventListener("message", receive);
    document.addEventListener("click", click, true);
    document.body.appendChild(frame);
    return () => {
      window.removeEventListener("message", receive);
      document.removeEventListener("click", click, true);
      window.removeEventListener("scroll", scroll);
      timers.forEach(clearTimeout);
      pending.clear();
      if (frame.contentWindow) (frame.contentWindow as Window & Record<string, unknown>)["ga-disable-G-EHKJ8B8N0Y"] = true;
      frame.remove();
    };
  }, [page]);
  return null;
}
