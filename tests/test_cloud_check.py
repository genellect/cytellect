"""The checks of an environment from outside (scripts/cloud_check.py), against a small server on this computer."""

import json
import sys
import threading
from functools import partial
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


def first(request, screen=(200, SCREEN), out=(302, "", {"Location": "/login/?next=%2F"})):
    """`/`: the screen for whoever has a session, or the mark of one, and the way to the sign-in for everyone else."""
    return screen if request.headers.get("Cookie") == "__Host-cytellect-here=" + "0" * 64 else out


def site(**changes):
    """The answers of an entry whose screens and API work."""
    return {"/": first, "/login/": (200, SCREEN), "/_next/static/chunks/main-1.js": (200, "script"), "/version.json": (200, {"commit": COMMIT}),
            "/v1/ready": (200, {"status": "ready", "version": OTHER, "schema": "0016"}),
            **changes}


def test_a_site_that_works_passes(server, check):
    """The API may have another version than the screens: they change one after the other."""
    server.answers = site()
    assert check("page") is None
    assert [path for _, path, _ in server.asked] == ["/", "/_next/static/chunks/main-1.js", "/", "/login/", "/version.json", "/v1/ready"]
    assert {headers["User-Agent"] for _, _, headers in server.asked} == {"Cytellect-check/1"}
    assert not any("Cloudflare-Workers-Version-Overrides" in headers for _, _, headers in server.asked)
    assert check("page", "--commit", COMMIT) is None


@pytest.mark.parametrize(("path", "answer", "code"), [
    # A release without its first screen, for those who come without a session and for those with one.
    ("/", (404, "none"), "screen_404"),
    ("/", (500, "error"), "screen_500"),
    ("/", partial(first, out=(404, "none")), "signed_out_404"),
    ("/", partial(first, out=(302, "", {"Location": "/elsewhere"})), "signed_out_302"),
    ("/", partial(first, screen=(302, "", {"Location": "/login/?next=%2F"})), "screen_302"),
    ("/", partial(first, screen=(200, "<!DOCTYPE html>")), "screen_without_script"),
    ("/login/", (500, "error"), "login_500"),
    ("/login/", (200, "<!DOCTYPE html>"), "login_without_script"),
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


def test_an_entry_from_before_the_way_to_the_sign_in_passes(server, check):
    """A release can put it back: it gives the screen to everyone."""
    server.answers = site(**{"/": (200, SCREEN)})
    assert check("page", "--commit", COMMIT) is None


def test_the_version_is_compared_only_when_it_is_given(server, check):
    server.answers = site(**{"/version.json": (200, {"commit": OTHER})})
    assert check("page") is None and check("page", "--commit", COMMIT) == "version_differs"


def test_a_version_that_nobody_gets_yet_is_asked_by_its_number(server, check):
    """Cloudflare looks for the name of the Worker in the header, and answers with that version."""
    new = site()

    def by_version(path):
        def answer(request):
            if f'cytellect-app-staging="{VERSION}"' not in request.headers.get("Cloudflare-Workers-Version-Overrides", ""):
                return 200, {"commit": OTHER}
            return found(request) if callable(found := new.get(path)) else found
        return answer

    server.answers = {path: by_version(path) for path in new}
    assert check("page", "--commit", COMMIT) == "screen_without_script"
    server.asked.clear()
    assert check("page", "--commit", COMMIT, "--worker-version", VERSION) is None
    assert {headers["Cloudflare-Workers-Version-Overrides"] for _, _, headers in server.asked} == {
        f'cytellect-app-staging="{VERSION}", cytellect-app="{VERSION}"'} and len(server.asked) == 6


# As services/app-worker/src/route.ts refuses what nobody may ask for while the entry is open, whether its API answers or not.
OPEN_ENTRY = {"/v1/internal": (404, {"detail": "not_found"})}


def test_a_closed_entry_has_one_answer_for_the_whole_api(server, check):
    server.answers = site(**{"/v1/ready": BUSY, "/v1/internal": BUSY})
    assert check("page", "--closed") is None
    paths = [path for _, path, _ in server.asked]
    assert [paths.count(path) for path in ("/login/", "/v1/ready", "/v1/internal")] == [3, 3, 3]
    for ready, code in (((200, {"status": "ready"}), "ready_200"),
                        ((503, {"detail": "database_unreachable"}), "ready_503_database_unreachable"),
                        (BUSY, "internal_404_not_found")):  # An open entry whose API does not answer.
        server.answers = site(**OPEN_ENTRY, **{"/v1/ready": ready})
        assert check("page", "--closed") == code


def test_the_screens_can_be_asked_alone(server, check):
    """When a version is put back, its entry comes before the API that may be what is broken."""
    server.answers = site(**{"/v1/ready": BUSY})
    assert check("page", "--screens", "--commit", COMMIT) is None and "/v1/ready" not in [path for _, path, _ in server.asked]
    assert check("page", "--screens", "--commit", OTHER) == "version_differs"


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


# What Cloud Run answers whoever it does not let through (https://docs.cloud.google.com/run/docs/troubleshooting).
FORBIDDEN = (403, "<html><title>403 Forbidden</title>Your client does not have permission to get URL from this server.</html>")
OURS = {"X-Cytellect-Version": OTHER}


def refusing():
    """Every way into the API, refused as there: by 401 where a token comes that is not one."""
    def answer(request):
        given = request.headers.get("Authorization") or request.headers.get("X-Serverless-Authorization")
        return (401, "<html>401 Unauthorized</html>") if given else FORBIDDEN
    return {path: answer for _, path, _ in cloud_check.WAYS.values()}


def test_an_api_that_cloud_run_keeps_closed_passes(server, check):
    """In each of the tries, which ask in every way."""
    server.answers = refusing()
    assert check("closed") is None
    ways = [("GET", "/v1/health"), ("GET", "/v1/health"), ("GET", "/v1/workspaces"), ("POST", "/v1/internal/maintenance/tick"),
            ("POST", "/v1/internal/worker/start")]
    assert [(method, path) for method, path, _ in server.asked] == ways * 3
    assert check("closed", "--tries", "1") is None and len(server.asked) == 4 * len(ways)


def one_way(name, answer):
    """All ways are closed but this one, which gets that answer."""
    method, path, headers = cloud_check.WAYS[name]

    def by_way(request):
        given = {key: request.headers.get(key) for key in ("Authorization", "X-Serverless-Authorization", "X-Cytellect-Identity")}
        return answer if request.command == method and {key: value for key, value in given.items() if value} == headers else FORBIDDEN

    return {**refusing(), path: by_way}


@pytest.mark.parametrize("name", cloud_check.WAYS)
@pytest.mark.parametrize(("answer", "code"), [
    ((200, {"status": "ok"}), "200"), ((422, {"detail": "invalid_request_parameters"}, OURS), "422_invalid_request_parameters"),
    ((500, "error"), "500"), ((503, "a container that does not start"), "503"), ((404, "a wrong address"), "404"),
    # The API refuses as well, once it is reached, and names its version.
    ((401, {"detail": "session_required"}, OURS), "401_session_required"),
    ((403, {"detail": "origin_or_csrf_invalid"}, OURS), "403_origin_or_csrf_invalid"),
])
def test_an_api_that_is_open_in_one_way_is_found(server, check, name, answer, code):
    """Any other answer than Cloud Run's own refusal."""
    server.answers = one_way(name, answer)
    assert check("closed", "--tries", "1") == f"{name}_{code}"


def test_an_address_that_knows_nothing_does_not_pass(server, check):
    """Cloud Run says so at a wrong address."""
    assert check("closed") == "no_token_404"


@pytest.mark.parametrize("number", [1, 2, 3])
def test_a_door_that_is_open_once_is_open(server, check, number):
    """One container or one place of the network can have other settings than the next. The try with this number gets through."""
    def once(closed, *, of_each=1):
        """The answer of a path that is asked `of_each` times in each try."""
        answers = [closed] * 3 * of_each
        answers[(number - 1) * of_each] = (200, {"status": "ok"})
        return lambda _request: answers.pop(0)

    server.answers = {**refusing(), "/v1/health": once(FORBIDDEN, of_each=2)}
    assert check("closed") == "no_token_200"
    server.answers = site(**{"/v1/ready": BUSY, "/v1/internal": once(BUSY)})
    assert check("page", "--closed") == "internal_200"


def test_a_try_without_an_answer_says_nothing_of_a_door(server, check, monkeypatch):
    """The others decide, where there is one that was answered."""
    original, silent = cloud_check.ask, []

    def ask(address, path, **options):
        if path == "/v1/health" and silent:
            return silent.pop()
        return original(address, path, **options)

    monkeypatch.setattr(cloud_check, "ask", ask)
    server.answers = refusing()
    for tries, code in ((1, None), (2, None), (3, "no_token_unreachable")):
        silent[:] = [None] * tries
        assert check("closed") == code
    server.answers, silent[:] = one_way("maintenance", (200, "done")), [None]
    assert check("closed") == "maintenance_200"


def test_an_address_where_nothing_answers_does_not_pass(check):
    """Port 9 of this computer answers nobody. A wrong address is not a closed door."""
    assert check("closed", "http://127.0.0.1:9") == "no_token_unreachable"
    assert check("page", "http://127.0.0.1:9") == check("page", "http://127.0.0.1:9", "--closed") == "screen_unreachable"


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
