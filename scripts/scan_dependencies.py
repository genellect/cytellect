"""Fail when a locked dependency is a reported malicious package (OSV ``MAL-`` records).

The pinned OSV-Scanner is taken from its official container image layer, verified by
the layer digest and the executable's SHA-256 before it runs. Vulnerability data comes
from the OSV offline databases, so no package name or version leaves the machine. The
databases are downloaded on every run; when the download fails, OSV-Scanner exits with an
error instead of using an older cached copy (tested), so a stale database never passes.
A repository-local ``osv-scanner.toml`` is never read: an empty configuration is forced,
so a change under review cannot ignore a malicious record. Known vulnerabilities
(non-malicious records) are counted only; ``pnpm audit`` and ``pip-audit`` judge them.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from tool_download import FAILURES, patiently, whole

LOCK = Path(__file__).with_name("security-tools.lock.json")
LOCKFILES = (("uv.lock", "uv.lock"), ("pnpm-lock.yaml", "pnpm-lock.yaml"),
             ("infra/modal-requirements.txt", "requirements.txt:infra/modal-requirements.txt"))
MAX_LAYER = 64 * 1024 * 1024
MAX_EXECUTABLE = 128 * 1024 * 1024
DOWNLOAD_HOSTS = {"ghcr.io", "pkg-containers.githubusercontent.com"}
VULNERABILITIES_EXIT = 1
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")
NAME_PATTERN = re.compile(r"[A-Za-z0-9@/._+-]{1,214}")
VERSION_PATTERN = re.compile(r"[A-Za-z0-9._+!~-]{1,128}")


class ScanError(Exception):
    """Only fixed, non-sensitive error codes may be reported."""


def safe_environment(db_dir: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("OSV_", "OSV-"))}
    env["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"] = str(db_dir)
    return env


def platform_key() -> str:
    if platform.system().lower() != "linux" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ScanError("unsupported_platform")
    return "linux-x86_64"


class _RegistryRedirect(urllib.request.HTTPRedirectHandler):
    """Follow only HTTPS redirects to the registry's storage, and never carry the token across hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        target = urllib.parse.urlsplit(newurl)
        if target.scheme != "https" or target.hostname not in DOWNLOAD_HOSTS:
            raise ScanError("tool_download_redirect_rejected")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(req.full_url).hostname != target.hostname:
            new.remove_header("Authorization")
        return new


def _open(request: urllib.request.Request, limit: int) -> bytes:
    def fetch() -> bytes:
        with urllib.request.build_opener(_RegistryRedirect).open(request, timeout=120) as response:
            return whole(response, limit)

    body = patiently(fetch)
    if len(body) > limit:
        raise ScanError("tool_download_too_large")
    return body


def download_layer(entry: dict[str, str]) -> bytes:
    """Anonymous pull of one content-addressed blob from the public registry."""
    query = urllib.parse.urlencode({"scope": f"repository:{entry['repository']}:pull", "service": entry["registry"]})
    token_body = _open(urllib.request.Request(f"https://{entry['registry']}/token?{query}"), 64 * 1024)
    token = json.loads(token_body)["token"]
    if not isinstance(token, str) or not token:
        raise ScanError("tool_download_failed")
    blob = urllib.request.Request(f"https://{entry['registry']}/v2/{entry['repository']}/blobs/{entry['layer_digest']}",
                                  headers={"Authorization": f"Bearer {token}"})
    return _open(blob, MAX_LAYER)


def executable_bytes(layer: bytes, entry: dict[str, str]) -> bytes:
    """Read only the named regular file from the verified layer, without extracting paths."""
    if "sha256:" + hashlib.sha256(layer).hexdigest() != entry["layer_digest"]:
        raise ScanError("layer_digest_mismatch")
    try:
        with tarfile.open(fileobj=io.BytesIO(layer), mode="r:gz") as container:
            members = container.getmembers()
            matches = [item for item in members if item.name.lstrip("./") == entry["executable"]]
            if len(matches) != 1 or not matches[0].isfile() or matches[0].size > MAX_EXECUTABLE:
                raise ScanError("invalid_executable_entry")
            stream = container.extractfile(matches[0])
            if stream is None:
                raise ScanError("invalid_executable_entry")
            binary = stream.read()
    except (OSError, ValueError, tarfile.TarError, RuntimeError):
        raise ScanError("invalid_tool_layer") from None
    if hashlib.sha256(binary).hexdigest() != entry["executable_sha256"]:
        raise ScanError("executable_checksum_mismatch")
    return binary


def get_tool(cache_dir: Path) -> tuple[Path, dict[str, Any]]:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))["osv_scanner"]
    entry = lock["platforms"][platform_key()]
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    layer_path = cache_dir / f"osv-scanner-{lock['version']}-{platform_key()}.tar.gz"
    if not layer_path.exists():
        try:
            layer = download_layer(entry)
            # Validate before writing a reusable cache or executing anything.
            executable_bytes(layer, entry)
            layer_path.write_bytes(layer)
        except (*FAILURES, ValueError, KeyError, TypeError):
            raise ScanError("tool_download_failed") from None
    if layer_path.stat().st_size > MAX_LAYER:
        raise ScanError("tool_download_too_large")
    binary = executable_bytes(layer_path.read_bytes(), entry)
    executable = cache_dir / f"osv-scanner-{lock['version']}"
    if not executable.exists() or hashlib.sha256(executable.read_bytes()).hexdigest() != entry["executable_sha256"]:
        executable.write_bytes(binary)
    executable.chmod(0o700)
    try:
        version = subprocess.run([str(executable), "--version"], cwd=cache_dir, capture_output=True,
                                 timeout=30, check=False, env=safe_environment(cache_dir / "osv-db"))
    except (OSError, subprocess.SubprocessError):
        raise ScanError("process_execution_failed") from None
    first = version.stdout.decode("ascii", errors="replace").splitlines()[:1]
    if version.returncode or first != [f"osv-scanner version: {lock['version']}"]:
        raise ScanError("tool_version_mismatch")
    return executable, {"name": "osv-scanner", "version": lock["version"], "layer_digest": entry["layer_digest"],
                        "executable_sha256": entry["executable_sha256"]}


def _is_malicious(record: dict[str, Any]) -> bool:
    identifiers = [record.get("id", "")] + list(record.get("aliases") or [])
    return any(isinstance(value, str) and value.startswith("MAL-") for value in identifiers)


def summarize(report: dict[str, Any], repo: Path) -> dict[str, Any]:
    """Keep counts, record IDs and public package coordinates only."""
    try:
        packages: dict[str, int] = {}
        malicious: list[dict[str, str]] = []
        vulnerability_records = 0
        vulnerable_packages = 0
        withdrawn_malicious = 0
        for result in report.get("results") or []:
            source = Path(result["source"]["path"])
            relative = (source if source.is_absolute() else repo / source).resolve().relative_to(repo).as_posix()
            if relative not in {path for path, _ in LOCKFILES}:
                raise ValueError
            entries = result.get("packages") or []
            packages[relative] = packages.get(relative, 0) + len(entries)
            for item in entries:
                package = item["package"]
                records = item.get("vulnerabilities") or []
                counted = False
                for record in records:
                    if _is_malicious(record):
                        if record.get("withdrawn"):
                            withdrawn_malicious += 1
                            continue
                        values = {"id": record["id"], "ecosystem": package["ecosystem"],
                                  "name": package["name"], "version": package["version"], "lockfile": relative}
                        if not (ID_PATTERN.fullmatch(values["id"]) and NAME_PATTERN.fullmatch(values["name"])
                                and VERSION_PATTERN.fullmatch(values["version"])
                                and ID_PATTERN.fullmatch(values["ecosystem"])):
                            raise ValueError
                        malicious.append(values)
                    elif not record.get("withdrawn"):
                        vulnerability_records += 1
                        counted = True
                vulnerable_packages += counted
    except (ValueError, TypeError, KeyError, AttributeError, OSError):
        raise ScanError("invalid_scanner_report") from None
    for path, _ in LOCKFILES:
        if not packages.get(path):
            raise ScanError("lockfile_not_scanned")
    unique = sorted({tuple(sorted(item.items())) for item in malicious})
    return {"packages": dict(sorted(packages.items())), "malicious": [dict(item) for item in unique],
            "malicious_count": len(unique), "withdrawn_malicious_records_ignored": withdrawn_malicious,
            "vulnerability_records": vulnerability_records, "vulnerable_packages": vulnerable_packages}


def scan(repo: Path, cache_dir: Path) -> dict[str, Any]:
    repo = repo.resolve()
    cache_dir = cache_dir.resolve()
    if cache_dir.is_relative_to(repo):
        raise ScanError("cache_must_be_outside_repository")
    for path, _ in LOCKFILES:
        candidate = repo / path
        if candidate.is_symlink() or not candidate.is_file():
            raise ScanError("lockfile_missing")
    executable, identity = get_tool(cache_dir)
    db_dir = cache_dir / "osv-db"
    db_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="cytellect-dependency-scan-", dir=cache_dir) as directory:
        config = Path(directory) / "osv-scanner.toml"
        config.write_text("", encoding="utf-8")
        command = [str(executable), "scan", "source", "--config", str(config), "--format", "json",
                   "--all-packages", "--offline-vulnerabilities", "--download-offline-databases",
                   "--verbosity", "error"]
        for _, argument in LOCKFILES:
            command += ["--lockfile", argument]
        try:
            result = subprocess.run(command, cwd=repo, capture_output=True, timeout=900, check=False,
                                    env=safe_environment(db_dir))
        except (OSError, subprocess.SubprocessError):
            raise ScanError("process_execution_failed") from None
    if result.returncode not in {0, VULNERABILITIES_EXIT}:
        raise ScanError("scanner_execution_failed")
    try:
        report = json.loads(result.stdout)
        if not isinstance(report, dict):
            raise ValueError
    except ValueError:
        raise ScanError("invalid_scanner_report") from None
    summary = summarize(report, repo)
    return {"schema_version": 1, "tool": identity, "database": "osv-offline",
            "status": "findings" if summary["malicious_count"] else "clean", **summary}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.resolve().is_relative_to(args.repo.resolve()):
            raise ScanError("receipt_must_be_outside_repository")
        receipt = scan(args.repo, args.cache_dir)
    except ScanError as error:
        receipt = {"schema_version": 1, "status": "error", "error_code": str(error)}
    except Exception:
        # No exception string, traceback, filenames or subprocess output may leak.
        receipt = {"schema_version": 1, "status": "error", "error_code": "scan_failed"}
    serialized = json.dumps(receipt, sort_keys=True, indent=2) + "\n"
    try:
        if args.output.resolve().is_relative_to(args.repo.resolve()):
            raise OSError
        args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        args.output.write_text(serialized, encoding="utf-8")
    except OSError:
        print(json.dumps({"schema_version": 1, "status": "error", "error_code": "receipt_write_failed"}))
        return 2
    print(serialized, end="")
    return {"clean": 0, "findings": 1, "error": 2}[receipt["status"]]


if __name__ == "__main__":
    sys.exit(main())
