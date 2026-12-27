"""Nuclear-only adapter: one native plane, actual parameters and fixed runtime."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import engine
from cytellect_analysis.contracts import Recipe
from cytellect_analysis.options import fast
from cytellect_analysis.region_contracts import NuclearDetectorSpec
from cytellect_analysis.regions import _array_hash


def fake_bridge(tmp_path, monkeypatch, *, output=None, info_change=None):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    java = runtime / "java"
    java.write_bytes(b"fixed test executable")
    calls = []
    monkeypatch.setattr(engine, "runtime_info", lambda executable: (
        runtime, java, {"model": {"sha256": "a" * 64}, "plugins": []},
    ))

    def execute(destination, actual_runtime, actual_java, scratch):
        request = json.loads((destination / "request.json").read_text())
        image = tifffile.imread(destination / "nuclear.tif")
        calls.append((request, image.copy(), scratch))
        assert actual_runtime == runtime and actual_java == java
        assert set(path.name for path in destination.glob("*.tif")) == {"nuclear.tif"}
        labels = (np.zeros(image.shape, dtype=np.float32) if output is None else
                  output(image.shape) if callable(output) else output)
        tifffile.imwrite(destination / "nuclei.tif", labels, photometric="minisblack")
        info = {"operation": "nuclear-only", "model": "Versatile (fluorescent nuclei)",
                "parameters": request["detector"], "headless": True, "n_tiles": 1}
        info.update(info_change or {})
        (destination / "engine-result.json").write_text(json.dumps(info))
        return engine._assets()

    monkeypatch.setattr(engine, "_execute_bridge", execute)
    return calls


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
def test_one_native_plane_and_requested_parameters_preserved(tmp_path, monkeypatch, dtype):
    image = np.arange(24, dtype=dtype).reshape(4, 6)
    image.flags.writeable = False
    original = image.copy()
    calls = fake_bridge(tmp_path, monkeypatch)
    specification = NuclearDetectorSpec(probability=0.67, nms=0.22, percentile_low=2, percentile_high=98)
    labels, info = engine.detect_nuclei(image, specification, tmp_path / "out", "fixed", tmp_path / "scratch")
    request, transported, scratch = calls[0]
    assert request["mode"] == "nuclear-only" and "recipe" not in request
    assert request["detector"] == specification.model_dump(mode="json")
    assert scratch == tmp_path / "scratch"
    np.testing.assert_array_equal(transported, original)
    np.testing.assert_array_equal(image, original)
    assert transported.dtype == image.dtype and labels.dtype == np.uint32 and not labels.any()
    assert info["parameters"] == request["detector"]
    assert info["nuclear_detector_protocol_version"] == "1.0.0"
    assert info["input_sha256"] == _array_hash(image, "|u1" if image.dtype.itemsize == 1 else "<u2")
    assert info["coordinate_transform"] == {"scale_x": 1, "scale_y": 1}
    assert not list((tmp_path / "out").glob("ncl*"))
    assert not list((tmp_path / "out").glob("gfp*"))
    assert not (tmp_path / "out" / "nucleoli.tif").exists()


@pytest.mark.parametrize("image", [np.zeros((40, 30), dtype) for dtype in (np.float32, np.int16, np.uint32)])
def test_the_detector_is_given_8_or_16_bits(tmp_path, monkeypatch, image):
    """The worker hands over a 16-bit copy of any other type (pixel_values.detector_copy)."""
    monkeypatch.setattr(engine, "runtime_info", lambda _: pytest.fail("runtime must not be inspected"))
    with pytest.raises(ValueError, match="fiji_input_format"):
        engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / "out", "unused")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("original,expected", [
    ((2221, 2221), (1643, 1643)), ((4096, 4096), (1643, 1643)),
    ((2049, 3), (2048, 2)), ((1644, 1644), (1643, 1643)),
    ((1536, 1739), (1536, 1739)), ((1800, 1500), (1800, 1500)),
])
def test_detection_work_is_bounded_without_changing_original_shape(original, expected):
    actual = engine.nuclear_detection_shape(original)
    assert actual == expected
    assert max(actual) <= 2048 and actual[0] * actual[1] <= 2_700_000
    assert all(a <= b for a, b in zip(actual, original, strict=True))


@pytest.mark.parametrize("shape,maximum,expected", [
    ((2221, 2221), 320, (320, 320)), ((1024, 2048), 640, (320, 640)),
    ((40, 60), 320, (40, 60)), ((4096, 4096), 2048, (1643, 1643)),
    ((4096, 3), 2048, (2048, 1)), ((100, 200), 64, (32, 64)),
])
def test_explicit_detection_bound_preserves_capacity_and_never_upscales(shape, maximum, expected):
    assert engine.nuclear_detection_shape(shape, detection_max_side=maximum) == expected


@pytest.mark.parametrize("maximum", [True, False, 63, 320.0, "320", np.int64(320)])
def test_invalid_explicit_maximum_fails_before_runtime_or_writes(tmp_path, monkeypatch, maximum):
    monkeypatch.setattr(engine, "runtime_info", lambda _: pytest.fail("runtime must not be inspected"))
    with pytest.raises(ValueError, match="fiji_detection_max_side_invalid"):
        engine.detect_nuclei(np.zeros((80, 90), dtype=np.uint8), NuclearDetectorSpec(),
                             tmp_path / "out", "unused", detection_max_side=maximum)
    assert not (tmp_path / "out").exists()


def test_explicit_maximum_records_identity_when_input_is_smaller(tmp_path, monkeypatch):
    calls = fake_bridge(tmp_path, monkeypatch)
    image = np.arange(80, dtype=np.uint16).reshape(8, 10)
    labels, info = engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / "out", "fixed",
                                       detection_max_side=320)
    np.testing.assert_array_equal(calls[0][1], image)
    assert info["nuclear_detector_protocol_version"] == "1.2.0"
    assert info["requested_detection_max_side_px"] == 320
    assert info["detection_resize_applied"] is False
    assert info["coordinate_transform"]["detection_shape_yx"] == [8, 10]
    assert info["coordinate_transform"]["image_interpolation"] == "none"
    assert info["coordinate_transform"]["anti_aliasing"] is False
    assert info["input_sha256"] == info["detection_input_sha256"]
    assert info["canonical_labels_sha256"] == _array_hash(labels, "<u4")


def test_nearest_pixel_centres_preserve_adjacent_ids_background_and_holes():
    coarse = np.array([[7, 0, 9], [7, 9, 9]], dtype=np.uint32)
    restored = engine._nuclear_labels_to_original(coarse, (5, 7))
    expected = np.array([[7, 7, 0, 0, 0, 9, 9]] * 2 + [[7, 7, 9, 9, 9, 9, 9]] * 3,
                        dtype=np.uint32)
    np.testing.assert_array_equal(restored, expected)
    assert set(np.unique(restored)) == {0, 7, 9}
    assert restored.dtype == np.uint32


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16])
@pytest.mark.parametrize("maximum", [None, 320])
def test_bounded_detection_returns_original_labels_and_measures_original_pixels(tmp_path, monkeypatch, dtype, maximum):
    from cytellect_analysis.regions import (
        BackgroundSpec,
        ChannelSpec,
        RegionMeasurementSpec,
        RegionSetSpec,
        measure_regions,
    )

    image = (np.indices((2221, 2221))[1] % 251).astype(dtype)
    image.flags.writeable = False
    original_hash = _array_hash(image, "|u1" if image.dtype.itemsize == 1 else "<u2")

    def coarse_labels(shape):
        labels = np.zeros(shape, dtype=np.float32)
        labels[10:40, 20:35] = 7
        labels[10:40, 35:48] = 19
        labels[20:25, 25:30] = 0
        return labels

    calls = fake_bridge(tmp_path, monkeypatch, output=coarse_labels)
    params = NuclearDetectorSpec(probability=.67, nms=.22, percentile_low=2, percentile_high=98)
    actual, info = engine.detect_nuclei(image, params, tmp_path / "out", "fixed", detection_max_side=maximum)
    request, transported, _ = calls[0]
    side = 1643 if maximum is None else maximum
    assert transported.shape == (side, side) and transported.dtype == dtype
    assert request["detector"] == params.model_dump(mode="json")  # No threshold substitution.
    assert actual.shape == image.shape and set(np.unique(actual)) == {0, 7, 19}
    np.testing.assert_array_equal(actual, engine._nuclear_labels_to_original(coarse_labels((side, side)), image.shape))
    np.testing.assert_array_equal(tifffile.imread(tmp_path / "out/nuclei.tif"), actual)
    assert info["nuclear_detector_protocol_version"] == ("1.1.0" if maximum is None else "1.2.0")
    if maximum is not None:
        assert info["requested_detection_max_side_px"] == maximum
        assert info["detection_resize_policy"] == "explicit-max-side-with-capacity-bound"
        assert info["detection_resize_applied"] is True
    else:
        assert "requested_detection_max_side_px" not in info
    assert info["coordinate_transform"]["original_shape_yx"] == [2221, 2221]
    assert info["coordinate_transform"]["detection_shape_yx"] == [side, side]
    assert info["coordinate_transform"]["scale_x"] == info["coordinate_transform"]["scale_y"] == side / 2221
    assert info["coordinate_transform"]["mapping"] == "pixel-center"
    assert info["coordinate_transform"]["canonical_coordinates"] == "original-image"
    assert info["input_sha256"] == original_hash == _array_hash(image, "|u1" if image.dtype.itemsize == 1 else "<u2")
    assert info["canonical_labels_sha256"] == _array_hash(actual, "<u4")
    assert info["detection_input_sha256"] == _array_hash(transported, "|u1" if image.dtype.itemsize == 1 else "<u2")
    background = np.zeros(image.shape, dtype=bool)
    background[0, :10] = True
    specification = RegionMeasurementSpec(
        field_id="f", analysis_revision_id="a", region_set=RegionSetSpec(
            region_set_id="nuclei", label="Nuclei", mask_revision_id="m", source="stardist_nuclear",
            defining_channel_id="dna"),
        channels=(ChannelSpec(channel_id="dna", label="DNA", identity_confirmed=True),),
        backgrounds=(BackgroundSpec(channel_id="dna", roi_revision_id="b", confirmed=True),),
    )
    table = measure_regions({"dna": image}, actual, {"dna": background}, specification)
    for row in table.rows:
        pixels = image[actual == row.region_id]
        assert row.area_px == pixels.size
        assert row.integrated == float(np.sum(pixels, dtype=np.float64))
        assert row.mean == float(np.mean(pixels, dtype=np.float64))
        assert row.integrated_corrected == row.integrated - 4.5 * row.area_px


@pytest.mark.fiji
def test_real_public_explicit_scale_keeps_original_pixels_and_coordinates(tmp_path):
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Actual Fiji not configured; explicit detection scale has NOT passed")
    root = Path(__file__).resolve().parents[1]
    image = tifffile.imread(root / "fixtures/public/bbbc013/A01-dapi.tif")
    original = image.copy()
    parameters = NuclearDetectorSpec()
    labels, info = engine.detect_nuclei(image, parameters, tmp_path / "explicit", executable,
                                       scratch_root=tmp_path, detection_max_side=320)
    coarse = tifffile.imread(tmp_path / "explicit/nuclei-detection.tif")
    assert max(coarse.shape) == 320 and labels.max() > 0
    np.testing.assert_array_equal(labels, engine._nuclear_labels_to_original(coarse, image.shape))
    np.testing.assert_array_equal(tifffile.imread(tmp_path / "explicit/nuclei.tif"), labels)
    np.testing.assert_array_equal(image, original)
    assert info["nuclear_detector_protocol_version"] == "1.2.0"
    assert info["requested_detection_max_side_px"] == 320
    assert info["parameters"] == parameters.model_dump(mode="json")
    assert info["coordinate_transform"]["original_shape_yx"] == list(image.shape)
    assert info["canonical_labels_sha256"] == _array_hash(labels, "<u4")


@pytest.mark.fiji
def test_real_bounded_public_nuclear_plane_restores_original_coordinates(tmp_path):
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Actual Fiji not configured; bounded nuclear inference has NOT passed")
    root = Path(__file__).resolve().parents[1]
    source = tifffile.imread(root / "fixtures/public/bbbc013/A01-dapi.tif")
    # A repeated public plane exercises capacity/coordinates, not biological F1.
    image = np.tile(source, (4, 4))[:2221, :2221]
    original = image.copy()
    labels, info = engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / "engine",
                                       executable, scratch_root=tmp_path)
    assert labels.shape == image.shape and labels.dtype == np.uint32 and labels.max() > 0
    assert info["nuclear_detector_protocol_version"] == "1.1.0"
    assert info["coordinate_transform"]["detection_shape_yx"] == [1643, 1643]
    np.testing.assert_array_equal(tifffile.imread(tmp_path / "engine/nuclei.tif"), labels)
    np.testing.assert_array_equal(image, original)
    assert info["canonical_labels_sha256"] == _array_hash(labels, "<u4")


@pytest.mark.parametrize("image,error", [
    (np.empty((0, 3), dtype=np.uint8), "fiji_input_dimensions"),
    (np.zeros((2, 3, 3), dtype=np.uint8), "fiji_input_dimensions"),
    (np.zeros((2, 3), dtype=np.float32), "fiji_input_format"),
    (np.zeros((2, 3), dtype=bool), "fiji_input_format"),
])
def test_unsupported_input_never_reinterpreted(tmp_path, image, error):
    with pytest.raises(ValueError, match=error):
        engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / "out", "unused")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("value", [-1, 0.5, np.nan, np.inf, 2**24])
def test_invalid_output_labels_fail_closed(tmp_path, monkeypatch, value):
    fake_bridge(tmp_path, monkeypatch, output=np.full((3, 4), value, dtype=np.float32))
    with pytest.raises(engine.EngineUnavailable, match="fiji_invalid_output_labels"):
        engine.detect_nuclei(np.zeros((3, 4), dtype=np.uint8), NuclearDetectorSpec(), tmp_path / "out", "fixed")


def test_output_shape_and_provenance_must_match_request(tmp_path, monkeypatch):
    fake_bridge(tmp_path, monkeypatch, output=np.zeros((4, 3), dtype=np.float32))
    with pytest.raises(engine.EngineUnavailable, match="fiji_invalid_output_labels"):
        engine.detect_nuclei(np.zeros((3, 4), dtype=np.uint8), NuclearDetectorSpec(), tmp_path / "out", "fixed")


def test_foreign_output_provenance_rejected(tmp_path, monkeypatch):
    fake_bridge(tmp_path, monkeypatch, info_change={"parameters": {}})
    with pytest.raises(engine.EngineUnavailable, match="fiji_invalid_output_provenance"):
        engine.detect_nuclei(np.zeros((3, 4), dtype=np.uint8), NuclearDetectorSpec(), tmp_path / "out", "fixed")


def test_unconfigured_nuclear_engine_never_substitutes_detector(tmp_path):
    with pytest.raises(engine.EngineUnavailable, match="fiji_not_configured"):
        engine.detect_nuclei(np.zeros((3, 4), dtype=np.uint8), NuclearDetectorSpec(), tmp_path / "out", "")
    assert not (tmp_path / "out").exists()


@pytest.mark.fiji
@pytest.mark.parametrize("parameters", [NuclearDetectorSpec(), NuclearDetectorSpec(
    probability=0.63, nms=0.25, percentile_low=2, percentile_high=98,
)])
def test_real_public_hoechst_exactly_matches_old_nuclear_command(tmp_path, parameters):
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Actual Fiji not configured; nuclear-only inference has NOT passed")
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "fixtures/public/bbbc039/manifest.json").read_text())
    image = tifffile.imread(root / "fixtures/public/bbbc039" / manifest["images"][0]["image"]["path"])
    original = image.copy()
    values = parameters.model_dump(exclude={"engine", "model"})
    old, _, _ = engine.detect({"dapi": image}, Recipe(id="gfp-nuclear-2d", **values),
                              tmp_path / "old", executable, scratch_root=tmp_path)
    actual, info = engine.detect_nuclei(image, parameters, tmp_path / "new", executable, scratch_root=tmp_path)
    np.testing.assert_array_equal(actual, old)
    np.testing.assert_array_equal(image, original)
    assert info["parameters"] == parameters.model_dump(mode="json")
    assert info["operation"] == "nuclear-only" and info["headless"] is True
    assert info["model_sha256"] == "b0eb820e455db0ec8326d3b6f456a1b2d4aff8d7dd818a71481f8041958309e3"
    assert not (tmp_path / "new" / "nucleoli.tif").exists()


FAKE_BRIDGE = """
import json, os, pathlib, sys
assert sys.argv[-1] == "--session"
for line in sys.stdin:
    request = pathlib.Path(line.strip())
    body = json.loads(request.read_text())
    if body.get("fail"):
        print("error", flush=True)
        break
    (request.parent / "answered").write_text(str(os.getpid()))
    print("ok", flush=True)
"""


def fake_session(tmp_path, monkeypatch, **options):
    script = tmp_path / "fake_bridge.py"
    script.write_text(FAKE_BRIDGE)
    monkeypatch.setattr(engine, "_java_command", lambda *args: [sys.executable, str(script)])
    return engine.BridgeSession(tmp_path / "runs", **options)


def request(tmp_path, name, **body):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "request.json").write_text(json.dumps(body))
    return folder / "request.json"


LAUNCH = (Path("runtime"), Path("java"), Path("classes"), {}, [])


def test_bridge_session_answers_successive_requests_in_one_jvm(tmp_path, monkeypatch):
    session = fake_session(tmp_path, monkeypatch)
    try:
        for name in ("a", "b", "c"):
            session.run(request(tmp_path, name), LAUNCH, 30)
        pids = {(tmp_path / name / "answered").read_text() for name in ("a", "b", "c")}
        assert len(pids) == 1 and session.running
    finally:
        session.close()
    assert not session.running


def test_bridge_session_failure_ends_the_jvm_and_the_next_request_starts_a_new_one(tmp_path, monkeypatch):
    session = fake_session(tmp_path, monkeypatch)
    try:
        session.run(request(tmp_path, "a"), LAUNCH, 30)
        with pytest.raises(engine.EngineUnavailable, match="fiji_execution_failed"):
            session.run(request(tmp_path, "b", fail=True), LAUNCH, 30)
        assert not session.running
        session.run(request(tmp_path, "c"), LAUNCH, 30)
        assert (tmp_path / "a" / "answered").read_text() != (tmp_path / "c" / "answered").read_text()
    finally:
        session.close()


def test_bridge_session_timeout_and_limits_restart_the_jvm(tmp_path, monkeypatch):
    script = tmp_path / "slow.py"
    script.write_text("import sys, time\nsys.stdin.readline()\ntime.sleep(30)\n")
    monkeypatch.setattr(engine, "_java_command", lambda *args: [sys.executable, str(script)])
    slow = engine.BridgeSession(tmp_path / "runs")
    with pytest.raises(engine.EngineUnavailable, match="fiji_timeout"):
        slow.run(request(tmp_path, "slow"), LAUNCH, 0.5)
    assert not slow.running
    session = fake_session(tmp_path, monkeypatch, max_requests=2, idle_seconds=0)
    try:
        for name in ("a", "b", "c"):
            session.run(request(tmp_path, name), LAUNCH, 30)
        assert (tmp_path / "b" / "answered").read_text() != (tmp_path / "c" / "answered").read_text()
        session.close_if_idle()
        assert not session.running
    finally:
        session.close()


def test_bridge_is_compiled_once_per_version_into_the_cache(tmp_path, monkeypatch):
    compiled = []

    def compile_bridge(runtime, java, assets, target, env):
        target.mkdir()  # as compile_fiji_bridge: the parent must exist
        (target / "CytellectEngine.class").write_bytes(b"class")
        compiled.append(target)

    monkeypatch.setattr(engine, "compile_fiji_bridge", compile_bridge)
    engine.configure_bridge_cache(tmp_path / "cache")
    try:
        first = engine._compiled_bridge(Path("runtime"), Path("java"), engine._assets(), tmp_path / "out1", {})
        second = engine._compiled_bridge(Path("runtime"), Path("java"), engine._assets(), tmp_path / "out2", {})
        assert first == second and len(compiled) == 1 and (first / "CytellectEngine.class").is_file()
        assert first.parent == tmp_path / "cache" and not list((tmp_path / "cache").glob(".compile-*"))
        other = engine._compiled_bridge(Path("runtime"), Path("other-java"), engine._assets(), tmp_path / "out3", {})
        assert other != first and len(compiled) == 2
    finally:
        engine.configure_bridge_cache(None)
    (tmp_path / "out4").mkdir()  # detect_nuclei creates its output before the bridge runs
    assert engine._compiled_bridge(Path("runtime"), Path("java"), engine._assets(), tmp_path / "out4", {}) == \
        tmp_path / "out4" / "classes"


@pytest.mark.fiji
def test_real_bridge_session_matches_one_shot_runs_on_public_images(tmp_path):
    """A session's labels equal a fresh JVM's for different public images in a row (#317 A1, SP-02)."""
    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Actual Fiji not configured; the bridge session has NOT passed")
    root = Path(__file__).resolve().parents[1]
    images = [tifffile.imread(root / f"fixtures/public/bbbc013/{name}-dapi.tif") for name in ("A01", "A06", "A12")]
    images.append(np.ascontiguousarray(images[0][100:420, 60:380]))
    expected = []
    for index, image in enumerate(images):
        labels, _ = engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / f"one-shot-{index}", executable,
                                         scratch_root=tmp_path)
        expected.append(labels)
    session = engine.enable_bridge_session(tmp_path / "runs")
    try:
        for index, image in enumerate(images):
            labels, info = engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / f"session-{index}",
                                                executable, scratch_root=tmp_path)
            np.testing.assert_array_equal(labels, expected[index])
            assert labels.max() > 0 and info["model"] == NuclearDetectorSpec().model
        assert session.running
    finally:
        engine.close_bridge_session()
    assert not session.running


WARM_BRIDGE = """
import json, os, pathlib, sys
import numpy as np, tifffile
assert sys.argv[-1] == "--session"
for line in sys.stdin:
    request = pathlib.Path(line.strip())
    body = json.loads(request.read_text())
    folder = request.parent
    image = tifffile.imread(folder / "nuclear.tif")
    tifffile.imwrite(folder / "nuclei.tif", np.zeros(image.shape, dtype=np.float32), photometric="minisblack")
    (folder / "engine-result.json").write_text(json.dumps({
        "operation": "nuclear-only", "model": body["detector"]["model"], "parameters": body["detector"]}))
    (pathlib.Path(os.environ["WARM_LOG"])).open("a").write(f"{os.getpid()} {image.shape}\\n")
    print("ok", flush=True)
"""


def test_warm_up_starts_the_session_jvm_as_a_real_request_would(tmp_path, monkeypatch):
    """#317 SP-10: the warm-up runs one public-image detection through runtime_info, _bridge_launch and the bridge
    session, so the JVM counts as running, keyed and freshly used, and the next request is not restarted."""
    import time

    runtime = tmp_path / "runtime"
    runtime.mkdir()
    java = runtime / "java"
    java.write_bytes(b"fixed test executable")
    script = tmp_path / "warm_bridge.py"
    script.write_text(WARM_BRIDGE)
    log = tmp_path / "warm.log"
    calls = []

    def info(executable):
        calls.append(("runtime_info", executable))
        return runtime, java, {"model": {"sha256": "a" * 64}, "plugins": []}

    monkeypatch.setattr(engine, "runtime_info", info)
    environment = {**os.environ, "WARM_LOG": str(log)}

    def launch(actual_runtime, actual_java, output):
        calls.append(("launch", actual_runtime))
        return engine._assets(), tmp_path / "classes", environment, []

    monkeypatch.setattr(engine, "_bridge_launch", launch)
    monkeypatch.setattr(engine, "_java_command", lambda *args: [sys.executable, str(script)])
    runs = tmp_path / "runs"
    runs.mkdir()
    assert not engine.warm_up("fiji", runs)  # without a bridge session a JVM would end at once: nothing runs
    assert calls == [] and not log.exists()
    session = engine.enable_bridge_session(runs)
    try:
        assert engine.warm_up("fiji", runs)
        assert calls == [("runtime_info", "fiji"), ("launch", runtime)]
        assert session.running and session._key == (str(runtime), str(java), str(tmp_path / "classes"), ())
        assert time.monotonic() - session._last < 30 and session._requests == 1
        session.close_if_idle()
        assert session.running
        # The bundled public install-check image, or its corner, nothing else; its output is discarded.
        shape = "(320, 320)" if fast("engine-start") else "(640, 640)"
        assert log.read_text().split("\n")[0].endswith(shape)
        assert not list(runs.glob("warm-*"))
        engine.detect_nuclei(np.zeros((16, 16), dtype=np.uint16), NuclearDetectorSpec(), tmp_path / "next", "fiji")
        pids = {line.split()[0] for line in log.read_text().splitlines()}
        assert len(pids) == 1 and session._requests == 2
    finally:
        engine.close_bridge_session()


def test_warm_up_returns_quietly_without_fiji(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    engine.enable_bridge_session(runs)
    try:
        assert not engine.warm_up("", runs)
        assert not engine.warm_up(str(tmp_path / "missing-fiji"), runs)
        assert not list(runs.glob("warm-*"))
    finally:
        engine.close_bridge_session()


@pytest.mark.fiji
def test_real_warm_up_keeps_the_jvm_for_the_next_detection(tmp_path):
    """#317 SP-10: after the warm-up, a real detection on a public image runs in the same JVM."""
    import time

    executable = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not executable:
        pytest.skip("Actual Fiji not configured; the warm-up has NOT passed")
    root = Path(__file__).resolve().parents[1]
    image = tifffile.imread(root / "fixtures/public/bbbc013/A06-dapi.tif")
    runs = tmp_path / "runs"
    runs.mkdir()
    engine.configure_bridge_cache(tmp_path / "cache")
    session = engine.enable_bridge_session(runs)
    try:
        started = time.monotonic()
        assert engine.warm_up(executable, runs)
        warmed = time.monotonic() - started
        process = session._process
        assert session.running and process is not None
        started = time.monotonic()
        labels, info = engine.detect_nuclei(image, NuclearDetectorSpec(), tmp_path / "after", executable,
                                            scratch_root=tmp_path)
        detected = time.monotonic() - started
        assert session._process is process and session.running and labels.max() > 0
        print(f"warm-up {warmed:.1f} s, next detection {detected:.1f} s")
    finally:
        engine.close_bridge_session()
        engine.configure_bridge_cache(None)
