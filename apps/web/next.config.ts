import { readFileSync } from "node:fs";
import type { NextConfig } from "next";
const development = process.env.NODE_ENV === "development";
const mode = process.env.CYTELLECT_WEB_MODE, cloud = mode === "cloud", local = mode === "local";
/** Both are static exports that call the API at /v1 on the address that serves them (docs/web.md). */
const exported = local || cloud;
/** The Web service's version: the same commit as the API's CYTELLECT_CODE_REVISION. */
const build = process.env.CYTELLECT_BUILD_ID || "development";
const api = exported ? "" : process.env.NEXT_PUBLIC_API_ORIGIN || (development ? "http://localhost:8000" : "");
/** The public build without an API hosts the serverless demo (docs/showcase.md). */
const showcase = !exported && !api;
function originOf(value: string, protocols: string[]) {
  try { const url = new URL(value); return protocols.includes(url.protocol) ? url.origin : ""; } catch { return ""; }
}
// Pyodide and its bundled packages come from the version-pinned CDN recorded by the runtime build.
const runtimeCdn = showcase ? originOf((JSON.parse(readFileSync(new URL("./src/lib/showcase/runtime-config.json", import.meta.url), "utf8")) as { indexURL?: string }).indexURL || "", ["https:"]) : "";
// Development-only loopback forwarder (scripts/dev_showcase_backend.py); never set for a published build.
const devShowcase = showcase ? originOf(process.env.NEXT_PUBLIC_SHOWCASE_DEV_BACKEND || "", ["http:"]) : "";
const scriptSources = ["'self'", "'unsafe-inline'", ...(development ? ["'unsafe-eval'"] : []), ...(showcase ? ["'wasm-unsafe-eval'"] : []), ...(runtimeCdn ? [runtimeCdn] : [])].join(" ");
const connectSources = ["'self'", ...(api ? [api] : []), ...(runtimeCdn ? [runtimeCdn] : []), ...(devShowcase ? [devShowcase] : []), ...(development ? ["ws://localhost:*", "ws://127.0.0.1:*"] : [])].join(" ");
const config: NextConfig = {
  ...(process.env.CYTELLECT_NEXT_DIST_DIR ? {distDir: process.env.CYTELLECT_NEXT_DIST_DIR} : {}),
  output: exported ? "export" : "standalone",
  trailingSlash: exported,
  // `page.cloud.tsx` is a screen of the Web service only, `page.site.tsx` one of the other builds only, `page.tsx` one of all.
  pageExtensions: [...(cloud ? ["cloud.tsx", "cloud.ts"] : ["site.tsx", "site.ts"]), "tsx", "ts"],
  generateBuildId: async () => cloud ? build : null,
  env: { NEXT_PUBLIC_CYTELLECT_WEB_MODE: exported ? mode : "web", NEXT_PUBLIC_CYTELLECT_BUILD: cloud ? build : "" },
  agentRules: false,
  poweredByHeader: false,
  ...(!exported ? {
    // One canonical landing page; earlier /product links keep working. The former review route
    // (/workspace-review, the workspace without its session gate) is the workspace.
    // Without an analysis API the analysis screen is the public demo.
    // The site moved from the Vercel address to its own domain; old links keep their path and query.
    async redirects() { return [{ source: "/:path*", has: [{ type: "host", value: "cytellect.vercel.app" }], destination: "https://cytellect.app/:path*", permanent: true }, { source: "/product", destination: "/", permanent: true }, { source: "/workspace-review", destination: "/workspace", permanent: true }, ...(showcase ? [{ source: "/workspace", destination: "/demo", permanent: false }] : [])]; },
    async headers() {
      return [{ source: "/:path*", headers: [
        { key: "Cache-Control", value: "no-store, max-age=0" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        { key: "Content-Security-Policy", value: `default-src 'self'; script-src ${scriptSources}; style-src 'self' 'unsafe-inline'; connect-src ${connectSources}; img-src 'self' blob: data:; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'${showcase ? "; worker-src 'self' blob:" : ""}` },
      ] }, ...(showcase ? [
        // Public demo files only. Runtime files are content-addressed by runtime-config.json (SHA-256);
        // the seed and recordings are revalidated so a new demo build is picked up at once. Recorded
        // responses are named by their content's SHA-256 (snapshot.mjs), so a name never changes content.
        { source: "/showcase/runtime/:path*", headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }] },
        { source: "/showcase/:file(seed\\.zip|manifest\\.json)", headers: [{ key: "Cache-Control", value: "public, max-age=0, must-revalidate" }] },
        { source: "/showcase/snapshot/:path*", headers: [{ key: "Cache-Control", value: "public, max-age=0, must-revalidate" }] },
        { source: "/showcase/snapshot/:file([0-9a-f]{24}\\.[a-z]+)", headers: [{ key: "Cache-Control", value: "public, max-age=31536000, immutable" }] },
      ] : []), {
        source: "/lp-metrics.html", headers: [
          { key: "X-Frame-Options", value: "SAMEORIGIN" },
          { key: "Content-Security-Policy", value: "default-src 'none'; script-src 'self' https://www.googletagmanager.com; style-src 'self'; connect-src https://*.google-analytics.com https://www.googletagmanager.com; img-src https://*.google-analytics.com; frame-ancestors 'self'; base-uri 'none'; form-action 'none'" },
        ],
      }];
    },
  } : {}),
};
export default config;
