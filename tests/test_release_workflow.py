"""The Windows release ships exactly one green main commit (docs/release-signing.md, docs/ci.md).

The source-resolution script of local-release.yml is run in Node with a stubbed GitHub API, so
the accepted and refused ``commit`` inputs are tested as the workflow evaluates them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from cytellect_analysis.options import DEFAULT

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
RELEASE = (WORKFLOWS / "local-release.yml").read_text(encoding="utf-8")
CI = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
HEAD = "a" * 40
OLDER = "b" * 40
CHECKS = ["python", "web", "fiji-browser", "browser-e2e", "cellpose-gpu-image", "local-windows", "windows-installed",
          "windows-installer", "python-windows-314"]


def job(text: str, name: str) -> str:
    lines = text.splitlines()
    start = lines.index(f"  {name}:")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^  [\w-]+:\s*$", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def resolve_script() -> str:
    lines = job(RELEASE, "source").splitlines()
    manual = lines.index("        id: resolve")
    start = next(i for i in range(manual, len(lines)) if lines[i].strip() == "script: |") + 1
    indent = len(lines[start]) - len(lines[start].lstrip())
    body = []
    for line in lines[start:]:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        body.append(line[indent:])
    return "\n".join(body)


HARNESS = r"""
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const notFound = () => Promise.reject(Object.assign(new Error('Not Found'), {status: 404}));
const calls = {checksRef: null, basehead: null};
const outputs = {};
const github = {
  rest: {
    git: {getRef: () => input.tagExists ? Promise.resolve({data: {}}) : notFound()},
    repos: {
      getReleaseByTag: () => notFound(),
      getContent: ({ref}) => Promise.resolve({data: [{path: '.github/workflows/ci.yml', sha: input.workflows[ref] || 'main'}]}),
      listBranches: 'branches',
      compareCommitsWithBasehead: ({basehead}) => {
        calls.basehead = basehead;
        const base = basehead.split('...')[0];
        const known = input.compare[base];
        return known ? Promise.resolve({data: known}) : notFound();
      }
    },
    checks: {listForRef: 'listForRef'}
  },
  paginate: (endpoint, {ref}) => {
    if (endpoint === 'branches') return Promise.resolve([{name: 'main'}, {name: 'feature'}]);
    calls.checksRef = ref;
    return Promise.resolve(input.checks.map(name => ({name, conclusion: 'success', app: {slug: 'github-actions'}})));
  }
};
const core = {setOutput: (key, value) => { outputs[key] = value; }, info: () => {}};
const context = {repo: {owner: 'genellect', repo: 'cytellect'}, sha: input.head};
process.env.RELEASE_VERSION = input.version;
process.env.REQUESTED_COMMIT = input.requested;
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
new AsyncFunction('github', 'context', 'core', 'require', input.script)(github, context, core,
  path => require(require('path').resolve(path)))
  .then(() => console.log(JSON.stringify({ok: true, outputs, calls})))
  .catch(error => console.log(JSON.stringify({ok: false, error: error.message, calls})));
"""


def run_resolve(requested: str, *, checks: list[str] = CHECKS, tag_exists: bool = False,
                version: str = "0.1.0-local.21", workflows: dict[str, str] | None = None) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to evaluate the github-script step")
    compare = {
        HEAD: {"status": "identical", "behind_by": 0, "merge_base_commit": {"sha": HEAD}},
        OLDER: {"status": "ahead", "behind_by": 0, "merge_base_commit": {"sha": OLDER}},
        "c" * 40: {"status": "diverged", "behind_by": 2, "merge_base_commit": {"sha": OLDER}},
        "d" * 40: {"status": "behind", "behind_by": 1, "merge_base_commit": {"sha": HEAD}},
    }
    payload = {"script": resolve_script(), "requested": requested, "head": HEAD, "checks": checks,
               "tagExists": tag_exists, "version": version, "compare": compare, "workflows": workflows or {}}
    result = subprocess.run([node, "-e", HARNESS], input=json.dumps(payload), capture_output=True, text=True,
                            check=True, timeout=60, cwd=ROOT)
    return json.loads(result.stdout)


def test_empty_commit_releases_the_dispatched_main_head():
    result = run_resolve("")
    assert result["ok"], result
    assert result["outputs"] == {"commit": HEAD, "version": "0.1.0-local.21"}
    assert result["calls"]["checksRef"] == HEAD


def test_an_earlier_green_main_commit_is_released_and_gated_on_its_own_checks():
    result = run_resolve(OLDER)
    assert result["ok"], result
    assert result["outputs"] == {"commit": OLDER, "version": "0.1.0-local.21"}
    assert result["calls"] == {"checksRef": OLDER, "basehead": f"{OLDER}...{HEAD}"}


@pytest.mark.parametrize("requested", ["main", "refs/heads/main", "v0.1.0-local.20", "b" * 12, "B" * 40,
                                       f" {OLDER}", f"{OLDER}\n", "b" * 41, "g" * 40, "HEAD~1"])
def test_anything_but_a_full_lowercase_sha_is_refused_before_any_lookup(requested):
    result = run_resolve(requested)
    assert not result["ok"] and "40-character" in result["error"]
    assert result["calls"] == {"checksRef": None, "basehead": None}


@pytest.mark.parametrize("requested", ["c" * 40, "d" * 40, "e" * 40])
def test_a_commit_that_is_not_main_or_one_of_its_ancestors_is_refused(requested):
    result = run_resolve(requested)
    assert not result["ok"] and result["calls"]["checksRef"] is None
    assert "not on main" in result["error"] or "does not exist" in result["error"]


def test_a_commit_whose_workflows_no_branch_has_is_refused_before_it_is_built():
    # GitHub would refuse its tag after the package was built and tested and the owner had approved it.
    refused = run_resolve(OLDER, workflows={OLDER: "older"})
    assert not refused["ok"] and "neither main nor another branch has its workflows" in refused["error"]
    assert refused["calls"]["checksRef"] is None
    # GitHub accepts it while an open branch still holds the same file.
    accepted = run_resolve(OLDER, workflows={OLDER: "older", "refs/heads/feature": "older"})
    assert accepted["ok"] and accepted["outputs"]["commit"] == OLDER


def test_a_missing_check_on_the_requested_commit_refuses_the_release():
    result = run_resolve(OLDER, checks=[name for name in CHECKS if name != "windows-installer"])
    assert not result["ok"] and result["error"] == f"windows-installer has not passed on {OLDER}"


def test_an_existing_version_or_a_malformed_version_is_still_refused():
    assert run_resolve(OLDER, tag_exists=True)["error"] == "Release version already exists"
    assert run_resolve(OLDER, version="0.1.0")["error"] == "Expected a unique local prerelease version"


def test_the_commit_input_is_optional_and_only_reaches_scripts_through_the_environment():
    inputs = RELEASE.split("permissions:", 1)[0]
    assert re.search(r"\n      commit:\n(?:        .*\n)*?        required: false\n", inputs)
    assert '        default: ""' in inputs
    assert RELEASE.count("inputs.commit") == 1
    assert "      REQUESTED_COMMIT: ${{ inputs.commit }}" in job(RELEASE, "source")


def test_every_job_that_builds_signs_or_tags_uses_the_resolved_commit():
    # The workflow file runs from main; the released source is the resolved commit, nothing else.
    assert "github.sha" not in RELEASE and "GITHUB_SHA" not in RELEASE
    assert "context.sha" not in job(RELEASE, "package") + job(RELEASE, "draft")
    for name in ("package", "draft"):
        text = job(RELEASE, name)
        assert "RELEASE_COMMIT: ${{ needs.source.outputs.commit }}" in text, name
        checkouts = re.findall(r"- uses: actions/checkout@[0-9a-f]{40} # v\d+(?:\.\d+)*\n\s+with: \{(.*)\}", text)
        assert checkouts and all('ref: "${{ needs.source.outputs.commit }}"' in c for c in checkouts), name
        helper_checkout_count = 1 if name == "draft" else 0
        assert text.count("actions/checkout@") == len(checkouts) + helper_checkout_count, name
    package = job(RELEASE, "package")
    assert "(git rev-parse HEAD) -cne $env:RELEASE_COMMIT" in package
    assert package.count("$env:RELEASE_COMMIT") >= 7
    draft = job(RELEASE, "draft")
    assert 'git merge-base --is-ancestor "$RELEASE_COMMIT" refs/remotes/origin/main' in draft
    assert '--commit "$RELEASE_COMMIT"' in draft
    assert "sha: process.env.RELEASE_COMMIT" in draft
    assert '--verify-tag --target "$RELEASE_COMMIT"' in draft
    assert '.source_commit "release/Cytellect-Setup-$RELEASE_VERSION.json")" = "$RELEASE_COMMIT"' in draft
    # The release text names the resolved commit, and a commit without its builder stops before the tag.
    assert "release_notes.py --release-dir release --version \"$RELEASE_VERSION\" --commit \"$RELEASE_COMMIT\"" in draft
    assert draft.index("test -f scripts/release_notes.py") < draft.index("sha: process.env.RELEASE_COMMIT")
    assert "GITHUB_SHA" not in draft
    helper_checkout = next(step for step in draft.split("      - ") if "path: automation" in step)
    # Nothing is signed, tagged or drafted for a commit that GitHub would refuse a tag or release for.
    steps = draft.split("      - ")
    confirm = next(i for i, step in enumerate(steps) if "confirmRelease(github, context, core)" in step)
    assert steps.index(helper_checkout) < confirm and "id: release" in steps[confirm]
    writing = [step for step in steps[confirm + 1:] if "uses: actions/upload" not in step]
    assert len(writing) == 5 and all("steps.release.outputs.current == 'true'" in step for step in writing)
    assert not any("createRef" in step or "gh release create" in step or "UPDATE_SIGNING_KEY" in step for step in steps[:confirm])
    assert "sparse-checkout: scripts/windows_exe_release.cjs" in helper_checkout
    assert "persist-credentials: false" in helper_checkout
    assert "UPDATE_SIGNING_KEY" not in helper_checkout


def test_manual_and_automatic_routes_enforce_their_release_protections():
    source = job(RELEASE, "source")
    assert "github.ref == 'refs/heads/main' &&" in source
    assert "github.event_name == 'workflow_dispatch' && !inputs.automatic" in source
    assert "vars.WINDOWS_EXE_AUTO_RELEASE == 'true'" in source
    assert "github.event.workflow_run.conclusion == 'success'" in source
    assert "github.event.workflow_run.event == 'push'" in source
    assert "github.event.workflow_run.head_repository.id == github.event.repository.id" in source
    package = job(RELEASE, "package")
    assert "!cancelled() && needs.proposal-compatibility.result == 'success' &&" in package
    assert "github.ref == 'refs/heads/main' && needs.source.outputs.artifact-run == ''" in package
    assert "needs: [source, proposal-compatibility]" in job(RELEASE, "package")
    draft = job(RELEASE, "draft")
    assert "needs: [source, proposal-compatibility, package]" in draft
    assert "inputs.automatic) && 'windows-exe-publish' || 'release'" in draft
    assert "needs.proposal-compatibility.result == 'success'" in draft
    assert "if: env.AUTOMATIC == 'true' && steps.release.outputs.current == 'true'" in draft
    assert 'if [ -z "$UPDATE_SIGNING_KEY" ]' in draft
    assert "update_manifest.py verify --release-dir release" in draft and '--previous-source "$previous"' in draft
    assert "format('windows-release-idle-{0}', github.run_id) || 'windows-release' }}\n  cancel-in-progress: false" in RELEASE
    channel = job(RELEASE, "channel")
    assert "environment: windows-exe-channel" in channel
    assert "\n      contents: read\n" in channel and "\n      contents: write\n" not in channel
    assert "private-key: ${{ secrets.WINDOWS_EXE_CHANNEL_APP_PRIVATE_KEY }}" in channel
    assert RELEASE.count("secrets.WINDOWS_EXE_CHANNEL_APP_PRIVATE_KEY") == 1
    assert "owner: genellect\n          repositories: cytellect\n          permission-contents: write" in channel
    assert "token: ${{ steps.channel-token.outputs.token }}" in channel
    assert "services/api/src/cytellect_api/update_signature.py" in channel
    assert "!inputs.channel_only" in source
    assert "inputs.channel_only && vars.WINDOWS_EXE_AUTO_RELEASE != 'true'" in channel


def test_ai_compatibility_gates_the_exact_source_without_exposing_tokens_to_packaging():
    gate = job(RELEASE, "proposal-compatibility")
    assert "needs: [source, reserve]" in gate
    assert "needs.source.result == 'success'" in gate
    assert 'ref: "${{ needs.source.outputs.commit }}"' in gate
    assert "scripts/dev.py doctor --proposal-version" in gate
    assert "secrets.PROPOSAL_PREFLIGHT_DEVICE_TOKEN" in gate and "vars.PROPOSAL_PREFLIGHT_URL" in gate
    assert "secrets.PROPOSAL_PREFLIGHT_TOKEN" not in RELEASE
    assert "continue-on-error" not in gate and "doctor --live" not in gate
    assert "PROPOSAL_PREFLIGHT_DEVICE_TOKEN" not in job(RELEASE, "package") + job(RELEASE, "draft")


def test_main_ci_is_never_cancelled_by_a_later_merge():
    # A shared group would also let a newer main run replace a pending one, so main runs get
    # their own group; pull requests and other refs still cancel superseded runs.
    concurrency = CI.split("\nconcurrency:\n", 1)[1].split("\njobs:", 1)[0]
    assert concurrency.splitlines() == [
        "  group: ${{ github.ref == 'refs/heads/main' && format('verify-main-{0}', github.run_id)"
        " || format('verify-{0}', github.ref) }}",
        "  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}",
    ]


def test_the_scientific_receipt_counts_the_suite_on_the_ways_that_are_distributed():
    """It once counted the shards of the earlier ways, which no edition uses any more."""
    suite, receipt = job(CI, "python-tests"), job(CI, "python")
    distributed = next(iter(re.findall(r'paths: \[",", "([^"]+)"\]', suite)))
    assert set(distributed.split(",")) == set(DEFAULT.split(","))
    assert suite.count("${{ matrix.paths == ',' && 'python-tests' || 'fast-path-tests' }}") == 2  # the job's name and its artifact
    assert re.findall(r"pattern: (\S+)", receipt) == ["fast-path-tests-*"]


def test_the_fiji_job_that_a_release_requires_covers_both_ways_to_start_the_engine():
    """The earlier way first, before the job prepares an engine in the same Fiji directory."""
    steps = job(CI, "fiji-browser").split("\n      - ")
    (earlier,), (prepared,) = ([index for index, step in enumerate(steps) if "uv run pytest -m fiji" in step and
                                ('CYTELLECT_FAST_PATHS: ","' in step) is old] for old in (True, False))
    assert earlier < prepared and "prepare_engine.py" not in "".join(steps[:prepared])
    paths = re.search(r"CYTELLECT_FAST_PATHS: (\S+)", steps[prepared])
    assert paths and paths[1] in job(CI, "python-tests")  # all of the new ways, as in the Linux suite
    assert steps[prepared].index("prepare_engine.py") < steps[prepared].index("pytest -m fiji")
    smoke = next(step for step in steps if "container_smoke.py" in step)
    assert "for paths in , engine-start; do" in smoke and '-e CYTELLECT_FAST_PATHS="$paths"' in smoke


def condition(name: str) -> str:
    """The job-level `if` of a job in ci.yml."""
    return next(line for line in job(CI, name).splitlines() if line.startswith("    if: "))


def test_windows_jobs_run_after_merge_and_not_on_a_pull_request():
    names = [name for name in re.findall(r"^  ([\w-]+):$", CI.split("\njobs:\n", 1)[1], re.M) if "windows" in name]
    assert {"local-windows", "windows-tests", "python-windows-314", "windows-installed", "windows-installer"} <= set(names)
    for name in names:
        assert "github.event_name != 'pull_request'" in condition(name), name
    msix = (WORKFLOWS / "windows-msix.yml").read_text(encoding="utf-8")
    triggers = msix.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert re.findall(r"^  ([\w-]+):", triggers, re.M) == ["push", "workflow_dispatch"]
    assert "    branches: [main]\n" in triggers


def test_the_suite_runs_on_postgresql_as_it_does_on_sqlite():
    """The same halves, condition and command, on a pinned image, and no receipt the python job would count a second time."""
    sqlite, postgres = job(CI, "python-tests"), job(CI, "postgres-tests")
    command = r'run: (uv run python scripts/run_test_shards\.py .*) --shard-output'
    assert re.findall(command, postgres) == re.findall(command, sqlite) and len(re.findall(command, sqlite)) == 1
    assert condition("postgres-tests") == condition("python-tests") and "        part: [0, 1]\n" in postgres
    assert re.search(r"        image: postgres:17-bookworm@sha256:[0-9a-f]{64} ", postgres)
    assert "CYTELLECT_TEST_DATABASE_URL: postgresql+psycopg://" in postgres and "upload-artifact" not in postgres
    # Every other job, those of the Windows version among them, runs without what only the Web service uses.
    assert CI.count("--extra cloud") == postgres.count("--extra cloud") == 1
    # What an audit in Verify does not see is audited weekly.
    weekly = (WORKFLOWS / "dependency-scan.yml").read_text(encoding="utf-8")
    assert "uv sync --locked --dev --extra cloud\n" in weekly and "scripts/audit_python.py --local\n" in weekly


def test_the_images_of_the_web_service_are_tried_before_merging_and_never_hold_up_the_pc_version():
    """Its releases need a run on main without any failure."""
    images = job(CI, "cloud-image")
    assert condition("cloud-image").strip() == "if: github.event_name != 'push' && needs.changes.outputs.python == 'true'"
    assert condition("bundle-tests") == condition("cloud-image")
    assert "for stage in cloud-api cloud-check; do" in images and '--build-arg "CYTELLECT_CODE_REVISION=$GITHUB_SHA"' in images
    # A failure ends the job.
    assert "continue-on-error" not in images and "||" not in images
    # Without one of these the tests would be skipped, and the job would pass.
    [tried] = [step for step in images.split("\n      - ") if "uv run pytest tests/test_cloud_image.py" in step]
    needed = re.findall(r'os\.environ\.get\("(\w+)"', (ROOT / "tests/test_cloud_image.py").read_text(encoding="utf-8"))
    assert len(needed) == 3 and all(f"\n          {name}: " in tried for name in needed)
    # The screens are public as well.
    [scan] = [step for step in job(CI, "web").split("\n      - ") if "--directory apps/web/out" in step]
    assert "\n        if: github.event_name != 'push'" in scan and "build:cloud" in job(CI, "web").split(scan)[0].splitlines()[-2]


ALL, NONE = "success success success success success", "success success success skipped skipped"


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs in bash on a Linux runner")
@pytest.mark.parametrize(("selected", "results", "event", "cloud", "passes"), [
    ("true", ALL, "pull_request", "success success", True),
    ("true", ALL, "workflow_dispatch", "success success", True),
    ("true", ALL, "push", "skipped skipped", True),
    ("false", NONE, "pull_request", "skipped skipped", True),
    ("false", NONE, "push", "skipped skipped", True),
    ("true", NONE, "pull_request", "success success", False),
    ("true", "success success success failure success", "pull_request", "success success", False),
    ("true", "success success success success failure", "pull_request", "success success", False),
    ("true", "success success success success skipped", "push", "skipped skipped", False),
    ("false", "success failure success skipped skipped", "pull_request", "skipped skipped", False),
    ("false", "success success cancelled skipped skipped", "pull_request", "skipped skipped", False),
    ("true", ALL, "pull_request", "failure failure", False),
    ("true", ALL, "pull_request", "skipped skipped", False),
    ("true", ALL, "workflow_dispatch", "cancelled cancelled", False),
    ("true", ALL, "pull_request", "success failure", False),
    ("true", ALL, "pull_request", "success skipped", False),
    ("true", ALL, "push", "skipped failure", False),
    ("", "failure skipped success skipped skipped", "pull_request", "skipped skipped", False),
])
def test_the_python_check_passes_only_when_every_part_passed(selected, results, event, cloud, passes):
    """The branch protection reads a skipped job as passed, so the python job must always run and decide."""
    text = job(CI, "python")
    assert condition("python").strip() == "if: always()"
    assert "    needs: [changes, python-tests, postgres-tests, cloud-image, bundle-tests, varied-images, python-checks, security-scans]\n" in text
    assert re.findall(r"needs\.([\w-]+)\.result", text) == [
        "changes", "python-checks", "security-scans", "python-tests", "postgres-tests", "cloud-image", "bundle-tests", "varied-images"]
    script = text.split("        run: |\n", 1)[1].split("\n      - ", 1)[0]
    ended = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True,
                           env={**os.environ, "SELECTED": selected, "RESULTS": results, "EVENT": event, "CLOUD": cloud,
                                "WEB": "false", "VARIED": "success" if selected == "true" else "skipped"})
    assert (ended.returncode == 0) is passes, ended.stdout + ended.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs in bash on a Linux runner")
@pytest.mark.parametrize(("selected", "web", "varied", "passes"), [
    ("true", "true", "success", True), ("false", "true", "success", True), ("false", "false", "skipped", True),
    ("true", "false", "failure", False), ("false", "true", "failure", False), ("false", "true", "skipped", False), ("true", "true", "cancelled", False),
])
def test_the_python_check_needs_the_varied_images_where_the_api_or_the_screens_change(selected, web, varied, passes):
    assert condition("varied-images").strip() == "if: needs.changes.outputs.python == 'true' || needs.changes.outputs.web == 'true'"
    script = job(CI, "python").split("        run: |\n", 1)[1].split("\n      - ", 1)[0]
    ended = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True, env={
        **os.environ, "SELECTED": selected, "RESULTS": ALL if selected == "true" else NONE, "EVENT": "push", "CLOUD": "skipped skipped", "WEB": web, "VARIED": varied})
    assert (ended.returncode == 0) is passes, ended.stdout + ended.stderr
