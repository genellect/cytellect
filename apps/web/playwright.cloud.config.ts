import { randomBytes } from "node:crypto";
import { defineConfig, devices } from "@playwright/test";

/** The screens of the Web service on this computer: scripts/cloud_stack.py, started here unless it runs already.
 * With CYTELLECT_WEB_URL, on the service at that address. */
const given = process.env.CYTELLECT_WEB_URL, address = given || "http://localhost:8970";
const executablePath = process.env.CYTELLECT_CHROMIUM_EXECUTABLE;
/** The relay sends 20 numbers an hour to one computer. Here, where no one can come from elsewhere, each run is another one. */
const visitor = { "cf-connecting-ip": `2001:db8:${randomBytes(4).toString("hex").replace(/(?=.{4}$)/, ":")}::1` };
export default defineConfig({
  testDir: "./cloud-tests", fullyParallel: false, workers: 1, retries: 0, timeout: 120_000, expect: { timeout: 20_000 }, reporter: "list",
  use: {
    ...devices["Desktop Chrome"], baseURL: address, viewport: { width: 1440, height: 900 }, locale: "ja-JP",
    ...(new URL(address).hostname === "localhost" ? { extraHTTPHeaders: visitor } : {}), ...(executablePath ? { launchOptions: { executablePath } } : {}),
    actionTimeout: 20_000, trace: "off", screenshot: "off", video: "off",
  },
  webServer: given ? undefined : {
    command: "uv run python scripts/cloud_stack.py", cwd: "../..", url: `${address}/v1/ready`, reuseExistingServer: true,
    timeout: 180_000, gracefulShutdown: { signal: "SIGTERM", timeout: 20_000 },
  },
});
