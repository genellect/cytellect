"""Real Fiji tests are opt-in and never replaced by given outlines.

The nuclei are those of registered public images. No registered image that may be kept here has the NCL stain: where the
second channel is needed, it is 合成の数値 (`squares`), bright squares at equal distances. What is found in it is counted
from the numbers, and says nothing about nucleoli.
"""
import os
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.contracts import Recipe
from cytellect_analysis.engine import EngineUnavailable, detect
from cytellect_analysis.masks import validate_labels

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"


def dna_image(name):
    """A registered DNA image, as "bbbc013/A06" or the well of one of BBBC039."""
    path, = PUBLIC.glob(f"{name}-dapi.tif" if "/" in name else f"bbbc039/image/IXMtest_{name}_*.tif")
    return tifffile.imread(path)


def recorded_nuclei(name):
    """The outlines that Fiji drew on it."""
    with np.load(PUBLIC / "baseline/outlines.npz") as saved:
        key, = (key for key in saved.files if name in key)
        return saved[key]


def squares(shape):
    rows, columns = np.indices(shape)
    return np.where((rows % 12 < 4) & (columns % 12 < 4), 900, 100).astype(np.uint16)


def otsu_lowest(values):
    """The lowest value above Otsu's threshold, from its definition: of all splits, the one with the most variance between."""
    levels = np.unique(values)
    parts = [(values < level, level) for level in levels[1:]]
    return max(parts, key=lambda part: part[0].mean() * (1 - part[0].mean())
               * (values[part[0]].mean() - values[~part[0]].mean()) ** 2)[1]


def count(labels):
    return len(np.unique(labels[labels > 0]))


@pytest.mark.parametrize("shape,automatic", [
    ((1536, 1739), True),  # The published NCL field used in resource profiling.
    ((2048, 1318), True),  # Just below the pixel ceiling and at the edge ceiling.
    ((1800, 1500), True),  # Exactly 2,700,000 pixels.
    ((2049, 1), False), ((1, 2049), False), ((2048, 1319), False), ((4096, 4096), False),
])
@pytest.mark.parametrize("recipe_id", ["ncl-native-2d", "gfp-nuclear-2d"])
def test_what_one_run_cannot_hold_is_detected_in_two_steps(tmp_path, monkeypatch, recipe_id, shape, automatic):
    """Beyond the capacity of one run the nuclei are detected first, in tiles, and given back for the nucleoli."""
    from cytellect_analysis import engine

    runs = []

    def once(channels, recipe, output, executable, nuclei, scratch):
        runs.append(nuclei is None)
        return nuclei, np.zeros(shape, np.uint32), {"nucleolar_states": {}, "nuclei_reused": nuclei is not None}

    def nuclei_first(image, detector, output, executable, scratch=None, *, in_tiles=False):
        assert in_tiles and detector.probability == 0.4 and output == tmp_path.resolve() / "nuclei-first"
        return np.zeros(shape, np.uint32), {"operation": "nuclear-only"}

    monkeypatch.setattr(engine, "_detect_once", once)
    monkeypatch.setattr(engine, "detect_nuclei", nuclei_first)
    # Broadcast views exercise admission without allocating full image buffers.
    pixels = np.broadcast_to(np.zeros((1, 1), dtype=np.uint16), shape)
    _, _, info = detect({"dapi": pixels, "ncl": pixels, "gfp": pixels}, Recipe(id=recipe_id, probability=0.4), tmp_path, "unused")
    assert runs == [automatic] and info["nuclei_reused"] is False
    assert info.get("nuclear_detection") == (None if automatic else {"operation": "nuclear-only"})


def test_unconfigured_engine_fails_closed(tmp_path):
    channels = {"dapi": dna_image("A09"), "ncl": squares((520, 696))}
    with pytest.raises(EngineUnavailable, match="fiji_not_configured"):
        detect(channels, Recipe(), tmp_path, "")


def test_java_scratch_cleanup_preserves_owning_attempt(tmp_path):
    from cytellect_analysis.engine import _private_java_scratch

    preserved = tmp_path / "preserved.txt"
    preserved.write_text("keep")
    with pytest.raises(RuntimeError, match="simulated_failure"):
        with _private_java_scratch(tmp_path / "output", tmp_path) as scratch:
            (scratch / "generated-model.bin").write_bytes(b"fixed model")
            raise RuntimeError("simulated_failure")
    assert list(tmp_path.iterdir()) == [preserved]


@pytest.mark.skipif(os.name != "nt", reason="Legacy TensorFlow Windows path limit")
def test_overlong_java_scratch_root_fails_before_creation(tmp_path):
    from cytellect_analysis.engine import _private_java_scratch

    root = tmp_path / ("long" * 35)
    with pytest.raises(EngineUnavailable, match="fiji_temporary_path_too_long"):
        with _private_java_scratch(tmp_path / "output", root):
            pytest.fail("An overlong root cannot create a Java scratch directory")
    assert not root.exists()


@pytest.fixture
def fiji():
    path = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not path:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    return path


@pytest.mark.fiji
def test_real_cpu_stardist_and_nucleoli(tmp_path, fiji):
    image = dna_image("A22")
    # Stripes of eight values, 2 px each: where the threshold lies between them shows in what is taken.
    stripes = np.broadcast_to(100 + 100 * (np.arange(image.shape[1]) // 2 % 8), image.shape).astype(np.uint16)
    channels = {"dapi": image, "ncl": stripes}
    original = {key: value.copy() for key, value in channels.items()}
    nuclei, nucleoli, provenance = detect(channels, Recipe(), tmp_path, fiji)
    assert nuclei.shape == image.shape
    assert count(nuclei) == count(recorded_nuclei("A22")) == 93
    validate_labels(nuclei, nucleoli)
    for label in range(1, 94):
        inside = nuclei == label
        np.testing.assert_array_equal(nucleoli[inside] > 0, stripes[inside] >= otsu_lowest(stripes[inside]), str(label))
    assert set(provenance["nucleolar_states"].values()) == {"candidate"}
    assert provenance["headless"] is True
    assert provenance["automatic_detection_admission"] == {
        "profile": "standard-2g", "applied": True, "max_side_px": 2048, "max_pixels": 2_700_000,
    }
    assert provenance["model_sha256"] == "b0eb820e455db0ec8326d3b6f456a1b2d4aff8d7dd818a71481f8041958309e3"
    assert all(np.array_equal(channels[key], original[key]) for key in channels)
    assert (tmp_path / "engine-result.json").is_file()


@pytest.mark.fiji
def test_public_gfp_in_long_attempt_path_uses_short_private_model_scratch(tmp_path, fiji):
    channels = {role: tifffile.imread(PUBLIC / "bbbc013" / f"A01-{role}.tif")
                for role in ("dapi", "gfp")}
    attempt = tmp_path.parent / "long-path-attempt"
    output = attempt / ("a" * 36) / "output" / ("b" * 36) / "engine"
    nuclei, nucleoli, info = detect(channels, Recipe(id="gfp-nuclear-2d"), output, fiji, scratch_root=attempt)
    assert len(np.unique(nuclei)) - 1 == 350
    assert not nucleoli.any()
    assert info["automatic_detection_admission"]["applied"] is True
    assert not list(attempt.glob("j-*"))
    assert (output / "engine-result.json").is_file()


@pytest.mark.fiji
def test_edited_nuclei_preserved_and_uniform_signal_not_substituted(tmp_path, fiji):
    image, nuclei = dna_image("B02"), recorded_nuclei("B02")
    nuclei[nuclei == 1] = 0  # as a researcher deletes one that Fiji would find again
    channels = {"dapi": image, "ncl": np.full_like(image, 500)}
    detected, nucleoli, info = detect(channels, Recipe(), tmp_path, fiji, nuclei=nuclei)
    np.testing.assert_array_equal(detected, nuclei)
    assert np.count_nonzero(nucleoli) == 0
    assert set(info["nucleolar_status"].values()) == {"indeterminate"}
    assert info["automatic_detection_admission"]["applied"] is False


@pytest.mark.fiji
def test_explicit_auxiliary_and_size_filters(tmp_path, fiji):
    image, nuclei = dna_image("A16"), recorded_nuclei("A16")
    channels = {"dapi": image, "ncl": squares(image.shape)}
    _, nucleoli, info = detect(channels, Recipe(minimum_area_px=100000, nucleolar_method="dapi-low",
                                               smoothing_sigma_px=1, split_touching=True),
                               tmp_path, fiji, nuclei=nuclei)
    assert not np.any(nucleoli)
    assert set(info["nucleolar_status"].values()) <= {"no_candidate", "indeterminate"}


@pytest.mark.fiji
def test_actual_imagej_roi_decoder_preserves_holes_labels_and_edges(tmp_path, fiji):
    import json

    from cytellect_analysis.engine import _assets, _classpath, _run, runtime_info
    from cytellect_analysis.roi import export_roi_zip
    labels = np.zeros((21, 25), dtype=np.uint32)
    labels[0:15, 0:17] = 7
    labels[3:9, 4:10] = 0
    labels[18:21, 20:25] = 3000000000
    archive = export_roi_zip(labels, tmp_path / "roi.zip")
    raw = tmp_path / "pixels.u32"
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"roi_zip": str(archive), "roi_output": str(raw)}))
    runtime, java, _ = runtime_info(fiji)
    command = [str(java), "--add-opens=java.base/java.lang=ALL-UNNAMED", "-Djava.awt.headless=true",
               "-cp", _classpath(runtime, tmp_path), str(_assets() / "CytellectEngine.java"), str(request)]
    _run(command, tmp_path, 120, os.environ.copy())
    actual = np.fromfile(raw, dtype="<u4").reshape(labels.shape)
    np.testing.assert_array_equal(actual, labels)


@pytest.mark.fiji
def test_legacy_actual_stardist_restores_original_coordinates(tmp_path, fiji):
    image = dna_image("bbbc013/A06")
    channels = {"dapi": image, "ncl": squares(image.shape)}
    nuclei, nucleoli, info = detect(channels, Recipe(id="ncl-legacy-rgb"), tmp_path, fiji)
    assert nuclei.shape == image.shape
    assert count(nuclei) == 225  # At its fixed 320 px. At the size of the image, the other recipes find 242.
    validate_labels(nuclei, nucleoli)
    assert info["coordinate_transform"]["measurement_shape"] == [320,320]
    assert info["coordinate_transform"]["scale_x"] == 0.5
    assert info["recipe"] == "ncl-legacy-rgb"


@pytest.mark.fiji
def test_a_prepared_engine_gives_the_same_labels_and_records(tmp_path, fiji, monkeypatch):
    """Nuclei, positive regions, the former NCL procedure and the legacy one, on public images, one JVM for each way to start
    it. Only whether the numbers are the same counts: the last two are given the GFP stain as mere pixels of a second channel."""
    from cytellect_analysis import engine
    from cytellect_analysis.region_contracts import NuclearDetectorSpec
    from cytellect_analysis.signal_engine import SignalDetectorSpec, detect_positive_regions

    public = PUBLIC
    dense, gfp = (tifffile.imread(public / f"bbbc013/{name}.tif") for name in ("A12-dapi", "A01-gfp"))
    fine = tifffile.imread(public / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif")
    pixels = {"dapi": tifffile.imread(public / "bbbc013/A01-dapi.tif"), "ncl": gfp}
    nuclei = np.load(public / "baseline/outlines.npz")["bbbc013/A01/nuclei"]
    signal = SignalDetectorSpec(threshold_method="otsu", smoothing_sigma_px=1, split_touching=True, minimum_area_px=5)
    kinds = {
        "nuclei": lambda output: engine.detect_nuclei(dense, NuclearDetectorSpec(), output, fiji),
        "scaled": lambda output: engine.detect_nuclei(fine, NuclearDetectorSpec(), output, fiji, detection_max_side=256),
        "signal": lambda output: detect_positive_regions(gfp, signal, output, fiji),
        "ncl": lambda output: detect(pixels, Recipe(smoothing_sigma_px=1, split_touching=True), output, fiji, nuclei=nuclei),
        "legacy": lambda output: detect(pixels, Recipe(id="ncl-legacy-rgb"), output, fiji),
    }
    runs, found = tmp_path / "runs", {}
    engine.configure_bridge_cache(tmp_path / "cache")
    try:
        for way, paths, short in (("earlier", ",", False), ("prepared", "engine-start", False),
                                  ("short", "engine-start", True), ("not prepared", "engine-start", False)):
            monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
            if way == "not prepared":  # as when the cache cannot be written
                monkeypatch.setattr(engine, "_prepared_engine", lambda *arguments: False)
            session = engine.enable_bridge_session(runs, short=short)
            assert engine.warm_up(fiji, runs)
            process = session._process
            for kind, run in kinds.items():
                *labels, info = run(tmp_path / way / kind)
                found[way, kind] = labels, info, (tmp_path / way / kind / "engine-result.json").read_bytes()
            assert session._process is process
            # The earlier way unpacks TensorFlow's library into the JVM's scratch.
            assert bool(list(runs.rglob("*tensorflow_jni*"))) == (way in ("earlier", "not prepared"))
            engine.close_bridge_session()
    finally:
        engine.close_bridge_session()
        engine.configure_bridge_cache(None)
    for way, kind in found:
        for actual, expected in zip(found[way, kind][0], found["earlier", kind][0], strict=True):
            np.testing.assert_array_equal(actual, expected)
        assert found["earlier", kind][0][0].any()
        if way == "not prepared":  # its bridge was compiled into the output of the warm-up, which is gone
            assert found[way, kind][1] == {
                **found["earlier", kind][1], "class_path": "whole-distribution", "prepared_engine": "not-used"}
        else:
            assert found[way, kind][1:] == found["earlier", kind][1:]


@pytest.mark.fiji
@pytest.mark.parametrize("fatal", [False, True])
def test_candidate_failure_retains_nuclei_but_fatal_errors_stop_field(tmp_path, fiji, monkeypatch, fatal):
    """合成の数値: three squares as nuclei, each with two squares inside. The first one's second channel fails."""
    from cytellect_analysis import engine
    from cytellect_analysis.measurement import measure

    monkeypatch.setenv("CYTELLECT_FAST_PATHS", ",")  # compiles the helper with the bridge; a prepared one is compiled
    # The fixed package-private function boundary is injectable only by this
    # compiled test helper; no API parameter, user code or source rewriting.
    exception = "OutOfMemoryError" if fatal else "IllegalStateException"
    helper = tmp_path / "CytellectFailureProbe.java"
    helper.write_text('''import java.nio.file.Path;
public class CytellectFailureProbe {
  public static void main(String[] args) {
    final int[] calls={0};
    try {
      CytellectEngine.execute(Path.of(args[0]), binary -> {
        if(++calls[0]==1) throw new ''' + exception + '''("synthetic-controlled-failure");
        return inra.ijpb.binary.BinaryImages.componentsLabeling(binary,8,32);
      });
      System.exit(0);
    } catch(Throwable failure) { System.exit(2); }
  }
}''', encoding="utf-8")
    original_run = engine._run
    def test_run(command, directory, timeout, env):
        command = list(command)
        if Path(command[0]).stem == "javac":
            command.append(str(helper))
        else:
            command[command.index("CytellectEngine")] = "CytellectFailureProbe"
        return original_run(command, directory, timeout, env)
    monkeypatch.setattr(engine, "_run", test_run)
    nuclei, inside = np.zeros((2, 48, 144), np.uint32)
    for index in range(3):
        nuclei[8:40, 48 * index + 8:48 * index + 40] = index + 1
        inside[14:20, 48 * index + 14:48 * index + 20] = inside[28:34, 48 * index + 28:48 * index + 34] = 1
    channels = {"dapi": 100 + 900 * (nuclei > 0), "ncl": 100 + 200 * (nuclei > 0) + 700 * inside, "gfp": 50 + 100 * nuclei}
    channels = {role: plane.astype(np.uint16) for role, plane in channels.items()}
    output = tmp_path / "run"
    if fatal:
        with pytest.raises(EngineUnavailable, match="fiji_execution_failed"):
            detect(channels, Recipe(), output, fiji, nuclei=nuclei)
        assert not (output / "engine-result.json").exists()
        return
    actual, nucleoli, info = detect(channels, Recipe(), output, fiji, nuclei=nuclei)
    np.testing.assert_array_equal(actual, nuclei)
    assert info["nucleolar_states"][1] == "processing_failed"
    assert set(info["nucleolar_states"].values()) == {"processing_failed", "candidate"}
    assert not nucleoli[nuclei == 1].any()
    assert np.array_equal(nucleoli > 0, (inside > 0) & (nuclei > 1)) and count(nucleoli) == 4
    assert info["nucleolar_status_protocol_version"] == "1.1.0"
    background = np.zeros_like(nuclei, dtype=bool)
    background[:4, :4] = True
    rows, _, _ = measure(channels, actual, nucleoli, background, Recipe(), {}, "f",
                         nucleolar_states=info["nucleolar_states"])
    first = next(row for row in rows if row["nucleus_id"] == 1)
    assert first["ncl_nucleus_mean"] == float(channels["ncl"][nuclei == 1].mean())
    assert first["gfp_mean"] == float(channels["gfp"][nuclei == 1].mean())
    assert first["ncl_nucleoplasm_mean"] is first["ncl_nucleoli_integrated"] is None
    assert first["nucleoplasm_area_px"] is first["nucleolar_count"] is None
    assert first["ratio_missing_reason"] == "nucleolar_processing_failed"
    assert not first["excluded"]
