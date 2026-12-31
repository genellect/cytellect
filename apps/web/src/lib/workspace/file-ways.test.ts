import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {ApiError, UNREACHABLE_CODE} from "../api";
import {toStorage} from "./file-ways";
import {createImportService} from "./import-service.fixture";
import {createWorld, sending} from "./import-world.fixture";
import {createImports} from "./imports";

describe("the PC edition", () => {
  it("asks for what it always asked for: the same requests in the same order, with the same headers and the same bytes", async () => {
    const service = createImportService<string>({find: files => ({image: files[0].path}), pieceBytes: 4}), sent: string[] = [];
    let lost = true;
    const imports = createImports({workspace: async () => "w", onFields: () => {}, claims: {take: async () => true, leave: () => {}, others: async () => new Set(), before: () => false}, wait: async ms => {sent.push(`(${ms} ms)`);service.work();},
      send: async <T,>(path: string, options: RequestInit = {}) => {
        const {method = "GET", body, headers} = options;
        sent.push([method, path, ...Object.entries(headers ?? {}).flat(), ...(body instanceof ArrayBuffer ? [new TextDecoder().decode(body)] : [])].join(" "));
        const answer = service.answer(method, path.replace("/v1/workspaces/w", ""), typeof body === "string" ? JSON.parse(body) : body);
        // The answer to one piece is lost.
        if (lost && path.endsWith("files/0?offset=4")) {lost = false;throw new ApiError(UNREACHABLE_CODE, 0);}
        return answer as T;
      }});
    await imports.open("w");
    await imports.add([["large.tif", "0123456789"], ["small.tif", "abc"], ["empty.tif", ""], ["even.tif", "01234567"], ["b.tif", "xy"], ["c.tif", "xyz"]].map(([name, content]) => new File([content], name, {lastModified: 1})));
    expect(sent.join("\n")).toMatchInlineSnapshot(`
      "GET /v1/workspaces/w/imports
      POST /v1/workspaces/w/imports
      PUT /v1/workspaces/w/imports/i1/files/2?offset=0 Content-Type application/octet-stream 
      PUT /v1/workspaces/w/imports/i1/files/4?offset=0 Content-Type application/octet-stream xy
      PUT /v1/workspaces/w/imports/i1/files/1?offset=0 Content-Type application/octet-stream abc
      PUT /v1/workspaces/w/imports/i1/files/5?offset=0 Content-Type application/octet-stream xyz
      PUT /v1/workspaces/w/imports/i1/files/3?offset=0 Content-Type application/octet-stream 0123
      PUT /v1/workspaces/w/imports/i1/files/0?offset=0 Content-Type application/octet-stream 0123
      PUT /v1/workspaces/w/imports/i1/files/3?offset=4 Content-Type application/octet-stream 4567
      PUT /v1/workspaces/w/imports/i1/files/0?offset=4 Content-Type application/octet-stream 4567
      (1000 ms)
      PUT /v1/workspaces/w/imports/i1/files/0?offset=4 Content-Type application/octet-stream 4567
      PUT /v1/workspaces/w/imports/i1/files/0?offset=8 Content-Type application/octet-stream 89
      POST /v1/workspaces/w/imports/i1/start
      (400 ms)
      GET /v1/workspaces/w/imports/i1
      (400 ms)
      GET /v1/workspaces/w/imports/i1
      (400 ms)
      GET /v1/workspaces/w/imports/i1?fields_from=1
      (400 ms)
      GET /v1/workspaces/w/imports/i1?fields_from=2
      (400 ms)
      GET /v1/workspaces/w/imports/i1?fields_from=3
      (400 ms)
      GET /v1/workspaces/w/imports/i1?fields_from=4
      (400 ms)
      GET /v1/workspaces/w/imports/i1?fields_from=5
      (400 ms)
      GET /v1/workspaces/w/imports/i1?fields_from=6
      GET /v1/workspaces/w/imports/i1"
    `);
  });
});

describe("the Web service", () => {
  beforeEach(() => {sending.by = "storage";});
  afterEach(() => {sending.by = "api";vi.unstubAllGlobals();});
  async function opened(world = createWorld()) {
    const window = world.window(), asked = (of: string) => world.log.filter(line => line.startsWith(`${window.number}: request ${of}`)).map(line => line.slice(11));
    void window.imports.open("w");await world.rest();
    return {world, window, asked, item: () => window.state().items[0], stored: () => world.service.imports()[0].files.map(({content}) => new TextDecoder().decode(content)),
      add: (...files: Array<[string, string]>) => {void window.imports.add(files.map(([path, content]) => world.file(path, content)));},
      async until(now: () => boolean) {for (let turn = 0; !now(); turn++) {expect(turn).toBeLessThan(2000);if (!await world.next() && !now()) throw new Error("Nothing is left to happen.");}}};
  }
  const LONG = "image 1234567890"; // four pieces

  it("sends each byte once, and only to the storage", async () => {
    const {world, asked, add, stored, item} = await opened();
    add(["a.tif", LONG], ["b.tif", "im"], ["c.tif", ""]);await world.rest();
    expect(item()).toMatchObject({stage: "done", failed: [], error: ""});expect(stored()).toEqual([LONG, "im", ""]);
    expect(asked("PUT").sort()).toEqual(["PUT /imports/i1/files/0?offset=0", "PUT /imports/i1/files/0?offset=12", "PUT /imports/i1/files/0?offset=4", "PUT /imports/i1/files/0?offset=8", "PUT /imports/i1/files/1?offset=0", "PUT /imports/i1/files/2?offset=0"]);
    expect(asked("POST").every(line => /\/(imports|addresses|arrived|start)$/.test(line))).toBe(true);
  });
  it("asks for new addresses without a word when the ones that it has are too old", async () => {
    const {world, asked, add, stored, item, until} = await opened(), start = world.time();
    add(["a.tif", LONG]);await until(() => asked("PUT").length === 1);world.service.expire();
    await until(() => item().stage !== "sending");
    expect(world.time()).toBe(start);expect(item().error).toBe("");await world.rest();
    expect(stored()).toEqual([LONG]);expect(asked("PUT").filter(line => line.endsWith("offset=4"))).toHaveLength(2);
  });
  it.each([["a.tif", "im", 0], ["a.tif", LONG, 12]])("does not send again what came though its answer was lost (%s, %s)", async (path, content, offset) => {
    const {world, asked, add, stored, until} = await opened();
    add([path, content]);await until(() => world.pending().some(({what, kind}) => kind === "answer" && what.endsWith(`offset=${offset}`)));
    world.cut = true;await world.next();world.cut = false;await world.rest();
    expect(stored()).toEqual([content]);expect(asked("PUT").filter(line => line.endsWith(`offset=${offset}`))).toHaveLength(1);
  });
  it("goes on after the page was closed before the service heard that the file is there", async () => {
    const {world, window, add, until} = await opened();
    add(["a.tif", "im"], ["b.tif", LONG]);await until(() => world.pending().some(({what}) => what.includes("arrived")) && world.log.some(line => line.endsWith("answer PUT /imports/i1/files/1?offset=12")));
    world.close(window);world.log.length = 0;
    const next = await opened(world);
    expect(next.item()).toMatchObject({stage: "waiting"});
    next.add(["a.tif", "im"], ["b.tif", LONG]);await world.rest();
    expect(next.asked("PUT")).toEqual([]);expect(next.stored()).toEqual(["im", LONG]);expect(next.item()).toMatchObject({stage: "done"});
  });
  it("takes a file as sent that cannot be read once more only to say what it holds", async () => {
    const {world, window, asked, stored, item, until} = await opened(), file = world.file("a.tif", LONG);
    void window.imports.add([file]);await until(() => asked("PUT").length === 4);world.unreadable.add("a.tif");await world.rest();
    expect(item()).toMatchObject({stage: "done", failed: [], error: ""});expect(stored()).toEqual([LONG]);
  });
  it("sends a file from its beginning when the storage has thrown its parts away", async () => {
    const {world, window, asked, add, until} = await opened();
    add(["a.tif", LONG]);await until(() => asked("PUT").length === 3);world.close(window);world.service.forget();world.log.length = 0;
    const next = await opened(world);next.add(["a.tif", LONG]);await world.rest();
    expect(next.asked("PUT")).toHaveLength(4);expect(next.stored()).toEqual([LONG]);
  });
  it("stops with a word of its own when only the storage cannot be reached, and goes on from there", async () => {
    const {world, window, add, stored, item, until, asked} = await opened();
    add(["a.tif", LONG], ["b.tif", "im"]);await until(() => asked("PUT").length === 3);world.cut = true;await world.rest(60_000);
    expect(item()).toMatchObject({stage: "stopped", error: "upload_storage_unreachable", failed: []});expect(world.time()).toBeGreaterThanOrEqual(15_000);
    world.cut = false;void window.imports.resume(item().key);await world.rest();
    expect(item()).toMatchObject({stage: "done", error: ""});expect(stored()).toEqual([LONG, "im"]);
  });
  it("takes a file as sent only when the service has noted it: what the storage does not put together goes on alone, and is not sent twice", async () => {
    const {world, window, asked, add, stored, item, until} = await opened();
    world.service.refusing.add("a.tif");add(["a.tif", LONG], ["b.tif", "image 1234567bb"], ["c.tif", "im"]);
    await until(() => asked("POST").filter(line => line.endsWith("/arrived")).length >= 3);
    expect(item()).toMatchObject({stage: "sending", missing: []});world.service.refusing.clear();await world.rest();
    expect(stored()).toEqual([LONG, "image 1234567bb", "im"]);expect(asked("PUT")).toHaveLength(9);expect(item()).toMatchObject({stage: "done", failed: [], error: ""});
    // One that stays so ends alone, with its reason, and is tried again with a press.
    const start = world.time();world.service.refusing.add("d.tif");add(["d.tif", "image 1234567dd"], ["e.tif", "image 1234567ee"]);await world.rest();
    const last = window.state().items[1];
    expect(world.time() - start).toBeGreaterThanOrEqual(15_000);
    expect(last).toMatchObject({stage: "done", error: "", failed: [{path: "d.tif", why: "import_piece_missing"}], holds: true, view: {fields: [{path: "e.tif"}]}});
    world.service.refusing.clear();void window.imports.resume(last.key);await world.rest();
    expect(window.state().items[1]).toMatchObject({failed: [], view: {fields: [{path: "e.tif"}, {path: "d.tif"}]}});expect(asked("PUT")).toHaveLength(17);expect(window.state().items[1].stage).toBe("done");
  });
  it("sends a part again that the storage has lost before the file was put together", async () => {
    const {world, asked, add, stored, until} = await opened();
    add(["a.tif", LONG]);await until(() => world.pending().some(({what, kind}) => kind === "request" && what.endsWith("/arrived")));
    world.service.lose("i1", 0, 4);await world.rest();
    expect(stored()).toEqual([LONG]);expect(asked("PUT").filter(line => line.endsWith("offset=4"))).toHaveLength(2);expect(asked("PUT")).toHaveLength(5);
  });
  it("does not use an address whose time is over: a part is not sent only to be refused, whatever the date of the computer", async () => {
    let clock = 0, count = 0;const asked: string[] = [], sent: Array<[string, number]> = [], given = new Map<string, number>();
    // A part takes six minutes, and an address is good for 15.
    const way = toStorage(async url => {sent.push([url, clock - given.get(url)!]);clock += 6 * 60_000;return 200;}, () => clock), file = new File(["0123456789ab"], "a.tif");
    let there = 0;
    const carry = way.open({place: "", pieceBytes: 4, signal: new AbortController().signal, wait: async () => {}, ask: async <T,>(path: string) => {
      asked.push(path);there = sent.length * 2;
      if (path === "/arrived") return [{number: 0, received: there, bytes: 12}] as T;
      return [{number: 0, received: there, url_expires: 1, parts: Array.from({length: (12 - there) / 2}, (_, at) => {const url = String(++count);given.set(url, clock);return {offset: there + 2 * at, bytes: 2, url, headers: {}};})}] as T;
    }});
    for (let at = 0; at < 12;) at = await carry(0, file, at);
    expect(sent.map(([, age]) => age / 60_000)).toEqual([0, 6, 12, 0, 6, 12]);expect(asked).toEqual(["/addresses", "/addresses", "/arrived"]);
  });
  it("ends one file alone that the storage never takes while others get through", async () => {
    const {world, window, asked, add, stored, item} = await opened();
    world.service.refused.add("a.tif");add(["a.tif", "im"], ["b.tif", LONG], ["c.tif", "image 1234567cc"]);await world.rest();
    expect(item()).toMatchObject({stage: "done", error: "", failed: [{path: "a.tif", why: "import_failed"}], holds: true});expect(stored()).toEqual(["", LONG, "image 1234567cc"]);
    world.service.refused.clear();world.log.length = 0;void window.imports.resume(item().key);await world.rest();
    expect(asked("PUT")).toEqual(["PUT /imports/i1/files/0?offset=0"]);expect(item()).toMatchObject({stage: "done", failed: [], holds: false});
  });
  it("sends nothing more once it is stopped", async () => {
    const {world, window, add, item, until, asked} = await opened();
    add(...Array.from({length: 30}, (_, at): [string, string] => [`${at}.tif`, LONG]));await until(() => asked("PUT").length === 9);
    void window.imports.cancel();await world.settle();const sent = asked("PUT").length;await world.rest();
    expect(asked("PUT")).toHaveLength(sent);expect(item()?.stage ?? "gone").not.toBe("sending");
  });
  it("asks the service seldom for 1,000 files, and has four of them in its hands at a time", async () => {
    let held = 0, most = 0;const files = Array.from({length: 1000}, () => ({size: 2, slice: () => ({size: 2, arrayBuffer: async () => {most = Math.max(most, ++held);return new ArrayBuffer(2);}})}) as unknown as File), asked: string[] = [], sent = new Set<string>();
    const way = toStorage(async url => {await new Promise(resolve => setTimeout(resolve));held--;sent.add(url);return 200;}), later = <T,>(answer: T) => new Promise<T>(resolve => setTimeout(() => resolve(answer), 5));
    const carry = way.open({place: "", pieceBytes: 4, signal: new AbortController().signal, wait: async () => {}, ask: async <T,>(path: string, {body}: RequestInit) => {
      asked.push(path);
      return later((JSON.parse(String(body)) as {numbers: number[]}).numbers.map(number => path === "/arrived" ? {number, received: 2, bytes: 2} : {number, received: 0, url_expires: 0, parts: [{offset: 0, bytes: 2, url: String(number), headers: {}}]}) as T);
    }});
    const waiting = files.map((_, number) => number);
    await Promise.all(Array.from({length: way.files}, async () => {for (let number = waiting.shift(); number !== undefined; number = waiting.shift()) expect(await carry(number, files[number], 0)).toBe(2);}));
    expect(sent.size).toBe(1000);expect(most).toBe(4);expect(asked.length).toBeLessThan(500);
  });
  it("tells the storage nothing of who asks", async () => {
    const calls: Array<[string, RequestInit]> = [];
    vi.stubGlobal("fetch", async (url: string, options: RequestInit) => {calls.push([url, options]);return new Response(null, {status: 200});});
    const carry = toStorage().open({place: "", pieceBytes: 4, signal: new AbortController().signal, wait: async () => {}, ask: async <T,>(path: string) => [path === "/arrived" ? {number: 0, received: 2, bytes: 2}
      : {number: 0, received: 0, url_expires: 0, parts: [{offset: 0, bytes: 2, url: "https://objects.example.com/a", headers: {"content-type": "application/octet-stream", "if-none-match": "*"}}]}] as T});
    await carry(0, new File(["im"], "a.tif"), 0);
    expect(calls).toMatchObject([["https://objects.example.com/a", {method: "PUT", credentials: "omit", referrerPolicy: "no-referrer", headers: {"content-type": "application/octet-stream", "if-none-match": "*"}}]]);
  });
});
