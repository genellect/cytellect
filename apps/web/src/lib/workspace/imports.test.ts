import {describe, expect, it, vi} from "vitest";
import {ApiError, UNREACHABLE_CODE} from "../api";
import {createImports, folderOf, type ImportView} from "./imports";

interface Stored {path: string; bytes: number; modified?: number | null; got: number[]}
/** The service as the screens meet it: it keeps the bytes, and one image comes of every file that is asked about. */
function service() {
  const imports = new Map<string, {view: ImportView; files: Stored[]; ready: string[]}>(), asked: string[] = [], plans: unknown[] = [];
  let lost = 0;
  const view = (id: string): ImportView => ({id, client_import_id: id, created: 1, version: 0, state: "receiving", job_id: null, piece_bytes: 4, progress: {files: 0, bytes: 0, read: 0, fields: 0, now: null}, fields: [], aside: [], without_picture: [], problem: null});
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
    if (method === "DELETE") {imports.delete(id);return {deleted: true};}
    // Each look finds one image more.
    const from = Number(/fields_from=(\d+)/.exec(rest)?.[1] ?? 0);
    if (own.view.state !== "receiving" && own.view.fields.length < own.ready.length) {
      const path = own.ready[own.view.fields.length];
      own.view = {...own.view, state: "reading", fields: [...own.view.fields, {field_id: `${id}:${path}`, name: null, path, form: "f", replaces: []}]};
    } else if (own.view.state !== "receiving") own.view = {...own.view, state: "done", without_picture: own.files.filter(file => !own.ready.includes(file.path)).map(file => ({why: "not_an_image" as const, reason: "画像ではない", next: null, files: [file.path], numbers: [], kept: false, needs: []}))};
    own.view = {...own.view, progress: {...own.view.progress, files: own.files.length, read: own.view.state === "done" ? own.files.length : own.view.fields.length, fields: own.view.fields.length}};
    return {...own.view, fields: own.view.fields.slice(from)};
  });
  return {imports, asked, plans, send: send as unknown as <T>(path: string, options?: RequestInit) => Promise<T>, lose: (count: number) => {lost = count;}};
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
  it("reads an import of an earlier visit whose files had all arrived, without asking for them", async () => {
    const own = service(), options = {workspace: async () => "w", onFields: () => {}, send: own.send, wait: async () => {}};
    own.lose(100);await createImports(options).add([file("a.tif")]);own.lose(0);own.imports.get("i1")!.files[0].got.push(1, 2, 3, 4, 5);
    const later = createImports(options);await later.open("w");
    expect(later.getSnapshot()).toMatchObject({under: null, error: "", views: [{state: "done", fields: [{path: "a.tif"}]}]});
  });
  it("goes on with the same files, chosen alone or with another folder", async () => {
    const own = service(), options = {workspace: async () => "w", onFields: () => {}, send: own.send, wait: async () => {}};
    const within = (path: string, modified: number) => {const made = file(path.split("/").at(-1)!, "12345", modified);Object.defineProperty(made, "webkitRelativePath", {value: path});return made;};
    own.lose(100);await createImports(options).add([within("exp/DMSO/1.tif", 7), within("exp/ActD/2.tif", 8)]);own.lose(0);
    const later = createImports(options);await later.open("w");await later.add([file("1.tif", "12345", 7), file("2.tif", "12345", 8)]);
    expect(later.getSnapshot().views).toMatchObject([{state: "done", fields: [{path: "exp/DMSO/1.tif"}, {path: "exp/ActD/2.tif"}]}]);
  });
  it("begins anew when other files are chosen before there is an image", async () => {
    const own = service(), options = {workspace: async () => "w", onFields: () => {}, send: own.send, wait: async () => {}};
    own.lose(100);await createImports(options).add([file("a.tif")]);own.lose(0);
    const later = createImports(options);await later.open("w");await later.add([file("other.tif", "123", 5)]);
    expect(later.getSnapshot().views).toMatchObject([{state: "done", fields: [{path: "other.tif"}]}]);expect(later.getSnapshot().views).toHaveLength(1);
  });
  it("ends an import that stopped beside images: these stay, and nothing is asked for any more", async () => {
    const own = set();await own.imports.add([file("a.tif")]);
    own.lose(100);await own.imports.add([file("b.tif", "12345", 2)]);own.lose(0);
    expect(own.state().views.map(({state}) => state)).toEqual(["done", "receiving"]);
    await own.imports.forget("i2");
    expect(own.state()).toMatchObject({error: "", views: [{state: "done", fields: [{path: "a.tif"}]}]});expect(own.state().views).toHaveLength(1);
  });
  it("follows a reading that runs when the workspace is opened", async () => {
    const own = service(), options = {workspace: async () => "w", send: own.send, wait: async () => {}};
    own.lose(100);await createImports({...options, onFields: () => {}}).add([file("a.tif")]);own.lose(0);
    const stored = own.imports.get("i1")!;stored.files[0].got.push(1, 2, 3, 4, 5);stored.ready = ["a.tif"];stored.view = {...stored.view, state: "queued"};
    const later = createImports({...options, onFields: () => {}});
    await later.open("w");
    expect(later.getSnapshot()).toMatchObject({under: null, arrived: ["i1:a.tif"], views: [{state: "done"}]});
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
});
