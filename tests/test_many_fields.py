"""A workspace of more fields than the earlier limit of 100 (requirement I07), from registration to the export, and what
its reads and its files grow with. Images are 合成の 12×12 画像 with one square: their number matters here, not their look."""

import errno
import json
import os
import zipfile

import numpy as np
import pytest
from cytellect_analysis.region_exports import replay_region_bundle
from cytellect_api.db import fields, jobs, revisions
from cytellect_api.observations import SUMMARY, excluded_regions, without_observations
from cytellect_api.outcomes import analysis_outcome
from cytellect_api.storage import read_json
from cytellect_api.workspace_runs import RUN_STEPS_PER_WORKSPACE, advance_workspace_runs
from cytellect_worker.common_statistics import run_common_statistics
from cytellect_worker.figure_render import run_figure_render
from cytellect_worker.regions import ENGINE_RECORDS, _drop_working_files, run_region_export
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_region_api import tiff_bytes
from test_region_cohorts import finish_analysis
from test_region_comparison_api import comparison_request

FIELDS = 120
RAW = {"version": "1.1.0", "mode": "raw_intensity"}


def pixels(index):
    plane = np.full((12, 12), 10, np.uint16)
    plane[4:6, 4:6] = 100 + index
    return plane


def register(client, wid, index, outlined=True):
    labels = np.zeros((12, 12), np.uint32)
    labels[4:6, 4:6] = 17
    specification = {"version": "1.1.0", "client_upload_id": f"00000000-0000-4000-8000-{index:012d}", "display_name": f"view {index:03d}",
                     "channels": [{"channel_id": "actin", "label": "Actin", "stain": "Actin", "identity_source": "filename"}]}
    files = {"ch0": ("a.tif", tiff_bytes(pixels(index)), "image/tiff")}
    if outlined:
        files["labels"] = ("l.tif", tiff_bytes(labels), "image/tiff")
    answer = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS, data={"specification": json.dumps(specification)}, files=files)
    assert answer.status_code == 201, answer.text
    return answer.json()


def metadata(index):
    """Two groups in three runs, in turn."""
    run = index // 2 % 3
    condition = "AB"[index % 2]
    return {"condition": condition, "sample": f"s{run}{condition}", "experimental_unit": f"r{run}{condition}", "pair": f"r{run}",
            "acquisition_date": "batch-1"}


@pytest.fixture(scope="module")
def many(tmp_path_factory):
    """A workspace of 120 registered fields, each analysed on its own, and the comparison made of them."""
    client, app, settings = authenticated(tmp_path_factory.mktemp("many"))
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "many"}).json()["id"]
    ids, sources = [register(client, wid, index)["id"] for index in range(FIELDS)], {}
    for fid in ids:
        body = {"field_ids": [fid], "recipe": {"region_set_id": "objects", "label": "Reviewed", "source": "imported"},
                "measurement": RAW, "backgrounds": {}}
        queued = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=body)
        assert queued.status_code == 202, queued.text
        finish_analysis(app, settings)
        sources[fid] = queued.json()["revision_id"]
    selection = client.get(f"/v1/workspaces/{wid}/selection").json()
    entries = [{**entry, "revision_id": sources[entry["field_id"]]} for entry in selection["entries"]]
    saved = client.post(f"/v1/workspaces/{wid}/selection", headers=HEADERS, json={"version": selection["version"], "entries": entries})
    assert saved.status_code == 200, saved.text
    cohort = client.post(f"/v1/workspaces/{wid}/region-cohorts", headers=HEADERS, json={
        "sources": [{"field_id": fid, "revision_id": rid} for fid, rid in sources.items()],
        "metadata": {fid: metadata(index) for index, fid in enumerate(ids)}, "workspace_selection": saved.json(),
        "expected_active_revision_id": client.get(f"/v1/workspaces/{wid}").json()["active_revision"]})
    assert cohort.status_code == 202, cohort.text
    finish_analysis(app, settings)
    return client, app, settings, wid, ids, sources, cohort.json()["revision_id"]


def compared(client, app, rid):
    """A comparison of the cohort, and the finished job."""
    assert client.post(f"/v1/revisions/{rid}/review", headers=HEADERS, json={"accept_invalidated_fields": []}).status_code == 200
    body = {**comparison_request(), "version": "2.0.0", "conditions": ["A", "B"],
            "selection": {"source": "region", "region_set_id": "objects", "metric": "mean", "channel_id": "actin"},
            "comparison_family": {"family_id": "f", "kind": "planned", "control": None, "contrasts": [["B", "A"]]},
            "test": "welch-t", "plot": {"kind": "box", "language": "en", "y_label": "Mean"}}
    accepted = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json=body)
    assert accepted.status_code == 202, accepted.text
    store = app.state.store
    job = store.claim()
    output = store.safe_path("results", job["id"])
    run_common_statistics(store, job, output)
    assert store.finish(job, store.relative_path(output))
    return job["id"], output


def test_a_workspace_registers_and_lists_as_many_fields_as_were_sent(many):
    client, app, _, wid, ids, sources, _ = many
    listed = client.get(f"/v1/workspaces/{wid}/region-fields").json()
    assert [field["id"] for field in listed] == ids and len(ids) == FIELDS
    # Sent again after a lost answer, an image is still the same field.
    assert register(client, wid, 7)["id"] == ids[7]
    assert app.state.store.one(fields, id=ids[7])["display_name"] == "view 007"


def test_the_results_of_all_fields_are_listed_without_their_regions(many):
    client, app, _, wid, ids, sources, _ = many
    results = client.get(f"/v1/workspaces/{wid}/adopted-results").json()
    assert {result["field_id"]: result["revision_id"] for result in results} == sources
    revision = app.state.store.one(revisions, id=sources[ids[3]])
    summary = next(result for result in results if result["field_id"] == ids[3])
    report = read_json(app.state.store.safe_path(revision["result_dir"], "measurements.json"))
    assert summary["regions"] == 1 and summary["channels"] == ["actin"] and summary["saturated"] == [] and summary["saturated_regions"] == summary["saturation_unknown_regions"] == {}
    assert summary["mask_revision_id"] == report["field_masks"][ids[3]]["mask_revision_id"]
    assert summary["protocol_version"] == report["protocol_version"] == "3.0.0" and summary["measurement"] == RAW
    assert summary["channel_provenance"] == [{**source, "channel": {"channel_id": source["channel"]["channel_id"]}}
                                             for source in report["field_tables"][ids[3]]["channel_provenance"]]
    assert summary["recipe"] == revision["config"]["recipe"] and summary["failure"] is None
    # Read from its report above. The worker saves these counts with the result now; an earlier version saved it without them.
    whole = analysis_outcome(report)
    for outcome in (whole, {key: value for key, value in whole.items() if key != "fields"} | {"version": 1}):
        with app.state.store.transaction() as conn:
            conn.execute(update(revisions).where(revisions.c.id == revision["id"]).values(outcome=outcome))
        assert next(result for result in client.get(f"/v1/workspaces/{wid}/adopted-results").json() if result["field_id"] == ids[3]) == summary
    # One that was saved before the saturated regions were counted names their channels alone, and its report is not read for it.
    earlier = {**whole, "fields": {fid: {**{key: value for key, value in counted.items() if key not in ("saturated_regions", "saturation_unknown_regions")}, "saturated": ["actin"]}
                                   for fid, counted in whole["fields"].items()}}
    with app.state.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == revision["id"]).values(outcome=earlier))
    known = next(result for result in client.get(f"/v1/workspaces/{wid}/adopted-results").json() if result["field_id"] == ids[3])
    assert (known["saturated"], known["saturated_regions"]) == (["actin"], {})
    with app.state.store.transaction() as conn:
        conn.execute(update(revisions).where(revisions.c.id == revision["id"]).values(outcome=whole))


def test_a_summary_counts_regions_and_names_channels_with_saturated_pixels():
    def row(region, channel, storage=0.0, acquisition=None):
        return {"region_id": region, "channel_id": channel, "storage_limit_fraction": storage, "storage_limit_missing_reason": None if storage is not None else "storage_limit_unknown", "acquisition_saturation_fraction": acquisition}

    table = {"rows": [row(1, "a"), row(1, "b", .2), row(2, "a", 0, .1), row(2, "b"), row(3, "a", None), row(3, "b")], "channel_provenance": [{"channel": {"channel_id": "a", "label": "Actin"}, "dtype": "uint8"}]}
    assert analysis_outcome({"field_tables": {"f": table}})["fields"]["f"] == {
        "regions": 3, "channels": ["a", "b"], "saturated": ["a", "b"], "saturated_regions": {"a": 1, "b": 1}, "saturation_unknown_regions": {"a": 1}, "provenance": [{"channel": {"channel_id": "a"}, "dtype": "uint8"}]}
    # An excluded region is still counted as outlined, and its saturated pixels stop nothing.
    excluded = {"field_tables": {"f": table}, "exclusions": [{"field_id": "f", "region_id": 2}, {"field_id": "other", "region_id": 1}]}
    assert analysis_outcome(excluded)["fields"]["f"]["regions"] == 3
    assert analysis_outcome(excluded)["fields"]["f"]["saturated"] == ["b"]
    assert analysis_outcome(excluded)["fields"]["f"]["saturated_regions"] == {"b": 1}
    # Where no brightness was measured, nothing is unknown of it.
    area = {"rows": [{**row(1, "a", None), "storage_limit_missing_reason": "not_requested"}]}
    assert analysis_outcome({"field_tables": {"f": area}})["fields"]["f"]["saturation_unknown_regions"] == {}


def test_an_analysis_keeps_its_own_fields_assignments_only(tmp_path):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "assignments"}).json()["id"]
    ids = [register(client, wid, index)["id"] for index in range(4)]
    actin = [{"channel_id": "actin", "stain": "Actin", "role": "measure"}]
    first = client.put(f"/v1/workspaces/{wid}/channel-assignments", headers=HEADERS, json={"version": 0, "assignments": actin, "field_ids": ids[:3]})
    assert first.status_code == 200, first.text
    body = {"field_ids": [ids[1]], "recipe": {"region_set_id": "objects", "label": "Reviewed", "source": "imported"}, "measurement": RAW, "backgrounds": {}}
    revision = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=body).json()["revision_id"]
    kept, whole = app.state.store.one(revisions, id=revision)["config"]["channel_assignments"], first.json()
    from cytellect_api.channel_assignments import effective_assignments
    assert effective_assignments(kept, ids[1]) == effective_assignments(whole, ids[1]) and kept["version"] == whole["version"]
    assert not any(other in json.dumps(kept) for other in ids if other != ids[1])


def test_a_comparison_of_many_fields_shares_their_outlines_and_exports_without_a_second_copy(many, tmp_path):
    client, app, settings, wid, ids, sources, rid = many
    store = app.state.store
    root = store.safe_path(store.one(revisions, id=rid)["result_dir"])
    for fid in (ids[0], ids[-1]):
        source = store.safe_path(store.one(revisions, id=sources[fid])["result_dir"], fid, "labels.npy")
        assert (root / fid / "labels.npy").samefile(source)
    report = read_json(root / "measurements.json")
    assert len(report["field_tables"]) == FIELDS and not report["field_failures"]
    assert [report["field_tables"][fid]["rows"][0]["mean"] for fid in ids] == [100.0 + index for index in range(FIELDS)]

    job, output = compared(client, app, rid)
    result = read_json(output / "result.json")
    assert len(result["observation_ledger"]) == FIELDS and result["counts"]
    light = client.get(f"/v1/jobs/{job}/result?observations=false").json()
    assert light == read_json(output / SUMMARY) == without_observations(result)
    assert light["observations"] == FIELDS and light["excluded_regions"] == {fid: [] for fid in ids}
    assert result["comparisons"] and {key: value for key, value in light.items() if key not in ("observations", "excluded_regions")} == {
        key: value for key, value in result.items() if key not in ("observation_ledger", "plot_data")}
    assert client.get(f"/v1/jobs/{job}/result").json() == result
    # The rows on their own: a part at a time, or those of one run.
    part = client.get(f"/v1/jobs/{job}/observations?limit=50&offset=100").json()
    assert part["total"] == FIELDS and part["rows"] == result["plot_data"][100:]
    one = client.get(f"/v1/jobs/{job}/observations", params={"condition": "A", "experimental_unit": "r1A"}).json()
    assert one["total"] == FIELDS // 6 and one["rows"] == [row for row in result["plot_data"] if row["experimental_unit"] == "r1A"]

    exported = tmp_path / "export"
    exported.mkdir()
    run_region_export(store, {"revision_id": rid, "workspace_id": wid, "payload": {"include_raw": True}}, exported)
    # The archive alone: no second copy of the outlines and the images is left beside it.
    assert sorted(path.name for path in exported.iterdir()) == ["analysis.zip", "methods.md", "result.json"]
    with zipfile.ZipFile(exported / "analysis.zip") as archive:
        names = archive.namelist()
        assert names == sorted(names, key=lambda name: name.split("/")) and archive.testzip() is None
        assert sum(name.endswith("labels.npy") for name in names) == FIELDS
        archive.extractall(tmp_path / "bundle")
    assert replay_region_bundle(tmp_path / "bundle", tmp_path / "bundle" / "raw", tmp_path / "replay")


def test_a_redrawn_figure_keeps_the_values_of_its_comparison_once(many, monkeypatch, tmp_path):
    client, app, _, _, _, _, rid = many
    store = app.state.store
    source, compared_files = compared(client, app, rid)

    def drawn(request_id, plot):
        body = {"request_id": request_id, "plot": plot}
        accepted = client.post(f"/v1/jobs/{source}/figure-render", headers=HEADERS, json=body)
        assert accepted.status_code == 202, accepted.text
        job = store.claim()
        output = store.safe_path("results", job["id"])
        run_figure_render(store, job, output)
        assert store.finish(job, store.relative_path(output))
        return output

    def shared(output):
        names = [name for name in ("observations.csv", "plot-data.csv", "figure-data.json", "figure.svg", "result.json")
                 if (output / name).samefile(compared_files / name)]
        assert not [path.name for path in output.iterdir() if path.suffix == ".same"]
        return names

    # The same figure in every format, as saving it asks for: only the record of the drawing is new.
    assert shared(drawn("same", {})) == ["observations.csv", "plot-data.csv", "figure-data.json", "figure.svg"]
    first = drawn("first", {"y_label": "Another"})
    assert shared(first) == ["observations.csv", "plot-data.csv"]

    def refused(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "no links here")

    monkeypatch.setattr(os, "link", refused)
    second = drawn("second", {"y_label": "Third"})
    assert shared(second) == [] and (second / "observations.csv").read_bytes() == (first / "observations.csv").read_bytes()


def test_the_light_reads_belong_to_the_owner(many):
    client, app, _, wid, _, _, rid = many
    job, _ = compared(client, app, rid)
    paths = [f"/v1/workspaces/{wid}/adopted-results", f"/v1/workspaces/{wid}/runs/current", f"/v1/jobs/{job}/observations",
             f"/v1/jobs/{job}/result?observations=false"]
    assert [client.get(path).status_code for path in paths] == [200] * 4
    foreign = TestClient(app)
    assert [foreign.get(path).status_code for path in paths] == [401] * 4
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert [foreign.get(path).status_code for path in paths] == [404] * 4


def test_excluded_regions_are_named_by_field():
    records = [{"field_id": "a", "observation_id": json.dumps(["a", "nuclei", 3]), "excluded": True}, {"field_id": "a", "region_id": 4, "excluded": False},
               {"field_id": "b", "region_id": 9, "excluded": False}, {"field_id": "c", "region_id": None, "excluded": True}]
    assert excluded_regions(records) == {"a": [3], "b": []}
    association = {"y_source": {"observation_ledger": records, "plot_data": [{"value": 1}], "metric": "mean"}, "x_source": {"observation_ledger": []}}
    assert without_observations(association) == {"y_source": {"metric": "mean", "excluded_regions": {"a": [3], "b": []}}, "x_source": {"excluded_regions": {}}, "observations": 1}
    assert without_observations({"selection": {"source": "region", "records": records}}) == {"selection": {"source": "region"}, "excluded_regions": {"a": [3], "b": []}, "observations": 0}


def test_a_run_over_many_fields_is_followed_by_what_changed(tmp_path):
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "run"}).json()["id"]
    ids = [register(client, wid, index, outlined=False)["id"] for index in range(30)]
    client.put(f"/v1/workspaces/{wid}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": {"channel_assignment_version": 0, "target": "cell"}})
    path = f"/v1/workspaces/{wid}/runs"
    run = client.post(path, headers=HEADERS, json={"request_id": "a", "spec_version": 1, "target": "cell", "field_ids": ids}).json()
    assert run["sequence"] == 0 and len(run["steps"]) == 30 and client.get(f"{path}/current").json()["id"] == run["id"]
    seen, held = 0, {step["field_id"]: {**step, "result": None} for step in run["steps"]}
    while True:
        while advance_workspace_runs(store, settings):
            pass
        read = client.get(f"{path}/{run['id']}?since={seen}&results=true").json()
        assert len(read["steps"]) <= 2 * RUN_STEPS_PER_WORKSPACE, "only what changed, and what is queued"
        held.update({step["field_id"]: step for step in read["steps"]})
        seen = read["sequence"]
        whole = client.get(f"{path}/{run['id']}?results=true").json()
        assert [held[fid] for fid in ids] == whole["steps"]
        if read["state"] == "succeeded":
            break
        while store.rows(jobs, workspace_id=wid, state="queued"):
            finish_analysis(app, settings)
    assert all(step["result"]["revision_id"] == step["revision_id"] and step["result"]["regions"] == 0 for step in held.values())
    assert client.get(f"{path}/current").json()["steps"] == whole["steps"]
    assert client.post(f"{path}/{run['id']}/accept", headers=HEADERS).status_code == 200
    adopted = client.get(f"/v1/workspaces/{wid}/adopted-results").json()
    assert {result["field_id"]: result["revision_id"] for result in adopted} == {fid: held[fid]["revision_id"] for fid in ids}
    # Adopted: its results are the fields' own, and are not read a second time.
    assert "result" not in client.get(f"{path}/current").json()["steps"][0]


def test_a_nul_character_in_a_reason_holds_nothing_up(tmp_path):
    """JSON keeps it as an escape. PostgreSQL refuses to look inside a document that holds one (docs/architecture.md): the next
    run and a comparison that is sent again find the earlier one in another way."""
    client, app, settings = authenticated(tmp_path)
    store = app.state.store
    base = f"/v1/workspaces/{client.post('/v1/workspaces', headers=HEADERS, json={'title': 'nul'}).json()['id']}"

    def posted(path, body):
        answer = client.post(f"{base}/{path}", headers=HEADERS, json=body)
        assert answer.is_success, answer.text
        return answer.json()

    def run(request_id):
        path = f"{base}/runs/{posted('runs', {'request_id': request_id, 'spec_version': 1, 'target': 'cell', 'field_ids': ids})['id']}"
        while (read := client.get(path).json())["state"] in ("queued", "running"):
            advance_workspace_runs(store, settings)
            while store.rows(jobs, state="queued"):
                finish_analysis(app, settings)
        return read

    *ids, blurred = [register(client, base.rsplit("/", 1)[1], index, outlined=False)["id"] for index in range(4)]
    selection = client.get(f"{base}/selection").json()
    posted("selection", {**selection, "entries": [
        {**entry, "exclusion_reason": "out of\0focus" if entry["field_id"] == blurred else None} for entry in selection["entries"]]})
    client.put(f"{base}/analysis-spec", headers=HEADERS, json={"version": 0, "spec": {
        "channel_assignment_version": 0, "target": "cell", "settings": {"background": "raw"}, "measurement": RAW}})
    first, second = run("a"), run("b")
    assert [step["state"] for step in first["steps"]] == ["succeeded"] * 3
    assert [(step["state"], step["revision_id"]) for step in second["steps"]] == [("reused", step["revision_id"]) for step in first["steps"]]
    posted(f"runs/{second['id']}/accept", {})
    comparison = {"sources": [{"field_id": step["field_id"], "revision_id": step["revision_id"]} for step in first["steps"]],
                  "metadata": {fid: metadata(index) for index, fid in enumerate(ids)}, "workspace_selection": client.get(f"{base}/selection").json(),
                  "expected_active_revision_id": client.get(base).json()["active_revision"]}
    assert comparison["workspace_selection"]["entries"][3]["exclusion_reason"] == "out of\0focus"
    assert posted("region-cohorts", comparison) == posted("region-cohorts", comparison)


def test_the_working_copies_of_a_detector_go_and_its_records_stay(tmp_path):
    """Also those of the detection that sets the size of the nuclei by itself, which works in a folder of its own."""
    engine = tmp_path / "engine"
    (engine / "2").mkdir(parents=True)
    for name in ("nuclear.tif", "nuclei.tif", "request.json", *ENGINE_RECORDS, "2/nuclear.tif", "2/request.json"):
        (engine / name).write_bytes(b"1")
    _drop_working_files(engine)
    assert {path.name for path in engine.iterdir()} == ENGINE_RECORDS
    for name in ENGINE_RECORDS:
        (engine / name).rename(engine / f"{name}.tif")
    _drop_working_files(engine)
    assert not engine.exists()
    _drop_working_files(engine)

