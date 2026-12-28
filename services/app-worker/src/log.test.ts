import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { log } from "./log";

vi.mock("cloudflare:workers", () => ({ WorkerEntrypoint: class {} }));
const MARK = "zz-marker-HeLa-siNPM1", SESSION = "a".repeat(43), NUMBER = "10000000-0000-4000-8000-000000000001";
const written = vi.spyOn(console, "log").mockImplementation(() => undefined);
const lines = () => written.mock.calls.map(([line]) => JSON.parse(line as string) as Record<string, unknown>);
beforeEach(() => { written.mockClear(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("a line", () => {
  it("has its names in order, and leaves out what has no value", () => {
    log("request", "ERROR", { ms: 3, status: 503, route: "api", code: null, request_id: NUMBER });
    expect(Object.keys(lines()[0])).toEqual(["time", "severity", "event", "request_id", "route", "status", "ms"]);
  });
  it.each([["code", `${MARK}.tif is missing`], ["code", ""], ["route", "/a?name=x"], ["request_id", MARK], ["ms", NaN]] as const)("does not write a %s of another form", (name, value) => {
    log("request", "ERROR", { [name]: value });
    expect(lines()[0][name]).toBe("invalid");
  });
});

describe("the entry", () => {
  const relay = { identity: async () => ({ statement: `h.${btoa(JSON.stringify({ sub: "s", lab: "l", exp: Date.now() / 1000 + 300 }))}.s`, exp: Date.now() / 1000 + 300 }) };
  /** What the entry answers, where the API answers with this state. */
  async function ask(path: string, state: number, init: RequestInit = {}) {
    vi.resetModules();
    const { default: worker } = await import("./index");
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ detail: MARK }), { status: state, headers: { "content-type": "application/json", "x-request-id": NUMBER } }));
    const env = { ASSETS: { fetch: async () => new Response("") }, RELAY: relay, API_ORIGIN: "http://localhost:1" };
    return worker.fetch(new Request(`https://app.example.org${path}`, { headers: { cookie: `__Host-cytellect-session=${SESSION}`, "user-agent": MARK }, ...init }), env as never, { waitUntil: () => undefined } as never);
  }

  it("writes nothing of what went well, and nothing of what the API refused: the API does", async () => {
    for (const state of [200, 404, 422]) expect((await ask(`/v1/workspaces?name=${MARK}`, state)).status).toBe(state);
    expect(lines()).toEqual([]);
  });
  it("writes what failed with the number under which the API has it", async () => {
    await ask(`/v1/workspaces/${MARK}?name=${MARK}`, 500);
    expect(lines()).toEqual([expect.objectContaining({ event: "request", severity: "ERROR", route: "api", method: "GET", status: 500, request_id: NUMBER })]);
    expect(String(written.mock.calls)).not.toMatch(new RegExp(`${MARK}|${SESSION}`));
  });
  it("writes what it refused itself, and why", async () => {
    expect((await ask(`/v1/workspaces/${MARK}`, 200, { headers: { cookie: MARK } })).status).toBe(401);
    expect((await ask(`/v1/internal/${MARK}`, 200)).status).toBe(404);
    expect(lines().map(({ severity, status, code }) => [severity, status, code])).toEqual([["WARNING", 401, "session_required"], ["WARNING", 404, "not_found"]]);
    expect(String(written.mock.calls)).not.toContain(MARK);
  });
});
