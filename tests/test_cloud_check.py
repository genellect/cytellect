"""The checks of an environment from outside (scripts/cloud_check.py), against a small server on this computer."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cloud_check  # noqa: E402

COMMIT, OTHER = "a" * 40, "b" * 40
VERSION = "10000000-0000-4000-8000-000000000001"
SCREEN = '<!DOCTYPE html><script src="/_next/static/chunks/main-1.js" async=""></script>'
BUSY = (503, {"detail": "busy_try_again"})


@pytest.fixture
def server():
    """Gives the answer that `answers` has for a path, or what the function there makes of the request. `asked` has them all."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.asked.append((self.command, self.path, dict(self.headers)))
            answers = self.server.answers
            found = answers.get(self.path, (404, {"detail": "Not Found"}))
            if callable(found):
                found = found(self)
            status, body, *headers = found
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(status)
            for name, value in dict(*headers).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = do_GET

        def log_message(self, *_arguments):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.asked, server.answers = [], {}
    server.address = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def check(server, monkeypatch, capsys):
    """Runs the command against the server without a pause between the tries: its exit code and its line."""
    monkeypatch.setattr(cloud_check, "PAUSE_SECONDS", 0)

    def run(command, *arguments):
        address = arguments[0] if arguments and arguments[0].startswith("http") else server.address
        rest = arguments[1:] if address != server.address else arguments
        monkeypatch.setattr("sys.argv", ["cloud_check.py", command, "--origin" if command == "page" else "--api", address, *rest])
        code = cloud_check.main()
        shown, reason = capsys.readouterr()
        [line] = shown.splitlines()
        result = json.loads(line)
        assert sorted(result) == ["code", "ok", "seconds"] and reason == "" and "127.0.0.1" not in line
        assert code == (0 if result["ok"] else 1) and result["ok"] == (result["code"] is None)
        return result["code"]
    return run


def site(**changes):
    """The answers of an entry whose screens and API work."""
    return {"/": (200, SCREEN), "/_next/static/chunks/main-1.js": (200, "script"), "/version.json": (200, {"commit": COMMIT}),
            "/v1/ready": (200, {"status": "ready", "version": OTHER, "schema": "0016"}),
            **changes}


def test_a_site_that_works_passes(server, check):
    """The API may have another version than the screens: they change one after the other."""
    server.answers = site()
    assert check("page") is None
    assert [path for _, path, _ in server.asked] == ["/", "/_next/static/chunks/main-1.js", "/version.json", "/v1/ready"]
    assert {headers["User-Agent"] for _, _, headers in server.asked} == {"Cytellect-check/1"}
    assert not any("Cloudflare-Workers-Version-Overrides" in headers for _, _, headers in server.asked)
    assert check("page", "--commit", COMMIT) is None


@pytest.mark.parametrize(("path", "answer", "code"), [
    ("/", (500, "error"), "screen_500"),
    ("/", (302, "", {"Location": "/elsewhere"}), "screen_302"),
    ("/", (200, "<!DOCTYPE html>"), "screen_without_script"),
    ("/_next/static/chunks/main-1.js", (404, "none"), "script_404"),
    ("/version.json", (404, "none"), "version_404"),
    ("/version.json", (200, {"commit": OTHER}), "version_differs"),
    ("/version.json", (200, "no version"), "version_differs"),
    ("/version.json", (200, ["no version"]), "version_differs"),
    ("/v1/ready", (503, {"detail": "schema_outdated"}), "ready_503_schema_outdated"),
    ("/v1/ready", BUSY, "ready_503_busy_try_again"),
    ("/v1/ready", (502, "<html>private words</html>"), "ready_502"),
    ("/v1/ready", (503, {"detail": "Private words of an error: 127.0.0.1"}), "ready_503"),
    ("/v1/ready", (200, SCREEN), "ready_200"),
])
def test_what_does_not_work_is_named(server, check, path, answer, code):
    server.answers = site(**{path: answer})
    assert check("page", "--commit", COMMIT) == code


def test_the_version_is_compared_only_when_it_is_given(server, check):
    server.answers = site(**{"/version.json": (200, {"commit": OTHER})})
    assert check("page") is None and check("page", "--commit", COMMIT) == "version_differs"


def test_a_version_that_nobody_gets_yet_is_asked_by_its_number(server, check):
    """Cloudflare looks for the name of the Worker in the header, and answers with that version."""
    new = site()

    def by_version(path):
        return lambda request: new.get(path) if f'cytellect-app-staging="{VERSION}"' in request.headers.get(
            "Cloudflare-Workers-Version-Overrides", "") else (200, {"commit": OTHER})

    server.answers = {path: by_version(path) for path in new}
    assert check("page", "--commit", COMMIT) == "screen_without_script"
    server.asked.clear()
    assert check("page", "--commit", COMMIT, "--worker-version", VERSION) is None
    assert {headers["Cloudflare-Workers-Version-Overrides"] for _, _, headers in server.asked} == {
        f'cytellect-app-staging="{VERSION}", cytellect-app="{VERSION}"'} and len(server.asked) == 4


def test_a_closed_entry_answers_that_it_is_busy(server, check):
    server.answers = site(**{"/v1/ready": BUSY})
    assert check("page", "--closed") is None
    server.answers = site()
    assert check("page", "--closed") == "ready_200"
    server.answers = site(**{"/v1/ready": (503, {"detail": "database_unreachable"})})
    assert check("page", "--closed") == "ready_503_database_unreachable"


def test_a_container_that_starts_gets_time(server, check, monkeypatch):
    """Up to three tries, or as many as are asked for, with a pause between them."""
    slept, answers = [], [BUSY, BUSY, (200, {"status": "ready"})]
    monkeypatch.setattr("time.sleep", slept.append)
    monkeypatch.setattr(cloud_check, "PAUSE_SECONDS", 20)
    server.answers = site(**{"/v1/ready": lambda _: answers.pop(0)})
    assert check("page") is None and slept == [20, 20]
    server.answers, server.asked[:] = site(**{"/v1/ready": BUSY}), []
    assert check("page", "--tries", "2") == "ready_503_busy_try_again" and slept == [20] * 3
    assert [path for _, path, _ in server.asked].count("/v1/ready") == 2


def refusing(status=403):
    """Every way into the API, refused."""
    return {path: (status, {"detail": "refused"}) for _, path, _ in cloud_check.WAYS.values()}


@pytest.mark.parametrize("status", [401, 403, 404])
def test_an_api_that_refuses_everyone_passes(server, check, status):
    server.answers = refusing(status)
    assert check("closed") is None
    assert [(method, path) for method, path, _ in server.asked] == [
        ("GET", "/v1/health"), ("GET", "/v1/health"), ("GET", "/v1/workspaces"), ("POST", "/v1/internal/maintenance/tick"),
        ("POST", "/v1/internal/worker/start")]


@pytest.mark.parametrize("name", cloud_check.WAYS)
@pytest.mark.parametrize("status", [200, 422, 500, 503])
def test_an_api_that_is_open_in_one_way_is_found(server, check, name, status):
    """Any other answer than a refusal means that the request got through."""
    method, path, headers = cloud_check.WAYS[name]

    def one_way(request):
        given = {key: request.headers.get(key) for key in ("Authorization", "X-Serverless-Authorization", "X-Cytellect-Identity")}
        this = request.command == method and {key: value for key, value in given.items() if value} == headers
        return (status, {"status": "ok"}) if this else (403, "refused")

    server.answers = {**refusing(), path: one_way}
    assert check("closed", "--tries", "1") == f"{name}_{status}"


def test_an_address_where_nothing_answers_does_not_pass(check):
    """Port 9 of this computer answers nobody. A wrong address is not a closed door."""
    assert check("closed", "http://127.0.0.1:9") == "no_token_unreachable"
    assert check("page", "http://127.0.0.1:9") == "screen_unreachable"


@pytest.mark.parametrize("arguments", [
    ["page", "--origin", "app.private.example"], ["page", "--origin", "http://app.private.example"],
    ["closed", "--api", "https://a.private.example/v1"], ["closed", "--api", "https://someone@a.private.example"],
    ["page", "--origin", "https://a.private.example", "--commit", "main"],
    ["page", "--origin", "https://a.private.example", "--worker-version", VERSION],
    ["page", "--origin", "https://a.private.example", "--commit", COMMIT, "--worker-version", "newest"],
    ["closed", "--api", "https://a.private.example", "--tries", "0"],
])
def test_wrong_arguments_are_refused_and_not_shown(monkeypatch, capsys, arguments):
    monkeypatch.setattr("sys.argv", ["cloud_check.py", *arguments])
    with pytest.raises(SystemExit) as ended:
        cloud_check.main()
    shown = capsys.readouterr()
    assert ended.value.code == 2 and shown.out == "" and "private.example" not in shown.err
