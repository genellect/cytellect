"""Comparisons as the released versions saved them (02d43b131 #414, 50e916da3 #425, dd8677f58 #442) are calculated again in the form of
their time. ``saved_comparisons.json.gz`` holds the results that the code of each version made, with the report, the settings and the
provenance that they were made of: the numbers of test_region_comparison.py and test_gfp_gated_statistics.py. Nothing in it is
from this code, and it is not to be made anew."""
import copy
import gzip
import json
from pathlib import Path

import pytest
from cytellect_analysis.common_statistics import analyze_region_comparison
from cytellect_analysis.region_exports import _matches, _recompute_statistics, _render_statistics
from cytellect_api.db import jobs
from cytellect_worker.main import process_one
from test_api_worker import HEADERS, authenticated
from test_region_comparison_api import comparison_request, reviewed_units

SAVED = json.loads(gzip.decompress((Path(__file__).parent / "saved_comparisons.json.gz").read_bytes()))
# Two of them with the words of their figures, as dd8677f58 wrote them.
TEXTS = json.loads(gzip.decompress((Path(__file__).parent / "saved_figure_texts.json.gz").read_bytes()))
CASES = [(version, name) for version, cases in SAVED.items() for name in cases]


def again(saved, result):
    return json.loads(json.dumps(_recompute_statistics(saved["report"], saved["config"], result, provenance=saved["provenance"])))


@pytest.mark.parametrize("version,name", CASES)
def test_a_result_of_a_released_version_is_calculated_again_as_it_was(version, name, tmp_path):
    saved = SAVED[version][name]
    result = saved["result"]
    calculated = again(saved, result)
    assert calculated == {key: value for key, value in result.items() if key != "figure"}
    _render_statistics(calculated, tmp_path, methods_template=result["figure"]["common_statistics_methods"], saved_figure=result["figure"])
    assert (tmp_path / "methods.md").is_file()
    # Another number is not taken for an earlier form.
    changed = copy.deepcopy(result)
    changed["unit_summary"][0]["value"] += 1
    assert not _matches(changed, again(saved, changed))


@pytest.mark.parametrize("name", TEXTS)
def test_the_figure_of_a_result_of_a_released_version_keeps_its_words(name, tmp_path):
    saved, figure = TEXTS[name], TEXTS[name]["result"]["figure"]
    _render_statistics(again(saved, saved["result"]), tmp_path, methods_template=figure["common_statistics_methods"], saved_figure=figure)
    texts = dict(saved["texts"])
    # What nobody knew is not said any more: whether other images had been left out (#417).
    texts["methods.md"] = texts["methods.md"].replace("No image was left out by the researcher, and no outline", "No outline")
    assert {file: (tmp_path / file).read_text(encoding="utf-8") for file in texts} == texts


def test_a_result_of_a_released_version_is_opened(tmp_path):
    """Its request can name the corrected brightness, which one of today leaves to the comparison."""
    client, app, settings = authenticated(tmp_path)
    _, rid, _ = reviewed_units(client, app, settings)
    store, result = app.state.store, {**SAVED["dd8677f58"]["a corrected brightness"]["result"], "revision_id": rid}
    response = client.post(f"/v1/revisions/{rid}/common-statistics", headers=HEADERS, json={
        "mode": "region-experimental-unit", "version": "3.0.0", "conditions": ["A", "B"], "selection": {**comparison_request()["selection"], "metric": "mean"}})
    assert response.status_code == 202, response.text
    process_one(store, settings)
    job = store.one(jobs, id=response.json()["job_id"])
    assert job["state"] == "succeeded", job["error"]
    store.files.get(job["result_dir"], "result.json").write_text(json.dumps(result), encoding="utf-8")
    opened = client.get(f"/v1/jobs/{job['id']}/common-statistics")
    assert opened.status_code == 200, opened.text
    assert opened.json()["means"] == result["means"] and opened.json()["spec"]["selection"]["metric"] == "mean_corrected"


def test_a_result_of_today_has_no_mean_over_two_scales():
    saved = SAVED["dd8677f58"]["one experiment in fractions"]
    assert all(row["mean"] is not None for row in saved["result"]["means"])
    asked = {key: saved["result"]["spec"][key] for key in ("mode", "version", "selection", "conditions", "control")}
    today = analyze_region_comparison(saved["report"], saved["config"], asked)
    assert [row["mean"] for row in today["means"]] == [None, None] and today["brightness"]["basis"] == "above_background"
