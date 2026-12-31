import { test } from "node:test";
import assert from "node:assert/strict";
import { createPrivateKey, createPublicKey, sign, verify } from "node:crypto";
import { mkdtempSync, copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { spawnSync } from "node:child_process";
import { verifyDisabled } from "./verify-disabled.mjs";

test("disabled configuration is account-bound, secret-free and never overwritten", () => {
  const root = mkdtempSync(join(tmpdir(), "cytellect-deploy-"));
  try {
    mkdirSync(join(root, "scripts"));
    const script = join(root, "scripts", "prepare-disabled.mjs");
    copyFileSync(new URL("./prepare-disabled.mjs", import.meta.url), script);
    const args = [script, "a".repeat(32), "11111111-1111-4111-8111-111111111111"];
    assert.equal(spawnSync(process.execPath, args).status, 0);
    const text = readFileSync(join(root, "wrangler.disabled.json"), "utf8");
    const config = JSON.parse(text);
    assert.equal(config.vars.MONTHLY_BUDGET_USD, "0");
    assert.equal(config.vars.DEVICE_MONTHLY_REQUESTS, "0");
    assert.equal(config.vars.DEVICE_PROPOSAL_USD_MONTH, "0");
    assert.equal(config.vars.DEVICE_HOURLY_REQUESTS, "0");
    assert.equal(config.observability.enabled, false);
    assert.equal(config.account_id, "a".repeat(32));
    assert.equal(config.main, "src/worker.ts");
    assert.equal("OPENAI_API_KEY" in config.vars, false);
    assert.equal(config.vars.GPU_MONTHLY_SECONDS, "0");
    assert.deepEqual(config.compatibility_flags, ["enable_request_signal"]);
    assert.equal(config.vars.OWNER_EMAIL, "");
    assert.equal(config.vars.MAIL_FROM, "");
    for (const secret of ["RESEND_API_KEY", "ADMIN_SIGNING_KEY", "MODAL_URL", "MODAL_PROXY_TOKEN", "ADMIN_TOKEN"]) {
      assert.equal(secret in config.vars, false);
    }
    assert.equal(spawnSync(process.execPath, args).status, 1);
    assert.equal(readFileSync(join(root, "wrangler.disabled.json"), "utf8"), text);
    assert.equal(spawnSync(process.execPath, [script, "invalid", "invalid"]).status, 1);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("the relay of the staging environment is the disabled one but for its place and the sign-in of the Web service", () => {
  const root = mkdtempSync(join(tmpdir(), "cytellect-deploy-"));
  try {
    mkdirSync(join(root, "scripts"));
    const script = join(root, "scripts", "prepare-disabled.mjs");
    copyFileSync(new URL("./prepare-disabled.mjs", import.meta.url), script);
    assert.equal(spawnSync(process.execPath, [script, "a".repeat(32), "11111111-1111-4111-8111-111111111111"]).status, 0);
    const disabled = JSON.parse(readFileSync(join(root, "wrangler.disabled.json"), "utf8"));
    // ${...}: scripts/cloud_release.py render, which the runbook of the environment calls. The account is that of the token.
    delete disabled.account_id;
    disabled.name = disabled.d1_databases[0].database_name = "cytellect-proposal-staging";
    disabled.d1_databases[0].database_id = "${RELAY_DATABASE_ID}";
    disabled.workers_dev = false;
    Object.assign(disabled.vars, {
      OWNER_EMAIL: "${RELAY_OWNER_EMAIL}", MAIL_FROM: "${RELAY_MAIL_FROM}",
      WEB_ENVIRONMENT: "staging", WEB_APP_ORIGIN: "${APP_ORIGIN}",
      // The API's requests are refused, and a lab has nothing to use, until the owner allows a trial of the AI.
      HOSTED_API_TOKEN_SHA256: "", LAB_PROPOSAL_USD_MONTH: "0", LAB_HOURLY_REQUESTS: "0",
    });
    assert.deepEqual(JSON.parse(readFileSync(new URL("../wrangler.staging.json", import.meta.url), "utf8")), disabled);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("remote verification sends no research context or valid proposal", async () => {
  const calls = [];
  const result = await verifyDisabled("https://example.workers.dev", "x".repeat(32), async (url, options) => {
    calls.push({ url, options });
    return new Response("{}", { status: calls.length === 1 ? 401 : 503, headers: { "cache-control": "no-store" } });
  });
  assert.equal(result.provider_calls, 0);
  assert.equal(calls.length, 2);
  for (const { options } of calls) {
    assert.equal(options.body, "{}");
    assert.equal(options.redirect, "error");
    assert.equal("idempotency-key" in options.headers, false);
  }
});

test("remote verification fails for an enabled or unavailable service", async () => {
  for (const status of [400, 401, 500, 200]) {
    let count = 0;
    await assert.rejects(verifyDisabled("https://example.workers.dev", "x".repeat(32), async () =>
      new Response("{}", { status: ++count === 1 ? 401 : status, headers: { "cache-control": "no-store" } })));
  }
});

test("remote verification refuses unsafe origins without any request", async () => {
  for (const target of ["http://example.com", "https://user:pass@example.com", "https://example.com/?token=x", "https://example.com/path"]) {
    await assert.rejects(verifyDisabled(target, "x".repeat(32), async () => { assert.fail("must not send"); }));
  }
});

test("the identity key pair is written outside every checkout only, never overwritten, and its secret half stays in one private file", () => {
  const root = mkdtempSync(join(tmpdir(), "cytellect-identity-"));
  try {
    // A checkout of its own, so that a failing check could not leave a key in the real one.
    const scripts = join(root, "checkout", "services", "proposal-worker", "scripts"), out = join(root, "keys"), link = join(root, "link"), worktree = join(root, "worktree", "notes");
    for (const folder of [scripts, join(root, "checkout", ".git"), out, worktree]) mkdirSync(folder, { recursive: true });
    writeFileSync(join(root, "worktree", ".git"), "gitdir: elsewhere\n"); // In a worktree `.git` is a file.
    symlinkSync(scripts, link);
    const script = join(scripts, "identity-key.mjs"), secret = join(out, "identity-private.json"), open = join(out, "identity-public.json");
    copyFileSync(new URL("./identity-key.mjs", import.meta.url), script);
    const run = (...args) => spawnSync(process.execPath, [script, ...args], { encoding: "utf8" });

    for (const refused of [scripts, join(root, "checkout"), worktree, link, join(root, "missing")]) assert.equal(run("--kid", "test-1", "--out", refused).status, 1);
    for (const args of [[], ["--out", out], ["--kid", "test-1"], ["--kid", "a b", "--out", out], ["--kid", "test-1", "--out", out, "--force"]]) assert.equal(run(...args).status, 1);
    assert.deepEqual([readdirSync(scripts), readdirSync(join(root, "checkout")).sort(), readdirSync(worktree), readdirSync(out)], [["identity-key.mjs"], [".git", "services"], [], []]);

    const made = run("--kid", "test-1", "--out", out);
    assert.equal(made.status, 0);
    assert.deepEqual(readdirSync(out).sort(), ["identity-private.json", "identity-public.json"]);
    assert.equal(statSync(secret).mode & 0o777, 0o600);
    const key = JSON.parse(readFileSync(secret, "utf8")), { keys, ...rest } = JSON.parse(readFileSync(open, "utf8"));
    assert.deepEqual([Object.keys(key).sort(), Object.keys(keys[0]).sort(), keys.length, rest], [["crv", "d", "kid", "kty", "x"], ["crv", "kid", "kty", "x"], 1, {}]);
    assert.equal(readFileSync(open, "utf8").includes(key.d), false);
    for (const value of [key.d, key.x]) assert.equal(`${made.stdout}${made.stderr}`.includes(value), false);
    assert.deepEqual([key.kid, keys[0].kid], ["test-1", "test-1"]);
    const signature = sign(null, Buffer.from("statement"), createPrivateKey({ key, format: "jwk" }));
    assert.equal(verify(null, Buffer.from("statement"), createPublicKey({ key: keys[0], format: "jwk" }), signature), true);

    // Neither file is replaced, also when only one of the two is there; then the other is not left behind either.
    const before = [readFileSync(secret, "utf8"), readFileSync(open, "utf8")];
    assert.equal(run("--kid", "test-2", "--out", out).status, 1);
    assert.deepEqual([readFileSync(secret, "utf8"), readFileSync(open, "utf8")], before);
    for (const kept of [secret, open]) {
      const folder = mkdtempSync(join(root, "one-")), copy = join(folder, basename(kept));
      copyFileSync(kept, copy);
      assert.equal(run("--kid", "test-2", "--out", folder).status, 1);
      assert.deepEqual([readdirSync(folder), readFileSync(copy, "utf8")], [[basename(kept)], readFileSync(kept, "utf8")]);
    }
  } finally { rmSync(root, { recursive: true, force: true }); }
});
