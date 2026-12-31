"""Every route of the API in the Web service, asked by four: the person who made the work, a colleague, someone of another laboratory, and
someone who does not say who they are. The first and the third represent their laboratories (`owner`): nobody may do more. route_access_cases.py holds what is sent and says how a route is added.

The analyses are of registered public images: BBBC039 with its published outlines, which stand in for the detection of nuclei, and
BBBC013. The groups and cultures of their comparison are made up (合成), as are the numbers of the results of the first releases, which
hold none: nothing here says anything about detection or biology.
"""

import json
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.discussion_contracts import DiscussionDraft, ValidatedDiscussion
from cytellect_analysis.regions import Id
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import (
    assistant_messages,
    digest,
    fields,
    jobs,
    meta,
    result_discussions,
    retention_policy,
    revisions,
    sessions,
    uid,
    workspace_selections,
)
from cytellect_api.imports import LocalArrivals
from cytellect_api.storage import write_json
from cytellect_showcase._executor import run_job
from cytellect_worker import regions
from fastapi.testclient import TestClient
from route_access_cases import (
    ANALYSIS,
    CASES,
    CHANNELS,
    COMPARISON,
    EARLY_ANALYSIS,
    FIRST_COMPARISON,
    FOREIGN,
    HERE,
    IN_PATHS,
    INTERNAL,
    NO_NUMBERS,
    NUCLEOLI,
    NUMBERS,
    OPEN,
    SPECIFICATION,
    TABLE,
    Case,
)
from sqlalchemy import delete, insert, select
from statements import COLLEAGUE, LAB, OTHER_LAB, PERSON, STRANGER
from test_cloud_app import HEADERS, ORIGIN, answers, operations, service, signed_in
from test_cloud_setup import as_somebody, first, let_in, placed, setup, value_of  # noqa: F401
from test_public_bbbc039 import benchmark

ROOT = Path(__file__).resolve().parents[1]
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


def filled(value, numbers):
    """A part of the table with the numbers in place of their names."""
    if isinstance(value, dict):
        return {filled(name, numbers): filled(one, numbers) for name, one in value.items()}
    if isinstance(value, list):
        return [filled(one, numbers) for one in value]
    return numbers[value[1:-1]] if isinstance(value, str) and value[:1] == "{" and value[1:-1] in numbers else value


def ask(client, method, path, case, numbers, *, of=None, given=None, about=None, instead=None):
    """The answer to a row of the table about the work with these numbers. `given`: what is sent in place of parts of it. `about`: the
    numbers for what is sent, where they are not those of the path. `instead`: numbers for parts of the path, by their names there."""
    chosen = {**case.of, **(of or {})}

    def number(found):
        name = found[1]
        if name in (instead or {}):
            return instead[name]
        return "0" if name == "number" else chosen[name] if name == "name" else numbers[chosen.get(name, IN_PATHS.get(name))]

    request = filled({"params": case.params, "json": case.json}, about or numbers)
    if given is not None:
        where = "json" if case.json is not None else "params"
        request[where] = {**request[where], **given}
    return client.request(method, re.sub(r"{(\w+)}", number, path), files=case.files or None, data=case.data or None, content=case.content, **request)


# The work of two laboratories

class Arrivals(LocalArrivals):
    """The files that a researcher chose, on the disk, with answers for the two routes that the browser sends by."""

    def addresses(self, record, numbers):
        return [{"number": number, "received": 0, "url_expires": 0, "parts": []} for number in numbers]

    def arrived(self, record, numbers, _contents):
        return [{"number": number, "received": 0, "bytes": record["files"][number]["bytes"]} for number in numbers]


class Laboratories:
    """The API of the Web service over the work of two laboratories, which is the same but for its numbers. `mine` and `theirs`: the
    numbers of what is in NUMBERS, by name."""

    def __init__(self, folder):
        self.app = service(folder)
        self.store, self.settings = self.app.state.store, self.app.state.settings
        # A file comes from the object storage of the service, which gives an address for it (test_cloud_publish.py). Here nobody opens it.
        self.store.files.link = lambda *parts: {"url": f"https://storage.example/{parts[-1]}", "expires": 0}
        # Nor does a file come there: the two routes that the browser sends by ask it (test_cloud_arrivals.py).
        self.store.files.arrivals, self.store.files.on_disk = Arrivals(self.store), False
        self.mine = self.made()
        self.theirs = self.copied()
        self.saved, self.rows = folder / "saved", self.now()
        for part in self.store.root.glob("workspaces/*/imports"):
            shutil.copytree(part, self.saved / part.relative_to(self.store.root))

    def person(self):
        return signed_in(self.app, role="owner")

    def colleague(self):
        return signed_in(self.app, user=COLLEAGUE)

    def stranger(self):
        return signed_in(self.app, user=STRANGER, lab=OTHER_LAB, role="owner")

    def nobody(self):
        return TestClient(self.app, base_url=ORIGIN, headers=HEADERS)

    # --- the state ---

    def now(self):
        with self.store.read() as conn:
            return {table: [dict(row) for row in conn.execute(select(table).order_by(*table.primary_key.columns)).mappings()]
                    for table in meta.sorted_tables if table is not retention_policy}

    def back(self):
        """All rows as they were made, and the files that a request can take away, so that each finds the same."""
        if self.now() != self.rows:
            with self.store.transaction() as conn:
                for table in reversed(self.rows):
                    conn.execute(delete(table))
                for table, rows in self.rows.items():
                    for row in rows:
                        conn.execute(insert(table).values({name: value for name, value in row.items() if value is not None}))
        for part in self.saved.glob("workspaces/*/imports"):
            there = self.store.root / part.relative_to(self.saved)
            shutil.rmtree(there, ignore_errors=True)
            shutil.copytree(part, there, dirs_exist_ok=True)

    def ended(self, response):
        """How the job ends that this answer has queued, if it is one: with which error, or for which of its images there is no result."""
        if response.status_code != 202 or response.json()["job_id"] is None:  # An import that nobody has begun to read has none.
            return None
        assert run_job(self.store, self.settings, self.store.claim())
        job = self.store.one(jobs, id=response.json()["job_id"])
        made = self.store.one(revisions, id=job["revision_id"])
        return job["state"], job["error"], made and (made["outcome"] or {}).get("failures")

    # --- what is made ---

    def made(self):
        client = self.person()

        def post(url, status=202, by=client, **request):
            response = by.post(f"/v1/{url}", **request)
            assert response.status_code == status, (url, response.text)
            return response.json()

        def run(url, **request):
            queued = post(url, **request)
            assert run_job(self.store, self.settings, self.store.claim())
            job = self.store.one(jobs, id=queued["job_id"])
            assert job["state"] == "succeeded", (url, job["error"])
            return queued

        wid, by = post("workspaces", 201, json={"title": "w"})["id"], self.on_a_pc()
        images, outlines = [], {}
        for index, item in enumerate(benchmark.verify()["images"][:4]):
            path = benchmark.FIXTURE / item["image"]["path"]
            outlines[tifffile.imread(path).tobytes()] = benchmark.decode_ground_truth(benchmark.FIXTURE / item["mask"]["path"]).astype(np.uint32)
            images.append(post(f"workspaces/{wid}/region-fields", 201, by=by, files={"ch0": ("image.tif", path.read_bytes(), "image/tiff")}, data={"specification": json.dumps({
                "channels": [{"channel_id": "dna", "label": "DNA", "stain": "Hoechst", "identity_confirmed": True}],
                "metadata": {"condition": "AABB"[index], "experimental_unit": f"culture-{index}", "sample": f"sample-{index}", "acquisition_date": "batch-1"}})})["id"])
        for part, body in (("channel-assignments", {**CHANNELS, "version": 0}), ("analysis-spec", {"version": 0, "spec": SPECIFICATION})):
            assert client.put(f"/v1/workspaces/{wid}/{part}", json=body).status_code == 200
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(regions, "detect_nuclei", lambda image, parameters, *_, **__: (outlines[image.tobytes()].copy(), {
                "nuclear_detector_protocol_version": "1.0.0", "model": parameters.model, "model_sha256": "a" * 64, "parameters": parameters.model_dump(mode="json")}))
            single = run(f"workspaces/{wid}/region-analyses", json={**ANALYSIS, "field_ids": images[:1]})["revision_id"]
            nucleoli = run(f"workspaces/{wid}/region-analyses", json={**ANALYSIS, "field_ids": images[:1], "recipe": filled(NUCLEOLI, {"single": single})})["revision_id"]
            measured = run(f"workspaces/{wid}/region-analyses", json={**ANALYSIS, "field_ids": images})["revision_id"]
        post(f"revisions/{measured}/review", 200, json={})
        compared = run(f"revisions/{measured}/region-comparisons", json=FIRST_COMPARISON)["job_id"]
        comparison = run(f"revisions/{measured}/common-statistics?figure=screen", json=COMPARISON)["job_id"]
        figure = run(f"jobs/{comparison}/figure-render", json={"request_id": "1", "plot": {"y_label": "DNA"}})["job_id"]
        export = run(f"revisions/{measured}/export")["job_id"]
        begun = post(f"workspaces/{wid}/runs", json={"request_id": "1", "spec_version": 1, "target": "nuclei", "field_ids": images[:1]})["id"]
        table = post(f"workspaces/{wid}/tables", 201, files={"file": ("table.csv", TABLE, "text/csv")})["table_id"]
        chosen, message, now = uid(), uid(), time.time()
        discussion = ValidatedDiscussion(context_sha256="0" * 64, model="none", draft=DiscussionDraft(implications=["-"])).model_dump(mode="json")
        with self.store.transaction() as conn:
            conn.execute(delete(workspace_selections))  # The run has saved one, and a set of results needs all that it names.
            conn.execute(revisions.insert().values(id=chosen, workspace_id=wid, state="succeeded", reviewed=False, created=now, config={
                "analysis_kind": "region-2d", "field_ids": images, "workspace_selection": {"version": 1, "entries": [{"id": images[0], "field_id": images[0]}]}}))
            conn.execute(assistant_messages.insert().values(id=message, workspace_id=wid, created=now, text="area", state="failed", effect="none", reasons=[]))
            conn.execute(result_discussions.insert().values(id=uid(), workspace_id=wid, job_id=comparison, cache_key="1", request_id="1", state="complete", created=now, lease_until=0.0,
                                                                discussion=discussion))
        return {"workspace": wid, **dict(zip(("field", "second", "third", "fourth"), images, strict=True)), "fields": images, "revision": measured, "single": single, "nucleoli": nucleoli, "chosen": chosen, "job": comparison,
                "first_comparison": compared, "figure": figure, "export": export, "table": table, "run": begun, "message": message, **self.early(post, by, wid, images[3])}

    def on_a_pc(self):
        """For what nothing makes in the Web service (REMOVED_ROUTES of cloud/app.py): the same person at the API of a PC, on the same data."""
        here = "http://127.0.0.1:8765"
        pc = create_app(Settings(self.settings.data_dir, app_origin=here, secure_cookies=False, workspace_retention_mode="manual"))
        with self.store.transaction() as conn:
            conn.execute(sessions.insert().values(digest=digest("a-session"), owner=f"lab:{LAB}", expires=time.time() + 3600, revoked=False))
        return TestClient(pc, base_url=here, headers={**HEADERS, "origin": here}, cookies={pc.state.settings.cookie_name: "a-session"})

    def early(self, post, by, wid, imported):
        """Imports, and an analysis of the first releases."""
        files, read = (post(f"workspaces/{wid}/imports", by=by, json={"client_import_id": uid(), "files": [{"path": "image.tif", "bytes": 1}]})["id"] for _ in range(2))
        early, public = post("workspaces", 201, json={"title": "early"})["id"], ROOT / "fixtures/public/bbbc013"
        fid = post(f"workspaces/{early}/fields", 201, by=by, data={"metadata": json.dumps({"condition": "A", "experimental_unit": "1", "sample": "1", "acquisition_date": "1"})},
                   files={role: (f"{role}.tif", (public / f"A01-{role}.tif").read_bytes(), "image/tiff") for role in ("dapi", "gfp")})["id"]
        own = {"early_workspace": early, "early_field": fid}
        for name in ("early_other", "early_revision"):
            own[name] = post(f"workspaces/{early}/analyses", json=filled(EARLY_ANALYSIS, own))["revision_id"]
        with self.store.transaction() as conn:
            conn.execute(jobs.update().where(jobs.c.workspace_id == early).values(state="cancelled"))
            conn.execute(fields.update().where(fields.c.id == imported).values(import_id=read, import_key="0:image", import_form="tif", import_path="image.tif", made_of={"parts": []}))
            for name in ("early_other", "early_revision"):
                conn.execute(revisions.update().where(revisions.c.id == own[name]).values(state="succeeded", reviewed=True, result_dir=f"results/{own[name]}"))
        for name in ("early_other", "early_revision"):
            write_json(self.store.safe_path("results", own[name]) / "measurements.json", {"cells": [], "field_failures": [], "exclusions": []})
        by.app.state.store.engine.dispose()
        return {**own, "import": files, "import_read": read}

    def copied(self):
        """The same work of the other laboratory. Every number in it is another one."""
        others = {LAB: OTHER_LAB, PERSON: STRANGER}

        def other(text):
            return UUID.sub(lambda found: others.setdefault(found[0], uid()), text)

        for path in sorted(path for part in ("workspaces", "runs", "results") for path in (self.store.root / part).rglob("*")):
            there = self.store.root / other(path.relative_to(self.store.root).as_posix())
            if path.is_dir():
                there.mkdir(parents=True, exist_ok=True)
            elif path.suffix == ".json":
                there.write_bytes(other(path.read_text(encoding="utf-8")).encode())
            else:
                shutil.copyfile(path, there)
        with self.store.transaction() as conn:
            for table in meta.sorted_tables:
                if table not in (retention_policy, sessions):
                    for row in conn.execute(select(table)).mappings().all():
                        conn.execute(insert(table).values(json.loads(other(json.dumps({name: value for name, value in row.items() if value is not None})))))
        theirs = json.loads(other(json.dumps(self.mine)))
        for name in ("import", "import_read"):  # Its folder has the beginning of its number.
            (imports := self.store.root / "workspaces" / theirs["workspace"] / "imports").joinpath(self.mine[name][:8]).rename(imports / theirs[name][:8])
        self.others = {*others.values()}
        return theirs

    def tells(self, response):
        """The numbers of the other laboratory in an answer."""
        return self.others & {*UUID.findall(f"{response.headers}{response.content.decode('latin-1')}")}


@pytest.fixture(scope="module")
def laboratories(tmp_path_factory):
    made = Laboratories(tmp_path_factory.mktemp("laboratories"))
    yield made
    made.store.engine.dispose()


@pytest.fixture
def labs(laboratories):
    laboratories.back()
    return laboratories


# The table is whole

def uncovered(app):
    """The routes of the API without a row, and the rows without a route."""
    asked = [*CASES, *OPEN, *INTERNAL]
    assert not [route for route, times in Counter(asked).items() if times > 1]
    routes = {(method, path) for method, path in operations(app) if method in METHODS}
    return routes - {*asked}, {*asked} - routes


def items(app):
    """What the body and the query of each route can name: {(method, path): {(the name, as `images.field_id`, whether it has the form of a
    number)}}."""
    contract = app.openapi()
    models = contract["components"]["schemas"]

    def is_id(schema):
        """The type `Id` of the contract, or a list or dictionary of them."""
        return isinstance(schema, dict) and (schema.get("pattern") == "^[A-Za-z0-9_-]+$" or any(map(is_id, [
            *schema.get("anyOf", ()), *schema.get("patternProperties", {}).values(), schema.get("items"), schema.get("additionalProperties")])))

    def within(schema, before, seen):
        if not isinstance(schema, dict):
            return
        if "$ref" in schema:
            name = schema["$ref"].split("/")[-1]
            if name not in seen:
                yield from within(models[name], before, {*seen, name})
            return
        for name, inner in schema.get("properties", {}).items():
            yield f"{before}{name}", is_id(inner)
            yield from within(inner, f"{before}{name}.", seen)
        for inner in [*(one for kind in ("anyOf", "oneOf", "allOf", "prefixItems") for one in schema.get(kind, ())),
                      *schema.get("patternProperties", {}).values(), schema.get("items"), schema.get("additionalProperties")]:
            yield from within(inner, before, seen)

    return {(method.upper(), path): {(one["name"], is_id(one["schema"])) for one in route.get("parameters", ()) if one["in"] != "path"} | {
        name for sent in route.get("requestBody", {}).get("content", {}).values() for name in within(sent["schema"], "", set())}
        for path, methods in contract["paths"].items() for method, route in methods.items()}


NUMBER = re.compile(r"(.+_)?ids?|.+_fields|reuse_revision|target_revisions|left_out")


def reasons(path, name):
    """The entries of NO_NUMBERS for this name on this route."""
    return {name.split(".")[-1], name, f"{path} {name}"} & {*NO_NUMBERS}


def unnamed(app):
    """The numbers in a body or a query without an entry in FOREIGN, and the entries without such a number."""
    found = {(*route, name) for route, names in items(app).items() for name, is_id in names
             if (is_id or NUMBER.fullmatch(name.split(".")[-1])) and not reasons(route[1], name)}
    entries = {(*route, name) for route, names in FOREIGN.items() for name in names}
    return found - entries, entries - found


def hidden(app):
    """The routes that the contract does not show, whose numbers unnamed() cannot see, but those that name nobody's work."""
    return {(method, route.path) for route in app.routes if not route.include_in_schema for method in route.methods & METHODS} - {*OPEN, *INTERNAL}


def test_every_route_has_a_case(tmp_path):
    app = service(tmp_path)
    assert uncovered(app) == (set(), set()), "route_access_cases.py says how a route is added"
    assert unnamed(app) == (set(), set()), "route_access_cases.py says how a number in a body or a query is added"
    assert hidden(app) == set(), "only a route of OPEN or INTERNAL can be left out of the contract"
    assert set().union(*(reasons(path, name) for (_, path), names in items(app).items() for name, _ in names)) == {*NO_NUMBERS}  # One that is gone leaves the list.
    used = {*IN_PATHS.values(), *(name for case in CASES.values() for part, name in case.of.items() if part != "name"),
            *(at.number for entries in FOREIGN.values() for at in entries.values())}
    assert used <= {*NUMBERS}


def test_a_route_or_a_number_without_a_row_is_found(tmp_path):
    app = service(tmp_path)

    @app.get("/v1/workspaces/{wid}/new")
    def new(wid: str, other_revision_id: str, run_id: str, picture: Id):
        return {}

    @app.get("/v1/workspaces/{wid}/secret", include_in_schema=False)
    def secret(wid: str):
        return {}

    app.router.routes.remove(next(route for route in app.router.routes if getattr(route, "path", "") == "/v1/workspaces/{wid}/current"))
    (added, gone), (number, without) = uncovered(app), unnamed(app)
    assert ("GET", "/v1/workspaces/{wid}/new") in added and ("POST", "/v1/workspaces/{wid}/current") in gone
    assert hidden(app) == {("GET", "/v1/workspaces/{wid}/secret")}
    assert {("GET", "/v1/workspaces/{wid}/new", name) for name in ("other_revision_id", "run_id", "picture")} <= number and ("POST", "/v1/workspaces/{wid}/current", "revision_id") in without


# Who asks

def named(route):
    return " ".join(route)


@pytest.mark.parametrize("route", CASES, ids=named)
def test_four_callers(labs, route):
    case = CASES[route]
    answer = ask(labs.stranger(), *route, case, labs.mine)
    assert answer.status_code == 404 and answer.json().keys() == {"detail"} and re.fullmatch(r"[a-z]+(_[a-z]+)*_not_found", answer.json()["detail"]), answer.text
    assert answers(ask(labs.nobody(), *route, case, labs.mine)) == (401, "session_required")
    assert labs.now() == labs.rows  # Neither has changed anything.
    own = ask(labs.person(), *route, case, labs.mine)
    # Not refused for who asks or for the form, and answered: 503 is that of the AI, which is off here.
    assert own.status_code not in (401, 403, 404) and (own.status_code < 500 or own.json() == {"detail": "proposal_service_disabled"}), own.text
    assert own.status_code < 400 or own.json()["detail"] != "invalid_request_parameters"
    labs.back()
    colleague = ask(labs.colleague(), *route, case, labs.mine)
    assert colleague.status_code == own.status_code
    assert labs.tells(own) == labs.tells(colleague) == set()  # Their own work, and nothing of the other laboratory's.


def behind_the_first():
    """The numbers in a path behind its first one: {"method path name": (the route, its name)}."""
    return {f"{named(route)} {name}": (route, name) for route in CASES
            for name in [name for name in re.findall(r"{(\w+)}", route[1]) if name in IN_PATHS][1:]}


@pytest.mark.parametrize("which", behind_the_first())
def test_a_second_number_in_a_path_belongs_to_the_first(labs, which):
    """Behind the number of their own work: one of another laboratory's work, one that does not exist, and one of their own."""
    route, name = behind_the_first()[which]
    kind = CASES[route].of.get(name, IN_PATHS[name])

    def sent(number):
        return ask(labs.person(), *route, CASES[route], labs.mine, instead={name: number})

    foreign, unknown = sent(labs.theirs[kind]), sent(uid())
    assert (foreign.status_code, unknown.status_code) == (404, 404), (foreign.text, unknown.text)
    assert labs.tells(foreign) <= {labs.theirs[kind]} and labs.now() == labs.rows
    own = sent(labs.mine[kind])
    assert own.status_code < 500 and own.status_code != 404, own.text


def test_what_names_no_work_says_nothing_of_another_laboratory(labs):
    own = {found for number in labs.mine.values() for found in (number if isinstance(number, list) else [number])}
    for route, about in OPEN.items():
        assert about.reason
        answer, nobody = ask(labs.stranger(), *route, about.case, {}), ask(labs.nobody(), *route, about.case, {})
        assert (answer.status_code, nobody.status_code) == (about.status, about.nobody), (route, answer.text, nobody.text)
        assert about.nobody == 200 or answers(nobody) == (401, "session_required")
        assert not own & {*UUID.findall(answer.text)}, route
        labs.back()
    listed = [{one["id"] for one in client.get("/v1/workspaces").json()} for client in (labs.person(), labs.colleague(), labs.stranger())]
    assert listed == [{numbers["workspace"], numbers["early_workspace"]} for numbers in (labs.mine, labs.mine, labs.theirs)]


def test_the_routes_of_the_machines_open_for_no_person(labs):
    for route, status in INTERNAL.items():
        assert route[1].startswith("/v1/internal/") and status in (401, 403)
        assert [ask(client, *route, Case(), {}).status_code for client in (labs.nobody(), labs.person())] == [status] * 2, route


@pytest.mark.parametrize(("route", "name"), [(route, name) for route, entries in FOREIGN.items() for name in entries], ids=lambda value: value if isinstance(value, str) else named(value))
def test_ids_in_bodies_answer_like_unknown_ids(labs, route, name):
    """In a request about their own work: a number of another laboratory's work, one that does not exist, and one of their own."""
    at, person = FOREIGN[route][name], labs.person()

    def sent(number):
        labs.back()
        return ask(person, *route, CASES[route] if route in CASES else OPEN[route].case, labs.mine, of=at.of, given=filled(at.given, {**labs.mine, HERE[1:-1]: number}))

    def said(response):
        return response.status_code, response.is_success or response.json()["detail"]

    (foreign, ends), (unknown, ends_too), (own, own_ends) = (
        (answer := sent(number), labs.ended(answer) if at.unread or at.later else None) for number in (labs.theirs[at.number], uid(), labs.mine[at.number]))
    assert said(foreign)[1] != "invalid_request_parameters" and foreign.status_code == unknown.status_code, (foreign.text, unknown.text)
    assert labs.tells(foreign) <= {labs.theirs[at.number]}
    if at.unread or at.later:
        assert said(foreign) == said(unknown) == said(own) and ends == ends_too and (own_ends != ends or not at.later), (ends, ends_too, own_ends)
    else:
        assert not foreign.is_success and said(own) != said(unknown), (own.text, unknown.text)


@pytest.mark.parametrize("route", [route for route, case in CASES.items() if filled([case.params, case.json], dict.fromkeys(NUMBERS)) != [case.params, case.json]], ids=named)
def test_a_body_that_is_all_about_another_laboratory_answers_like_unknown_ids(labs, route):
    """An image with its own result, as a check of one by the other would let it pass."""
    foreign, unknown = (ask(labs.person(), *route, CASES[route], labs.mine, about=numbers) for numbers in (
        labs.theirs, {name: [uid() for _ in number] if isinstance(number, list) else uid() for name, number in labs.theirs.items()}))
    assert not foreign.is_success and foreign.status_code == unknown.status_code, (foreign.text, unknown.text)
    assert labs.now() == labs.rows


def test_a_job_takes_no_nucleoli_of_another_laboratory_that_fit_in_every_other_point(labs):
    """No other one has nucleoli of the same nuclei and image, so here a copy of one's own is said to be of another analysis: only whose
    it is speaks against it."""
    route, name = ("POST", "/v1/workspaces/{wid}/region-analyses"), "recipe.nucleolar_revision_id"
    ends = []
    for owner in (labs.mine, labs.theirs):
        labs.back()
        copy = {**labs.store.one(revisions, id=labs.mine["nucleoli"]), "id": uid(), "workspace_id": owner["workspace"]}
        with labs.store.transaction() as conn:
            conn.execute(insert(revisions).values(copy))
        ends.append(labs.ended(ask(labs.person(), *route, CASES[route], labs.mine, given=filled(FOREIGN[route][name].given, {**labs.mine, HERE[1:-1]: copy["id"]}))))
    assert ends == [("succeeded", None, {}), ("succeeded", None, {labs.mine["field"]: "compartment_nucleolar_source_invalid"})]


# The test-only person of staging, from the owner's command to the API

@pytest.mark.skipif(sys.platform == "win32", reason="the setup runs in Google's Cloud Shell, which is Linux")
def test_the_check_person_reaches_nothing_of_the_laboratory_of_a_person(labs, placed, monkeypatch):  # noqa: F811
    """scripts/cloud_setup.py registers both. What the relay finds behind the session that is shown goes into the statement: that the relay
    writes this and no more is in services/proposal-worker/src/web-sessions.test.ts."""
    as_somebody(placed, "researcher@example.ac.jp")
    with monkeypatch.context() as patch:
        patch.setattr(placed.tool.uuid, "uuid4", lambda: LAB)  # Theirs is the laboratory of the work here.
        assert placed.run("person") == 0, placed.words
    assert placed.run("check-person") == 0, placed.words
    _, user, _, role, lab, _ = let_in(placed, value_of(placed))
    assert role == "owner" and lab not in (LAB, OTHER_LAB)
    checker, given = signed_in(labs.app, user=user, lab=lab, role=role), []
    # The addresses with which a browser gets a file from the storage, and sends one there.
    monkeypatch.setattr(labs.store.files, "link", lambda *parts: given.append(parts))
    monkeypatch.setattr(Arrivals, "addresses", lambda *asked: given.append(asked))
    for route, case in CASES.items():
        answer = ask(checker, *route, case, labs.mine)
        assert answer.status_code == 404 and re.fullmatch(r"[a-z]+(_[a-z]+)*_not_found", answer.json()["detail"]), (route, answer.text)
    assert labs.now() == labs.rows and not given and checker.get("/v1/workspaces").json() == []

    # Beside work of their own, which is as closed to the others.
    own = checker.post("/v1/workspaces", json={"title": "確認"}).json()["id"]
    rows = labs.now()
    for route, name in behind_the_first().values():
        answer = ask(checker, *route, CASES[route], {**labs.mine, "workspace": own})
        assert answer.status_code == 404, (route, name, answer.text)
    assert labs.now() == rows and not given and [one["id"] for one in checker.get("/v1/workspaces").json()] == [own]
    assert [client.get(f"/v1/workspaces/{own}").status_code for client in (checker, labs.person(), labs.stranger())] == [200, 404, 404]
