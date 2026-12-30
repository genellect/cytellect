"""Malicious-package scan. Fixtures name public OSV malicious-package records; nothing is installed.

Lockfiles are written to temporary directories at test time, never committed under their real
file names, so repository dependency alerts never read them.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))  # what the scanner imports
SPEC = importlib.util.spec_from_file_location("scan_dependencies",
                                              Path(__file__).parents[1] / "scripts/scan_dependencies.py")
assert SPEC and SPEC.loader
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)

# Public, non-withdrawn OSV records (OpenSSF malicious-packages), one per scanned lockfile.
MALICIOUS_UV_LOCK = """version = 1
revision = 3
requires-python = ">=3.12"

[[package]]
name = "barcodegeneratorqr"
version = "1.0.3"
source = { registry = "https://pypi.org/simple" }
"""
MALICIOUS_PNPM_LOCK = """lockfileVersion: '9.0'

importers:

  .:
    dependencies:
      base64-javascript:
        specifier: 3.7.2
        version: 3.7.2

packages:

  base64-javascript@3.7.2:
    resolution: {integrity: sha512-AAAA}

snapshots:

  base64-javascript@3.7.2: {}
"""
MALICIOUS_REQUIREMENTS = "beautifulsoup-numpy==10.13.10\n"


def write_lockfiles(repo: Path) -> None:
    (repo / "infra").mkdir(parents=True)
    (repo / "uv.lock").write_text(MALICIOUS_UV_LOCK, encoding="utf-8")
    (repo / "pnpm-lock.yaml").write_text(MALICIOUS_PNPM_LOCK, encoding="utf-8")
    (repo / "infra/modal-requirements.txt").write_text(MALICIOUS_REQUIREMENTS, encoding="utf-8")


def package(name: str, version: str, ecosystem: str, *records: dict) -> dict:
    return {"package": {"name": name, "version": version, "ecosystem": ecosystem},
            "vulnerabilities": list(records)}


def report(repo: Path, extra: dict[str, list[dict]] | None = None) -> dict:
    results = []
    for path, _ in scanner.LOCKFILES:
        packages = [package("ordinary", "1.0.0", "PyPI")] + (extra or {}).get(path, [])
        results.append({"source": {"path": str(repo / path), "type": "lockfile"}, "packages": packages})
    return {"results": results}


def test_malicious_records_are_found_by_id_or_alias_and_withdrawn_ones_ignored(tmp_path):
    summary = scanner.summarize(report(tmp_path, {
        "uv.lock": [package("evil", "1.0.3", "PyPI", {"id": "MAL-2023-1354"}),
                    package("cve", "2.0.0", "PyPI", {"id": "GHSA-aaaa-bbbb-cccc"}, {"id": "PYSEC-2026-1"})],
        "pnpm-lock.yaml": [package("aliased", "3.7.2", "npm", {"id": "GHSA-v5mw-44gf-qhxm",
                                                                 "aliases": ["MAL-2022-1468"]}),
                           package("retracted", "1.0.0", "npm", {"id": "MAL-2026-9", "withdrawn": "2026-05-26"})],
    }), tmp_path.resolve())
    assert summary["malicious_count"] == 2
    assert {item["name"] for item in summary["malicious"]} == {"evil", "aliased"}
    assert summary["withdrawn_malicious_records_ignored"] == 1
    assert summary["vulnerability_records"] == 2
    assert summary["vulnerable_packages"] == 1
    assert summary["packages"] == {"infra/modal-requirements.txt": 1, "pnpm-lock.yaml": 3, "uv.lock": 3}


def test_a_lockfile_the_scanner_did_not_read_fails_closed(tmp_path):
    incomplete = report(tmp_path)
    incomplete["results"] = incomplete["results"][:2]
    with pytest.raises(scanner.ScanError, match="lockfile_not_scanned"):
        scanner.summarize(incomplete, tmp_path.resolve())


@pytest.mark.parametrize("change", [
    lambda r: r["results"][0]["source"].update(path="/etc/passwd"),
    lambda r: r["results"][0]["packages"].append({"package": {"name": "x"}, "vulnerabilities": [{"id": "MAL-1"}]}),
    lambda r: r["results"][0]["packages"].append(package("bad name;", "1", "PyPI", {"id": "MAL-2026-1"})),
])
def test_unexpected_reports_fail_closed(tmp_path, change):
    broken = report(tmp_path)
    change(broken)
    with pytest.raises(scanner.ScanError, match="invalid_scanner_report"):
        scanner.summarize(broken, tmp_path.resolve())


def layer(entries: dict[str, bytes], links: tuple[str, ...] = ()) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as container:
        for name, content in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            container.addfile(info, io.BytesIO(content))
        for name in links:
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = "/bin/sh"
            container.addfile(info)
    return buffer.getvalue()


def entry_for(blob: bytes, executable: bytes) -> dict[str, str]:
    return {"layer_digest": "sha256:" + hashlib.sha256(blob).hexdigest(), "executable": "osv-scanner",
            "executable_sha256": hashlib.sha256(executable).hexdigest()}


def test_the_executable_is_taken_only_from_the_verified_layer():
    blob = layer({"osv-scanner": b"binary", "other": b"ignored"})
    assert scanner.executable_bytes(blob, entry_for(blob, b"binary")) == b"binary"
    with pytest.raises(scanner.ScanError, match="layer_digest_mismatch"):
        scanner.executable_bytes(blob + b"x", entry_for(blob, b"binary"))
    with pytest.raises(scanner.ScanError, match="executable_checksum_mismatch"):
        scanner.executable_bytes(blob, entry_for(blob, b"another"))


# Fixed ids: pytest would otherwise name each case after the archive bytes, which hold the gzip
# timestamp, and sharded runs would then collect different test identities.
@pytest.mark.parametrize("blob", [layer({}, links=("osv-scanner",)), layer({"osv-scanner": b"a", "./osv-scanner": b"b"})],
                         ids=["link", "two-entries"])
def test_links_and_ambiguous_entries_are_rejected(blob):
    with pytest.raises(scanner.ScanError, match="invalid_executable_entry"):
        scanner.executable_bytes(blob, entry_for(blob, b"a"))


def test_redirects_stay_on_https_registry_hosts_and_drop_the_token():
    handler = scanner._RegistryRedirect()
    request = urllib.request.Request("https://ghcr.io/v2/google/osv-scanner/blobs/sha256:00",
                                     headers={"Authorization": "Bearer synthetic"})
    moved = handler.redirect_request(request, None, 307, "", {},
                                     "https://pkg-containers.githubusercontent.com/ghcr1/blobs/sha256:00")
    assert moved is not None and not moved.has_header("Authorization")
    for target in ("http://pkg-containers.githubusercontent.com/x", "https://example.invalid/x"):
        with pytest.raises(scanner.ScanError, match="tool_download_redirect_rejected"):
            handler.redirect_request(request, None, 307, "", {}, target)


def test_repository_configuration_and_inherited_osv_settings_are_never_used(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    write_lockfiles(repo)
    (repo / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "MAL-2023-1354"\n', encoding="utf-8")
    cache = tmp_path / "cache"
    monkeypatch.setenv("OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY", str(repo))
    monkeypatch.setattr(scanner, "get_tool", lambda cache_dir: (Path("/bin/true"), {"name": "osv-scanner"}))
    seen = {}

    def fake_run(command, **kwargs):
        config = Path(command[command.index("--config") + 1])
        seen.update(config_text=config.read_text(encoding="utf-8"), config=config, env=kwargs["env"],
                    command=command)
        return subprocess.CompletedProcess(command, 0, json.dumps(report(repo)).encode(), b"")

    monkeypatch.setattr(scanner.subprocess, "run", fake_run)
    receipt = scanner.scan(repo, cache)
    assert receipt["status"] == "clean"
    assert seen["config_text"] == "" and not seen["config"].resolve().is_relative_to(repo.resolve())
    assert seen["env"]["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"] == str((cache / "osv-db").resolve())
    assert "--offline-vulnerabilities" in seen["command"] and "--all-packages" in seen["command"]


@pytest.mark.parametrize("code", [2, 127, 128])
def test_scanner_failures_are_closed(tmp_path, monkeypatch, code):
    repo = tmp_path / "repo"
    write_lockfiles(repo)
    monkeypatch.setattr(scanner, "get_tool", lambda cache_dir: (Path("/bin/true"), {"name": "osv-scanner"}))
    monkeypatch.setattr(scanner.subprocess, "run",
                        lambda command, **kwargs: subprocess.CompletedProcess(command, code, b"{}", b""))
    with pytest.raises(scanner.ScanError, match="scanner_execution_failed"):
        scanner.scan(repo, tmp_path / "cache")


def test_cache_and_receipt_stay_outside_the_repository(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    write_lockfiles(repo)
    with pytest.raises(scanner.ScanError, match="cache_must_be_outside_repository"):
        scanner.scan(repo, repo / "cache")
    monkeypatch.setattr("sys.argv", ["scan", "--repo", str(repo), "--cache-dir", str(tmp_path / "c"),
                                     "--output", str(repo / "receipt.json")])
    assert scanner.main() == 2
    assert not (repo / "receipt.json").exists()
    assert "receipt_write_failed" in capsys.readouterr().out


def test_the_pinned_tool_is_a_content_addressed_official_image_layer():
    lock = json.loads(scanner.LOCK.read_text(encoding="utf-8"))["osv_scanner"]
    entry = lock["platforms"]["linux-x86_64"]
    assert entry["registry"] == "ghcr.io" and entry["repository"] == "google/osv-scanner"
    assert lock["image"] == f"ghcr.io/google/osv-scanner:v{lock['version']}"
    for digest in (entry["layer_digest"], entry["manifest_digest"], lock["image_index_digest"]):
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    assert re.fullmatch(r"[0-9a-f]{64}", entry["executable_sha256"])
    assert re.fullmatch(r"[0-9a-f]{40}", lock["source_commit"])


def test_real_osv_scanner_never_falls_back_to_a_stale_database(tmp_path, monkeypatch):
    cache_value = os.environ.get("CYTELLECT_OSV_TEST_CACHE")
    if not cache_value:
        pytest.skip("set CYTELLECT_OSV_TEST_CACHE to test the pinned external tool")
    repo = tmp_path / "repo"
    write_lockfiles(repo)
    cache = Path(cache_value)
    scanner.get_tool(cache)  # Fetch and verify the tool while the network is reachable.
    scanner.scan(repo, cache)  # Leaves a cached database behind.
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    with pytest.raises(scanner.ScanError, match="scanner_execution_failed"):
        scanner.scan(repo, cache)


def test_real_osv_scanner_finds_public_malicious_records_despite_repository_ignores(tmp_path):
    cache_value = os.environ.get("CYTELLECT_OSV_TEST_CACHE")
    if not cache_value:
        pytest.skip("set CYTELLECT_OSV_TEST_CACHE to test the pinned external tool")
    repo = tmp_path / "repo"
    write_lockfiles(repo)
    (repo / "osv-scanner.toml").write_text(
        '[[IgnoredVulns]]\nid = "MAL-2023-1354"\nreason = "a change under review must not hide this"\n',
        encoding="utf-8")
    receipt = scanner.scan(repo, Path(cache_value))
    assert receipt["status"] == "findings"
    assert {(item["lockfile"], item["id"]) for item in receipt["malicious"]} == {
        ("uv.lock", "MAL-2023-1354"), ("pnpm-lock.yaml", "MAL-2022-1468"),
        ("infra/modal-requirements.txt", "MAL-2023-1356")}
