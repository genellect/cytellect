"""The pixel size that a TIFF file records (pixel_size.py). What is checked is how a header is read; the pixels are the
smallest arrays that make a file (synthetic). The values of 103 real public files were compared with Bio-Formats (#411)."""
import json
import struct
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from cytellect_analysis import pixel_size
from cytellect_analysis.pixel_size import (
    beside_the_size,
    field_pixel_size,
    recorded_pixel_size,
    tiff_pixel_size,
)
from test_api_worker import HEADERS
from test_region_upload_idempotency import setup_upload

PIXELS = np.arange(144, dtype=np.uint16).reshape(12, 12)


def imagej(path, unit="micron", resolution=(6153846, 1000000), more="", **options):
    """A file as ImageJ writes it: its own text, and the resolution in pixels per unit without a unit of TIFF."""
    text = "ImageJ=1.54p\n" + (f"unit={unit}\n" if unit else "") + more + "loop=false\n"
    tifffile.imwrite(path, PIXELS, description=text, resolution=(resolution, resolution), resolutionunit=options.pop("resolutionunit", 1), metadata=None, **options)
    return path


@pytest.mark.parametrize(("unit", "units"), [("micron", 10**6), ("um", 10**6), ("\\u00B5m", 10**6), ("microns", 10**6), ("nm", 10**9), ("mm", 10**3)])
def test_the_unit_of_imagej_says_what_the_resolution_means(tmp_path, unit, units):
    size = recorded_pixel_size(imagej(tmp_path / "a.tif", unit, (6153846, units)))
    assert size["source"] == "imagej_metadata"
    assert size["pixel_size_x_um"] == size["pixel_size_y_um"] == pytest.approx(.1625)


@pytest.mark.parametrize("unit", ["um", "micron", "\\u00B5m"])
def test_pixels_per_centimetre_beside_the_unit_um_are_read_as_imagej_reads_them(tmp_path, unit):
    """As ImageJ2 (SCIFIO) writes 0.325 µm; taken for pixels per µm it would be 10,000 times too small."""
    size = recorded_pixel_size(imagej(tmp_path / "a.tif", unit, (307692307, 10000), resolutionunit=3))
    assert size["pixel_size_x_um"] == size["pixel_size_y_um"] == pytest.approx(.325)
    # The tag names a centimetre and the numbers count per µm: no reading gives a microscope's size.
    assert recorded_pixel_size(imagej(tmp_path / "b.tif", unit, (6153846, 1000000), resolutionunit=3)) is None


def test_a_resolution_that_is_no_pixel_size_is_none(tmp_path):
    files = {"the dpi of a screen": tmp_path / "dpi.tif", "no resolution": tmp_path / "none.tif"}
    tifffile.imwrite(files["the dpi of a screen"], PIXELS, resolution=(72, 72), resolutionunit=2, metadata=None)
    tifffile.imwrite(files["no resolution"], PIXELS, metadata=None)
    files |= {
        "inches": imagej(tmp_path / "inch.tif", "inch", (72, 1), resolutionunit=2), "pixels": imagej(tmp_path / "pixel.tif", "pixel"),
        "300 dpi that ImageJ saved again": imagej(tmp_path / "cm.tif", "cm", (11811, 100), resolutionunit=3),
        "per inch beside um": imagej(tmp_path / "um-inch.tif", "um", (6153846, 1000000), resolutionunit=2),
        "smaller than an atom": imagej(tmp_path / "tiny.tif", resolution=(4000000000, 1)),
        "no unit": imagej(tmp_path / "no-unit.tif", ""), "two units": imagej(tmp_path / "two.tif", more="yunit=sec\n"),
        "a scale that was never set": imagej(tmp_path / "mm.tif", "mm", (1, 1)), "nothing": imagej(tmp_path / "zero.tif", resolution=(0, 1)),
        "no number": imagej(tmp_path / "nan.tif", resolution=(7, 13)), "no image": tmp_path / "text.tif", "no file": tmp_path / "absent.tif"}
    files["no image"].write_bytes(b"II*\0 not a picture")
    seven, none = (struct.pack("<II", 7, below) for below in (13, 0))  # a fraction that no writer makes
    files["no number"].write_bytes(files["no number"].read_bytes().replace(seven, none))
    assert {name: recorded_pixel_size(path) for name, path in files.items()} == dict.fromkeys(files)


def test_a_resolution_that_may_be_the_size_is_told_with_its_unit(tmp_path):
    """Beside a file that says that it is the size, one of a screen or a print, and one that was never set, of which nothing is told."""
    def beside(resolution, unit=None, resolutionunit=1, text=True):
        path = tmp_path / "a.tif"
        if text:
            imagej(path, unit or "", resolution, resolutionunit=resolutionunit)
        else:
            tifffile.imwrite(path, PIXELS, resolution=resolution, resolutionunit=resolutionunit, metadata=None)
        with tifffile.TiffFile(path) as tif:
            return tiff_pixel_size(tif) is None and beside_the_size(tif)
    assert beside((500000, 13), resolutionunit=3) == beside(((500000, 13),) * 2, resolutionunit=3, text=False) == (pytest.approx(.26), "µm")
    assert beside(((254000, 1),) * 2, resolutionunit=2, text=False) == (pytest.approx(.1), "µm")
    assert beside((50, 13)) == beside((50, 13), "pixel") == (pytest.approx(.26), None) and beside((50, 13), "mil") == (pytest.approx(.26), "mil")
    for dpi in (72, 96, 300, 700, 2400):
        assert beside((dpi, 1), "inch", 2) is None and beside(((dpi * 100, 254),) * 2, resolutionunit=3, text=False) is None
    for dots in (118, 236, 472):  # 300, 600 and 1200 per inch, rounded
        assert beside(((dots, 1),) * 2, resolutionunit=3, text=False) is None
    assert beside(((50, 13),) * 2, resolutionunit=5, text=False) == (pytest.approx(.26), "µm") and beside((50, 13), "a\x01b") == (pytest.approx(.26), None)
    assert beside((1, 1)) is None and beside((0, 1000), resolutionunit=3) is None and beside((72, 1)) is None
    assert beside(((500000, 13), (400000, 13)), resolutionunit=3, text=False) is None
    assert beside((6153846, 1000000), "um") is False


def test_ome_records_it_with_the_pixels_and_at_first_with_the_image(tmp_path):
    def ome(name, image="", pixels=""):
        text = (f'<?xml version="1.0"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0" {image}><Pixels ID="Pixels:0" '
                f'DimensionOrder="XYCZT" Type="uint16" SizeX="12" SizeY="12" SizeC="1" SizeZ="1" SizeT="1" {pixels}><Channel ID="Channel:0:0"/><TiffData/></Pixels></Image></OME>')
        tifffile.imwrite(tmp_path / name, PIXELS, description=text, metadata=None)
        return recorded_pixel_size(tmp_path / name)
    assert ome("nm.tif", pixels='PhysicalSizeX="0.2" PhysicalSizeY="200" PhysicalSizeYUnit="nm"') == {
        "pixel_size_x_um": .2, "pixel_size_y_um": pytest.approx(.2), "source": "ome_metadata"}
    assert ome("first.tif", image='PixelSizeX="0.6459" PixelSizeY="0.6459" PixelSizeZ="0"')["pixel_size_y_um"] == .6459
    assert ome("one.tif", pixels='PhysicalSizeX="0.2"') is None and ome("none.tif") is None
    assert ome("pixel.tif", pixels='PhysicalSizeX="1" PhysicalSizeXUnit="pixel" PhysicalSizeY="1"') is None
    # A 72 and a 300 dpi file that Fiji saved as OME-TIFF; a size between them can be a slide scanner's or a macro lens's.
    dpi = {size: ome("dpi.tif", pixels=f'PhysicalSizeX="{size}" PhysicalSizeY="{size}"') for size in (25400 / 72, 25400 / 300, "84.6666", 80)}
    assert [size for size, found in dpi.items() if found] == [80]


def test_metamorph_and_metaxpress_record_it_in_their_own_way(tmp_path):
    def series(name, state="on", unit="um"):
        plane = {"spatial-calibration-state": ("bool", state), "spatial-calibration-x": ("float", "0.65"),
                 "spatial-calibration-y": ("float", "0.65"), "spatial-calibration-units": ("string", unit), "image-name": ("string", "DAPI")}
        text = "<MetaData><PlaneInfo>" + "".join(f'<prop id="{key}" type="{kind}" value="{value}"/>' for key, (kind, value) in plane.items()) + "</PlaneInfo></MetaData>"
        tifffile.imwrite(tmp_path / name, PIXELS, description=text, software="MetaSeries", resolution=(72, 72), resolutionunit=2, metadata=None)
        return recorded_pixel_size(tmp_path / name)
    assert series("on.tif") == {"pixel_size_x_um": .65, "pixel_size_y_um": .65, "source": "metamorph_metadata"}
    assert series("off.tif", state="off") is None and series("false.tif", state="false") is None and series("pixel.tif", unit="pixel") is None

    def stack(**record):
        found = {"SpatialCalibration": 1, "XCalibration": .645, "YCalibration": .645, "CalibrationUnits": "um", **record}
        return pixel_size._metamorph(SimpleNamespace(is_metaseries=False, stk_metadata=found))
    assert stack() == {"pixel_size_x_um": .645, "pixel_size_y_um": .645, "source": "metamorph_metadata"}
    assert stack(SpatialCalibration=0) is None and stack(CalibrationUnits="") is None and stack(XCalibration=0) is None


def test_the_images_of_one_field_have_to_agree(tmp_path):
    a, b = imagej(tmp_path / "a.tif"), imagej(tmp_path / "b.tif", resolution=(6153900, 1000000))
    other, silent = imagej(tmp_path / "other.tif", resolution=(3076923, 1000000)), tmp_path / "silent.tif"
    tifffile.imwrite(silent, PIXELS, metadata=None)
    assert field_pixel_size([a, b, silent]) == recorded_pixel_size(a) == field_pixel_size([silent, a])
    assert field_pixel_size([a, other]) is None and field_pixel_size([silent]) is None and field_pixel_size([]) is None


def test_a_field_of_single_files_has_the_size_its_files_record(tmp_path):
    client, store, wid = setup_upload(tmp_path / "data")
    files = [imagej(tmp_path / "a.tif").read_bytes(), imagej(tmp_path / "b.tif", more="info=GFP\n").read_bytes()]

    def send(number, *, source="filename", files=files, **more):
        spec = {"version": "1.1.0", "client_upload_id": f"10000000-0000-0000-0000-00000000000{number}", "display_name": "f", **more,
                "channels": [{"channel_id": f"c{i + 1}", "label": f"c{i + 1}", "stain": "GFP" if i else "DAPI", "identity_source": source} for i in range(2)]}
        answer = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS, data={"specification": json.dumps(spec)},
                             files={f"ch{i}": ("f.tif", content, "image/tiff") for i, content in enumerate(files)})
        assert answer.status_code == 201, answer.text
        return answer.json()

    field = send(1)
    size = dict.fromkeys(("pixel_size_x_um", "pixel_size_y_um"), pytest.approx(1 / 6.153846))
    assert field["image_info"]["calibration"] == {**size, "source": "file"}
    assert field["image_info"]["calibration_proposal"] == {**size, "source": "imagej_metadata"}
    # The same images, sent again when only the evidence for a stain changed, are the same field.
    assert send(2, source="user_entered")["id"] == field["id"]
    # A size that is stated goes before the file's, which stays known; it makes another field, as it did.
    stated = {"pixel_size_x_um": .2, "pixel_size_y_um": .2, "source": "entered"}
    other = send(3, calibration=stated)
    assert other["id"] != field["id"] and other["image_info"]["calibration"] == stated
    assert other["image_info"]["calibration_proposal"]["source"] == "imagej_metadata"
    differing = send(4, files=[files[0], imagej(tmp_path / "c.tif", resolution=(3076923, 1000000)).read_bytes()])["image_info"]
    assert differing["calibration"] is None and differing["calibration_proposal"] is None
    assert client.get(f"/v1/workspaces/{wid}/acquisition").json()["pixel_sizes"]["known_field_ids"] == sorted([field["id"], other["id"]])
