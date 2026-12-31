"""Single entry point for local setup and the checks pull-request CI runs.

Standard library only, so it runs before `uv sync` and on Windows:

    python3 scripts/dev.py setup [--fiji DIR] [--cellpose DIR]
    python3 scripts/dev.py check [python] [web] [--related | --changed] [--base REF] [--fiji]
    python3 scripts/dev.py changed [--base REF]
    python3 scripts/dev.py contracts
    python3 scripts/dev.py audit [--out DIR]
    python3 scripts/dev.py doctor [--live | --proposal-version]
    python3 scripts/dev.py costs [--month YYYY-MM] [--json]
    python3 scripts/dev.py serve [--data-dir DIR] [--skip-build]
    python3 scripts/dev.py public-inputs [DATASET ...] [--out DIR]

`check` runs the same commands as the `python` and `web` jobs in
.github/workflows/ci.yml; tests/test_dev_commands.py fails when the two drift.
`changed` and `check --changed` pick the areas from the changed files with the
rules pull-request CI uses (scripts/ci_changes.py). `check --related` is the short
local loop: lint, types, and only the tests that import or name the changed files
(scripts/related_tests.py); pull-request CI still runs the full Linux suites.
Browser, container and Windows-installer checks stay CI-only (see docs/ci.md).

`serve` runs the analysis screen as installations do (API, worker, production web
build) for testing with registered public images; `doctor` reports whether Fiji,
the cloud GPU and the analysis-proposal service are ready for it. `costs` (owner
environment) prints the month's proposal-relay ledger and Cloudflare usage, read-only.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from ci_changes import AREAS, REGISTRY, registry_change_areas, select_changes
from related_tests import related_tests

ROOT = Path(__file__).resolve().parents[1]
API_ORIGIN = "http://localhost:8000"
APP_ORIGIN = "http://localhost:3000"
# The deployed Modal server (infra/modal_cellpose.py, Cellpose Modal deploy workflow); authentication required.
MODAL_CELLPOSE_URL = "https://genellect--cytellect-cellpose-cellposeserver.us-east.modal.direct"
USER_AGENT = "cytellect-dev"  # Cloudflare refuses Python's default agent (error 1010)
# Where scripts/linux_setup.sh provisions pinned tools and Fiji (its env.sh exports them).
DEV_RUNTIME = Path.home() / ".local/share/cytellect-dev"
# Keys kept on a development machine (CONTRIBUTING.md, 外部サービス); env.sh loads it.
KEY_FILE = Path.home() / ".config/cytellect/dev.env"
# `doctor --owner`: the owner's operations (CONTRIBUTING.md, オーナーの環境). Read-only calls only.
OWNER = "genellect"
REPOSITORY = "genellect/cytellect"
MODAL_DEPLOY_ENVIRONMENT = "modal-deploy"
CLOUDFLARE_VERIFY_URL = "https://api.cloudflare.com/client/v4/user/tokens/verify"
HUGGING_FACE_WHOAMI_URL = "https://huggingface.co/api/whoami-v2"
VERCEL_USER_URL = "https://api.vercel.com/v2/user"
# In a cloud session the environment's network secret replaces this header value at the proxy.
CREDENTIAL_PLACEHOLDER = "placeholder-replaced-by-network-secret"
CONTRACT_OUTPUTS = ("packages/contracts", "apps/web/src/lib/generated.ts", "apps/web/src/lib/recipe-defaults.json")
OPENAPI = ("uv", "run", "cytellect", "openapi", "--output", "packages/contracts/openapi.json",
           "--recipe-defaults", "apps/web/src/lib/recipe-defaults.json")

# The committed contracts match the API (the first steps of the web job).
CONTRACT_CHECKS: tuple[tuple[str, ...], ...] = (
    OPENAPI,
    ("pnpm", "contracts"),
    ("git", "diff", "--exit-code", "--", *CONTRACT_OUTPUTS),
)
WEB_CHECK = ("pnpm", "check")
WORKER_CHECK = ("pnpm", "--filter", "@cytellect/proposal-worker", "check")
ENTRY_CHECK = ("pnpm", "--filter", "@cytellect/app-worker", "check")
# The checks each pull-request CI area runs, in CI order.
RUFF = ("uv", "run", "ruff", "check", ".")
MYPY = ("uv", "run", "mypy", "packages/analysis/src", "services")
# The whole suite as parallel shards on this machine (scripts/run_test_shards.py).
PYTEST = ("uv", "run", "python", "scripts/run_test_shards.py", "tests", "-m", "not fiji")
# The 3-day dependency cooldown and its advisory-backed exceptions (CONTRIBUTING.md).
COOLDOWN_CHECK = ("uv", "run", "python", "scripts/check_dependency_cooldown.py")
CHECKS: dict[str, tuple[tuple[str, ...], ...]] = {
    "python": (
        RUFF,
        MYPY,
        ("uv", "run", "python", "scripts/generate_planning_fixtures.py", "--check"),
        PYTEST,
        ("uv", "run", "python", "scripts/check_public_tree.py"),
        ("uv", "run", "python", "scripts/check_docs.py"),
        COOLDOWN_CHECK,
        ("uv", "run", "python", "scripts/proposal_schema.py", "--check"),
    ),
    "web": (
        *CONTRACT_CHECKS,
        ("uv", "run", "python", "scripts/check_web_container_context.py"),
        WEB_CHECK,
        ("pnpm", "test"),
        WORKER_CHECK,
        ("pnpm", "--filter", "@cytellect/proposal-worker", "test"),
        ("pnpm", "--filter", "@cytellect/proposal-worker", "test:deployment"),
        ENTRY_CHECK,
        ("pnpm", "--filter", "@cytellect/app-worker", "test"),
        ("node", "--test", "apps/web/scripts/finalize-local-export.test.mjs"),
        ("node", "--test", "apps/web/scripts/build-cloud.test.mjs"),
        ("node", "--test", "apps/web/scripts/flow-*.test.mjs"),
        ("pnpm", "build"),
        ("pnpm", "--filter", "@cytellect/web", "build:local"),
        ("uv", "run", "python", "scripts/check_local_web_bundle.py"),
        ("pnpm", "--filter", "@cytellect/web", "build:cloud"),
    ),
}
RELATED_PYTEST = ("uv", "run", "pytest")
FIJI_CHECK = ("uv", "run", "pytest", "-m", "fiji")
# The landing-page job without its browser tests, which stay in CI (tests/test_dev_commands.py compares both).
LP_CHECKS: tuple[tuple[str, ...], ...] = (WEB_CHECK, ("pnpm", "test"), ("pnpm", "build"))
# What the python job runs on every change, documentation-only ones included (docs/ci.md, ジョブの選び方).
DOC_CHECKS: tuple[tuple[str, ...], ...] = (
    ("uv", "run", "python", "scripts/check_docs.py"),
    ("uv", "run", "python", "scripts/check_public_tree.py"),
    COOLDOWN_CHECK,
)


def run(argv: tuple[str, ...] | list[str], env: dict[str, str] | None = None, ok: tuple[int, ...] = (0,)) -> None:
    print("$ " + shlex.join(argv), flush=True)
    executable = shutil.which(argv[0])
    if executable is None:
        sys.exit(f"{argv[0]} is not installed; see CONTRIBUTING.md for the required tools")
    result = subprocess.run([executable, *argv[1:]], cwd=ROOT, env=env)
    if result.returncode not in ok:
        sys.exit(f"Failed ({result.returncode}): {shlex.join(argv)}")


def outside_checkout(path: Path, label: str) -> Path:
    resolved = path.expanduser().resolve()
    if resolved == ROOT or ROOT in resolved.parents:
        sys.exit(f"{label} must be outside the checkout: {resolved}")
    return resolved


def scratch_env(data_dir: Path) -> dict[str, str]:
    return {**os.environ, "CYTELLECT_DATA_DIR": str(data_dir)}


def setup(args: argparse.Namespace) -> None:
    run(("uv", "sync", "--locked", "--dev"))
    run(("pnpm", "install", "--frozen-lockfile"))
    exports = []
    if args.fiji:
        fiji = outside_checkout(args.fiji, "Fiji runtime")
        if not fiji.exists():
            run(("uv", "run", "python", "scripts/fiji_setup.py", str(fiji)))  # platform follows the OS
        exports.append(f"CYTELLECT_FIJI_EXECUTABLE={shlex.quote(str(fiji))}")
    if args.cellpose:
        cellpose = outside_checkout(args.cellpose, "Cellpose runtime")
        python = subprocess.run(["uv", "python", "find", "3.12"], cwd=ROOT, capture_output=True, text=True)
        if python.returncode:
            sys.exit("Cellpose needs a Python 3.12 interpreter: run `uv python install 3.12` first")
        runtime, models = cellpose / "runtime", cellpose / "models"
        run(("uv", "run", "python", "scripts/cellpose_setup.py", str(runtime), "--model-cache", str(models),
             "--python", python.stdout.strip()))
        executable = runtime / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        exports += [f"CYTELLECT_CELLPOSE_PYTHON={shlex.quote(str(executable))}",
                    f"CYTELLECT_CELLPOSE_MODEL_DIR={shlex.quote(str(models))}"]
    if exports:
        print("\nSet these for `cytellect serve`, `cytellect-worker` and `check --fiji`:")
        print("export " + " ".join(exports))


def changed_paths(base: str) -> list[str]:
    """Files that differ from `base`: this branch's commits, staged and unstaged edits, untracked files."""
    paths: set[str] = set()
    for argv in (("git", "diff", "--name-only", f"{base}...HEAD"), ("git", "diff", "--name-only", "HEAD"),
                 ("git", "ls-files", "--others", "--exclude-standard")):
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            sys.exit(f"Cannot list changes against {base}: {result.stderr.strip()} (run `git fetch origin main`)")
        paths.update(line for line in result.stdout.splitlines() if line)
    return sorted(paths)


def _registry_at(revision: str) -> dict | None:
    shown = subprocess.run(["git", "show", f"{revision}:{REGISTRY}"], cwd=ROOT, capture_output=True, text=True)
    try:
        loaded = json.loads(shown.stdout) if not shown.returncode else None
    except json.JSONDecodeError:
        return None
    return loaded if isinstance(loaded, dict) else None


def changed_areas(paths: list[str], base: str = "origin/main") -> frozenset[str]:
    """The pull-request CI areas for these files (scripts/ci_changes.py); none for no files or documentation only."""
    if not paths:
        return frozenset()
    registry_areas = None
    if REGISTRY in paths:
        merge_base = subprocess.run(["git", "merge-base", base, "HEAD"], cwd=ROOT, capture_output=True, text=True)
        old = _registry_at(merge_base.stdout.strip() or base)
        try:
            new = json.loads((ROOT / REGISTRY).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            new = None
        if isinstance(old, dict) and isinstance(new, dict):
            registry_areas = registry_change_areas(old, new)
    # The import graph is read from this checkout only when a web source changed.
    return select_changes(paths, registry_areas, root=str(ROOT))


def changed(args: argparse.Namespace) -> None:
    paths = changed_paths(args.base)
    print(f"Changed files against {args.base} and the working tree: {len(paths)}")
    for path in paths:
        print(f"  {path}")
    areas = changed_areas(paths, args.base)
    print("CI areas: " + (", ".join(area for area in AREAS if area in areas) or "none (documentation only)"))
    tests = related_tests(ROOT, paths) if paths else []
    print("Related Python tests: " + ("all (the test configuration changed)" if tests is None
                                      else f"{len(tests)}" + "".join(f"\n  {test}" for test in tests)))


def related_commands(paths: list[str], selected: frozenset[str],
                     tests: list[str] | None) -> list[tuple[str, ...]]:
    """The short local loop for a change: lint and types, the related tests, contracts and documents."""
    def under(*prefixes: str) -> list[str]:
        return [path for path in paths if path.startswith(prefixes)]

    commands: list[tuple[str, ...]] = []
    python = [path for path in paths if path.endswith(".py")]
    if python or "python" in selected:
        commands.append(RUFF)
    if any(path.startswith(("packages/analysis/src/", "services/")) for path in python):
        commands.append(MYPY)
    if tests is None:
        commands.append(PYTEST)
    elif tests:
        commands.append((*RELATED_PYTEST, *tests, "-m", "not fiji"))
    if "web" in selected and under("services/api/", "packages/analysis/", "packages/contracts/"):
        commands += CONTRACT_CHECKS
    web, worker = under("apps/web/"), under("services/proposal-worker/")
    entry = under("services/app-worker/")
    if web:
        commands.append(WEB_CHECK)
    for package, directory, changed_here in (("@cytellect/web", "apps/web/", web),
                                             ("@cytellect/proposal-worker", "services/proposal-worker/", worker),
                                             ("@cytellect/app-worker", "services/app-worker/", entry)):
        sources = [path[len(directory):] for path in changed_here if (ROOT / path).is_file()]
        if sources:
            commands.append(("pnpm", "--filter", package, "exec", "vitest", "related", "--run",
                             "--passWithNoTests", *sources))
    if worker:
        commands.append(WORKER_CHECK)
    if entry:
        commands.append(ENTRY_CHECK)
    return [*commands, *DOC_CHECKS]


def left_to_main(selected: frozenset[str]) -> None:
    """Pull requests run no Windows job (docs/ci.md)."""
    if "windows" in selected:
        print("Left to CI on main, after merge: windows")


def check(args: argparse.Namespace) -> None:
    extra: tuple[tuple[str, ...], ...] = ()
    if sum((bool(args.areas), args.changed, args.related)) > 1:
        sys.exit("Give areas, --changed or --related: only one of them")
    if args.base != "origin/main" and not (args.changed or args.related):
        sys.exit("--base needs --related or --changed")
    if args.related:
        paths = changed_paths(args.base)
        selected = changed_areas(paths, args.base)
        tests = related_tests(ROOT, paths) if paths else []
        areas, extra = [], tuple(related_commands(paths, selected, tests))
        print("Related Python tests: " + ("all (the test configuration changed)" if tests is None else str(len(tests))))
        print("Left to pull-request CI: the full suites of " + (
            ", ".join(a for a in AREAS if a in selected and a != "windows") or "no area"))
        left_to_main(selected)
    elif args.changed:
        selected = changed_areas(changed_paths(args.base), args.base)
        areas = [area for area in CHECKS if area in selected]
        # The web job covers the landing page, so lp is selected only without web. The python
        # area already runs the document checks; every other selection gets them here.
        extra = (LP_CHECKS if "lp" in selected else ()) + (() if "python" in areas else DOC_CHECKS)
        label = ", ".join(areas + (["lp (without its browser tests)"] if "lp" in selected else [])) or (
            "none (documentation only)" if not selected else "none")
        print("Local areas: " + label)
        ci_only = [area for area in AREAS if area in selected and area not in CHECKS and area != "windows"]
        if ci_only:
            print("Left to pull-request CI: " + ", ".join(ci_only))
        left_to_main(selected)
    else:
        areas = args.areas or list(CHECKS)
    unknown = sorted(set(areas) - set(CHECKS))
    if unknown:
        sys.exit(f"Unknown area: {', '.join(unknown)} (choose from {', '.join(CHECKS)})")
    if "python" in areas:
        ensure_figure_font()
    if args.fiji:
        ensure_fiji()
    with tempfile.TemporaryDirectory(prefix="cytellect-check-") as scratch:
        env = scratch_env(Path(scratch))
        for area in areas:
            for argv in CHECKS[area]:
                run(argv, env)
        for argv in extra:
            # Related modules whose tests all need Fiji leave nothing to run (pytest exit 5): not a failure.
            run(argv, env, ok=(0, 5) if args.related and argv[:3] == RELATED_PYTEST else (0,))
        if args.fiji:
            run(FIJI_CHECK, env)
    print("All selected checks passed.")


def contracts(_: argparse.Namespace) -> None:
    with tempfile.TemporaryDirectory(prefix="cytellect-contracts-") as scratch:
        env = scratch_env(Path(scratch))
        run(OPENAPI, env)
        run(("pnpm", "contracts"), env)
    print("Commit packages/contracts/openapi.json, recipe-defaults.json and generated.ts together.")


# Registered public images for trying the screens by hand (fixtures/public holds each source and license).
PUBLIC_INPUTS = {
    "bbbc007": "DNA and actin, two fields (a9, f9620): nucleus detection and the workspace browser tests (CC0)",
    "bbbc013": "DRAQ and FKHR-EGFP, three fields: channel gates, positive fraction and area-only (in the checkout)",
    "jump-plk1": "PLK1 knockout and control, three runs: group comparison (about 400 MB, CC0)",
    "nucleolar": "DAPI and NCL source image of the nucleolus validation (docs/public-nucleolar-validation.md)",
}


def public_inputs(args: argparse.Namespace) -> None:
    """Fetch and verify registered public images with the scripts the tests use; nothing else is downloaded."""
    unknown = sorted(set(args.datasets) - set(PUBLIC_INPUTS))
    if unknown:
        sys.exit(f"Unknown dataset: {', '.join(unknown)} (choose from {', '.join(PUBLIC_INPUTS)})")
    out = outside_checkout(args.out, "Public inputs")
    places = {}
    for dataset in args.datasets or ["bbbc007"]:
        target = out / dataset
        if dataset == "bbbc007":  # the browser-e2e job's preparation
            target = out / "workspace-inputs"
            run(("uv", "run", "python", "scripts/public_bbbc007.py", "--data-dir", str(out / "bbbc007"), "--download"))
            run(("uv", "run", "python", "scripts/prepare_workspace_bbbc007.py", "--data-dir", str(out / "bbbc007"),
                 "--output", str(target)))
            run(("uv", "run", "python", "scripts/check_workspace_inputs.py", str(target)))
        elif dataset == "bbbc013":
            target = ROOT / "fixtures/public/bbbc013"
        elif dataset == "jump-plk1":
            run(("uv", "run", "python", "scripts/public_jump_plk1.py", "--output", str(target)))
        else:
            run(("uv", "run", "python", "scripts/public_nucleolar.py", "--data-dir", str(target)))
        places[dataset] = target
    for dataset, target in places.items():
        print(f"{dataset}: {target}\n  {PUBLIC_INPUTS[dataset]}")


def audit(args: argparse.Namespace) -> None:
    out = outside_checkout(args.out, "Audit output") if args.out else Path(tempfile.mkdtemp(prefix="cytellect-audit-"))
    out.mkdir(parents=True, exist_ok=True)
    cache = out / "security-tools"
    run(("uv", "run", "python", "scripts/sbom.py", "--output", str(out / "dependency-inventory.json"),
         "--web-notices", str(out / "THIRD_PARTY_WEB_NOTICES.txt")))
    run(("uv", "run", "python", "scripts/audit_python.py", "--local", "--format", "cyclonedx-json", "--output", str(out / "python.cdx.json")))
    run(("pnpm", "audit", "--prod", "--audit-level", "high"))
    run(("uv", "run", "python", "scripts/scan_secrets.py", "--repo", ".", "--cache-dir", str(cache),
         "--output", str(out / "secrets.json")))
    if sys.platform.startswith("linux"):
        run(("uv", "run", "python", "scripts/scan_dependencies.py", "--repo", ".", "--cache-dir", str(cache),
             "--output", str(out / "dependencies.json")))
    else:
        # The pinned OSV-Scanner is a Linux build; CI runs the scan on every pull request.
        print("Malicious-package scan skipped: Linux only (it runs in CI on every pull request)")
    print(f"Audit reports: {out}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never resend a credential to another location."""

    def redirect_request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return None


def probe(request: urllib.request.Request, timeout: float) -> tuple[int, str]:
    """HTTP status and the service's error code, or (0, "unreachable"). Bodies are not printed."""
    request.add_header("User-Agent", USER_AGENT)
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            status, body = response.status, response.read(4096)
    except urllib.error.HTTPError as error:
        status, body = error.code, error.read(4096)
    except (urllib.error.URLError, OSError):
        return 0, "unreachable"
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    code = (payload.get("code") or payload.get("error") or "") if isinstance(payload, dict) else ""
    return status, code if isinstance(code, str) and len(code) < 80 else ""


def proposal_state(status: int, code: str) -> tuple[bool, str]:
    """Meaning of an authenticated empty proposal request; the service rejects `{}` before any model call."""
    if status == 400 and code == "request_invalid":
        return True, "device token accepted and proposals enabled (no model call was made)"
    if status == 401:
        return False, "device token rejected: issue a new invitation (docs/proposal-service.md)"
    if status == 503 and code in {"proposal_service_disabled", "budget_reconciliation_required"}:
        return False, f"service refuses proposals: {code}"
    return False, f"unexpected response {status or 'none'} {code}".rstrip()


def cellpose_state(status: int) -> tuple[bool, str]:
    if status == 200:
        return True, "connection key accepted; the GPU server answered"
    if status in (401, 403):
        return False, "connection key rejected: use the Modal proxy token as `wk-….ws-…` (docs/cloud-gpu.ja.md)"
    if status in (502, 503, 504):
        return False, (f"GPU server unavailable ({status}): starting (about 3 minutes), waiting for Modal GPU "
                       "capacity, stopped or out of budget; check the app in Modal")
    return False, f"unexpected response {status or 'none'}"


def proposal_token() -> str:
    path = os.environ.get("CYTELLECT_PROPOSAL_TOKEN_FILE", "")
    if path:
        try:
            return Path(path).expanduser().read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            return ""
    return os.environ.get("CYTELLECT_PROPOSAL_TOKEN", "").strip()


def cloud_env(base: dict[str, str]) -> dict[str, str]:
    """Cloud GPU settings from a Modal proxy token stored as its two parts (ID `wk-…`, secret `ws-…`).

    The analysis engine reads one bearer value, `ID.secret` (docs/cloud-gpu.ja.md); explicit
    CYTELLECT_CELLPOSE_REMOTE_* values take precedence.
    """
    env = dict(base)
    key, secret = env.get("CYTELLECT_MODAL_PROXY_KEY", "").strip(), env.get("CYTELLECT_MODAL_PROXY_SECRET", "").strip()
    if key and secret and not env.get("CYTELLECT_CELLPOSE_REMOTE_TOKEN"):
        env["CYTELLECT_CELLPOSE_REMOTE_TOKEN"] = f"{key}.{secret}"
    if key and env.get("CYTELLECT_CELLPOSE_REMOTE_TOKEN") and not env.get("CYTELLECT_CELLPOSE_REMOTE_URL"):
        env["CYTELLECT_CELLPOSE_REMOTE_URL"] = MODAL_CELLPOSE_URL
    return env


def figure_font() -> str:
    """The face the figure code selects (any Japanese font is not enough); empty when there is none."""
    return tool_version(("uv", "run", "--project", str(ROOT), "--no-sync", "python", "-c",
                         "from cytellect_analysis.figures import japanese_font; print(japanese_font())"))


def ensure_figure_font() -> None:
    """Linux: install the Japanese figure font on first use, for figures and their tests."""
    if not sys.platform.startswith("linux") or figure_font():
        return
    print("Installing the Japanese figure font (first use)", flush=True)
    run(("bash", "scripts/install_figure_font.sh"))
    if not figure_font():
        sys.exit("The Japanese figure font is still unavailable (see CONTRIBUTING.md)")


def ensure_fiji() -> str:
    """Fiji for `serve`, `check --fiji` and `e2e`: the configured one, installed on first use (pinned, hash-checked)."""
    fiji = fiji_path() or (str(DEV_RUNTIME / "fiji") if DEV_RUNTIME.exists() else "")
    if not fiji:
        sys.exit("Fiji is not set up: run `bash scripts/linux_setup.sh` (Linux) or `setup --fiji DIR` "
                 "and export CYTELLECT_FIJI_EXECUTABLE")
    path = outside_checkout(Path(fiji).expanduser(), "Fiji runtime")
    if not path.exists():
        print(f"Installing the pinned Fiji in {path} (first use, about a minute)", flush=True)
        run(("uv", "run", "python", "scripts/fiji_setup.py", str(path)))
    os.environ["CYTELLECT_FIJI_EXECUTABLE"] = str(path)
    return str(path)


def fiji_path() -> str:
    """CYTELLECT_FIJI_EXECUTABLE, else the cloud setup's Fiji, so a shell without env.sh still finds it."""
    configured = os.environ.get("CYTELLECT_FIJI_EXECUTABLE", "")
    if configured:
        return configured
    provisioned = DEV_RUNTIME / "fiji"
    return str(provisioned) if provisioned.exists() else ""


def pinned_versions() -> dict[str, str]:
    """The repository's own pins (.node-version, packageManager, CI's uv), so a version bump edits only those."""
    uv = set(re.findall(r"uv==([0-9.]+)", (ROOT / ".github/workflows/ci.yml").read_text()))
    if len(uv) != 1:
        sys.exit(f"CI must pin exactly one uv version, found {sorted(uv)}")
    return {"node": (ROOT / ".node-version").read_text().strip().split(".")[0],
            "pnpm": json.loads((ROOT / "package.json").read_text())["packageManager"].split("@", 1)[1],
            "uv": uv.pop()}


def tool_version(argv: tuple[str, ...]) -> str:
    executable = shutil.which(argv[0])
    if executable is None:
        return ""
    result = subprocess.run([executable, *argv[1:]], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def doctor(args: argparse.Namespace) -> None:
    if getattr(args, "proposal_version", False):
        from proposal_preflight import check_versions
        options = {}
        if getattr(args, "packaged_client", False):
            from cytellect_api.cloud_account import DEFAULT_CLOUD_URL
            options["expected_service"] = DEFAULT_CLOUD_URL
        else:
            for option, variable in (("proposal_prompt", "CYTELLECT_PROPOSAL_PROMPT_VERSION"),
                                     ("discussion_prompt", "CYTELLECT_DISCUSSION_PROMPT_VERSION")):
                if os.environ.get(variable):
                    options[option] = os.environ[variable]
        results = check_versions(os.environ.get("CYTELLECT_PROPOSAL_URL", "").strip(), proposal_token(), probe, **options)
        for route, version, accepted, detail in results:
            print(f"[{'ok' if accepted else 'NG'}] {route} {version}: {detail}")
        if not all(item[2] for item in results):
            sys.exit("AI prompt compatibility failed; do not distribute this client.")
        return
    if getattr(args, "packaged_client", False):
        sys.exit("--packaged-client requires --proposal-version")
    failed = False
    hint = f' (run `source "{DEV_RUNTIME / "env.sh"}"` first)' if (DEV_RUNTIME / "env.sh").exists() else ""

    def report(state: str, name: str, detail: str, cloud: bool = False) -> None:
        """Cloud services only warn unless required: development continues while a GPU is unavailable."""
        nonlocal failed
        if state == "NG" and cloud and not args.require_cloud:
            state = "!!"
        elif state == "--" and cloud and args.require_cloud:
            state = "NG"
        failed = failed or state == "NG"
        print(f"[{state}] {name}: {detail}")

    pins = pinned_versions()
    node = tool_version(("node", "-p", "process.versions.node"))
    ready = node.split(".")[0] == pins["node"]
    report("ok" if ready else "NG", "Node.js", (node or "not installed") + ("" if ready else hint))
    pnpm = tool_version(("pnpm", "--version"))
    report("ok" if pnpm == pins["pnpm"] else "NG", "pnpm", (pnpm or "not installed") + ("" if pnpm == pins["pnpm"] else hint))
    uv = tool_version(("uv", "--version"))
    ready = uv.split()[1:2] == [pins["uv"]]
    report("ok" if ready else "NG", "uv", (uv or "not installed") + ("" if ready else hint))
    if sys.platform.startswith("linux"):
        # Ask the figure code itself: any Japanese font is not enough, figures need one of FONT_FAMILIES.
        font = figure_font()
        report("ok" if font else "--", "Japanese figure font",
               font or "installed on first use by `check` and `serve` (`bash scripts/install_figure_font.sh`)")
    if KEY_FILE.exists():
        private = os.name == "nt" or KEY_FILE.stat().st_mode & 0o077 == 0
        report("ok" if private else "NG", "Key file", "readable only by you" if private
               else f"other users can read it: `chmod 600 {KEY_FILE}`")
    chromium = os.environ.get("CYTELLECT_CHROMIUM_EXECUTABLE", "")
    if chromium:
        report("ok" if Path(chromium).exists() else "NG", "Browser for tests", chromium)

    fiji = fiji_path() or (str(DEV_RUNTIME / "fiji") if DEV_RUNTIME.exists() else "")
    if not fiji:
        report("NG", "Fiji (StarDist)", "run `bash scripts/linux_setup.sh` (Linux) or `setup --fiji DIR`")
    else:
        path = Path(fiji).expanduser().resolve()
        inside = path == ROOT or ROOT in path.parents
        if inside:
            report("NG", "Fiji (StarDist)", f"inside the checkout: {path}")
        else:
            report("ok" if path.exists() else "--", "Fiji (StarDist)", "outside the checkout" if path.exists()
                   else "installed on first use by `serve`, `check --fiji` and `e2e`")

    env = cloud_env(dict(os.environ))
    url, key = env.get("CYTELLECT_CELLPOSE_REMOTE_URL", "").strip(), env.get("CYTELLECT_CELLPOSE_REMOTE_TOKEN", "")
    if not url:
        report("--", "Cloud GPU (Cellpose)", "not configured; Cellpose needs this or a CPU runtime (`setup --cellpose`)", cloud=True)
    elif not url.startswith("https://") or not key:
        report("NG", "Cloud GPU (Cellpose)", cloud=True, detail="set an https CYTELLECT_CELLPOSE_REMOTE_URL and CYTELLECT_CELLPOSE_REMOTE_TOKEN")
    elif not args.live:
        report("ok", "Cloud GPU (Cellpose)", "configured; `doctor --live` contacts it (starts the GPU for about 20 s)")
    else:
        headers = {"Authorization": "Bearer " + key}
        if env.get("CYTELLECT_CELLPOSE_REMOTE_SECRET"):
            headers["X-Cytellect-Secret"] = env["CYTELLECT_CELLPOSE_REMOTE_SECRET"]
        status, _ = probe(urllib.request.Request(url.rstrip("/") + "/health", headers=headers), timeout=180)
        ok, detail = cellpose_state(status)
        report("ok" if ok else "NG", "Cloud GPU (Cellpose)", detail, cloud=True)

    service, token = os.environ.get("CYTELLECT_PROPOSAL_URL", "").strip(), proposal_token()
    if not service:
        report("--", "Analysis proposals (LLM)", "not configured; the AI instruction box stays disabled", cloud=True)
    elif not service.startswith("https://") or not token:
        report("NG", "Analysis proposals (LLM)", cloud=True, detail="set an https CYTELLECT_PROPOSAL_URL and the device token")
    elif not args.live:
        report("ok", "Analysis proposals (LLM)", "configured; `doctor --live` checks the device token without a model call")
    else:
        request = urllib.request.Request(service.rstrip("/") + "/v1/proposals", data=b"{}", method="POST",
                                         headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        ok, detail = proposal_state(*probe(request, timeout=30))
        report("ok" if ok else "NG", "Analysis proposals (LLM)", detail, cloud=True)
    if getattr(args, "owner", False):
        for state, name, detail in owner_checks():
            report(state, name, detail)
    if failed:
        sys.exit("Some required parts are not ready (see CONTRIBUTING.md).")
    print("Ready. Cloud GPU and proposal items marked [!!] or [--] do not block development; "
          "pass --require-cloud to require them.")


def github_api(path: str) -> object:
    """`gh api` as the signed-in account (REST only: cloud sessions have no GraphQL); None on failure."""
    executable = shutil.which("gh")
    if executable is None:
        return None
    result = subprocess.run([executable, "api", path], capture_output=True, text=True)
    try:
        return json.loads(result.stdout) if result.returncode == 0 else None
    except ValueError:
        return None


def fetch_json(url: str, token: str, timeout: float = 20, payload: object = None,
               limit: int = 65536) -> tuple[int, object]:
    """Status and JSON body of an authenticated GET, or a POST of `payload` as JSON; the token is never printed."""
    headers = {"Authorization": "Bearer " + token, "User-Agent": USER_AGENT}
    data = None
    if payload is not None:
        data, headers["Content-Type"] = json.dumps(payload).encode(), "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            status, body = response.status, response.read(limit)
    except urllib.error.HTTPError as error:
        status, body = error.code, error.read(limit)
    except (urllib.error.URLError, OSError):
        return 0, None
    try:
        return status, json.loads(body)
    except ValueError:
        return status, None


def hugging_face_token() -> str:
    """HF_TOKEN, else the token `hf auth login` stores, else the cloud placeholder."""
    if os.environ.get("HF_TOKEN", "").strip():
        return os.environ["HF_TOKEN"].strip()
    home = Path(os.environ.get("HF_HOME", Path.home() / ".cache/huggingface"))
    try:
        return (home / "token").read_text(encoding="ascii").strip() or CREDENTIAL_PLACEHOLDER
    except (OSError, UnicodeError):
        return CREDENTIAL_PLACEHOLDER


def owner_tool_pins() -> dict[str, str]:
    """The versions .claude/owner-tools.sh installs, so a version bump edits only that script."""
    script = (ROOT / ".claude/owner-tools.sh").read_text(encoding="utf-8")
    return {name: re.search(rf"^{name}_version=(\S+)", script, re.M).group(1)  # type: ignore[union-attr]
            for name in ("vercel", "huggingface_hub")}


def owner_checks() -> list[tuple[str, str, str]]:
    """The owner's accounts and tools, by read-only calls: nothing is deployed, billed or printed."""
    results: list[tuple[str, str, str]] = []
    user, repository = github_api("user"), github_api(f"repos/{REPOSITORY}")
    login = user.get("login") if isinstance(user, dict) else None
    admin = isinstance(repository, dict) and bool((repository.get("permissions") or {}).get("admin"))
    if login == OWNER and admin:
        results.append(("ok", "GitHub (owner)", f"{login}, admin on {REPOSITORY}"))
    else:
        results.append(("NG", "GitHub (owner)", f"signed in as {login or 'nobody'}; the owner needs admin on "
                        f"{REPOSITORY} (`gh auth login`)"))
    wanted = {"MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"}

    def names(listing: object) -> set | None:
        return {entry.get("name") for entry in listing.get("secrets", [])} if isinstance(listing, dict) else None

    # The token belongs to the main-only environment alone; a repository-wide copy is readable from any branch.
    stored = names(github_api(f"repos/{REPOSITORY}/environments/{MODAL_DEPLOY_ENVIRONMENT}/secrets"))
    everywhere = names(github_api(f"repos/{REPOSITORY}/actions/secrets"))
    if stored is not None or everywhere is not None:
        missing, leftover = sorted(wanted - (stored or set())), sorted(wanted & (everywhere or set()))
        if stored is None:
            state, detail = "NG", f"the {MODAL_DEPLOY_ENVIRONMENT} environment is missing or not readable (docs/cloud-gpu.ja.md)"
        elif missing:
            state, detail = "NG", f"{MODAL_DEPLOY_ENVIRONMENT} environment secrets missing: {', '.join(missing)}"
        elif leftover:
            state, detail = "NG", f"delete the repository-wide copies: {', '.join(leftover)}"
        elif everywhere is None:
            state, detail = "--", "environment secrets stored; repository-wide secrets not readable here"
        else:
            state, detail = "ok", f"deploy token stored in the {MODAL_DEPLOY_ENVIRONMENT} environment secrets"
        results.append((state, "Modal deploy (GitHub Actions)", detail))
    else:
        # Cloud sessions cannot list Actions secrets; the last successful deploy is the evidence left.
        runs = github_api(f"repos/{REPOSITORY}/actions/workflows/cellpose-modal-deploy.yml/runs?status=success&per_page=1")
        last = runs.get("workflow_runs", [{}])[:1] if isinstance(runs, dict) else []
        when = last[0].get("created_at", "")[:10] if last else ""
        results.append(("--", "Modal deploy (GitHub Actions)", "environment secrets not readable here; "
                        + (f"last successful deploy {when}" if when else "no successful deploy found")))
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not token:
        results.append(("NG", "Cloudflare (proposal Worker)", "set CLOUDFLARE_API_TOKEN (in a cloud session, "
                        f"`{CREDENTIAL_PLACEHOLDER}` with the api.cloudflare.com network secret)"))
    else:
        status, body = fetch_json(CLOUDFLARE_VERIFY_URL, token)
        active = isinstance(body, dict) and body.get("success") and (body.get("result") or {}).get("status") == "active"
        results.append(("ok" if active else "NG", "Cloudflare (proposal Worker)",
                        "API token active" if active else f"API token not accepted ({status or 'unreachable'})"))
    for name, url, token, optional in (
            ("Hugging Face", HUGGING_FACE_WHOAMI_URL, hugging_face_token(),
             "public models need none, publishing models does"),
            ("Vercel", VERCEL_USER_URL, os.environ.get("VERCEL_TOKEN", "").strip() or CREDENTIAL_PLACEHOLDER,
             "the claude.ai Vercel connector covers deployments")):
        status, body = fetch_json(url, token)
        if status == 200 and isinstance(body, dict):
            who = body.get("name") or (body.get("user") or {}).get("username") or "accepted"
            results.append(("ok", name, f"signed in ({who})"))
        elif token != CREDENTIAL_PLACEHOLDER:
            # A token configured here was refused (expired or revoked): an operations credential is broken.
            results.append(("NG", name, f"the configured token was refused ({status or 'unreachable'}); renew it"))
        else:
            # Only the placeholder was sent: none is configured here, or a cloud network secret refused it.
            results.append(("--", name, f"no accepted token (none set here, or the network secret was refused); "
                            f"{optional}"))
    pins = owner_tool_pins()
    os.environ.setdefault("HF_HUB_DISABLE_UPDATE_CHECK", "1")  # no once-a-day hint in the version output (#226)
    for tool, argv, expected in (("Vercel CLI", ("vercel", "--version"), pins["vercel"]),
                                 # `--format quiet` prints the bare version in every context (#226): without an
                                 # AI agent, `hf` defaults to human output.
                                 ("Hugging Face CLI", ("hf", "version", "--format", "quiet"), pins["huggingface_hub"])):
        lines = tool_version(argv).splitlines()
        results.append(("ok" if expected in lines else "NG", tool, expected if expected in lines
                        else (lines[0] if lines else "not installed (`bash .claude/owner-tools.sh`)")))
    return results


# `costs`: this month's spending of the proposal relay, read-only (docs/drafts/cost-controls/plan.md §6.5).
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"
PROPOSAL_WORKER = "cytellect-proposal"
PROPOSAL_DATABASE = "cytellect-proposal"
# Workers Free plan, per account and UTC day.
FREE_PLAN_DAILY = {"requests": 100_000, "rows_read": 5_000_000, "rows_written": 100_000}
# Worker variables that define the limits and tariffs; no other binding is ever printed.
COST_VARIABLES = (
    "MONTHLY_BUDGET_USD", "USER_PROPOSAL_USD_MONTH", "DEVICE_PROPOSAL_USD_MONTH", "DEVICE_HOURLY_REQUESTS",
    "DEVICE_MONTHLY_REQUESTS", "OPENAI_MODEL", "PRICE_INPUT_USD_PER_MTOK", "PRICE_OUTPUT_USD_PER_MTOK",
    "PRICE_CACHED_INPUT_USD_PER_MTOK", "PRICE_CACHE_WRITE_USD_PER_MTOK",
    "MAX_OUTPUT_TOKENS", "ANTHROPIC_MAX_OUTPUT_TOKENS", "REASONING_EFFORT", "GPU_MONTHLY_SECONDS",
    "USER_GPU_SECONDS_MONTH",
)
_SAFE_VALUE = re.compile(r"[A-Za-z0-9._-]{0,64}")
_SELECT = re.compile(r"\s*SELECT\s", re.I)
_WRITE_WORDS = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|"
                          r"BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE|TRUNCATE)\b", re.I)
COST_CAVEATS = (
    "Ledger USD is the Worker's own calculation, not an invoice, and is higher than the providers' bills: "
    "non-cached input is counted at the cache-write tariff, and a failed call whose billing is unknown "
    "stays at its worst case.",
    "Not readable here: the providers' credit balances and spend limits (Anthropic, OpenAI, Modal) and the "
    "Cloudflare plan; check them in each console.",
)


def select_only(sql: str) -> str:
    """The D1 query API runs any SQL: only a single SELECT statement is ever sent."""
    if not _SELECT.match(sql) or ";" in sql or _WRITE_WORDS.search(sql):
        raise ValueError("costs sends SELECT statements only")
    return sql


class CloudflareReader:
    """Read-only calls for one account: GET, a GraphQL query, and SELECT statements through the D1 query API."""

    def __init__(self, account: str, token: str) -> None:
        self.account, self.token = account, token

    def get(self, path: str) -> tuple[int, object]:
        return fetch_json(f"{CLOUDFLARE_API}/accounts/{self.account}{path}", self.token)

    def select(self, database: str, sql: str, params: list[object]) -> tuple[list[dict] | None, str]:
        """Rows, or None with the reason: "schema" for a table or column a migration has not added yet."""
        status, body = fetch_json(f"{CLOUDFLARE_API}/accounts/{self.account}/d1/database/{database}/query",
                                  self.token, payload={"sql": select_only(sql), "params": params}, limit=1 << 20)
        results = body.get("result") if isinstance(body, dict) else None
        if status == 200 and isinstance(body, dict) and body.get("success") and isinstance(results, list) and results \
                and isinstance(results[0], dict) and isinstance(results[0].get("results"), list):
            return results[0]["results"], ""
        errors = body.get("errors") if isinstance(body, dict) else None
        messages = " ".join(str(error.get("message", "")) for error in errors if isinstance(error, dict)) \
            if isinstance(errors, list) else ""
        return None, "schema" if re.search(r"no such (table|column)", messages) else f"HTTP {status or 'unreachable'}"

    def graphql(self, query: str, variables: dict[str, object]) -> object:
        status, body = fetch_json(f"{CLOUDFLARE_API}/graphql", self.token, payload={"query": query, "variables": variables},
                                  limit=1 << 20)
        if status != 200 or not isinstance(body, dict) or body.get("errors"):
            return None
        accounts = ((body.get("data") or {}).get("viewer") or {}).get("accounts")
        return accounts[0] if isinstance(accounts, list) and accounts and isinstance(accounts[0], dict) else None


USAGE_QUERY = """query Usage($account: string!, $start: Date!, $end: Date!) {
  viewer { accounts(filter: {accountTag: $account}) {
    workers: workersInvocationsAdaptive(limit: 10000, filter: {date_geq: $start, date_leq: $end}) {
      sum { requests } dimensions { date scriptName } }
    d1: d1AnalyticsAdaptiveGroups(limit: 10000, filter: {date_geq: $start, date_leq: $end}) {
      sum { rowsRead rowsWritten } dimensions { date databaseId } }
  } }
}"""


def _number(value: object) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _share(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole > 0 else None


def _month_range(month: str, today: datetime.date) -> tuple[str, str]:
    year, number = (int(part) for part in month.split("-"))
    first = datetime.date(year, number, 1)
    following = datetime.date(year + number // 12, number % 12 + 1, 1)
    last = min(following - datetime.timedelta(days=1), today)
    return first.isoformat(), max(first, last).isoformat()


def worker_settings(reader: CloudflareReader) -> tuple[dict[str, str], bool | None, str | None, str]:
    """Allowlisted plain-text variables, whether owner notices are configured, the bound D1 database, a note."""
    status, body = reader.get(f"/workers/scripts/{PROPOSAL_WORKER}/settings")
    bindings = (body.get("result") or {}).get("bindings") if isinstance(body, dict) else None
    if status != 200 or not isinstance(bindings, list):
        return {}, None, None, f"Worker settings not readable (HTTP {status or 'unreachable'})"
    plain = {item.get("name"): item.get("text") for item in bindings
             if isinstance(item, dict) and item.get("type") == "plain_text"}
    secrets = {item.get("name") for item in bindings if isinstance(item, dict) and item.get("type") == "secret_text"}
    variables: dict[str, str] = {}
    for name in COST_VARIABLES:
        if name in plain:
            value = plain[name]
            text = value if isinstance(value, str) else ""
            variables[name] = text if _SAFE_VALUE.fullmatch(text) else "(unexpected value, not shown)"
    owner = bool(str(plain.get("OWNER_EMAIL") or "").strip()) or "OWNER_EMAIL" in secrets
    notices = owner and bool(str(plain.get("MAIL_FROM") or "").strip()) and "RESEND_API_KEY" in secrets
    database = next((str(item.get("id") or item.get("database_id")) for item in bindings
                     if isinstance(item, dict) and item.get("type") == "d1" and item.get("name") == "DB"
                     and (item.get("id") or item.get("database_id"))), None)
    return variables, notices, database, ""


def ledger_report(reader: CloudflareReader, database: str, month: str) -> tuple[dict, list[str]]:
    notes: list[str] = []
    ledger: dict[str, object] = {}

    def rows(sql: str, params: list[object], what: str, since: str = "0005") -> list[dict] | None:
        found, reason = reader.select(database, sql, params)
        if found is None:
            notes.append(f"{what}: not available before migration {since}" if reason == "schema"
                         else f"{what}: query failed ({reason})")
        return found

    totals = rows("SELECT COUNT(*) AS requests, COALESCE(SUM(calls), 0) AS calls, "
                  "COALESCE(SUM(CASE WHEN spent_usd = 0 THEN 1 ELSE 0 END), 0) AS zero, "
                  "COALESCE((SELECT spent_usd FROM usage_months WHERE month = ?), 0) AS usd "
                  "FROM settlements WHERE month = ?", [month, month], "settlements")
    if totals:
        ledger.update(settled_requests=int(_number(totals[0].get("requests"))), model_calls=int(_number(totals[0].get("calls"))),
                      zero_settlements=int(_number(totals[0].get("zero"))), ledger_usd=_number(totals[0].get("usd")))
    models = rows("SELECT model, COUNT(*) AS requests, COALESCE(SUM(calls), 0) AS calls, COALESCE(SUM(spent_usd), 0) AS usd "
                  "FROM settlements WHERE month = ? GROUP BY model ORDER BY usd DESC", [month], "cost per model")
    if models is not None:
        ledger["models"] = [{"model": row.get("model") if isinstance(row.get("model"), str) else None,
                             "requests": int(_number(row.get("requests"))), "calls": int(_number(row.get("calls"))),
                             "usd": _number(row.get("usd"))} for row in models]
    held = rows("SELECT COUNT(*) AS count, COALESCE(SUM(amount_usd), 0) AS usd FROM reservations WHERE month = ?",
                [month], "reservations")
    if held:
        ledger["reservations"] = {"count": int(_number(held[0].get("count"))), "usd": _number(held[0].get("usd"))}
    incidents = rows("SELECT COUNT(*) AS count FROM budget_incidents WHERE resolved_at IS NULL", [], "budget incidents")
    if incidents:
        ledger["open_incidents"] = int(_number(incidents[0].get("count")))
    # An incident's notice is keyed by its settlement ("incident:<id>"); only the kind is reported, never the id.
    notices = rows("SELECT CASE WHEN threshold LIKE 'incident%' THEN 'incident' ELSE threshold END AS threshold, "
                   "sent_at IS NOT NULL AS sent FROM budget_notices WHERE month = ? ORDER BY threshold, attempted_at",
                   [month], "owner notices")
    if notices is not None:
        ledger["notices"] = [{"threshold": "incident" if str(row.get("threshold")).startswith("incident") else str(row.get("threshold")),
                              "sent": bool(row.get("sent"))} for row in notices]
    total = _number(ledger.get("ledger_usd"))
    # Aggregates only: never a device hash, an address or the number of a laboratory.
    devices = rows("SELECT COUNT(*) AS count, COALESCE(MAX(usd), 0) AS top FROM (SELECT SUM(spent_usd) AS usd "
                   "FROM settlements WHERE month = ? AND device IS NOT NULL GROUP BY device HAVING SUM(spent_usd) > 0)",
                   [month], "spend per device")
    if devices:
        ledger["devices_with_spend"] = int(_number(devices[0].get("count")))
        ledger["highest_device_share_percent"] = _share(_number(devices[0].get("top")), total)
    users = rows("SELECT COUNT(*) AS count, COALESCE(MAX(proposal_usd), 0) AS top FROM user_usage "
                 "WHERE month = ? AND proposal_usd > 0", [month], "spend per user")
    if users:
        ledger["users_with_spend"] = int(_number(users[0].get("count")))
        ledger["highest_user_share_percent"] = _share(_number(users[0].get("top")), total)
    labs = rows("SELECT COUNT(*) AS count, COALESCE(MAX(proposal_usd), 0) AS top FROM lab_ai_usage "
                "WHERE month = ? AND proposal_usd > 0", [month], "spend per laboratory", "0006")
    if labs:
        ledger["labs_with_spend"] = int(_number(labs[0].get("count")))
        ledger["highest_lab_share_percent"] = _share(_number(labs[0].get("top")), total)
    return ledger, notes


def cloudflare_usage(reader: CloudflareReader, database: str | None, month: str, today: datetime.date) -> dict | None:
    start, end = _month_range(month, today)
    account = reader.graphql(USAGE_QUERY, {"account": reader.account, "start": start, "end": end})
    if not isinstance(account, dict):
        return None
    requests: dict[str, float] = {}
    relay = 0.0
    for group in account.get("workers") or []:
        if not isinstance(group, dict):
            continue
        dimensions, count = group.get("dimensions") or {}, _number((group.get("sum") or {}).get("requests"))
        day = str(dimensions.get("date", ""))
        requests[day] = requests.get(day, 0.0) + count
        if dimensions.get("scriptName") == PROPOSAL_WORKER:
            relay += count
    read: dict[str, float] = {}
    written: dict[str, float] = {}
    relay_rows = [0.0, 0.0]
    for group in account.get("d1") or []:
        if not isinstance(group, dict):
            continue
        dimensions, sums = group.get("dimensions") or {}, group.get("sum") or {}
        day = str(dimensions.get("date", ""))
        read[day] = read.get(day, 0.0) + _number(sums.get("rowsRead"))
        written[day] = written.get(day, 0.0) + _number(sums.get("rowsWritten"))
        if database and dimensions.get("databaseId") == database:
            relay_rows[0] += _number(sums.get("rowsRead"))
            relay_rows[1] += _number(sums.get("rowsWritten"))

    def busiest(per_day: dict[str, float], limit: int) -> dict | None:
        if not per_day:
            return None
        day = max(per_day, key=lambda key: (per_day[key], key))
        return {"date": day, "count": int(per_day[day]), "free_plan_daily_limit": limit,
                "share_percent": _share(per_day[day], limit)}

    return {"from": start, "to": end, "relay_worker_requests": int(relay),
            "busiest_day_requests": busiest(requests, FREE_PLAN_DAILY["requests"]),
            "relay_d1_rows": {"read": int(relay_rows[0]), "written": int(relay_rows[1])},
            "busiest_day_d1_rows_read": busiest(read, FREE_PLAN_DAILY["rows_read"]),
            "busiest_day_d1_rows_written": busiest(written, FREE_PLAN_DAILY["rows_written"])}


def cost_report(account: str, token: str, month: str, today: datetime.date) -> dict:
    """Everything `costs` prints; SystemExit when the ledger cannot be read at all."""
    reader = CloudflareReader(account, token)
    variables, notices, database, note = worker_settings(reader)
    notes = [note] if note else []
    if database is None:
        status, body = reader.get(f"/d1/database?name={PROPOSAL_DATABASE}")
        listed = body.get("result") if isinstance(body, dict) else None
        found = [item for item in listed or [] if isinstance(item, dict) and item.get("name") == PROPOSAL_DATABASE]
        database = str(found[0].get("uuid")) if found and found[0].get("uuid") else None
        if database is None:
            sys.exit(f"Cannot find the D1 database {PROPOSAL_DATABASE} (HTTP {status or 'unreachable'}); "
                     "check CLOUDFLARE_ACCOUNT_ID and the API token (CONTRIBUTING.md, オーナーの環境).")
    ledger, ledger_notes = ledger_report(reader, database, month)
    if "ledger_usd" not in ledger:
        sys.exit("Cannot read the proposal ledger: " + "; ".join(ledger_notes))
    usage = cloudflare_usage(reader, database, month, today)
    if usage is None:
        notes.append("Cloudflare usage not readable: the GraphQL Analytics API refused or failed "
                     "(the API token may lack Account Analytics read)")
    configured = variables.get("MONTHLY_BUDGET_USD", "")
    budget = float(configured) if re.fullmatch(r"\d+(\.\d+)?", configured) else 0.0
    reservations = ledger.get("reservations")
    held = _number(reservations.get("usd")) if isinstance(reservations, dict) else 0.0
    return {"month": month, "ledger": ledger,
            "budget": {"monthly_usd": budget or None,
                       "share_percent": _share(_number(ledger.get("ledger_usd")) + held, budget)},
            "limits": variables, "owner_notices_configured": notices, "cloudflare": usage,
            "notes": [*notes, *ledger_notes], "caveats": list(COST_CAVEATS)}


def _usd(value: object) -> str:
    return f"{_number(value):.2f} USD"


def cost_text(report: dict) -> str:
    ledger, lines = report["ledger"], [f"Proposal relay costs for {report['month']} (UTC), read-only"]
    budget = report["budget"]
    lines.append(f"Ledger: {ledger.get('settled_requests', 0)} settled requests, {ledger.get('model_calls', 0)} model calls, "
                 f"{_usd(ledger.get('ledger_usd'))}" + (f" ({ledger['zero_settlements']} failed at 0 USD)"
                                                        if ledger.get("zero_settlements") else ""))
    if budget["monthly_usd"]:
        lines.append(f"  budget {_usd(budget['monthly_usd'])}: {budget['share_percent']}% used, holds included")
    for model in ledger.get("models", []):
        name = model["model"] or "usage unknown (worst case)"
        lines.append(f"  {name}: {model['requests']} requests, {model['calls']} calls, {_usd(model['usd'])}")
    if "reservations" in ledger:
        lines.append(f"  outstanding reservations: {ledger['reservations']['count']}, {_usd(ledger['reservations']['usd'])}")
    if "open_incidents" in ledger:
        lines.append(f"  unresolved budget incidents: {ledger['open_incidents']}")
    if "notices" in ledger:
        sent = [f"{item['threshold']}{'%' if item['threshold'].isdigit() else ''} "
                f"{'sent' if item['sent'] else 'not sent yet'}" for item in ledger["notices"]]
        lines.append("  owner notices this month: " + (", ".join(sent) or "none"))
    if "devices_with_spend" in ledger:
        lines.append(f"  devices with spend: {ledger['devices_with_spend']}, highest share of the month: "
                     f"{ledger['highest_device_share_percent'] or 0}%")
    if "users_with_spend" in ledger:
        lines.append(f"  users with spend: {ledger['users_with_spend']}, highest share of the month: "
                     f"{ledger['highest_user_share_percent'] or 0}%")
    if "labs_with_spend" in ledger:
        lines.append(f"  laboratories with spend: {ledger['labs_with_spend']}, highest share of the month: "
                     f"{ledger['highest_lab_share_percent'] or 0}%")
    if report["limits"]:
        lines.append("Limits (Worker variables): " + ", ".join(f"{name}={value or '(empty)'}"
                                                                for name, value in report["limits"].items()))
    if report["owner_notices_configured"] is not None:
        lines.append("Owner notices by mail: " + ("configured" if report["owner_notices_configured"] else "not configured"))
    usage = report["cloudflare"]
    if usage:
        lines.append(f"Cloudflare ({usage['from']} to {usage['to']}): relay Worker requests {usage['relay_worker_requests']:,}; "
                     f"relay D1 rows read {usage['relay_d1_rows']['read']:,}, written {usage['relay_d1_rows']['written']:,}")
        for label, key in (("Worker requests (account)", "busiest_day_requests"), ("D1 rows read (account)",
                           "busiest_day_d1_rows_read"), ("D1 rows written (account)", "busiest_day_d1_rows_written")):
            day = usage[key]
            if day:
                lines.append(f"  {label}, busiest day {day['date']}: {day['count']:,} = {day['share_percent']}% of the "
                             f"free plan's daily limit ({day['free_plan_daily_limit']:,})")
    lines += [f"Note: {note}" for note in report["notes"]]
    lines += [f"Note: {caveat}" for caveat in report["caveats"]]
    return "\n".join(lines)


def costs(args: argparse.Namespace) -> None:
    now = datetime.datetime.now(datetime.timezone.utc)
    month = args.month or now.strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        sys.exit("--month takes YYYY-MM")
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    if not re.fullmatch(r"[0-9a-f]{32}", account):
        sys.exit("Set CLOUDFLARE_ACCOUNT_ID to the Cloudflare account ID (CONTRIBUTING.md, オーナーの環境).")
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not token:
        sys.exit(f"Set CLOUDFLARE_API_TOKEN (in a cloud session, `{CREDENTIAL_PLACEHOLDER}` with the "
                 "api.cloudflare.com network secret).")
    report = cost_report(account, token, month, now.date())
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else cost_text(report))


def serve_env(base: dict[str, str], data_dir: Path) -> dict[str, str]:
    """The installation's settings on loopback; cloud GPU and proposal settings pass through unchanged."""
    return {**base, "CYTELLECT_DATA_DIR": str(data_dir), "CYTELLECT_APP_ORIGIN": APP_ORIGIN,
            "CYTELLECT_SECURE_COOKIES": "false", "NEXT_PUBLIC_API_ORIGIN": API_ORIGIN, "NEXT_TELEMETRY_DISABLED": "1",
            # As the Windows launcher: several fields at once within this machine's memory and cores (#317 A1).
            "CYTELLECT_WORKER_CONCURRENCY": base.get("CYTELLECT_WORKER_CONCURRENCY", "auto")}


def responding(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2):
            return True
    except (urllib.error.URLError, OSError):
        return False


def stop(processes: list[subprocess.Popen], grace: float = 20) -> None:
    """Stop each process group, not only its leader: `uv run` and pnpm start the servers as children."""
    def signal_group(process: subprocess.Popen, sig: int) -> None:
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass

    for process in processes:
        if os.name == "nt":
            if process.poll() is None:
                process.terminate()
        else:
            signal_group(process, signal.SIGTERM)
    deadline = time.monotonic() + grace
    for process in processes:
        try:
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for process in processes:
        if os.name == "nt":
            process.kill()
        else:
            signal_group(process, signal.SIGKILL)  # members that ignored SIGTERM or outlived their leader
        process.wait()


def serve(args: argparse.Namespace) -> None:
    fiji = ensure_fiji()
    ensure_figure_font()
    for url in (API_ORIGIN + "/v1/health", APP_ORIGIN):
        if responding(url):
            sys.exit(f"{url} is already in use; stop the other server first")
    data = outside_checkout(args.data_dir, "Data directory")
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    env = serve_env(cloud_env({**os.environ, "CYTELLECT_FIJI_EXECUTABLE": fiji}), data)
    if not args.skip_build:
        run(("pnpm", "build"), env)  # NEXT_PUBLIC_API_ORIGIN is fixed at build time
    uv = shutil.which("uv") or sys.exit("uv is not installed; see CONTRIBUTING.md")
    pnpm = shutil.which("pnpm") or sys.exit("pnpm is not installed; see CONTRIBUTING.md")
    logs = Path(tempfile.mkdtemp(prefix="cytellect-serve-logs-"))
    commands = {"api": [uv, "run", "cytellect", "serve"], "worker": [uv, "run", "cytellect-worker"],
                "web": [pnpm, "--filter", "@cytellect/web", "start"]}
    processes: list[subprocess.Popen] = []
    try:
        for name, argv in commands.items():
            log = (logs / f"{name}.log").open("wb")
            processes.append(subprocess.Popen(argv, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                              start_new_session=os.name != "nt"))
        deadline = time.monotonic() + 120
        while not (responding(API_ORIGIN + "/v1/health") and responding(APP_ORIGIN)):
            if time.monotonic() > deadline or any(process.poll() is not None for process in processes):
                sys.exit(f"Startup failed; see the logs in {logs}")
            time.sleep(1)
        invitation = subprocess.run([uv, "run", "cytellect", "invite", "--hours", "24"], cwd=ROOT, env=env,
                                    capture_output=True, text=True, check=True).stdout.strip()
        gpu = "on" if env.get("CYTELLECT_CELLPOSE_REMOTE_URL") else "off"
        proposals = "on" if os.environ.get("CYTELLECT_PROPOSAL_URL") else "off"
        print(f"\nOpen {APP_ORIGIN}/workspace and enter the invitation code: {invitation}")
        print(f"Fiji on, cloud GPU (Cellpose) {gpu}, analysis proposals {proposals}. Logs: {logs}")
        print("Use registered public images only. Press Ctrl-C to stop.", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(1)
        sys.exit(f"A server stopped; see the logs in {logs}")
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        stop(processes)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("setup", help="Install locked dependencies; optionally provision Fiji and Cellpose")
    p.add_argument("--fiji", type=Path, metavar="DIR", help="Fiji runtime directory outside the checkout")
    p.add_argument("--cellpose", type=Path, metavar="DIR",
                   help="Cellpose-SAM runtime and model directory outside the checkout (about 2.5 GB)")
    p.set_defaults(func=setup)
    p = sub.add_parser("check", help="Run the pull-request CI checks for the python and/or web areas")
    p.add_argument("areas", nargs="*", metavar="AREA", help="python, web (default: both)")
    p.add_argument("--related", action="store_true",
                   help="Short local loop: lint, types and only the tests that import or name the changed files")
    p.add_argument("--changed", action="store_true",
                   help="Choose the areas from the changed files, as pull-request CI does")
    p.add_argument("--base", default="origin/main", metavar="REF",
                   help="With --related or --changed, compare against this ref (default: origin/main)")
    p.add_argument("--fiji", action="store_true", help="Also run the real-Fiji tests")
    p.set_defaults(func=check)
    p = sub.add_parser("changed", help="List changed files and the pull-request CI areas they select")
    p.add_argument("--base", default="origin/main", metavar="REF", help="Compare against this ref (default: origin/main)")
    p.set_defaults(func=changed)
    p = sub.add_parser("contracts", help="Regenerate OpenAPI, default recipe and TypeScript contracts")
    p.set_defaults(func=contracts)
    p = sub.add_parser("audit", help="Dependency inventory, vulnerability audits, malicious-package scan and full-history secret scan")
    p.add_argument("--out", type=Path, metavar="DIR", help="Report directory outside the checkout (default: temp)")
    p.set_defaults(func=audit)
    p = sub.add_parser("doctor", help="Report whether tools, Fiji, the cloud GPU and proposals are ready")
    live = p.add_mutually_exclusive_group()
    live.add_argument("--live", action="store_true",
                   help="Also contact the configured cloud GPU and proposal service (no model call)")
    live.add_argument("--proposal-version", action="store_true",
                      help="Require both client prompt versions on the configured AI service; no GPU, model call or usage count")
    p.add_argument("--packaged-client", action="store_true",
                   help="With --proposal-version, require the Windows client's compiled default service URL and prompts")
    p.add_argument("--require-cloud", action="store_true",
                   help="Fail when the cloud GPU or proposals are not configured, misconfigured or unavailable")
    p.add_argument("--owner", action="store_true",
                   help="Also check the owner's GitHub, Cloudflare, Hugging Face, Vercel and CLIs (read-only calls)")
    p.set_defaults(func=doctor)
    p = sub.add_parser("costs", help="Print this month's proposal-relay spending and Cloudflare usage (owner, read-only)")
    p.add_argument("--month", metavar="YYYY-MM", help="UTC month (default: the current one)")
    p.add_argument("--json", action="store_true", help="Machine-readable output")
    p.set_defaults(func=costs)
    p = sub.add_parser("serve", help="Run the API, worker and production web build like an installation")
    p.add_argument("--data-dir", type=Path, default=Path.home() / "cytellect-data", metavar="DIR",
                   help="Private runtime directory outside the checkout (default: ~/cytellect-data)")
    p.add_argument("--skip-build", action="store_true", help="Reuse the last `serve` web build")
    p.set_defaults(func=serve)
    p = sub.add_parser("public-inputs", help="Fetch and verify registered public images for trying the screens",
                       epilog="\n".join(f"{name}: {use}" for name, use in PUBLIC_INPUTS.items()),
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("datasets", nargs="*", metavar="DATASET",
                   help=f"{', '.join(PUBLIC_INPUTS)} (default: bbbc007)")
    p.add_argument("--out", type=Path, default=Path.home() / "cytellect-public-inputs", metavar="DIR",
                   help="Directory outside the checkout (default: ~/cytellect-public-inputs)")
    p.set_defaults(func=public_inputs)
    return parser


def command_options() -> dict[str, set[str]]:
    """Each subcommand's option names, so documents that name a command can be checked (scripts/check_docs.py)."""
    parser = build_parser()
    subcommands = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    return {name: set(sub._option_string_actions) for name, sub in subcommands.choices.items()}


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
