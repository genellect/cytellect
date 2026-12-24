import { spawnSync } from "node:child_process";
import { readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

/** What the Web service serves. A new screen (`page.cloud.tsx`) is added here with its folder. */
const KEPT = new Set(["_next", "fonts", "samples", "workspace", "404", "_not-found",
  "index.html", "404.html", "index.txt", "icon.svg", "robots.txt", "sitemap.xml"]);
/** Next's own files for the first screen, for example `__next._tree.txt`. */
const FLIGHT = /^__next\..+\.txt$/;
/** What `public/` holds for the public site only: the demo's recordings, the landing page's media and its measurement. */
const DROPPED = new Set(["showcase", "marketing"]);
const MEASUREMENT = /^lp-metrics\.[a-z]+$/;
/** The largest file Cloudflare Workers can serve. */
const MAX_BYTES = 25 * 1024 * 1024;

/**
 * Reduces a finished export to the Web service's files and records its version. Every name is known in advance, so a
 * screen of the public site (/demo, /legacy, /plan, /product, /privacy, /download) or a new folder in `public/` stops
 * the build instead of being published; nothing is removed before all names are checked.
 */
export function finishCloudExport(out, commit) {
  const dropped = [];
  for (const name of readdirSync(out).sort()) {
    if (KEPT.has(name) || FLIGHT.test(name)) continue;
    if (!DROPPED.has(name) && !MEASUREMENT.test(name)) throw new Error(`cloud_export_unexpected: ${name}`);
    dropped.push(name);
  }
  for (const name of dropped) rmSync(join(out, name), { recursive: true });
  let files = 0, bytes = 0;
  for (const entry of readdirSync(out, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const { size } = statSync(join(entry.parentPath, entry.name));
    if (size > MAX_BYTES) throw new Error(`cloud_export_too_large: ${entry.name}`);
    files++;
    bytes += size;
  }
  writeFileSync(join(out, "version.json"), JSON.stringify({ commit }));
  return { files: files + 1, bytes };
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const web = fileURLToPath(new URL("..", import.meta.url));
  const result = spawnSync(process.execPath, [createRequire(import.meta.url).resolve("next/dist/bin/next"), "build"], {
    cwd: web, stdio: "inherit", env: { ...process.env, CYTELLECT_WEB_MODE: "cloud", NEXT_PUBLIC_API_ORIGIN: "" },
  });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
  // The same value and fallback as next.config.ts builds into the screens.
  console.log(JSON.stringify({ cloudExport: finishCloudExport(join(web, "out"), process.env.CYTELLECT_BUILD_ID || "development") }));
}
