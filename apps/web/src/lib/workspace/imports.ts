/**
 * The images on their way into a workspace (docs/drafts/open-any-image/plan.md). Every file that may hold a picture is sent as it is:
 * the service finds the pictures inside, and new images appear one by one. What gave no picture comes back with its reason and what
 * helps, in the service's words.
 *
 * The files of one choice are one import, and what goes on with it is one state, its `stage`. One walk takes an import from step to
 * step. Each step looks at what is left to do and at what the service says of the import, and the service always wins over what this
 * page believed. A file that cannot be sent stays behind with its reason and holds nothing up; whatever broke off goes on from what the
 * service has.
 */
import {ApiError, CLOUD_MODE, request} from "../api";
import {WAITING_MESSAGES, waitingInFull} from "../cloud-messages";
import type {components} from "../generated";
import {HELD_POLL_MS} from "./api-adapter";
import {intakePath} from "./dropped-files";
import {away, codeOf, ofAll, out, read, toApi, toStorage, TRIES, within, type Carry, type FileWay} from "./file-ways";
import {browserClaims, type Claims} from "./import-claims";
import {blocksOf} from "./file-content";
import {laterPlan, namedBy} from "./later-plan";
import {surelyNoImage} from "./not-images";

export type ImportView = components["schemas"]["ImportView"];
export type ImportPlan = components["schemas"]["ImportPlan"];
type FileView = components["schemas"]["ImportFileView"] & {modified?: number | null};
type Announced = components["schemas"]["ImportFile"] & {modified?: number | null};
type ReadingChange = components["schemas"]["ReadingChange"];
type Arrangement = components["schemas"]["ImportArrangement"];
type Send = <T>(path: string, options?: RequestInit) => Promise<T>;

export type Stage =
  /** This page sends its files. */
  | "sending"
  /** The service takes the pictures out of them. */
  | "reading"
  /** The researcher stopped it, and the service is being told. */
  | "stopping"
  /** Another window takes care of it. */
  | "elsewhere"
  /** Files are missing, and whether another window sends them is being looked at. */
  | "unclear"
  /** Files are missing that nobody sends and this page does not have: the researcher chooses them, or it is read without them. */
  | "waiting"
  /** It broke off or was stopped, and can go on from there. */
  | "stopped"
  /** Nothing is left to do. */
  | "done";

export interface UnderWay {
  /** Files that are chosen again are compared with those that are there; the others travel; then the pictures are taken out of them. */
  phase: "comparing" | "sending" | "reading";
  /** Files of how many. */
  done: number; of: number;
  /** How much of the files has arrived, while they travel. */
  bytes?: {done: number; of: number};
  /** The file that is read at this moment. */
  now: string | null;
  /** Why the Web service holds the reading back, which can be for days: nobody has to wait for it. */
  waiting?: ImportView["waiting"];
}
/** An import as the screen shows it. */
export interface ImportItem {
  /** Given by the page that began it (`client_import_id`): it has a name before the service has answered. */
  readonly key: string;
  readonly stage: Stage;
  /** As the service has it; null until it has answered, and when nothing of the choice was sent. */
  readonly view: ImportView | null;
  /** The code of what broke it off, such as `api_unreachable`; empty when the researcher stopped it, or nothing did. */
  readonly error: string;
  /** Files, and folders of a drop, that this page could not send. `why`: `unreadable` when the browser could not open one, else the code of the service. */
  readonly failed: ReadonlyArray<{readonly path: string; readonly why: string; /** In the import; none when it was not even announced. */ readonly number?: number}>;
  /** Files that are surely no images: they were not sent. */
  readonly left: readonly string[];
  /** Files that did not arrive whole, of an import that did not come to its end. */
  readonly missing: readonly string[];
  /** This page has files that the service lacks: they can be sent once more. */
  readonly holds: boolean;
  /** Another window brings these images and prepares them. */
  readonly theirs: boolean;
}
export interface ImportsState {
  /** The imports of the open workspace. */
  items: readonly ImportItem[];
  views: readonly ImportView[];
  /** What this page has under way; null when nothing is. */
  under: UnderWay | null;
  /** What another window has under way. */
  elsewhere: UnderWay | null;
  /** What this page still has under way for a workspace that was left: it goes on. */
  apart: UnderWay | null;
  /** The images that this page brought since the workspace was opened. */
  arrived: readonly string[];
  /** The files of the images that are still to come, as far as their names tell: one list for each. */
  promised: ReadonlyArray<readonly string[]>;
  /** The code of what broke off and does not go on by itself. */
  error: string;
}
export interface ImportsOptions {
  /** The workspace of the images, made when there is none yet. */
  workspace: (title?: string) => Promise<string>;
  /** The images of the open workspace are others now: new ones came, or took the place of the ones before. */
  onFields: () => void;
  /** Which files are one field, read from their names. */
  plan?: (paths: readonly string[]) => ImportPlan;
  send?: Send;
  wait?: (ms: number) => Promise<void>;
  claims?: Claims;
  /** How the bytes of the files get to the service. */
  way?: FileWay;
}
export type Imports = ReturnType<typeof createImports>;

const LARGE = 200 * 1024 ** 2;
/** Why a reading is held back, in the words of every other job that is, and how far it is; empty when it is not. `whole`: with what goes on
 * then, and when. Files that are all read already are read once more, in another way: their number would say that it is over. */
export const heldImport = (own: UnderWay | null, {what = "画像の読み取り", whole = false}: {what?: string; whole?: boolean} = {}): string => {
  const why = own?.waiting ? WAITING_MESSAGES[own.waiting] : undefined;
  return !own || !why ? "" : `${whole ? waitingInFull(why) : `${why} · `}${what}${own.done < own.of ? `：${own.done} / ${own.of}` : ""}`;
};
const STEPS = {comparing: "届いたファイルと照合中", sending: "ファイルを取り込み中", reading: "画像を読み取り中"};
/** What is under way, and how many of the files are through. */
export const imagesUnderWay = ({under}: Pick<ImportsState, "under">): {step: string; done: number; of: number} | null =>
  under && {step: (under.waiting && WAITING_MESSAGES[under.waiting]) || STEPS[under.phase], done: under.done, of: under.of};
/** What is under way, in one line; empty when nothing is. Where the files are large, their number alone would stand still. */
export const underWay = ({under}: Pick<ImportsState, "under">): string => {
  if (!under) return "";
  const held = heldImport(under);
  if (held) return held;
  const share = under.bytes && under.bytes.of >= LARGE ? `（${Math.floor(100 * under.bytes.done / under.bytes.of)}%）` : "";
  return `${STEPS[under.phase]}：${under.done} / ${under.of}${share}`;
};

/** The folder that was chosen: a new analysis is called like it. */
export const folderOf = (paths: readonly string[]): string | undefined => {
  const first = new Set(paths.map(path => path.includes("/") ? path.split("/")[0].trim().slice(0, 100) : ""));
  return first.size === 1 ? [...first][0] || undefined : undefined;
};

/** What images are usually called. It only foretells what is still to come: no file is judged by it. */
const IMAGE = /\.(?:tiff?|czi|nd2|lif|lsm|oib|oif|oir|vsi|stk|ims|zvi|dv|mrxs|ndpi|svs|qptiff|scn|png|jpe?g|bmp|gif)$/i;
/** The images that the names promise: those of the plan of which a file is there, and every other file that is called like one. */
function imagesOf(paths: readonly string[], plan: ImportPlan): string[][] {
  const named = namedBy(plan), there = new Set(paths);
  return [...(plan.fields ?? []).map(({files}) => files.map(({path}) => path)).filter(own => own.some(path => there.has(path))), ...paths.filter(path => !named.has(path) && IMAGE.test(path)).map(path => [path])];
}

type Asks = (signal: AbortSignal) => Promise<ImportView | ImportView[]>;
/** A change of what is read or used, which the researcher can stop: `former` has the service take it back, and names the jobs that were
 * to read it and had not begun (`unread`). `earlier`: those whose reading was held back when this one was asked for. */
interface Change {former: (signal: AbortSignal, unread: string[]) => ReturnType<Asks>; all: Own[]; stopped: boolean; unread: string[]; earlier: Change[]}
/** An import with all that this page knows of it. */
interface Own {
  readonly key: string;
  /** Null until the workspace of its files is made. */
  workspace: string | null;
  stage: Stage; error: string; view: ImportView | null; theirs: boolean;
  /** By the number of each file in the import: what this page can send, how the import calls it, and how much of it the service has. */
  files: Map<number, File>; known: Map<number, {path: string; bytes: number}>; there: Map<number, number>;
  /** What is left to do: files that the import is given, files to be sent, a look at what the service has, a reading. */
  given: File[]; todo: Set<number>; again: boolean; read: boolean;
  /** Which files of the import the given ones are, where that was found out already. */
  means: Map<File, FileView>;
  /** Given ones that a stop came before, while they were compared: the service has not heard of them. */
  paused: File[];
  /** How many of the chosen files are compared with those that are there, where that takes a while. */
  compared: {done: number; of: number} | null;
  /** Which of its files are one image, by their names. Null when it was not this page that said so. `replan`: the service is still to
   * hear of it. */
  plan: ImportPlan | null; replan: boolean;
  /** The service may have it, though its answer did not come; it was read to its end once. */
  asked: boolean; finished: boolean;
  failed: Map<number, {path: string; why: string}>; left: string[]; arrived: string[]; images: string[][];
  /** What the browser could not even open to announce it. */
  unopened: string[];
  change: Change | null;
  /** The one walk that takes it on, and what ends that; the stop that the service is being told of. */
  walk: Promise<void> | null; stop: AbortController; ending: Promise<void> | null;
  /** How often its reading was looked at, and how many looks it may still seem that nobody sends its files. */
  looks: number; patience: number;
  /** This page began to send its files before it was loaded again: what it sent last may still come. */
  remains: boolean;
  named?: (key: string) => void;
}

const LOOK_MS = 3000;
/** So much of the files that may be there already is compared before the others: where none of them is, the choice has nothing to do with
 * the import. */
const FIRST_COMPARED = 1024 ** 3;
const ended = ({state}: ImportView) => state === "done" || state === "failed" || state === "cancelled";
const pause = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms));
/** Two files are one only when all of this agrees: uncompressed images of a camera all have the same size. */
const same = (a: Announced | FileView, b: Announced) => a.path === b.path && a.bytes === b.bytes && a.modified === b.modified;
const signOf = ({path, bytes, modified}: Announced | FileView) => JSON.stringify([path, bytes, modified]);
const asked = (file: File): Announced => ({path: intakePath(file), bytes: file.size, modified: file.lastModified});
const nameOf = (path: string) => path.slice(path.lastIndexOf("/") + 1);
/** (As `Map.groupBy`, which browsers have only since 2023 and 2024.) */
const grouped = <T, K>(all: readonly T[], key: (one: T) => K) => {
  const groups = new Map<K, T[]>();
  for (const one of all) {const group = groups.get(key(one));if (group) group.push(one);else groups.set(key(one), [one]);}
  return groups;
};
const folderAbove = (path: string) => path.slice(0, path.lastIndexOf("/") + 1);
const sum = (values: Iterable<number>) => {let all = 0;for (const value of values) all += value;return all;};
const base = (workspace: string, id?: string) => `/v1/workspaces/${workspace}/imports${id ? `/${id}` : ""}`;
const json = (body: unknown, method = "POST"): RequestInit => ({method, body: JSON.stringify(body)});
const holds = ({files, there, paused}: Own) => paused.length > 0 || [...files].some(([number, file]) => (there.get(number) ?? 0) < file.size);
/** All files have arrived, as far as this page knows. */
const complete = ({known, there}: Own) => known.size > 0 && [...known].every(([number, {bytes}]) => (there.get(number) ?? 0) >= bytes);
/** The files that gave no image, though they had arrived. */
const imageless = (view: ImportView | null) => view?.without_picture.flatMap(({why, files}) => why === "not_received" ? [] : files) ?? [];
/** The files that had not arrived when the import was read. */
const unread = (view: ImportView | null) => new Set(view?.without_picture.flatMap(({why, files}) => why === "not_received" ? files : []));
/** Files are missing that nobody sends now. */
const lacks = ({view, stage}: Own) => !!view && ["unclear", "waiting", "stopped", "done"].includes(stage) && (view.state === "receiving" || unread(view).size > 0);
/** Where an import stands when nothing is left to do for this page. */
const rest = (own: Own): Stage => own.paused.length ? "stopped" : !own.view || own.view.state === "done" || own.view.state === "failed" ? "done" : own.view.state === "receiving" && !holds(own) && !complete(own) ? "waiting" : "stopped";
const EMPTY: ImportsState = {items: [], views: [], under: null, elsewhere: null, apart: null, arrived: [], promised: [], error: ""};

export function createImports({workspace, onFields, plan = () => ({fields: []}), send = request, wait = pause, claims = browserClaims(), way = CLOUD_MODE ? toStorage() : toApi}: ImportsOptions) {
  /** The imports of all workspaces that this page has something to do with: one that is sent goes on when another workspace is opened. */
  let owns: Own[] = [], opened: string | null = null, listed = true, trouble = "", leaving = new AbortController(), state = EMPTY;
  /** How often the researcher has stopped what was under way. */
  let stops = 0;
  const listeners = new Set<() => void>();
  const here = () => owns.filter(own => own.workspace === opened), find = (key: string) => owns.find(own => own.key === key || own.view?.id === key);
  const make = (key: string, workspaceId: string | null, view: ImportView | null = null): Own => ({key, workspace: workspaceId, stage: "done", error: "", view, theirs: false, files: new Map(), known: new Map(), there: new Map(), given: [], means: new Map(), paused: [], compared: null, todo: new Set(),
    again: false, read: false, plan: null, replan: false, asked: !!view, finished: view?.state === "done", failed: new Map(), left: [], arrived: [], images: [], unopened: [], change: null, walk: null, stop: new AbortController(), ending: null, remains: !!view && claims.before(view.id), looks: 0, patience: 1});

  function progressOf(own: Own): UnderWay {
    const {view, files, known, there} = own;
    if (own.stage === "sending" && own.compared) return {phase: "comparing", ...own.compared, now: null};
    if (own.stage === "sending") {
      const of = files.size + own.given.length;
      return {phase: "sending", done: view ? of - own.todo.size - own.given.length : 0, of, bytes: {done: sum([...files.keys()].map(number => there.get(number) ?? 0)), of: sum([...files.values()].map(({size}) => size))}, now: null};
    }
    if (view?.state === "receiving") return {phase: "sending", done: [...known].filter(([number, {bytes}]) => (there.get(number) ?? 0) >= bytes).length, of: view.progress.files, now: null};
    return {phase: "reading", done: view?.progress.read ?? 0, of: view?.progress.files ?? 0, now: view?.progress.now ?? null, waiting: view?.waiting};
  }
  function together(all: readonly UnderWay[]): UnderWay | null {
    // Of those that are held back, the ones that are only to be read in another way have nothing to count.
    const sending = all.filter(({phase}) => phase === "sending"), unread = all.every(({waiting}) => waiting) ? all.filter(({done, of}) => done < of) : [], comparing = all.filter(({phase}) => phase === "comparing"), own = sending.length ? sending : comparing.length ? comparing : unread.length ? unread : all, total = (of: (one: UnderWay) => number) => sum(own.map(of));
    if (!own.length) return null;
    return {phase: own[0].phase, done: total(({done}) => done), of: total(({of}) => of), now: own.find(({now}) => now)?.now ?? null, ...(own.every(({waiting}) => waiting) ? {waiting: own[0].waiting} : {}),
      ...(own.some(({bytes}) => bytes) ? {bytes: {done: total(({bytes}) => bytes?.done ?? 0), of: total(({bytes}) => bytes?.of ?? 0)}} : {})};
  }
  const active = ({stage}: Own) => stage === "sending" || stage === "reading";
  function publish() {
    const shown = here(), views = shown.flatMap(({view}) => view ?? []);
    state = {
      items: shown.map((own): ImportItem => ({key: own.key, stage: own.stage, view: own.view, error: own.error, failed: [...[...own.failed].map(([number, one]) => ({...one, number})), ...own.unopened.map(path => ({path, why: "unreadable"}))], left: [...own.left],
        missing: own.stage === "waiting" || own.stage === "stopped" ? [...own.known].flatMap(([number, {path, bytes}]) => (own.there.get(number) ?? 0) < bytes ? [path] : []).concat(own.paused.map(intakePath)) : [], holds: holds(own), theirs: own.theirs})), views,
      under: together(shown.filter(active).map(progressOf)), elsewhere: together(shown.filter(({stage}) => stage === "elsewhere").map(progressOf)),
      apart: together(owns.filter(own => active(own) && !shown.includes(own)).map(progressOf)),
      arrived: shown.flatMap(({arrived}) => arrived),
      promised: shown.filter(active).flatMap(({images, view}) => {const there = new Set(view?.fields.map(({path}) => path));return images.filter(paths => !paths.some(path => there.has(path)));}),
      error: trouble || (shown.find(({stage, error}) => stage === "stopped" && error)?.error ?? ""),
    };
    for (const listener of listeners) listener();
  }
  /** The one place that changes what goes on with an import. */
  function enter(own: Own, stage: Stage, error = "") {own.stage = stage;own.error = error;publish();}
  /** They are listed as the service has them; one that it does not have yet comes last. */
  const inOrder = () => {owns.sort((one, other) => (one.view?.created ?? Infinity) - (other.view?.created ?? Infinity) || 0);};
  function remove(own: Own) {owns = owns.filter(one => one !== own);publish();}
  /** An import as the service has it now. The screen is told when its images are others than before. */
  function keep(own: Own, view: ImportView) {
    const had = new Set(own.view?.fields.map(({field_id}) => field_id)), has = new Set(view.fields.map(({field_id}) => field_id)), fresh = [...has].filter(id => !had.has(id));
    own.view = view;
    if (view.state === "done") {
      own.finished = true;
      // What it does not lack any more has arrived, whoever sent it.
      const lacking = unread(view);
      for (const [number, {path, bytes}] of own.known) if (!lacking.has(path)) {own.there.set(number, bytes);own.failed.delete(number);}
    }
    if (!own.theirs) own.arrived.push(...fresh);
    publish();
    if (own.workspace === opened && (fresh.length || [...had].some(id => !has.has(id)))) onFields();
  }

  /** Asks again when no answer comes: a computer that sleeps or a network that ends for a moment loses nothing. */
  async function ask<T>(path: string, signal: AbortSignal, options: RequestInit = {}): Promise<T> {
    for (let turn = 1; ; turn++) {
      signal.throwIfAborted();
      try {return await within(send<T>(path, {...options, signal}), signal);}
      catch (error) {
        if (signal.aborted || !away(error) || turn === TRIES) throw error;
        await within(wait(1000 * 2 ** (turn - 1)), signal);
      }
    }
  }
  const place = (own: Own) => base(own.workspace!, own.view!.id);
  /** The import has this file no more. */
  function without(own: Own, number: number) {for (const held of [own.files, own.known, own.there, own.todo, own.failed]) held.delete(number);}
  /** Takes a file out of the import. */
  async function leaveOut(own: Own, number: number, signal: AbortSignal) {
    let view: ImportView | null = null;
    try {view = await ask<ImportView>(`${place(own)}/files/${number}`, signal, {method: "DELETE"});}
    catch (error) {if (!out(error)) throw error;}
    without(own, number);
    if (view) keep(own, view);else await look(own, signal);
  }
  /** What the service has of each file. */
  async function filesOf(own: Own, signal: AbortSignal): Promise<FileView[]> {
    const kept = await ask<FileView[]>(`${place(own)}/files`, signal);
    for (const number of [...own.known.keys()]) if (!kept.some(one => one.number === number)) without(own, number);
    for (const {number, path, bytes, received} of kept) {own.there.set(number, received);own.known.set(number, {path, bytes});if (received >= bytes) own.failed.delete(number);}
    return kept;
  }
  /** Arranges an import anew, as this window sees it. When another one has changed it meanwhile, it is looked at, and asked for again:
   * `what` says it anew each time. */
  async function arrange(own: Own, what: () => Omit<Arrangement, "version">, signal: AbortSignal): Promise<ImportView> {
    for (let turn = 1; ; turn++) {
      try {return await ask<ImportView>(`${place(own)}/arrangement`, signal, json({version: own.view!.version, ...what()} satisfies Arrangement, "PUT"));}
      catch (error) {
        if (codeOf(error) !== "import_arrangement_changed" || turn === TRIES) throw error;
        keep(own, await ask<ImportView>(place(own), signal));
      }
    }
  }
  /** How the import stands. Of one that is being read only the images that are new are asked for. */
  async function look(own: Own, signal: AbortSignal) {
    const known = own.view!.state === "receiving" ? [] : own.view!.fields;
    let view = await ask<ImportView>(`${place(own)}${known.length ? `?fields_from=${known.length}` : ""}`, signal);
    // Images that were read in another way take the place of the ones before when all of them are there.
    if (known.length) view = ended(view) || view.state === "receiving" ? await ask<ImportView>(place(own), signal) : {...view, fields: [...known, ...view.fields]};
    keep(own, view);
    for (const other of owns) if (other !== own && other.workspace === own.workspace && outdated(other, own)) void lookAgain(other, own).catch(() => {/* it is seen when the imports are listed again */});
  }
  /** An image that holds more takes the place of one of another import, and leaves it again when that one is used all the same. Whether an
   * import still says otherwise than the one that was just looked at. */
  function outdated({view}: Own, {view: newer}: Own): boolean {
    const there = new Set(newer?.fields.map(({field_id}) => field_id)), left = new Set(newer?.fields.flatMap(({replaces}) => replaces ?? []));
    return !!view?.fields.some(({field_id, replaces}) => left.has(field_id) || replaces?.some(id => there.has(id)));
  }
  /** What is under way with an import ends before it is looked at for the sake of another one. */
  async function lookAgain(own: Own, newer: Own) {
    const {signal} = leaving;
    while (own.walk || own.ending) await (own.ending ?? own.walk);
    if (!owns.includes(own) || !outdated(own, newer)) return;
    const view = await ask<ImportView>(place(own), signal);
    if (own.walk || own.ending) return lookAgain(own, newer);
    if (owns.includes(own)) keep(own, view);
  }

  /** Sends one file in pieces from where the service has it. */
  async function sendFile(own: Own, number: number, carry: Carry, signal: AbortSignal) {
    const file = own.files.get(number)!;
    let at = own.there.get(number) ?? 0, missed = 0;
    do {
      let received = at;
      try {received = await carry(number, file, at);}
      catch (error) {
        if (codeOf(error) !== "import_piece_missing") throw error;
        // The service has less than this page believed: what it has is what counts.
        received = (await filesOf(own, signal)).find(one => one.number === number)?.received ?? 0;
      }
      if (received <= at && file.size && ++missed === TRIES) throw new ApiError("import_piece_missing", 409);
      at = received;own.there.set(number, at);publish();
    } while (at < file.size);
  }
  /** Sends what is left, a few files at once. A file that cannot be sent ends alone; only what concerns all of them ends the others. */
  async function sendAll(own: Own, signal: AbortSignal) {
    const broken = new AbortController(), stop = () => broken.abort(signal.reason);
    let cause: unknown = null;
    signal.addEventListener("abort", stop, {once: true});
    void claims.take(own.view!.id);
    own.theirs = false;enter(own, "sending");
    // Small ones first: many images are there soon, and one that finds no room ends when the others have arrived.
    const waiting = [...own.todo].sort((one, other) => (own.files.get(one)?.size ?? 0) - (own.files.get(other)?.size ?? 0));
    const carry = way.open({place: place(own), pieceBytes: own.view!.piece_bytes, signal: broken.signal, ask: (path, options) => ask(path, broken.signal, options), wait});
    await Promise.all(Array.from({length: way.files}, async () => {
      for (let number = waiting.shift(); number !== undefined && !broken.signal.aborted; number = waiting.shift()) {
        // (One may be taken out before its turn, or while it is sent: then it is not missed.)
        if (!own.files.has(number)) continue;
        try {await sendFile(own, number, carry, broken.signal);}
        catch (error) {
          if (broken.signal.aborted) return;
          if (ofAll(error)) {cause = error;broken.abort();return;}
          const file = own.known.get(number);
          if (file && !out(error)) own.failed.set(number, {path: file.path, why: codeOf(error)});else without(own, number);
        }
        own.todo.delete(number);publish();
      }
    })).finally(() => signal.removeEventListener("abort", stop));
    signal.throwIfAborted();
    if (cause) throw cause;
  }

  const contents = new WeakMap<File, Promise<string | null>>();
  /** What a chosen file holds; null where the browser cannot tell. It is read once for all imports. */
  function contentOf(file: File, signal: AbortSignal): Promise<string | null> {
    const known = contents.get(file) ?? blocksOf().content(file.size, (from, to) => read(file, from, to, leaving.signal)).catch(() => null);
    contents.set(file, known);
    return within(known, signal);
  }
  /** Compares chosen files with those that are there: which of these hold the same. `by`: the import that shows how far it is. */
  async function alikeIn(other: Own, by: Own, files: readonly File[], signs: (file: File) => FileView | undefined, signal: AbortSignal): Promise<Map<File, number[]>> {
    const found = new Map<File, number[]>(), long = sum(files.map(({size}) => size)) >= LARGE, known: Array<{file: File; bytes: number; content: string; number: number | null}> = [];
    try {
      for (const [done, file] of files.entries()) {
        if (long) {by.compared = {done, of: files.length};publish();}
        const content = await contentOf(file, signal), sign = signs(file);
        if (content) known.push({file, bytes: file.size, content, number: sign?.number ?? null});else if (sign) found.set(file, [sign.number]);
      }
      for (let at = 0; at < known.length; at += 1000) {
        const some = known.slice(at, at + 1000), numbers = await ask<number[][]>(`${place(other)}/files/known`, signal, json({files: some.map(({bytes, content, number}) => ({bytes, content, number}))}));
        some.forEach(({file}, index) => {if (numbers[index].length) found.set(file, numbers[index]);});
      }
    } finally {if (long) {by.compared = null;publish();}}
    return found;
  }
  /** Which files of an import the chosen ones are. One that is there is known by what it holds: under another name it is the same file, and
   * with one other byte it is another one. Of one that is missing nobody knows what it holds. All images of an experiment have one size, two
   * folders one name for each, and empty channels one content: so where a chosen file may be the missing one as well as one that is there,
   * or that of another folder, its folder decides, which is known by its other files. Where that is not known either, it is none of them and
   * is sent as a new one: an image that comes twice is seen, one in the place of another is not. `given`: the researcher gave the files to
   * this import, and perhaps without their folder. */
  async function recognise(other: Own, chosen: readonly File[], signal: AbortSignal, by: Own, given = false): Promise<Map<File, FileView>> {
    const kept = await filesOf(other, signal), bySign = new Map(kept.map(one => [signOf(one), one])), signs = new Map(chosen.map(file => [file, signOf(asked(file))])), signed = (file: File) => bySign.get(signs.get(file)!), found = new Map<File, FileView>();
    const whole = ({bytes, received}: FileView) => received >= bytes, there = kept.filter(whole), sizes = new Set(there.flatMap(({bytes}) => bytes || [])), called = grouped(there, ({path}) => nameOf(path));
    for (const file of chosen) {const one = signed(file);if (one && (!one.bytes || !whole(one))) found.set(file, one);}
    const likely = (file: File) => signed(file) ? 0 : called.has(nameOf(intakePath(file))) ? 1 : 2, alike = chosen.filter(file => sizes.has(file.size) && !found.has(file)).sort((one, two) => likely(one) - likely(two));
    let rest = FIRST_COMPARED;
    const later = alike.findIndex(({size}, at) => (rest -= size) < 0 && at > 0), first = later < 0 ? alike.length : later;
    const holds = await alikeIn(other, by, alike.slice(0, first), signed, signal);
    if (first < alike.length && holds.size) for (const [file, numbers] of await alikeIn(other, by, alike.slice(first), signed, signal)) holds.set(file, numbers);

    const byNumber = new Map(kept.map(one => [one.number, one])), same = new Map([...holds].map(([file, numbers]) => [file, numbers.flatMap(number => byNumber.get(number) ?? [])]));
    const missing = grouped(kept.filter(one => !whole(one)), ({path, bytes}) => JSON.stringify([nameOf(path), bytes])), lacking = new Set([...missing.values()].flatMap(all => all.map(({bytes}) => bytes)));
    const from = (file: File) => folderAbove(intakePath(file)), named = (file: File) => nameOf(intakePath(file)), mayBe = (file: File) => missing.get(JSON.stringify([named(file), file.size])) ?? [];
    /** 「KO copy」 and 「backup/KO」 are called like 「KO」. */
    const last = (folder: string) => nameOf(folder.slice(0, -1)), akin = (folder: string, to: string) => folder === to || !!to && last(folder).includes(last(to));
    /** Which folder of the import a chosen folder is: a file that is there once speaks for its folder, and another one under the name of one
     * that is there speaks against it. `sure`: those of the first kind that cannot be a missing one. */
    const speaks = new Map<string, Map<string, {sure: number; all: number}>>(), speaker = (file: File) => {const of = same.get(file);return of?.length === 1 ? folderAbove(of[0].path) : null;};
    for (const file of chosen) {
      const folders = speaks.get(from(file)) ?? new Map<string, {sure: number; all: number}>(), say = (to: string, sure: number, all: number) => {const now = folders.get(to) ?? {sure: 0, all: 0};folders.set(to, {sure: now.sure + sure, all: now.all + all});}, to = speaker(file);
      speaks.set(from(file), folders);
      if (to !== null) say(to, mayBe(file).length ? 0 : 1, 1);
      for (const one of called.get(named(file)) ?? []) if (!same.get(file)?.includes(one)) say(folderAbove(one.path), 0, -1);
    }
    const standing = (folder: string, to: string) => {const {sure, all} = speaks.get(folder)?.get(to) ?? {sure: 0, all: 0};return [sure, all, Number(akin(folder, to))];};
    const more = (one: readonly number[], two: readonly number[]) => {const at = one.findIndex((value, at) => value !== two[at]);return at < 0 ? 0 : one[at] - two[at];};
    const folderOfAll = new Map([...speaks].map(([folder, all]) => {
      const [one, two] = [...all.keys()].map(to => ({to, rank: standing(folder, to)})).filter(({rank}) => rank[1] > 0).sort((a, b) => more(b.rank, a.rank));
      return [folder, one && (!two || more(one.rank, two.rank) > 0) ? one.to : null];
    }));
    /** Whether a chosen file comes from a folder of the import. Where other folders of it have a file of that name, too, the chosen folder has to be
     * called like it: it may be one of images from several of them. */
    const allCalled = grouped(kept, ({path}) => nameOf(path)), isFrom = (file: File, to: string) => folderOfAll.get(from(file)) === to && (akin(from(file), to) || (allCalled.get(named(file)) ?? []).every(({path}) => folderAbove(path) === to));
    /** Whether a chosen file that holds the same as one that is there cannot be a missing one instead. */
    function certain(file: File, one: FileView): boolean {
      if (one.path === intakePath(file)) return true;
      const folder = from(file), to = folderAbove(one.path), others = mayBe(file);
      if (nameOf(one.path) === named(file) ? !others.length : !lacking.has(file.size)) return true;
      if (others.some(({path}) => folderAbove(path) === to || akin(folder, folderAbove(path)) && !akin(folder, to))) return false;
      return isFrom(file, to) && standing(folder, to)[1] > Number(speaker(file) === to);
    }
    const all = chosen.flatMap(file => {
      if (found.has(file)) return [];
      const of = same.get(file) ?? [], sameName = of.filter(({path}) => nameOf(path) === named(file));
      // First the one of before, then that of its path, of its name, and of the folder with which it has most in common.
      return (sameName.length ? sameName : of.slice(0, 50)).filter(one => signed(file) === one || certain(file, one))
        .map(one => ({file, one, rank: [Number(signed(file) === one), Number(one.path === intakePath(file)), Number(nameOf(one.path) === named(file)), ...standing(from(file), folderAbove(one.path))]}));
    });
    const used = new Map([...found].map(([file, {number}]) => [number, signs.get(file)!]));
    for (const {file, one} of all.sort((a, b) => more(b.rank, a.rank))) {
      // (One may be chosen twice.)
      if (found.has(file) || (used.get(one.number) ?? signs.get(file)) !== signs.get(file)) continue;
      used.set(one.number, signs.get(file)!);found.set(file, one);
    }
    // Every folder may have one small file that is always the same, such as a list of settings. So a file of another folder, or with another name,
    // is the one that is there only where fewer of its folder are new than are there.
    const folders = grouped(chosen, from);
    for (const moved of grouped([...found].filter(([file, one]) => signed(file) !== one), ([file, one]) => JSON.stringify([from(file), folderAbove(one.path)])).values()) {
      const to = folderAbove(moved[0][1].path), folder = folders.get(from(moved[0][0]))!;
      const known = folder.filter(file => found.has(file) && folderAbove(found.get(file)!.path) === to), fresh = folder.filter(file => !found.has(file) && !mayBe(file).some(({path}) => folderAbove(path) === to));
      if (fresh.length >= known.length) for (const [file] of moved) found.delete(file);
    }
    // A missing file is the chosen one of its name in its folder, where files of its kind say which that is.
    const ending = (path: string) => path.slice(path.lastIndexOf(".") + 1), proven = new Set([...found].filter(([, one]) => whole(one)).map(([file, one]) => JSON.stringify([from(file), folderAbove(one.path), ending(one.path)])));
    for (const file of chosen) if (!found.has(file)) {
      const folder = from(file);
      const place = mayBe(file).filter(one => {const to = folderAbove(one.path);return !used.has(one.number) && isFrom(file, to) && proven.has(JSON.stringify([folder, to, ending(one.path)]));});
      // Alone, without its folder: by its time of change, where no other one can be meant.
      const alone = given && !place.length && !same.get(file)?.length ? mayBe(file).filter(({modified}) => modified === file.lastModified) : [];
      // One that was sent without its time, as the service had another one of that time (`take`), and has not come whole.
      const timeless = signed(file) && !same.get(file)?.length ? mayBe(file).filter(({path, modified}) => modified === null && path === intakePath(file)) : [];
      const [one] = place.length ? place : alone.length === 1 ? alone : timeless;
      if (one && !used.has(one.number)) {used.set(one.number, signs.get(file)!);found.set(file, one);}
    }
    return found;
  }
  /** Files that earlier imports still lack go on there, from where they stopped, first where most of the chosen ones are known. What was
   * chosen with them stays an import of its own: read together, new names would change what the names of the images that are there mean.
   * An image of which the earlier import knows only some files keeps all of its files together here. Answers the imports that took some. */
  async function takers(own: Own, signal: AbortSignal): Promise<Own[]> {
    const others = owns.filter(one => one !== own && one.workspace === own.workspace && one.view), chosen = [...own.files.values()], shares = new Map<Own, File[]>();
    const open = await Promise.all(others.filter(lacks).map(async other => {
      const known = await recognise(other, chosen, signal, own), named = new Set(other.view!.without_picture.flatMap(({why, numbers}) => why === "not_received" ? numbers : []));
      // One may have arrived after the reading, which names it still.
      return {other, known, awaits: (await filesOf(other, signal)).filter(({received, bytes}) => received < bytes), signed: [...known].filter(([file, one]) => same(one, asked(file))).length, wanted: (file: File) => {const one = known.get(file);return !!one && (one.received < one.bytes || named.has(one.number));}};
    }));
    const planned = plan([...chosen.map(intakePath), ...own.unopened]).fields?.map(({files}) => files.map(({path}) => path)) ?? [], images = new Map(planned.flatMap(paths => paths.map(path => [path, paths] as const))), imageOf = (file: File) => images.get(intakePath(file)) ?? [intakePath(file)];
    let left = chosen;
    for (const {other, known, wanted} of open.sort((one, two) => two.known.size - one.known.size || two.signed - one.signed)) {
      if (!left.some(wanted)) continue;
      const more = new Set(left.filter(file => !known.has(file)).map(intakePath)), share = left.filter(file => known.has(file));
      shares.set(other, share);for (const file of share) other.means.set(file, known.get(file)!);
      left = left.filter(file => imageOf(file).some(one => more.has(one)));
    }
    // Of the others, an image that lies whole in an import that was read to its end is there. (One may be a missing one of its name as well.)
    const nameAndSize = (path: string, bytes: number) => JSON.stringify([nameOf(path), bytes]), awaited = new Set(open.flatMap(({awaits}) => awaits.map(({path, bytes}) => nameAndSize(path, bytes))));
    for (const other of shares.size && left.length ? others.filter(({stage, view}) => stage === "done" && view!.state === "done") : []) {
      const known = await recognise(other, left, signal, own), there = new Set(left.flatMap(file => {const one = known.get(file);return one && one.received >= one.bytes && (same(one, asked(file)) || !awaited.has(nameAndSize(intakePath(file), file.size))) ? [intakePath(file)] : [];}));
      left = left.filter(file => !imageOf(file).every(one => there.has(one)));
    }
    const all = [...shares.keys()];
    if (all.length) own.files = new Map(left.map((file, number) => [number, file]));
    if (all.length && !left.length) {all[0].left.push(...own.left);all[0].unopened.push(...own.unopened);}
    for (const [other, files] of shares) other.given.push(...files);
    return all;
  }
  /** Makes the import of the chosen files, but of those that earlier imports lack. False when none is left. */
  async function begin(own: Own, signal: AbortSignal): Promise<boolean> {
    enter(own, "sending");
    if (!own.workspace) {
      const made = await within(workspace(folderOf([...own.files.values()].map(intakePath))), signal);
      own.workspace = made;
      // The workspace that was made for these files is the one that is open now.
      if (opened === null) {opened = made;listed = false;}
      publish();
    }
    if (!own.asked) {
      const others = await takers(own, signal);
      for (const other of others) {own.named?.(other.key);void onward(other);}
      if (!own.files.size) {remove(own);return false;}
      own.named?.(own.key);
    }
    // (One that could not be opened belongs to its image all the same, for when it is chosen again.)
    const files = [...own.files.values()], paths = files.map(intakePath);
    own.plan ??= plan([...paths, ...own.unopened]);own.asked = true;own.images = imagesOf(paths, own.plan);
    const view = await ask<ImportView>(base(own.workspace), signal, json({client_import_id: own.key, files: files.map(asked), plan: own.plan}));
    files.forEach((file, number) => own.known.set(number, {path: paths[number], bytes: file.size}));
    own.todo = new Set(own.files.keys());own.read = true;
    // (It may have images already: the first answer was lost, and another window went on with it.)
    keep(own, view);inOrder();
    return true;
  }
  /** What could not be opened was chosen again. */
  function found(own: Own, files: readonly File[]) {const names = new Set(files.map(({name}) => name));own.unopened = own.unopened.filter(path => !names.has(nameOf(path)));}
  /** Gives the import more files: those that it lacks go on where they stopped, another copy takes the place of one that gave no image,
   * and the others are new in it. */
  async function take(own: Own, signal: AbortSignal) {
    const files = [...own.given], before = await recognise(own, files.filter(file => !own.means.has(file)), signal, own, true), kept = await filesOf(own, signal), none = new Set(imageless(own.view)), replaced = new Set<number>();
    const wanted = files.map(file => {
      const one = asked(file);
      // Asked for one file, the researcher chooses it alone, and not with the folder that it was chosen with before.
      const meant = <T,>(all: readonly T[], of: (value: T) => string) => {const alike = all.filter(value => nameOf(of(value)) === nameOf(one.path));return alike.find(value => of(value) === one.path) ?? (alike.length === 1 ? alike[0] : undefined);};
      // Of one that was cut off nobody can tell whether it is the same after another time of change: it is sent from its beginning.
      const again = own.means.get(file) ?? before.get(file), cut = !!again?.received && again.received < again.bytes && !same(again, one);
      // (A copy of one that gave no image is meant for that one, though another file holds the same.)
      const broken = meant(kept.filter(({path}) => none.has(path)), ({path}) => path), other = !!broken && !!again && nameOf(again.path) !== nameOf(broken.path);
      const missing = cut || other ? undefined : again;
      const old = missing ? undefined : cut ? again : broken;
      if (old) replaced.add(old.number);
      return {...one, path: (missing ?? old)?.path ?? meant(own.unopened, path => path) ?? one.path,
        // With the path, the size and the time of one that is there, and not what that one holds, it is another file all the same: the
        // service takes one without a time so.
        modified: missing ? missing.modified : kept.some(other => same(other, one)) ? null : one.modified};
    });
    // One that has no time is known by its number alone.
    const timeless = files.map((file, index) => wanted[index].modified === null ? kept.find(({number, modified}) => modified === null && number === (own.means.get(file) ?? before.get(file))?.number) : undefined), more = wanted.filter((_, index) => !timeless[index]);
    const answers = more.length ? await ask<FileView[]>(`${place(own)}/files`, signal, json({files: more})) : [], at = timeless.map(one => one ?? answers.shift()!);
    at.forEach(({number, path, bytes, received}, index) => {
      own.files.set(number, files[index]);own.there.set(number, received);own.known.set(number, {path, bytes});own.failed.delete(number);
      if (received < bytes || !bytes) own.todo.add(number);
    });
    for (const number of replaced) await leaveOut(own, number, signal);
    const names = kept.map(({path}) => path), numbers = new Set(kept.map(({number}) => number)), added = at.flatMap(({number, path}) => numbers.has(number) ? [] : [path]);
    own.plan ??= plan(names);
    // The plan calls a file by its path, and the first of several by the same. A new one that is called like a file that is there is not
    // planned, nor is another one with either of the two. One that the plan has named before it came has its place there.
    const named = namedBy(own.plan), known = new Set([...names, ...named]), fresh = new Set(added.filter(path => !known.has(path))), single = names.filter(path => !added.includes(path));
    if (fresh.size) own.plan = laterPlan(own.plan, plan([...single, ...fresh]), plan([...fresh]), fresh);
    if (fresh.size || added.some(path => named.has(path))) own.replan = true;
    own.images.push(...imagesOf(added, own.plan));
    found(own, files);
    for (const file of files) own.means.delete(file);
    own.given = own.given.slice(files.length);own.read = true;
  }
  /** What the service has decides what is left to do: the files that it lacks and this page still has, and then the reading. */
  async function compare(own: Own, signal: AbortSignal) {
    const kept = await filesOf(own, signal);
    await look(own, signal);
    own.todo = new Set(kept.flatMap(({number, received, bytes}) => received < bytes && own.files.has(number) ? [number] : []));
    for (const number of own.todo) own.failed.delete(number);
    own.again = false;own.read = !!own.todo.size || own.view!.state === "receiving" || ended(own.view!);
  }
  /** Has the service read what has arrived. */
  async function start(own: Own, signal: AbortSignal) {
    own.read = false;
    try {
      if (own.replan) {keep(own, await arrange(own, () => ({plan: own.plan}), signal));own.replan = false;}
      keep(own, await ask<ImportView>(`${place(own)}/start`, signal, {method: "POST"}));
    } catch (error) {own.read = true;throw error;}
    own.looks = 0;
  }
  /** Files are missing that this page does not send. Another window may send them, here or on another computer: that shows in its claim, or
   * in what arrives. False when nobody does. */
  async function watch(own: Own, signal: AbortSignal): Promise<boolean> {
    const before = own.there.size ? sum(own.there.values()) : Infinity;
    await filesOf(own, signal);
    const claimed = (await within(claims.others(), signal)).has(own.view!.id);
    let grows = sum(own.there.values()) > before;
    // What this page sent before it was loaded again may come only now. It is no other window: that one would go on sending.
    if (grows && own.remains && !claimed) {own.remains = grows = false;own.patience = 1;}
    if (claimed || grows) {own.patience = claimed ? 1 : 10;own.theirs = true;enter(own, "elsewhere");}
    else if (own.patience-- <= 0) {
      own.theirs = false;
      // The window was closed when all had arrived, and before it asked for the reading.
      own.read = complete(own);
      return own.read;
    }
    else if (!own.theirs) enter(own, "unclear");
    await within(wait(LOOK_MS), signal);
    await look(own, signal);
    return true;
  }
  /** The next step of an import, by what is left to do and by what the service says of it. False when nothing is. */
  async function step(own: Own, signal: AbortSignal): Promise<boolean> {
    if (own.given.length) await take(own, signal);
    else if (own.again) await compare(own, signal);
    else if (own.todo.size) await sendAll(own, signal);
    else if (own.read) await start(own, signal);
    else if (own.view!.state === "receiving") return watch(own, signal);
    else if (ended(own.view!)) return false;
    else {
      own.theirs = !await within(claims.take(own.view!.id), signal);
      enter(own, own.theirs ? "elsewhere" : "reading");
      await within(wait(own.view!.waiting ? HELD_POLL_MS : own.looks++ < 10 ? 400 : 1000), signal);
      await look(own, signal);
    }
    return true;
  }
  const waits = ({given, todo, again, read}: Own) => given.length > 0 || todo.size > 0 || again || read;
  /** Takes an import on until nothing is left to do. What breaks off leaves what arrived, and says why. */
  async function walk(own: Own, signal: AbortSignal) {
    try {
      if (!own.view && !await begin(own, signal)) return;
      if (waits(own)) enter(own, own.given.length || own.todo.size || holds(own) ? "sending" : "reading");
      while (await step(own, signal)) {/* one after the other */}
      own.change = null;enter(own, rest(own));
    } catch (error) {
      // Who stopped it says what becomes of it.
      if (signal.aborted) return;
      if (codeOf(error) === "import_not_found") remove(own);else enter(own, "stopped", codeOf(error));
    } finally {if (own.view) claims.leave(own.view.id);}
  }
  /** Goes on with an import: there is one walk for each, and what is asked for meanwhile is done by it. */
  function carry(own: Own): Promise<void> {
    if (own.walk) return own.walk;
    const {signal} = own.stop, walking: Promise<void> = walk(own, signal).then(() => {
      if (own.walk !== walking) return;
      own.walk = null;
      // Asked for while the walk came to its end. (One that was ended goes on only when it is asked to.)
      if (!signal.aborted && own.stage !== "stopped" && waits(own) && owns.includes(own)) return carry(own);
    });
    own.walk = walking;
    return walking;
  }
  /** Ends the walk of an import, whatever it waits for. */
  async function halt(own: Own) {
    own.stop.abort();own.stop = new AbortController();
    await own.walk;
  }
  /** The service holds its reading back, for days if need be: nothing waits for the end of that. */
  const heldBack = ({stage, view}: Own) => stage === "reading" && !!view?.waiting;
  /** Until the walk of an import is over, or its reading is held back. */
  async function free(own: Own) {
    if (!own.walk || heldBack(own)) return;
    let look = () => {/* set below */};
    const held = new Promise<void>(resolve => {look = () => {if (heldBack(own)) resolve();};});
    listeners.add(look);
    try {await Promise.race([own.walk, held]);} finally {listeners.delete(look);}
  }
  /** Goes on at once with something new to do, also with an import that is only watched. */
  /** With all that it lacked when it was stopped. */
  const goOn = (own: Own) => {own.again = !!own.view;own.given.unshift(...own.paused.splice(0));};
  async function onward(own: Own) {
    if (own.stage === "elsewhere" || own.stage === "unclear") await halt(own);
    own.patience = 1;
    void carry(own);
    await free(own);
  }

  /** Forgets an import that gave no image. One that was stopped is held for a moment by the reading that ends. */
  async function drop(own: Own, signal: AbortSignal) {
    for (let turn = 1; ; turn++) {
      try {await ask(place(own), signal, {method: "DELETE"});break;}
      catch (error) {
        if (codeOf(error) === "import_not_found") break;
        if (codeOf(error) !== "import_is_being_read" || turn === TRIES) throw error;
        await within(wait(1000), signal);
      }
    }
    remove(own);
  }
  /** Tells the service that an import is stopped. Its images stay; one that came to nothing yet is forgotten with its files, unless the
   * researcher gave it others meanwhile. */
  async function quit(own: Own) {
    await halt(own);
    // The step that was interrupted wants nothing any more.
    own.again = own.read = false;
    const {signal} = own.stop;
    try {
      if (!own.view) {
        // The service may have the import whose answer did not come.
        const known = own.asked ? (await ask<ImportView[]>(base(own.workspace!), signal)).find(view => view.client_import_id === own.key) : undefined;
        if (!known) {if (own.given.length) {own.asked = false;enter(own, "stopped");}else remove(own);return;}
        own.view = known;inOrder();
      }
      await look(own, signal);
      if (own.view!.job_id && !ended(own.view!)) {
        const {job_id: job, state: before} = own.view!;
        await ask(`/v1/jobs/${job}/cancel`, signal, {method: "POST"});
        await look(own, signal);
        if (own.view!.state === "cancelled") for (const change of own.change ? withEarlier(own.change) : []) {change.stopped = true;if (before === "queued") change.unread.push(job!);}
      }
      if (own.change) {/* It is taken back below. */}
      else if (!own.view!.fields.length && !own.finished && !own.given.length) await drop(own, signal);
      else enter(own, rest(own));
    } catch (error) {
      if (signal.aborted) return;
      if (codeOf(error) === "import_not_found") remove(own);else enter(own, "stopping", codeOf(error));
    }
  }
  const withEarlier = (change: Change): Change[] => [change, ...change.earlier.flatMap(withEarlier)];
  /** Takes changes back that were stopped before they were read, the last one first: the service has saved them already. */
  async function undo(changes: readonly Change[]) {
    const concerned = [...new Set(changes.flatMap(({all}) => all))].filter(own => owns.includes(own));
    if (concerned.some(({stage, error}) => stage === "stopping" && error)) return;
    const {signal} = leaving, views = new Map<string, ImportView>();
    try {
      for (const change of changes) {
        if (change.stopped) for (const view of [await change.former(signal, change.unread)].flat()) views.set(view.id, view);
        change.stopped = false;
      }
      for (const own of concerned) {
        const view = views.get(own.view!.id);
        own.change = null;
        if (view) keep(own, view);else enter(own, rest(own));
      }
      await Promise.all(concerned.filter(own => views.has(own.view!.id)).map(async own => {void carry(own);await free(own);}));
    } catch (error) {if (!signal.aborted) for (const own of concerned) enter(own, "stopping", codeOf(error));}
  }
  async function quitAll(list: readonly Own[]) {
    const changes = [...new Set(list.flatMap(({change}) => change ? withEarlier(change) : []))];
    for (const own of list) {if (own.view) own.paused.push(...own.given);own.given = [];own.todo.clear();enter(own, "stopping");}
    const ending = Promise.all(list.map(quit)).then(() => undo(changes)).then(() => {for (const own of list) if (own.ending === ending) own.ending = null;});
    for (const own of list) own.ending = ending;
    await ending;
  }
  /** Has images read in another way, or others used (`asks`), and follows what comes of it. */
  async function change(asks: Asks, former: Change["former"]) {
    // What is under way ends first: a stop then takes back this change, and nothing else. One that comes meanwhile is meant for this too.
    const before = stops;
    await Promise.all(here().map(own => own.ending ?? (active(own) ? free(own) : null)));
    if (stops !== before) return;
    const views = [await asks(leaving.signal)].flat(), made: Change = {former, all: [], stopped: false, unread: [], earlier: []};
    for (const view of views) {
      let own = owns.find(({key}) => key === view.client_import_id);
      if (!own) owns.push(own = make(view.client_import_id, opened, view));
      keep(own, view);
      if (own.stage === "elsewhere") continue;
      if (own.change && !made.earlier.includes(own.change)) made.earlier.push(own.change);
      own.change = made;made.all.push(own);
      // The service goes on waiting for files that nobody sends: what has arrived is read.
      if (view.state === "receiving") own.read = true;
    }
    await Promise.all(made.all.map(onward));
  }

  /** Takes over what the service lists. `shown`: the workspace is being opened, and these are the images that were read with it. */
  async function list(shown?: ReadonlySet<string>) {
    const id = opened!, {signal} = leaving, views = await ask<ImportView[]>(base(id), signal), others = await within(claims.others(), signal);
    if (opened !== id) return;
    listed = true;
    const busy = ({walk, ending}: Own) => !!walk || !!ending;
    for (const own of here().filter(own => own.view && !busy(own))) {
      if (!views.some(view => view.id === own.view!.id)) remove(own);else if (!others.has(own.view!.id)) own.theirs = false;
    }
    const concerned = views.flatMap(view => {
      let own = owns.find(({key}) => key === view.client_import_id);
      // One that this page has under way is newer than this answer.
      if (own && busy(own)) return [];
      if (!own) {
        // What another window brought meanwhile is shown here, and prepared by that one.
        own = Object.assign(make(view.client_import_id, id, shown ? view : null), {asked: true, theirs: !shown, stage: view.state === "receiving" ? "unclear" : "done"} satisfies Partial<Own>);
        owns.push(own);
      }
      if (own.view !== view) keep(own, view);
      return [own];
    });
    // What this page could not send may have come from another window.
    await Promise.all(concerned.filter(({failed}) => failed.size).map(own => filesOf(own, signal).catch(() => {/* it is asked for again */})));
    inOrder();publish();
    // Images that came between the two answers.
    if (shown && views.some(({fields}) => fields.some(({field_id}) => !shown.has(field_id)))) onFields();
    await Promise.all(concerned.map(carry));
  }

  const imports = {
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
    getSnapshot: () => state,
    /** Shows the imports of a workspace that is opened, and goes on with what is under way there. `shown`: the images on the screen. */
    async open(id: string | null, shown: ReadonlySet<string> = new Set()) {
      if (id === opened && listed) return;
      opened = id;listed = id === null;trouble = "";
      // Chosen while the workspace was on its way: they are for this one.
      for (const own of owns) own.workspace ??= id;
      // What this page still sends goes on, and what it can send once more is kept.
      owns = owns.filter(own => own.workspace === id || !!own.walk || holds(own));
      publish();
      if (id === null) return;
      const {signal} = leaving;
      try {await list(shown);} catch (error) {if (opened === id && !signal.aborted) {trouble = codeOf(error);publish();}}
    },
    /** What other windows did meanwhile. */
    async refresh() {if (opened && listed) await list().catch(() => {/* it is asked for again */});},
    /** Sends the files and has their pictures taken out. `named` is told the import that they are in, before the first image comes.
     * `unopened`: what was dropped with them and could not be opened. */
    async add(list: ArrayLike<File>, named?: (key: string) => void, unopened: readonly string[] = []) {
      const chosen = Array.from(list), files = chosen.filter(file => !surelyNoImage(intakePath(file)));
      if (!chosen.length && !unopened.length) return;
      const own = make(crypto.randomUUID(), opened);
      own.files = new Map(files.entries());own.named = named;
      own.left = [...chosen.filter(file => !files.includes(file)).map(intakePath), ...unopened.filter(surelyNoImage)];own.unopened = unopened.filter(path => !surelyNoImage(path));
      owns.push(own);
      if (files.length) {await carry(own);return;}
      named?.(own.key);publish();
    },
    /** Files that one import lacks, such as the folder that belongs to one of its files. */
    async complete(key: string, list: ArrayLike<File>) {
      const own = find(key), chosen = Array.from(list), files = chosen.filter(file => !surelyNoImage(intakePath(file)));
      if (!own) return;
      own.left.push(...chosen.filter(file => !files.includes(file)).map(intakePath));
      // Nothing of it was sent yet: it begins with these.
      if (!own.view && !own.files.size) {own.files = new Map(files.entries());found(own, files);}else own.given.push(...files);
      publish();
      if (!files.length) return;
      // A stop comes to its end first; then the import goes on with all that it lacks.
      while (own.ending) await own.ending;
      if (own.view && (own.stage === "stopped" || own.stage === "stopping")) goOn(own);
      await onward(own);
    },
    /** Goes on with an import from what the service has: it is sent what it lacks and this page still has, and read once more. */
    async resume(key: string) {
      const own = find(key);
      if (!own || active(own) || own.stage === "stopping") return;
      goOn(own);
      await onward(own);
    },
    /** Uses pictures that were set aside, or sets them aside again. The others stay as they are, also those that another window chose. */
    async use(key: string, pictures: readonly string[], used = true) {
      const own = find(key);
      if (!own?.view) return;
      const now = () => own.view!.aside.filter(one => one.used).map(({id}) => id).sort(), then = (some: readonly string[], used: boolean) => used ? [...new Set([...now(), ...some])].sort() : now().filter(id => !some.includes(id));
      // Those that are used, or not, because of this choice: only they are taken back. (Asked twice, as the answer was lost, it changed them
      // the first time.)
      let changed: readonly string[] = [], wanted: string | null = null;
      await change(signal => arrange(own, () => {
        if (now().join() !== wanted) changed = pictures.filter(id => now().includes(id) !== used);
        const use = then(pictures, used);wanted = use.join();return {use};
      }, signal), (signal, stopped) => arrange(own, () => ({use: then(changed, !used), stopped}), signal));
    },
    /** Takes files out of an import: the service forgets them. Those of the researcher are not touched. */
    async takeOut(key: string, numbers: readonly number[]) {
      const own = find(key);
      if (!own?.view) return;
      const {signal} = leaving;
      for (const number of numbers) await leaveOut(own, number, signal);
      // Nothing is left of it, or nothing is missing any more.
      if (own.walk || own.ending) return;
      if (!own.view.progress.files) await drop(own, signal);
      else if (own.view.state === "receiving" && complete(own)) {own.read = true;await onward(own);}
      else publish();
    },
    /** Reads fields in another way. `before` is how they are read now: a change that is stopped is taken back. */
    async read(wanted: ReadingChange, before: ReadingChange["reading"]) {
      if (!opened) return;
      const now = () => state.views.flatMap(({fields}) => fields).find(({field_id, replaces}) => field_id === wanted.field_id || replaces?.includes(wanted.field_id))?.field_id ?? wanted.field_id;
      const usual = !before || Object.values(before).every(value => value === null || value === undefined), path = `/v1/workspaces/${opened}/reading`;
      await change(signal => ask(path, signal, json(wanted, "PUT")), (signal, stopped) => ask(path, signal, json({...wanted, field_id: now(), reading: usual ? null : before, stopped}, "PUT")));
    },
    /** Stops what this page has under way. Images that are there stay; an import without any is forgotten. */
    async cancel() {stops++;await quitAll(here().filter(active));},
    /** Gives up an import without images, with its files. */
    async forget(key: string) {
      const own = find(key);
      if (!own || active(own) || own.stage === "stopping") return;
      if (!own.view) {if (own.asked) await quitAll([own]);else remove(own);return;}
      await halt(own);
      const {signal} = own.stop;
      try {
        if (own.view.state === "receiving" && !holds(own)) {
          // Another window may have gone on with it since it was looked at.
          const before = sum(own.there.values());
          await filesOf(own, signal);
          if (sum(own.there.values()) > before || (await claims.others()).has(own.view.id)) {own.theirs = true;own.patience = 10;enter(own, "elsewhere");void carry(own);return;}
        }
        await drop(own, signal);
      } catch (error) {
        if (signal.aborted) return;
        enter(own, rest(own));
        throw error;
      }
    },
    /** The service answers again: what broke off for want of an answer goes on, and what was stopped is told to it. */
    async reconnected() {
      const lost = owns.filter(({error}) => error), stopped = lost.filter(({stage}) => stage === "stopping");
      await Promise.all([listed ? imports.refresh() : imports.open(opened), quitAll(stopped), ...lost.filter(({stage}) => stage === "stopped").map(({key}) => imports.resume(key))]);
    },
    dispose() {
      leaving.abort();leaving = new AbortController();
      for (const own of owns) {own.stop.abort();if (own.view) claims.leave(own.view.id);}
      owns = [];opened = null;listed = true;trouble = "";state = EMPTY;
    },
  };
  return imports;
}
