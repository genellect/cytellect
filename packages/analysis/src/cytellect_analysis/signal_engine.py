"""Fixed ImageJ threshold / MorphoLibJ candidate regions on original pixels."""
from __future__ import annotations

import json
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import tifffile
from pydantic import Field, FiniteFloat, model_validator

from .field_bands import band_rows, let_go
from .pixel_values import Brightness
from .regions import RegionModel, _array_hash

ONE_RUN_SIDE = 4096  # of an image that ImageJ is given as a whole
# Larger ones in tiles. The margin is wider than what the blur reads, and than an object that is to be separated.
CORE_PX, MARGIN_PX = 3072, 256


class SignalDetectorSpec(RegionModel):
    engine: Literal["fiji-positive-regions"] = "fiji-positive-regions"
    protocol_version: Literal["1.0.0"] = "1.0.0"
    threshold_method: Literal["otsu", "manual"]
    threshold: Annotated[FiniteFloat | None, Brightness.LEVEL] = None
    smoothing_sigma_px: Annotated[FiniteFloat, Field(ge=0, le=10)] = 0.0
    minimum_area_px: Annotated[int, Field(ge=1, le=100000)] = 1
    split_touching: bool = False

    @model_validator(mode="after")
    def explicit_threshold_rule(self):
        if (self.threshold_method == "manual") != (self.threshold is not None):
            raise ValueError("signal_threshold_rule_invalid")
        return self


def detect_positive_regions(
    image: np.ndarray, parameters: SignalDetectorSpec, output_dir: Path,
    executable: str, scratch_root: Path | None = None,
) -> tuple[np.ndarray, dict]:
    """Return threshold candidates, never inferred whole cells or GFP biology.

    Native/display-RGB identity belongs to the calling versioned channel contract.
    Otsu is a per-field exploratory rule. Neither mode uses a nuclear mask, and
    measurements must always use the unchanged source plane, not detection blur.
    """
    parameters = SignalDetectorSpec.model_validate(parameters)
    if (not isinstance(image, np.ndarray) or image.ndim != 2 or min(image.shape) < 1
            or image.dtype not in (np.uint8, np.uint16)):
        raise ValueError("fiji_input_format")
    if max(image.shape) > ONE_RUN_SIDE:
        return _detect_in_tiles(image, parameters, output_dir.resolve(), executable, scratch_root)
    return _detect_once(image, parameters, output_dir, executable, scratch_root)


def _detect_once(image: np.ndarray, parameters: SignalDetectorSpec, output_dir: Path, executable: str,
                 scratch_root: Path | None) -> tuple[np.ndarray, dict]:
    from . import engine

    runtime, java, lock = engine.runtime_info(executable)
    output = output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    tifffile.imwrite(output / "signal.tif", image, photometric="minisblack")
    request = {"directory": str(output), "mode": "signal-only",
               "detector": parameters.model_dump(mode="json")}
    (output / "request.json").write_text(json.dumps(request), encoding="utf-8")
    assets = engine._execute_bridge(output, runtime, java, scratch_root)
    array = tifffile.imread(output / "regions.tif")
    if (array.shape != image.shape or not np.isfinite(array).all() or np.any(array < 0)
            or np.any(array != np.floor(array)) or np.any(array >= 2**24)):
        raise engine.EngineUnavailable("fiji_invalid_output_labels")
    labels = array.astype(np.uint32)
    info = json.loads((output / "engine-result.json").read_text(encoding="utf-8"))
    if (info.get("operation") != "signal-only"
            or info.get("parameters") != parameters.model_dump(mode="json")
            or info.get("status") not in {"candidate", "no_candidate", "indeterminate"}
            or (info.get("status") == "candidate") != bool(labels.any())
            or info.get("biological_positivity_established") is not False):
        raise engine.EngineUnavailable("fiji_invalid_output_provenance")
    identity = engine._engine_identity(assets, java, lock, automatic=False)
    # This operation never loads StarDist. Do not imply its model made these masks.
    identity.pop("model_sha256")
    info.update(identity)
    info.update({"signal_detector_protocol_version": "1.0.0", "input_shape_yx": list(image.shape),
                 "input_dtype": image.dtype.name, "exploratory_threshold": True,
                 "input_sha256": _array_hash(image, "|u1" if image.dtype.itemsize == 1 else "<u2"),
                 "canonical_labels_sha256": _array_hash(labels, "<u4")})
    (output / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return labels, info


def imagej_otsu(counts: np.ndarray) -> int:
    """The bin that ImageJ's AutoThresholder returns for Otsu's method on a histogram of 256 bins."""
    counts = np.asarray(counts, np.float64)
    bins = np.arange(256.0)
    below, inside = np.cumsum(counts), np.cumsum(bins * counts)
    total, everything = below[-1], inside[-1]
    denominator = below * (total - below)
    with np.errstate(divide="ignore", invalid="ignore"):
        variance = np.where(denominator != 0, (below / total * everything - inside) ** 2 / denominator, 0.0)
    best = variance[1:255]
    return 1 + int(np.flatnonzero(best == best.max())[-1])  # the last of equal ones, as it goes on for >=


def _blurred(image: np.ndarray, sigma: float) -> Iterator[np.ndarray]:
    """The image as the threshold sees it, band by band."""
    from scipy import ndimage as ndi

    reach = int(4 * sigma + 0.5)
    for rows in band_rows(image.shape):
        around = slice(max(0, rows.start - reach), min(image.shape[0], rows.stop + reach))
        band = image[around].astype(np.float32)
        if sigma:
            band = ndi.gaussian_filter(band, sigma, mode="nearest")
        yield band[rows.start - around.start:][:rows.stop - rows.start]
        let_go(image)


def _field_threshold(image: np.ndarray, sigma: float) -> dict[str, Any]:
    """Otsu's threshold of a whole field, as a value: pixels above it are those that ImageJ would select."""
    ends = [(float(band.min()), float(band.max())) for band in _blurred(image, sigma)]
    low, high = np.float32(min(end[0] for end in ends)), np.float32(max(end[1] for end in ends))
    record: dict[str, Any] = {"detection_minimum": float(low), "detection_maximum": float(high)}
    if low == high:
        return record

    def bins(values: np.ndarray) -> np.ndarray:
        return np.minimum(255, ((values - low) * np.float32(256) / (high - low)).astype(np.int64))

    counts = np.zeros(256, np.int64)
    for band in _blurred(image, sigma):
        counts += np.bincount(bins(band).ravel(), minlength=256)
    record["otsu_bin"] = imagej_otsu(counts)
    # The largest number that still falls into that bin.
    value = np.array([low + (record["otsu_bin"] + 1) * (high - low) / np.float32(256)], np.float32)
    while bins(value)[0] > record["otsu_bin"]:
        value = np.nextafter(value, np.float32(-np.inf))
    return {**record, "threshold": float(value[0])}


def _detect_in_tiles(image: np.ndarray, parameters: SignalDetectorSpec, output: Path, executable: str,
                     scratch_root: Path | None) -> tuple[np.ndarray, dict]:
    """One threshold for the whole field; ImageJ applies it tile by tile. What touches across a border is one region."""
    from . import engine
    from .field_tiles import JoinedNuclei, tiles

    output.mkdir(parents=True, exist_ok=True)
    found = ({"threshold": parameters.threshold} if parameters.threshold_method == "manual"
             else _field_threshold(image, parameters.smoothing_sigma_px))
    path = output / engine.LARGE_LABELS
    labels = np.lib.format.open_memmap(path, mode="w+", dtype=np.uint32, shape=image.shape)
    info: dict[str, Any] = {}
    parts = tiles(image.shape, core=CORE_PX, margin=MARGIN_PX)
    if "threshold" in found:
        given = parameters.model_copy(update={"threshold_method": "manual", "threshold": found["threshold"], "minimum_area_px": 1})
        joined = JoinedNuclei(labels, 0.3) if parameters.split_touching else None
        last, touching = 0, []
        with engine._running_engine(scratch_root if scratch_root is not None else output.parent):
            for part in parts:
                seen, info = _detect_once(np.array(image[part.window]), given, output, executable, scratch_root)
                if joined is not None:
                    joined.add(part, seen)
                    continue
                core = seen[tuple(slice(inner.start - outer.start, inner.stop - outer.start)
                                  for inner, outer in zip(part.core, part.window, strict=True))]
                labels[part.core] = np.where(core > 0, core + np.uint32(last), 0)
                last += int(seen.max())
                touching += _pairs_at_the_border(labels, part.core)
                let_go(image, labels)
        if joined is not None:
            joined.finish()
            last = joined.last
        _numbered(labels, last, touching, parameters.minimum_area_px)
        for name in ("signal.tif", "regions.tif"):
            (output / name).unlink(missing_ok=True)
    else:
        info = {"operation": "signal-only", "engine": "Fiji / ImageJ / MorphoLibJ"}
    del labels
    result: np.ndarray = np.load(path, mmap_mode="r", allow_pickle=False)
    regions = max((int(result[rows].max()) for rows in band_rows(result.shape)), default=0)
    info.update({
        "parameters": parameters.model_dump(mode="json"), "connectivity": 8, "biological_positivity_established": False,
        "status": "indeterminate" if "threshold" not in found else "candidate" if regions else "no_candidate",
        "threshold_method": parameters.threshold_method, "histogram_bins": 256, **found,
        "selection_rule": "signal > threshold",
        "detection_tiles": {"count": len(parts), "core_px": CORE_PX, "margin_px": MARGIN_PX},
        "signal_detector_protocol_version": "1.0.0", "input_shape_yx": list(image.shape),
        "input_dtype": image.dtype.name, "exploratory_threshold": True,
        "input_sha256": _array_hash(image, "|u1" if image.dtype.itemsize == 1 else "<u2"),
        "canonical_labels_sha256": _array_hash(result, "<u4")})
    if parameters.threshold_method == "otsu":
        info["threshold_scope"] = "one Otsu threshold of the whole field"
    (output / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return result, info


def _pairs_at_the_border(labels: np.ndarray, core: tuple[slice, slice]) -> list[np.ndarray]:
    """Labels that touch, also at a corner, across the upper and the left border of a tile's core."""
    rows, columns = core
    pairs = []
    if rows.start:
        inner = labels[rows.start, columns]
        for shift in (-1, 0, 1):
            start, stop = columns.start + shift, columns.stop + shift
            cut = slice(max(0, -start), inner.size - max(0, stop - labels.shape[1]))
            pairs.append(np.stack([inner[cut], labels[rows.start - 1, start + cut.start:start + cut.stop]]))
    if columns.start:
        inner = labels[rows, columns.start]
        for shift in (-1, 0, 1):
            start, stop = rows.start + shift, rows.stop + shift
            cut = slice(max(0, -start), inner.size - max(0, stop - labels.shape[0]))
            pairs.append(np.stack([inner[cut], labels[start + cut.start:start + cut.stop, columns.start - 1]]))
    return [np.unique(pair[:, (pair > 0).all(axis=0)], axis=1) for pair in pairs]


def _numbered(labels: np.ndarray, last: int, touching: list[np.ndarray], least: int) -> None:
    """Give the regions their numbers: 1, 2, 3 ... in the order of their first pixels. Those that touch are one; one with
    fewer than ``least`` pixels is none."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    pairs = np.concatenate(touching, axis=1) if touching else np.zeros((2, 0), np.int64)
    count, region = connected_components(coo_matrix((np.ones(pairs.shape[1], bool), pairs), shape=(last + 1, last + 1)), directed=False)
    areas, first = np.zeros(count, np.int64), np.full(count, math.prod(labels.shape), np.int64)
    for rows in band_rows(labels.shape):
        present, places, pixels = np.unique(labels[rows], return_index=True, return_counts=True)
        np.add.at(areas, region[present], np.where(present > 0, pixels, 0))
        np.minimum.at(first, region[present], places + rows.start * labels.shape[1])
        let_go(labels)
    kept = np.flatnonzero(areas >= least)
    numbers = np.zeros(count, np.uint32)
    numbers[kept[np.argsort(first[kept], kind="stable")]] = np.arange(1, len(kept) + 1)
    numbers = numbers[region]
    numbers[0] = 0
    for rows in band_rows(labels.shape):
        labels[rows] = numbers[labels[rows]]
        let_go(labels)
