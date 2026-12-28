/** A job that waits for the month's budget of the Web service (`waiting`, contracts.md 6.2) can wait for days: the screen says so, and
 * stops asking. */
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import type {Transport} from "./api-adapter";

const job = (extra: object) => ({id: "j", state: "queued", ...extra});
const answering = (extra: object) => vi.fn(async () => job(extra)) as unknown as Transport["request"];

describe("a job that waits for the budget", () => {
  beforeEach(() => {vi.resetModules();});
  afterEach(() => {vi.unstubAllEnvs();});

  it("is told to the researcher and followed no longer", async () => {
    vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "cloud");
    const {createApiAdapter, readJob} = await import("./api-adapter");
    const request = answering({waiting: "budget"});
    await expect(readJob({request}, "w", "j")).rejects.toThrow("依頼は受け付けました。待機中：サービス全体の今月の枠");
    await expect(createApiAdapter({request, wait: async () => {}}).resume("w", {id: "j", revision_id: "r"} as never, "f")).rejects.toThrow("今月の枠");
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("is followed while it waits for its turn or for the end of an outage, and once it runs", async () => {
    vi.stubEnv("NEXT_PUBLIC_CYTELLECT_WEB_MODE", "cloud");
    const {readJob} = await import("./api-adapter");
    for (const extra of [{}, {waiting: null}, {waiting: "workers"}, {waiting: "storage"}, {state: "running", waiting: "budget"}]) {
      expect(await readJob({request: answering(extra)}, "w", "j")).toEqual(job(extra));
    }
  });
});
