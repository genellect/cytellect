/**
 * How the bytes of a chosen file get to the service (imports.ts says which file comes when, and what a failure means): on a PC in
 * pieces to the API, in the Web service straight to its storage, at addresses that the API gives (docs/web.md).
 */
import {ApiError, UNREACHABLE_CODE} from "../api";
import type {components} from "../generated";
import {blocksOf} from "./file-content";

type Schemas = components["schemas"];
type Addresses = Schemas["FileAddresses"];
type Received = Schemas["ReceivedView"];

export const TRIES = 5;
/** The browser could not read a file from the disk: moved, renamed, changed, or kept in the cloud only. */
export class Unreadable extends Error {}
/** The storage of the Web service cannot be reached, though the API answers. */
const STORAGE_UNREACHABLE = "upload_storage_unreachable";
export const codeOf = (error: unknown) => error instanceof Unreadable ? "unreadable" : error instanceof ApiError ? error.code : "import_failed";
/** No answer, or none for now: the service may answer when it is asked again. */
export const away = (error: unknown) => error instanceof ApiError && ([UNREACHABLE_CODE, STORAGE_UNREACHABLE].includes(error.code) || error.status === 429 || error.status >= 502);
/** The file was taken out of the import, here or in another window. */
export const out = (error: unknown) => codeOf(error) === "import_file_not_found";
/** What ends the sending of all files, and not of one. */
export const ofAll = (error: unknown) => away(error) || error instanceof ApiError && [401, 403, 404].includes(error.status) && !out(error);
/** What is under way is waited for only until it is stopped, whether it can be stopped or not. */
export const within = <T>(work: Promise<T>, signal: AbortSignal) => new Promise<T>((resolve, reject) => {
  const stop = () => reject(signal.reason);
  if (signal.aborted) stop();else signal.addEventListener("abort", stop, {once: true});
  work.then(resolve, reject).finally(() => signal.removeEventListener("abort", stop));
});

/** What a way needs for the files of one import, until `signal` ends them. */
export interface Transfer {
  /** The address of the import at the API, and how long its pieces are. */
  place: string; pieceBytes: number; signal: AbortSignal;
  /** Asks the API, again when no answer comes. */
  ask: <T>(path: string, options: RequestInit) => Promise<T>;
  wait: (ms: number) => Promise<void>;
}
/** Carries the next piece of a file of which `at` bytes are there. Answers how much of it is there then. */
export type Carry = (number: number, file: File, at: number) => Promise<number>;
/** `files`: how many are under way at once. */
export interface FileWay {readonly files: number; readonly open: (transfer: Transfer) => Carry}

export async function read(file: File, from: number, to: number, signal: AbortSignal): Promise<ArrayBuffer> {
  const part = file.slice(from, Math.min(file.size, to));
  let content: ArrayBuffer;
  try {content = await within(part.arrayBuffer(), signal);} catch (error) {throw signal.aborted ? error : new Unreadable();}
  if (content.byteLength < part.size) throw new Unreadable();
  return content;
}

const AT_ONCE = 4;
export const toApi: FileWay = {files: AT_ONCE, open: ({place, pieceBytes, signal, ask}) => async (number, file, at) => {
  const body = await read(file, at, at + pieceBytes, signal);
  return (await ask<Received>(`${place}/files/${number}?offset=${at}`, {method: "PUT", body, headers: {"Content-Type": "application/octet-stream"}})).received;
}};

/** Puts bytes at an address of the storage. Answers the status, or null when the browser gets none that it can read. */
export type Put = (url: string, body: ArrayBuffer, headers: Record<string, string>, signal: AbortSignal) => Promise<number | null>;
/** The storage is not told who asks: the address is all that it wants. */
const put: Put = async (url, body, headers, signal) => {
  try {return (await fetch(url, {method: "PUT", body, headers, signal, credentials: "omit", referrerPolicy: "no-referrer"})).status;}
  catch (error) {if (signal.aborted) throw error;return null;}
};

/** Lets so many go on at once; the others wait for their turn. */
function gate(free: number) {
  const waiting: Array<() => void> = [];
  return async <T>(work: () => Promise<T>): Promise<T> => {
    if (free) free--;else await new Promise<void>(go => {waiting.push(go);});
    try {return await work();} finally {const next = waiting.shift();if (next) next();else free++;}
  };
}
/** Asks for many files in one request: those that turn up while the one before is answered go together. */
function gathered<T>(ask: (numbers: number[]) => Promise<T[]>) {
  let waiting: Array<{number: number; resolve: (answer: T) => void; reject: (error: unknown) => void}> = [], asking = false;
  async function answer(these: typeof waiting) {
    try {const answers = await ask(these.map(({number}) => number));these.forEach(({resolve}, at) => resolve(answers[at]));}
    catch (error) {
      // What is wrong with one of them, as when it was taken out of the import meanwhile, is no reason for the others.
      if (these.length > 1 && error instanceof ApiError && !ofAll(error)) await Promise.all(these.map(one => answer([one])));
      else for (const {reject} of these) reject(error);
    }
  }
  async function go() {
    asking = true;await Promise.resolve();
    while (waiting.length) {const these = waiting;waiting = [];await answer(these);}
    asking = false;
  }
  return (number: number) => new Promise<T>((resolve, reject) => {waiting.push({number, resolve, reject});if (!asking) void go();});
}

/** For how long an address is used after its answer came. The storage takes it for 15 minutes; the clock of this computer may be wrong, so
 * the time that the answer names is not compared with it. */
const GOOD_MS = 14 * 60_000;
/** `files`: more than send at once, so that the line is not idle while addresses are asked for and arrivals are told. */
export const toStorage = (send: Put = put, now = () => performance.now()): FileWay => ({files: 4 * AT_ONCE, open: ({place, signal, ask, wait}) => {
  const json = (numbers: number[]): RequestInit => ({method: "POST", body: JSON.stringify({numbers})}), turn = gate(AT_ONCE), given = new Map<number, Addresses & {came: number}>();
  const addresses = gathered<Addresses>(numbers => ask(`${place}/addresses`, json(numbers))), arrived = gathered<Received>(numbers => ask(`${place}/arrived`, {method: "POST", body: JSON.stringify({numbers, contents: numbers.map(number => contents.get(number) ?? null)})}));
  /** The hashes of what was read of each file, and what those hold that are sent: the service keeps it, and knows them by it later. */
  const hashes = new Map<number, ReturnType<typeof blocksOf>>(), contents = new Map<number, string | null>();
  const hashesOf = (number: number) => {const known = hashes.get(number) ?? blocksOf();hashes.set(number, known);return known;};
  const asked = async (number: number) => ({...await addresses(number), came: now()}), short = new Map<number, number>();
  /** How many pieces the storage has taken, of all files. */
  let taken = 0;
  /** Only what the service has noted is there. It says less when the storage did not put the parts together just now, or has lost one:
   * then the file goes on after a moment, with what is missing. */
  async function told(number: number, file: File): Promise<number> {
    // It has come. Where it cannot be read once more only for this, nothing is said of what it holds.
    if (!contents.get(number)) contents.set(number, await within(hashesOf(number).content(file.size, (from, to) => read(file, from, to, signal)), signal).catch(error => {if (signal.aborted) throw error;return null;}));
    hashes.delete(number);
    const {received} = await arrived(number), times = short.get(number) ?? 0;
    if (received < file.size) {short.set(number, times + 1);await within(wait(1000 * 2 ** Math.min(times, TRIES - 1)), signal);}
    return received;
  }
  return async (number, file) => {
    for (let failed = 0, before = 0; ;) {
      let known = given.get(number) ?? await asked(number), status: number | null = null;
      if (known.parts.length) await turn(async () => {
        signal.throwIfAborted();
        // On a slow line the turn, or the next part of a large file, comes after minutes.
        if (now() - known.came > GOOD_MS) known = await asked(number);
        const [part] = known.parts;
        if (!part) return;
        const content = await read(file, part.offset, part.offset + part.bytes, signal);
        await hashesOf(number).take(content, part.offset, file.size);
        status = await within(send(part.url, content, part.headers, signal), signal);
      });
      const [part, ...parts] = known.parts;
      if (!part) {given.delete(number);return told(number, file);}
      if (status !== null && status < 300) {
        taken++;
        const received = known.received + part.bytes;
        // Without an address left, the service is asked: it gives the next ones, or notes that the file is there.
        if (parts.length) given.set(number, {...known, received, parts});else given.delete(number);
        return received < file.size ? received : told(number, file);
      }
      // The address was too old, the answer was lost, or it had come before (412): the browser often cannot tell. The service says what is
      // missing, and gives new addresses. Only what fails again has to wait.
      given.delete(number);
      if (!failed) before = taken;
      // Where others got through meanwhile, it is this file alone that does not.
      if (failed === TRIES) throw taken > before ? new ApiError("import_failed", 409) : new ApiError(STORAGE_UNREACHABLE, 0);
      if (failed++) await within(wait(1000 * 2 ** (failed - 2)), signal);
    }
  };
}});
