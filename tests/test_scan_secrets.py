"""No actual credentials: integration secrets are generated synthetic markers."""

from __future__ import annotations

import base64
import bz2
import gzip
import hashlib
import importlib.util
import io
import json
import lzma
import os
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))  # what the scanner imports
SPEC = importlib.util.spec_from_file_location("scan_secrets", Path(__file__).parents[1] / "scripts/scan_secrets.py")
assert SPEC and SPEC.loader
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)


def init_repository(path: Path) -> Path:
    path.mkdir()
    run_git(path, "init", "-q")
    run_git(path, "config", "user.email", "synthetic@example.invalid")
    run_git(path, "config", "user.name", "Synthetic fixture")
    return path


def run_git(path: Path, *arguments: str) -> bytes:
    result = subprocess.run(["git", "-C", str(path), *arguments], capture_output=True,
                            env=scanner.safe_environment(), check=False)
    assert result.returncode == 0, "fixture Git command failed"
    return result.stdout


def synthetic_token(letter: str) -> str:
    # This format is intentionally assembled; it is never a live credential.
    return "gh" + "p_" + hashlib.sha256(("synthetic-test-" + letter).encode()).hexdigest()[:36]


def commit(path: Path, filename: str, content: str) -> None:
    (path / filename).write_text(content, encoding="utf-8")
    run_git(path, "add", filename)
    run_git(path, "commit", "-qm", "synthetic fixture")


def test_stage_never_reads_untracked_or_local_environment(tmp_path, monkeypatch):
    repo = init_repository(tmp_path / "repo")
    commit(repo, "source.txt", "public source")
    (repo / "untracked-private.txt").write_text(synthetic_token("A"))
    (repo / ".env.local").write_text(synthetic_token("B"))
    run_git(repo, "add", ".env.local")  # Still excluded from working-file reads.
    target = tmp_path / "staged"
    target.mkdir()
    original = scanner.shutil.copyfile
    copied = []

    def checked_copy(source, destination):
        assert source.name == "source.txt"
        copied.append(source.name)
        return original(source, destination)

    monkeypatch.setattr(scanner.shutil, "copyfile", checked_copy)
    result = scanner.stage_tracked(repo.resolve(), target)
    assert copied == ["source.txt"]
    assert result == {"files_scanned": 1, "deleted_files": 0, "local_environment_files_excluded": 1}
    assert sorted(item.name for item in target.iterdir()) == ["source.txt"]


def test_scan_uses_the_complete_history_of_head_and_isolated_forced_rules(tmp_path, monkeypatch):
    repo = init_repository(tmp_path / "repo")
    commit(repo, "source.txt", "public")
    cache = tmp_path / "tools"
    cache.mkdir()
    monkeypatch.setattr(scanner, "get_tool", lambda _: (cache / "scanner", {"version": "test"}))
    original = scanner.run_capture
    commands = []

    def fake(command, *, cwd, timeout=600, trusted_repo=None):
        if command[0] == "git":
            assert trusted_repo == repo
            return original(command, cwd=cwd, timeout=timeout, trusted_repo=trusted_repo)
        assert trusted_repo == (repo if command[1] == "git" else None)
        commands.append(command)
        config = Path(command[command.index("--config") + 1])
        assert config.read_text() == scanner.rules_configuration()
        assert "useDefault = true" in config.read_text()
        assert 'condition = "AND"' in config.read_text()
        assert "--ignore-gitleaks-allow" in command
        assert command[command.index("--report-path") + 1] == "-"
        return subprocess.CompletedProcess(command, 0, b"[]", b"private diagnostic discarded")

    monkeypatch.setattr(scanner, "run_capture", fake)
    receipt = scanner.scan(repo, cache)
    assert receipt["status"] == "clean"
    assert len(commands) == 2
    assert "--log-opts=--full-history --no-ext-diff --no-textconv HEAD" in commands[0]
    assert not any("--all" in argument for argument in commands[0])
    assert commands[1][1] == "dir"
    assert Path(commands[1][2]) != repo
    assert not any(path.name.startswith("cytellect-secret-scan-") for path in cache.iterdir())


def test_tracked_local_environment_is_never_read_and_cannot_pass_scan(tmp_path, monkeypatch):
    repo = init_repository(tmp_path / "repo")
    commit(repo, "source.txt", "public source")
    (repo / ".env.local").write_text(synthetic_token("I"))
    run_git(repo, "add", ".env.local")
    cache = tmp_path / "tools"
    cache.mkdir()
    monkeypatch.setattr(scanner, "get_tool", lambda _: (cache / "scanner", {"version": "test"}))
    original_capture = scanner.run_capture
    original_open = Path.open

    def protected_open(path, *args, **kwargs):
        assert path.name != ".env.local", "working local environment file must never be opened"
        return original_open(path, *args, **kwargs)

    def fake_capture(command, *, cwd, timeout=600, trusted_repo=None):
        if command[0] == "git":
            return original_capture(command, cwd=cwd, timeout=timeout, trusted_repo=trusted_repo)
        assert command[1] == "git", "forbidden tracked environment must stop before current-file scan"
        return subprocess.CompletedProcess(command, 0, b"[]", b"")

    monkeypatch.setattr(Path, "open", protected_open)
    monkeypatch.setattr(scanner, "run_capture", fake_capture)
    with pytest.raises(scanner.ScanError, match="^tracked_local_environment_file_forbidden$"):
        scanner.scan(repo, cache)
    assert not any(path.name.startswith("cytellect-secret-scan-") for path in cache.iterdir())


def test_aggregate_discards_values_paths_authors_and_only_keeps_counts():
    raw = json.dumps([{"RuleID": "github-pat", "Secret": synthetic_token("C"),
                       "File": "unpublished-name.txt", "Author": "private name", "StartLine": 17}]).encode()
    result = scanner.aggregate(subprocess.CompletedProcess([], scanner.FINDINGS_EXIT, raw, b"private stderr"))
    assert result == {"finding_count": 1, "rules": {"github-pat": 1}}
    assert "private" not in json.dumps(result)


@pytest.mark.parametrize("code,output", [(2, b"private failure"), (0, b"not json"),
                                          (0, b'[ {"RuleID":"github-pat"} ]'),
                                          (7, b"[]"), (7, b'[{"RuleID":"path/secret"}]')])
def test_scanner_failures_are_closed(code, output):
    with pytest.raises(scanner.ScanError) as caught:
        scanner.aggregate(subprocess.CompletedProcess([], code, output, b"private error"))
    assert str(caught.value) in {"scanner_execution_failed", "invalid_scanner_report"}


def test_fixed_entry_extraction_never_writes_archive_paths(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../../outside", b"must not extract")
        archive.writestr("gitleaks.exe", b"expected binary")
    data = buffer.getvalue()
    entry = {"sha256": hashlib.sha256(data).hexdigest(), "format": "zip", "executable": "gitleaks.exe"}
    assert scanner.executable_bytes(data, entry) == b"expected binary"
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(scanner.ScanError, match="archive_checksum_mismatch"):
        scanner.executable_bytes(data + b"tamper", entry)


def test_link_archive_entry_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        item = zipfile.ZipInfo("gitleaks.exe")
        item.create_system = 3
        item.external_attr = 0o120777 << 16
        archive.writestr(item, "external-target")
    data = buffer.getvalue()
    entry = {"sha256": hashlib.sha256(data).hexdigest(), "format": "zip", "executable": "gitleaks.exe"}
    with pytest.raises(scanner.ScanError, match="invalid_executable_entry"):
        scanner.executable_bytes(data, entry)


def test_shallow_checkout_rejected_before_tool_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(scanner, "git", lambda *args: b"true\n")
    monkeypatch.setattr(scanner, "get_tool", lambda _: pytest.fail("must not scan incomplete history"))
    with pytest.raises(scanner.ScanError, match="complete_git_history_required"):
        scanner.scan(tmp_path / "repo", tmp_path / "cache")


def test_untrusted_configuration_environment_removed(monkeypatch):
    monkeypatch.setenv("GITLEAKS_CONFIG", "untrusted-allow-all")
    monkeypatch.setenv("GITLEAKS_CONFIG_TOML", "untrusted-allow-all")
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", "untrusted-command")
    environment = scanner.safe_environment()
    assert not any(key.startswith("GITLEAKS_") for key in environment)
    assert "GIT_EXTERNAL_DIFF" not in environment
    assert environment["GIT_NO_REPLACE_OBJECTS"] == "1"


def test_explicit_repository_trust_replaces_inherited_global_trust(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "safe.directory")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "*")
    monkeypatch.setenv("GIT_CONFIG_KEY_1", "include.path")
    monkeypatch.setenv("GIT_CONFIG_VALUE_1", "untrusted-configuration")
    repo = tmp_path / "repo"
    environment = scanner.safe_environment(repo)
    assert environment["GIT_CONFIG_COUNT"] == "1"
    assert environment["GIT_CONFIG_KEY_0"] == "safe.directory"
    assert environment["GIT_CONFIG_VALUE_0"] == str(repo.resolve())
    assert "GIT_CONFIG_KEY_1" not in environment and "GIT_CONFIG_VALUE_1" not in environment
    assert environment["GIT_CONFIG_GLOBAL"] == os.devnull
    assert "GIT_CONFIG_COUNT" not in scanner.safe_environment()


def test_real_gitleaks_detects_deleted_history_and_tracked_changes_only(tmp_path):
    cache_value = os.environ.get("CYTELLECT_GITLEAKS_TEST_CACHE")
    if not cache_value:
        pytest.skip("set CYTELLECT_GITLEAKS_TEST_CACHE to test the pinned external tool")
    repo = init_repository(tmp_path / "repo")
    commit(repo, "historical.txt", "token = " + synthetic_token("D"))
    commit(repo, "historical.txt", "removed synthetic token")
    commit(repo, "current.txt", "clean initial content")
    # Two more markers are untracked and must not change findings.
    (repo / ".env.local").write_text(synthetic_token("E"))
    (repo / "untracked.txt").write_text(synthetic_token("F"))
    (repo / "current.txt").write_text("token = " + synthetic_token("G"))
    receipt = scanner.scan(repo, Path(cache_value))
    assert receipt["status"] == "findings"
    assert receipt["history"]["finding_count"] == 1
    assert receipt["tracked"]["finding_count"] == 1
    assert receipt["history"]["rules"] == {"github-pat": 1}
    assert receipt["tracked"]["rules"] == {"github-pat": 1}
    serialized = json.dumps(receipt)
    assert "historical.txt" not in serialized and "current.txt" not in serialized
    assert "Synthetic fixture" not in serialized


# What is published: a folder (`--directory`) and container images (`--image`)

def packed(files: dict[str, bytes], mode: str = "w") -> bytes:
    """A tar archive. A file whose content is a text beginning with "-> " is a link to what follows."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as archive:
        for name, data in files.items():
            item = tarfile.TarInfo(name)
            if data.startswith(b"-> "):
                item.type, item.linkname, data = tarfile.SYMTYPE, data[3:].decode(), b""
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    return buffer.getvalue()


def zipped(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def token_line(name: str) -> bytes:
    return f"token = {synthetic_token(name)}\n".encode()


@pytest.fixture
def scan_command(tmp_path, monkeypatch, capsys):
    """Runs the script on a folder or an archive: its exit code, its receipt and all that it printed."""
    def run(option: str, place: Path, cache=None):
        monkeypatch.setattr("sys.argv", ["scan_secrets.py", option, str(place), "--cache-dir", str(cache or tmp_path / "tools"),
                                         "--output", str(tmp_path / "receipt.json")])
        code = scanner.main()
        shown = capsys.readouterr().out
        return code, json.loads(shown), shown
    return run


@pytest.fixture
def real_tool():
    cache_value = os.environ.get("CYTELLECT_GITLEAKS_TEST_CACHE")
    if not cache_value:
        pytest.skip("set CYTELLECT_GITLEAKS_TEST_CACHE to test the pinned external tool")
    return Path(cache_value)


def test_a_folder_without_a_file_does_not_pass(tmp_path, monkeypatch, scan_command):
    """What was to be published is somewhere else: nothing was looked at."""
    (tmp_path / "published" / "screens").mkdir(parents=True)
    (tmp_path / "empty").mkdir()
    (tmp_path / "empty" / "a.tar").write_bytes(packed({"a": b"-> b"}))
    monkeypatch.setattr(scanner, "get_tool", lambda cache: pytest.fail("nothing to scan"))
    for folder in ("published", "nowhere", "empty"):
        code, receipt, _ = scan_command("--directory", tmp_path / folder)
        assert (code, receipt) == (2, {"schema_version": 1, "status": "error", "error_code": "directory_without_files"})


@pytest.mark.skipif(os.name == "nt", reason="Windows lets only administrators make links")
def test_a_link_in_a_folder_is_refused(tmp_path, monkeypatch, scan_command):
    """Whoever uploads the folder may follow it, to a file that was not scanned."""
    (tmp_path / "published").mkdir()
    (tmp_path / "published" / "index.html").write_text("a page")
    (tmp_path / "published" / "z.html").symlink_to(tmp_path / "elsewhere.html")
    monkeypatch.setattr(scanner, "get_tool", lambda cache: pytest.fail("refused before"))
    code, receipt, _ = scan_command("--directory", tmp_path / "published")
    assert (code, receipt["error_code"]) == (2, "directory_link_not_supported")


# After a usual name, those that could be treated in a way of their own.
NAMES = ["version.json", *(f"_next/static/chunks/{name}.js" for name in ("jquery.min", "plotly-1", "swagger-ui", "angular", "bootstrap")),
         *(f"a.{ending}" for ending in ("svg", "png", "jpg", "gif", "tif", "bmp", "woff2", "ttf", "eot", "pdf", "xlsx", "docx", "bin", "exe",
                                        "pdb", "gltf", "gem", "zip", "gz", "tar", "7z", "xz", "zst")),
         "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "go.sum", "gradlew", "javascript.json", "gitleaks.toml",
         "lib/python3.12/site-packages/package/a.py", "package-1.0.dist-info/METADATA", "venv/lib/a.py", "node_modules/package/a.js",
         "vendor/modules.txt"]
# Files whose first bytes say what they are, and text between other bytes.
CONTENTS = {
    "a program": lambda line: b"\x7fELF\2\1\1" + bytes(99) + line.strip() + bytes(9), "a font": lambda line: b"wOF2\0\1\0\0" + bytes(80) + line,
    "a document": lambda line: b"%PDF-1.7\n" + line, "a database": lambda line: b"SQLite format 3\0" + bytes(99) + line,
    "two bytes for each character": lambda line: line.decode().encode("utf-16"), "a text that begins as bzip2 does": lambda line: b"BZh " + line,
    "gzip": gzip.compress, "bzip2": bz2.compress, "zip": lambda line: zipped({"p-1.0.dist-info/METADATA": line}),
    "xz": lambda line: lzma.compress(b"a line of words\n" * 99 + line),  # A short text would stay as it is.
    "tar": lambda line: packed({"lib/python3.12/a.py": line}), "tar and gzip": lambda line: packed({"a.png": line}, "w:gz"),
    "an archive in an archive": lambda line: packed({"layer": packed({"a.zip": zipped({"a.svg": line})}, "w:gz")}),
}


def test_real_gitleaks_scans_every_file_of_a_folder_that_is_published(tmp_path, scan_command, real_tool):
    """Whatever its name and its content are."""
    published = tmp_path / "published"
    files = {**{name: token_line(name) for name in NAMES},
             **{f"{number}.txt": made(token_line(what)) for number, (what, made) in enumerate(CONTENTS.items())}}
    for name, data in files.items():
        (published / name).parent.mkdir(parents=True, exist_ok=True)
        (published / name).write_bytes(data)
    code, receipt, shown = scan_command("--directory", published, real_tool)
    assert (code, receipt["finding_count"]) == (1, len(files))
    assert receipt["directory"] == {"files_scanned": len(files), "finding_count": len(files), "rules": {"github-pat": len(files)}}
    assert "site-packages" not in shown and synthetic_token(NAMES[0]) not in shown
    for name in files:
        (published / name).write_text("nothing\n")
    code, receipt, _ = scan_command("--directory", published, real_tool)
    assert (code, receipt["status"], receipt["directory"]["files_scanned"]) == (0, "clean", len(files))


def test_real_gitleaks_keeps_the_rules_that_go_by_the_name_of_a_file(tmp_path, scan_command, real_tool):
    """For a store of keys, and for a Secret of Kubernetes, whose value alone says nothing."""
    (tmp_path / "published").mkdir()
    (tmp_path / "published" / "front.p12").write_bytes(bytes(9))
    value = base64.b64encode(hashlib.sha256(b"synthetic").digest()).decode()
    (tmp_path / "published" / "place.yaml").write_text(f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: a\ndata:\n  a: {value}\n")
    assert scan_command("--directory", tmp_path / "published", real_tool)[1]["directory"] == {
        "files_scanned": 2, "finding_count": 2, "rules": {"kubernetes-secret-yaml": 1, "pkcs12-file": 1}}


def made_up(name: str, form: str) -> str:
    """A value of the form that a real key has, another one for each name."""
    seed = hashlib.sha512(f"synthetic-{name}".encode()).digest()
    letters = re.sub("[^A-Za-z0-9]", "", base64.b64encode(seed + hashlib.sha512(seed).digest()).decode())
    return form.format(text=base64.urlsafe_b64encode(seed[:32]).decode().rstrip("="), base64=base64.b64encode(seed).decode(), hex=seed.hex(),
                       letters=letters, a=letters[:24], b=letters[24:48], number=int.from_bytes(seed[:4]) + 10**11, kind="PRIVATE KEY")


DATABASE = "postgresql+psycopg://service.{letters:.12}:{a}@db.example.net:6543/postgres?sslmode=require"
SHORT = "postgres://service:{hex:.8}@db.example.net/postgres"  # A password that says little of itself.
# The form of each key in the table of the runbook. A key that is added there gets its line here, and a rule if it is not found.
KEYS = {
    "GOOGLE_SERVICE_ACCOUNT_KEY": '{{"private_key": "-----BEGIN {kind}-----\\n{base64}\\n-----END {kind}-----\\n"}}',
    "IDENTITY_SIGNING_KEY": '{{"kty":"OKP","crv":"Ed25519","kid":"staging-1","x":"{text}","d":"{text}"}}',
    "CYTELLECT_TICKET_KEY": "{text}", "CYTELLECT_DATABASE_URL": DATABASE, "CYTELLECT_DATABASE_DIRECT_URL": SHORT,
    "CYTELLECT_OBJECT_ACCESS_KEY_ID": "{hex:.32}", "CYTELLECT_OBJECT_SECRET_ACCESS_KEY": "{hex:.64}",
    "MODAL_TOKEN_ID": "ak-{letters:.22}", "MODAL_TOKEN_SECRET": "as-{letters:.22}", "MODAL_PROXY_TOKEN": "wk-{a}.ws-{b}",
    "CLOUDFLARE_API_TOKEN": "{letters:.40}", "CYTELLECT_PROPOSAL_TOKEN": "{text}",
    "ADMIN_TOKEN": "{text}", "ADMIN_SIGNING_KEY": "{base64:.64}",
    "ANTHROPIC_API_KEY": "sk-ant-api03-{letters:.93}AA", "OPENAI_API_KEY": "sk-proj-{letters:.48}", "RESEND_API_KEY": "re_{letters:.8}_{b}",
    "CHECK_SESSION": "{text}", "CHECK_SESSION_A": "{text}", "CHECK_SESSION_B": "{text}",
    "CYTELLECT_ERROR_DSN": "https://{hex:.32}@o1.ingest.sentry.io/2",
}
NO_SECRETS = {"CYTELLECT_IDENTITY_KEYS": "the public halves", "HOSTED_API_TOKEN_SHA256": "the checksum of a key"}


def test_every_key_of_the_runbook_has_its_form_here():
    text = (Path(__file__).parents[1] / "docs/drafts/cloud-migration/runbooks.md").read_text(encoding="utf-8")
    rows = [row.split("|")[1] for row in text.split("\n## 4. ")[1].split("\n## ")[0].splitlines() if row.startswith("| `")]
    assert {name for row in rows for name in re.findall(r"`(\w+)`", row)} == {*KEYS, *NO_SECRETS}


@pytest.fixture
def rules_of(tmp_path, monkeypatch, real_tool):
    """Puts each text into a file of its own and scans them: the rules that found something, by the name of the text."""
    def run(texts: dict[str, str]) -> dict[str, set[str]]:
        folder = tmp_path / "published"
        folder.mkdir()
        for number, text in enumerate(texts.values()):
            (folder / f"{number:05}").write_text(text, encoding="utf-8")
        results, original = [], scanner.aggregate
        with monkeypatch.context() as patch:
            patch.setattr(scanner, "aggregate", lambda result: results.append(result) or original(result))
            scanner.scan_directory(folder, real_tool)
        found: dict[str, set[str]] = {name: set() for name in texts}
        for finding in json.loads(results[0].stdout):
            found[[*texts][int(Path(finding["File"]).parent.name)]].add(finding["RuleID"])
        return found
    return run


def test_real_gitleaks_knows_every_key_of_the_web_service(rules_of):
    """As a setting, in the JSON in which the containers get them, and in a file of Cloud Run."""
    texts = {}
    for name, form in KEYS.items():
        for number in range(8):  # The built-in rules miss some values by chance.
            value = made_up(f"{name}-{number}", form)
            texts |= {f"{name} {number} as a setting": f"{name}={value}\n",
                      f"{name} {number} in JSON": json.dumps({"CYTELLECT_SECRETS": json.dumps({name: value})}),
                      f"{name} {number} in a file": json.dumps({"env": [{"name": name, "value": value}]}, indent=1)}
    assert [name for name, rules in rules_of(texts).items() if not rules] == []


def test_real_gitleaks_knows_the_addresses_that_name_an_account(rules_of):
    texts = {name: made_up(name, form) for name, form in {
        "a service account": "cytellect-api@project-{hex:.6}.iam.gserviceaccount.com",
        "the account of a project": "{number}-compute@developer.gserviceaccount.com",
        "the API": "https://cytellect-api-{hex:.10}-an.a.run.app", "the API, by a number": "https://cytellect-api-{number}.asia-northeast1.run.app",
        "the store of files": "https://{hex:.32}.r2.cloudflarestorage.com"}.items()}
    assert rules_of(texts) == {name: {"web-service-account"} for name in texts}


def test_real_gitleaks_passes_what_only_looks_like_a_key(rules_of):
    """The tests, the code and the documents of this repository have these. The scan of its history holds all others."""
    texts = {text: text for text in (
        "postgresql+psycopg://service:a-password@db.invalid/cytellect?sslmode=require",
        "postgresql+psycopg://cytellect@127.0.0.1:5433/cytellect_test", "postgresql://user:password@host/name",
        "postgresql+psycopg://service:$PGPASSWORD@db.example.net/cytellect", "postgresql+psycopg://{user}:{password}@{host}/cytellect",
        'ADMIN_TOKEN: "admin-token-0123456789abcdef"', "MODAL_PROXY_TOKEN=wk-test-proxy.ws-test-proxy", 'MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"',
        "RESEND_API_KEY: process.env.RESEND_API_KEY", "ADMIN_SIGNING_KEY: settings.relay_signing_key", "ADMIN_SIGNING_KEY=the_name_of_something_else",
        "cytellect-front@$PROJECT.iam.gserviceaccount.com", "https://api-x.a.run.app",
        '{"kty": "OKP", "crv": "Ed25519", "kid": "example", "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"}')}
    assert rules_of(texts) == {text: set() for text in texts}


SITE = "opt/venv/lib/python3.12/site-packages/"


def saved_images(path: Path, *, first_step: str = scanner.FIRST_STEP, mode: str = "w") -> tuple[int, int]:
    """An archive as `docker save` writes it, of two images with common layers. How many keys are to be found, and how many are in
    files that are public already."""
    def record(*files: tuple[str, bytes]) -> bytes:
        checksum = lambda data: base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")  # noqa: E731
        return "".join(f"{name},sha256={checksum(data)},{len(data)}\n" for name, data in files).encode() + b"RECORD,,\n"

    package, ours = token_line("public package"), token_line("our own package")
    base = {"usr/lib/base.py": token_line("base image"), "usr/lib/same.py": b"a = 1\n"}
    installed = {
        SITE + "package/a.py": package, SITE + "package/__pycache__/a.cpython-312.pyc": token_line("compiled from a public package"),
        "usr/lib/__pycache__/base.cpython-312.pyc": token_line("compiled from the base image"), "usr/lib/copy.py": base["usr/lib/base.py"],
        SITE + "package-1.0.dist-info/RECORD": record(("package/a.py", package), ("package/changed.py", b"as published\n")),
        SITE + "link.py": b"-> package/a.py"}
    secret = {name: token_line(name) for name in (
        SITE + "package/changed.py", SITE + "stray.txt", SITE + "package/__pycache__/other.cpython-312.pyc", SITE + "cytellect_api/icon.png",
        "opt/venv/bin/start", "home/app/.profile", "etc/passwd", "app/NOTICE", "usr/lib/same.py")}
    own = {SITE + "cytellect_worker/a.py": ours, SITE + "cytellect-0.1.0.dist-info/RECORD": record(("cytellect_worker/a.py", ours))}
    # The next step takes this file away again. It stays in the layer, which anyone can download.
    removed = {"tmp/key": token_line("removed"), "tmp/.wh.other": b""}
    layers = {name: packed(files, mode) for name, files in (
        ("base", base), ("packages", installed | secret | own), ("removed", removed), ("check", {"tests/fixture.tif": token_line("fixture")}))}
    steps = [{"created_by": "RUN base"}, {"created_by": f"ENV GPG_KEY={hashlib.sha1(b'a public key').hexdigest().upper()}", "empty_layer": True},
             {"created_by": first_step, "empty_layer": True}, {"created_by": "RUN packages"}, {"created_by": "RUN remove"}]
    environment = [steps[1]["created_by"].removeprefix("ENV "), "CYTELLECT_RUNTIME=cloud"]
    images = {
        "api": (["base", "packages", "removed"], steps, {"Env": environment, "Labels": {"token": synthetic_token("label")}}),
        "check": (["base", "packages", "removed", "check"], [*steps, {"created_by": f"RUN |1 KEY={synthetic_token('step')} run"}],
                  {"Env": [*environment, made_up("setting of the image", "CYTELLECT_DATABASE_URL=" + DATABASE)]})}
    files = {f"blobs/{name}": data for name, data in layers.items()}
    files |= {f"blobs/{name}.json": json.dumps({"config": config, "history": history}).encode() for name, (_, history, config) in images.items()}
    files["manifest.json"] = json.dumps([
        {"Config": f"blobs/{name}.json", "Layers": [f"blobs/{layer}" for layer in kept]} for name, (kept, _, _) in images.items()]).encode()
    files["blobs/statement"] = token_line("what the builder says of its build")
    path.write_bytes(packed(files))
    return len(secret) + len(["ours", "removed", "fixture", "label", "step", "setting", "statement"]), 4


@pytest.mark.parametrize("mode", ["w", "w:gz"])
def test_real_gitleaks_scans_all_that_the_build_of_an_image_added(tmp_path, scan_command, real_tool, mode):
    """In every layer, in the settings and in the steps, and not what the base image and the packages of others published before."""
    secrets, public = saved_images(tmp_path / "images.tar", mode=mode)
    code, receipt, shown = scan_command("--image", tmp_path / "images.tar", real_tool)
    assert (code, receipt["images"]["count"], receipt["images"]["public_files"], receipt["finding_count"]) == (1, 2, public, secrets)
    assert receipt["images"]["rules"] == {"database-address": 1, "github-pat": secrets - 1} and "stray" not in shown


def test_an_image_whose_base_is_not_known_does_not_pass(tmp_path, monkeypatch, scan_command):
    monkeypatch.setattr(scanner, "get_tool", lambda cache: pytest.fail("nothing to scan"))
    saved_images(tmp_path / "images.tar", first_step="WORKDIR /app")
    code, receipt, _ = scan_command("--image", tmp_path / "images.tar")
    assert (code, receipt["error_code"]) == (2, "image_base_unknown")
    stage = (Path(__file__).parents[1] / "infra/Dockerfile.python").read_text(encoding="utf-8").split("\nFROM cloud-python AS cloud-api\n")[1]
    assert next(line for line in stage.splitlines() if not line.startswith("#")) == scanner.FIRST_STEP


def test_real_gitleaks_scans_the_history_of_head_not_other_branches(tmp_path):
    """A branch is judged by its own complete history: another branch's commits are that branch's run."""
    cache_value = os.environ.get("CYTELLECT_GITLEAKS_TEST_CACHE")
    if not cache_value:
        pytest.skip("set CYTELLECT_GITLEAKS_TEST_CACHE to test the pinned external tool")
    repo = init_repository(tmp_path / "repo")
    commit(repo, "current.txt", "clean initial content")
    base = subprocess.run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "other"], check=True)
    commit(repo, "other.txt", "token = " + synthetic_token("H"))
    # On the other branch its own history is scanned, deleted content included.
    commit(repo, "other.txt", "removed synthetic token")
    assert scanner.scan(repo, Path(cache_value))["history"]["finding_count"] == 1
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", base], check=True)
    receipt = scanner.scan(repo, Path(cache_value))
    assert receipt["status"] == "clean"
    assert receipt["history"] == {"scope": "commits_reachable_from_head", "finding_count": 0, "rules": {}}


@pytest.mark.parametrize("entry", json.loads(scanner.LOCK.read_text())["reviewed_public_checksums"])
def test_real_gitleaks_public_checksum_exceptions_are_exact_and_do_not_hide_adjacent_key(tmp_path, entry):
    cache_value = os.environ.get("CYTELLECT_GITLEAKS_TEST_CACHE")
    if not cache_value:
        pytest.skip("set CYTELLECT_GITLEAKS_TEST_CACHE to test the pinned external tool")
    repo = init_repository(tmp_path / "repo")
    path = entry["path"]
    (repo / path).parent.mkdir(parents=True)
    known = entry["sha256"]
    # An approved checksum, a distinct plausible key beside it, and the same
    # checksum in another file exercise all three dimensions of the exception.
    commit(repo, path, "DAPI:" + known + "\n")
    commit(repo, "other.md", "DAPI:" + known + "\n")
    with (repo / path).open("a") as stream:
        stream.write("token = " + synthetic_token("H"))
    receipt = scanner.scan(repo, Path(cache_value))
    assert receipt["history"]["rules"] == {"generic-api-key": 1}
    assert receipt["tracked"]["rules"] == {"generic-api-key": 1, "github-pat": 1}


def test_public_preview_checksum_exception_matches_the_actual_allowlisted_png():
    # The former public explorer's manifest stays in history, so its reviewed
    # checksum is still needed by the history scan; it must match the published PNG.
    root = Path(__file__).parents[1]
    exception = json.loads(scanner.LOCK.read_text())["reviewed_public_checksums"][1]
    name = "apps/web/public/demo/bbbc013/demo-dapi.png"
    public_preview = root / name
    if public_preview.exists():
        data = public_preview.read_bytes()
    else:
        command = ["git", "-c", f"safe.directory={root.as_posix()}", "-C", str(root)]
        removal = subprocess.run([*command, "rev-list", "-1", "HEAD", "--", name],
                                 capture_output=True, text=True).stdout.strip()
        if not removal:
            pytest.skip("the removed public preview needs full Git history")
        # The last commit touching the path removed it (or still has it before the removal is committed).
        shown = subprocess.run([*command, "show", f"{removal}:{name}"], capture_output=True)
        data = shown.stdout if shown.returncode == 0 else subprocess.run(
            [*command, "show", f"{removal}^:{name}"], capture_output=True, check=True).stdout
    assert hashlib.sha256(data).hexdigest() == exception["sha256"]
