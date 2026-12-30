// @vitest-environment jsdom
/** What the Web service is asked before the page knows who is signed in: whose answer it is, is known only then. */
import {afterEach, beforeEach, expect, it, vi} from "vitest";

const A = "p.l", B = "q.l";
let asked: (string | null)[], signedIn: string;
beforeEach(() => {
  localStorage.clear(); sessionStorage.clear(); vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "cloud");
  asked = []; signedIn = A;
  vi.stubGlobal("fetch", async (_: string, {headers}: {headers: Headers}) => {asked.push(headers.get("X-Cytellect-Account")); return Response.json([`of ${signedIn}`], {headers: {"X-Cytellect-Account": signedIn}});});
});
afterEach(() => {vi.unstubAllEnvs(); vi.unstubAllGlobals();});
const page = async () => ({...await import("./api"), ...await import("./web-session")});
const settled = async (promise: Promise<unknown>) => Promise.race([promise, new Promise(done => setTimeout(() => done("waits"), 20))]);

it("holds an answer back until it is known who is there, and gives it to nobody else", async () => {
  const {request, openFor, unknown} = await page(), early = request("/v1/workspaces");
  expect(await settled(early)).toBe("waits");
  openFor(A);
  expect([await early, asked]).toEqual([["of p.l"], [null]]);
  // Asked while A was there; B has signed in before the page heard who it is.
  unknown();
  const between = request("/v1/workspaces");
  await settled(between);
  signedIn = B; openFor(B);
  expect([await between, asked]).toEqual([["of q.l"], [null, null, B]]);
  expect(await request("/v1/workspaces")).toEqual(["of q.l"]);
});

it("says at once why there is no answer", async () => {
  vi.stubGlobal("fetch", async () => Response.json({detail: "busy_try_again"}, {status: 503}));
  const {request, sessionTrouble} = await page();
  await expect(request("/v1/workspaces")).rejects.toMatchObject({status: 503});
  expect(sessionTrouble.get()).toBeNull();
});

it("writes nothing for a page that does not know, or no longer knows, whose it is", async () => {
  const {post, request, openFor, unknown} = await page();
  await expect(post("/v1/workspaces", {})).rejects.toMatchObject({status: 409});
  openFor(A); await post("/v1/workspaces", {}); unknown();
  await expect(request("/v1/workspaces/1", {method: "DELETE"})).rejects.toMatchObject({status: 409});
  expect(asked).toEqual([A]);
});
