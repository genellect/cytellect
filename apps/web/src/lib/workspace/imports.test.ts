import {describe, expect, it, vi} from "vitest";
import {ApiError, UNREACHABLE_CODE} from "../api";
import {createImports, folderOf, type ImportView} from "./imports";

interface Stored {path: string; bytes: number; modified?: number | null; got: number[]}
/** The service as the screens meet it: it keeps the bytes, and one image comes of every file that is asked about. */
function service() {
  const imports = new Map<string, {view: ImportView; files: Stored[]; ready: string[]}>(), asked: string[] = [], plans: unknown[] = [];
  let lost = 0, silent = 0, held = 0;
  const view = (id: string): ImportView => ({id, client_import_id: id, created: 1, state: "receiving", job_id: null, piece_bytes: 4, progress: {files: 0, bytes: 0, read: 0, fields: 0, now: null}, fields: [], aside: [], without_picture: [], problem: null});
  const listed = (files: Stored[]) => files.map((file, number) => ({number, path: file.path, bytes: file.bytes, modified: file.modified, received: file.got.length}));
  const send = vi.fn(async (path: string, options: RequestInit = {}): Promise<unknown> => {
    const [, id, rest = ""] = /\/imports(?:\/([^/?]+))?(.*)$/.exec(path) ?? [], method = options.method ?? "GET";
    asked.push(`${method} ${path.replace("/v1/workspaces/w", "")}`);
    if (path.includes("/jobs/")) return {};
    if (!id) {
      if (method === "GET") return [...imports.values()].map(own => own.view);
      const body = JSON.parse(options.body as string), made = `i${imports.size + 1}`;
      plans.push(body.plan);
      imports.set(made, {view: {...view(made), progress: {...view(made).progress, files: body.files.length}}, files: body.files.map((file: Stored) => ({...file, got: []})), ready: []});
      return imports.get(made)!.view;
    }
    const own = imports.get(id)!;
    if (rest.startsWith("/files/")) {
      if (lost > 0) {lost--;throw new ApiError(UNREACHABLE_CODE, 0);}
      const [, number, offset] = /\/files\/(\d+)\?offset=(\d+)/.exec(rest)!, file = own.files[+number];
      expect(+offset).toBe(file.got.length);file.got.push(...new Uint8Array(options.body as ArrayBuffer));
      return {number: +number, received: file.got.length, bytes: file.bytes};
    }
    if (rest === "/files") {
      if (method === "GET") return listed(own.files);
      const wanted = JSON.parse(options.body as string).files as Stored[];
      return wanted.map(one => {let at = own.files.findIndex(file => file.path === one.path && file.bytes === one.bytes && file.modified === one.modified);if (at < 0) at = own.files.push({...one, got: []}) - 1;return listed(own.files)[at];});
    }
    if (rest === "/start") {
      own.view = {...own.view, state: "queued", job_id: `job-${id}`};
      own.ready = own.files.filter(file => file.got.length === file.bytes && /\.(tif|czi)$/.test(file.path)).map(file => file.path);
      return own.view;
    }
    if (rest === "/arrangement") {own.view = {...own.view, state: "queued"};return own.view;}
    if (method === "DELETE") {if (held > 0) {held--;throw new ApiError("import_is_being_read", 409);}imports.delete(id);return {deleted: true};}
    if (silent > 0) {silent--;throw new ApiError(UNREACHABLE_CODE, 0);}
    // Each look finds one image more.
    const from = Number(/fields_from=(\d+)/.exec(rest)?.[1] ?? 0);
    if (own.view.state !== "receiving" && own.view.fields.length < own.ready.length) {
      const path = own.ready[own.view.fields.length];
      own.view = {...own.view, state: "reading", fields: [...own.view.fields, {field_id: `${id}:${path}`, name: null, path, form: "f", replaces: []}]};
    } else if (own.view.state !== "receiving") own.view = {...own.view, state: "done", without_picture: own.files.filter(file => !own.ready.includes(file.path)).map(file => ({why: "not_an_image" as const, reason: "画像ではない", next: null, files: [file.path], needs: []}))};
    own.view = {...own.view, progress: {...own.view.progress, files: own.files.length, read: own.view.state === "done" ? own.files.length : own.view.fields.length, fields: own.view.fields.length}};
    return {...own.view, fields: own.view.fields.slice(from)};
  });
  return {imports, asked, plans, send: send as unknown as <T>(path: string, options?: RequestInit) => Promise<T>, lose: (count: number) => {lost = count;}, silence: (count: number) => {silent = count;}, hold: (count: number) => {held = count;}};
}
const file = (name: string, content = "12345", modified = 1) => new File([content], name, {lastModified: modified});
function set() {
  const own = service(), fields: string[][] = [], waits: number[] = [];
  const imports = createImports({workspace: async () => "w", onFields: () => fields.push([...imports.getSnapshot().arrived]), send: own.send, wait: async ms => {waits.push(ms);}, plan: paths => ({fields: [{name: "a", files: paths.map(path => ({path}))}]})});
  return {...own, imports, fields, waits, state: () => imports.getSnapshot()};
}

describe("images on their way", () => {
  it("sends every file whatever it is, and tells about each image as soon as it is there", async () => {
    const own = set();
    await own.imports.add([file("a.tif"), file("b.czi", "123456789"), file("notes.txt", "")]);
    expect([...own.imports.getSnapshot().views[0].fields].map(({path}) => path)).toEqual(["a.tif", "b.czi"]);
    expect(own.fields).toEqual([["i1:a.tif"], ["i1:a.tif", "i1:b.czi"]]);
    expect(own.state()).toMatchObject({under: null, error: "", unreadable: [], views: [{state: "done", without_picture: [{files: ["notes.txt"]}]}]});
    expect(own.imports && own.asked.filter(line => line.startsWith("PUT")).sort()).toEqual(["PUT /imports/i1/files/0?offset=0", "PUT /imports/i1/files/0?offset=4", "PUT /imports/i1/files/1?offset=0", "PUT /imports/i1/files/1?offset=4", "PUT /imports/i1/files/1?offset=8", "PUT /imports/i1/files/2?offset=0"]);
    expect(own.plans).toEqual([{fields: [{name: "a", files: [{path: "a.tif"}, {path: "b.czi"}, {path: "notes.txt"}]}]}]);
  });
  it("calls a new analysis like the folder that was chosen", () => {
    expect(folderOf(["2026-11-02 Ki67/DMSO/1.czi", "2026-11-02 Ki67/notes.txt"])).toBe("2026-11-02 Ki67");
    expect(folderOf(["1.czi", "2.czi"])).toBeUndefined();
    expect(folderOf(["a/1.czi", "b/2.czi"])).toBeUndefined();
  });
  it("says how far it is", async () => {
    const own = set(), seen: string[] = [];
    own.imports.subscribe(() => {const {under} = own.state();const text = under ? `${under.phase} ${under.done}/${under.of}` : "-";if (seen.at(-1) !== text) seen.push(text);});
    await own.imports.add([file("a.tif"), file("b.tif")]);
    expect(seen).toEqual(["-", "sending 0/2", "sending 1/2", "sending 2/2", "reading 0/2", "reading 1/2", "reading 2/2", "-"]);
  });
  it("asks again after a lost connection, from where the file stopped", async () => {
    const own = set();own.lose(3);
    await own.imports.add([file("a.tif", "123456789")]);
    expect(own.imports.getSnapshot()).toMatchObject({error: "", views: [{state: "done", fields: [{path: "a.tif"}]}]});
    expect(own.waits.slice(0, 3)).toEqual([1000, 2000, 4000]);
  });
  it("goes on without a file that the browser cannot read, and names it", async () => {
    const own = set(), gone = file("gone.tif");
    gone.slice = () => ({arrayBuffer: async () => {throw new DOMException("", "NotReadableError");}}) as unknown as Blob;
    await own.imports.add([gone, file("a.tif")]);
    expect(own.state()).toMatchObject({unreadable: ["gone.tif"], views: [{state: "done", fields: [{path: "a.tif"}]}]});
  });
  it("keeps what arrived when the connection ends, and goes on with the same files", async () => {
    const own = set(), files = [file("a.tif"), file("b.tif")];own.lose(100);
    await own.imports.add(files);
    expect(own.state()).toMatchObject({under: null, error: UNREACHABLE_CODE, views: [{state: "receiving"}]});
    own.lose(0);await own.imports.resume("i1");
    expect(own.state()).toMatchObject({error: "", views: [{state: "done", fields: [{path: "a.tif"}, {path: "b.tif"}]}]});
    expect(own.imports.getSnapshot().views).toHaveLength(1);
  });
  it("completes an import of an earlier visit when its files are chosen again", async () => {
    const own = service(), files = [file("a.tif", "12345", 7), file("b.tif", "12345", 8)], options = {workspace: async () => "w", onFields: () => {}, send: own.send, wait: async () => {}};
    own.lose(100);await createImports(options).add(files);own.lose(0);
    const later = createImports(options);await later.open("w");
    expect(later.getSnapshot().views).toMatchObject([{state: "receiving"}]);
    await later.add([...files, file("c.tif")]);
    expect(own.imports.size).toBe(1);
    expect(later.getSnapshot().views).toMatchObject([{state: "done", fields: [{path: "a.tif"}, {path: "b.tif"}, {path: "c.tif"}]}]);
    // Another day's file of the same name and size is another file, and another import.
    await later.add([file("a.tif", "12345", 9)]);
    expect(own.imports.size).toBe(2);
  });
  it("gives up the import of an earlier visit, and names every other before its first image", async () => {
    const own = set();own.lose(9);
    await own.imports.add([file("a.tif")]);await own.imports.open(null);await own.imports.open("w");
    expect(own.state().views).toMatchObject([{id: "i1", state: "receiving"}]);
    await own.imports.forget("i1");expect(own.state().views).toEqual([]);expect(own.asked.at(-1)).toBe("DELETE /imports/i1");
    own.lose(0);const named: Array<[string, number]> = [];
    await own.imports.add([file("b.tif")], id => named.push([id, own.state().arrived.length]));
    expect(named).toEqual([["i1", 0]]);expect(own.state().arrived).toEqual(["i1:b.tif"]);
  });
  it("follows a reading that runs when the workspace is opened", async () => {
    const own = service(), options = {workspace: async () => "w", send: own.send, wait: async () => {}};
    own.lose(100);await createImports({...options, onFields: () => {}}).add([file("a.tif")]);own.lose(0);
    const stored = own.imports.get("i1")!;stored.files[0].got.push(1, 2, 3, 4, 5);stored.ready = ["a.tif"];stored.view = {...stored.view, state: "queued"};
    const later = createImports({...options, onFields: () => {}});
    await later.open("w");
    expect(later.getSnapshot()).toMatchObject({under: null, arrived: ["i1:a.tif"], views: [{state: "done"}]});
  });
  it("goes on with a reading once more that the connection ended, and says nothing of one that was stopped", async () => {
    const own = set();
    await own.imports.add([file("a.tif")]);
    own.silence(100);await own.imports.use("i1", ["label"]);
    expect(own.state()).toMatchObject({under: null, error: UNREACHABLE_CODE, views: [{state: "queued", fields: [{path: "a.tif"}]}]});
    own.silence(0);await own.imports.resume("i1");
    expect(own.state()).toMatchObject({under: null, error: "", arrived: ["i1:a.tif"], views: [{state: "done"}]});
    let stopped: Promise<void> | null = null;
    const watching = own.imports.subscribe(() => {if (own.state().under?.phase === "reading") stopped ??= own.imports.cancel();});
    await own.imports.use("i1", []);await stopped;watching();
    expect(stopped).not.toBeNull();expect(own.state()).toMatchObject({under: null, error: "", views: [{fields: [{path: "a.tif"}]}]});
  });
  it("keeps an import that begins while the earlier ones are listed", async () => {
    const own = service(), options = {workspace: async () => "w", onFields: () => {}, wait: async () => {}};
    await createImports({...options, send: own.send}).add([file("a.tif")]);
    let answer = () => {};const listing = new Promise<void>(resolve => {answer = resolve;});
    const later = createImports({...options, send: async <T,>(path: string, request?: RequestInit) => {const result = await own.send<T>(path, request);if (path.endsWith("/imports") && !request?.method) await listing;return result;}});
    const opening = later.open("w");await later.add([file("b.tif")]);answer();await opening;
    expect(later.getSnapshot().views).toMatchObject([{id: "i1", fields: [{path: "a.tif"}]}, {id: "i2", fields: [{path: "b.tif"}]}]);
  });
  it("forgets an import that is stopped before it gave an image", async () => {
    const own = set();let release = () => {};
    const slow = file("a.tif");slow.slice = () => ({arrayBuffer: () => new Promise<ArrayBuffer>(resolve => {release = () => resolve(new ArrayBuffer(4));})}) as unknown as Blob;
    const adding = own.imports.add([slow]);
    await vi.waitFor(() => expect(own.state().under?.phase).toBe("sending"));
    await own.imports.cancel();release();await adding;
    expect(own.state()).toMatchObject({under: null, views: [], error: ""});
    expect(own.imports && own.asked.at(-1)).toBe("DELETE /imports/i1");
  });
  it("forgets one that is stopped while it is read, once the reading has let go of it, and keeps one that gave an image", async () => {
    const own = set();own.hold(2);
    /** Stops as soon as this holds, once. */
    const stopWhen = (now: () => boolean) => {let stopping: Promise<void> | null = null, done = false;
      const leave = own.imports.subscribe(() => {if (!done && now()) {done = true;stopping = own.imports.cancel();}});
      return async () => {expect(done).toBe(true);await stopping;leave();};};
    let stopped = stopWhen(() => own.state().under?.phase === "reading");
    await own.imports.add([file("notes.txt")]);await stopped();
    expect(own.asked.filter(line => line.startsWith("DELETE"))).toHaveLength(3);expect(own.state()).toMatchObject({under: null, views: [], error: ""});
    stopped = stopWhen(() => own.state().arrived.length > 0);
    await own.imports.add([file("a.tif"), file("b.tif")]);await stopped();
    expect(own.asked.filter(line => line.startsWith("DELETE"))).toHaveLength(3);expect(own.state().views).toMatchObject([{fields: [{path: "a.tif"}, {path: "b.tif"}]}]);
  });
});
