/**
 * The images on their way into a workspace (docs/drafts/open-any-image/plan.md). Every chosen file is sent as it is and
 * nothing is judged here: the service finds the pictures inside, and new images appear one by one. What gave no picture
 * comes back with its reason and what helps, in the service's words.
 */
import {ApiError, UNREACHABLE_CODE, request} from "../api";
import type {components} from "../generated";
import {intakePath} from "./dropped-files";

export type ImportView = components["schemas"]["ImportView"];
export type ImportPlan = components["schemas"]["ImportPlan"];
type FileView = components["schemas"]["ImportFileView"] & {modified?: number | null};
type Announced = components["schemas"]["ImportFile"] & {modified?: number | null};
type Send = <T>(path: string, options?: RequestInit) => Promise<T>;

export interface UnderWay {
  /** The files travel first; then the pictures are taken out of them. */
  phase: "sending" | "reading";
  /** Files of how many. */
  done: number; of: number;
  /** The file that is read at this moment. */
  now: string | null;
}
export interface ImportsState {
  under: UnderWay | null;
  views: readonly ImportView[];
  /** The images that came since the workspace was opened. */
  arrived: readonly string[];
  /** The files of the images that are still to come, as far as their names tell: one list for each. */
  promised: ReadonlyArray<readonly string[]>;
  /** Files that the browser could not read from the disk: moved, renamed, or kept in the cloud only. */
  unreadable: readonly string[];
  /** The code of what stopped the sending: ``api_unreachable``, ``disk_full``… */
  error: string;
}
export interface ImportsOptions {
  /** The workspace of the images, made when there is none yet. */
  workspace: (title?: string) => Promise<string>;
  /** The images of the workspace are others now: new ones came, or took the place of the ones before. */
  onFields: () => void;
  /** Which files are one field, read from their names. */
  plan?: (paths: readonly string[]) => ImportPlan;
  send?: Send;
  wait?: (ms: number) => Promise<void>;
}
export type Imports = ReturnType<typeof createImports>;

/** Imports whose files did not all arrive: the page was closed, or the connection ended. */
export const unfinished = (views: readonly ImportView[]) => views.filter(({state}) => state === "receiving");
/** What is under way, in one line; empty when nothing is. */
export const underWay = ({under}: Pick<ImportsState, "under">) => !under ? "" : `${under.phase === "sending" ? "ファイルを取り込み中" : "画像を読み取り中"}：${under.done} / ${under.of}`;

/** The folder that was chosen: a new analysis is called like it. */
export const folderOf = (paths: readonly string[]): string | undefined => {
  const first = new Set(paths.map(path => path.includes("/") ? path.split("/")[0].trim().slice(0, 100) : ""));
  return first.size === 1 ? [...first][0] || undefined : undefined;
};

/** What images are usually called. It only foretells what is still to come: no file is judged by it. */
const IMAGE = /\.(?:tiff?|czi|nd2|lif|lsm|oib|oif|oir|vsi|stk|ims|zvi|dv|mrxs|ndpi|svs|qptiff|scn|png|jpe?g|bmp|gif)$/i;
/** The images that the names promise: those of the plan, and every other file that is called like one. */
function imagesOf(paths: readonly string[], {fields = []}: ImportPlan): string[][] {
  const named = new Set(fields.flatMap(({files, overlays}) => [...files.map(({path}) => path), ...overlays ?? []]));
  return [...fields.map(({files}) => files.map(({path}) => path)), ...paths.filter(path => !named.has(path) && IMAGE.test(path)).map(path => [path])];
}
const AT_ONCE = 4, TRIES = 5;
const ended = (view: ImportView) => view.state === "done" || view.state === "failed" || view.state === "cancelled";
const pause = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms));
/** Two files are one only when all of this agrees: uncompressed images of a camera all have the same size. */
const same = (a: Announced | FileView, b: Announced) => a.path === b.path && a.bytes === b.bytes && a.modified === b.modified;
const nameOf = (path: string) => path.slice(path.lastIndexOf("/") + 1);
/** The chosen files under the paths that an import knows them by: a file that was chosen with its folder may be chosen alone the next time, or
 * with the folder above. Where two are alike, nothing is guessed. */
const asKnown = (kept: readonly FileView[], asked: readonly Announced[]) => asked.map(file => {
  if (kept.some(one => same(one, file))) return file;
  const alike = file.modified == null ? [] : kept.filter(one => nameOf(one.path) === nameOf(file.path) && one.bytes === file.bytes && one.modified === file.modified);
  return alike.length === 1 ? {...file, path: alike[0].path} : file;
});

export function createImports({workspace, onFields, plan = () => ({fields: []}), send = request, wait = pause}: ImportsOptions) {
  let state: ImportsState = {under: null, views: [], arrived: [], promised: [], unreadable: [], error: ""}, opened: string | null = null, stop = new AbortController();
  /** The images that the names of the chosen files promise, by import. */
  const expected = new Map<string, readonly string[][]>();
  /** The imports that send or are read now, with how far they are. */
  const running = new Map<string, UnderWay>(), listeners = new Set<() => void>(), chosen = new Map<string, File[]>();
  const publish = (next: Partial<ImportsState>) => {state = {...state, ...next};for (const listener of listeners) listener();};
  const under = (): UnderWay | null => {
    const all = [...running.values()], sending = all.filter(({phase}) => phase === "sending"), own = sending.length ? sending : all;
    return own.length ? {phase: own[0].phase, done: own.reduce((sum, {done}) => sum + done, 0), of: own.reduce((sum, {of}) => sum + of, 0), now: own.find(({now}) => now)?.now ?? null} : null;
  };
  const promised = () => [...expected].flatMap(([id, images]) => {
    if (!running.has(id)) return [];
    const there = new Set(state.views.find(view => view.id === id)?.fields.map(({path}) => path));
    return images.filter(paths => !paths.some(path => there.has(path)));
  });
  const step = (id: string, next: UnderWay | null) => {if (next) running.set(id, next);else running.delete(id);publish({under: under(), promised: promised()});};
  /** An import as the service has it now; the screen is told when its images are others than before. */
  const keep = (view: ImportView) => {
    const before = state.views.find(({id}) => id === view.id)?.fields ?? [], had = new Set(before.map(({field_id}) => field_id)), has = new Set(view.fields.map(({field_id}) => field_id));
    const fresh = [...has].filter(id => !had.has(id));
    publish({views: state.views.some(({id}) => id === view.id) ? state.views.map(own => own.id === view.id ? view : own) : [...state.views, view], arrived: [...state.arrived, ...fresh]});
    if (fresh.length || [...had].some(id => !has.has(id))) onFields();
  };
  const base = (own: string, id?: string) => `/v1/workspaces/${own}/imports${id ? `/${id}` : ""}`;
  const json = (body: unknown, method = "POST"): RequestInit => ({method, body: JSON.stringify(body)});

  /** Asks again when no answer comes: a computer that sleeps or a network that ends for a moment loses nothing. */
  async function surely<T>(ask: () => Promise<T>, signal: AbortSignal): Promise<T> {
    for (let turn = 1; ; turn++) {
      try {return await ask();}
      catch (error) {
        const again = error instanceof ApiError && (error.code === UNREACHABLE_CODE || error.status === 429 || error.status >= 502);
        if (signal.aborted || !again || turn === TRIES) throw error;
        await wait(1000 * 2 ** (turn - 1));
      }
    }
  }
  /** Sends one file in pieces from where the service has it. False when the browser cannot read it. */
  async function sendFile(own: string, id: string, {number, bytes, received}: FileView, file: File, piece: number, signal: AbortSignal): Promise<boolean> {
    let at = received;
    do {
      let content: ArrayBuffer;
      try {content = await file.slice(at, Math.min(bytes, at + piece)).arrayBuffer();} catch {return false;}
      if (content.byteLength < Math.min(piece, bytes - at)) return false;
      signal.throwIfAborted();
      const answer = await surely(() => send<{received: number}>(`${base(own, id)}/files/${number}?offset=${at}`, {method: "PUT", body: content, headers: {"Content-Type": "application/octet-stream"}, signal}), signal);
      at = Math.max(at + content.byteLength, answer.received);
    } while (at < bytes);
    return true;
  }
  async function sendAll(own: string, view: ImportView, files: ReadonlyArray<{at: FileView; file: File}>, signal: AbortSignal) {
    const left = files.filter(({at}) => at.received < at.bytes || !at.bytes), lost: string[] = [];
    let done = files.length - left.length;
    const show = () => step(view.id, {phase: "sending", done, of: files.length, now: null});
    show();
    await Promise.all(Array.from({length: AT_ONCE}, async () => {
      for (let next = left.shift(); next; next = left.shift()) {
        signal.throwIfAborted();
        if (!await sendFile(own, view.id, next.at, next.file, view.piece_bytes, signal)) lost.push(next.at.path);
        done++;show();
      }
    }));
    if (lost.length) publish({unreadable: [...state.unreadable, ...lost]});
  }
  /** Looks at a reading until it ends, and tells about every new image. */
  async function follow(own: string, first: ImportView, signal: AbortSignal) {
    let view = first;
    for (let turn = 0; ; turn++) {
      step(view.id, {phase: "reading", done: view.progress.read, of: view.progress.files, now: view.progress.now ?? null});
      if (ended(view)) return;
      await wait(turn < 10 ? 400 : 1000);
      signal.throwIfAborted();
      const known = view.fields, ask = (from: number) => surely(() => send<ImportView>(`${base(own, view.id)}${from ? `?fields_from=${from}` : ""}`, {signal}), signal);
      let next = await ask(known.length);
      next = {...next, fields: [...known, ...next.fields]};
      // Images that were read in another way take the place of the ones before when all of them are there.
      if (ended(next)) next = await ask(0);
      view = next;keep(view);
    }
  }
  /** One import from its files to its images. Whatever ends it leaves what arrived, and it goes on from there. */
  async function run(own: string, view: ImportView, files: ReadonlyArray<{at: FileView; file: File}>) {
    const {signal} = stop, {id} = view;
    keep(view);
    try {
      if (files.length) await sendAll(own, view, files, signal);
      await follow(own, await surely(() => send<ImportView>(`${base(own, id)}/start`, {method: "POST", signal}), signal), signal);
    } catch (error) {
      if (!signal.aborted) publish({error: error instanceof ApiError ? error.code : "import_failed"});
    } finally {step(id, null);}
  }
  const announce = (files: readonly File[]) => files.map((file): Announced => ({path: intakePath(file), bytes: file.size, modified: file.lastModified}));

  const imports = {
    subscribe(listener: () => void) {listeners.add(listener);return () => {listeners.delete(listener);};},
    getSnapshot: () => state,
    /** Shows the imports of a workspace that is opened, and goes on with the ones that are being read. */
    async open(id: string | null) {
      if (id === opened) return;
      // The workspace that was made for these files is the one that is open now.
      if (opened === null && running.size) {opened = id;return;}
      stop.abort();stop = new AbortController();
      const {signal} = stop;
      opened = id;running.clear();chosen.clear();
      publish({under: null, views: [], arrived: [], promised: [], unreadable: [], error: ""});
      if (!id) return;
      let views: ImportView[];
      try {views = await send<ImportView[]>(base(id), {signal});} catch {return;}
      if (signal.aborted) return;
      publish({views});
      await Promise.all(views.map(async view => {
        if (view.state === "queued" || view.state === "reading") return follow(id, view, signal).catch(() => {}).finally(() => step(view.id, null));
        // Stopped after its last file had arrived: there is nothing to choose again, and it is read.
        if (view.state !== "receiving") return;
        const files = await send<FileView[]>(`${base(id, view.id)}/files`, {signal}).catch(() => []);
        if (!signal.aborted && files.length && files.every(({received, bytes}) => received >= bytes)) await run(id, view, []);
      }));
    },
    /** Sends the files and has their pictures taken out. Files that an import still waits for go on where they stopped. */
    async add(list: ArrayLike<File>) {
      const files = Array.from(list);
      if (!files.length) return;
      publish({error: "", unreadable: []});
      let own: string;
      try {own = await workspace(folderOf(files.map(file => intakePath(file))));} catch (error) {publish({error: error instanceof ApiError ? error.code : "import_failed"});return;}
      opened ??= own;
      const {signal} = stop, asked = announce(files);
      try {
        for (const waiting of unfinished(state.views).filter(({id}) => !running.has(id))) {
          const kept = await send<FileView[]>(`${base(own, waiting.id)}/files`, {signal}), known = asKnown(kept, asked);
          if (kept.some(one => known.some(file => same(one, file)))) {
            const at = await send<FileView[]>(`${base(own, waiting.id)}/files`, {...json({files: known}), signal});
            await run(own, waiting, at.map((one, index) => ({at: one, file: files[index]})));
            return;
          }
          // Other files are chosen for an analysis that has no image yet: it begins anew with them.
          if (!state.views.some(({fields}) => fields.length)) await imports.forget(waiting.id);
        }
        const paths = asked.map(({path}) => path), arrangement = plan(paths), id = crypto.randomUUID();
        const view = await surely(() => send<ImportView>(base(own), {...json({client_import_id: id, files: asked, plan: arrangement}), signal}), signal);
        chosen.set(view.id, files);expected.set(view.id, imagesOf(paths, arrangement));
        await run(own, view, files.map((file, index) => ({at: {number: index, received: 0, ...asked[index]} as FileView, file})));
      } catch (error) {
        if (!signal.aborted) publish({error: error instanceof ApiError ? error.code : "import_failed"});
      }
    },
    /** Files that one import lacks, such as the folder that belongs to one of its files. */
    async complete(id: string, list: ArrayLike<File>) {
      const files = Array.from(list), view = state.views.find(own => own.id === id);
      if (!files.length || !view || !opened) return;
      publish({error: "", unreadable: []});
      try {
        const kept = await send<FileView[]>(`${base(opened, id)}/files`, {signal: stop.signal});
        const at = await send<FileView[]>(`${base(opened, id)}/files`, {...json({files: asKnown(kept, announce(files))}), signal: stop.signal});
        await run(opened, view, at.map((one, index) => ({at: one, file: files[index]})));
      } catch (error) {if (!stop.signal.aborted) publish({error: error instanceof ApiError ? error.code : "import_failed"});}
    },
    /** Goes on with an import that stopped: with the files that this page still has, else with what arrived. */
    async resume(id: string) {
      const view = state.views.find(own => own.id === id), files = chosen.get(id) ?? [];
      if (!view || !opened || running.has(id)) return;
      publish({error: "", unreadable: []});
      const asked = announce(files), at = files.length ? await send<FileView[]>(`${base(opened, id)}/files`, {signal: stop.signal}).catch(() => []) : [];
      await run(opened, view, at.flatMap(one => {const index = asked.findIndex(file => same(one, file));return index < 0 ? [] : [{at: one, file: files[index]}];}));
    },
    /** Ends an import that stopped and is not to go on: one that gave no image is gone, of another one the images stay. */
    async forget(id: string) {
      const view = state.views.find(own => own.id === id);
      if (!view || !opened || running.has(id)) return;
      publish({error: "", unreadable: []});
      if (!view.fields.length && await send(base(opened, id), {method: "DELETE", signal: stop.signal}).then(() => true, () => false)) publish({views: state.views.filter(one => one.id !== id)});
      else await run(opened, view, []);
    },
    /** Uses pictures that were set aside, all that are named and no others. */
    async use(id: string, pictures: readonly string[]) {await imports.again(id, "/arrangement", {use: pictures});},
    /** Says anew which files are one image. The images that come of it take the places of those before. */
    async arrange(id: string, arrangement: ImportPlan) {
      publish({error: ""});
      try {await imports.again(id, "/arrangement", {plan: arrangement});} catch (error) {if (!stop.signal.aborted) publish({error: error instanceof ApiError ? error.code : "import_failed"});}
    },
    /** Reads fields in another way; their import is read again. */
    async read(change: components["schemas"]["ReadingChange"]) {
      if (!opened) return;
      const own = opened, views = await send<ImportView[]>(`/v1/workspaces/${own}/reading`, {...json(change, "PUT"), signal: stop.signal});
      await Promise.all(views.map(view => {keep(view);return follow(own, view, stop.signal).finally(() => step(view.id, null));}));
    },
    /** Another arrangement of the files of an import, and what comes of it. */
    async again(id: string, path: string, body: unknown) {
      if (!opened) return;
      const own = opened, view = await send<ImportView>(`${base(own, id)}${path}`, {...json(body, "PUT"), signal: stop.signal});
      keep(view);
      await follow(own, view, stop.signal).finally(() => step(view.id, null));
    },
    /** Stops what is under way. Images that are there stay; an import without any is forgotten. */
    async cancel() {
      const own = opened, ids = [...running.keys()], views = state.views;
      stop.abort();stop = new AbortController();
      running.clear();publish({under: null});
      if (!own) return;
      for (const id of ids) {
        const view = views.find(one => one.id === id);
        if (view?.job_id && !ended(view)) await send(`/v1/jobs/${view.job_id}/cancel`, {method: "POST"}).catch(() => {});
        const now = await send<ImportView>(base(own, id)).catch(() => null);
        if (now && !now.fields.length && await send(base(own, id), {method: "DELETE"}).then(() => true, () => false)) publish({views: state.views.filter(one => one.id !== id)});
        else if (now) keep(now);
      }
    },
    dispose() {stop.abort();stop = new AbortController();opened = null;running.clear();state = {...state, under: null};},
  };
  return imports;
}
