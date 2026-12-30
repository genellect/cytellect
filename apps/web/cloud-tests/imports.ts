/**
 * The chosen files on their way: the browser sends them to the object storage of scripts/cloud_stack.py, and a container of the Web service
 * reads them. Nothing stands in for either. The tests see what the storage has taken, and can come in between.
 */
import type { BrowserContext, Route } from "@playwright/test";

/** An address of the storage: the laboratory, the import, and the place of the file in the list that was chosen. */
const SENT = /\/incoming\/[^/]+\/[^/]+\/(\d+)(?:-\d+)?\?/;
export interface Storage {
  /** The files that the storage has taken, in this order. */
  readonly puts: string[];
  /** From now on `then` decides about each file that is sent. */
  readonly meanwhile: (then: (route: Route) => Promise<void>) => Promise<void>;
  /** The storage is reached again. */
  readonly free: () => Promise<void>;
}

export function storageOf(context: BrowserContext): Storage {
  const puts: string[] = [];
  let chosen: string[] = [];
  context.on("request", request => {
    if (request.method() === "POST" && /\/imports$/.test(request.url())) chosen = (request.postDataJSON() as { files: Array<{ path: string }> }).files.map(({ path }) => path);
  });
  context.on("response", answer => {
    const file = SENT.exec(answer.url());
    if (file && answer.request().method() === "PUT" && answer.ok()) puts.push(chosen[Number(file[1])]);
  });
  return { puts, meanwhile: async then => { await context.route(SENT, then); }, free: () => context.unroute(SENT) };
}
