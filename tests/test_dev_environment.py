"""scripts/dev.py doctor/serve: readiness probes never spend money or leak credentials."""
import contextlib
import http.server
import json
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dev import (  # noqa: E402
    API_ORIGIN,
    APP_ORIGIN,
    MODAL_CELLPOSE_URL,
    cellpose_state,
    cloud_env,
    probe,
    proposal_state,
    serve_env,
)


def serve_once(handler: type[http.server.BaseHTTPRequestHandler]) -> tuple[http.server.HTTPServer, str]:
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def test_an_empty_proposal_request_proves_the_token_only_when_the_service_rejects_its_body():
    assert proposal_state(400, "request_invalid")[0]
    assert not proposal_state(401, "unauthorized")[0]
    assert not proposal_state(503, "proposal_service_disabled")[0]
    assert "budget_reconciliation_required" in proposal_state(503, "budget_reconciliation_required")[1]
    assert not proposal_state(200, "")[0]
    assert not proposal_state(0, "unreachable")[0]


def test_cellpose_health_distinguishes_a_rejected_key_from_a_starting_server():
    assert cellpose_state(200)[0]
    assert "rejected" in cellpose_state(401)[1]
    assert "capacity" in cellpose_state(503)[1]


def test_probe_reads_the_error_code_without_following_redirects():
    seen: list[str | None] = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    target, target_url = serve_once(Target)

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            # Read the request body first: closing with unread bytes resets the connection on
            # Windows, and the client then sees no response at all.
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path == "/moved":
                self.send_response(307)
                self.send_header("Location", target_url + "/v1/proposals")
                self.end_headers()
                return
            body = b'{"code":"request_invalid"}'
            self.send_response(400)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    source, source_url = serve_once(Redirect)
    try:
        headers = {"Authorization": "Bearer device-token-for-test"}
        assert probe(urllib.request.Request(source_url + "/v1/proposals", data=b"{}", headers=headers), 5) == (
            400, "request_invalid")
        status, _ = probe(urllib.request.Request(source_url + "/moved", data=b"{}", headers=headers), 5)
        assert status == 307
        assert seen == []
    finally:
        source.shutdown()
        target.shutdown()
    assert probe(urllib.request.Request(source_url + "/v1/proposals", data=b"{}"), 2) == (0, "unreachable")


def test_serve_uses_loopback_origins_and_passes_cloud_settings_through(tmp_path):
    env = serve_env({"CYTELLECT_CELLPOSE_REMOTE_URL": "https://gpu.example", "CYTELLECT_PROPOSAL_URL": "https://p.example",
                     "CYTELLECT_SECURE_COOKIES": "true"}, tmp_path)
    assert env["CYTELLECT_DATA_DIR"] == str(tmp_path)
    assert env["CYTELLECT_APP_ORIGIN"] == APP_ORIGIN == "http://localhost:3000"
    assert env["NEXT_PUBLIC_API_ORIGIN"] == API_ORIGIN == "http://localhost:8000"
    assert env["CYTELLECT_SECURE_COOKIES"] == "false"
    assert env["CYTELLECT_CELLPOSE_REMOTE_URL"] == "https://gpu.example"
    assert env["CYTELLECT_PROPOSAL_URL"] == "https://p.example"


def test_a_modal_proxy_token_stored_in_two_parts_becomes_the_engine_bearer_value():
    env = cloud_env({"CYTELLECT_MODAL_PROXY_KEY": " wk-abc ", "CYTELLECT_MODAL_PROXY_SECRET": "ws-def"})
    assert env["CYTELLECT_CELLPOSE_REMOTE_TOKEN"] == "wk-abc.ws-def"
    assert env["CYTELLECT_CELLPOSE_REMOTE_URL"] == MODAL_CELLPOSE_URL
    explicit = cloud_env({"CYTELLECT_MODAL_PROXY_KEY": "wk-abc", "CYTELLECT_MODAL_PROXY_SECRET": "ws-def",
                          "CYTELLECT_CELLPOSE_REMOTE_TOKEN": "other", "CYTELLECT_CELLPOSE_REMOTE_URL": "https://x.example"})
    assert explicit["CYTELLECT_CELLPOSE_REMOTE_TOKEN"] == "other"
    assert explicit["CYTELLECT_CELLPOSE_REMOTE_URL"] == "https://x.example"
    assert "CYTELLECT_CELLPOSE_REMOTE_TOKEN" not in cloud_env({"CYTELLECT_MODAL_PROXY_KEY": "wk-abc"})
    # An env.sh that already joined the token still gets the deployed server as its default.
    joined = cloud_env({"CYTELLECT_MODAL_PROXY_KEY": "wk-abc", "CYTELLECT_CELLPOSE_REMOTE_TOKEN": "wk-abc.ws-def"})
    assert joined["CYTELLECT_CELLPOSE_REMOTE_URL"] == MODAL_CELLPOSE_URL


def test_fiji_falls_back_to_the_linux_setup_location(tmp_path, monkeypatch):
    import dev

    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(dev, "DEV_RUNTIME", tmp_path)
    assert dev.fiji_path() == ""
    (tmp_path / "fiji").mkdir()
    assert dev.fiji_path() == str(tmp_path / "fiji")
    monkeypatch.setenv("CYTELLECT_FIJI_EXECUTABLE", "/explicit/fiji")
    assert dev.fiji_path() == "/explicit/fiji"


def test_require_cloud_fails_when_a_cloud_service_is_not_configured(monkeypatch, capsys):
    import argparse

    import dev
    import pytest

    for name in ("CYTELLECT_CELLPOSE_REMOTE_URL", "CYTELLECT_CELLPOSE_REMOTE_TOKEN", "CYTELLECT_MODAL_PROXY_KEY",
                 "CYTELLECT_MODAL_PROXY_SECRET", "CYTELLECT_PROPOSAL_URL", "CYTELLECT_PROPOSAL_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(dev, "tool_version", lambda argv: "")  # no tools, so every run exits on them
    for required, state in ((False, "[--]"), (True, "[NG]")):
        with pytest.raises(SystemExit):
            dev.doctor(argparse.Namespace(live=False, require_cloud=required))
        lines = capsys.readouterr().out.splitlines()
        assert f"{state} Cloud GPU (Cellpose): not configured; Cellpose needs this or a CPU runtime (`setup --cellpose`)" in lines
        assert any(line.startswith(f"{state} Analysis proposals (LLM)") for line in lines)


def test_doctor_asks_the_figure_code_for_the_japanese_font(monkeypatch, capsys):
    """Any Japanese font is not enough: only a face the figures select counts (base images carry others)."""
    import argparse

    import dev
    import pytest

    if not sys.platform.startswith("linux"):
        pytest.skip("doctor checks the figure font on Linux")
    calls = []

    def version(argv):
        calls.append(argv)
        return "Noto Sans CJK JP" if "japanese_font" in " ".join(argv) and found else ""

    monkeypatch.setattr(dev, "tool_version", version)
    for found, line in ((True, "[ok] Japanese figure font: Noto Sans CJK JP"),
                        (False, "[--] Japanese figure font: installed on first use")):
        with pytest.raises(SystemExit):
            dev.doctor(argparse.Namespace(live=False, require_cloud=False))
        assert any(output.startswith(line) for output in capsys.readouterr().out.splitlines())
    assert not any(argv[0] == "fc-list" for argv in calls)


def test_stop_also_ends_descendants_that_outlive_their_leader():
    import os
    import subprocess
    import time

    import dev
    import pytest

    if not sys.platform.startswith("linux"):
        pytest.skip("process groups and /proc")

    def alive(pid: int) -> bool:
        # A process that exits between opening and reading its stat file answers ESRCH (ProcessLookupError).
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            return False
        return state != "Z"

    child = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(flush=True); time.sleep(60)"
    leader = (f"import subprocess, sys; c = subprocess.Popen([sys.executable, '-c', {child!r}], stdout=subprocess.PIPE); "
              "c.stdout.readline(); print(c.pid, flush=True); c.wait()")
    process = subprocess.Popen([sys.executable, "-c", leader], stdout=subprocess.PIPE, text=True, start_new_session=True)
    descendant = int(process.stdout.readline())
    try:
        dev.stop([process], grace=1)
        assert process.returncode is not None
        deadline = time.monotonic() + 5
        while alive(descendant) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(descendant)
    finally:
        if alive(descendant):
            with contextlib.suppress(ProcessLookupError):
                os.kill(descendant, 9)


def test_cloud_setup_installs_the_versions_the_repository_pins():
    import re

    import dev

    pins = dev.pinned_versions()
    setup = (ROOT / "scripts/linux_setup.sh").read_text()
    assert re.search(r"^node_version=(\d+)\.", setup, re.M).group(1) == pins["node"]
    assert re.search(r"^uv_version=(\S+)", setup, re.M).group(1) == pins["uv"]
    assert "packageManager" in setup  # pnpm comes from package.json, not a second copy


def test_owner_checks_report_each_account_without_printing_credentials(monkeypatch, tmp_path):
    """`doctor --owner` only reads: the owner's accounts, the Modal deploy evidence and the pinned CLIs."""
    import dev

    class Services(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            accepted = self.headers.get("Authorization") == "Bearer cf-secret-value"
            status, body = {"/cf": (200 if accepted else 403, {"success": accepted, "result": {"status": "active"}}),
                            "/hf": (401, {"error": "Invalid credentials"}),
                            "/vercel": (403, {"error": {"code": "forbidden"}})}[self.path]
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    server, base = serve_once(Services)
    try:
        monkeypatch.setattr(dev, "CLOUDFLARE_VERIFY_URL", base + "/cf")
        monkeypatch.setattr(dev, "HUGGING_FACE_WHOAMI_URL", base + "/hf")
        monkeypatch.setattr(dev, "VERCEL_USER_URL", base + "/vercel")
        monkeypatch.setenv("HF_HOME", str(tmp_path))
        monkeypatch.delenv("HF_TOKEN", raising=False)
        monkeypatch.delenv("VERCEL_TOKEN", raising=False)
        pins = dev.owner_tool_pins()
        monkeypatch.setattr(dev, "tool_version", lambda argv: {
            "vercel": pins["vercel"],
            "hf": pins["huggingface_hub"] if argv[2:] == ("--format", "quiet") else "✓ hf version"}.get(argv[0], ""))

        def github(login):
            return lambda path: {"user": {"login": login}, f"repos/{dev.REPOSITORY}": {"permissions": {"admin": True}},
                                 }.get(path, {"workflow_runs": [{"created_at": "2026-10-29T03:52:17Z"}]}
                                       if "workflows" in path else None)

        monkeypatch.setattr(dev, "github_api", github(dev.OWNER))
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf-secret-value")
        states = {name: state for state, name, _ in dev.owner_checks()}
        assert states == {"GitHub (owner)": "ok", "Modal deploy (GitHub Actions)": "--",
                          "Cloudflare (proposal Worker)": "ok", "Hugging Face": "--", "Vercel": "--",
                          "Vercel CLI": "ok", "Hugging Face CLI": "ok"}

        # The deploy token belongs to the main-only environment; a repository-wide copy is reported.
        token = {"secrets": [{"name": "MODAL_TOKEN_ID"}, {"name": "MODAL_TOKEN_SECRET"}]}
        for environment, repository_wide, expected in ((token, {"secrets": []}, "ok"), (token, token, "NG"),
                                                       (None, token, "NG"), (None, {"secrets": []}, "NG"), (token, None, "--")):
            listed = {f"repos/{dev.REPOSITORY}/environments/modal-deploy/secrets": environment,
                      f"repos/{dev.REPOSITORY}/actions/secrets": repository_wide}
            monkeypatch.setattr(dev, "github_api", lambda path, listed=listed: listed[path] if path in listed else github(dev.OWNER)(path))
            assert {name: state for state, name, _ in dev.owner_checks()}["Modal deploy (GitHub Actions)"] == expected

        monkeypatch.setattr(dev, "github_api", github("someone-else"))
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "wrong-value")
        results = dev.owner_checks()
        states = {name: state for state, name, _ in results}
        assert states["GitHub (owner)"] == "NG" and states["Cloudflare (proposal Worker)"] == "NG"
        assert "wrong-value" not in repr(results) and "cf-secret-value" not in repr(results)

        # A token configured here and refused (expired or revoked) is broken, not absent (Codex review on #224).
        monkeypatch.setenv("HF_TOKEN", "hf_expired")
        monkeypatch.setenv("VERCEL_TOKEN", "revoked")
        results = dev.owner_checks()
        states = {name: state for state, name, _ in results}
        assert states["Hugging Face"] == "NG" and states["Vercel"] == "NG"
        assert "hf_expired" not in repr(results) and "revoked" not in repr(results)
    finally:
        server.shutdown()


def test_doctor_rejects_a_key_file_other_users_can_read(monkeypatch, capsys, tmp_path):
    import argparse

    import dev
    import pytest

    if sys.platform.startswith("win"):
        pytest.skip("POSIX file modes")
    key_file = tmp_path / "dev.env"
    key_file.write_text("CYTELLECT_PROPOSAL_TOKEN=x\n")
    monkeypatch.setattr(dev, "KEY_FILE", key_file)
    monkeypatch.setattr(dev, "tool_version", lambda argv: "")
    for mode, line in ((0o644, "[NG] Key file: other users can read it"), (0o600, "[ok] Key file: readable only by you")):
        key_file.chmod(mode)
        with pytest.raises(SystemExit):
            dev.doctor(argparse.Namespace(live=False, require_cloud=False))
        output = capsys.readouterr().out
        assert any(entry.startswith(line) for entry in output.splitlines())
        assert "CYTELLECT_PROPOSAL_TOKEN=x" not in output


def test_fiji_and_the_figure_font_are_installed_on_first_use(monkeypatch, tmp_path):
    """The base setup leaves Fiji and the font out; `serve`, `check` and `e2e` install them once, when needed."""
    import dev
    import pytest

    commands = []
    monkeypatch.setattr(dev, "run", lambda argv, env=None: commands.append(argv))
    monkeypatch.delenv("CYTELLECT_FIJI_EXECUTABLE", raising=False)
    monkeypatch.setattr(dev, "DEV_RUNTIME", tmp_path)
    assert dev.ensure_fiji() == str(tmp_path / "fiji")
    assert commands == [("uv", "run", "python", "scripts/fiji_setup.py", str(tmp_path / "fiji"))]
    (tmp_path / "fiji").mkdir()
    commands.clear()
    dev.ensure_fiji()
    assert commands == []  # already there: nothing is downloaded again
    monkeypatch.setenv("CYTELLECT_FIJI_EXECUTABLE", str(dev.ROOT / "fiji"))
    with pytest.raises(SystemExit, match="outside the checkout"):
        dev.ensure_fiji()

    if sys.platform.startswith("linux"):
        fonts = iter(["", "Noto Sans CJK JP"])
        monkeypatch.setattr(dev, "figure_font", lambda: next(fonts))
        dev.ensure_figure_font()
        assert commands == [("bash", "scripts/install_figure_font.sh")]


def test_changed_areas_follow_the_pull_request_ci_rules():
    import dev

    assert dev.changed_areas([]) == frozenset()
    assert dev.changed_areas(["docs/methods.md", ".claude/skills/cytellect-verify/SKILL.md"]) == frozenset()
    assert dev.changed_areas(["services/proposal-worker/src/index.ts"]) == {"web"}


def _check(dev, **given):
    import argparse

    dev.check(argparse.Namespace(**{"areas": [], "changed": False, "related": False, "base": "origin/main",
                                    "fiji": False, **given}))


def test_check_changed_runs_only_the_selected_local_areas(monkeypatch, capsys):
    import dev
    import pytest

    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(dev, "run", lambda argv, env=None, **_: calls.append(tuple(argv)))
    monkeypatch.setattr(dev, "ensure_figure_font", lambda: None)

    monkeypatch.setattr(dev, "changed_paths", lambda base: ["docs/methods.md"])
    _check(dev, changed=True)
    assert calls == list(dev.DOC_CHECKS)

    calls.clear()
    monkeypatch.setattr(dev, "changed_paths", lambda base: ["scripts/ci_changes.py"])
    _check(dev, changed=True)
    assert calls == list(dev.CHECKS["python"])  # the python area already runs the document checks
    output = capsys.readouterr().out
    assert "Left to pull-request CI: fiji\n" in output and "Left to CI on main, after merge: windows" in output

    # A web change with a document: the web job has no document check, so it is added.
    calls.clear()
    monkeypatch.setattr(dev, "changed_paths", lambda base: ["services/proposal-worker/src/index.ts", "docs/methods.md"])
    _check(dev, changed=True)
    assert calls == [*dev.CHECKS["web"], *dev.DOC_CHECKS]

    calls.clear()
    monkeypatch.setattr(dev, "changed_paths", lambda base: ["apps/web/src/components/PublicLanding.tsx"])
    _check(dev, changed=True)
    assert calls == [*dev.LP_CHECKS, *dev.DOC_CHECKS]
    assert "Local areas: lp (without its browser tests)" in capsys.readouterr().out

    calls.clear()
    monkeypatch.setattr(dev, "ensure_fiji", lambda: "")
    monkeypatch.setattr(dev, "changed_paths", lambda base: ["docs/methods.md"])
    _check(dev, changed=True, fiji=True)
    assert calls == [*dev.DOC_CHECKS, dev.FIJI_CHECK]

    for conflicting in ({"areas": ["web"], "changed": True}, {"changed": True, "related": True},
                        {"areas": ["web"], "related": True}):
        with pytest.raises(SystemExit):
            _check(dev, **conflicting)


def test_the_base_ref_reaches_both_the_file_list_and_the_area_rules(monkeypatch, capsys):
    import argparse

    import dev

    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(dev, "changed_paths", lambda base: seen.append(("paths", base)) or ["docs/methods.md"])
    monkeypatch.setattr(dev, "changed_areas", lambda paths, base="origin/main": seen.append(("areas", base)) or frozenset())
    monkeypatch.setattr(dev, "related_tests", lambda root, paths: [])
    monkeypatch.setattr(dev, "run", lambda argv, env=None, **_: None)
    dev.changed(argparse.Namespace(base="origin/release"))
    _check(dev, changed=True, base="origin/release")
    _check(dev, related=True, base="origin/release")
    assert seen == [("paths", "origin/release"), ("areas", "origin/release")] * 3
    assert "Related Python tests: 0" in capsys.readouterr().out


def test_related_checks_are_lint_types_related_tests_contracts_and_documents():
    import dev

    python = dev.related_commands(["packages/analysis/src/cytellect_analysis/statistics.py"],
                                  frozenset({"python", "web", "fiji", "windows"}), ["tests/test_statistics.py"])
    assert python == [dev.RUFF, dev.MYPY, ("uv", "run", "pytest", "tests/test_statistics.py", "-m", "not fiji"),
                      *dev.CONTRACT_CHECKS, *dev.DOC_CHECKS]
    # A script is outside the type check; no related test means no pytest run.
    assert dev.related_commands(["scripts/dev.py"], frozenset({"python", "fiji", "windows"}), []) == [
        dev.RUFF, *dev.DOC_CHECKS]
    # The test configuration changed: the whole suite.
    assert dev.PYTEST in dev.related_commands(["tests/conftest.py"], frozenset({"python"}), None)
    web = dev.related_commands(["apps/web/src/lib/api.ts", "services/proposal-worker/src/access.ts"],
                               frozenset({"web", "fiji"}), [])
    assert web == [
        dev.WEB_CHECK,
        ("pnpm", "--filter", "@cytellect/web", "exec", "vitest", "related", "--run", "--passWithNoTests", "src/lib/api.ts"),
        ("pnpm", "--filter", "@cytellect/proposal-worker", "exec", "vitest", "related", "--run", "--passWithNoTests",
         "src/access.ts"),
        dev.WORKER_CHECK, *dev.DOC_CHECKS]
    assert dev.related_commands(["services/app-worker/src/route.ts"], frozenset({"web"}), []) == [
        ("pnpm", "--filter", "@cytellect/app-worker", "exec", "vitest", "related", "--run", "--passWithNoTests",
         "src/route.ts"),
        dev.ENTRY_CHECK, *dev.DOC_CHECKS]
    assert dev.related_commands(["docs/methods.md"], frozenset(), []) == list(dev.DOC_CHECKS)


def test_check_related_runs_the_short_loop_and_names_what_ci_keeps(monkeypatch, capsys):
    import dev

    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(dev, "run", lambda argv, env=None, **_: calls.append(tuple(argv)))
    monkeypatch.setattr(dev, "changed_paths", lambda base: ["scripts/ci_changes.py"])
    monkeypatch.setattr(dev, "related_tests", lambda root, paths: ["tests/test_ci_changes.py"])
    _check(dev, related=True)
    assert calls == [dev.RUFF, ("uv", "run", "pytest", "tests/test_ci_changes.py", "-m", "not fiji"), *dev.DOC_CHECKS]
    output = capsys.readouterr().out
    assert "Related Python tests: 1" in output
    assert "Left to pull-request CI: the full suites of python, fiji\n" in output
    assert "Left to CI on main, after merge: windows" in output


def test_related_tests_that_all_need_fiji_are_not_a_failure(monkeypatch):
    import dev
    import pytest

    accepted: list[tuple[int, ...]] = []
    monkeypatch.setattr(dev, "run", lambda argv, env=None, ok=(0,): accepted.append(ok))
    monkeypatch.setattr(dev, "changed_paths", lambda base: ["engines/fiji/CytellectEngine.java"])
    monkeypatch.setattr(dev, "related_tests", lambda root, paths: ["tests/test_fiji_engine.py"])
    _check(dev, related=True)
    assert accepted == [(0,), (0, 5), (0,), (0,), (0,)]  # lint, the related tests, then the three always-run checks
    with pytest.raises(SystemExit, match="--base needs"):
        _check(dev, base="origin/release")


def test_public_inputs_offers_only_registered_datasets(monkeypatch, tmp_path, capsys):
    import argparse

    import dev
    import pytest

    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(dev, "run", lambda argv, env=None, **_: calls.append(tuple(argv)))
    with pytest.raises(SystemExit, match="Unknown dataset: private"):
        dev.public_inputs(argparse.Namespace(datasets=["private"], out=tmp_path))
    dev.public_inputs(argparse.Namespace(datasets=["bbbc013"], out=tmp_path))
    assert calls == []  # already in the checkout
    assert str(dev.ROOT / "fixtures/public/bbbc013") in capsys.readouterr().out
    dev.public_inputs(argparse.Namespace(datasets=[], out=tmp_path))
    assert [argv[3] for argv in calls] == ["scripts/public_bbbc007.py", "scripts/prepare_workspace_bbbc007.py",
                                           "scripts/check_workspace_inputs.py"]
    calls.clear()
    dev.public_inputs(argparse.Namespace(datasets=["jump-plk1", "nucleolar"], out=tmp_path))
    assert [argv[3] for argv in calls] == ["scripts/public_jump_plk1.py", "scripts/public_nucleolar.py"]
    assert all((dev.ROOT / argv[3]).is_file() for argv in calls)


def test_documents_can_check_the_commands_they_name():
    import dev

    options = dev.command_options()
    assert {"--related", "--changed", "--base", "--fiji"} <= options["check"]
    assert "--base" in options["changed"] and "public-inputs" in options


def test_a_documentation_only_registry_edit_selects_no_area(monkeypatch, tmp_path):
    import json

    import dev

    old = {"fixtures/public/a.tif": {"sha256": "1"}}
    new = {**old, "docs/figure.png": {"sha256": "2"}}
    (tmp_path / "fixtures/public").mkdir(parents=True)
    (tmp_path / dev.REGISTRY).write_text(json.dumps(new), encoding="utf-8")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "_registry_at", lambda revision: old)
    assert dev.changed_areas([dev.REGISTRY, "docs/figure.png"]) == frozenset()
    (tmp_path / dev.REGISTRY).write_text(json.dumps({**new, "fixtures/public/b.tif": {"sha256": "3"}}), encoding="utf-8")
    assert dev.changed_areas([dev.REGISTRY]) != frozenset()
