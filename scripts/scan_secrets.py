"""Pinned, fail-closed secret scanning without publishing raw scanner findings.

Scan all reachable Git commits and a snapshot of tracked working files. Never
walk the working directory or open local .env.local files. A historical commit
of such a file is still inspected by the history scan. Raw scanner JSON remains
in process memory; only aggregate rule counts can leave this wrapper.

`--directory` scans one folder of what is to be published instead, such as the
screens of the Web service: every file, whatever its name is and whether Git
tracks it or not, with the text that stands in programs and other binary files.
Archives (tar, zip, gzip, bzip2, xz) are opened, and those inside them.

`--image` scans the container images in an archive of `docker save` in the same
way: all that their builds added to the base image, in every layer, with their
settings and the steps of the build. What is public already is counted and not
scanned: the files of the base image and of other projects' packages.
"""

from __future__ import annotations

import argparse
import base64
import bz2
import gzip
import hashlib
import io
import json
import lzma
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path, PurePosixPath
from typing import IO, Any

from tool_download import FAILURES, patiently, whole

LOCK = Path(__file__).with_name("security-tools.lock.json")
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_EXECUTABLE = 64 * 1024 * 1024
FINDINGS_EXIT = 7


class ScanError(Exception):
    """Only fixed, non-sensitive error codes may be reported."""


def safe_environment(trusted_repo: Path | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("GITLEAKS_", "GIT_"))}
    env.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0"})
    if trusted_repo is not None:
        # Applies to Gitleaks' child Git too. Never allow '*', surrounding
        # directories, or arbitrary settings inherited from the invoking shell.
        env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory",
                    "GIT_CONFIG_VALUE_0": str(trusted_repo.resolve())})
    return env


def run_capture(command: list[str], *, cwd: Path, timeout: int = 600,
                trusted_repo: Path | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, cwd=cwd, env=safe_environment(trusted_repo), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        raise ScanError("process_execution_failed") from None


def git(repo: Path, *args: str) -> bytes:
    result = run_capture(["git", "-C", str(repo), *args], cwd=repo, trusted_repo=repo)
    if result.returncode:
        raise ScanError("git_inspection_failed")
    return result.stdout


def platform_key() -> str:
    if platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ScanError("unsupported_platform")
    system = platform.system().lower()
    if system not in {"linux", "windows"}:
        raise ScanError("unsupported_platform")
    return f"{system}-x86_64"


def executable_bytes(archive: bytes, entry: dict[str, str]) -> bytes:
    """Read only the named regular file, without extracting archive paths."""
    if hashlib.sha256(archive).hexdigest() != entry["sha256"]:
        raise ScanError("archive_checksum_mismatch")
    try:
        if entry["format"] == "zip":
            with zipfile.ZipFile(io.BytesIO(archive)) as container:
                matches = [item for item in container.infolist() if item.filename == entry["executable"]]
                if len(matches) != 1:
                    raise ScanError("invalid_executable_entry")
                item = matches[0]
                mode = item.external_attr >> 16
                if item.is_dir() or stat.S_ISLNK(mode) or item.file_size > MAX_EXECUTABLE:
                    raise ScanError("invalid_executable_entry")
                return container.read(item)
        if entry["format"] == "tar.gz":
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as container:
                tar_matches = [item for item in container.getmembers() if item.name == entry["executable"]]
                if len(tar_matches) != 1 or not tar_matches[0].isfile() or tar_matches[0].size > MAX_EXECUTABLE:
                    raise ScanError("invalid_executable_entry")
                stream = container.extractfile(tar_matches[0])
                if stream is None:
                    raise ScanError("invalid_executable_entry")
                return stream.read()
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile, RuntimeError):
        raise ScanError("invalid_tool_archive") from None
    raise ScanError("unsupported_archive")


def get_tool(cache_dir: Path) -> tuple[Path, dict[str, Any]]:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))["gitleaks"]
    entry = lock["platforms"][platform_key()]
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    archive_path = cache_dir / f"gitleaks-{lock['version']}-{platform_key()}.{entry['format']}"
    if not archive_path.exists():
        def fetch() -> bytes:
            with urllib.request.urlopen(entry["url"], timeout=60) as response:
                return whole(response, MAX_ARCHIVE)

        try:
            archive = patiently(fetch)
            if len(archive) > MAX_ARCHIVE:
                raise ScanError("tool_archive_too_large")
            # Validate before writing a reusable cache or executing anything.
            executable_bytes(archive, entry)
            archive_path.write_bytes(archive)
        except (*FAILURES, ValueError):
            raise ScanError("tool_download_failed") from None
    if archive_path.stat().st_size > MAX_ARCHIVE:
        raise ScanError("tool_archive_too_large")
    binary = executable_bytes(archive_path.read_bytes(), entry)
    executable = cache_dir / f"gitleaks-{lock['version']}{'.exe' if os.name == 'nt' else ''}"
    if executable.exists():
        if hashlib.sha256(executable.read_bytes()).digest() != hashlib.sha256(binary).digest():
            raise ScanError("executable_checksum_mismatch")
    else:
        executable.write_bytes(binary)
    executable.chmod(0o700)
    version = run_capture([str(executable), "version"], cwd=cache_dir, timeout=30)
    if version.returncode or version.stdout.decode("ascii", errors="replace").strip() != lock["version"]:
        raise ScanError("tool_version_mismatch")
    return executable, {"name": "gitleaks", "version": lock["version"], "archive_sha256": entry["sha256"]}


def safe_tracked_path(repo: Path, name: str) -> Path:
    relative = PurePosixPath(name)
    if not relative.parts or relative.is_absolute() or ".." in relative.parts or "\\" in name:
        raise ScanError("unsafe_tracked_path")
    path = repo
    for part in relative.parts:
        path = path / part
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ScanError("tracked_link_not_supported")
    if not path.resolve().is_relative_to(repo):
        raise ScanError("unsafe_tracked_path")
    return path


def stage_tracked(repo: Path, target: Path) -> dict[str, int]:
    names = git(repo, "ls-files", "-z").split(b"\0")
    counts = {"files_scanned": 0, "deleted_files": 0, "local_environment_files_excluded": 0}
    for raw in names:
        if not raw:
            continue
        try:
            name = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ScanError("unsupported_tracked_filename") from None
        if PurePosixPath(name).name.lower() == ".env.local":
            counts["local_environment_files_excluded"] += 1
            continue
        source = safe_tracked_path(repo, name)
        if not source.exists():
            counts["deleted_files"] += 1
            continue
        if not source.is_file():
            raise ScanError("tracked_non_file_not_supported")
        destination = target.joinpath(*PurePosixPath(name).parts)
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(source, destination)
        counts["files_scanned"] += 1
    return counts


def aggregate(result: subprocess.CompletedProcess) -> dict[str, Any]:
    if result.returncode not in {0, FINDINGS_EXIT}:
        raise ScanError("scanner_execution_failed")
    try:
        findings = json.loads(result.stdout)
        if not isinstance(findings, list):
            raise ValueError
        rules: Counter[str] = Counter()
        for finding in findings:
            rule = finding["RuleID"]
            if not isinstance(rule, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", rule):
                raise ValueError
            rules[rule] += 1
        if bool(findings) != (result.returncode == FINDINGS_EXIT):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise ScanError("invalid_scanner_report") from None
    return {"finding_count": len(findings), "rules": dict(sorted(rules.items()))}


# Added to the built-in rules: the keys and addresses of the Web service by the forms that they have
# (docs/drafts/cloud-migration/runbooks.md §4), and the addresses that name its accounts. A database address counts by its
# password, a setting that holds a key by its name. Made-up values, names and code (`env.ADMIN_TOKEN`) do not count.
WEB_SERVICE_RULES = r"""
[[rules]]
id = "database-address"
description = "The address of a PostgreSQL database with its password"
regex = '''postgres(?:ql)?(?:\+\w+)?://[^\s:/@'"`\\]*:([^\s/@'"`\\<>{}]{8,})@'''
keywords = ["postgres"]
[[rules.allowlists]]
regexes = ['''^(?:a-)?password$''']

[[rules]]
id = "private-jwk"
description = "The private half of a key as a JSON Web Key, such as that of the identity statements"
regex = '''(?:["']d\\*["']|\bd)\s*:\s*\\*["']([\w-]{43,})\\*["']'''
keywords = ["kty"]

[[rules]]
id = "web-service-key"
description = "A setting of the Web service or of the relay that holds a key, with its value"
regex = '''\b(?:CYTELLECT|MODAL|ADMIN|IDENTITY|RESEND|OPENAI|ANTHROPIC|CLOUDFLARE|CHECK)_(?:[A-Z0-9]+_)*(?:KEY(?:_ID)?|TOKEN(?:_ID|_SECRET)?|SECRET|SESSION(?:_[AB])?|DSN)["'\\]*(?:\s*[=:]|\s*,\s*["'\\]*value["'\\]*\s*:)\s*["'`\\]*([\w+/=.:@%-]{20,})'''
entropy = 3
keywords = ["cytellect_", "modal_", "admin_", "identity_", "resend_", "openai_", "anthropic_", "cloudflare_", "check_"]
[[rules.allowlists]]
regexes = ['''^[A-Za-z_]+$''', '''^[A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)+$''']
stopwords = ["0123456789", "test", "example"]

[[rules]]
id = "web-service-account"
description = "An address that names an account, a project or a service of the Web service"
regex = '''[a-z0-9-]+@[a-z][a-z0-9-]{4,28}[a-z0-9]\.iam\.gserviceaccount\.com|\d{6,}-compute@developer\.gserviceaccount\.com|[a-z0-9-]+-(?:[a-z0-9]{10}-[a-z]{2}\.a|\d{6,}\.[a-z]+-[a-z]+\d{1,2})\.run\.app|[0-9a-f]{32}(?:\.[a-z]+)?\.r2\.cloudflarestorage\.com'''
keywords = ["gserviceaccount.com", ".run.app", "r2.cloudflarestorage.com"]
"""


def rules_configuration() -> str:
    # Built-in rules remain enabled. Reviewed public checksums need all of:
    # generic rule, exact public source path, and exact full checksum value.
    entries = json.loads(LOCK.read_text(encoding="utf-8"))["reviewed_public_checksums"]
    lines = ["[extend]", "useDefault = true", "", "[[rules]]", 'id = "generic-api-key"']
    for entry in entries:
        if (entry["rule_id"] != "generic-api-key" or not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"])
                or entry["path"] not in {"docs/resource-benchmark.md",
                                         "apps/web/public/demo/bbbc013/manifest.json",
                                         "apps/web/public/fonts/subset-manifest.json"}):
            raise ScanError("invalid_reviewed_exception")
        path_regex = "(?:^|[/\\\\])" + re.escape(entry["path"]).replace("/", "[/\\\\]") + "$"
        lines.extend(["", "[[rules.allowlists]]", 'condition = "AND"', 'regexTarget = "secret"',
                      "paths = ['''" + path_regex + "''']",
                      "regexes = ['''^" + entry["sha256"] + "$''']"])
    return "\n".join(lines) + "\n" + WEB_SERVICE_RULES


def scanner_options(scratch: Path) -> list[str]:
    """The options of every scan, with its rules written to `scratch`."""
    config = scratch / "rules.toml"
    config.write_text(rules_configuration(), encoding="utf-8")
    ignore = scratch / "empty-ignore"
    ignore.write_text("", encoding="utf-8")
    return ["--config", str(config), "--gitleaks-ignore-path", str(ignore),
            "--ignore-gitleaks-allow", "--no-banner", "--no-color", "--redact=100",
            "--log-level", "error", "--report-format", "json", "--report-path", "-",
            "--exit-code", str(FINDINGS_EXIT), "--timeout", "600", "--max-decode-depth", "5"]


def scan(repo: Path, cache_dir: Path) -> dict[str, Any]:
    repo = repo.resolve()
    cache_dir = cache_dir.resolve()
    if cache_dir.is_relative_to(repo):
        raise ScanError("cache_must_be_outside_repository")
    if git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ScanError("complete_git_history_required")
    if Path(os.fsdecode(git(repo, "rev-parse", "--show-toplevel").strip())).resolve() != repo:
        raise ScanError("repository_root_required")
    git(repo, "rev-parse", "--verify", "HEAD")
    executable, identity = get_tool(cache_dir)
    # Only tracked public source is staged, never untracked local research/runtime.
    with tempfile.TemporaryDirectory(prefix="cytellect-secret-scan-", dir=cache_dir) as directory:
        scratch = Path(directory)
        common = scanner_options(scratch)
        # The complete history of the checked-out commit, never other branches: a pull request is
        # judged with the reviewed exceptions of its own tree, so another branch's unmerged commits
        # (scanned by that branch's own run) cannot fail it. Each branch reaches main only through a
        # pull request, and main is scanned in full on every push.
        history = aggregate(run_capture([str(executable), "git", str(repo),
                                          "--log-opts=--full-history --no-ext-diff --no-textconv HEAD",
                                          *common], cwd=scratch, timeout=660, trusted_repo=repo))
        target = scratch / "tracked"
        target.mkdir(mode=0o700)
        counts = stage_tracked(repo, target)
        if counts["local_environment_files_excluded"]:
            raise ScanError("tracked_local_environment_file_forbidden")
        tracked = aggregate(run_capture([str(executable), "dir", str(target), *common],
                                         cwd=scratch, timeout=660))
        tracked.update(counts)
    total = history["finding_count"] + tracked["finding_count"]
    return {"schema_version": 1, "tool": identity, "status": "findings" if total else "clean",
            "history": {"scope": "commits_reachable_from_head", **history},
            "tracked": tracked, "finding_count": total}


# What is published is scanned whole: the scanner, which also goes by names and first bytes, gets the text of every file under a
# name that says nothing. The names that have a rule of their own keep their ending.
NAMES_WITH_RULES = re.compile(r"(?i)(?:\.(?:php|tf|hcl|ya?ml|p12|pfx)|nuget\.config)$")
COMPRESSED = ((rb"\x1f\x8b\x08", gzip.open), (rb"BZh[1-9]1AY&SY", bz2.open), (rb"\xfd7zXZ\x00", lzma.open))


def unpacked(name: str, file: Any) -> Iterator[tuple[str, IO[bytes]]]:
    """The file, or those inside where it is an archive or compressed, and so on inwards. A link in an archive holds nothing
    itself: its file is another entry."""
    head = file.read(512)
    file.seek(0)
    opened = next((opener for first_bytes, opener in COMPRESSED if re.match(first_bytes, head)), None)
    if head[257:262] == b"ustar":
        with tarfile.open(fileobj=file, mode="r:") as archive:
            for member in archive:
                if member.isfile():
                    yield from unpacked(member.name, archive.extractfile(member))
    elif head.startswith(b"PK\3\4"):
        with zipfile.ZipFile(file) as archive:
            for item in archive.infolist():
                if not item.is_dir():
                    with archive.open(item) as inside:
                        yield from unpacked(item.filename, inside)
    elif opened:
        with opened(file) as inside:
            yield from unpacked(name, inside)
    else:
        yield name, file


def readable(data: bytes) -> bytes:
    """The text of a file. Of a binary one these are the runs of characters in it, also where each takes two bytes (UTF-16). It
    begins with an empty line, so that no first bytes tell the scanner what kind of file it was."""
    if b"\0" in data:
        wide = [run.replace(b"\0", b"") for run in re.findall(rb"(?:[\t\x20-\x7e]\0){8,}", data)]
        data = b"\n".join(re.findall(rb"[\t\x20-\x7e]{8,}", data) + wide)
    return b"\n" + data


def published(folder: Path) -> Iterator[tuple[str, IO[bytes]]]:
    """Every file of the folder, and every file in an archive there."""
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ScanError("directory_link_not_supported")
        if path.is_file():
            with path.open("rb") as file:
                yield from unpacked(path.name, file)


def scan_files(files: Iterable[tuple[str, IO[bytes]]], cache_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """The scanner's identity, and what it found in how many files."""
    cache_dir = cache_dir.resolve()
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    count = 0
    with tempfile.TemporaryDirectory(prefix="cytellect-secret-scan-", dir=cache_dir) as directory:
        scratch = Path(directory)
        for name, file in files:
            place = scratch / "published" / str(count)
            place.mkdir(parents=True, mode=0o700)
            ending = NAMES_WITH_RULES.search(name)
            (place / f"file{ending[0] if ending else ''}").write_bytes(readable(file.read()))
            count += 1
        if not count:
            raise ScanError("directory_without_files")
        executable, identity = get_tool(cache_dir)
        found = aggregate(run_capture([str(executable), "dir", str(scratch / "published"), *scanner_options(scratch)],
                                      cwd=scratch, timeout=660))
    return identity, {"files_scanned": count, **found}


def scan_directory(folder: Path, cache_dir: Path) -> dict[str, Any]:
    identity, found = scan_files(published(folder), cache_dir)
    return {"schema_version": 1, "tool": identity, "status": "findings" if found["finding_count"] else "clean",
            "directory": found, "finding_count": found["finding_count"]}


# The images of the Web service (infra/Dockerfile.python): the first line of the stage `cloud-api`. What comes before it is the
# base image.
FIRST_STEP = "ARG SOURCE_DATE_EPOCH"
COMPILED = re.compile(r"(.*/)__pycache__/([^/]+)\.cpython-\d+\.pyc")


def layer_files(archive: tarfile.TarFile, layer: str) -> Iterator[tuple[str, IO[bytes]]]:
    with tarfile.open(fileobj=archive.extractfile(layer)) as files:
        for member in files:
            file = files.extractfile(member) if member.isfile() else None
            if file:
                yield member.name, file


def added(archive: tarfile.TarFile, counts: Counter[str]) -> Iterator[tuple[str, IO[bytes]]]:
    """What the builds of the images in the archive added to their base image."""
    settings, base, layers = set(), set(), {}
    for image in json.loads(archive.extractfile("manifest.json").read()):
        config = json.loads(archive.extractfile(image["Config"]).read())
        steps = config["history"]
        first = next((number for number, step in enumerate(steps) if step.get("created_by", "").startswith(FIRST_STEP)), None)
        if first is None:
            raise ScanError("image_base_unknown")
        counts["images"] += 1
        settings.add(image["Config"])
        base.update(image["Layers"][:sum(not step.get("empty_layer") for step in steps[:first])])
        layers.update(dict.fromkeys(image["Layers"]))
        # The base image has settings, too, such as the number of the public key that Python is signed with.
        public = {step.get("created_by") for step in steps[:first]}
        config["config"]["Env"] = [entry for entry in config["config"]["Env"] if f"ENV {entry}" not in public]
        yield "settings", io.BytesIO(json.dumps({**config, "history": steps[first:]}, indent=1).encode())
    for member in archive.getmembers():
        if member.isfile() and member.name not in {*settings, *layers}:
            yield from unpacked(member.name, archive.extractfile(member))

    digests, newest, known = {}, {}, set()
    for layer in layers:
        for name, file in layer_files(archive, layer):
            data = file.read()
            digests[layer, name] = newest[name] = digest = hashlib.sha256(data).hexdigest()
            if layer in base:
                known.add(digest)
            elif name.endswith(".dist-info/RECORD") and "/cytellect-" not in name:  # What another project's package holds.
                known.update(base64.urlsafe_b64decode(value + b"=").hex() for value in re.findall(rb",sha256=([\w-]{43}),", data))
    for layer in layers:
        for name, file in layer_files(archive, layer) if layer not in base else ():
            compiled = COMPILED.fullmatch(name)
            if digests[layer, name] in known or compiled and newest.get(f"{compiled[1]}{compiled[2]}.py") in known:
                counts["public_files"] += 1
            else:
                yield from unpacked(name, file)


def scan_images(images: Path, cache_dir: Path) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    with tarfile.open(images) as archive:
        identity, found = scan_files(added(archive, counts), cache_dir)
    return {"schema_version": 1, "tool": identity, "status": "findings" if found["finding_count"] else "clean",
            "images": {"count": counts["images"], "public_files": counts["public_files"], **found},
            "finding_count": found["finding_count"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    instead = parser.add_mutually_exclusive_group()
    instead.add_argument("--directory", type=Path, help="Scan this folder instead of the repository")
    instead.add_argument("--image", type=Path, help="Scan the images in this archive of `docker save` instead of the repository")
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.resolve().is_relative_to(args.repo.resolve()):
            raise ScanError("receipt_must_be_outside_repository")
        if args.directory:
            receipt = scan_directory(args.directory, args.cache_dir)
        else:
            receipt = scan_images(args.image, args.cache_dir) if args.image else scan(args.repo, args.cache_dir)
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
