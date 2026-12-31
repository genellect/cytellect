"""Images are listed as the screen lists them, in tables, files and pages; what is calculated from them does not depend on it."""
import csv
import io
import zipfile

import pytest
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.common_statistics_figures import render_common_statistics
from cytellect_analysis.list_order import described_as_listed, listed, rows_listed
from cytellect_analysis.older_results import LISTED, as_before
from cytellect_analysis.region_exports import _recompute_statistics, replay_region_bundle
from cytellect_api.db import jobs, revisions
from cytellect_worker.main import process_one
from sqlalchemy import select
from test_api_worker import HEADERS
from test_region_cohorts import setup_cohort
from test_region_comparison import comparison_fixture


def names(text):
    """The images of a table, in the order of its rows."""
    return [*dict.fromkeys(row["field_id"] for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))]


def test_only_what_names_an_image_is_moved_and_an_unknown_one_comes_last():
    rows = [{"field_id": fid, "n": n} for n, fid in enumerate("abca")]
    assert [row["n"] for row in rows_listed(rows, ["c", "a"])] == [2, 0, 3, 1]
    assert rows_listed(rows, ()) == rows_listed(rows, None) == rows and rows_listed([{"condition": "B"}, {"condition": "A"}], ["c"]) == [{"condition": "B"}, {"condition": "A"}]
    assert listed("abc", ["c", "a"]) == ["c", "a", "b"] and listed("bac", None) == ["b", "a", "c"]
    # A description of an earlier version stays as it was then.
    described = {"selection": {"by_field": rows, "records": rows}, "plot_data": rows, "field_summary": rows, "missingness": []}
    with as_before(LISTED - 1):
        assert described_as_listed({**described}, {"list_order": ["c", "a"]}) == described


def test_a_comparison_writes_its_images_as_listed_and_calculates_and_draws_the_same(tmp_path):
    report, config = comparison_fixture((("A", [10, 11, 9.5]), ("B", [14, 15, 13.5])))
    result = analyze_region_comparison(report, config, {"mode": "region-experimental-unit", "version": "3.0.0", "conditions": ["B", "A"], "control": "B",
        "selection": {"source": "region", "region_set_id": "regions", "metric": "mean", "channel_id": "actin"}})
    order = ["B2", "B0", "B1", "A1", "A2", "A0"]
    drawn = {name: render_common_statistics(result, tmp_path / name, list_order=given) for name, given in (("before", ()), ("listed", order))}
    text = {name: {file: (tmp_path / name / file).read_text(encoding="utf-8") for file in found["source_files"] if file.endswith((".csv", ".svg", ".md"))} for name, found in drawn.items()}
    for file in ("plot-data.csv", "observations.csv", "field-summary.csv", "source-fields.csv"):
        assert names(text["listed"][file]) == order != names(text["before"][file])
        assert sorted(text["listed"][file].splitlines()) == sorted(text["before"][file].splitlines())
    moved = {file for file in text["before"] if text["before"][file] != text["listed"][file]}
    assert moved == {"plot-data.csv", "observations.csv", "field-summary.csv", "source-fields.csv", "fields.svg"}  # and not figure.svg
    # The check of the images stands by experiments, and numbers the images as the list does.
    assert sorted((row["number"], row["field_id"]) for row in drawn["listed"]["field_check"]["fields"]) == [*enumerate(order, 1)]


@pytest.mark.parametrize("backwards", [False, True])
def test_a_set_of_images_is_listed_as_it_was_sent_from_its_table_to_its_archive(tmp_path, backwards):
    client, app, settings, wid, body, _ = setup_cohort(tmp_path, exclude=False)
    store, order = app.state.store, sorted((source["field_id"] for source in body["sources"]), reverse=backwards)
    sent = {**body, "sources": sorted(body["sources"], key=lambda source: order.index(source["field_id"]))}

    def assembled(request):
        with store.read() as conn:
            before = len(conn.execute(select(revisions.c.id)).all())
            active = client.get(f"/v1/workspaces/{wid}").json()["active_revision"]
        answer = client.post(f"/v1/workspaces/{wid}/region-cohorts", json={**request, "expected_active_revision_id": active}, headers=HEADERS)
        assert answer.status_code == 202, answer.text
        while process_one(store, settings):
            pass
        with store.read() as conn:
            return answer.json()["revision_id"], len(conn.execute(select(revisions.c.id)).all()) - before
    rid, made = assembled(sent)
    config = store.one(revisions, id=rid)["config"]
    assert made == 1 and config["list_order"] == order and config["field_ids"] == sorted(order)

    client.post(f"/v1/revisions/{rid}/review", headers=HEADERS)
    recipe = config["recipe"]["region_set_id"]
    asked = {"mode": "descriptive", "selection": {"source": "region", "region_set_id": recipe, "channel_id": None, "metric": "area_px"}, "figure_policy": {"version": "2.0.0", "layout": "field-pages"}}
    job = client.post(f"/v1/revisions/{rid}/descriptive", headers=HEADERS, json=asked).json()["job_id"]
    assert process_one(store, settings)
    result = client.get(f"/v1/jobs/{job}/result").json()
    assert [row["field_id"] for row in result["field_summary"]] == result["figure"]["field_order"] == order
    assert names(client.get(f"/v1/jobs/{job}/files/plot-data.csv").text) == order

    export = client.post(f"/v1/revisions/{rid}/export", headers=HEADERS).json()["job_id"]
    assert process_one(store, settings)
    with zipfile.ZipFile(store.safe_path(store.one(jobs, id=export)["result_dir"], "analysis.zip")) as archive:
        archive.extractall(tmp_path / "bundle")
    for file in ("regions.csv", "field-outcomes.csv", "statistics/0/plot-data.csv"):
        assert names((tmp_path / "bundle" / file).read_text(encoding="utf-8")) == order
    replayed = replay_region_bundle(tmp_path / "bundle", store.safe_path("workspaces", wid, "fields"), tmp_path / "replay")
    assert replayed["matched_saved_measurements"] and replayed["matched_saved_descriptions"]

    # One the version before calculated of this very set (a return to it) lists the images by their numbers, and is still the same result.
    from cytellect_analysis.saved_report import read_report

    report = read_report(store.files.get(store.one(revisions, id=rid)["result_dir"], "measurements.json"))
    by_number = {**result, **{name: sorted(result[name], key=lambda row: row["field_id"]) for name in ("plot_data", "field_summary")},
                 "selection": {**result["selection"], **{name: sorted(result["selection"][name], key=lambda row: row["field_id"]) for name in ("by_field", "records")}}}
    provenance = {"fields": {fid: {} for fid in order}}
    again = _recompute_statistics(report, {**config, "review_record": store.one(revisions, id=rid)["review_record"]}, {key: value for key, value in by_number.items() if key != "mask_corrections"}, None, provenance)
    assert again["field_summary"] == by_number["field_summary"]

    # The same images again make nothing new; in another order one set more, and in the first order again none.
    other = {**sent, "sources": sent["sources"][::-1]}
    assert assembled(sent) == (rid, 0)
    second, made = assembled(other)
    assert made == 1 and second != rid
    assert assembled(sent)[1] == assembled(other)[1] == 0
