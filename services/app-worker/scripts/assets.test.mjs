/**
 * Releases one after another, each on a day of its own. The live address is a stand-in that answers from the folder placed by
 * the release before: neither the clock nor the network is used.
 */
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, renameSync, rmSync, statSync, symlinkSync, truncateSync, writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { makeAssets } from "./assets.mjs";

const LIVE = "https://app.example.com", OBJECTS = "https://objects.example.com";
const PARTS = "_next/static", LIST = `${PARTS}/kept.json`;
const HEADERS = `/*
  Referrer-Policy: no-referrer
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Permissions-Policy: camera=(), microphone=(), geolocation=()
  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self' https://objects.example.com; img-src 'self' blob: data:; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'
/_next/static/kept.json
  Cache-Control: no-store
`;

/** The entry of the list for a part with this text: one kept until a day, and one of the version itself. */
const kept = (text, until) => ({ until, sha256: createHash("sha256").update(text).digest("hex") });
const own = (text) => kept(text, null);
const listed = (files) => new Response(JSON.stringify({ files }));

let root, out, dist, site, asked, waited;
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "cytellect-assets-"));
  out = join(root, "out");
  dist = join(root, "dist");
  site = join(root, "site");
});
afterEach(() => rmSync(root, { recursive: true, force: true }));

/** Files by name; a number stands for an empty file of that size. */
function write(folder, files) {
  for (const [name, content] of Object.entries(files)) {
    const file = join(folder, name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, typeof content === "number" ? "" : content);
    if (typeof content === "number") truncateSync(file, content);
  }
}
const read = (folder) => Object.fromEntries(readdirSync(folder, { recursive: true })
  .filter((name) => statSync(join(folder, name)).isFile()).map((name) => [name, readFileSync(join(folder, name), "utf8")]));

const SCREENS = { "404.html": "missing", "index.html": "screen", "version.json": "{}", "workspace/index.html": "analysis" };
const below = (parts) => Object.fromEntries(Object.entries(parts).map(([name, text]) => [`${PARTS}/${name}`, text]));
/** A finished export with these parts (apps/web/scripts/build-cloud.mjs). */
function exported(parts, more = {}) {
  rmSync(out, { recursive: true, force: true });
  write(out, { ...SCREENS, ...below(parts), ...more });
}

/** The live address. `instead` makes other answers by path: a response, an error to throw, or nothing for the usual answer. */
const live = (instead = {}) => async (address, { redirect, signal } = {}) => {
  const path = address.slice(LIVE.length + 1), answer = instead[path]?.(), file = join(site, path);
  expect(address).toBe(`${LIVE}/${path}`);
  expect(signal).toBeInstanceOf(AbortSignal);
  asked.push(path);
  if (answer instanceof Error) throw answer;
  // Whoever follows a redirect finds another site there, with a list of its own.
  if (answer?.status === 302 && redirect !== "manual") return listed({ "a.js": own("a") });
  return answer ?? (existsSync(file) ? new Response(readFileSync(file)) : new Response("missing", { status: 404 }));
};
function make(options = {}) {
  asked = [];
  waited = [];
  const pause = async (time) => { waited.push(time); };
  return makeAssets({ out, dist, objectOrigin: OBJECTS, live: LIVE, today: "2027-02-01", get: live(), pause, ...options });
}
/** Makes the folder for a version with these parts, and places it. */
async function release(today, parts) {
  exported(parts);
  const result = await make({ today });
  rmSync(site, { recursive: true, force: true });
  renameSync(dist, site);
  return { ...result, list: JSON.parse(readFileSync(join(site, LIST), "utf8")).files };
}
/** Whatever the reason, `dist` is gone: neither a half of this release nor the whole of an earlier one can be placed. */
async function stops(code, options) {
  write(dist, { "index.html": "an earlier run" });
  await expect(make(options)).rejects.toThrow(new Error(code));
  expect(existsSync(dist)).toBe(false);
}

describe("the parts of earlier versions", () => {
  it("stay for 14 days after the release that no longer uses them, and are gone on the 15th", async () => {
    const shared = { "chunks/shared.js": "shared", "media/icon.0~a_b-c.svg": "icon" };
    const both = { "chunks/shared.js": own("shared"), "media/icon.0~a_b-c.svg": own("icon") };
    expect(await release("2027-01-01", { ...shared, "chunks/a.js": "a", "1111/_buildManifest.js": "1" })).toEqual({
      files: 9, kept: 0, first: true, list: { ...both, "chunks/a.js": own("a"), "1111/_buildManifest.js": own("1") },
    });
    expect(asked).toEqual([LIST]);

    // The first version has run for a month.
    const first = { "chunks/a.js": kept("a", "2027-02-15"), "1111/_buildManifest.js": kept("1", "2027-02-15") };
    expect(await release("2027-02-01", { ...shared, "chunks/b.js": "b" })).toEqual({
      files: 10, kept: 2, first: false, list: { ...both, "chunks/b.js": own("b"), ...first },
    });
    expect(read(site)).toEqual({
      ...SCREENS, ...below({ ...shared, "chunks/a.js": "a", "chunks/b.js": "b", "1111/_buildManifest.js": "1" }),
      [LIST]: expect.any(String), _headers: HEADERS,
    });

    // The 14th day. A day that was set stays.
    expect(await release("2027-02-15", { ...shared, "chunks/c.js": "c" })).toEqual({
      files: 11, kept: 3, first: false, list: { ...both, "chunks/c.js": own("c"), ...first, "chunks/b.js": kept("b", "2027-03-01") },
    });
    expect(read(site)).toMatchObject(below({ "chunks/a.js": "a", "chunks/b.js": "b", "1111/_buildManifest.js": "1" }));

    // The 15th.
    expect(await release("2027-02-16", { ...shared, "chunks/d.js": "d" })).toEqual({
      files: 10, kept: 2, first: false,
      list: { ...both, "chunks/d.js": own("d"), "chunks/b.js": kept("b", "2027-03-01"), "chunks/c.js": kept("c", "2027-03-02") },
    });
    expect(asked.sort()).toEqual([`${PARTS}/chunks/b.js`, `${PARTS}/chunks/c.js`, LIST]);
    expect(existsSync(join(site, PARTS, "chunks/a.js"))).toBe(false);
  });

  it("are the release's own again when it goes back to them, and those of the version it withdraws stay", async () => {
    await release("2027-02-01", { "a.js": "a" });
    expect((await release("2027-02-10", { "b.js": "b" })).list).toEqual({ "b.js": own("b"), "a.js": kept("a", "2027-02-24") });
    expect((await release("2027-02-11", { "a.js": "a" })).list).toEqual({ "a.js": own("a"), "b.js": kept("b", "2027-02-25") });
  });

  it("all come along, however many they are", async () => {
    const many = Object.fromEntries(Array.from({ length: 20 }, (_, n) => [`chunks/${n}.js`, `part ${n}`]));
    await release("2027-02-01", many);
    expect(await release("2027-02-02", { "a.js": "a" })).toMatchObject({ kept: 20 });
    expect(read(site)).toMatchObject(below(many));
  });

  it("bring nothing into the new list but their day and hash", async () => {
    await release("2027-01-01", { "a.js": "a" });
    exported({ "b.js": "b" });
    await make({ get: live({ [LIST]: () => listed({ "a.js": { ...kept("a", "2027-02-03"), more: "?" } }) }) });
    expect(JSON.parse(read(dist)[LIST])).toEqual({ files: { "b.js": own("b"), "a.js": kept("a", "2027-02-03") } });
  });
});

describe("a release that cannot tell which parts are in use", () => {
  const failure = (cause) => new TypeError("fetch failed", { cause });
  const part = own("a"), { sha256 } = part;
  beforeEach(async () => {
    await release("2027-01-01", { "a.js": "a" });
    exported({ "b.js": "b" });
  });

  it.each([
    [500, () => new Response("", { status: 500 })],
    [403, () => new Response("", { status: 403 })],
    [302, () => new Response("", { status: 302 })],
    ["ENOTFOUND", () => failure({ code: "ENOTFOUND" })],
    ["UND_ERR_SOCKET", () => new Response(new ReadableStream({ pull: (body) => body.error(failure({ code: "UND_ERR_SOCKET" })) }))],
    ["unreachable", () => failure()],
  ])("stops when the list does not come: %s", async (state, answer) => {
    await stops(`previous_list_unavailable_${state}`, { get: live({ [LIST]: answer }) });
    expect(asked).toEqual([LIST, LIST, LIST]);
    expect(waited).toEqual([1_000, 4_000]);
  });

  it.each(["", "<html>", "null", "{}", '{"files":1}', '{"files":{}}'])("stops when the answer is no list: %j", async (text) => {
    await stops("previous_list_invalid", { get: live({ [LIST]: () => new Response(text) }) });
  });

  it.each([
    null, {}, { until: null }, { sha256 }, { until: null, sha256: sha256.slice(1) }, { until: null, sha256: `${sha256}0` },
    { until: "", sha256 }, { until: "2027-02", sha256 }, { until: "2027-02-15T00:00:00Z", sha256 },
  ])("stops when one entry is not right: %j", async (entry) => {
    await stops("previous_list_invalid", { get: live({ [LIST]: () => listed({ "a.js": part, "b.js": entry }) }) });
  });

  it.each([
    "", ".", "..", "../a.js", "chunks/../../a.js", "./a.js", "chunks/./a.js", "chunks//a.js", "chunks/", "/etc/a.js",
    "//other.example.com/a.js", "https://other.example.com/a.js", "%2e%2e/a.js", "chunks%2fa.js", "..\\a.js", "chunks\\a.js",
    "a.js?x=1", "a.js#x", "a:b.js", "a b.js", "a.js\n", "é.js",
  ])("takes no name but a plain one: %j", async (name) => {
    await stops("previous_list_invalid", { get: live({ [LIST]: () => listed({ [name]: part }) }) });
    expect(asked).toEqual([LIST]);
  });

  it("stops when a part does not come, or is not the one in the list", async () => {
    const answers = (answer) => ({ get: live({ [`${PARTS}/a.js`]: answer }) });
    await stops("previous_file_unavailable_404_a.js", answers(() => new Response("a", { status: 404 })));
    await stops("previous_file_unavailable_unreachable_a.js", answers(() => failure()));
    await stops("previous_file_changed_a.js", answers(() => new Response("b")));
  });

  it("asks up to three times before it stops, for the list and for a part", async () => {
    // Another answer at the first and the second try, and the usual one from then on.
    const late = (...answers) => () => answers.shift()?.();
    const list = late(() => failure({ code: "ECONNRESET" }), () => new Response("", { status: 503 }));
    // For a moment after a release, a place can still have the version before it.
    const missing = late(() => new Response("", { status: 404 }), () => new Response("", { status: 404 }));
    expect(await make({ get: live({ [LIST]: list, [`${PARTS}/a.js`]: missing }) })).toMatchObject({ kept: 1, first: false });
    expect(asked).toEqual([LIST, LIST, LIST, `${PARTS}/a.js`, `${PARTS}/a.js`, `${PARTS}/a.js`]);
    expect(waited).toEqual([1_000, 4_000, 1_000, 4_000]);
    expect(read(dist)).toMatchObject(below({ "a.js": "a", "b.js": "b" }));
  });

  it("takes nothing over when it is told so, and asks for nothing", async () => {
    expect(await make({ live: "none" })).toEqual({ files: 6, kept: 0, first: true });
    expect(asked).toEqual([]);
    expect(read(dist)).toEqual({ ...read(out), [LIST]: JSON.stringify({ files: { "b.js": own("b") } }), _headers: HEADERS });
  });
});

describe("the folder", () => {
  it("replaces that of an earlier run, and what a run that was cut off has left", async () => {
    exported({ "a.js": "a" });
    for (const folder of [dist, `${dist}.partial`]) write(folder, { "index.html": "an earlier run", "old.html": "" });
    expect(await make({ dist: `${dist}/` })).toEqual({ files: 6, kept: 0, first: true });
    expect(read(dist)).toEqual({ ...read(out), [LIST]: JSON.stringify({ files: { "a.js": own("a") } }), _headers: HEADERS });
    expect(existsSync(`${dist}.partial`)).toBe(false);
  });

  it("leaves the export as it was, behind a link too", async () => {
    exported({ "a.js": "a" });
    const before = read(out);
    renameSync(out, join(root, "export"));
    symlinkSync(join(root, "export"), out);
    await make();
    expect(read(join(root, "export"))).toEqual(before);
  });

  it("is not removed when it holds something else", async () => {
    for (const folder of [dist, `${dist}.partial`]) write(folder, { "package.json": "{}" });
    await expect(make()).rejects.toThrow(new Error("dist_is_another_folder"));
    for (const folder of [dist, `${dist}.partial`]) expect(read(folder)).toEqual({ "package.json": "{}" });
  });

  it.each(["out", "out/", ".", "out/dist"])("is neither the export, nor above or in it: %s", async (folder) => {
    exported({ "a.js": "a" });
    write(root, { "index.html": "" });
    const before = read(root);
    await expect(make({ dist: join(root, folder) })).rejects.toThrow(new Error("dist_is_another_folder"));
    expect(read(root)).toEqual(before);
  });

  it.each(["dist.partial", "dist.partial/out"])("is not made from its own unfinished folder: %s", async (folder) => {
    exported({ "a.js": "a" });
    const given = join(root, folder);
    mkdirSync(dirname(given), { recursive: true });
    renameSync(out, given);
    const before = read(root);
    await expect(make({ out: given })).rejects.toThrow(new Error("dist_is_another_folder"));
    expect(read(root)).toEqual(before);
  });

  it("can stand beside an export whose name begins the same", async () => {
    exported({ "a.js": "a" });
    expect(await make({ dist: `${out}-dist` })).toMatchObject({ files: 6 });
  });

  it("is not made from an export that was cut off", async () => {
    exported({ "a.js": "a" });
    rmSync(join(out, "version.json"));
    await stops("export_unfinished");
  });

  it("has no part with a name that the next release would refuse", async () => {
    exported({ "chunks/[id].js": "a" });
    await stops("part_name_unsupported_chunks/[id].js");
  });

  it("has no file over 25 MiB", async () => {
    const limit = 25 * 1024 * 1024;
    exported({ "a.js": "a" }, { "samples/large.bin": limit });
    expect(await make()).toMatchObject({ files: 7 });
    write(out, { "samples/large.bin": limit + 1 });
    await stops("file_too_large_samples/large.bin");
  });

  it("has no more than 20,000 files, not counting _headers", { timeout: 60_000 }, async () => {
    // With the screens, one part and the list.
    exported({ "a.js": "a" }, Object.fromEntries(Array.from({ length: 20_000 - 6 }, (_, n) => [`samples/${n}`, ""])));
    expect(await make()).toMatchObject({ files: 20_000 });
    write(out, { "samples/more": "" });
    await stops("too_many_files_20001");
  });

  it.each([
    "http://a.example.com", "a.example.com", "https://localhost", "https://a.example.com/", "https://a.example.com/b",
    "https://a.example.com?b", "https://a.example.com:8443", "https://b@a.example.com", "https://*.example.com", "https://A.example.com",
    "https://a.example.com https://b.example.com", "https://a.example.com; script-src *", "https://a.example.com\n", " https://a.example.com",
    "", undefined,
  ])("is made with no address but https and a host: %j", async (address) => {
    exported({ "a.js": "a" });
    await stops("object_origin_invalid", { objectOrigin: address });
    await stops("live_address_invalid", { live: address });
    expect(asked).toEqual([]);
  });
});

describe("the command", () => {
  /** Runs it with a stand-in for fetch, which is told what it does with the address, and for the waits, which take no time. */
  function run(fetch, args = ["--out", out, "--dist", dist, "--object-origin", OBJECTS, "--live", LIVE]) {
    write(root, { "fetch.mjs": `globalThis.setTimeout = setImmediate; globalThis.fetch = async (address) => { ${fetch} };` });
    const { status, stdout, stderr } = spawnSync(process.execPath, [
      "--import", join(root, "fetch.mjs"), fileURLToPath(new URL("./assets.mjs", import.meta.url)), ...args,
    ], { encoding: "utf8" });
    return { status, stdout, stderr };
  }
  beforeEach(() => exported({ "a.js": "a" }));

  it("makes the folder and says what is in it", () => {
    expect(run(`return new Response("", { status: address === "${LIVE}/${LIST}" ? 404 : 500 });`))
      .toEqual({ status: 0, stdout: '{"assets":{"files":6,"kept":0,"first":true}}\n', stderr: "" });
    expect(readFileSync(join(dist, "_headers"), "utf8")).toBe(HEADERS);
  });

  it("names the reason of a failure and no address", () => {
    expect(run('throw new TypeError("fetch failed", { cause: { code: "ENOTFOUND", message: `getaddrinfo ENOTFOUND ${address}` } });'))
      .toEqual({ status: 1, stdout: "", stderr: "previous_list_unavailable_ENOTFOUND\n" });
    expect(existsSync(dist)).toBe(false);
  });

  it.each([
    ["without a name for a value", () => ["--out", out, "--dist", dist, "--object-origin", OBJECTS, LIVE]],
    ["with an option that there is not", () => ["--out", out, "--dist", dist, `--alive=${LIVE}`]],
    ["without a value", () => ["--out", out, "--dist", dist, "--object-origin", OBJECTS, "--live"]],
    ["without a folder", () => ["--out", out, "--object-origin", OBJECTS, "--live", LIVE]],
  ])("does nothing %s, and names no address then either", (_, args) => {
    write(dist, { "index.html": "an earlier run" });
    expect(run("throw new Error(address);", args())).toEqual({ status: 1, stdout: "", stderr: "arguments_invalid\n" });
    expect(read(dist)).toEqual({ "index.html": "an earlier run" });
  });
});
