const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { mkdtempSync, rmdirSync, unlinkSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { test } = require('node:test');
const {
  chooseCandidate, mayAttempt, select, reserve, acceptedByGitHub, confirmRelease, publish, syncChannel, selectStore, builtStore, confirmStore, trustedArtifactRun,
} = require('./windows_exe_release.cjs');

test('selects by main history and never regresses to a release that completed late', () => {
  const history = ['newest', 'middle', 'published', 'oldest'];
  assert.equal(chooseCandidate(history, new Set(['oldest', 'middle', 'newest']), 'published'), 'newest');
  assert.equal(chooseCandidate(history, new Set(['middle']), 'published'), 'middle');
  assert.equal(chooseCandidate(history, new Set(['oldest']), 'published'), '');
  assert.equal(chooseCandidate(history, new Set(['published']), 'published'), '');
  assert.throws(() => chooseCandidate(history, new Set(['middle']), 'off-main'));
});

test('a scheduled run does not rebuild a reserved candidate that has no tested package', () => {
  assert.equal(mayAttempt('schedule', true, false), false);
  assert.equal(mayAttempt('schedule', true, true), true);
  assert.equal(mayAttempt('schedule', false, false), true);
  assert.equal(mayAttempt('workflow_run', true, false), true);
  assert.equal(mayAttempt('workflow_dispatch', true, false), true);
});

const commit = 'a'.repeat(40);
const version = '0.1.0-local.25';

function candidateEnvironment(t) {
  const values = { RELEASE_COMMIT: commit, RELEASE_VERSION: version };
  const previous = Object.keys(values).map(key => [key, process.env[key]]);
  Object.assign(process.env, values);
  t.after(() => {
    for (const [key, value] of previous) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  });
}

test('resumes a reserved tag only if it still identifies the candidate commit', async t => {
  candidateEnvironment(t);
  const collision = Object.assign(new Error('already exists'), { status: 422 });
  const ref = { object: { sha: commit, type: 'commit' } };
  const github = { rest: { git: {
    createRef: async () => { throw collision; },
    getRef: async () => ({ data: ref }),
  } } };
  await reserve(github, { repo: {} });
  ref.object.sha = 'b'.repeat(40);
  await assert.rejects(reserve(github, { repo: {} }), collision);
});

// The workflow files of each ref (the last part of a path and its blob), as the contents API lists them; a ref without
// its own entry has main's.
const workflowsOf = trees => async ({ path, ref }) => {
  assert.equal(path, '.github/workflows');
  const files = trees[ref] ?? trees['refs/heads/main'];
  if (files === 'deleted') throw Object.assign(new Error('Not Found'), { status: 404 });
  return { data: Object.entries(files).map(([name, sha]) => ({ path: `.github/workflows/${name}`, sha })) };
};
const branches = (...names) => names.map(name => ({ name }));
const mainTree = { 'ci.yml': 'ci-new', 'local-release.yml': 'release-new' };
const olderTree = { 'ci.yml': 'ci-old', 'local-release.yml': 'release-new' };
const refused = () => Object.assign(new Error('Resource not accessible by integration'), { status: 403 });
const recorder = () => {
  const outputs = {}, warnings = [];
  return { outputs, warnings, core: { info() {}, warning: text => warnings.push(text),
    setOutput: (key, value) => { outputs[key] = value; } } };
};

test('a commit is accepted while each workflow file it does not share with main is on another branch', async () => {
  // The releases of 2026-12-24, with the files on the branches of the time.
  const trees = {
    'refs/heads/main': { 'ci.yml': 'ee2b', 'local-release.yml': '2313' },
    [commit]: { 'ci.yml': 'ee2b', 'local-release.yml': 'fcab' },
    'refs/heads/gone': 'deleted',
    'refs/heads/old': { 'ci.yml': '6ad5', 'local-release.yml': '2b66' },
    'refs/heads/feature': { 'ci.yml': 'da9a', 'local-release.yml': 'fcab' },
  };
  let listed = branches('main', 'gone', 'old', 'feature');
  const github = { paginate: async () => listed, rest: { repos: { getContent: workflowsOf(trees), listBranches: 'branches' } } };
  const accepted = () => acceptedByGitHub(github, {}, commit);
  assert.equal(await accepted(), true); // f55490b8c, published as local.71 after main had changed local-release.yml
  listed = branches('main', 'gone', 'old');
  assert.equal(await accepted(), false); // 86b0278f2 and 79ab18c4a: the last branch with the file was deleted
  // The files may be on different branches, and the same contents under another name do not count.
  trees[commit] = { 'ci.yml': '6ad5', 'local-release.yml': 'fcab' };
  listed = branches('main', 'old', 'feature');
  assert.equal(await accepted(), true);
  trees[commit] = { 'ci.yml': 'fcab', 'local-release.yml': '2313' };
  assert.equal(await accepted(), false);
  // A workflow that main alone has is no obstacle.
  trees[commit] = { 'ci.yml': 'ee2b' };
  assert.equal(await accepted(), true);
  // A branch that cannot be read decides nothing: another one with the file is enough, and without one it is an error.
  trees[commit] = { 'ci.yml': '6ad5' };
  github.rest.repos.getContent = async request => {
    if (request.ref === 'refs/heads/old') throw Object.assign(new Error('Server Error'), { status: 502 });
    return workflowsOf(trees)(request);
  };
  await assert.rejects(accepted(), /Server Error/);
  trees['refs/heads/feature'] = trees['refs/heads/old'];
  assert.equal(await accepted(), true);
});

test('a commit whose workflows no branch has waits for the newer commit', async () => {
  // 2026-12-24: 79ab18c4a had passed Verify while main had already changed ci.yml; the reservation ended in 403.
  // A minute later c1583ba63, which has the workflows of main, was reserved.
  const [tip, changed, older, published] = ['d', 'c', 'b', 'a'].map(letter => letter.repeat(40));
  const history = [tip, changed, older, published];
  const trees = { 'refs/heads/main': mainTree, [older]: olderTree, [published]: olderTree };
  const verified = [older, published];
  const github = {
    paginate: async endpoint => ({
      releases: [{ tag_name: 'v0.1.0-local.68', draft: false, assets: [{ name: 'Cytellect-Setup-0.1.0-local.68.exe' }] }],
      tags: [{ name: 'v0.1.0-local.68', commit: { sha: published } }],
      runs: verified.map((sha, id) => ({ id, head_sha: sha, head_repository: { id: 1 } })),
      jobs: ['python', 'web', 'fiji-browser', 'browser-e2e', 'cellpose-gpu-image', 'local-windows', 'windows-installed',
        'windows-installer', 'python-windows-314'].map(name => ({ name, conclusion: 'success' })),
      artifacts: [],
      branches: branches('main', 'feature'),
    })[endpoint],
    rest: {
      actions: { listWorkflowRuns: 'runs', listJobsForWorkflowRun: 'jobs', listArtifactsForRepo: 'artifacts' },
      repos: { listReleases: 'releases', listTags: 'tags', listBranches: 'branches', getContent: workflowsOf(trees) },
    },
  };
  const context = { repo: {}, eventName: 'workflow_run', payload: { repository: { id: 1 } } };
  const waiting = recorder();
  await select(github, context, waiting.core, history);
  assert.deepEqual(waiting.outputs, {});
  assert.match(waiting.warnings[0], new RegExp(older));
  verified.unshift(changed);
  const next = recorder();
  await select(github, context, next.core, history);
  assert.deepEqual(next.outputs, { commit: changed, version: '0.1.0-local.69', 'artifact-run': '' });
  assert.deepEqual(next.warnings, []);
});

test('a refused reservation says why only when no branch has the workflows', async t => {
  candidateEnvironment(t);
  const trees = { 'refs/heads/main': mainTree, [commit]: olderTree };
  const github = { paginate: async () => branches('main'),
    rest: { git: { createRef: async () => { throw refused(); } }, repos: { getContent: workflowsOf(trees) } } };
  await assert.rejects(reserve(github, { repo: {} }), /Neither main nor another branch/);
  trees[commit] = mainTree;
  await assert.rejects(reserve(github, { repo: {} }), /Resource not accessible/);
});

test('a release is drafted only while GitHub accepts its commit', async t => {
  candidateEnvironment(t);
  const previous = process.env.AUTOMATIC;
  t.after(() => { if (previous === undefined) delete process.env.AUTOMATIC; else process.env.AUTOMATIC = previous; });
  const trees = { 'refs/heads/main': mainTree };
  const github = { paginate: async () => branches('main'), rest: { repos: { getContent: workflowsOf(trees) } } };
  const run = async automatic => {
    process.env.AUTOMATIC = automatic;
    const seen = recorder();
    await confirmRelease(github, { repo: {} }, seen.core);
    return seen;
  };
  for (const automatic of ['true', 'false']) {
    const seen = await run(automatic);
    assert.deepEqual([seen.outputs.current, seen.warnings], ['true', []]);
  }
  trees[commit] = olderTree;
  const seen = await run('true');
  assert.equal(seen.outputs.current, 'false');
  assert.match(seen.warnings[0], /is not published/);
  await assert.rejects(run('false'), /Neither main nor another branch/);
  // A folder that cannot be read decides nothing.
  github.rest.repos.getContent = async () => ({ data: [] });
  await assert.rejects(run('true'), /cannot be read/);
});

test('preserves the current public release unless draft assets match the tested files', async t => {
  candidateEnvironment(t);
  const directory = mkdtempSync(join(tmpdir(), 'cytellect-release-test-'));
  const name = `Cytellect-Setup-${version}.exe`;
  const bytes = Buffer.from('tested installer');
  const installer = join(directory, name);
  writeFileSync(installer, bytes);
  t.after(() => {
    unlinkSync(installer);
    rmdirSync(directory);
  });
  const asset = { name, state: 'uploaded', size: bytes.length, digest: 'sha256:wrong' };
  const draft = { id: 10, tag_name: `v${version}`, draft: true, prerelease: true,
    body: '<!-- cytellect-windows-exe-auto -->', assets: [asset] };
  const previous = { tag_name: 'v0.1.0-local.24', draft: false, assets: [{ name: 'Cytellect-Setup-0.1.0-local.24.exe' }] };
  let ordering = 'ahead';
  let published = 0;
  const github = {
    paginate: async endpoint => endpoint === 'branches' ? branches('main') : [draft, previous],
    rest: {
      git: { getRef: async () => ({ data: { object: { sha: commit } } }) },
      repos: {
        listBranches: 'branches',
        compareCommitsWithBasehead: async () => ({ data: { status: ordering } }),
        updateRelease: async ({ release_id, draft: isDraft }) => {
          assert.equal(release_id, draft.id);
          assert.equal(isDraft, false);
          draft.draft = false;
          published++;
        },
      },
    },
  };
  const run = () => publish(github, { repo: {} }, { info() {} }, directory);
  await assert.rejects(run(), /does not match/);
  asset.digest = `sha256:${createHash('sha256').update(bytes).digest('hex')}`;
  ordering = 'behind';
  await assert.rejects(run(), /older than/);
  assert.equal(published, 0);
  ordering = 'ahead';
  // main changed its workflows after the draft was made: the draft stays and the run says so. Another 403 is an error.
  const update = github.rest.repos.updateRelease;
  const trees = { 'refs/heads/main': mainTree, [commit]: olderTree };
  const seen = recorder();
  github.rest.repos.updateRelease = async () => { throw refused(); };
  github.rest.repos.getContent = workflowsOf(trees);
  await publish(github, { repo: {} }, seen.core, directory);
  assert.match(seen.warnings[0], /stays an unpublished draft/);
  assert.equal(draft.draft, true);
  trees[commit] = mainTree;
  await assert.rejects(run(), /Resource not accessible/);
  github.rest.repos.updateRelease = update;
  await run();
  await run();
  assert.equal(published, 1);
});

test('rejects an unsigned website update and repairs a verified record after a failed write', async t => {
  const installer = { name: `Cytellect-Setup-${version}.exe`, sha256: 'b'.repeat(64), bytes: 123 };
  const base = `https://github.com/genellect/cytellect/releases/download/v${version}`;
  const manifest = JSON.stringify({ schema: 'cytellect-update-manifest/1', version, source_commit: commit, installer });
  const manifestName = `Cytellect-update-${version}.json`;
  const signature = 'invalid signature';
  const upload = name => ({ name, state: 'uploaded' });
  const release = { tag_name: `v${version}`, draft: false, body: 'Manually published', assets: [
    { ...upload(installer.name), size: installer.bytes, digest: `sha256:${installer.sha256}`, browser_download_url: `${base}/${installer.name}` },
    { ...upload(manifestName), digest: `sha256:${createHash('sha256').update(manifest).digest('hex')}` },
    upload(`${manifestName}.sig`),
    upload(`Cytellect-${version}-gpl-sources.zip`),
  ] };
  t.mock.method(globalThis, 'fetch', async (url, request) => {
    if (url === `${base}/${manifestName}`) return new Response(manifest);
    if (url === `${base}/${manifestName}.sig`) return new Response(signature);
    assert.equal(url, `${base}/${installer.name}`);
    assert.equal(request.method, 'HEAD');
    return new Response();
  });
  let content;
  let writes = 0;
  const github = {
    paginate: async () => [release],
    rest: {
      git: { getRef: async () => ({ data: { object: { sha: commit } } }) },
      repos: {
        getContent: async () => {
          if (!content) throw Object.assign(new Error('not found'), { status: 404 });
          return { data: { content, sha: 'file-sha' } };
        },
      },
    },
  };
  const context = { repo: { owner: 'genellect', repo: 'cytellect' } };
  const core = { info() {} };
  const write = async (record, head) => {
    if (++writes === 1) throw new Error('write failed');
    assert.equal(head, commit);
    content = Buffer.from(JSON.stringify(record)).toString('base64');
  };
  await syncChannel(github, context, core, { writeRecord: write });
  assert.equal(writes, 0);
  await assert.rejects(syncChannel(github, context, core, { writeRecord: write, seedFromPublished: true }),
    /signature is not trusted/);
  assert.equal(writes, 0);
  const options = {
    writeRecord: write, seedFromPublished: true,
    verifySignature: (payload, detached) => {
      assert.equal(payload.toString(), manifest);
      assert.equal(detached.toString(), signature);
    },
  };
  await assert.rejects(syncChannel(github, context, core, options), /write failed/);
  await syncChannel(github, context, core, options);
  await syncChannel(github, context, core, options);
  assert.equal(writes, 2);
  assert.deepEqual(JSON.parse(Buffer.from(content, 'base64')), {
    version, asset: 'installer', url: `${base}/${installer.name}`, sha256: installer.sha256,
    source_commit: commit, size_bytes: installer.bytes,
  });
});

// The Microsoft Store route: a stubbed GitHub API with `Verify` runs, their jobs and the
// artifacts of earlier Store runs. History is newest first.
const storeHistory = ['d', 'c', 'b', 'a'].map(letter => letter.repeat(40));
const [newest, newer, selected, oldest] = storeHistory;
const offMain = 'f'.repeat(40);
const storeJobs = ['python', 'web', 'fiji-browser', 'browser-e2e', 'cellpose-gpu-image',
  'local-windows', 'windows-installed', 'windows-installer', 'python-windows-314'];

function storeApi({ verified, failedJob = {}, artifacts = [], eventName = 'workflow_run' }) {
  const repository = 7;
  const verifyRuns = verified.map((head_sha, index) => ({ id: index + 1, head_sha, head_repository: { id: repository } }));
  // A fork's successful run on a branch named main never verifies a commit.
  verifyRuns.push({ id: 90, head_sha: newest, head_repository: { id: 8 } });
  const storeRuns = new Map();
  const listed = artifacts.map((artifact, index) => {
    const id = 100 + index;
    storeRuns.set(id, {
      path: artifact.path ?? '.github/workflows/windows-store-release.yml',
      event: artifact.event ?? 'workflow_run',
      // A `workflow_run` or scheduled run reports the head of main, whatever commit it packages.
      head_sha: artifact.head ?? newest,
      jobs: [{ name: artifact.job, conclusion: artifact.conclusion ?? 'success' }],
    });
    return { name: artifact.name, expired: artifact.expired ?? false, workflow_run: {
      id, head_branch: artifact.branch ?? 'main', head_repository_id: artifact.repository ?? repository,
    } };
  });
  const rest = { actions: {
    listWorkflowRuns: 'runs', listJobsForWorkflowRun: 'jobs', listArtifactsForRepo: 'artifacts',
    getWorkflowRun: async ({ run_id }) => ({ data: storeRuns.get(run_id) }),
  } };
  const github = { rest, paginate: async (endpoint, parameters) => {
    if (endpoint === 'runs') {
      assert.deepEqual([parameters.workflow_id, parameters.branch, parameters.event, parameters.status],
        ['ci.yml', 'main', 'push', 'success']);
      return verifyRuns;
    }
    if (endpoint === 'artifacts') return listed.filter(item => item.name === parameters.name);
    if (storeRuns.has(parameters.run_id)) return storeRuns.get(parameters.run_id).jobs;
    const head = verifyRuns.find(run => run.id === parameters.run_id).head_sha;
    return storeJobs.map(name => ({ name, conclusion: failedJob[head] === name ? 'failure' : 'success' }));
  } };
  const outputs = {};
  const core = { info() {}, setOutput: (key, value) => { outputs[key] = value; } };
  const context = { repo: {}, eventName, payload: { repository: { id: repository } } };
  return { github, context, core, outputs };
}

test('the Store source is the newest main commit whose Verify run passed, never a failed one', async () => {
  // `newest` and `newer` have no successful Verify run (failed or still running).
  let api = storeApi({ verified: [oldest, selected] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { commit: selected, 'artifact-run': '' });
  // No commit of main has passed: nothing is selected.
  api = storeApi({ verified: [] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, {});
  // A successful run whose required job did not pass stops the route instead of falling back.
  api = storeApi({ verified: [oldest, selected], failedJob: { [selected]: 'windows-installed' } });
  await assert.rejects(selectStore(api.github, api.context, api.core, storeHistory),
    new RegExp(`windows-installed has not passed on ${selected}`));
  assert.deepEqual(api.outputs, {});
});

test('a submitted Store commit is not selected again and only a trusted package is reused', async () => {
  const packageName = `store-msix-${selected}`;
  const built = { name: packageName, job: 'package' };
  let api = storeApi({ verified: [selected], artifacts: [
    { ...built, expired: true }, { ...built, branch: 'feature' }, { ...built, repository: 8 },
    { ...built, path: '.github/workflows/ci.yml' }, { ...built, event: 'pull_request' },
    { ...built, conclusion: 'failure' }, { ...built, event: 'workflow_dispatch', head: offMain },
  ] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { commit: selected, 'artifact-run': '' });
  api = storeApi({ verified: [selected], artifacts: [{ ...built, conclusion: 'failure' }, built] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { commit: selected, 'artifact-run': '101' });
  // A receipt from a run of a rewritten workflow (a tag named main) does not end the route either.
  api = storeApi({ verified: [selected], artifacts: [
    { name: `store-submitted-${selected}`, job: 'submit', event: 'workflow_dispatch', head: offMain }, built,
  ] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { commit: selected, 'artifact-run': '101' });
  // The receipt of an accepted submission ends the route for that commit; an older commit's does not.
  api = storeApi({ verified: [selected], artifacts: [built, { name: `store-submitted-${oldest}`, job: 'submit' }] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.equal(api.outputs.commit, selected);
  api = storeApi({ verified: [selected], artifacts: [built, { name: `store-submitted-${selected}`, job: 'submit' }] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, {});
});

test('the EXE and Store routes reuse a package only from a run whose commit is in main history', async () => {
  for (const [name, path, job] of [
    [`auto-exe-0.1.0-local.25-${selected}`, '.github/workflows/local-release.yml', 'package'],
    [`store-msix-${selected}`, '.github/workflows/windows-store-release.yml', 'package'],
    [`store-submitted-${selected}`, '.github/workflows/windows-store-release.yml', 'submit'],
  ]) {
    // A tag named main gives `head_branch: main`, the workflow's path and a dispatch event to a run
    // of any workflow definition; its commit is not in main history.
    const forged = { name, path, job, event: 'workflow_dispatch', head: offMain };
    let api = storeApi({ verified: [], artifacts: [forged] });
    assert.equal(await trustedArtifactRun(api.github, api.context, storeHistory, name, path, job), '');
    for (const head of [newest, oldest]) {
      api = storeApi({ verified: [], artifacts: [forged, { ...forged, head }] });
      assert.equal(await trustedArtifactRun(api.github, api.context, storeHistory, name, path, job), '101');
    }
    // The other workflow's run, or another job of the same run, is not a source of this artifact.
    api = storeApi({ verified: [], artifacts: [{ name, path: '.github/workflows/ci.yml', job }, { name, path, job: 'other' }] });
    assert.equal(await trustedArtifactRun(api.github, api.context, storeHistory, name, path, job), '');
  }
});

test('a Store commit older than a submitted one is neither selected nor submitted', async t => {
  const previous = process.env.STORE_COMMIT;
  t.after(() => {
    if (previous === undefined) delete process.env.STORE_COMMIT;
    else process.env.STORE_COMMIT = previous;
  });
  process.env.STORE_COMMIT = selected;
  const built = { name: `store-msix-${selected}`, job: 'package' };
  // `newer` was submitted, then its Verify run was rerun or failed: `selected` is the newest verified commit.
  for (const submitted of [newer, newest]) {
    const receipt = { name: `store-submitted-${submitted}`, job: 'submit' };
    let api = storeApi({ verified: [oldest, selected], artifacts: [built, receipt] });
    await selectStore(api.github, api.context, api.core, storeHistory);
    assert.deepEqual(api.outputs, {});
    api = storeApi({ verified: [oldest, selected], artifacts: [built, receipt] });
    await confirmStore(api.github, api.context, api.core, storeHistory);
    assert.deepEqual(api.outputs, { current: 'false' });
    // A forged receipt cannot stop the route.
    const forged = { ...receipt, event: 'workflow_dispatch', head: offMain };
    api = storeApi({ verified: [oldest, selected], artifacts: [built, forged] });
    await selectStore(api.github, api.context, api.core, storeHistory);
    assert.deepEqual(api.outputs, { commit: selected, 'artifact-run': '100' });
    api = storeApi({ verified: [oldest, selected], artifacts: [built, forged] });
    await confirmStore(api.github, api.context, api.core, storeHistory);
    assert.deepEqual(api.outputs, { current: 'true' });
  }
  // The receipt of an older commit does not hold back the newest verified one.
  const api = storeApi({ verified: [oldest, selected], artifacts: [built, { name: `store-submitted-${oldest}`, job: 'submit' }] });
  await confirmStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { current: 'true' });
});

test('a scheduled Store run resumes a built package and does not build one', async () => {
  let api = storeApi({ verified: [selected], eventName: 'schedule' });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, {});
  api = storeApi({ verified: [selected], eventName: 'schedule',
    artifacts: [{ name: `store-msix-${selected}`, job: 'package' }] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { commit: selected, 'artifact-run': '100' });
});

function withStoreCommit(t, commit) {
  const previous = process.env.STORE_COMMIT;
  t.after(() => {
    if (previous === undefined) delete process.env.STORE_COMMIT;
    else process.env.STORE_COMMIT = previous;
  });
  process.env.STORE_COMMIT = commit;
}

test('an older Store package is held back only by a newer commit that is built or submitted', async t => {
  withStoreCommit(t, selected);
  // A newer commit that failed, or has not finished, Verify does not displace the selected one.
  let api = storeApi({ verified: [oldest, selected] });
  await confirmStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { current: 'true' });
  // Nor does a newer verified commit whose build failed, was cancelled or stopped at the
  // compatibility check: the Store moves forward with the package at hand.
  for (const artifacts of [[], [{ name: `store-msix-${newer}`, job: 'package', conclusion: 'failure' }]]) {
    api = storeApi({ verified: [oldest, selected, newer], artifacts });
    await confirmStore(api.github, api.context, api.core, storeHistory);
    assert.deepEqual(api.outputs, { current: 'true' });
  }
  // A newer verified commit with a trusted built package is submitted by its own run instead.
  const newerPackage = { name: `store-msix-${newer}`, job: 'package' };
  api = storeApi({ verified: [oldest, selected, newer], artifacts: [newerPackage] });
  await confirmStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { current: 'false' });
  // A package of a newer commit that no longer passes Verify, or of an untrusted run, holds nothing back.
  for (const [verified, artifacts] of [
    [[oldest, selected], [newerPackage]],
    [[oldest, selected, newer], [{ ...newerPackage, event: 'workflow_dispatch', head: offMain }]],
    [[oldest, selected, newer], [{ ...newerPackage, event: 'push' }]],
  ]) {
    api = storeApi({ verified, artifacts });
    await confirmStore(api.github, api.context, api.core, storeHistory);
    assert.deepEqual(api.outputs, { current: 'true' });
  }
  // A source whose Verify run is not successful now (a rerun in progress) is quietly not submitted.
  api = storeApi({ verified: [oldest] });
  await confirmStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { current: 'false' });
  // The source must be a commit of main.
  process.env.STORE_COMMIT = 'e'.repeat(40);
  api = storeApi({ verified: ['e'.repeat(40)] });
  await assert.rejects(confirmStore(api.github, api.context, api.core, storeHistory), /not a commit of main/);
  assert.deepEqual(api.outputs, {});
  process.env.STORE_COMMIT = 'main';
  await assert.rejects(confirmStore(api.github, api.context, api.core, storeHistory), /Invalid Store source commit/);
});

test('a receipt of the earlier push-started Store route counts; its package is not reused', async t => {
  withStoreCommit(t, selected);
  const pushed = { name: `store-submitted-${newer}`, job: 'submit', event: 'push', head: newer };
  let api = storeApi({ verified: [oldest, selected], artifacts: [pushed] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, {});
  api = storeApi({ verified: [oldest, selected], artifacts: [pushed] });
  await confirmStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { current: 'false' });
  // A push run still needs a commit in main history.
  api = storeApi({ verified: [oldest, selected], artifacts: [{ ...pushed, head: offMain }] });
  await confirmStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { current: 'true' });
  // A package built by a push run is not reused, and the EXE route does not accept push runs.
  api = storeApi({ verified: [selected], artifacts: [{ name: `store-msix-${selected}`, job: 'package', event: 'push' }] });
  await selectStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { commit: selected, 'artifact-run': '' });
  const exe = `auto-exe-0.1.0-local.25-${selected}`;
  api = storeApi({ verified: [], artifacts: [{ name: exe, path: '.github/workflows/local-release.yml', job: 'package', event: 'push' }] });
  assert.equal(await trustedArtifactRun(api.github, api.context, storeHistory, exe,
    '.github/workflows/local-release.yml', 'package'), '');
});

test('a build that waited for another run of its commit reuses that package', async t => {
  withStoreCommit(t, selected);
  let api = storeApi({ verified: [selected] });
  await builtStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { 'artifact-run': '' });
  api = storeApi({ verified: [selected], artifacts: [
    { name: `store-msix-${selected}`, job: 'package', conclusion: 'failure' },
    { name: `store-msix-${selected}`, job: 'package', event: 'workflow_dispatch', head: offMain },
    { name: `store-msix-${selected}`, job: 'package' },
  ] });
  await builtStore(api.github, api.context, api.core, storeHistory);
  assert.deepEqual(api.outputs, { 'artifact-run': '102' });
  process.env.STORE_COMMIT = offMain;
  await assert.rejects(builtStore(api.github, api.context, api.core, storeHistory), /not a commit of main/);
});
