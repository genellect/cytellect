/**
 * Makes the folder that a release of the Web service places: the exported screens (docs/web.md, "Web service build"), their
 * headers, and the parts of earlier versions, which a page opened before the release may still load.
 *
 * Its messages name files and states, never an address: the log of a release is public.
 */
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

/** The scripts and styles of the screens, named by their content, and the list of them that every release leaves for the next. */
const PARTS = "_next/static", LIST = `${PARTS}/kept.json`;
/** For how long a part stays after the release that no longer uses it. */
const DAYS = 14;
/** The waits before the second and the third try. A release asks for up to hundreds of parts: one lost connection does not stop it. */
const WAITS = [1_000, 4_000];
/** Cloudflare's limits for one version of a Worker: the size of a file, and the number of files. */
const MAX_BYTES = 25 * 1024 * 1024, MAX_FILES = 20_000;

/** https and the name of a host, nothing else: one address goes into the policy of every page, the other in front of a path. */
const ADDRESS = /^https:\/\/[a-z0-9-]+(\.[a-z0-9-]+)+$/;
/** A plain name below PARTS, spelled the same in a folder and in an address. */
const isName = (name) => name.split("/").every((word) => /^[\w.~-]+$/.test(word) && !/^\.+$/.test(word));
/** An entry of the list. `until` is the last day (UTC) for which a part of an earlier version is kept, null for the version's own. */
const isPart = ([name, part]) => isName(name) && /^[0-9a-f]{64}$/.test(part?.sha256)
  && (part.until === null || /^\d{4}-\d\d-\d\d$/.test(part.until));

/**
 * The values of the other builds (apps/web/next.config.ts), with the object store, to which the browser sends images directly.
 * That a browser may keep a part for good stands not here: Cloudflare puts these headers on a 404 too, and one from the seconds in
 * which a release spreads would stay for a year. The entry says it (src/index.ts, `file`).
 */
const headers = (objectOrigin) => `/*
  Referrer-Policy: no-referrer
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Permissions-Policy: camera=(), microphone=(), geolocation=()
  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self' ${objectOrigin}; img-src 'self' blob: data:; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'
/${LIST}
  Cache-Control: no-store
`;

const digest = (bytes) => createHash("sha256").update(bytes).digest("hex");
const filesIn = (folder) => readdirSync(folder, { recursive: true }).filter((name) => statSync(join(folder, name)).isFile());

/** What an address answers: a status, or the reason why there is no answer. A redirect is not followed to another site. */
async function ask(address, get) {
  try {
    const answer = await get(address, { redirect: "manual", signal: AbortSignal.timeout(30_000) });
    return { state: answer.status, bytes: Buffer.from(await answer.arrayBuffer()) };
  } catch (error) {
    return { state: error.cause?.code ?? "unreachable" };
  }
}

/** The same, asked again while it is none of the `expected` states. */
async function load(address, expected, { get, pause }) {
  let answer = await ask(address, get);
  for (const wait of WAITS) {
    if (expected.includes(answer.state)) break;
    await pause(wait);
    answer = await ask(address, get);
  }
  return answer;
}

/** The list of the live version, null before the first release. A release that cannot read it stops: it would drop parts in use. */
async function listed(live, network) {
  const { state, bytes } = await load(`${live}/${LIST}`, [200, 404], network);
  if (state === 404) return null;
  if (state !== 200) throw new Error(`previous_list_unavailable_${state}`);
  let parts = [];
  try { parts = Object.entries(JSON.parse(bytes).files); } catch { /* Not a list. */ }
  if (!parts.length || !parts.every(isPart)) throw new Error("previous_list_invalid");
  return parts;
}

/**
 * Makes `dist` of the export `out`. `live` is the address of the live version, or "none" to take nothing over from it, when it
 * cannot be read or trusted. `today` is a day in UTC.
 */
export async function makeAssets({
  out, dist, objectOrigin, live, today = new Date().toISOString().slice(0, 10),
  get = fetch, pause = (time) => new Promise((done) => { setTimeout(done, time); }),
}) {
  const source = resolve(out), whole = resolve(dist), unfinished = `${whole}.partial`;
  const within = (folder, other) => (folder + sep).startsWith(other + sep);
  if (within(source, whole) || within(whole, source) || within(source, unfinished)
    || (existsSync(whole) && !existsSync(join(whole, "index.html")))) throw new Error("dist_is_another_folder");
  // What is in `dist` can be released, so at every moment it is whole or not there. That of an earlier run goes first.
  rmSync(unfinished, { recursive: true, force: true });
  if (existsSync(whole)) {
    renameSync(whole, unfinished);
    rmSync(unfinished, { recursive: true });
  }
  if (!ADDRESS.test(objectOrigin)) throw new Error("object_origin_invalid");
  if (live !== "none" && !ADDRESS.test(live)) throw new Error("live_address_invalid");
  // The build writes this file last.
  if (!existsSync(join(out, "version.json"))) throw new Error("export_unfinished");

  cpSync(out, unfinished, { recursive: true, dereference: true });
  const own = new Map();
  for (const name of filesIn(join(unfinished, PARTS))) {
    // The next release would refuse a list with this name.
    if (!isName(name)) throw new Error(`part_name_unsupported_${name}`);
    own.set(name, { until: null, sha256: digest(readFileSync(join(unfinished, PARTS, name))) });
  }

  const network = { get, pause }, before = live === "none" ? null : await listed(live, network);
  const last = new Date(Date.parse(today) + DAYS * 86_400_000).toISOString().slice(0, 10);
  const kept = [];
  for (const [name, part] of before ?? []) {
    const until = part.until ?? last;
    if (!own.has(name) && until >= today) kept.push([name, { until, sha256: part.sha256 }]);
  }
  const keep = async ([name, { sha256 }]) => {
    const { state, bytes } = await load(`${live}/${PARTS}/${name}`, [200], network), file = join(unfinished, PARTS, name);
    if (state !== 200) throw new Error(`previous_file_unavailable_${state}_${name}`);
    if (digest(bytes) !== sha256) throw new Error(`previous_file_changed_${name}`);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, bytes);
  };
  for (let at = 0; at < kept.length; at += 8) await Promise.all(kept.slice(at, at + 8).map(keep));
  writeFileSync(join(unfinished, LIST), JSON.stringify({ files: Object.fromEntries([...own, ...kept]) }));

  const files = filesIn(unfinished), large = files.find((name) => statSync(join(unfinished, name)).size > MAX_BYTES);
  if (large) throw new Error(`file_too_large_${large}`);
  if (files.length > MAX_FILES) throw new Error(`too_many_files_${files.length}`);
  // Cloudflare reads this file and does not serve it.
  writeFileSync(join(unfinished, "_headers"), headers(objectOrigin));
  renameSync(unfinished, whole);
  return { files: files.length, kept: kept.length, first: !before };
}

/** What the command is given. The message of `parseArgs` would repeat an argument, which can be an address. */
function given() {
  const text = { type: "string" };
  try {
    const { values } = parseArgs({ options: { out: text, dist: text, "object-origin": text, live: text } });
    if (values.out && values.dist) return { ...values, objectOrigin: values["object-origin"] };
  } catch { /* An option that there is not, or one without its value. */ }
  throw new Error("arguments_invalid");
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  try {
    console.log(JSON.stringify({ assets: await makeAssets(given()) }));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
