/**
 * Windows of the workspace, the service and all that lies between them, for tests of the sending (imports.ts): every request, every
 * answer, every reading of a file and every wait stands still until the test lets it happen, in the order that it likes.
 */
import {createHash} from "node:crypto";
import {ApiError, UNREACHABLE_CODE} from "../api";
import {toApi, toStorage, type Put} from "./file-ways";
import type {Claims} from "./import-claims";
import {createImportService, Refused, type StoredFile} from "./import-service.fixture";
import {createImports, type ImportPlan, type ImportsState} from "./imports";

// The browser hashes beside all this, and would be done at another moment each time.
Object.defineProperty(globalThis.crypto.subtle, "digest", {configurable: true, value: async (_: string, content: BufferSource) => Uint8Array.from(createHash("sha256").update(new Uint8Array(ArrayBuffer.isView(content) ? content.buffer.slice(content.byteOffset, content.byteOffset + content.byteLength) : content)).digest()).buffer});
const text = (file: StoredFile) => new TextDecoder().decode(file.content);
/** What a file of these tests holds is said by its first word: "image …", "stack …", "text …", "label …", "held". */
function find(files: StoredFile[], held: boolean) {
  const [kind] = text(files[0]).split(" ");
  if (kind === "held" && held) return {without: {why: "held" as const, reason: "いまは開けなかったファイル", next: "少し待って、もう一度読む。", needs: []}};
  if (kind === "text") return {without: {why: "not_an_image" as const, reason: "画像ではないファイル", next: null, needs: []}};
  if (kind === "broken") return {without: {why: "damaged" as const, reason: "画像を取り出せないファイル", next: "もう一度コピーして選ぶ。", needs: []}};
  if (kind === "label") return {aside: {picture: null, why: "overview" as const, reason: "スライド全体やラベルの写真", count: 1, of: null}, image: "label"};
  return {image: text(files[0]), form: kind};
}
/** Files whose names say the colour are one image: A01_c1.tif and A01_c2.tif. */
export const planByName = (paths: readonly string[]): ImportPlan => {
  const groups = new Map<string, string[]>();
  for (const path of paths) {const name = /^(.*)_c\d\.tif$/.exec(path)?.[1];if (name) groups.set(name, [...groups.get(name) ?? [], path]);}
  return {fields: [...groups].filter(([, files]) => files.length > 1).map(([name, files]) => ({name, files: files.map(path => ({path, colour: /_(c\d)\.tif$/.exec(path)![1]})), overlays: []}))};
};
/** What stands still: a request that has not arrived, an answer, a file that is opened, a wait. */
export interface Pending {what: string; window: number; kind: "request" | "answer" | "file"; go: () => void}
interface Timer {at: number; window: number; go: () => void}
export interface Window {number: number; /** What the tab remembers of it. */ taken: Set<string>; imports: ReturnType<typeof createImports>; state: () => ImportsState; open: boolean;
  /** The images that the screen has read: after each word that they are others now. */
  seen: Set<string>}

/** How the windows of these tests send: imports-to-storage.test.ts has all tests of the sending run once more with "storage". */
export const sending: {by: "api" | "storage"} = {by: "api"};

export function createWorld({pieceBytes = 4, plan = planByName}: {pieceBytes?: number; plan?: (paths: readonly string[]) => ImportPlan} = {}) {
  const services = new Map<string, ReturnType<typeof createImportService<string>>>(), log: string[] = [], windows: Window[] = [];
  /** Each workspace has its own; most tests need the one of "w". */
  const serviceOf = (workspace: string) => {if (!services.has(workspace)) services.set(workspace, createImportService<string>({find: files => find(files, world.held), pieceBytes, copies: true}));return services.get(workspace)!;}, service = serviceOf("w");
  let pending: Pending[] = [], timers: Timer[] = [], now = 0;
  const world = {
    service, serviceOf, log, windows,
    /** Nothing arrives, and no answer does. */
    offline: false,
    /** Nothing gets to the storage, and the API answers. */
    cut: false,
    /** Whether files of the kind "held" cannot be opened just now. */
    held: true,
    /** Files that the service cannot store, by their paths, with the code that it answers. */
    faults: new Map<string, {code: string; status: number}>(),
    /** Files that the browser cannot open. */
    unreadable: new Set<string>(),
    /** Whether a request that is given up arrives all the same. */
    late: () => false,
    pending: () => pending, timers: () => timers, time: () => now,
    /** Lets all that follows from one event happen that needs no other one. */
    settle: () => new Promise<void>(resolve => setImmediate(resolve)),
    async happen(one: Pending) {pending = pending.filter(other => other !== one);log.push(`${one.window}: ${one.kind} ${one.what}`);one.go();await world.settle();},
    /** Time passes until the next wait ends. */
    async pass() {
      const next = timers.reduce<Timer | null>((first, one) => !first || one.at < first.at ? one : first, null);
      if (!next) return false;
      timers = timers.filter(one => one !== next);now = next.at;next.go();await world.settle();
      return true;
    },
    async work() {const done = [...services.values()].some(one => one.work());if (done) log.push("the service reads");await world.settle();return done;},
    /** Lets everything happen in the order in which it comes, until nothing is left to happen. */
    async rest(limitMs = 3_600_000) {
      const until = now + limitMs;
      while (now <= until && await world.next()) {/* one after the other */}
      return !pending.length && !timers.length;
    },
    /** The next thing happens: what is on its way arrives first; then time passes, and the service reads one image meanwhile. False when
     * nothing is left. */
    async next() {
      await world.settle();
      if (pending.length) {await world.happen(pending[0]);return true;}
      const read = await world.work();
      return await world.pass() || read;
    },
    /** `workspace`: the one that the images are added to. */
    window(workspace: () => string | Promise<string> = () => "w", taken = new Set<string>()): Window {
      const number = windows.length + 1;
      const before = new Set(taken);
      const claims: Claims = {
        before: id => before.has(id),
        take: async id => {taken.add(id);const by = holders.get(id);if (by !== undefined && by !== number) return false;holders.set(id, number);return true;},
        leave: id => {if (holders.get(id) === number) holders.delete(id);taken.delete(id);before.delete(id);},
        others: async () => new Set([...holders].filter(([, by]) => by !== number).map(([id]) => id)),
      };
      const send = <T,>(path: string, options: RequestInit = {}) => new Promise<T>((resolve, reject) => {
        const method = options.method ?? "GET", what = `${method} ${path.replace("/v1/workspaces/w/", "/")}`, short = path.replace(/^\/v1\/workspaces\/[^/]+/, ""), own = serviceOf(/^\/v1\/workspaces\/([^/]+)/.exec(path)?.[1] ?? "w");
        const lost = () => reject(new ApiError(UNREACHABLE_CODE, 0));
        const arrive = () => {
          if (world.offline) {lost();return;}
          let answer: unknown, refusal: ApiError | null = null;
          const at = /\/imports\/([^/]+)\/files\/(\d+)/.exec(short), asked = /\/imports\/([^/]+)\/addresses$/.exec(short), of = asked ? {id: asked[1], numbers: (JSON.parse(String(options.body)) as {numbers: number[]}).numbers} : method === "PUT" && at ? {id: at[1], numbers: [Number(at[2])]} : null;
          const fault = of?.numbers.map(number => world.faults.get(own.imports().find(({id}) => id === of.id)?.files[number]?.path ?? "")).find(Boolean);
          try {
            if (fault) throw new Refused(fault.code, fault.status);
            answer = structuredClone(own.answer(method, short, typeof options.body === "string" ? JSON.parse(options.body) : options.body));
          } catch (error) {if (!(error instanceof Refused)) throw error;refusal = new ApiError(error.code, error.status);}
          pending.push({what, window: number, kind: "answer", go: () => {if (world.offline) lost();else if (refusal) reject(refusal);else resolve(answer as T);}});
        };
        const request: Pending = {what, window: number, kind: "request", go: arrive};
        pending.push(request);
        // One that is given up while it is on its way arrives now or never.
        options.signal?.addEventListener("abort", () => {
          if (!pending.includes(request)) return;
          pending = pending.filter(one => one !== request);
          if (world.late() && !world.offline) try {own.answer(method, short, typeof options.body === "string" ? JSON.parse(options.body) : options.body);log.push(`${number}: too late ${what}`);} catch {/* refused, and nobody hears it */}
        });
      });
      /** The storage: `what` reads like the same piece on its way to the API. */
      const put: Put = (url, body, _headers, signal) => new Promise((resolve, reject) => {
        const what = `PUT /imports/${url.replace("https://objects.example.com/", "").replace(/&.*/, "")}`, arrive = () => [...services.values()].reduce<number | null>((status, one) => status ?? one.toStorage(url, new Uint8Array(body)), null);
        const request: Pending = {what, window: number, kind: "request", go: () => {
          const status = world.offline || world.cut ? null : arrive();
          pending.push({what, window: number, kind: "answer", go: () => resolve(world.offline || world.cut ? null : status)});
        }};
        pending.push(request);
        signal.addEventListener("abort", () => {
          reject(signal.reason);
          if (!pending.includes(request)) return;
          pending = pending.filter(one => one !== request);
          if (world.late() && !world.offline) {arrive();log.push(`${number}: too late ${what}`);}
        });
      });
      const wait = (ms: number) => new Promise<void>(go => {timers.push({at: now + ms, window: number, go});});
      const made: Window = {number, open: true, taken, seen: new Set(service.fields().map(({id}) => id)), state: () => made.imports.getSnapshot(),
        imports: createImports({workspace: async () => workspace(), onFields: () => {made.seen = new Set(service.fields().map(({id}) => id));}, plan, send, wait, claims, way: sending.by === "storage" ? toStorage(put, () => now) : toApi})};
      windows.push(made);
      return made;
    },
    /** The window is closed: what it had under way ends, and the locks that it held do. */
    close(window: Window) {
      window.open = false;window.imports.dispose();
      for (const [id, by] of holders) if (by === window.number) holders.delete(id);
      pending = pending.filter(one => one.window !== window.number);timers = timers.filter(one => one.window !== window.number);
    },
    /** The page is loaded again, in the same tab. */
    reload(window: Window): Window {const taken = new Set(window.taken);world.close(window);return world.window(undefined, taken);},
    /** A file to choose. */
    file(path: string, content: string, modified = 1): File {
      const own = new File([content], path.split("/").at(-1)!, {lastModified: modified}), slice = own.slice.bind(own);
      if (path.includes("/")) Object.defineProperty(own, "webkitRelativePath", {value: path});
      own.slice = (start, end) => {
        const part = slice(start, end);
        part.arrayBuffer = () => new Promise<ArrayBuffer>((resolve, reject) => {
          pending.push({what: `${path} from ${start}`, window: 0, kind: "file", go: () => {if (world.unreadable.has(path)) reject(new DOMException("", "NotReadableError"));else resolve(new TextEncoder().encode(content).slice(start, end).buffer);}});
        });
        return part;
      };
      return own;
    },
  };
  const holders = new Map<string, number>();
  return world;
}
export type World = ReturnType<typeof createWorld>;
