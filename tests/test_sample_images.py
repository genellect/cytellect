"""The public images of 「見本の画像で試す」: what lies in the ZIPs is what their record says (scripts/sample_images.py), and the import reads it."""
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest
import tifffile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import flow_files  # noqa: E402

FOLDER = ROOT / "apps/web/public/samples/try"
RECORD = json.loads((FOLDER / "sets.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("listed", RECORD["sets"], ids=lambda one: one["id"])
def test_the_images_are_the_recorded_pixels_of_the_public_files(listed):
    assert listed["licence"] in ("CC0", "CC BY 3.0", "CC BY 4.0") and listed["page"].startswith("https://") and listed["citation"]
    with zipfile.ZipFile(FOLDER / f"{listed['id']}.zip") as held:
        assert held.testzip() is None
        assert held.namelist() == [f"{listed['folder']}/{entry['file']}" for entry in listed["files"]]
        # The page takes the files out as they lie in the ZIP.
        assert all(part.compress_type == zipfile.ZIP_STORED for part in held.infolist())
        for entry in listed["files"]:
            with tifffile.TiffFile(io.BytesIO(held.read(f"{listed['folder']}/{entry['file']}"))) as file:
                planes = file.series[0].asarray()
                assert all(f'Name="{name}"' in file.ome_metadata for name in listed["colours"])
            assert planes.shape == (len(listed["colours"]), RECORD["side"], RECORD["side"]) and len(entry["of"]) == len(planes)
            assert flow_files.pixels(list(planes)) == entry["pixels"]


def test_every_set_has_two_groups_with_three_images():
    for listed in RECORD["sets"]:
        names = [entry["file"].removesuffix(".ome.tif") for entry in listed["files"]]
        # Three wells of one plate are one experiment: their names say nothing of a replicate, from which the product would read runs.
        inside, numbers = ("Plate1/", "123") if listed["id"] == "fkhr" else ("", ("Rep1", "Rep2", "Rep3"))
        groups = sorted({name.removeprefix(inside).split("_")[0] for name in names})
        assert len(groups) == 2 and sorted(names) == [f"{inside}{group}_{number}" for group in groups for number in numbers]
