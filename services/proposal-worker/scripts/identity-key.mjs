/** Makes the key pair of the identity statements: the relay signs with one half, the hosted API checks with the other. */
import { closeSync, openSync, realpathSync, unlinkSync, writeSync } from "node:fs";
import { isAbsolute, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

/** Fixed texts only: nothing of a key is ever printed. */
function stop(text) {
  console.error(text);
  process.exit(1);
}

function readArguments() {
  try {
    const { kid, out } = parseArgs({ options: { kid: { type: "string" }, out: { type: "string" } } }).values;
    if (kid && /^[A-Za-z0-9._-]{1,64}$/.test(kid) && out) return { kid, out };
  } catch { /* An unknown option or a missing value: the usage says what is expected. */ }
  return stop("Usage: node scripts/identity-key.mjs --kid NAME --out FOLDER (NAME: up to 64 letters, digits, '.', '_' or '-')");
}

/** The real folder, so that a link into the checkout does not pass. */
function outsideCheckout(out) {
  let folder;
  try { folder = realpathSync(out); } catch { stop("No key was written: the folder does not exist."); }
  const inside = relative(realpathSync(fileURLToPath(new URL("../../..", import.meta.url))), folder);
  if (inside !== ".." && !inside.startsWith(`..${sep}`) && !isAbsolute(inside)) {
    stop("No key was written: the folder is inside this checkout, from where a key could be committed.");
  }
  return folder;
}

/** Writes all the files or none, each for its owner only (0600), and never replaces an existing one. */
function writeNew(files) {
  const made = [];
  let complete = false;
  try {
    for (const [path] of files) made.push([path, openSync(path, "wx", 0o600)]);
    files.forEach(([, text], index) => writeSync(made[index][1], text));
    complete = true;
  } catch {
    // Reported below, once this run's files are gone.
  }
  for (const [path, handle] of made) {
    closeSync(handle);
    if (!complete) unlinkSync(path);
  }
  if (!complete) stop("No key was written: identity-private.json or identity-public.json exists already, or the folder cannot be written.");
}

const { kid, out } = readArguments();
const folder = outsideCheckout(out);
const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const { x, d } = await crypto.subtle.exportKey("jwk", pair.privateKey);
const publicKey = { kty: "OKP", crv: "Ed25519", kid, x };
// Each file is exactly the value of one setting: IDENTITY_SIGNING_KEY (a key) and CYTELLECT_IDENTITY_KEYS (a set of keys).
writeNew([
  [join(folder, "identity-private.json"), JSON.stringify({ ...publicKey, d })],
  [join(folder, "identity-public.json"), JSON.stringify({ keys: [publicKey] })],
]);
console.info("Created identity-private.json (secret) and identity-public.json.");
