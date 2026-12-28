"""Exports that earlier versions made are calculated again to the same results. Each file was made with the code of the commit that it is named
after: six images of numbers, compared by the brightness of the nuclei, by that of another stain and by area, with the comparisons 2.1.0
and 3.0.0. (The drawn figures were taken out of them, and from the hashes of the program's files that of
``cytellect_api/openapi.py``: the scan for secrets takes "api" with such a hash for a key.)"""
import json
import zipfile
from pathlib import Path

import pytest
from cytellect_analysis.region_exports import replay_region_bundle

EXPORTS = sorted((Path(__file__).parent / "saved_exports").glob("*.zip"))


@pytest.mark.parametrize("export", EXPORTS, ids=lambda path: path.stem)
def test_an_export_of_an_earlier_version_gives_its_results_again(tmp_path, export):
    with zipfile.ZipFile(export) as archive:
        archive.extractall(tmp_path / "bundle")
    saved = [json.loads(path.read_text(encoding="utf-8")) for path in sorted((tmp_path / "bundle/statistics").glob("*/result.json"))]
    assert {(result["spec"]["version"], result["metric"]) for result in saved} == {(version, metric) for version in ("2.1.0", "3.0.0") for metric in ("mean", "area_px")} and len(saved) == 6
    replayed = replay_region_bundle(tmp_path / "bundle", tmp_path / "bundle/raw", tmp_path / "again")
    assert replayed["matched_saved_measurements"] and replayed["matched_saved_comparisons"]


def test_every_version_is_there():
    assert len(EXPORTS) == 3
