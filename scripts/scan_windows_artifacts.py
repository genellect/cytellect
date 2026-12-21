"""Scan built Windows artifacts with Microsoft Defender and report, never block.

Run on a GitHub-hosted Windows runner after the installer, ZIP or MSIX is built. The scan updates
Defender's definitions, lifts the runner's Defender exclusions that cover the artifacts (the hosted
images exclude whole drives to save time; pass --lift-runner-exclusions only on a disposable runner),
proves that detection works with the EICAR test file, then scans each artifact without quarantining
it. A detection, an error, or a scanner that cannot be proven to detect anything is a warning: false
detections are possible, so whether a detection stops a release waits until the false-positive rate
is known (docs/drafts/supply-chain-scanning/plan.md §4). The receipt holds file names, sizes,
results and threat names only. Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import glob
import json
import ntpath
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

# The EICAR anti-malware test file, stored encoded so that this source file is not itself detected.
EICAR = base64.b64decode(
    "WDVPIVAlQEFQWzRcUFpYNTQoUF4pN0NDKTd9JEVJQ0FSLVNUQU5EQVJELUFOVElWSVJVUy1URVNULUZJTEUhJEgrSCo=")
CLEAN, THREATS = 0, 2
UPDATE_TIMEOUT, SCAN_TIMEOUT = 300, 1200
CANARY_NAME = "eicar-test-file.txt"
THREAT_LINE = re.compile(r"^\s*Threat\s*:\s*(.+?)\s*$", re.MULTILINE)

Runner = Callable[[list[str], int], tuple[int, str]]


# Set by main from --budget-minutes: every command stops in time for the receipt to be written
# before the workflow step's own timeout, so a slow scan is reported, not cut off.
DEADLINE: float | None = None


def run(argv: list[str], timeout: int) -> tuple[int, str]:
    if DEADLINE is not None:
        timeout = min(timeout, int(DEADLINE - time.monotonic()))
        if timeout <= 0:
            return -1, "time budget exhausted"
    action = " ".join(arg for arg in argv[1:3] if arg.startswith("-")) or argv[-1][:60]
    started = time.monotonic()
    print(f"{ntpath.basename(argv[0])} {action}: started (limit {timeout} s)", flush=True)
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, errors="replace")
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"  stopped after {time.monotonic() - started:.0f} s: {type(error).__name__}", flush=True)
        return -1, f"{type(error).__name__}: {error}"
    print(f"  exit {result.returncode} after {time.monotonic() - started:.0f} s", flush=True)
    return result.returncode, result.stdout + result.stderr


def find_mpcmdrun(environ: dict[str, str] | None = None) -> str | None:
    environ = dict(os.environ) if environ is None else environ
    platforms = glob.glob(ntpath.join(environ.get("ProgramData", r"C:\ProgramData"),
                                      "Microsoft", "Windows Defender", "Platform", "*", "MpCmdRun.exe"))

    def version(path: str) -> tuple[int, ...]:
        parts = re.findall(r"\d+", ntpath.basename(ntpath.dirname(path)))
        return tuple(int(part) for part in parts)

    candidates = sorted(platforms, key=version, reverse=True)
    candidates.append(ntpath.join(environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe"))
    return next((path for path in candidates if os.path.isfile(path)), None)


def powershell(command: str, runner: Runner) -> tuple[int, str]:
    return runner(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command], 120)


def covering_exclusions(targets: list[str], runner: Runner) -> tuple[list[str], list[str]]:
    """The Defender exclusions (paths, extensions) that would keep any target from being scanned."""
    _, paths = powershell("(Get-MpPreference).ExclusionPath", runner)
    _, extensions = powershell("(Get-MpPreference).ExclusionExtension", runner)
    lifted_paths, lifted_extensions = [], []
    for line in paths.splitlines():
        exclusion = line.strip()
        if not exclusion or exclusion.startswith("N/A"):
            continue
        root = ntpath.normcase(ntpath.normpath(exclusion)).rstrip("\\") + "\\"
        if any((ntpath.normcase(ntpath.normpath(target)) + "\\").startswith(root) for target in targets):
            lifted_paths.append(exclusion)
    target_extensions = {ntpath.splitext(target)[1].lower().lstrip(".") for target in targets} | {ntpath.splitext(CANARY_NAME)[1].lstrip(".")}
    for line in extensions.splitlines():
        extension = line.strip()
        if extension and not extension.startswith("N/A") and extension.lower().lstrip(".") in target_extensions:
            lifted_extensions.append(extension)
    return lifted_paths, lifted_extensions


def lift(paths: list[str], extensions: list[str], runner: Runner) -> bool:
    def quoted(values: list[str]) -> str:
        return ",".join("'" + value.replace("'", "''") + "'" for value in values)

    ok = True
    if paths:
        ok &= powershell(f"Remove-MpPreference -ExclusionPath {quoted(paths)}", runner)[0] == 0
    if extensions:
        ok &= powershell(f"Remove-MpPreference -ExclusionExtension {quoted(extensions)}", runner)[0] == 0
    return ok


def scan_file(mpcmdrun: str, path: str, runner: Runner) -> tuple[str, list[str]]:
    code, output = runner([mpcmdrun, "-Scan", "-ScanType", "3", "-File", path, "-DisableRemediation"], SCAN_TIMEOUT)
    if code == CLEAN:
        return "clean", []
    if code == THREATS:
        return "threats", sorted(set(THREAT_LINE.findall(output)))
    return f"error (exit {code})", []


def canary(mpcmdrun: str, directory: str, runner: Runner) -> bool:
    """True when Defender detects the EICAR test file written next to the artifacts."""
    workdir = tempfile.mkdtemp(prefix="defender-canary-", dir=directory)
    path = os.path.join(workdir, CANARY_NAME)
    try:
        try:
            Path(path).write_bytes(EICAR)
        except OSError:
            return True  # Real-time protection blocked the write: detection works.
        if not os.path.exists(path):
            return True  # Removed on write by real-time protection.
        result, _ = scan_file(mpcmdrun, path, runner)
        return result == "threats"
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
        try:
            os.rmdir(workdir)
        except OSError:
            pass


def scan(targets: list[str], *, lift_exclusions: bool, runner: Runner = run,
         mpcmdrun: str | None = None, platform: str = sys.platform) -> dict:
    receipt: dict = {"scanner": "Microsoft Defender (MpCmdRun)", "status": "unavailable", "files": [],
                     "signature_update": None, "exclusions_lifted": [], "detection_proven": False}
    files = [{"name": ntpath.basename(target) or Path(target).name, "path": target} for target in targets]
    missing = [item["name"] for item in files if not os.path.isfile(item["path"])]
    if missing:
        receipt["status"] = "error"
        receipt["missing"] = missing
        return receipt
    if not platform.startswith("win"):
        receipt["reason"] = "not Windows"
        return receipt
    mpcmdrun = mpcmdrun or find_mpcmdrun()
    if mpcmdrun is None:
        receipt["reason"] = "MpCmdRun.exe not found"
        return receipt
    code, _ = runner([mpcmdrun, "-SignatureUpdate"], UPDATE_TIMEOUT)
    receipt["signature_update"] = "updated" if code == 0 else f"failed (exit {code}); existing definitions used"
    _, signature = powershell("(Get-MpComputerStatus).AntivirusSignatureVersion", runner)
    receipt["signature_version"] = signature.strip().splitlines()[-1] if signature.strip() else None
    # The canary stays out of the artifact directories, which may be uploaded or published whole.
    canary_dir = os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()
    if lift_exclusions:
        paths, extensions = covering_exclusions([*targets, os.path.join(canary_dir, CANARY_NAME)], runner)
        if (paths or extensions) and lift(paths, extensions, runner):
            receipt["exclusions_lifted"] = paths + [f"*.{e.lstrip('.')}" for e in extensions]
    receipt["detection_proven"] = canary(mpcmdrun, canary_dir, runner)
    for item in files:
        result, threats = scan_file(mpcmdrun, item["path"], runner)
        receipt["files"].append({"name": item["name"], "bytes": os.path.getsize(item["path"]),
                                 "result": result, "threats": threats})
    results = [entry["result"] for entry in receipt["files"]]
    if "threats" in results:
        receipt["status"] = "threats"
    elif any(result.startswith("error") for result in results):
        receipt["status"] = "error"
    elif not receipt["detection_proven"]:
        receipt["status"] = "unverified"
    else:
        receipt["status"] = "clean"
    return receipt


def report(receipt: dict) -> list[str]:
    """GitHub annotations: every outcome other than a proven clean scan is a warning, never a failure."""
    status = receipt["status"]
    if status == "clean":
        return []
    if status == "threats":
        found = "; ".join(f"{entry['name']}: {', '.join(entry['threats']) or 'unnamed'}"
                          for entry in receipt["files"] if entry["result"] == "threats")
        return [f"Defender reported a detection (report-only; confirm before acting, SECURITY.md §6): {found}"]
    if status == "unverified":
        return ["Defender did not detect the EICAR test file, so a clean result proves nothing on this runner"]
    if status == "error":
        detail = receipt.get("missing") or [f"{e['name']}: {e['result']}" for e in receipt["files"] if e["result"] != "clean"]
        return [f"Defender scan incomplete: {detail}"]
    return [f"Defender scan unavailable: {receipt.get('reason', 'unknown')}"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+", help="built artifacts to scan")
    parser.add_argument("--output", type=Path, help="aggregate receipt (JSON)")
    parser.add_argument("--lift-runner-exclusions", action="store_true",
                        help="remove Defender exclusions that cover the artifacts (disposable runners only)")
    parser.add_argument("--budget-minutes", type=float, default=None,
                        help="finish within this time, leaving room to write the receipt (set below the step timeout)")
    args = parser.parse_args()
    global DEADLINE
    if args.budget_minutes:
        DEADLINE = time.monotonic() + args.budget_minutes * 60
    try:
        receipt = scan(args.files, lift_exclusions=args.lift_runner_exclusions)
    except Exception as error:  # Report-only: a bug here must not stop a build.
        receipt = {"scanner": "Microsoft Defender (MpCmdRun)", "status": "error", "files": [],
                   "reason": f"{type(error).__name__}: {error}"}
    public = {**receipt, "files": [{k: v for k, v in entry.items() if k != "path"} for entry in receipt["files"]]}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(public, indent=2) + "\n", encoding="utf-8")
    annotations = report(receipt)
    for message in annotations:
        print(f"::warning title=Defender scan::{message}" if os.environ.get("GITHUB_ACTIONS") == "true" else message)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        rows = "".join(f"| {e['name']} | {e['bytes']:,} | {e['result']} | {', '.join(e['threats']) or '-'} |\n"
                       for e in public["files"])
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"### Defender scan: {public['status']}\n\nDetection proven with EICAR: "
                         f"{public.get('detection_proven')}. Definitions: {public.get('signature_version')}.\n\n"
                         f"| File | Bytes | Result | Threats |\n|---|---|---|---|\n{rows}\n")
    print(f"Defender scan: {public['status']} ({len(public['files'])} file(s))")


if __name__ == "__main__":
    main()
