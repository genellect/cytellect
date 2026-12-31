"""Local bootstrap threat boundaries and real launcher/worker lifecycle."""
import errno
import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import venv
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace

import httpx
import psutil
import pytest
from cytellect_analysis.options import fast
from cytellect_api import local as local_module
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import sessions
from cytellect_api.local import WorkerSupervisor, bind_loopback, create_local_app, runtime_lock
from cytellect_api.local_worker import parent_alive
from fastapi.testclient import TestClient

ORIGIN = "http://127.0.0.1:8765"
HEADERS = {"Origin": ORIGIN, "X-Cytellect-Request": "1", "Sec-Fetch-Site": "same-origin"}


def local(tmp_path):
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_text("<h1>public static shell</h1>", encoding="utf-8")
    settings = Settings(tmp_path / "private", app_origin=ORIGIN, secure_cookies=False)
    app = create_local_app(settings, web, 8765)
    client = TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 45000))
    return client, app, settings, web


def test_local_bootstrap_cookie_only_and_owner_survives_relaunch(tmp_path):
    client, app, settings, web = local(tmp_path)
    before = client.get("/v1/local/setup")
    assert before.json() == {"mode": "local", "ready": True, "fiji_configured": False,
                             "retention_mode": "ttl", "retention_hours": 24, "version": None}
    assert not app.state.store.rows(sessions)  # GET cannot authenticate.
    assert client.get("/v1/workspaces").status_code == 401
    response = client.post("/v1/local/session", headers=HEADERS)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" not in cookie
    token = client.cookies.get(settings.cookie_name)
    assert token not in response.text and token not in (settings.data_dir / "local-owner").read_text()
    assert app.state.store.rows(sessions)[0]["digest"] != token
    created = client.post("/v1/workspaces", json={"title": "synthetic local"}, headers=HEADERS).json()
    assert client.post("/v1/local/session", headers=HEADERS).status_code == 200
    assert len(app.state.store.rows(sessions)) == 1  # Repeated readiness does not mint sessions.
    fresh = TestClient(create_local_app(settings, web, 8765), base_url=ORIGIN, client=("127.0.0.1", 45001))
    fresh.post("/v1/local/session", headers=HEADERS)
    assert fresh.get("/v1/workspaces").json()[0]["id"] == created["id"]
    assert client.get("/").headers["cross-origin-opener-policy"] == "same-origin"
    assert "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]
    assert "connect-src 'self'" in client.get("/").headers["content-security-policy"]
    assert "form-action 'self'" in client.get("/").headers["content-security-policy"]
    # Data routes keep the API's own policy: a result file opened directly runs no script.
    api_policy = client.get("/v1/local/setup").headers["content-security-policy"]
    assert "default-src 'none'" in api_policy and "script-src" not in api_policy


@pytest.mark.parametrize(("paths", "one_request"), [("", False), (",", False), ("measurement", False), ("corrections", True)])
def test_the_session_says_whether_a_correction_is_one_request(paths, one_request, tmp_path, monkeypatch):
    """The screen sends corrections as before unless it is told so (K13-3)."""
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
    client, _, _, _ = local(tmp_path)
    assert client.post("/v1/local/session", headers=HEADERS).json()["corrections"] is one_request
    assert [client.get(path).json()["corrections"] for path in ("/v1/session", "/v1/local/session")] == [one_request, one_request]



def test_a_session_revoked_at_launcher_stop_is_refused_until_bootstrapped_again(tmp_path):
    """The tab that started an in-app update keeps a revoked cookie; POST /v1/local/session renews it."""
    client, app, settings, web = local(tmp_path)
    client.post("/v1/local/session", headers=HEADERS)
    created = client.post("/v1/workspaces", json={"title": "synthetic local"}, headers=HEADERS).json()
    local_module.revoke_local_sessions(app, settings)
    successor = TestClient(create_local_app(settings, web, 8765), base_url=ORIGIN, client=("127.0.0.1", 45002))
    successor.cookies.update(client.cookies)  # the same browser, now talking to the new version
    assert successor.get("/v1/app/update").status_code == 401
    assert successor.get("/v1/workspaces").status_code == 401
    assert successor.post("/v1/local/session", headers=HEADERS).status_code == 200
    assert successor.get("/v1/app/update").status_code == 200
    assert successor.get("/v1/workspaces").json()[0]["id"] == created["id"]


def test_the_opening_session_check_answers_200_and_never_mints_a_session(tmp_path):
    """GET /v1/local/session is the workspace's first request; a 401 there would be a console error."""
    client, app, settings, web = local(tmp_path)
    probe = client.get("/v1/local/session")
    assert probe.status_code == 200
    assert probe.json() == {"authenticated": False, "mode": "local", "retention_mode": "ttl",
                            "retention_hours": 24, "corrections": fast("corrections")}
    assert not app.state.store.rows(sessions) and not client.cookies
    client.post("/v1/local/session", headers=HEADERS)
    assert client.get("/v1/local/session").json()["authenticated"] is True
    local_module.revoke_local_sessions(app, settings)  # a relaunch
    assert client.get("/v1/local/session").json()["authenticated"] is False
    remote = TestClient(app, base_url=ORIGIN, client=("192.0.2.1", 1000))
    assert remote.get("/v1/local/session").status_code == 403


def test_an_invitation_session_is_not_the_pc_owner_for_the_cloud_account(tmp_path):
    """Why local acceptance opens the PC's own session: an invitation is another owner, and the
    cloud-account routes, which use this PC's device sign-in, answer it with 401."""
    client, app, _, _ = local(tmp_path)
    token = app.state.store.invite(3600)
    assert client.post("/v1/invitations/redeem", json={"token": token}, headers=HEADERS).status_code == 200
    assert client.get("/v1/local/session").json()["authenticated"] is True  # the same answer as GET /v1/session
    assert client.get("/v1/account").status_code == 401
    client.post("/v1/local/session", headers=HEADERS)
    assert client.get("/v1/account").status_code == 200


def test_the_release_tests_of_the_installed_app_never_sign_in_by_invitation():
    """The screen answers such a 401 with the PC owner's own session (apps/web/src/lib/api.ts), after which the invited
    person's workspace is not found. Whether that happens depends on the order of the answers, so a test may pass."""
    root = Path(__file__).resolve().parents[1]
    names = set(re.findall(r"tests/[a-z0-9-]+\.spec\.ts", (root / ".github/workflows/local-release.yml").read_text(encoding="utf-8")))
    assert "tests/workspace-comparison-real.spec.ts" in names
    assert [name for name in sorted(names) if "/v1/invitations" in (root / "apps/web" / name).read_text(encoding="utf-8")] == []


@pytest.mark.parametrize("headers", [
    {}, {"Origin": ORIGIN}, {"X-Cytellect-Request": "1"},
    {**HEADERS, "Origin": "https://attacker.example"},
    {**HEADERS, "Origin": "null"}, {**HEADERS, "Sec-Fetch-Site": "cross-site"},
    {**HEADERS, "Sec-Fetch-Site": "same-site"}, {**HEADERS, "Sec-Fetch-Site": "none"},
    {**HEADERS, "Host": "attacker.example:8765"}, {**HEADERS, "Host": "localhost:8765"},
    {**HEADERS, "Host": "127.0.0.1:8766"}, {**HEADERS, "X-Forwarded-Host": "127.0.0.1:8765"},
])
def test_local_bootstrap_rejects_cross_origin_dns_rebinding_and_forms(tmp_path, headers):
    client, app, _, _ = local(tmp_path)
    assert client.post("/v1/local/session", headers=headers).status_code == 403
    assert not app.state.store.rows(sessions)
    assert not client.cookies


def test_local_cannot_be_used_through_remote_peer_or_cross_site_download(tmp_path):
    client, app, _, _ = local(tmp_path)
    remote = TestClient(app, base_url=ORIGIN, client=("192.0.2.1", 1000))
    assert remote.get("/v1/local/setup").status_code == 403
    assert client.options("/v1/local/session", headers={"Origin": "https://attacker.example",
        "Access-Control-Request-Method": "POST"}).status_code == 403
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_cloud_app_has_no_local_auth_route_and_local_config_fails_closed(tmp_path):
    _, _, settings, web = local(tmp_path)
    cloud = TestClient(create_app(settings), base_url=ORIGIN)
    assert cloud.post("/v1/local/session", headers=HEADERS).status_code == 404
    with pytest.raises(ValueError, match="local_settings_invalid"):
        create_local_app(replace(settings, app_origin="http://0.0.0.0:8765"), web, 8765)
    with pytest.raises(ValueError, match="local_settings_invalid"):
        create_local_app(replace(settings, secure_cookies=True), web, 8765)


def test_runtime_lock_and_port_are_exclusive_and_release(tmp_path):
    with runtime_lock(tmp_path):
        with pytest.raises(ValueError, match="local_runtime_already_in_use"):
            with runtime_lock(tmp_path):
                pytest.fail("double launcher admitted")
    with runtime_lock(tmp_path):
        pass
    with bind_loopback(0) as sock:
        port = sock.getsockname()[1]
        assert sock.getsockname()[0] == "127.0.0.1"
        with pytest.raises(OSError):
            bind_loopback(port)
    assert parent_alive(os.getpid(), psutil.Process().create_time())
    assert not parent_alive(os.getpid(), psutil.Process().create_time() - 1)


def test_runtime_lock_does_not_relabel_failures_inside_owned_runtime(tmp_path):
    failure = OSError(errno.EADDRINUSE, "synthetic private port detail")
    with pytest.raises(OSError) as caught:
        with runtime_lock(tmp_path):
            raise failure
    assert caught.value is failure
    with runtime_lock(tmp_path):
        pass  # The owned lock is still released after a protected-body failure.


@pytest.mark.parametrize("dont_write,inherited,expected", [
    (False, None, None), (False, "0", "0"), (True, None, "1"), (True, "0", "1"),
])
def test_worker_bytecode_policy_is_only_overridden_for_no_bytecode_parent(
    tmp_path, monkeypatch, dont_write, inherited, expected,
):
    monkeypatch.setattr(sys, "dont_write_bytecode", dont_write)
    if inherited is None:
        monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    else:
        monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", inherited)
    monkeypatch.setenv("CYTELLECT_DATABASE_URL", "postgresql+psycopg://another-database.invalid/")
    monkeypatch.setenv("CYTELLECT_RUNTIME", "cloud")
    monkeypatch.setenv("CYTELLECT_ENVIRONMENT", "production")
    launched = []

    def fake_process(pid=None):
        return SimpleNamespace(pid=123 if pid is None else pid, create_time=lambda: 4.0, parents=lambda: [])

    def fake_popen(args, **kwargs):
        launched.append((args, kwargs))
        return SimpleNamespace(pid=456, stdout=io.BytesIO(b"456 4.0\n"))

    monkeypatch.setattr(local_module.psutil, "Process", fake_process)
    monkeypatch.setattr(local_module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(local_module, "process_alive", lambda identity: identity == (456, 4.0))
    supervisor = WorkerSupervisor(Settings(tmp_path / "private"), lambda: None)
    supervisor._spawn()  # Real supervisor handshake, synthetic pipe, no child is launched.
    assert supervisor.worker_identity == (456, 4.0)
    assert len(launched) == 1
    args, options = launched[0]
    assert args == [sys.executable, *(["-B"] if dont_write else []), "-m", "cytellect_api.local_worker", "123", "4.0"]
    assert options["env"].get("PYTHONDONTWRITEBYTECODE") == expected
    # The worker uses the database of the launcher that starts it, and is of a PC as well, whatever this computer has set.
    with monkeypatch.context() as patch:
        patch.setattr(os, "environ", options["env"])
        settings = Settings.from_env()
    assert (settings.database_url, settings.runtime, settings.environment) == ("", "local", "")
    assert os.environ.get("PYTHONDONTWRITEBYTECODE") == inherited


@pytest.mark.parametrize("automatic", [False, True])
def test_gui_browser_is_disabled_until_ready_and_again_during_stop(monkeypatch, automatic):
    """Exercise the actual GUI callbacks without a native window, server or port."""
    server = SimpleNamespace(started=False, should_exit=False)
    buttons = {}
    calls: list[str] = []
    statuses = []
    scheduled = []
    state = {"alive": False, "destroyed": False, "joined": False}

    class Widget:
        def __init__(self, *_args, **kwargs):
            self.options = kwargs
            if "command" in kwargs:
                buttons[kwargs["text"]] = self

        def pack(self, **_kwargs):
            pass

        def configure(self, **kwargs):
            self.options.update(kwargs)

    class Status:
        def __init__(self, value):
            statuses.append(value)

        def set(self, value):
            statuses.append(value)

    class Window:
        def title(self, _value): pass
        def geometry(self, _value): pass
        def resizable(self, *_values): pass
        def option_add(self, *_values): pass
        def protocol(self, *_values): pass
        def after(self, _delay, callback): scheduled.append(callback)
        def destroy(self): state["destroyed"] = True

        def mainloop(self):
            button = buttons["作業画面を開く"]
            assert statuses[0] == "起動の準備中…"
            assert button.options["state"] == "disabled"
            button.options["command"]()
            assert not calls
            scheduled.pop(0)()
            assert button.options["state"] == "disabled"
            server.started = True
            scheduled.pop(0)()
            assert button.options["state"] == "normal"
            ready = local_module.running_status(ORIGIN)
            assert statuses[-1] == ("作業画面を開いています…" if automatic else ready)
            assert calls == ([ORIGIN] if automatic else [])
            for _ in range(20):
                scheduled.pop(0)()
            assert statuses[-1] == ready and ready.startswith("稼働中 · " + ORIGIN)
            assert "「作業画面を開く」" in ready
            assert calls == ([ORIGIN] if automatic else [])  # No repeated auto-open.
            button.options["command"]()
            assert calls == [ORIGIN] * (2 if automatic else 1)
            buttons["停止して閉じる"].options["command"]()
            assert server.should_exit and statuses[-1] == "停止中…"
            assert button.options["state"] == "disabled"
            button.options["command"]()
            assert calls == [ORIGIN] * (2 if automatic else 1)
            scheduled.pop(0)()
            assert button.options["state"] == "disabled"
            state["alive"] = False
            scheduled.pop(0)()
            assert state["destroyed"]

    class Thread:
        def __init__(self, **_kwargs): pass
        def start(self): state["alive"] = True
        def is_alive(self): return state["alive"]
        def join(self): state["joined"] = True

    tk = ModuleType("tkinter")
    monkeypatch.setattr(tk, "Tk", Window, raising=False)
    monkeypatch.setattr(tk, "StringVar", Status, raising=False)
    monkeypatch.setattr(tk, "ttk", SimpleNamespace(Frame=Widget, Label=Widget, Button=Widget), raising=False)
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setattr(local_module.threading, "Thread", Thread)
    monkeypatch.setattr(local_module.webbrowser, "open", calls.append)
    local_module._gui(server, ORIGIN, lambda: pytest.fail("test must not start a server"), automatic)
    assert server.should_exit and state["joined"]


@pytest.mark.parametrize("failure,expected", [
    (ValueError("local_runtime_already_in_use"), "Cytellectは既に起動しています"),
    (OSError(errno.EADDRINUSE, "private synthetic path"), "接続先（ポート）が使用中"),
    (PermissionError(errno.EACCES, "private synthetic path"), "開き直しても続く場合"),
    (RuntimeError("private synthetic path"), "開き直しても続く場合"),
])
def test_gui_failures_use_fixed_japanese_categories_without_exception_details(tmp_path, monkeypatch, failure, expected):
    messages = []

    def fail(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(local_module, "run_local", fail)
    monkeypatch.setattr(local_module, "installed_source_revision", lambda: None)
    monkeypatch.setattr(local_module, "_open_running_workspace", lambda origin: False)
    monkeypatch.setattr(local_module, "_report_startup_error", lambda text, gui, **_: messages.append((text, gui)))
    arguments = ["--data-dir", str(tmp_path / "data"), "--web-dir", str(tmp_path / "web"),
                 "--fiji", str(tmp_path)]
    with pytest.raises(SystemExit) as stopped:
        local_module.main([*arguments, "--gui"])
    assert stopped.value.code == 1
    assert len(messages) == 1 and messages[0][1] is True and expected in messages[0][0]
    assert "private" not in messages[0][0] and str(tmp_path) not in messages[0][0]
    with pytest.raises(SystemExit) as stopped:
        local_module.main(arguments)
    assert stopped.value.code == 1
    assert messages[-1] == (
        "Cytellect could not start or stopped. Check the local port, installation and runtime directory.", False,
    )


def test_gui_invalid_installation_uses_fixed_japanese_message(tmp_path, monkeypatch):
    messages = []
    monkeypatch.setattr(local_module, "_report_startup_error", lambda text, gui, **_: messages.append((text, gui)))
    with pytest.raises(SystemExit) as stopped:
        local_module.main(["--gui", "--fiji", str(tmp_path / "missing")])
    assert stopped.value.code == 2
    assert messages == [("Cytellectの準備が完了していません。インストーラーをもう一度開いてください（データは保たれます）。", True)]


def test_gui_recognizes_windows_port_error_code_without_reading_its_message():
    failure = OSError("synthetic private connection detail")
    setattr(failure, "winerror", 10048)
    message = local_module._gui_failure_message(failure)
    assert message.startswith("接続先（ポート）が使用中") and "private" not in message
    assert "「再試行」" in message


@pytest.mark.parametrize("failure", [OSError(errno.EADDRINUSE, "private"), RuntimeError("private")])
def test_last_gui_failure_names_a_next_step_without_a_retry_button(tmp_path, monkeypatch, failure):
    """The third failed start shows only OK, so its message must not ask for 「再試行」."""
    shown = []

    def fail(*_args, **_kwargs):
        raise failure

    def report(text, gui, *, retry=False, information=False):
        shown.append((text, retry))
        return retry

    monkeypatch.setattr(local_module, "run_local", fail)
    monkeypatch.setattr(local_module, "installed_source_revision", lambda: None)
    monkeypatch.setattr(local_module, "_report_startup_error", report)
    with pytest.raises(SystemExit):
        local_module.main(["--data-dir", str(tmp_path / "data"), "--web-dir", str(tmp_path / "web"),
                           "--fiji", str(tmp_path), "--gui"])
    assert [retry for _, retry in shown] == [True, True, False]
    assert all("「再試行」" in text for text, _ in shown[:2])
    assert "「再試行」" not in shown[-1][0] and "PCを再起動してから" in shown[-1][0]


def test_gui_failure_offers_retry_and_starts_again_when_chosen(tmp_path, monkeypatch):
    """Port-in-use and start failures show the reason and a retry (R: 初回起動)."""
    attempts, prompts = [], []

    def fail_then_run(*_args, **_kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError(errno.EADDRINUSE, "private synthetic path")

    def report(text, gui, *, retry=False, information=False):
        prompts.append((retry, information))
        return retry

    monkeypatch.setattr(local_module, "run_local", fail_then_run)
    monkeypatch.setattr(local_module, "installed_source_revision", lambda: None)
    monkeypatch.setattr(local_module, "_report_startup_error", report)
    local_module.main(["--data-dir", str(tmp_path / "data"), "--web-dir", str(tmp_path / "web"),
                       "--fiji", str(tmp_path), "--gui"])
    assert len(attempts) == 2 and prompts == [(True, False)]


def test_second_launch_opens_the_running_workspace(tmp_path, monkeypatch):
    """A second launch says that Cytellect is running and opens its workspace (I5)."""
    shown, opened = [], []

    def busy(*_args, **_kwargs):
        raise ValueError("local_runtime_already_in_use")

    monkeypatch.setattr(local_module, "run_local", busy)
    monkeypatch.setattr(local_module, "installed_source_revision", lambda: None)
    monkeypatch.setattr(local_module, "_open_running_workspace", lambda origin: opened.append(origin) or True)
    monkeypatch.setattr(local_module, "_report_startup_error",
                        lambda text, gui, **options: shown.append((text, options)) or False)
    with pytest.raises(SystemExit):
        local_module.main(["--data-dir", str(tmp_path / "data"), "--web-dir", str(tmp_path / "web"),
                           "--fiji", str(tmp_path), "--gui"])
    assert opened == [ORIGIN]
    assert shown == [("Cytellectは既に起動しています。作業画面をブラウザで開きました。", {"information": True})]


def windows_redirector(tmp_path):
    """Unlike uv hardlinks, a stdlib Windows venv really redirects to base Python."""
    root = tmp_path / "redirector"
    venv.EnvBuilder(with_pip=False).create(root)
    # No installation/download: use the running test's already-locked packages.
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(str(Path(p).resolve()) for p in sys.path if p)
    return root / "Scripts" / "python.exe", env


@pytest.mark.parametrize("use_redirector", [False, pytest.param(True, marks=pytest.mark.skipif(
    sys.platform != "win32", reason="Windows executable redirector process chain"))])
def test_launcher_terminated_abruptly_does_not_leave_worker(tmp_path, use_redirector):
    # This is a lifecycle test without image processing; a directory stand-in is
    # sufficient. Actual pinned Fiji execution has separate integration tests.
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("local shell", encoding="utf-8")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    executable, env = windows_redirector(tmp_path) if use_redirector else (sys.executable, os.environ.copy())
    said = tmp_path / "launcher.log"
    with said.open("wb") as output:
        process = subprocess.Popen([str(executable), "-m", "cytellect_api.local", "--data-dir",
            str(tmp_path / "runtime"), "--web-dir", str(web), "--fiji", str(tmp_path),
            "--port", str(port), "--no-browser"], stdin=subprocess.DEVNULL,
            stdout=output, stderr=subprocess.STDOUT, env=env)
    descendants = []
    try:
        limit = time.monotonic() + 120  # A Windows computer that has started nothing yet can need more than 30 seconds.
        with httpx.Client(trust_env=False) as browser:
            while time.monotonic() < limit:
                assert process.poll() is None, f"launcher exited before readiness: {said.read_text(errors='replace')[-2000:]}"
                try:
                    if browser.get(f"http://127.0.0.1:{port}/v1/local/setup", timeout=1).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail(f"local launcher never became ready: {said.read_text(errors='replace')[-2000:]}")
        descendants = psutil.Process(process.pid).children(recursive=True)
        assert descendants, "independent worker missing"
        if use_redirector:
            # Prove this case exercises the failing process topology, rather
            # than accepting another uv direct/hardlinked interpreter run.
            assert any(not os.path.samefile(child.exe(), executable)
                       and child.name().lower() in {"python.exe", "pythonw.exe"} for child in descendants)
        runtime = tmp_path / "runtime"
        assert stop_record(runtime)["state"] == "running"
        process.terminate()
        process.wait(timeout=10)
        _, alive = psutil.wait_procs(descendants, timeout=10)
        assert not [p for p in alive if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]
        # TerminateProcess (Windows), or SIGTERM that uvicorn re-raises after its shutdown, ends the
        # launcher before it can write its stop: the next start reports the missing clean exit.
        assert local_module.read_previous_stop(runtime) == {"reason": "unrecorded", "time": None}
    finally:
        for child in descendants:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


@pytest.mark.parametrize("use_redirector", [False, pytest.param(True, marks=pytest.mark.skipif(
    sys.platform != "win32", reason="Windows executable redirector process chain"))])
def test_worker_crash_recovery_is_bounded_and_closes_server(tmp_path, use_redirector, monkeypatch):
    if use_redirector:
        executable, env = windows_redirector(tmp_path)
        monkeypatch.setattr(sys, "executable", str(executable))
        monkeypatch.setenv("PYTHONPATH", env["PYTHONPATH"])
    settings = Settings(tmp_path / "worker-private", app_origin=ORIGIN, secure_cookies=False)
    stopped = threading.Event()
    supervisor = WorkerSupervisor(settings, stopped.set)
    supervisor.start()
    try:
        for failure in range(3):
            current = supervisor.process
            assert current is not None
            actual = supervisor.worker_identity
            assert actual is not None
            if use_redirector:
                assert actual[0] != current.pid
            current.kill()
            current.wait(timeout=10)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and supervisor.process is current and not stopped.is_set():
                time.sleep(0.05)
            if failure < 2:
                assert supervisor.process is not current and not stopped.is_set()
            else:
                assert stopped.is_set() and supervisor.failure == "local_worker_stopped"
            assert not parent_alive(*actual), "crashed worker shim left its actual interpreter alive"
    finally:
        supervisor.stop()


def test_stop_during_pending_worker_restart_reaps_unadopted_process(tmp_path, monkeypatch):
    """A real delayed child exercises Stop before the private PID handshake."""
    original_popen = subprocess.Popen
    launched: list[subprocess.Popen] = []
    restarting = threading.Event()

    def delayed_worker(_args, **kwargs):
        delay = 60 if launched else 0
        code = (f"import os,time,psutil; time.sleep({delay}); "
                "print(f'{os.getpid()} {psutil.Process().create_time()}',flush=True); time.sleep(60)")
        process = original_popen([sys.executable, "-c", code], **kwargs)
        launched.append(process)
        if len(launched) == 2:
            restarting.set()
        return process

    monkeypatch.setattr(subprocess, "Popen", delayed_worker)
    supervisor = WorkerSupervisor(Settings(tmp_path / "private"), lambda: None)
    try:
        supervisor.start()
        launched[0].kill()
        launched[0].wait(timeout=5)
        assert restarting.wait(5), "restart child never launched"
        supervisor.stop()
        assert supervisor.thread is not None and not supervisor.thread.is_alive()
        assert supervisor.failure is None  # User Stop is not an application failure.
        assert len(launched) == 2 and launched[1].poll() is not None
    finally:
        supervisor.stop()
        for process in launched:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)


def test_windowless_launcher_configures_its_server_without_standard_streams(monkeypatch):
    """The shortcut runs pythonw, which has no stdout or stderr; startup must not need them."""
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    async def app(scope, receive, send):
        pass

    local_module.server_config(app, 8765).load()  # failed with "Unable to configure formatter"
    local_module._null_missing_streams()
    assert sys.stdout is not None and sys.stderr is not None
    sys.stdout.close()
    sys.stderr.close()


def test_a_connection_stays_open_between_the_requests_of_a_client_that_waits_some_seconds():
    """uvicorn's 5 seconds did not outlast a standstill between two requests that are 3 seconds apart: the second one was cut off."""
    async def app(scope, receive, send):
        pass

    assert local_module.server_config(app, 8765).timeout_keep_alive >= 60


@pytest.mark.parametrize(("isolated", "flag"), [(False, "-E"), (True, "-I")])
def test_isolated_launcher_starts_its_worker_isolated_too(tmp_path, monkeypatch, isolated, flag):
    """The worker must use the same Python isolation as the EXE or MSIX shortcut."""
    launched = []

    class LauncherSys:
        """The launcher module's view of sys only: imports and pytest keep the real sys.flags."""

        flags = SimpleNamespace(ignore_environment=True, isolated=isolated)
        dont_write_bytecode = True

        def __getattr__(self, name):
            return getattr(sys, name)

    monkeypatch.setattr(local_module, "sys", LauncherSys())
    monkeypatch.setattr(local_module.psutil, "Process",
                        lambda pid=None: SimpleNamespace(pid=123 if pid is None else pid, create_time=lambda: 4.0,
                                                         parents=lambda: []))
    monkeypatch.setattr(local_module.subprocess, "Popen",
                        lambda args, **kwargs: launched.append(args) or SimpleNamespace(
                            pid=456, stdout=io.BytesIO(b"456 4.0\n")))
    monkeypatch.setattr(local_module, "process_alive", lambda identity: identity == (456, 4.0))
    WorkerSupervisor(Settings(tmp_path / "private"), lambda: None)._spawn()
    assert launched == [[sys.executable, "-B", flag, "-m", "cytellect_api.local_worker", "123", "4.0"]]


# Stop records (#284 W9): every stop path leaves a reason code and a time in the PC data folder.

def stop_record(root):
    return json.loads((root / local_module.STOP_RECORD).read_text(encoding="ascii"))


def test_stop_record_first_start_normal_abnormal_and_missing_clean_exit(tmp_path):
    root = tmp_path / "private"
    root.mkdir()
    assert local_module.begin_stop_record(root) is None  # a first start has no previous run
    assert stop_record(root)["state"] == "running"
    local_module.record_stop(root, "launcher_closed")
    assert local_module.begin_stop_record(root) is None  # a normal stop says nothing at the next start
    local_module.record_stop(root, "update_switch")
    assert local_module.begin_stop_record(root) is None
    local_module.record_stop(root, "local_worker_stopped")
    previous = local_module.begin_stop_record(root)
    assert previous is not None and previous["reason"] == "local_worker_stopped" and previous["time"] > 0
    # This run was killed (no stop written): the next start counts it as an abnormal stop.
    assert local_module.begin_stop_record(root) == {"reason": "unrecorded", "time": None}
    assert set(stop_record(root)) == {"schema", "state", "started"}
    local_module.record_stop(root, "private synthetic detail")  # never stores free text
    assert stop_record(root)["reason"] == "unhandled_exception"
    (root / local_module.STOP_RECORD).write_text("{damaged", encoding="ascii")
    assert local_module.read_previous_stop(root) == {"reason": "unrecorded", "time": None}


@pytest.mark.skipif(sys.platform == "win32", reason="creating a symbolic link needs privileges on Windows")
def test_stop_record_never_writes_through_a_planted_link(tmp_path):
    root = tmp_path / "private"
    root.mkdir()
    target = tmp_path / "elsewhere.json"
    target.write_text("untouched", encoding="ascii")
    (root / local_module.STOP_RECORD).symlink_to(target)
    assert local_module.begin_stop_record(root) == {"reason": "unrecorded", "time": None}
    assert target.read_text(encoding="ascii") == "untouched"
    assert not (root / local_module.STOP_RECORD).is_symlink() and stop_record(root)["state"] == "running"


def test_previous_stop_line_names_the_reason_and_local_time():
    assert local_module.previous_stop_line(None) is None
    assert local_module.previous_stop_line({"reason": "unrecorded", "time": None}) == "前回の停止：理由の記録なし"
    moment = time.mktime((2026, 11, 23, 18, 28, 0, 0, 0, -1))
    assert local_module.previous_stop_line({"reason": "local_worker_stopped", "time": moment}) == (
        "前回の停止：計算処理の停止 · 11月23日 18:28")
    assert set(local_module.STOP_LABELS) == local_module.ABNORMAL_STOPS | {local_module.UNRECORDED_STOP}


def test_previous_stop_route_is_for_the_pc_owner_only(tmp_path):
    client, app, settings, web = local(tmp_path)
    assert client.get("/v1/local/previous-stop").status_code == 401
    client.post("/v1/local/session", headers=HEADERS)
    assert client.get("/v1/local/previous-stop").json() == {"abnormal": False, "reason": None, "time": None}
    abnormal = create_local_app(settings, web, 8765, previous_stop={"reason": "parent_process_gone", "time": 5.0})
    owner = TestClient(abnormal, base_url=ORIGIN, client=("127.0.0.1", 45003))
    owner.post("/v1/local/session", headers=HEADERS)
    assert owner.get("/v1/local/previous-stop").json() == {"abnormal": True, "reason": "parent_process_gone", "time": 5.0}
    invited = TestClient(abnormal, base_url=ORIGIN, client=("127.0.0.1", 45004))
    assert invited.post("/v1/invitations/redeem", json={"token": abnormal.state.store.invite(3600)},
                        headers=HEADERS).status_code == 200
    assert invited.get("/v1/local/previous-stop").status_code == 401  # another owner's session
    remote = TestClient(abnormal, base_url=ORIGIN, client=("192.0.2.1", 1000))
    remote.cookies.update(owner.cookies)
    assert remote.get("/v1/local/previous-stop").status_code == 403


class _StopHarness:
    """run_local with its real lock, port, app and stop record; the server and worker are stand-ins."""

    def __init__(self, tmp_path, monkeypatch):
        import uvicorn

        self.web = tmp_path / "web"
        self.web.mkdir(exist_ok=True)
        (self.web / "index.html").write_text("local shell", encoding="utf-8")
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.settings = Settings(tmp_path / "private", app_origin=f"http://127.0.0.1:{self.port}", secure_cookies=False)
        self.scenario = lambda server, harness: None
        self.start_failure: Exception | None = None
        self.gui_calls: list[dict] = []
        self.close_window = False
        harness = self

        class Server:
            def __init__(self, config):
                self.config, self.should_exit, self.started = config, False, False

            def run(self, sockets):
                self.started = True
                harness.scenario(self, harness)

        class Supervisor:
            def __init__(self, _settings, stop_server):
                self.stop_server, self.failure = stop_server, None
                harness.supervisor = self

            def start(self):
                if harness.start_failure is not None:
                    raise harness.start_failure

            def stop(self):
                pass

        def gui(server, url, run_server, open_browser, *, request_stop=None, notice=None):
            harness.gui_calls.append({"notice": notice})
            run_server()
            if harness.close_window:
                request_stop()

        monkeypatch.setattr(uvicorn, "Server", Server)
        monkeypatch.setattr(local_module, "WorkerSupervisor", Supervisor)
        monkeypatch.setattr(local_module, "_gui", gui)

    def run(self, **options):
        local_module.run_local(self.settings, self.web, self.port, open_browser=False, **options)

    def reason(self):
        record = stop_record(self.settings.data_dir)
        assert record["state"] == "stopped" and isinstance(record["time"], int)
        assert set(record) == {"schema", "state", "reason", "time"}  # no names, paths or pixels
        return record["reason"]


def _wait_for_exit(server, _harness):
    deadline = time.monotonic() + 5
    while not server.should_exit and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.should_exit


def test_closing_the_launcher_and_ctrl_c_record_launcher_closed(tmp_path, monkeypatch):
    harness = _StopHarness(tmp_path, monkeypatch)
    harness.close_window = True
    harness.run(gui=True)
    assert harness.reason() == "launcher_closed" and harness.gui_calls == [{"notice": None}]

    def interrupt(_server, _harness):
        raise KeyboardInterrupt  # uvicorn re-raises a captured Ctrl+C after its shutdown

    harness.scenario = interrupt
    with pytest.raises(KeyboardInterrupt):
        harness.run()
    assert harness.reason() == "launcher_closed"


def test_a_server_that_ends_unasked_is_an_abnormal_stop(tmp_path, monkeypatch):
    harness = _StopHarness(tmp_path, monkeypatch)
    harness.run(gui=True)  # the server thread ended, but nothing asked it to stop
    assert harness.reason() == "server_stopped"
    harness.run(gui=True)
    assert harness.gui_calls[-1]["notice"].startswith("前回の停止：サービスの停止 · ")


def test_the_update_switch_records_a_normal_stop(tmp_path, monkeypatch):
    harness = _StopHarness(tmp_path, monkeypatch)

    def update(server, _harness):
        server.config.app.state.request_shutdown()
        assert server.should_exit

    harness.scenario = update
    harness.run()
    assert harness.reason() == "update_switch"
    harness.scenario = lambda server, _harness: None
    harness.run(gui=True)
    assert harness.gui_calls[-1] == {"notice": None}  # the successor says nothing about a planned switch


@pytest.mark.parametrize("failure", ["local_worker_stopped", "local_worker_start_failed"])
def test_a_stopped_worker_is_recorded_and_named_at_the_next_start(tmp_path, monkeypatch, failure):
    harness = _StopHarness(tmp_path, monkeypatch)

    def worker_ends(server, harness):
        harness.supervisor.failure = failure
        harness.supervisor.stop_server()
        assert server.should_exit

    harness.scenario = worker_ends
    with pytest.raises(RuntimeError, match=failure):
        harness.run()
    assert harness.reason() == failure
    harness.scenario = lambda server, _harness: None
    harness.run(gui=True)
    assert harness.gui_calls[-1]["notice"].startswith("前回の停止：" + local_module.STOP_LABELS[failure] + " · ")


def test_a_worker_that_cannot_start_is_recorded(tmp_path, monkeypatch):
    harness = _StopHarness(tmp_path, monkeypatch)
    harness.start_failure = RuntimeError("local_worker_start_failed")
    with pytest.raises(RuntimeError):
        harness.run()
    assert harness.reason() == "local_worker_start_failed"


def test_a_vanished_parent_process_is_recorded(tmp_path, monkeypatch):
    harness = _StopHarness(tmp_path, monkeypatch)
    monkeypatch.setattr(local_module, "redirector_owner", lambda: (1, 1.0))
    monkeypatch.setattr(local_module, "process_alive", lambda identity: False)
    harness.scenario = _wait_for_exit
    harness.run()
    assert harness.reason() == "parent_process_gone"


@pytest.mark.parametrize("where", ["server", "app"])
def test_an_unhandled_exception_is_recorded_without_its_text(tmp_path, monkeypatch, where):
    harness = _StopHarness(tmp_path, monkeypatch)

    def fail(*_args, **_kwargs):
        raise ValueError("private synthetic detail")

    if where == "server":
        harness.scenario = fail
    else:
        monkeypatch.setattr(local_module, "create_local_app", fail)
    with pytest.raises(ValueError):
        harness.run()
    assert harness.reason() == "unhandled_exception"
    assert "private" not in (harness.settings.data_dir / local_module.STOP_RECORD).read_text(encoding="ascii")


def test_a_second_launch_leaves_the_running_launchers_record(tmp_path, monkeypatch):
    harness = _StopHarness(tmp_path, monkeypatch)
    harness.settings.data_dir.mkdir(parents=True)
    local_module.begin_stop_record(harness.settings.data_dir)
    before = (harness.settings.data_dir / local_module.STOP_RECORD).read_bytes()
    with runtime_lock(harness.settings.data_dir), pytest.raises(ValueError, match="local_runtime_already_in_use"):
        harness.run()
    assert (harness.settings.data_dir / local_module.STOP_RECORD).read_bytes() == before
