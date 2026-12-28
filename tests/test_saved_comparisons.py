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

SAVED = json.loads(gzip.decompress((Path(__file__).parent / "saved_comparisons.json.gz").read_bytes()))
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


def test_a_result_of_today_has_no_mean_over_two_scales():
    saved = SAVED["dd8677f58"]["one experiment in fractions"]
    assert all(row["mean"] is not None for row in saved["result"]["means"])
    asked = {key: saved["result"]["spec"][key] for key in ("mode", "version", "selection", "conditions", "control")}
    assert [row["mean"] for row in analyze_region_comparison(saved["report"], saved["config"], asked)["means"]] == [None, None]
