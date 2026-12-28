"""Who asks (docs/drafts/cloud-migration/contracts.md §7.3 and §7.4): in the Web service the relay's statement alone, and only one
that is right in every point; on a PC and a laboratory's own server the cookie of a session alone. No database server is needed."""

import ast
import json
import logging
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import hashes, hmac
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cytellect_api.app import create_app
from cytellect_api.cloud import identity
from cytellect_api.config import Settings
from cytellect_api.db import digest, fields, jobs, revisions, sessions, tables, workspaces
from cytellect_api.local import create_local_app
from cytellect_api.principal import Principal, lab_of
from fastapi.testclient import TestClient
from sqlalchemy import update
from statements import (
    COLLEAGUE,
    HEADER,
    KEY,
    KEYS,
    LAB,
    OTHER_LAB,
    PERSON,
    STRANGER,
    claims,
    encoded,
    key_set,
    signed,
    statement,
)
from test_cloud_app import HEADERS, NUMBER, ORIGIN, answers, service, signed_in

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = json.loads((ROOT / "fixtures/identity-statement.json").read_text(encoding="utf-8"))
HEAD = {"alg": "EdDSA", "kid": "test"}
REFUSED = (401, "session_required")
NOT_FOUND = (404, "workspace_not_found")
NOW = 1_800_000_000
UPLOAD = {"files": {"file": ("t.csv", b"field_id,value\nf,1\n", "text/csv")}, "data": {"mode": "descriptive"}}  # One synthetic (合成) number.


@pytest.fixture
def clock(monkeypatch):
    """Sets the clock that the statements are read by, and no other."""
    return lambda now: monkeypatch.setattr(identity, "time", SimpleNamespace(time=lambda: now))


def ask(app, *stated, path="/v1/session"):
    """A GET with these statements, each in a header of its own."""
    return TestClient(app, base_url=ORIGIN).get(path, headers=[(HEADER, text) for text in stated])


# The statement

def test_a_statement_that_the_relay_wrote_opens_the_api(tmp_path, clock):
    """fixtures/identity-statement.json: the relay's tests write it again, and the entry's tests send it."""
    text, about = ".".join(EXAMPLE["statement"]), EXAMPLE["identity"]
    app = service(tmp_path, environment=EXAMPLE["environment"], identity_keys=json.dumps(EXAMPLE["keys"]))
    with TestClient(app, base_url=ORIGIN, headers={**HEADERS, EXAMPLE["header"]: text}) as client:  # Started as a server starts it.
        for moment in (EXAMPLE["signed_at"], EXAMPLE["expires_at"]):
            clock(moment)
            assert client.get("/v1/session").json()["authenticated"] is True
        made = client.post("/v1/workspaces", json={"title": "w"})
    row = app.state.store.one(workspaces, id=made.json()["id"])
    assert (row["owner"], row["lab_id"], row["created_by"]) == (f"lab:{about['lab']}", about["lab"], about["user"])
    keys = identity.load_keys(json.dumps(EXAMPLE["keys"]))
    assert identity.read_identity(text, keys, EXAMPLE["environment"], EXAMPLE["signed_at"]) == Principal(
        owner=f"lab:{about['lab']}", user=about["user"], lab=about["lab"], role=about["role"])
    clock(EXAMPLE["expires_at"] + 31)
    assert answers(client.get("/v1/session")) == REFUSED


def with_claims(**changes):
    """Signed as it should be, with these claims instead; one that is `...` is missing."""
    return signed(HEAD, {name: value for name, value in {**claims(begins=NOW), **changes}.items() if value is not ...})


def by_hmac(alg):
    """As if the public key, which anyone may know, were a password that both sides share."""
    text = f"{encoded({'alg': alg, 'kid': 'test'})}.{encoded(claims(begins=NOW))}"
    code = hmac.HMAC(KEY.public_key().public_bytes_raw(), hashes.SHA256())
    code.update(text.encode())
    return f"{text}.{encoded(code.finalize())}"


def wrong_statements():
    """Each is wrong in one point. The signature is right wherever it is not that point, so that no other check finds it."""
    right = statement(begins=NOW)
    header, payload, signature = right.split(".")
    other_key = Ed25519PrivateKey.generate()
    raised = encoded(claims(begins=NOW, role="owner"))
    wrong = {
        "nothing": "", "no statement": "a.b.c", "two parts": f"{header}.{payload}", "four parts": f"{right}.{signature}",
        "no signature": f"{header}.{payload}.", "another signature": f"{header}.{payload}.{encoded(bytes(64))}",
        "a key of the same name": signed(HEAD, claims(begins=NOW), other_key), "other claims than were signed": f"{header}.{raised}.{signature}",
        # Python reads each of these as the same bytes.
        "a space before": f" {right}", "a space after": f"{right} ", "padding": f"{right}==", "a mark within": f"{right[:-3]}!{right[-3:]}",
        "a word before": f"Bearer {right}", "two in one": f"{right}, {right}", "not of this alphabet": f"{header}.{payload}.é",
        "too long": signed(HEAD, {**claims(begins=NOW), "more": "x" * 1500}),
        "no object": signed(HEAD, [claims(begins=NOW)]), "no JSON": signed(HEAD, b"{"), "a text": signed(HEAD, "lab"), "deep": signed(HEAD, b"[" * 1300),
        "a header without an object": signed(["EdDSA", "test"], claims(begins=NOW)), "a header without JSON": signed(b"EdDSA", claims(begins=NOW)),
        "HMAC with the public key": by_hmac("HS256"), "EdDSA by HMAC": by_hmac("EdDSA"), "none, unsigned": f"{encoded({**HEAD, 'alg': 'none'})}.{payload}.",
        **{f"alg {alg}": signed({**HEAD, "alg": alg}, claims(begins=NOW)) for alg in ("none", "HS256", "ES256", "eddsa", "", None, ["EdDSA"])},
        "no alg": signed({"kid": "test"}, claims(begins=NOW)), "no kid": signed({"alg": "EdDSA"}, claims(begins=NOW)),
        **{f"kid {kid}": signed({**HEAD, "kid": kid}, claims(begins=NOW)) for kid in ("other", "", None, 1, ["test"], {"test": 1})},
        **{f"iss {value}": with_claims(iss=value) for value in ("cytellect", "", None, ..., ["cytellect-relay"])},
        **{f"aud {value}": with_claims(aud=value)
           for value in ("cytellect-api:staging", "cytellect-api:", "cytellect-api", None, ..., ["cytellect-api:production"])},
        **{f"role {value}": with_claims(role=value) for value in ("viewer", "Owner", "", None, ..., ["owner"], {"owner": 1})},
        **{f"{name} {value!r}": with_claims(**{name: value}) for name in ("sub", "lab") for value in (
            "", "lab", PERSON[:-1], PERSON + "0", PERSON + "\n", f"{{{PERSON}}}", PERSON.replace("-", ""), f"urn:uuid:{PERSON}", LAB.upper(), 7, None, ..., [LAB])},
        "31 seconds after its end": with_claims(iat=NOW - 331, exp=NOW - 31), "31 seconds before its beginning": with_claims(iat=NOW + 31, exp=NOW + 331),
        "lasting too long": with_claims(exp=NOW + 301), "lasting no time": with_claims(exp=NOW), "ending before it begins": with_claims(exp=NOW - 1),
        **{f"{name} {value!r}": with_claims(**{name: value}) for name, at in (("iat", NOW), ("exp", NOW + 300))
           for value in (str(at), float(at), None, ..., [at])},
        "beginning with true": with_claims(iat=True, exp=300), "ending with true": with_claims(iat=0, exp=True),
        "limited to reading": with_claims(access="read"),
    }
    assert len({*wrong.values(), right}) == len(wrong) + 1
    return wrong


def test_a_statement_that_is_wrong_in_one_point_opens_nothing_and_nobody_is_told_which(tmp_path, clock, capfd, caplog):
    app = service(tmp_path)
    clock(NOW)
    caplog.set_level(logging.DEBUG)
    assert ask(app, statement(begins=NOW)).status_code == 200

    def answer(*stated):
        response = ask(app, *(text.encode() for text in stated))
        return response.status_code, response.content, [(name, value) for name, value in response.headers.items() if name != "x-request-id"]

    nobody = answer()
    assert nobody[:2] == (401, b'{"detail":"session_required"}')
    given = {**{name: (text,) for name, text in wrong_statements().items()}, "the same twice": (statement(begins=NOW),) * 2,
             "a right one and a wrong one": (statement(begins=NOW), "a.b.c"), "a wrong one and a right one": ("a.b.c", statement(begins=NOW))}
    assert [name for name, stated in given.items() if answer(*stated) != nobody] == []
    written = capfd.readouterr()
    # A line for each request, and all of the refused ones say the same.
    lines = [{name: value for name, value in json.loads(line).items() if name not in ("time", "ms", "request_id")} for line in written.out.splitlines()]
    assert len(lines) == len(given) + 2 and all(line == lines[1] and "lab_id" not in line for line in lines[1:])
    assert written.err == "" and {record.name for record in caplog.records} <= {"asyncio", "httpx"}  # The test's own.


def test_every_character_of_a_statement_counts():
    """The last one of the signature, too: Python reads the same bytes from it and from the next in the alphabet."""
    text, keys = statement(begins=NOW), identity.load_keys(KEYS)
    assert identity.read_identity(text, keys, "production", NOW)
    changed = [text[:at] + ("B" if letter == "A" else chr(ord(letter) + 1)) + text[at + 1:] for at, letter in enumerate(text)]
    assert [at for at, other in enumerate(changed) if identity.read_identity(other, keys, "production", NOW)] == []


@pytest.mark.parametrize(("later", "opens"), [(-31, False), (-30, True), (0, True), (300, True), (330, True), (330.5, False), (331, False)])
def test_the_clocks_may_differ_by_half_a_minute(tmp_path, clock, later, opens):
    app = service(tmp_path)
    clock(NOW + later)
    assert ask(app, statement(begins=NOW)).status_code == (200 if opens else 401)


@pytest.mark.parametrize("role", ["owner", "admin", "member"])
def test_every_role_opens_the_analyses(tmp_path, role):
    assert signed_in(service(tmp_path), role=role).post("/v1/workspaces", json={"title": "w"}).status_code == 201


def test_a_key_is_replaced_while_people_work(tmp_path):
    """The new public key joins the old one, the relay signs with the new one, and the old one goes (contracts.md §7.3)."""
    new = Ed25519PrivateKey.generate()
    old_statement, new_statement = statement(), signed({"alg": "EdDSA", "kid": "new"}, claims(), new)
    for name, keys, opens in (("before", key_set(test=KEY), (200, 401)), ("both", key_set(test=KEY, new=new), (200, 200)),
                              ("after", key_set(new=new), (401, 200))):
        app = service(tmp_path / name, identity_keys=keys)
        assert (ask(app, old_statement).status_code, ask(app, new_statement).status_code) == opens, name
    # A key signs under its own name only.
    app = service(tmp_path / "names", identity_keys=key_set(test=KEY, new=new))
    assert ask(app, signed({"alg": "EdDSA", "kid": "test"}, claims(), new)).status_code == 401


def one_key(**changes):
    """A key of the set, with these parts instead; one that is `...` is missing."""
    return {name: value for name, value in {**json.loads(KEYS)["keys"][0], **changes}.items() if value is not ...}


NO_KEY_SETS = {
    "no text": "", "no JSON": "a-secret", "half of it": KEYS[:-1], "nothing": "null", "a word": '"keys"', "a list": json.dumps([one_key()]),
    "a key and no set": json.dumps(one_key()), "keys by their names": json.dumps({"keys": {"test": one_key()}}),
    **{name: json.dumps({"keys": found}) for name, found in {
        "an empty set": [], "a private key": [one_key(d=encoded(bytes(32)))], "a private key beside a public one": [one_key(), one_key(kid="b", d="")],
        "another curve": [one_key(crv="X25519")], "another kind": [one_key(kty="EC")], "a password": [{"kty": "oct", "kid": "test", "k": encoded(bytes(32))}],
        "a good key and another kind": [one_key(), one_key(kid="b", kty="RSA")], "two of one name": [one_key(), one_key(x=encoded(bytes(32)))],
        "a long name": [one_key(kid="a" * 65)], **{f"named {name!r}": [one_key(kid=name)] for name in ("", "a b", "test\n", 1, None, ..., ["test"])},
        "a short key": [one_key(x=encoded(bytes(31)))], "a long key": [one_key(x=encoded(bytes(33)))], "padding": [one_key(x=encoded(bytes(32)) + "=")],
        "another alphabet": [one_key(x="+" * 43)], **{f"x {value!r}": [one_key(x=value)] for value in ("", 1, None, ...)},
        "words": ["test"], "nested": [[one_key()]],
    }.items()},
}


@pytest.mark.parametrize("name", NO_KEY_SETS)
def test_a_key_set_that_is_not_one_of_public_keys_stops_the_start(name):
    """The error names the setting. Neither its text nor an earlier error that comes with it holds the value."""
    with pytest.raises(ValueError) as raised:
        identity.load_keys(NO_KEY_SETS[name])
    assert str(raised.value) == "cloud_setting_invalid: CYTELLECT_IDENTITY_KEYS"
    assert (raised.value.__cause__, raised.value.__context__) == (None, None)


def test_the_api_is_not_built_without_a_key(tmp_path):
    with pytest.raises(ValueError, match="^cloud_setting_invalid: CYTELLECT_IDENTITY_KEYS$"):
        service(tmp_path, identity_keys="")


# The routes

def local_apps(folder):
    """The API as a laboratory's own server, a PC and Docker Desktop run it: the app, and how a browser asks it."""
    web = folder / "web"
    web.mkdir()
    (web / "index.html").write_text("the screens", encoding="utf-8")
    here, docker = "http://127.0.0.1:8765", "http://127.0.0.1:3087"
    return {
        "server": (create_app(Settings(folder / "server", app_origin=ORIGIN)), {"base_url": ORIGIN, "headers": HEADERS}),
        "pc": (create_local_app(Settings(folder / "pc", app_origin=here, secure_cookies=False), web, 8765),
               {"base_url": here, "headers": {**HEADERS, "origin": here, "sec-fetch-site": "same-origin"}, "client": ("127.0.0.1", 45000)}),
        "docker": (create_app(Settings(folder / "docker", app_origin=docker, secure_cookies=False, desktop_owner=True)),
                   {"base_url": "http://127.0.0.1:8001", "headers": {**HEADERS, "origin": docker, "sec-fetch-site": "same-site"}}),
    }


def answered(app, browser, *, headers=None, cookies=None):
    """The routes that answer such a request with anything but 401, and their status. Each has a browser of its own: the cookie of
    one answer would speak for the next."""
    found = {}
    for route in app.routes:
        for method in getattr(route, "methods", None) or ():
            client = TestClient(app, **{**browser, "headers": {**browser["headers"], **(headers or {})}}, cookies=cookies)
            response = client.request(method, re.sub(r"{\w+}", NUMBER, route.path))
            if response.status_code != 401 or answers(response) != REFUSED:
                found[method, route.path] = response.status_code
    return found


# What answers a request that does not say who asks, and with which status. A route that joins one of these lists needs a reason:
# whoever finds the address can ask it.
# Asked by the machines that watch the service. The third names its caller by another token (test_cloud_maintenance.py), and the
# analysis containers show a ticket (test_cloud_worker_routes.py).
SERVICE = {("GET", "/v1/health"): 200, ("GET", "/v1/ready"): 200, ("POST", "/v1/internal/maintenance/tick"): 403,
           **{("POST", f"/v1/internal/worker/{name}"): 401 for name in ("start", "claim", "heartbeat", "outputs", "finish")}}
INVITED = {("GET", "/v1/health"): 200, ("POST", "/v1/invitations/redeem"): 422}  # An invitation says who asks.
OPEN_ROUTES = {
    "server": INVITED,
    # The one page of this computer that may ask gets the session of its owner here. Another address or site gets 403.
    "pc": {**INVITED, ("GET", "/v1/local/setup"): 200, ("GET", "/v1/local/session"): 200, ("POST", "/v1/local/session"): 200,
           ("GET", "/v1/local/first-run"): 200},
    "docker": {**INVITED, ("POST", "/v1/desktop/session"): 200},
}


def test_only_the_listed_routes_answer_a_request_that_does_not_say_who_asks(tmp_path):
    app = service(tmp_path / "service")
    browser = {"base_url": ORIGIN, "headers": HEADERS}
    assert len(app.routes) > 80 and answered(app, browser) == SERVICE
    assert {name: answered(*found) for name, found in local_apps(tmp_path).items()} == OPEN_ROUTES


def test_a_cookie_never_stands_in_for_a_statement(tmp_path):
    """The session is alive, and of the laboratory whose workspace it is. Nothing begins such a session in the Web service."""
    app = service(tmp_path)
    assert signed_in(app).post("/v1/workspaces", json={"title": "w"}).status_code == 201
    with app.state.store.transaction() as conn:
        conn.execute(sessions.insert().values(digest=digest("a-session"), owner=f"lab:{LAB}", expires=time.time() + 3600, revoked=False))
        conn.execute(update(workspaces).values(id=NUMBER))  # answered() asks for this one.
    assert signed_in(app).get(f"/v1/workspaces/{NUMBER}").status_code == 200
    browser, cookies = {"base_url": ORIGIN, "headers": HEADERS}, {app.state.settings.cookie_name: "a-session"}
    for headers in ({}, {HEADER: ""}, {HEADER: statement(environment="staging")}, {HEADER: statement(begins=int(time.time()) - 400)}):
        assert answered(app, browser, headers=headers, cookies=cookies) == SERVICE


def test_a_statement_never_stands_in_for_a_session_outside_the_web_service(tmp_path):
    for name, (app, browser) in local_apps(tmp_path).items():
        assert answered(app, browser, headers={HEADER: statement()}) == OPEN_ROUTES[name]
        # Nor does it take anything from one.
        with app.state.store.transaction() as conn:
            conn.execute(sessions.insert().values(digest=digest("a-session"), owner="someone", expires=time.time() + 3600, revoked=False))
        client = TestClient(app, **browser, cookies={app.state.settings.cookie_name: "a-session"})
        made = client.post("/v1/workspaces", json={"title": "w"}, headers={HEADER: "a.b.c"})
        row = app.state.store.one(workspaces, id=made.json()["id"])
        assert (made.status_code, row["owner"], row["lab_id"], row["created_by"]) == (201, "someone", None, None)


# Who reads the cookie of a session, with the reason. Who asks is for the first alone to say (principal.py).
READS_THE_COOKIE = {"principal.session_owner": "says who asks", "app.logout": "names the session that ends"}


def cookie_readers(source):
    """The functions of a module that read the cookies of a request."""
    tree = ast.parse(source)
    functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    lines = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr == "cookies"
             or isinstance(node, ast.Name) and node.id == "Cookie"
             or isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) and node.value.lower() in ("cookie", b"cookie")]
    return {min((found for found in functions if found.lineno <= line <= (found.end_lineno or 0)),
                key=lambda found: (found.end_lineno or 0) - found.lineno).name for line in lines}


def test_one_function_reads_who_asks_from_the_cookie():
    assert cookie_readers("def a(r):\n def b():\n  return r.cookies\n def c():\n  return r.headers['Cookie']\n return b") == {"b", "c"}
    assert cookie_readers("def a(session=Cookie()):\n return session\ndef b(scope):\n return dict(scope['headers'])[b'cookie']") == {"a", "b"}
    package = ROOT / "services/api/src/cytellect_api"
    assert {".".join((*path.relative_to(package).with_suffix("").parts, name)) for path in package.rglob("*.py")
            for name in cookie_readers(path.read_text(encoding="utf-8"))} == set(READS_THE_COOKIE)


def test_the_statement_is_read_once_for_a_request(tmp_path, monkeypatch):
    """An upload asks twice who sends it: before its body is read, and at its route."""
    app, read, original = service(tmp_path), [], identity.read_identity
    monkeypatch.setattr(identity, "read_identity", lambda *given: read.append(given[0]) or original(*given))
    client = signed_in(app)
    wid = client.post("/v1/workspaces", json={"title": "w"}).json()["id"]
    read.clear()
    assert client.post(f"/v1/workspaces/{wid}/tables", **UPLOAD).status_code == 201
    assert read == [client.headers[HEADER]]


def test_a_long_request_is_read_to_its_end_only_with_a_statement(tmp_path):
    """By the statement, like everything else: a cookie does not stand in for it."""
    app, long = service(tmp_path), {"json": {"title": "w", "ignored": "a" * 100_000}}
    known = signed_in(app).post("/v1/workspaces", **long)
    stranger = TestClient(app, base_url=ORIGIN, headers=HEADERS, cookies={app.state.settings.cookie_name: "a-session"})
    unknown = stranger.post("/v1/workspaces", **long)
    assert (unknown.status_code, unknown.json()) == (401, {"detail": "session_required"}) and known.status_code in (201, 422)


def test_the_layer_lies_around_all_that_ask_who_it_is(tmp_path):
    """Inside the one that writes the line of the request, which has its number and the laboratory. Outside the one
    that hands jobs over, which only sees requests of people who are known."""
    layers = [layer.cls.__name__ for layer in service(tmp_path).user_middleware]
    assert layers == ["Numbered", "Requests", "IdentityLayer", "HandsOver", "BaseHTTPMiddleware", "UploadGuardMiddleware", "CORSMiddleware"]


# The laboratory

def test_a_laboratory_opens_what_its_people_made_and_no_other_does(tmp_path):
    app = service(tmp_path)
    person, colleague, stranger = signed_in(app), signed_in(app, user=COLLEAGUE, role="admin"), signed_in(app, user=STRANGER, lab=OTHER_LAB)
    made = person.post("/v1/workspaces", json={"title": "w"})
    wid = made.json()["id"]
    assert made.status_code == 201 and not {"lab_id", "created_by"} & set(made.json())
    row = app.state.store.one(workspaces, id=wid)
    assert (row["owner"], row["lab_id"], row["created_by"]) == (f"lab:{LAB}", LAB, PERSON)
    assert lab_of(row["owner"]) == LAB and lab_of(NUMBER) is None  # As the owner is on a PC.

    for client in (person, colleague):
        assert client.get(f"/v1/workspaces/{wid}").json()["title"] == "w"
        assert [found["id"] for found in client.get("/v1/workspaces").json()] == [wid]
        assert client.post(f"/v1/workspaces/{wid}/tables", **UPLOAD).status_code == 201
    assert stranger.get("/v1/workspaces").json() == []
    # As a workspace that does not exist: nobody learns that this one does.
    known, unknown = stranger.get(f"/v1/workspaces/{wid}"), stranger.get(f"/v1/workspaces/{NUMBER}")
    assert answers(known) == NOT_FOUND and known.content == unknown.content
    assert colleague.delete(f"/v1/workspaces/{wid}").status_code == 200 and person.get("/v1/workspaces").json() == []


def test_a_request_for_the_work_of_another_laboratory_is_told_and_answered_as_before(tmp_path):
    """W22 of the plan records what `app.state.refused` is called with."""
    app, told = service(tmp_path), []
    app.state.refused = told.append  # After the app is built, as W22 does.
    person, stranger = signed_in(app), signed_in(app, user=STRANGER, lab=OTHER_LAB)
    wid, own = (client.post("/v1/workspaces", json={"title": "w"}).json()["id"] for client in (person, stranger))
    with app.state.store.transaction() as conn:
        conn.execute(fields.insert().values(id="f", workspace_id=wid, metadata={}, image_info={}, synthetic=False))
        conn.execute(revisions.insert().values(id="r", workspace_id=wid, config={}, state="queued", reviewed=False, created=0.0))
        conn.execute(jobs.insert().values(id="j", workspace_id=wid, revision_id="r", kind="analysis", state="queued", payload={}, created=0.0, attempts=0))
        conn.execute(tables.insert().values(id="t", workspace_id=wid, metadata={}, row_count=0, created=0.0))
    # By its number, by that of something in it, and with an upload.
    asked = [("GET", f"/v1/workspaces/{wid}", {}), ("DELETE", f"/v1/workspaces/{wid}", {}), ("GET", "/v1/fields/f/preview", {}), ("GET", "/v1/revisions/r", {}),
             ("POST", "/v1/jobs/j/cancel", {}), ("POST", "/v1/tables/t/statistics", {"json": {"baseline": "a", "comparisons": [["b", "a"]]}}),
             ("POST", f"/v1/workspaces/{wid}/tables", UPLOAD), ("POST", f"/v1/workspaces/{wid}/region-fields", UPLOAD)]
    for method, path, body in asked:
        assert answers(stranger.request(method, path, **body)) == NOT_FOUND, path
    assert told == [wid] * len(asked) and app.state.store.one(jobs, id="j")["state"] == "queued"
    # The deleted one is still another laboratory's.
    assert person.delete(f"/v1/workspaces/{wid}").status_code == 200
    assert answers(stranger.get(f"/v1/workspaces/{wid}")) == NOT_FOUND and told[len(asked):] == [wid]
    told.clear()
    for client, path in ((stranger, own), (stranger, NUMBER), (person, wid), (person, NUMBER)):
        for method, rest, body in (("GET", "", {}), ("POST", "/tables", UPLOAD)):
            client.request(method, f"/v1/workspaces/{path}{rest}", **body)
    assert told == []
