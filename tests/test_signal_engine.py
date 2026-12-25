"""ImageJ/MorphoLibJ signal masks; original plane and explicit threshold rules."""
import json
import os

import numpy as np
import pytest
import tifffile
from cytellect_analysis import engine, signal_engine
from cytellect_analysis.signal_engine import SignalDetectorSpec, detect_positive_regions, imagej_otsu
from pydantic import ValidationError
from scipy import ndimage as ndi


@pytest.mark.parametrize("parameters", [
    {}, {"threshold_method": "manual"}, {"threshold_method": "otsu", "threshold": 10.0},
    {"threshold_method": "manual", "threshold": float("nan")},
])
def test_no_implicit_or_inconsistent_threshold(parameters):
    with pytest.raises(ValidationError):
        SignalDetectorSpec(**parameters)


def test_adapter_preserves_source_and_validates_operation(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    java = runtime / "java"
    java.write_bytes(b"fixed test executable")
    monkeypatch.setattr(engine, "runtime_info", lambda _: (
        runtime, java, {"model": {"sha256": "a" * 64}, "plugins": []}))
    image = np.arange(20, dtype=np.uint16).reshape(4, 5)
    image.flags.writeable = False
    parameters = SignalDetectorSpec(threshold_method="manual", threshold=8.0)

    def execute(output, *_):
        request = json.loads((output / "request.json").read_text())
        assert request["mode"] == "signal-only"
        np.testing.assert_array_equal(tifffile.imread(output / "signal.tif"), image)
        tifffile.imwrite(output / "regions.tif", (image > 8).astype(np.float32))
        (output / "engine-result.json").write_text(json.dumps({
            "operation": "signal-only", "parameters": request["detector"],
            "status": "candidate", "biological_positivity_established": False,
        }))
        return engine._assets()

    monkeypatch.setattr(engine, "_execute_bridge", execute)
    labels, info = detect_positive_regions(image, parameters, tmp_path / "out", "fixed")
    np.testing.assert_array_equal(labels > 0, image > 8)
    assert labels.shape == image.shape and labels.dtype == np.uint32
    assert info["signal_detector_protocol_version"] == "1.0.0"
    assert "model_sha256" not in info
    assert info["exploratory_threshold"] and not info["biological_positivity_established"]


def numbered(selected, least):
    """The regions of a plane, counted in the order of their first pixels, as ImageJ and the bridge number them."""
    labels = ndi.label(selected, np.ones((3, 3), bool))[0]
    keep = np.bincount(labels.ravel()) >= least
    keep[0] = False
    return np.where(keep, np.cumsum(keep), 0)[labels]


@pytest.mark.parametrize("method", ["otsu", "manual"])
def test_a_large_field_in_tiles_has_the_regions_of_the_whole_field(tmp_path, monkeypatch, method):
    """Random numbers, to check the arithmetic at the borders of tiles: a third of the pixels, touching in all ways."""
    image = np.random.default_rng(2).integers(0, 4000, (700, 900), np.uint16)
    monkeypatch.setattr(signal_engine, "ONE_RUN_SIDE", 500)
    monkeypatch.setattr(signal_engine, "CORE_PX", 256)
    monkeypatch.setattr(signal_engine, "MARGIN_PX", 64)
    monkeypatch.setattr(engine, "_running_engine", lambda _: __import__("contextlib").nullcontext())
    requests = []

    def once(part, parameters, output, executable, scratch):
        requests.append(part.shape)
        assert parameters.threshold_method == "manual" and parameters.minimum_area_px == 1
        return numbered(part > parameters.threshold, 1).astype(np.uint32), {"operation": "signal-only"}

    monkeypatch.setattr(signal_engine, "_detect_once", once)
    given = {"threshold": 2700.0} if method == "manual" else {}
    labels, info = detect_positive_regions(image, SignalDetectorSpec(threshold_method=method, minimum_area_px=3, **given), tmp_path, "fixed")
    if method == "otsu":
        low, high = image.min(), image.max()
        bins = np.minimum(255, ((image.astype(np.float32) - low) * np.float32(256) / np.float32(high - low)).astype(int))
        otsu = imagej_otsu(np.bincount(bins.ravel(), minlength=256))
        assert info["otsu_bin"] == otsu
        selected = bins > otsu
    else:
        selected = image > 2700
    np.testing.assert_array_equal(labels, numbered(selected, 3))
    assert len(requests) == info["detection_tiles"]["count"] == 12 and info["status"] == "candidate"
    assert info["parameters"]["threshold_method"] == method and isinstance(labels, np.memmap)


def test_a_large_uniform_field_has_no_threshold(tmp_path, monkeypatch):
    monkeypatch.setattr(signal_engine, "ONE_RUN_SIDE", 30)
    labels, info = detect_positive_regions(np.full((40, 50), 9, np.uint8), SignalDetectorSpec(threshold_method="otsu"), tmp_path, "unused")
    assert info["status"] == "indeterminate" and not labels.any() and info["detection_minimum"] == info["detection_maximum"] == 9


@pytest.mark.fiji
def test_real_fiji_gives_a_public_image_the_same_regions_in_tiles(tmp_path, monkeypatch):
    runtime = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not runtime:
        pytest.skip("Locked Fiji runtime is required for this integration check")
    from pathlib import Path

    images = sorted((Path(__file__).resolve().parents[1] / "fixtures/public/bbbc039/image").glob("*.tif"))[:2]
    monkeypatch.setattr(signal_engine, "CORE_PX", 256)
    monkeypatch.setattr(signal_engine, "MARGIN_PX", 64)
    monkeypatch.setattr(engine, "_bridge_cache", tmp_path / "cache")
    with engine._running_engine(tmp_path):  # one Fiji for all
        for number, path in enumerate(images):
            image = tifffile.imread(path)
            for sigma, split in ((0.0, False), (1.5, False), (0.0, True)):
                parameters = SignalDetectorSpec(threshold_method="otsu", smoothing_sigma_px=sigma, minimum_area_px=20, split_touching=split)
                monkeypatch.setattr(signal_engine, "ONE_RUN_SIDE", 4096)
                whole, first = detect_positive_regions(image, parameters, tmp_path / f"{number}-{sigma}-{split}", runtime, tmp_path)
                monkeypatch.setattr(signal_engine, "ONE_RUN_SIDE", 300)
                tiled, second = detect_positive_regions(image, parameters, tmp_path / f"{number}-{sigma}-{split}-tiles", runtime, tmp_path)
                assert first["otsu_bin"] == second["otsu_bin"]
                if sigma == 0 and not split:
                    np.testing.assert_array_equal(whole, tiled)
                else:  # SciPy's and ImageJ's blur differ in the last digits, and a separation can lie one pixel aside
                    assert abs(int(whole.max()) - int(tiled.max())) <= max(1, 0.02 * whole.max())
                    assert np.count_nonzero((whole > 0) != (tiled > 0)) <= 2e-3 * image.size


@pytest.mark.fiji
@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_real_fiji_otsu_manual_uniform_and_original_pixels(tmp_path, dtype):
    runtime = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not runtime:
        pytest.skip("Locked Fiji runtime is required for this integration check")
    # Known disconnected foreground, including an isolated pixel to remove.
    image = np.full((48, 64), 12, dtype=dtype)
    image[4:12, 5:15] = 160
    image[22:35, 40:55] = 220
    image[40, 2] = 220
    expected = image > 12
    expected[40, 2] = False
    original = image.copy()
    for method in ("otsu", "manual"):
        parameters = SignalDetectorSpec(threshold_method=method,
                                        threshold=12.0 if method == "manual" else None,
                                        minimum_area_px=2)
        labels, info = detect_positive_regions(image, parameters, tmp_path / method, runtime)
        np.testing.assert_array_equal(labels > 0, expected)
        assert set(np.unique(labels)) == {0, 1, 2}
        assert info["status"] == "candidate" and info["headless"]
        assert info["connectivity"] == 8 and info["operation"] == "signal-only"
        # Analytical reference uses the original uint source, never blurred input.
        assert sorted(image[labels == i].sum(dtype=np.float64) for i in (1, 2)) == [12800, 42900]
    uniform = np.full_like(image, 90)
    labels, info = detect_positive_regions(uniform, SignalDetectorSpec(threshold_method="otsu"),
                                           tmp_path / "uniform", runtime)
    assert not labels.any() and info["status"] == "indeterminate"
    np.testing.assert_array_equal(image, original)
