"""One request corrects an outline, measures it and adopts it, or leaves nothing (cytellect_api/region_corrections.py).

The image is a registered public one (BBBC013) with the outlines that were saved for it. What a detector would find is given."""
import gc
import json
import threading
import time
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from cytellect_analysis.masks import region_boxes
from cytellect_api import region_corrections
from cytellect_api.columns import Columns
from cytellect_api.db import (
    CommitUnanswered,
    attempts,
    jobs,
    revisions,
    service_flags,
    uid,
    workspace_selections,
    workspaces,
)
from cytellect_api.files import LocalFiles, StorageError
from cytellect_worker import leftovers, regions
from cytellect_worker.main import cleanup
from fake_s3 import FakeS3
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from sqlalchemy import update
from test_api_worker import HEADERS
from test_region_api import tiff_bytes
from test_region_corrections import POLICIES, dark_parts, free_square, public_field, shrunk
from test_saved_files import Workspace
from web_service import Service

SWITCHES = ",", "measurement,corrections"


@pytest.fixture(scope="module")
def image():
    planes, nuclei = public_field("many")
    return SimpleNamespace(planes=planes, nuclei=nuclei, nucleoli=dark_parts(planes["dna"], nuclei))


@pytest.fixture(autouse=True)
def detectors(image, monkeypatch):
    states = {str(nucleus): "candidate" if (image.nucleoli[image.nuclei == nucleus] > 0).any() else "no_candidate" for nucleus in region_boxes(image.nuclei)}
    monkeypatch.setattr(regions, "detect_nuclei", lambda *_, **__: (image.nuclei.copy(), {"engine": "saved outlines"}))
    monkeypatch.setattr(regions, "detect_cellpose", lambda *_, **__: (image.nuclei.copy(), {"engine": "saved outlines"}))
    monkeypatch.setattr(regions, "detect_compartments", lambda *, nuclei, **_: (
        {"nucleoli": image.nucleoli.copy(), "nucleoplasm": np.where(image.nucleoli, 0, nuclei)}, {"nucleolar_states": states}))
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", SWITCHES[1])


class Page:
    """An analysis of the image as a page of the screen has it: what is adopted, and the two versions that it has read."""

    def __init__(self, space, image, measurement="raw", targets=("nuclei", "nucleoli", "nucleoplasm")):
        self.space, self.store, self.measurement, self.at, self.names = space, space.store, measurement, {}, {}
        self.fid = space.post(f"workspaces/{space.id}/region-fields", 201, data={"specification": json.dumps({"version": "1.1.0", "channels": [
            {"channel_id": cid, "label": cid, "stain": "Hoechst" if cid == "dna" else "GFP", "identity_confirmed": True} for cid in image.planes]})},
            files={f"ch{index}": (f"{cid}.tif", tiff_bytes(plane), "image/tiff") for index, (cid, plane) in enumerate(image.planes.items())})["id"]
        for target in targets:
            self.measured(target)
        self.version = self.selection()["version"]

    def get(self, url, **query):
        answer = self.space.client.get(f"/v1/{url}", params=query)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def selection(self):
        return self.get(f"workspaces/{self.space.id}/selection")

    def entry(self):
        return next(entry for entry in self.selection()["entries"] if entry["field_id"] == self.fid)

    def adopt(self, rid):
        """As the page does today."""
        selection = self.selection()
        for entry in selection["entries"]:
            entry["revision_id"] = rid if entry["field_id"] == self.fid else entry["revision_id"]
        self.space.post(f"workspaces/{self.space.id}/selection", 200, json=selection)

    def measured(self, target):
        stain = {"region_set_id": target, "label": target, "compartment": target, "source": "fiji_nuclear_compartment", "version": "1.2.0",
                 "nuclear_channel_id": "dna", "defining_channel_id": "gfp", "nuclear_revision_id": self.at.get("nuclei")}
        recipe = ({"version": "1.1.0", "region_set_id": "nuclei", "label": "nuclei", "source": "stardist_nuclear", "defining_channel_id": "dna",
                   "nuclear_stain_confirmed": True} if target == "nuclei" else
                  regions.RegionCellposeRecipe(defining_channel_id="gfp", nuclear_revision_id=self.at["nuclei"], nuclear_channel_id="dna").model_dump(mode="json")
                  if target == "cell" else
                  regions.RegionCompartmentRecipe(**{key: value for key, value in stain.items() if key not in ("version", "source")}, **(
                      {"nucleolar_revision_id": self.at["nucleoli"]} if target == "nucleoplasm" else {})).model_dump(mode="json"))
        policy = POLICIES[self.measurement]
        self.at[target] = self.space.run(f"workspaces/{self.space.id}/region-analyses", json={
            "field_ids": [self.fid], "recipe": recipe, "measurement": policy})[0]["revision_id"]
        self.adopt(self.at[target])

    def labels(self, target):
        return np.load(self.store.files.get(self.store.one(revisions, id=self.at[target])["result_dir"], self.fid, "labels.npy"))

    def request(self, target, operation, ids=(), polygon=(), **changes):
        rid = self.at[target]
        return {"field_id": self.fid, "region_set_id": target, "operation": operation, "ids": [int(number) for number in ids],
                "polygon": [[float(x), float(y)] for x, y in polygon], "reason": "out of focus" if operation == "exclude" else None,
                "expected_mask_revision_id": self.get(f"revisions/{rid}/region-result", field_id=self.fid)["masks"]["metadata"]["mask_revision_id"],
                "selection_version": self.version, "channel_assignment_version": 0, **changes}

    def send(self, target, body, client=None):
        return (client or self.space.client).post(f"/v1/revisions/{self.at[target]}/region-corrections", json=body, headers={} if isinstance(self.space, Service) else HEADERS)

    def correct(self, target, *change, **changes):
        """The one request. The page then shows what the answer says."""
        answer = self.send(target, self.request(target, *change, **changes))
        assert answer.status_code == 200, answer.text
        return self.shows(answer.json())

    def shows(self, said):
        self.version = said["selection"]["version"]
        for dropped in said["dropped"]:
            assert self.at.pop(dropped["target"]) == dropped["revision_id"]
        self.at.update({result["target"]: result["revision_id"] for result in said["results"]})
        return said

    def as_today(self, target, operation, ids=(), polygon=()):
        """The six requests that the screen sends without the switch, and the nucleoplasm that the researcher asks for again."""
        rid, body = self.at[target], self.request(target, operation, ids, polygon)
        self.space.post(f"workspaces/{self.space.id}/current", 200, json={"revision_id": rid})
        if operation == "exclude":
            config = self.store.one(revisions, id=rid)["config"]
            made, _ = self.space.run(f"revisions/{rid}/region-reconfigure", json={
                "field_ids": [self.fid], "recipe": config["recipe"], "measurement": config["measurement"],
                "exclusions": [*config["exclusions"], *({"field_id": self.fid, "region_id": region, "reason": body["reason"]} for region in body["ids"])]})
        else:
            made, _ = self.space.run(f"revisions/{rid}/region-edits", json={key: body[key] for key in (
                "field_id", "region_set_id", "operation", "ids", "polygon", "expected_mask_revision_id")})
        self.at[target] = made["revision_id"]
        self.adopt(made["revision_id"])
        if target == "nucleoli" and "nucleoplasm" in self.at:
            self.measured("nucleoplasm")
        if target == "nuclei":
            self.at = {"nuclei": self.at["nuclei"]}
        self.version = self.selection()["version"]

    def files(self):
        """All files of what is adopted, with a name in the place of every number that was chosen at random."""
        store, targets = self.store, self.entry()["target_revisions"]
        assert targets == self.at
        numbers = {self.fid: "field", self.space.id: "workspace"}
        for row in sorted(store.rows(revisions), key=lambda row: row["created"]):
            numbers.setdefault(row["id"], f"revision {len(numbers)}")
        found = {}
        for target, rid in targets.items():
            place = store.one(revisions, id=rid)["result_dir"]
            for name in ("measurements.json", "provenance.json", f"{self.fid}/labels.npy", f"{self.fid}/compartment-summary.json"):
                if store.files.has(place, name):
                    data = store.files.get(place, name).read_bytes()
                    for number, called in numbers.items():
                        data = data.replace(number.encode(), called.encode())
                    found[target, name.removeprefix(f"{self.fid}/")] = data
        return found

    def saved(self):
        """What a refused request must not change."""
        return {"rows": {table.name: sorted(row["id"] for row in self.store.rows(table)) for table in (revisions, jobs, attempts)},
                "folders": sorted(path.name for path in self.store.files.work("runs").glob("*")), "selection": self.selection(),
                "active": self.store.one(workspaces, id=self.space.id)["active_revision"]}


@pytest.fixture
def page(image, tmp_path):
    return Page(Workspace(tmp_path), image)


@pytest.fixture
def nuclei(image, tmp_path):
    return Page(Workspace(tmp_path), image, targets=("nuclei",))


def largest(labels, number=0):
    return sorted(region_boxes(labels), key=lambda label: -np.count_nonzero(labels == label))[number]


def replacing(page, target="nuclei", number=0):
    labels = page.labels(target)
    region = largest(labels, number)
    return "replace", (region,), shrunk(labels, region)


# The same result as today

def steps_of(target, image):
    """The changes one after the other; each looks at the outlines that are there by then."""
    def half(labels):
        ys, xs = region_boxes(labels)[largest(labels, 1)]
        middle = (xs.start + xs.stop) // 2
        return [[xs.start, ys.start], [middle, ys.start], [middle, ys.stop], [xs.start, ys.stop]]

    def pair(labels):
        """Two regions, in one nucleus where they are nucleoli."""
        of = {label: int(image.nuclei[labels == label][0]) if target == "nucleoli" else 0 for label in region_boxes(labels)}
        return next((one, two) for one in of for two in of if one < two and of[one] == of[two])

    return [lambda labels: ("replace", (largest(labels),), shrunk(labels, largest(labels))),
            lambda labels: ("exclude", (largest(labels, 2),), ()),
            lambda labels: ("add", (), free_square(labels, image.nuclei if target == "nucleoli" else None)),
            lambda labels: ("split", (largest(labels, 1),), half(labels)),
            lambda labels: ("merge", pair(labels), ()),
            lambda labels: ("delete", (largest(labels, 5),), ())]


@pytest.mark.parametrize("switch", SWITCHES)
@pytest.mark.parametrize(("target", "measurement"), [("nuclei", "raw"), ("nuclei", "automatic"), ("nucleoli", "raw"), ("nucleoli", "automatic")])
def test_one_request_equals_todays_requests(target, measurement, switch, image, tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", switch)
    now, then = (Page(Workspace(tmp_path / name), image, measurement) for name in ("now", "then"))
    for step in steps_of(target, image):
        change = step(now.labels(target))
        outlines = {one: now.get(f"revisions/{rid}/region-result", field_id=now.fid)["masks"]["regions"] for one, rid in now.at.items()}
        said = now.correct(target, *change)
        then.as_today(target, *change)
        # The files are those of today, but the number of steps on the way: a revision is a revision.
        assert now.files() == then.files()
        for result in said["results"]:  # The page has all without reading anything again.
            read = now.get(f"revisions/{result['revision_id']}/region-result", field_id=now.fid)
            gone = {item["id"] for item in result["masks"]["changed"]} | {*result["masks"]["removed_ids"]}
            shown = [item for item in outlines[result["target"]] if item["id"] not in gone] + result["masks"]["changed"]
            assert sorted(shown, key=lambda item: item["id"]) == read["masks"]["regions"]
            assert (result["report"], result["config"], result["masks"]["metadata"]) == (read["report"], read["config"], read["masks"]["metadata"])
        assert said["selection"] == now.selection()
        if change[0] == "exclude":
            assert said["results"][0]["masks"]["changed"] == [] == said["results"][0]["masks"]["removed_ids"]
        if target == "nucleoli":
            assert [result["target"] for result in said["results"]] == ["nucleoli", "nucleoplasm"] and not said["dropped"]
    row = now.store.one(revisions, id=now.at[target])
    assert now.store.one(workspaces, id=now.space.id)["active_revision"] == row["id"]
    assert "reuse_revision" in row["config"] and row["outcome"]["measured"] == [now.fid]


def test_corrected_nuclei_drop_what_was_made_from_them(page):
    before = dict(page.at)
    said = page.correct("nuclei", *replacing(page))
    assert said["dropped"] == [{"target": target, "revision_id": before[target]} for target in ("nucleoli", "nucleoplasm")]
    assert [result["target"] for result in said["results"]] == ["nuclei"] and page.entry()["target_revisions"] == page.at


@pytest.mark.parametrize("target", ["nuclei", "nucleoli"])
def test_an_undo_gives_back_what_was_made_from_the_outlines(target, page):
    """The screen saves what was adopted before the correction, all of it at once (docs/drafts/cloud-migration/units-web.md, K13-3)."""
    def travel(rid, targets):
        selection = page.selection()
        next(entry for entry in selection["entries"] if entry["field_id"] == page.fid).update(revision_id=rid, target_revisions=targets)
        page.space.post(f"workspaces/{page.space.id}/selection", 200, json=selection)
        assert page.entry()["target_revisions"] == targets
    before = dict(page.at)
    page.correct(target, *replacing(page, target))
    after = dict(page.at)
    assert after != before
    travel(before[target], before)
    travel(after[target], after)


def test_corrected_cells_stay_adopted_and_so_do_cells_beside_corrected_nuclei(image, tmp_path):
    """Cells that Cellpose found (here they are given the outlines of the nuclei)."""
    page = Page(Workspace(tmp_path), image, targets=("nuclei", "cell"))
    said = page.correct("cell", *replacing(page, "cell"))
    assert [result["target"] for result in said["results"]] == ["cell"] and not said["dropped"]
    cells = page.at["cell"]
    assert not page.correct("nuclei", *replacing(page))["dropped"]
    assert page.at["cell"] == cells and page.entry()["target_revisions"] == page.at


def test_a_correction_queues_nothing_and_waits_for_nothing(nuclei):
    """Neither for the jobs that wait, nor where the Web service takes no new analysis."""
    with nuclei.store.transaction() as conn:
        conn.execute(service_flags.insert().values(key="accept_analysis", value=False, updated=1.0))
        for _ in range(10):
            conn.execute(jobs.insert().values(id=uid(), workspace_id=nuclei.space.id, revision_id="r", kind="statistics", state="queued", payload={}, created=0.0, attempts=0))
    nuclei.correct("nuclei", *replacing(nuclei))
    waiting = [job for job in nuclei.store.rows(jobs) if job["state"] != "succeeded"]
    assert len(waiting) == 10 and {job["kind"] for job in waiting} == {"statistics"}
    job = next(job for job in nuclei.store.rows(jobs) if job["revision_id"] == nuclei.at["nuclei"])
    assert (job["state"], job["kind"], job["attempts"], job["payload"]) == ("succeeded", "analysis", 1, {"correction": True, "dropped": []})
    assert job["result_dir"] == f"runs/{job['lease']}/output" and nuclei.store.one(attempts, id=job["lease"])["job_id"] == job["id"]
    assert sorted(path.name for path in nuclei.store.files.work("runs", job["lease"]).iterdir()) == ["output"]


def test_results_of_an_earlier_release_can_be_corrected(nuclei):
    with nuclei.store.transaction() as conn:
        conn.execute(update(revisions).values(outcome=None))
    nuclei.correct("nuclei", *replacing(nuclei))


def test_an_exclusion_after_a_correction_keeps_the_outline(nuclei):
    nuclei.correct("nuclei", *replacing(nuclei))
    drawn, excluded = nuclei.labels("nuclei"), largest(nuclei.labels("nuclei"), 3)
    for reason in ("out of focus", "it is dead"):
        said = nuclei.correct("nuclei", "exclude", (excluded,), reason=reason)
        assert said["results"][0]["report"]["exclusions"] == [{"field_id": nuclei.fid, "region_id": excluded, "reason": reason}]
        np.testing.assert_array_equal(nuclei.labels("nuclei"), drawn)
        assert "region_edit" not in nuclei.store.one(revisions, id=nuclei.at["nuclei"])["config"]


def test_what_was_left_out_of_the_nucleoplasm_stays_out_while_it_is_there(page, image):
    parents = image.nuclei[image.nucleoli > 0]
    of = {nucleus: [int(label) for label in np.unique(image.nucleoli[image.nuclei == nucleus]) if label] for nucleus in np.unique(parents).tolist()}
    alone, other = next(nucleus for nucleus, own in of.items() if len(own) == 1), next(nucleus for nucleus, own in of.items() if len(own) > 1)
    page.correct("nucleoplasm", "exclude", (alone, other))
    said = page.correct("nucleoli", "delete", of[alone])
    assert [item["region_id"] for item in said["results"][1]["report"]["exclusions"]] == [other]
    assert alone in said["results"][1]["masks"]["removed_ids"]


# What is refused leaves nothing

def refused(page, target, body, status, code):
    before = page.saved()
    answer = page.send(target, body)
    assert (answer.status_code, answer.json()) == (status, {"detail": code}) and page.saved() == before


def test_every_refusal_leaves_nothing_behind(page, image):
    nuclei = page.labels("nuclei")
    one, two = largest(nuclei), largest(nuclei, 1)
    good = page.request("nuclei", *replacing(page))
    for target, body, status, code in [
        ("nuclei", {**good, "field_id": uid()}, 404, "field_not_found"),
        ("nuclei", {**good, "region_set_id": "cell"}, 422, "region_set_mismatch"),
        ("nucleoplasm", page.request("nucleoplasm", "delete", (one,)), 422, "nucleoplasm_is_derived"),
        ("nuclei", {**good, "expected_mask_revision_id": uid()}, 409, "stale_region_mask"),
        ("nuclei", {**good, "selection_version": page.version - 1}, 409, "workspace_selection_changed"),
        ("nuclei", {**good, "selection_version": page.version + 1}, 409, "workspace_selection_changed"),
        ("nuclei", {**good, "channel_assignment_version": 1}, 409, "channel_assignments_changed"),
        *(("nuclei", {**good, "operation": "exclude", "ids": [one], "polygon": [], "reason": "r", **wrong}, 422, "region_exclusion_requires_ids_and_reason")
          for wrong in ({"ids": []}, {"reason": None}, {"reason": " "}, {"polygon": good["polygon"]}, {"ids": [one, one]})),
        ("nuclei", {**good, "operation": "exclude", "ids": [4_000_000], "polygon": [], "reason": "r"}, 422, "region_unknown_excluded_object"),
        ("nuclei", {**good, "ids": [4_000_000]}, 422, "unknown_label"),
        ("nuclei", {**good, "polygon": [[0, 0], [900, 0], [900, 900]]}, 422, "polygon_outside_image"),
        ("nuclei", {**good, "polygon": shrunk(nuclei, two).tolist()}, 422, "overlap_requires_explicit_merge"),
        ("nuclei", {**good, "reason": "for an outline there is none"}, 422, "invalid_request_parameters"),
        ("nuclei", {**good, "operation": "merge"}, 422, "invalid_request_parameters"),
        ("nucleoli", page.request("nucleoli", "add", (), free_square(image.nuclei)), 422, "nucleolus_outside_parent"),
    ]:
        refused(page, target, body, status, code)
    page.shows(page.send("nuclei", good).json())  # All that was wrong is told above.


def test_an_image_that_is_left_out_can_be_corrected_and_stays_out(nuclei):
    def leave(reason):
        selection = nuclei.selection()
        next(entry for entry in selection["entries"] if entry["field_id"] == nuclei.fid)["exclusion_reason"] = reason
        nuclei.space.post(f"workspaces/{nuclei.space.id}/selection", 200, json=selection)
        return nuclei.selection()["version"]

    behind, now = nuclei.request("nuclei", *replacing(nuclei)), leave("blurred")
    refused(nuclei, "nuclei", behind, 409, "workspace_selection_changed")
    nuclei.version = now
    nuclei.correct("nuclei", *replacing(nuclei))
    assert (nuclei.entry()["exclusion_reason"], nuclei.entry()["revision_id"]) == ("blurred", nuclei.at["nuclei"])
    nuclei.version = leave(None)
    assert (nuclei.entry()["exclusion_reason"], nuclei.entry()["revision_id"]) == (None, nuclei.at["nuclei"])
    nuclei.correct("nuclei", *replacing(nuclei, number=1))


def test_a_result_that_is_no_longer_adopted_is_not_corrected(nuclei):
    first = dict(nuclei.at)
    body = nuclei.request("nuclei", *replacing(nuclei))
    nuclei.correct("nuclei", *replacing(nuclei, number=1))
    now, nuclei.at = nuclei.at, first
    for version in (body["selection_version"], nuclei.version):
        refused(nuclei, "nuclei", {**body, "selection_version": version}, 409, "workspace_selection_changed")
    nuclei.at = now
    with nuclei.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == now["nuclei"]).values(state="failed"))
    refused(nuclei, "nuclei", {**body, "selection_version": nuclei.version}, 409, "workspace_selection_invalid_revision")


def test_another_person_finds_nothing(nuclei):
    stranger = TestClient(nuclei.space.client.app)
    body = nuclei.request("nuclei", *replacing(nuclei))
    before = nuclei.saved()
    assert nuclei.send("nuclei", body, stranger).status_code == 401
    stranger.post("/v1/invitations/redeem", json={"token": nuclei.store.invite()}, headers=HEADERS).raise_for_status()
    answer = nuclei.send("nuclei", body, stranger)
    assert (answer.status_code, answer.json()) == (404, {"detail": "workspace_not_found"}) and nuclei.saved() == before


def test_a_full_disk_is_told_before_anything_is_written(nuclei, monkeypatch):
    body = nuclei.request("nuclei", *replacing(nuclei))
    monkeypatch.setattr(LocalFiles, "free", lambda _: 100)
    refused(nuclei, "nuclei", body, 413, "disk_full")


# At the same time, and again

def both_at_once(page, target, *bodies):
    """The answers to requests that have all been measured before the first of them is saved."""
    met, answers = threading.Barrier(len(bodies), timeout=60), [None] * len(bodies)
    publish = LocalFiles.publish_run

    def together(files, job, output):
        met.wait()
        return publish(files, job, output)

    def send(number):
        answers[number] = page.send(target, bodies[number])

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(LocalFiles, "publish_run", together)
        threads = [threading.Thread(target=send, args=(number,)) for number in range(len(bodies))]
        [thread.start() for thread in threads]
        [thread.join(120) for thread in threads]
    return answers


def test_two_corrections_at_once_keep_one(nuclei):
    before = nuclei.saved()
    answers = both_at_once(nuclei, "nuclei", *(nuclei.request("nuclei", *replacing(nuclei, number=number)) for number in (0, 1)))
    kept, other = sorted(answers, key=lambda answer: answer.status_code)
    assert (kept.status_code, other.status_code, other.json()) == (200, 409, {"detail": "workspace_selection_changed"})
    nuclei.shows(kept.json())
    after = nuclei.saved()
    assert nuclei.entry()["revision_id"] == nuclei.at["nuclei"] and nuclei.version == before["selection"]["version"] + 1
    assert [len(after["rows"][name]) - len(before["rows"][name]) for name in before["rows"]] == [1, 1, 1] and len(after["folders"]) == len(before["folders"]) + 1


@pytest.mark.parametrize("target", ["nucleoli", "nuclei", "exclude"])
def test_a_request_sent_again_is_answered_and_changes_nothing(target, page):
    change = ("exclude", (largest(page.labels("nuclei")),)) if target == "exclude" else replacing(page, target)
    target = "nuclei" if target == "exclude" else target
    body, at = page.request(target, *change), dict(page.at)
    first = page.send(target, body)
    after = page.saved()
    assert first.status_code == 200 and page.at == at
    for _ in range(2):
        again = page.send(target, body)
        assert again.status_code == 200 and again.json() == first.json() and page.saved() == after
    refused(page, target, {**body, "polygon": [[1, 1], [9, 1], [9, 9]], "operation": "replace", "ids": [1], "reason": None}, 409, "workspace_selection_changed")
    # Another tab has saved something since: the page has to read it first.
    page.shows(first.json())
    page.correct("nuclei", *replacing(page, number=4))
    page.at = at
    refused(page, target, body, 409, "workspace_selection_changed")


def test_the_same_request_twice_at_once_is_one_correction(nuclei):
    before, body = nuclei.saved(), nuclei.request("nuclei", *replacing(nuclei))
    one, two = both_at_once(nuclei, "nuclei", body, body)
    assert one.status_code == two.status_code == 200 and one.json() == two.json()
    assert len(nuclei.saved()["rows"]["revisions"]) == len(before["rows"]["revisions"]) + 1


def test_an_answer_that_the_database_did_not_give_is_asked_for_again(nuclei, monkeypatch):
    """The rows are saved, and the page does not know."""
    body, save = nuclei.request("nuclei", *replacing(nuclei)), region_corrections.write_selection
    transaction, lost = nuclei.store.transaction, []

    class Unanswered:
        def __enter__(self):
            self.real = transaction()
            return self.real.__enter__()

        def __exit__(self, *error):
            self.real.__exit__(*error)
            if lost and error == (None, None, None):
                lost.clear()
                raise CommitUnanswered

    monkeypatch.setattr(nuclei.store, "transaction", Unanswered)
    monkeypatch.setattr(region_corrections, "write_selection", lambda *given: lost.append(1) or save(*given))
    answer = nuclei.send("nuclei", body)
    assert (answer.status_code, answer.json()) == (503, {"detail": "busy_try_again"})
    after = nuclei.saved()
    nuclei.shows(nuclei.send("nuclei", body).json())
    assert nuclei.saved() == after and nuclei.labels("nuclei").any()
    assert nuclei.get(f"revisions/{nuclei.at['nuclei']}/region-result", field_id=nuclei.fid)["masks"]


# What fails on the way

STOPS = {"nucleoli": (regions, "run_region_analysis", 1), "nucleoplasm": (regions, "run_region_analysis", 2), "answer": (region_corrections, "field_result", 2),
         "files": (LocalFiles, "publish_run", 1), "second files": (LocalFiles, "publish_run", 2),
         "adoption": (region_corrections, "update_target_adoption", 1), "job": (region_corrections, "add_job", 2), "selection": (region_corrections, "write_selection", 1)}


@pytest.mark.parametrize("where", STOPS)
@pytest.mark.parametrize("fault", [RuntimeError, OSError])
def test_a_fault_on_the_way_leaves_nothing_behind(where, fault, page, monkeypatch):
    owner, name, turn = STOPS[where]
    real, asked = getattr(owner, name), []

    def failing(*given, **options):
        done = real(*given, **options)  # At its end: all that it writes is there.
        asked.append(1)
        if len(asked) == turn:
            raise fault("a text with private words")
        return done

    body = page.request("nucleoli", *replacing(page, "nucleoli"))
    page.space.client = TestClient(page.space.client.app, cookies=page.space.client.cookies, raise_server_exceptions=False)
    with monkeypatch.context() as patch:
        patch.setattr(owner, name, failing)
        refused(page, "nucleoli", body, 500, "internal_error")
    assert len(asked) >= turn
    page.shows(page.send("nucleoli", body).json())  # The page still has the drawing, and sends it again.


def test_nucleoli_are_saved_where_their_nucleoplasm_cannot_be_measured(page, monkeypatch):
    run, before = regions.run_region_analysis, dict(page.at)

    def failing(store, settings, job, output, *, revision, correction):
        run(store, settings, job, output, revision=revision, correction=correction)
        if revision["config"]["recipe"].get("compartment") == "nucleoplasm":
            report = json.loads((output / "measurements.json").read_text(encoding="utf-8"))
            report |= {"field_tables": {}, "field_failures": [{"field_id": page.fid, "reason": "region_field_analysis_failed"}]}
            (output / "measurements.json").write_text(json.dumps(report), encoding="utf-8")

    monkeypatch.setattr(regions, "run_region_analysis", failing)
    saved = page.saved()
    said = page.correct("nucleoli", *replacing(page, "nucleoli"))
    assert [result["target"] for result in said["results"]] == ["nucleoli"]
    assert said["dropped"] == [{"target": "nucleoplasm", "revision_id": before["nucleoplasm"]}]
    assert len(page.saved()["folders"]) == len(saved["folders"]) + 1


@pytest.mark.parametrize("cleaned", [False, True])
@pytest.mark.parametrize("name", ["run_region_analysis", "publish_run"])
def test_a_workspace_that_is_deleted_meanwhile_is_told_so(name, cleaned, page, monkeypatch):
    owner = regions if name == "run_region_analysis" else LocalFiles
    real, body, store = getattr(owner, name), page.request("nucleoli", *replacing(page, "nucleoli")), page.store

    def deleted_meanwhile(*given, **options):
        done = real(*given, **options) if name == "publish_run" else None
        if store.one(workspaces, id=page.space.id)["title"]:
            page.space.client.delete(f"/v1/workspaces/{page.space.id}", headers=HEADERS).raise_for_status()
            if cleaned:
                cleanup(store)
        return done or real(*given, **options)

    monkeypatch.setattr(owner, name, deleted_meanwhile)
    answer = page.send("nucleoli", body)
    assert (answer.status_code, answer.json()) == (404, {"detail": "workspace_not_found"})
    monkeypatch.undo()
    store._scratch_recovery_after = 0
    cleanup(store)
    assert not store.rows(revisions) and not store.rows(jobs) and not store.rows(attempts) and not [*store.files.work("runs").glob("*")]


def test_a_correction_that_stopped_with_the_api_is_tidied_up_later(nuclei, monkeypatch):
    body, before = nuclei.request("nuclei", *replacing(nuclei)), nuclei.saved()

    class Ended(BaseException):
        pass

    def ends(*_):
        raise Ended

    with monkeypatch.context() as patch:
        patch.setattr(region_corrections, "delete_folder", ends)  # Nothing is tidied up, as when the computer is switched off.
        patch.setattr(region_corrections, "write_selection", ends)
        with pytest.raises(BaseException):  # noqa: B017
            nuclei.send("nuclei", body)
    assert len(nuclei.saved()["folders"]) == len(before["folders"]) + 1
    leftovers.forget_stopped_runs(nuclei.store)
    assert len(nuclei.saved()["folders"]) == len(before["folders"]) + 1  # It could still be under way.
    with nuclei.store.transaction() as conn:
        conn.execute(update(attempts).values(created=time.time() - leftovers.CORRECTION_SECONDS - 60))
    leftovers.forget_stopped_runs(nuclei.store)
    assert nuclei.saved() == before


def test_large_images_take_turns(monkeypatch):
    monkeypatch.setattr(region_corrections, "TURN_SECONDS", 0.05)
    turns = region_corrections._Turns()
    with turns.turn(50_000_000), pytest.raises(region_corrections.HTTPException) as refusal, turns.turn(1):
        pass
    assert (refusal.value.status_code, refusal.value.detail) == (503, "busy_try_again")
    with turns.turn(5_000_000), turns.turn(5_000_000), pytest.raises(region_corrections.HTTPException), turns.turn(5_000_000):
        pass
    with turns.turn(12_000_000):
        pass


def test_only_a_few_corrections_hold_a_thread_of_the_server(monkeypatch):
    """All others are told at once, so that every other request is still answered."""
    turns, entered, end = region_corrections._Turns(), [], threading.Event()

    def calculating():
        with turns.turn(1):
            entered.append(1)
            end.wait(60)

    most = region_corrections.CORRECTIONS_AT_ONCE + region_corrections.WAITING_AT_ONCE
    threads = [threading.Thread(target=calculating) for _ in range(most)]
    [thread.start() for thread in threads]
    deadline = time.monotonic() + 30
    while (len(entered), turns._waiting) != (region_corrections.CORRECTIONS_AT_ONCE, region_corrections.WAITING_AT_ONCE) and time.monotonic() < deadline:
        time.sleep(0.01)
    began = time.monotonic()
    with pytest.raises(region_corrections.HTTPException) as refusal, turns.turn(1):
        pass
    assert refusal.value.status_code == 503 and time.monotonic() - began < region_corrections.TURN_SECONDS / 2
    end.set()
    [thread.join(60) for thread in threads]
    assert len(entered) == most and (turns._running, turns._waiting, turns._taken) == (0, 0, 0)


def test_a_correction_that_slept_with_the_computer_is_sent_again(nuclei, monkeypatch):
    """Its files may be taken by the clean-up at any moment."""
    body, publish = nuclei.request("nuclei", *replacing(nuclei)), LocalFiles.publish_run
    clock = SimpleNamespace(time=time.time)
    monkeypatch.setattr(region_corrections, "time", clock)

    def asleep(*given):
        clock.time = lambda: time.time() + leftovers.CORRECTION_SECONDS / 2 + 1
        return publish(*given)

    monkeypatch.setattr(LocalFiles, "publish_run", asleep)
    refused(nuclei, "nuclei", body, 503, "busy_try_again")
    monkeypatch.setattr(LocalFiles, "publish_run", publish)
    nuclei.shows(nuclei.send("nuclei", body).json())


# In the Web service

@pytest.fixture
def web(image, tmp_path):
    pytest.importorskip("boto3")
    pc = Page(Workspace(tmp_path / "pc"), image)
    with FakeS3() as storage:
        there = Page.__new__(Page)
        there.__dict__.update(pc.__dict__, space=Service(pc.space, tmp_path / "web", storage), at=dict(pc.at))
        there.store = there.space.store
        with there.store.transaction() as conn:
            conn.execute(workspace_selections.insert().values(**pc.store.one(workspace_selections, workspace_id=pc.space.id)))
        yield pc, there


def test_the_web_service_gives_the_result_of_a_pc(web):
    pc, there = web
    change = replacing(pc, "nucleoli")
    here, said = pc.correct("nucleoli", *change), there.correct("nucleoli", *change)
    there.space.forget()
    assert there.files() == pc.files() and [result["target"] for result in said["results"]] == [result["target"] for result in here["results"]]
    [first, second] = [job for job in there.store.rows(jobs) if job["payload"].get("correction")]
    assert (first["state"], first["lab_id"], first["pool"], first["images"]) == ("succeeded", there.space.lab, "cpu", 1) and second["lab_id"] == first["lab_id"]
    assert there.store.one(attempts, id=first["lease"])["outputs"].keys() == {"measurements.json", "provenance.json", f"{there.fid}/labels.npy"}
    stranger = there.space.entered(lab="b0000000-0000-4000-8000-00000000000b")
    assert there.send("nuclei", there.request("nuclei", *replacing(there)), stranger).status_code == 404


@pytest.mark.parametrize("switch", SWITCHES)
def test_a_correction_keeps_no_file_of_the_web_service_after_it(switch, web, monkeypatch):
    """The files that a request has read make room for those of others. One that stays in use for ever takes its room for ever: after some
    corrections nothing could be read any more (services/api/src/cytellect_api/cloud/cache.py)."""
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", switch)
    _, there = web
    for target in ("nucleoli", "nuclei"):
        there.correct(target, *replacing(there, target))
    gc.collect()
    cache = there.store.files._cache
    with cache._changed:
        cache._settle()
        assert {path.name for hand in cache._hands.values() for path in hand} == set()


def test_a_storage_that_does_not_answer_costs_nothing_but_time(web, monkeypatch):
    _, there = web
    body, before = there.request("nucleoli", *replacing(there, "nucleoli")), there.saved()
    send = type(there.store.files)._send

    def silent(files, *given):
        send(files, *given)
        raise StorageError("timeout")

    with monkeypatch.context() as patch:
        patch.setattr(type(there.store.files), "_send", silent)
        answer = there.send("nucleoli", body)
        assert (answer.status_code, answer.json()) == (503, {"detail": "busy_try_again"}) and there.saved() == before
    there.shows(there.send("nucleoli", body).json())
    assert not [*there.store.files.work("runs").glob("*")]


# In columns (cytellect_api/columns.py)

IN_COLUMNS = {"accept": "application/vnd.cytellect.columns+json, application/json"}


def damaged(space, rid):
    """The last row of the last table says a size that is no number of pixels."""
    path = space.store.files.get(space.store.one(revisions, id=rid)["result_dir"], "measurements.json")
    text = path.read_text("utf-8")
    at = text.rindex('"area_px": ')
    path.write_text(text[:at] + '"area_px": 0.5' + text[at + 11:], "utf-8")


def rows_in(said):
    return [{**said["same"], **{name: values[row] for name, values in said["each"].items()
                                if values[row] is not None or name not in said["optional"]}} for row in range(said["count"])]


def plain(result):
    """What the screen makes of it (apps/web/src/lib/workspace/columns.ts)."""
    for table in result["report"]["field_tables"].values():
        table["rows"] = rows_in(table.pop("columns"))
    if "steps" in result["masks"].get("regions", ()):
        said = result["masks"]["regions"]
        result["masks"]["regions"] = [{"id": region, "points": (np.cumsum(np.reshape(line, (-1, 2)), axis=0) / 2).tolist()}
                                      for region, line in zip(said["ids"], said["steps"], strict=True)]
    return result


def read(page, target, columns):
    answer = page.space.client.get(f"/v1/revisions/{page.at[target]}/region-result", params={"field_id": page.fid}, headers=IN_COLUMNS if columns else {})
    assert answer.status_code == 200 and "Accept" in answer.headers["vary"].split(", "), answer.text
    assert ("content-length" not in answer.headers) is columns and answer.headers["content-type"] == "application/json"
    return answer


@pytest.mark.parametrize("measurement", [name for name, policy in POLICIES.items() if policy])
def test_a_result_in_columns_says_the_same_to_the_last_digit(measurement, image, tmp_path):
    page = Page(Workspace(tmp_path), image, measurement)
    for target in page.at:
        whole, columns = read(page, target, False), read(page, target, True)
        assert plain(columns.json()) == whole.json()
        assert len(columns.content) < len(whole.content) / 3
    # A pixel size that is entered later gives other areas, in both.
    page.space.client.put(f"/v1/workspaces/{page.space.id}/calibration", headers=HEADERS, json={
        "field_ids": [page.fid], "pixel_size_x_um": .31, "pixel_size_y_um": .32}).raise_for_status()
    found = plain(read(page, "nuclei", True).json())
    assert found == read(page, "nuclei", False).json()
    assert found["report"]["field_tables"][page.fid]["rows"][0]["area_um2"] is not None


@pytest.mark.parametrize("policy", [None, POLICIES["automatic"]], ids=["confirmed backgrounds", "automatic"])
def test_a_result_of_several_fields_in_columns_is_that_of_the_field_asked_for(policy, image, tmp_path, monkeypatch):
    """Each table is read in more than one part. What is wrong in the table of another field does not matter here."""
    monkeypatch.setattr("cytellect_analysis.saved_report.ROWS_AT_ONCE", 14)
    space = Workspace(tmp_path)
    pages = [Page(space, image, targets=()) for _ in range(2)]
    fields, square = [page.fid for page in pages], free_square(image.nuclei)
    backgrounds = {} if policy else {fid: {cid: {"polygon": square, "confirmed": True} for cid in image.planes} for fid in fields}
    rid = space.run(f"workspaces/{space.id}/region-analyses", json={
        "field_ids": fields, "backgrounds": backgrounds, "exclusions": [{"field_id": fields[1], "region_id": None, "reason": "out of focus"}],
        "recipe": {"version": "1.1.0", "region_set_id": "nuclei", "label": "nuclei", "source": "stardist_nuclear", "defining_channel_id": "dna",
                   "nuclear_stain_confirmed": True}, **({"measurement": policy} if policy else {})})[0]["revision_id"]
    for page in pages:
        page.at["nuclei"] = rid
        whole, found = read(page, "nuclei", False).json(), plain(read(page, "nuclei", True).json())
        for name in ("field_tables", "field_masks"):
            assert set(whole["report"][name]) == set(fields)
            whole["report"][name] = {page.fid: whole["report"][name][page.fid]}
        assert found == whole
        assert found["report"]["protocol_version"] == ("4.0.0" if policy else "1.0.0")
        assert len(found["report"]["field_tables"][page.fid]["rows"]) == 2 * len(region_boxes(image.nuclei)) > 14
    damaged(space, rid)
    last = list(json.loads(space.store.files.get(space.store.one(revisions, id=rid)["result_dir"], "measurements.json").read_bytes())["field_tables"])[-1]
    for page in pages:
        answer = space.client.get(f"/v1/revisions/{rid}/region-result", params={"field_id": page.fid}, headers=IN_COLUMNS)
        assert answer.status_code == (422 if page.fid == last else 200)


def test_columns_keep_what_is_equal_and_not_the_same():
    """-0.0, 1.0 and True are equal to 0.0 and 1."""
    class Row(BaseModel):
        value: Any
        reason: str | None = Field(default=None, exclude_if=lambda value: value is None)

    for values in ([0.0, -0.0], [-0.0, 0.0, 0.0], [1, 1.0], [1, True], [2.5, 2.5], [None, None]):
        columns = Columns()
        for value in values:
            columns.add([Row(value=value)])
        said = columns.answer()
        assert json.dumps(rows_in(said)) == json.dumps([{"value": value} for value in values])
        assert ("value" in said["same"]) is (len(set(map(repr, values))) == 1)


def test_a_correction_in_columns_says_the_same_also_when_it_is_sent_again(page):
    body, at = page.request("nucleoli", *replacing(page, "nucleoli")), dict(page.at)
    answers = [page.space.client.post(f"/v1/revisions/{at['nucleoli']}/region-corrections", json=body, headers={**HEADERS, **head})
               for head in (IN_COLUMNS, {}, IN_COLUMNS)]
    first, whole, again = (answer.json() for answer in answers)
    assert first == again and len(first["results"]) == 2
    assert {**first, "results": [plain(result) for result in first["results"]]} == whole


def test_the_rows_of_a_result_in_columns_are_read_as_strictly(nuclei):
    damaged(nuclei.space, nuclei.at["nuclei"])
    for head in ({}, IN_COLUMNS):
        answer = nuclei.space.client.get(f"/v1/revisions/{nuclei.at['nuclei']}/region-result", params={"field_id": nuclei.fid}, headers=head)
        assert (answer.status_code, answer.json()) == (422, {"detail": "invalid_analysis_input"})


def test_the_nucleus_table_in_columns_says_the_same_to_the_last_digit(page, monkeypatch):
    """With and without nucleoli, with nuclei and nucleoli that were left out, and where the table is read in several parts."""
    page.correct("nuclei", "exclude", (largest(page.labels("nuclei"), 2),))
    page.measured("nucleoli")
    page.version = page.selection()["version"]
    page.correct("nucleoli", "exclude", (largest(page.labels("nucleoli"), 1),))
    monkeypatch.setattr("cytellect_analysis.saved_report.ROWS_AT_ONCE", 14)
    for params in ({}, {"nucleolar_revision_id": page.at["nucleoli"]}):
        whole, small = (page.space.client.get(f"/v1/revisions/{page.at['nuclei']}/nucleus-table", params={"field_id": page.fid, **params}, headers=head)
                        for head in ({}, IN_COLUMNS))
        assert whole.status_code == small.status_code == 200, small.text
        assert all("Accept" in answer.headers["vary"].split(", ") for answer in (whole, small)) and "content-length" not in small.headers
        found = small.json()
        columns = found.pop("columns")
        found["rows"] = [{**row, "channels": list(channels), "nucleoli": nucleoli} for row, nucleoli, *channels in zip(
            rows_in(columns), rows_in(columns["nucleoli"]), *map(rows_in, columns["channels"]), strict=True)]
        assert found == whole.json() and len(small.content) < len(whole.content) / 3
        assert {row["excluded"] for row in found["rows"]} == {True, False}
    assert found["nucleolar_sizes"] and any(row["nucleoli"]["excluded_objects"] for row in found["rows"])
