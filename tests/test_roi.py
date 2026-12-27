import io
import zipfile

import numpy as np
import pytest
from cytellect_analysis import roi
from cytellect_analysis.roi import export_roi_zip, import_roi_zip, run_count, write_rois
from roifile import ROI_TYPE, ImagejRoi


def test_roi_exact_holes_disconnected_edges_sparse_ids(tmp_path):
    labels = np.zeros((20, 24), dtype=np.uint32)
    labels[0:15, 0:12] = 41
    labels[4:9, 3:8] = 0
    labels[17, 18:24] = 41
    labels[11:16, 14:20] = 7
    path = export_roi_zip(labels, tmp_path / "rois.zip")
    np.testing.assert_array_equal(import_roi_zip(path), labels)
    with zipfile.ZipFile(path) as archive:
        assert all(ImagejRoi.frombytes(archive.read(name)).roitype == ROI_TYPE.RECT
                   for name in archive.namelist() if name.endswith(".roi"))


def test_reject_arbitrary_roi_and_tampered_geometry(tmp_path):
    with io.BytesIO() as data:
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("polygon.roi", ImagejRoi.frompoints([[0, 0], [2, 0], [2, 3]]).tobytes())
        with pytest.raises(ValueError, match="unsupported_roi_format"):
            import_roi_zip(data.getvalue())
    labels = np.ones((3, 3), dtype=np.uint32)
    path = export_roi_zip(labels, tmp_path / "rois.zip")
    with zipfile.ZipFile(path) as source, io.BytesIO() as buffer:
        with zipfile.ZipFile(buffer, "w") as target:
            for name in source.namelist():
                content = source.read(name)
                if name.endswith(".roi"):
                    changed = ImagejRoi.frombytes(content)
                    changed.right -= 1
                    content = changed.tobytes()
                target.writestr(name, content)
        with pytest.raises(ValueError, match="roi_pixel_set_changed"):
            import_roi_zip(buffer.getvalue())


def test_corners_beyond_16_bits_are_read_as_written(tmp_path):
    """ImageJ takes a corner as a 16-bit number up to about 60,000; farther out the rectangle is given in floats."""
    labels = np.zeros((3, 70_001), dtype=np.uint32)
    for left in (100, 32_760, 40_000, 59_990, 65_530, 69_991):
        labels[1, left:left + 10] = left
    path = export_roi_zip(labels, tmp_path / "rois.zip")
    np.testing.assert_array_equal(import_roi_zip(path), labels)
    with zipfile.ZipFile(path) as archive:
        far = [ImagejRoi.frombytes(archive.read(name)).subpixelrect for name in sorted(archive.namelist()) if name.endswith(".roi")]
    assert far == [False, False, False, False, True, True]


def test_too_many_runs_for_imagej_leave_a_note(tmp_path, monkeypatch):
    monkeypatch.setattr(roi, "MAX_RUNS", 5)
    labels = np.zeros((4, 6), dtype=np.uint32)
    labels[:, 1], labels[1, 4] = 3, 8
    assert run_count(labels) == 5 and write_rois(labels, tmp_path / "rois.zip").name == "rois.zip"
    labels[2, 4] = 8
    note = write_rois(labels, tmp_path / "other/rois.zip")
    assert note.name == "rois.txt" and "6 runs" in note.read_text() and not (tmp_path / "other/rois.zip").exists()
    with pytest.raises(ValueError, match="roi_complexity_exceeded"):
        export_roi_zip(labels, tmp_path / "more.zip")
