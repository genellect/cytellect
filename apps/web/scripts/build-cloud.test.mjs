import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { finishCloudExport, OTHER_BUILDS } from "./build-cloud.mjs";

const COMMIT = "0123456789abcdef0123456789abcdef01234567";
const MIB = 1024 * 1024;
/** Everything the Web service serves, by the names Next and `public/` give it. */
const SERVED = ["404.html", "404/index.html", "__next.__PAGE__.txt", "__next._full.txt", "__next._tree.txt",
  "_next/static/chunks/a.js", "_not-found/index.html", "account/index.html", "fonts/InterVariable.woff2", "icon.svg", "index.html",
  "index.txt", "login/index.html", "robots.txt", "samples/bbbc007-a9-dna.webp", "sitemap.xml", "workspace/__next._tree.txt", "workspace/index.html"];
const PUBLIC_SITE = ["showcase/seed.zip", "showcase/snapshot/journal.json", "marketing/hero-film.mp4",
  "lp-metrics.css", "lp-metrics.html", "lp-metrics.js"];

/** A small stand-in for `out/`; a number is a sparse file of that size. */
function exported(t, files) {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "cytellect-cloud-"));
  t.after(() => fs.rmSync(out, { recursive: true, force: true }));
  for (const [name, content] of Object.entries(files)) {
    const file = path.join(out, name);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, typeof content === "number" ? "" : content);
    if (typeof content === "number") fs.truncateSync(file, content);
  }
  return out;
}
const named = names => Object.fromEntries(names.map(name => [name, name]));
const listed = out => fs.readdirSync(out, { recursive: true, withFileTypes: true }).filter(entry => entry.isFile())
  .map(entry => path.relative(out, path.join(entry.parentPath, entry.name)).split(path.sep).join("/")).sort();

test("keeps the Web service's files, removes the public site's and records the version", t => {
  const out = exported(t, named([...SERVED, ...PUBLIC_SITE]));
  const bytes = SERVED.reduce((sum, name) => sum + name.length, 0);
  assert.deepEqual(finishCloudExport(out, COMMIT), { files: SERVED.length + 1, bytes });
  assert.deepEqual(listed(out), [...SERVED, "version.json"].sort());
  assert.equal(fs.existsSync(path.join(out, "showcase")), false);
  for (const name of SERVED) assert.equal(fs.readFileSync(path.join(out, name), "utf8"), name);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(out, "version.json"), "utf8")), { commit: COMMIT });
});

for (const name of ["demo", "legacy", "plan", "product", "privacy", "download", "new-screen", "lp-metrics-2.js", "__next.plan"])
  test(`stops at a name that is on neither list, before removing anything: ${name}`, t => {
    const files = named([...SERVED, ...PUBLIC_SITE, name.includes(".js") ? name : `${name}/index.html`]);
    const out = exported(t, files);
    assert.throws(() => finishCloudExport(out, COMMIT), new Error(`cloud_export_unexpected: ${name}`));
    assert.deepEqual(listed(out), Object.keys(files).sort());
  });

test("stops at a file over 25 MiB, wherever it is, and records no version", t => {
  const out = exported(t, { ...named(SERVED), "_next/static/media/large.bin": 25 * MIB + 1 });
  assert.throws(() => finishCloudExport(out, COMMIT), new Error("cloud_export_too_large: large.bin"));
  assert.equal(fs.existsSync(path.join(out, "version.json")), false);
});

test("a file of exactly 25 MiB passes, and a larger one that is removed does not count", t => {
  const out = exported(t, { ...named(SERVED), "_next/static/media/limit.bin": 25 * MIB, "showcase/seed.zip": 26 * MIB });
  assert.equal(finishCloudExport(out, COMMIT).files, SERVED.length + 2);
});

test("no public value that the screens read is taken from the build's environment", () => {
  const source = fileURLToPath(new URL("../src", import.meta.url)), read = new Set();
  for (const entry of fs.readdirSync(source, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile() || !/\.tsx?$/.test(entry.name) || /\.test\.tsx?$/.test(entry.name)) continue;
    for (const [name] of fs.readFileSync(path.join(entry.parentPath, entry.name), "utf8").matchAll(/NEXT_PUBLIC_[A-Z_]+/g)) read.add(name);
  }
  // next.config.ts sets these two for every build.
  for (const name of ["NEXT_PUBLIC_CYTELLECT_WEB_MODE", "NEXT_PUBLIC_CYTELLECT_BUILD"]) read.delete(name);
  assert.deepEqual([...read].sort(), Object.keys(OTHER_BUILDS).sort());
});
