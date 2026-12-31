/**
 * The chosen files on their way: the browser sends them to the object storage of scripts/cloud_stack.py, and a container of the Web service
 * reads them. Nothing stands in for either. The tests see what the storage has taken, and can come in between.
 */
import { createHash } from "node:crypto";
import type { BrowserContext, Route } from "@playwright/test";

/** An address of the storage: the laboratory, the import, and the place of the file in its list. */
const SENT = /\/incoming\/[^/]+\/([^/]+)\/(\d+)(?:-\d+)?\?/;
export interface Storage {
  /** The files that the storage has taken, in this order. */
  readonly puts: string[];
  /** The files of which the service has heard that they are there: the browser says so after the storage has taken them. */
  readonly noted: ReadonlySet<string>;
  /** The SHA-256 of what it has taken of each, in the same order. */
  readonly hashes: string[];
  /** From now on `then` decides about each file that is sent. */
  readonly meanwhile: (then: (route: Route) => Promise<void>) => Promise<void>;
  /** The storage is reached again. */
  readonly free: () => Promise<void>;
}

export function storageOf(context: BrowserContext): Storage {
  const puts: string[] = [], noted = new Set<string>(), hashes: string[] = [];
  /** The files of each import. */
  const lists = new Map<string, Map<number, string>>();
  context.on("response", async answer => {
    const request = answer.request(), [, id, files] = /\/imports(?:\/([^/]+)\/(files))?$/.exec(answer.url()) ?? [];
    if (request.method() !== "POST" || !answer.ok() || !files && !/\/imports$/.test(answer.url())) return;
    if (files) for (const { number, path } of await answer.json() as Array<{ number: number; path: string }>) lists.get(id)?.set(number, path);
    else lists.set((await answer.json() as { id: string }).id, new Map((request.postDataJSON() as { files: Array<{ path: string }> }).files.map(({ path }, number) => [number, path])));
  });
  context.on("response", async answer => {
    const [, told] = /\/imports\/([^/]+)\/arrived$/.exec(answer.url()) ?? [];
    if (!told || !answer.ok()) return;
    // (The page, or the test, may be over before the answer is read.)
    const files = await answer.json().catch(() => []) as Array<Record<"number" | "received" | "bytes", number>>;
    for (const { number, received, bytes } of files) if (received === bytes) noted.add(lists.get(told)?.get(number) ?? "?");
  });
  context.on("response", answer => {
    const file = SENT.exec(answer.url());
    if (file && answer.request().method() === "PUT" && answer.ok()) {
      puts.push(lists.get(file[1])?.get(Number(file[2])) ?? "?"); hashes.push(createHash("sha256").update(answer.request().postDataBuffer() ?? "").digest("hex"));
    }
  });
  return { puts, noted, hashes, meanwhile: async then => { await context.route(SENT, then); }, free: () => context.unroute(SENT) };
}
