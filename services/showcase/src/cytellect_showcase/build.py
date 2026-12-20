"""Build the public showcase with the real API, worker and detectors (CPython).

Stages (each writes only outside the checkout until ``publish``):

1. ``prepare``  download sources with SHA-256 verification into a cache, apply the
   dataset manifest's pre-registered plane/crop rule and write 2D TIFFs.
2. ``scenario`` run the real API (``create_app``) and the worker's job handlers
   in this process with the detection recorder installed, driving the HTTP
   endpoints with the same requests the workspace UI sends.
3. ``grid``     on a copy of the seeded data directory, run preview runs for a
   small grid of detector settings the UI exposes, recording each detection.
4. ``publish``  export ``seed.zip`` (deterministic), recompute its saved statistics and
   figures inside the in-browser runtime (``rederive.py``) and export it again, ``recorded-options.json``,
   proposals and the manifest into ``apps/web/public/showcase``.
5. ``snapshot`` serve the seeded copy with uvicorn and record every GET response
   the real web UI makes (``snapshot.mjs``, Playwright/Chromium).
6. ``journal``  build the public site, serve ``/demo`` with the published seed and record the guided
   operations through the in-browser API (``journal.mjs``) for devices that cannot
   run it.

Measurements, statistics and figures come only from the shared API/worker
implementation. No value is computed or edited here.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import io
import itertools
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .journal_files import part_names, read_journal, write_journal

REPO = Path(__file__).resolve().parents[4]
PUBLIC = REPO / "apps" / "web" / "public" / "showcase"
HEADERS = {"x-cytellect-request": "1"}
RETENTION_SECONDS = 10 * 365 * 86400
NAMESPACE = uuid.UUID("6f1c2b8e-8d0e-4f43-9a55-0d6c5f6a2f11")
ZIP_DATE = (1980, 1, 1, 0, 0, 0)


def log(*values: object) -> None:
    print(time.strftime("%H:%M:%S"), *values, flush=True)


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def outside_checkout(path: Path) -> Path:
    resolved = path.resolve()
    if resolved == REPO or REPO in resolved.parents:
        raise SystemExit(f"{path} must be outside the checkout")
    return resolved


def stable_uuid(*parts: str) -> str:
    return str(uuid.uuid5(NAMESPACE, "/".join(parts)))


# ---------------------------------------------------------------------------
# 1. Dataset preparation
# ---------------------------------------------------------------------------

def _md5_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "md5").hexdigest()


def download(source: dict, cache: Path) -> Path:
    """Fetch a pinned public file once; every use re-verifies size and digests.

    A source pinned only by the publisher's MD5 (e.g. a Zenodo record) is
    verified against it and gains a SHA-256 in ``source`` for the manifest.
    """
    cache.mkdir(parents=True, exist_ok=True)
    name = ("md5-" + source["md5"]) if source.get("md5") else source["sha256"]
    target = cache / name

    def intact(path: Path) -> bool:
        return not (("bytes" in source and path.stat().st_size != source["bytes"])
                    or ("md5" in source and _md5_file(path) != source["md5"])
                    or ("sha256" in source and sha256_file(path) != source["sha256"]))

    if not target.exists():
        partial = cache / (name + ".partial")
        # A response cut short by the network ends without an error; the digest check retries it.
        for attempt in range(4):
            try:
                log("download", source["url"])
                request = urllib.request.Request(source["url"], headers={"User-Agent": "cytellect-showcase-build"})
                with urllib.request.urlopen(request, timeout=300) as response, partial.open("wb") as stream:
                    shutil.copyfileobj(response, stream, 1024 * 1024)
                if intact(partial):
                    break
                log("download incomplete, retrying", source["url"])
            except OSError:
                if attempt == 3:
                    raise
            if attempt == 3:
                partial.unlink(missing_ok=True)
                raise SystemExit(f"source integrity mismatch: {source['url']}")
            time.sleep(10 * (attempt + 1))
        os.replace(partial, target)
    if not intact(target):
        target.unlink()
        raise SystemExit(f"source integrity mismatch: {source['url']}")
    source.setdefault("sha256", sha256_file(target))
    source.setdefault("bytes", target.stat().st_size)
    return target


def read_source(path: Path, source: dict):
    """Return (array, axes) for a TIFF, a TIFF/PNG member of a ZIP, or a PNG."""
    import numpy as np
    import tifffile

    data: bytes | None = None
    if source.get("member"):
        with zipfile.ZipFile(path) as archive:
            data = archive.read(source["member"])
            digest = source.get("member_sha256")
            if digest and hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"member integrity mismatch: {source['member']}")
    name = source.get("member") or source.get("filename") or source["url"]
    if name.lower().endswith((".tif", ".tiff")):
        with tifffile.TiffFile(io.BytesIO(data) if data is not None else path) as tif:
            series = tif.series[int(source.get("series", 0))]
            return series.asarray(), series.axes
    from PIL import Image

    with Image.open(io.BytesIO(data) if data is not None else path) as image:
        array = np.asarray(image)
    if array.ndim != 2:
        raise SystemExit(f"unsupported non-grayscale source: {name}")
    return array, "YX"


def select_plane(array, axes: str, selector: dict):
    """Apply a recorded plane rule: {axis: index} or {axis: "max"} per non-YX axis."""
    import numpy as np

    current, names = array, list(axes)
    for axis in [name for name in names if name not in "YX"]:
        rule = selector.get(axis, 0 if current.shape[names.index(axis)] == 1 else None)
        position = names.index(axis)
        if rule is None:
            raise SystemExit(f"plane rule missing axis {axis}")
        current = (current.max(axis=position) if rule == "max" else np.take(current, int(rule), axis=position))
        names.pop(position)
    if names == ["X", "Y"]:
        current = current.T
    if current.ndim != 2 or current.dtype not in (np.uint8, np.uint16):
        raise SystemExit("prepared plane must be 2D uint8/uint16")
    return np.ascontiguousarray(current)


def tile_fields(manifest: dict) -> list[dict]:
    """Expand a pre-registered grid rule into explicit fields (row-major)."""
    fields = list(manifest.get("fields", []))
    for rule in manifest.get("tiles", []):
        height, width = rule["shape"]
        rows, cols = rule["rows"], rule["cols"]
        tile_h, tile_w = height // rows, width // cols
        for row, col in itertools.product(range(rows), range(cols)):
            index = row * cols + col
            metadata = {key: value.format(row=row + 1, col=col + 1, index=index + 1) if isinstance(value, str) else value
                        for key, value in rule.get("metadata", {}).items()}
            for override in rule.get("metadata_by_index", []):
                if index in override["indices"]:
                    metadata.update(override["metadata"])
            fields.append({"id": rule["id"].format(row=row + 1, col=col + 1, index=index + 1),
                           "planes": rule["planes"], "crop": [row * tile_h, col * tile_w, tile_h, tile_w],
                           "metadata": metadata})
    return fields


def centre_crop(shape: tuple[int, int], size: list[int]) -> list[int]:
    height, width = size
    if height > shape[0] or width > shape[1]:
        raise SystemExit("crop larger than source")
    return [(shape[0] - height) // 2, (shape[1] - width) // 2, height, width]


def count_whole_nuclei(image, fiji: str, scratch: Path) -> dict:
    """Nuclear recipe 1.7.0 with nuclear-size/1.0.0 (the registered selection rules counted with it) and StarDist
    defaults on one plane; nuclei touching the image border are not counted."""
    import numpy as np
    from cytellect_analysis.engine import detect_nuclei
    from cytellect_analysis.nuclear_scale import automatic_detection_max_side, estimate_nuclear_diameter
    from cytellect_analysis.region_contracts import NuclearDetectorSpec

    detector = NuclearDetectorSpec.model_validate({"engine": "fiji-stardist-2d", "model": "Versatile (fluorescent nuclei)",
                                                   "percentile_low": 1, "percentile_high": 99.8,
                                                   "probability": 0.5, "nms": 0.3})
    scale = estimate_nuclear_diameter(image, "nuclear-size/1.0.0")
    side = automatic_detection_max_side(image.shape, scale["diameter_px"])
    if scratch.exists():
        shutil.rmtree(scratch)
    labels, _ = detect_nuclei(image, detector, scratch / "engine", fiji, scratch_root=scratch, detection_max_side=side)
    border = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0}
    ids = set(np.unique(labels)) - {0}
    return {"whole_nuclei": len(ids - border), "border_nuclei": len(ids & border), "detection_max_side_px": side,
            "estimated_diameter_px": scale.get("diameter_px")}


def select_fields(manifest: dict, cache: Path, work: Path, fiji: str) -> dict:
    """Apply the manifest's pre-registered field rule; only the counting channel is read."""
    import numpy as np

    rule = manifest["selection"]
    counting = next(channel for channel in manifest["channels"] if channel["channel_id"] == rule["count_channel"])
    results, fields, sources = [], [], {}
    for cell in rule["cells"]:
        kept = []
        for name in cell["candidates"]:
            source = {"url": rule["url_pattern"].format(name=name), "filename": name, **rule["checksums"][name]}
            path = download(source, cache)
            array, axes = read_source(path, source)
            plane = select_plane(array, axes, counting["select"])
            crop = centre_crop(plane.shape, rule["crop_size"])
            y, x, h, w = crop
            image = np.ascontiguousarray(plane[y:y + h, x:x + w])
            counted = count_whole_nuclei(image, fiji, work / "selection-scratch")
            maximum = int(np.iinfo(image.dtype).max)
            record = {"file": name, **counted, "saturated_pixels": int((image == maximum).sum()),
                      "qualifies": rule["minimum"] <= counted["whole_nuclei"] <= rule["maximum"]}
            results.append({**cell["metadata"], **record})
            log("select", name, record)
            if record["qualifies"]:
                key = Path(name).stem
                sources[key] = source
                kept.append(name)
                fields.append({"id": key, "crop": crop, "metadata": cell["metadata"],
                               "planes": {channel["channel_id"]: {"source": key, "select": channel["select"]}
                                          for channel in manifest["channels"]}})
            if len(kept) == rule["per_cell"]:
                break
        if len(kept) < rule["per_cell"]:
            log("selection shortfall", cell["metadata"], len(kept))
    return {**manifest, "sources": sources, "fields": fields, "selection": {**rule, "results": results}}


def nuclear_window(image, size: list[int], step: int) -> list[int]:
    """The crop window holding the most nuclear stain (pixels above the plane's Otsu threshold).

    Uses only the nuclear channel, never a measured one, so the crop cannot follow the outcome.
    Windows are on a ``step`` grid; ties go to the window nearest the image centre.
    """
    import numpy as np
    from skimage.filters import threshold_otsu

    h, w = size
    if h > image.shape[0] or w > image.shape[1]:
        raise SystemExit("crop larger than source")
    mask = (image > threshold_otsu(image)).astype(np.int64)
    integral = np.pad(mask.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    best: tuple[int, float, int, int] | None = None
    centre = ((image.shape[0] - h) / 2, (image.shape[1] - w) / 2)
    for y in range(0, image.shape[0] - h + 1, step):
        for x in range(0, image.shape[1] - w + 1, step):
            area = int(integral[y + h, x + w] - integral[y, x + w] - integral[y + h, x] + integral[y, x])
            key = (area, -float(np.hypot(y - centre[0], x - centre[1])), y, x)
            if best is None or key[:2] > best[:2]:
                best = key
    assert best is not None
    return [best[2], best[3], h, w]


def prepare(manifest: dict, cache: Path, destination: Path) -> list[dict]:
    import numpy as np
    import tifffile

    destination.mkdir(parents=True, exist_ok=True)
    loaded: dict[str, Any] = {}
    prepared = []
    crop_rule = manifest.get("crop_rule")
    for item in tile_fields(manifest):
        files, derivation = {}, {}

        def plane_of(channel_id: str):
            plane = item["planes"][channel_id]
            source = manifest["sources"][plane["source"]]
            if plane["source"] not in loaded:
                loaded[plane["source"]] = read_source(download(source, cache), source)
            array, axes = loaded[plane["source"]]
            return select_plane(array, axes, plane.get("select", {}))

        window = None
        if crop_rule:
            if crop_rule["kind"] != "nuclear-window":
                raise SystemExit(f"unknown crop rule {crop_rule['kind']}")
            nuclear = next(channel["channel_id"] for channel in manifest["channels"] if channel["role"] == "nuclear")
            window = nuclear_window(plane_of(nuclear), crop_rule["size"], crop_rule["step"])
        for channel in manifest["channels"]:
            plane = item["planes"][channel["channel_id"]]
            source_id = plane["source"]
            source = manifest["sources"][source_id]
            image = plane_of(channel["channel_id"])
            y, x, h, w = window or item.get("crop") or [0, 0, image.shape[0], image.shape[1]]
            if y < 0 or x < 0 or y + h > image.shape[0] or x + w > image.shape[1]:
                raise SystemExit(f"crop outside source for {item['id']}")
            crop = np.ascontiguousarray(image[y:y + h, x:x + w])
            path = destination / f"{item['id']}-{channel['channel_id']}.tif"
            tifffile.imwrite(path, crop, photometric="minisblack")
            files[channel["channel_id"]] = path
            derivation[channel["channel_id"]] = {
                "source": source_id, "source_sha256": source["sha256"], "member": source.get("member"),
                "select": plane.get("select", {}), "crop_yxhw": [y, x, h, w], "dtype": crop.dtype.name,
                "shape": list(crop.shape), "tiff_sha256": sha256_file(path),
                "pixel_sha256": hashlib.sha256(crop.tobytes()).hexdigest(),
            }
        prepared.append({"id": item["id"], "files": files, "metadata": item.get("metadata", {}),
                         "derivation": derivation})
    return prepared


# ---------------------------------------------------------------------------
# 2. Real API + in-process worker
# ---------------------------------------------------------------------------

class ApiError(RuntimeError):
    pass


@dataclass
class Api:
    client: Any
    app: Any
    settings: Any
    origin: str

    def _check(self, response, expected=(200, 201, 202)):
        if response.status_code not in expected:
            raise ApiError(f"{response.request.method} {response.request.url.path}: {response.status_code} {response.text[:400]}")
        return response.json()

    def get(self, path: str):
        return self._check(self.client.get(path))

    def post(self, path: str, body: Any = None, **kwargs):
        headers = {**HEADERS, "origin": self.origin}
        if body is None and not kwargs:
            return self._check(self.client.post(path, headers=headers))
        if kwargs:
            return self._check(self.client.post(path, headers=headers, **kwargs))
        return self._check(self.client.post(path, headers=headers, json=body))

    def put(self, path: str, body: Any):
        return self._check(self.client.put(path, headers={**HEADERS, "origin": self.origin}, json=body))


def open_api(data_dir: Path, origin: str, fiji: str, owner: str | None = None) -> Api:
    from cytellect_api.app import create_app
    from cytellect_api.config import Settings
    from fastapi.testclient import TestClient

    settings = Settings(data_dir, app_origin=origin, secure_cookies=False, fiji_executable=fiji,
                        retention_seconds=RETENTION_SECONDS, job_timeout_seconds=7200, worker_memory_mb=12288)
    app = create_app(settings)
    client = TestClient(app, base_url="http://127.0.0.1")
    api = Api(client, app, settings, origin)
    if owner is None:
        token = app.state.store.invite()
        api.post("/v1/invitations/redeem", {"token": token})
    else:
        # Continue as the owner of an existing workspace (a fresh build-time session).
        import secrets

        from cytellect_api.db import digest, sessions

        token = secrets.token_urlsafe(32)
        with app.state.store.transaction() as conn:
            conn.execute(sessions.insert().values(digest=digest(token), owner=owner, expires=time.time() + 86400,
                                                  revoked=False))
        client.cookies.set(settings.cookie_name, token)
    return api


def execute_job(store, settings, job) -> None:
    """The child's handlers, in this process, with the supervisor's lease fencing."""
    from cytellect_api.db import attempts, jobs
    from cytellect_worker.child import ERROR_CODES
    from cytellect_worker.errors import SAFE_ERRORS
    from cytellect_worker.figure_render import run_figure_render, run_publication_package
    from cytellect_worker.main import run_analysis, run_export, run_statistics, run_table_statistics
    from sqlalchemy import update

    attempt = store.safe_path("runs", job["lease"])
    with store.transaction() as conn:
        conn.execute(attempts.insert().values(id=job["lease"], workspace_id=job["workspace_id"],
                                              job_id=job["id"], created=time.time()))
    attempt.mkdir(parents=True, exist_ok=False)
    output = attempt / "output"
    handlers = {
        "figure-render": lambda: run_figure_render(store, job, output),
        "publication-package": lambda: run_publication_package(store, job, output),
        "analysis": lambda: run_analysis(store, settings, job, output),
        "statistics": lambda: run_statistics(store, job, output),
        "export": lambda: run_export(store, job, output),
        "table-statistics": lambda: run_table_statistics(store, job, output),
    }
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(5):
            store.heartbeat(job)

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()
    error = None
    try:
        if job["kind"] not in handlers:
            raise ValueError("job_kind_not_allowlisted")
        handlers[job["kind"]]()
    except Exception as exc:  # noqa: BLE001 - mirror the child's allowlisted status
        message = str(exc)
        error = message if message in ERROR_CODES | SAFE_ERRORS else "analysis_failed"
        log("job failed", job["kind"], error, type(exc).__name__, message[:200])
    finally:
        stop.set()
        beat.join()
    store.heartbeat(job)
    relative = store.relative_path(output) if error is None and output.is_dir() else None
    if error is None and relative is None:
        error = "worker_process_failed"
    if not store.finish(job, relative, error):
        raise RuntimeError("job publication refused")
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == job["id"], jobs.c.lease == job["lease"]).values(lease_until=0))


def drain_store(store, settings) -> int:
    """Advance workspace runs and execute queued jobs in this process until idle."""
    from cytellect_api.workspace_runs import advance_workspace_runs

    count = 0
    while True:
        progressed = advance_workspace_runs(store, settings)
        job = store.claim()
        if job is None:
            if not progressed:
                return count
            continue
        started = time.perf_counter()
        execute_job(store, settings, job)
        count += 1
        log(f"job {job['kind']} {time.perf_counter() - started:.1f}s")


def drain(api: Api) -> int:
    return drain_store(api.app.state.store, api.settings)


def wait_job(api: Api, wid: str, job_id: str) -> dict:
    drain(api)
    job = next(item for item in api.get(f"/v1/workspaces/{wid}/jobs") if item["id"] == job_id)
    if job["state"] != "succeeded":
        raise ApiError(f"job {job['kind']} {job['state']} {job.get('error')}")
    return job


# ---------------------------------------------------------------------------
# UI request mirrors (apps/web/src/lib/workspace/*.ts, ConnectedResults.tsx)
# ---------------------------------------------------------------------------

RAW = {"version": "1.1.0", "mode": "raw_intensity"}
AUTOMATIC = {"version": "1.2.0", "mode": "automatic_background"}


def default_settings() -> dict:
    """defaultRuntimeSettings() in use-workspace-runtime.ts."""
    return {"nuclearMaxSide": None, "nuclearProbability": 0.5, "nuclearNms": 0.3,
            "nucleolarDefinition": {"source": "dapi_poor", "marker": "", "pixelUm": None, "relative": 0.7,
                                    "algorithm": None},
            "cellDefinition": {"source": "manual", "channel": ""}, "nucleolarSigma": None,
            "nucleolarRim": None, "nucleolarMinimumArea": None, "nucleolarMaximumArea": None,
            "background": "raw"}


def cellpose_detector() -> dict:
    return {"engine": "cellpose-sam", "protocol_version": "4.0.0", "model": "cpsam_v2",
            "model_sha256": "0f1cc3f7ecdd8a037a57c6c48d9d8921391be4cbce3fa9f13c3e3a2e1253c667",
            "diameter_px": None, "normalization_percentile_low": 1, "normalization_percentile_high": 99,
            "flow_threshold": 0.4, "cellprob_threshold": 0, "minimum_area_px": 15, "maximum_size_fraction": 1,
            "iterations": None, "batch_size": 1, "compute_device": "cpu"}


def ncl_cellpose_detector() -> dict:
    return {**cellpose_detector(), "engine": "cellpose-sam-ncl-parent", "protocol_version": "4.3.0",
            "smoothing_sigma_px": 0.9, "parent_background_percentile": 75, "nuclear_diameter_fraction": 0.25,
            "crop_padding_px": 32, "minimum_contrast_snr": 5, "local_background_radius_px": 8,
            "maximum_nuclear_coverage": 0.5}


def legacy_ncl_detector() -> dict:
    return {"engine": "fiji-nucleolar-compartments", "protocol_version": "1.1.0", "threshold_method": "otsu",
            "threshold": None, "smoothing_sigma_px": 0, "minimum_area_px": 1, "maximum_area_px": None,
            "split_touching": False}


def empty_processing() -> dict:
    return {"version": "1.0.0", "nuclei": None, "nucleoli": None, "signal": None}


def plot(operation: str, kind: str = "distribution") -> dict:
    """plot() in ConnectedResults with the default editor state."""
    return {"width_inches": 183 / 25.4, "height_inches": 100 / 25.4, "font_size": 7, "x_label": "", "y_label": "",
            "group_order": [], "kind": kind, "preset": "custom", "language": "en",
            "axes": {"version": "1.0.0", "x_scale": "linear", "y_scale": "linear", "x_min": None, "x_max": None,
                     "x_tick_step": None},
            "y_tick_step": None, "point_size": 18,
            "style": {"version": "1.0.0", "series_colors": {}, "show_legend": True}}


COMPARTMENT_METRICS = ("log2_nucleoplasm_over_nucleolus", "nucleolar_area_fraction", "nucleolar_count",
                       "nucleolar_area_px", "nucleolar_area_um2", "nucleolar_eccentricity", "largest_nucleolus_fraction")
# Nucleolar total area and shape need compartment-summary selection 1.1.0 (comparison-adapter.ts NUCLEOLAR_V11).
NUCLEOLAR_V11 = ("nucleolar_area_px", "nucleolar_area_um2", "nucleolar_eccentricity", "largest_nucleolus_fraction")
# Nuclear shape (nuclear-features/1.0.0) reads no stain (metric-catalog.ts).
NUCLEAR_SHAPE = ("solidity", "axis_ratio", "eccentricity")
FIELD_SUMMARY_METRICS = ("nucleus_count", "nucleus_density_per_mm2")


def channel_neutral(metric: str) -> bool:
    """metricUsesChannel() negated (metric-catalog.ts)."""
    return metric.startswith("area_") or metric in ("nucleolar_count", "nucleolar_area_fraction", *NUCLEOLAR_V11, *NUCLEAR_SHAPE,
                                                    *FIELD_SUMMARY_METRICS)


def selection_for(region_set: str, metric: str, channel: str | None) -> dict:
    """resultSelection/comparisonSelection without a GFP decision."""
    if metric in FIELD_SUMMARY_METRICS:
        return {"source": "field-summary", "version": "1.0.0", "region_set_id": region_set, "metric": metric}
    if metric in COMPARTMENT_METRICS:
        return {"source": "compartment-summary", "version": "1.1.0" if metric in NUCLEOLAR_V11 else "1.0.0",
                "region_set_id": region_set, "metric": metric,
                "channel_id": channel if metric == "log2_nucleoplasm_over_nucleolus" else None}
    neutral = metric.startswith("area_") or metric in ("nucleolar_count", "nucleolar_area_fraction", *NUCLEAR_SHAPE)
    return {"source": "region", "region_set_id": region_set, "metric": metric, "channel_id": None if neutral else channel}


@dataclass
class Workspace:
    api: Api
    wid: str
    fields: list[dict] = field(default_factory=list)  # [{"id", "key", "metadata"}]
    spec: dict = field(default_factory=lambda: {"version": 0, "spec": None})
    assignments_version: int = 0
    processing: dict | None = None
    settings: dict = field(default_factory=default_settings)
    experiment: dict | None = None

    # -- analysis specification -------------------------------------------------
    def current_spec(self, target: str) -> dict:
        processing = ({**self.processing, "cells": self.processing.get("cells")} if self.processing else None)
        measurement = None if self.settings["background"] == "confirmed_roi" else (
            AUTOMATIC if self.settings["background"] == "automatic" else RAW)
        return {**(self.spec["spec"] or {}), **({"experiment": self.experiment} if self.experiment else {}),
                "channel_assignment_version": self.assignments_version,
                "target": target, "settings": copy.deepcopy(self.settings),
                "processing": copy.deepcopy(processing), "measurement": measurement}

    def persist(self, target: str, extra: dict | None = None) -> None:
        spec = {**self.current_spec(target), **(extra or {})}
        if self.spec["spec"] is not None and json.dumps(self.spec["spec"], sort_keys=True) == json.dumps(spec, sort_keys=True):
            return
        self.spec = self.api.put(f"/v1/workspaces/{self.wid}/analysis-spec",
                                 {"version": self.spec["version"], "spec": spec})

    # -- runs -------------------------------------------------------------------
    def run(self, target: str, field_ids: list[str] | None = None, purpose: str = "measurement") -> dict:
        self.persist(target)
        ids = field_ids or [item["id"] for item in self.fields]
        body = {"request_id": str(uuid.uuid4()), "spec_version": self.spec["version"], "target": target,
                "field_ids": ids, "purpose": purpose}
        created = self.api.post(f"/v1/workspaces/{self.wid}/runs", body)
        drain(self.api)
        run = self.api.get(f"/v1/workspaces/{self.wid}/runs/{created['id']}")
        if run["state"] != "succeeded":
            errors = sorted({str(step.get("error")) for step in run["steps"] if step.get("error")})
            raise ApiError(f"run {target} {run['state']}: {errors}")
        if purpose == "measurement":
            self.api.post(f"/v1/workspaces/{self.wid}/runs/{created['id']}/accept", {})
        return run

    def selection(self) -> dict:
        return self.api.get(f"/v1/workspaces/{self.wid}/selection")

    def adopted(self, target: str) -> dict[str, Any]:
        entries = self.selection()["entries"]
        return {entry["field_id"]: (entry.get("target_revisions") or {}).get(target)
                for entry in entries if entry.get("field_id") and not entry.get("exclusion_reason")
                and (entry.get("target_revisions") or {}).get(target)}

    # -- statistics and figures (ConnectedResults.calculate/render) -------------
    def metadata(self) -> dict[str, dict]:
        empty = {"condition": None, "sample": None, "experimental_unit": None, "pair": None,
                 "acquisition_date": None, "repeat_length": None}
        if self.experiment:
            # The declared design decides the metadata (fieldMetadata() in experiment-design.ts).
            from cytellect_analysis.experiment_design import ExperimentDesign, field_metadata

            derived = field_metadata(ExperimentDesign.model_validate(self.experiment))
            return {item["id"]: {**empty, **derived[item["id"]].model_dump(mode="json")} for item in self.fields}
        return {item["id"]: {**empty, **{key: item["metadata"].get(key) for key in empty}} for item in self.fields}

    def calculate(self, operation: str, target: str, metric: str, channel: str | None, unit: str,
                  x_metric: str = "area_px", x_channel: str | None = None, paired: bool = False,
                  pairing: str = "") -> dict:
        api, wid = self.api, self.wid
        adopted = self.adopted(target)
        sources = [(item["id"], adopted[item["id"]]) for item in self.fields if item["id"] in adopted]
        if len(sources) != len(self.fields):
            raise ApiError(f"{target}: {len(self.fields) - len(sources)} fields without adopted result")
        fields = {fid: self.metadata()[fid] for fid, _ in sources}
        conditions = list(dict.fromkeys(value["condition"].strip() for value in fields.values() if value["condition"]))
        contrasts = [[a, b] for index, a in enumerate(conditions) for b in conditions[index + 1:]]
        experiment = self.experiment
        declared = bool(experiment and experiment.get("layout") == "pair")
        if experiment and declared and operation == "comparison":
            # comparisonDefaults(): one contrast [treatment, control], reported as treatment − control.
            labels = {group["id"]: group["label"] for group in experiment["groups"]}
            control = experiment["control_group_id"]
            contrasts = [[next(label for gid, label in labels.items() if gid != control), labels[control]]]
        region_set = target
        channel = None if channel_neutral(metric) else channel
        x_channel = x_channel if x_channel is not None else channel
        display = plot(operation)
        # comparisonKind(): a declared two-group experiment is first drawn by run.
        kind = ("scatter" if operation == "association" else "superplot" if declared and operation == "comparison"
                else "distribution")
        canonical = "ncl_log2_nucleoplasm_over_nucleoli" if metric == "log2_nucleoplasm_over_nucleolus" else metric
        region = "nucleus" if region_set == "nuclei" else "supplied" if region_set == "cell" else region_set
        method = {"kind": "descriptive" if operation == "distribution" else operation,
                  "test": ("paired-t" if paired else "welch-t") if operation == "comparison" else None,
                  "omnibus": "welch-anova" if operation == "comparison" and not paired and len(conditions) >= 3 else None,
                  "association": "pearson" if operation == "association" else None,
                  "x": {"metric": x_metric, "channel": x_channel, "region": region} if operation == "association" else None,
                  "y": {"metric": canonical, "channel": channel, "region": region} if operation == "association" else None}
        draft = {"statistics": {"method": method, "metric": canonical, "channel_id": channel,
                                "design": "paired" if paired else "independent",
                                "unit_definition": unit, "pairing_basis": pairing if paired else "", "conditions": conditions,
                                "comparisons": contrasts, "field_metadata": fields, "x_metric": x_metric,
                                "x_channel_id": x_channel},
                 "figure": {"metric": canonical, "channel_id": channel, "plot": {**display, "kind": kind}}}
        self.persist(self.spec["spec"]["target"] if self.spec["spec"] else target, draft)
        selection = selection_for(region_set, metric, channel)
        request: dict[str, Any]
        if operation == "distribution":
            request = {"mode": "descriptive", "selection": selection, "group_by": "field",
                       "figure_policy": {"version": "2.0.0", "layout": "field-pages"},
                       "plot": {**display, "kind": "distribution"}}
        elif operation == "comparison":
            # comparisonRequest(): while the runs' independence is unconfirmed the comparison is descriptive.
            descriptive = bool(self.experiment and not self.experiment.get("independence_confirmed"))
            request = {"mode": "region-experimental-unit", "version": "2.0.0",
                       "test": "none" if descriptive else "paired-t" if paired else "welch-t",
                       "omnibus": ("welch-anova" if len(conditions) >= 3 and not paired and not descriptive else None),
                       "selection": selection,
                       "design": {"kind": "paired" if paired else "independent", "confirmed": True,
                                  "unit_definition": unit, "pairing_basis": pairing if paired else None},
                       # comparisonRequest(): a declared contrast [treatment, control] is drawn control first.
                       "conditions": ([contrasts[0][1], contrasts[0][0]] if declared and len(contrasts) == 1
                                      else list(dict.fromkeys(itertools.chain.from_iterable(contrasts)))),
                       "comparison_family": {"family_id": "workspace-planned", "kind": "planned", "control": None,
                                             "contrasts": contrasts},
                       "acquisition_review": {"confirmed": True,
                                              "basis": "calibrated-area" if metric == "area_um2" else "same-settings",
                                              "field_batches": {}, "spatial_sampling_confirmed": True},
                       "missingness_confirmed": True, "aggregation": "field-median_sample-mean_unit-mean-v1",
                       "missingness_policy": "available-observations_require-unexcluded-units-v1",
                       "plot": {"histogram_bins": 10, **display, "kind": kind},
                       **({"estimates": "comparison-estimates/1.0.0"} if declared and len(contrasts) == 1 else {})}
        else:
            request = {"mode": "region-association", "version": "1.0.0",
                       "x_selection": selection_for(region_set, x_metric, x_channel), "y_selection": selection,
                       "design": {"kind": "independent", "confirmed": True, "unit_definition": unit,
                                  "pairing_basis": None},
                       "conditions": conditions,
                       "acquisition_review": {"confirmed": True, "basis": "same-settings", "field_batches": {},
                                              "spatial_sampling_confirmed": True},
                       "missingness_confirmed": True, "method": "pearson", "scope": "per-condition",
                       "pooling_confirmed": False, "aggregation": "field-median_sample-mean_unit-mean-v1",
                       "missingness_policy": "require-matched-unexcluded-units-v1",
                       "plot": {**display, "kind": "scatter"}}
        # adapter.selectRevision for every source (adopt sets the entry's revision_id).
        current = self.selection()
        entries = [{**entry, "revision_id": dict(sources).get(entry.get("field_id"), entry.get("revision_id"))}
                   for entry in current["entries"]]
        if entries != current["entries"]:
            current = api.post(f"/v1/workspaces/{wid}/selection", {"version": current["version"], "entries": entries})
        # ConnectedResults (Q-05): nuclei whose nucleolus could not be established are listed by group,
        # run and reason; the researcher confirms the list and they stay as missing.
        from cytellect_analysis.compartment_review import MISSING_POLICY

        unresolved: dict[str, dict] = {}
        if region_set in ("nucleoli", "nucleoplasm"):
            for fid, rid in sources:
                ledger = api.get(f"/v1/revisions/{rid}/compartment-ledger?field_id={fid}")["fields"]
                unresolved.update({key: entry["missing"] for key, entry in ledger.items() if entry["missing"]})
        policy = {"compartment_missing": MISSING_POLICY} if unresolved else {}
        if len(sources) == 1:
            revision = sources[0][1]
        else:
            active = api.get(f"/v1/workspaces/{wid}")["active_revision"]
            cohort = api.post(f"/v1/workspaces/{wid}/region-cohorts", {
                "expected_active_revision_id": active, "workspace_selection": current,
                "sources": [{"field_id": fid, "revision_id": rid} for fid, rid in sources], "metadata": fields,
                **policy})
            wait_job(api, wid, cohort["job_id"])
            revision = cohort["revision_id"]
        api.post(f"/v1/revisions/{revision}/review", {"accept_invalidated_fields": [], **(
            {"compartment_missing": {"policy": MISSING_POLICY, "confirmed": unresolved}} if unresolved else {})})
        path = "descriptive" if operation == "distribution" else "common-statistics"
        accepted = api.post(f"/v1/revisions/{revision}/{path}", request)
        wait_job(api, wid, accepted["job_id"])
        result = api.get(f"/v1/jobs/{accepted['job_id']}/{'result' if operation == 'distribution' else 'common-statistics'}")
        if result["revision_id"] != revision:
            raise ApiError("result revision mismatch")
        return {"job": accepted["job_id"], "revision": revision, "operation": operation, "draft": draft,
                "plot": request["plot"], "result": result}

    def render(self, saved: dict, kind: str) -> dict:
        """ConnectedResults.render for a changed layout (persists the figure kind first)."""
        draft = copy.deepcopy(saved["draft"])
        draft["figure"]["plot"]["kind"] = kind
        self.persist(self.spec["spec"]["target"], draft)
        display = {**plot(saved["operation"]), "kind": kind}
        accepted = self.api.post(f"/v1/jobs/{saved['job']}/figure-render", {
            "request_id": str(uuid.uuid4()), "plot": {**display, "y_min": None, "y_max": None}})
        wait_job(self.api, self.wid, accepted["job_id"])
        output = self.api.get(f"/v1/jobs/{accepted['job_id']}/figure-render")
        if output["source_job_id"] != saved["job"]:
            raise ApiError("figure source mismatch")
        return {"job": accepted["job_id"], "kind": kind, "files": output["figure"].get("source_files", [])}


def channel_specification(channel: dict) -> dict:
    """channelSpecification() for a user-entered stain name."""
    return {"channel_id": channel["channel_id"], "label": channel.get("stain") or channel["channel_id"],
            "stain": channel.get("stain"), "identity_source": "user_entered",
            "acquisition_saturation_value": None, "acquisition_saturation_confirmed": False}


def import_fields(space: Workspace, manifest: dict, prepared: list[dict]) -> None:
    """registerImport + upload + selection mapping (api-adapter.ts)."""
    api, wid = space.api, space.wid
    calibration = manifest.get("calibration")
    for item in prepared:
        entry = stable_uuid(manifest["id"], item["id"])
        selection = space.selection()
        if not any(value["id"] == entry for value in selection["entries"]):
            selection = api.post(f"/v1/workspaces/{wid}/selection", {"version": selection["version"], "entries": [
                *selection["entries"], {"id": entry, "field_id": None, "revision_id": None, "exclusion_reason": None}]})
        spec = {"version": "1.1.0", "client_upload_id": entry,
                "channels": [channel_specification(channel) for channel in manifest["channels"]],
                "input_mode": "native", "metadata": item["metadata"],
                "calibration": {**calibration, "confirmed": True} if calibration else None}
        files = {f"ch{index}": (f"{item['id']}-{channel['channel_id']}.tif", item["files"][channel["channel_id"]].read_bytes(),
                                "image/tiff") for index, channel in enumerate(manifest["channels"])}
        uploaded = api.post(f"/v1/workspaces/{wid}/region-fields", data={"specification": json.dumps(spec)}, files=files)
        selection = space.selection()
        existing = next((value for value in selection["entries"] if value["field_id"] == uploaded["id"] and value["id"] != entry), None)
        entries = ([value for value in selection["entries"] if value["id"] != entry] if existing else
                   [{**value, "field_id": uploaded["id"]} if value["id"] == entry else value for value in selection["entries"]])
        if entries != selection["entries"]:
            api.post(f"/v1/workspaces/{wid}/selection", {"version": selection["version"], "entries": entries})
        space.fields.append({"id": uploaded["id"], "key": item["id"], "metadata": item["metadata"]})
        log("uploaded", item["id"], uploaded["image_info"]["shape"])


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

def review_fragments(space: Workspace, rule: dict | None) -> list[dict]:
    """The researcher's review of nuclei whose nucleolus could not be established.

    A nucleus without an established nucleolus leaves its field's compartments unresolved, which
    blocks every nucleolar statistic. The review deletes such an object from the nuclei mask (as the
    workspace's 選択領域を削除 does, through ``region-edits``) only when it is a fragment: smaller
    than ``max_area_fraction`` of its field's median nuclear area. Any other unresolved nucleus stops
    the build, so nothing is removed silently. The removed objects are listed in the manifest.
    Kept for the recordings made with it (zenodo-6643470.json); a scene without the rule keeps such
    nuclei as missing instead (requirements Q-05, ``Workspace.calculate``).
    """
    if not rule:
        return []
    from cytellect_api.db import revisions

    store = space.api.app.state.store
    fraction = float(rule["max_area_fraction"])
    nuclei, removed = space.adopted("nuclei"), []
    for fid, nucleolar_id in space.adopted("nucleoli").items():
        row = store.one(revisions, id=nucleolar_id)
        provenance = json.loads((store.safe_path(row["result_dir"]) / "provenance.json").read_text())
        states = provenance["fields"][fid]["detector"]["engine"].get("nucleolar_states") or {}
        unresolved = sorted(int(parent) for parent, state in states.items() if state != "candidate")
        if not unresolved:
            continue
        nuclear_id = nuclei[fid]
        table = space.api.get(f"/v1/revisions/{nuclear_id}/region-measurements")["field_tables"][fid]
        areas = {int(item["region_id"]): float(item["area_px"]) for item in table["rows"]}
        median = statistics.median(areas.values())
        for parent in unresolved:
            if areas[parent] >= fraction * median:
                raise ValueError(f"fragment review: field {fid} nucleus {parent} ({areas[parent]:.0f} px) has no "
                                 f"nucleolus and is not a fragment (< {fraction} x median {median:.0f} px)")
        masks = space.api.get(f"/v1/revisions/{nuclear_id}/region-masks?field_id={fid}")
        space.api.post(f"/v1/workspaces/{space.wid}/current", {"revision_id": nuclear_id})
        created = space.api.post(f"/v1/revisions/{nuclear_id}/region-edits", {
            "field_id": fid, "region_set_id": "nuclei", "operation": "delete", "ids": unresolved, "polygon": [],
            "expected_mask_revision_id": masks["metadata"]["mask_revision_id"]})
        drain(space.api)
        current = space.selection()
        space.api.post(f"/v1/workspaces/{space.wid}/selection", {"version": current["version"], "entries": [
            {**entry, "revision_id": created["revision_id"]} if entry["field_id"] == fid else entry
            for entry in current["entries"]]})
        removed += [{"field_id": fid, "region_id": parent, "area_px": areas[parent], "field_median_area_px": median}
                    for parent in unresolved]
        log("fragment review", fid, unresolved)
    return removed


def experiment_design(manifest: dict, fields: list[dict]) -> dict | None:
    """The researcher's declared design (ExperimentSetup in the workspace) for the uploaded fields."""
    declared = manifest.get("experiment")
    if not declared:
        return None
    groups = {group["label"]: group["id"] for group in declared["groups"]}
    runs = {run["label"]: run["id"] for run in declared["runs"]}
    design = {"version": "1.0.0", "layout": "pair" if len(declared["groups"]) == 2 else "single",
              "groups": declared["groups"], "control_group_id": declared.get("control_group_id"),
              "runs": [{key: run.get(key) for key in ("id", "label", "performed_on", "acquired_on")} for run in declared["runs"]],
              "independence_confirmed": declared["independence_confirmed"],
              "fields": {item["id"]: {"group_id": groups[item["metadata"]["condition"]], "run_id": runs[item["metadata"]["pair"]],
                                      "sample": None, "acquired_on": None} for item in fields}}
    from cytellect_analysis.experiment_design import ExperimentDesign

    return ExperimentDesign.model_validate(design).model_dump(mode="json")


def scenario(api: Api, manifest: dict, prepared: list[dict]) -> dict:
    plan = manifest["scenario"]
    created = api.post("/v1/workspaces", {"title": manifest.get("workspace_title", "画像解析")})
    space = Workspace(api, created["id"])
    api.get(f"/v1/workspaces/{space.wid}/selection")
    import_fields(space, manifest, prepared)
    assignments = api.put(f"/v1/workspaces/{space.wid}/channel-assignments", {"version": 0, "assignments": [
        {"channel_id": channel["channel_id"], "stain": channel.get("stain"), "role": channel["role"]}
        for channel in manifest["channels"]]})
    space.assignments_version = assignments["version"]
    space.experiment = experiment_design(manifest, space.fields)
    timings: dict[str, float] = {}

    def timed(name, action):
        started = time.perf_counter()
        value = action()
        timings[name] = round(time.perf_counter() - started, 1)
        log(name, timings[name], "s")
        return value

    # The demo fixes the measurement background (the workspace locks the control), so the opening
    # measurements carry every metric the statistics offer, raw and background-corrected.
    space.settings = {**space.settings, "background": plan.get("background", "raw")}
    timed("nuclei", lambda: space.run("nuclei"))
    marker = plan.get("nucleolar_marker")
    source = plan.get("nucleolar_definition", "ncl")
    nucleoli = plan.get("nucleoli", True)
    if marker and nucleoli:
        # selectNucleolarSource(source, marker): "ncl" defaults to Cellpose-SAM; "marker" is the
        # stable-marker definition (cytellect-nucleolar-v2), whose defaults the API supplies.
        space.settings = {**space.settings, "nucleolarDefinition": {**space.settings["nucleolarDefinition"],
                          "source": source, "marker": marker, "algorithm": "cellpose" if source == "ncl" else None},
                          "nucleolarSigma": None, "nucleolarRim": None, "nucleolarMinimumArea": None,
                          "nucleolarMaximumArea": None}
        space.processing = ({**empty_processing(), "nucleoli": {"channel": marker, "detector": ncl_cellpose_detector()}}
                            if source == "ncl" else None)
    removed: list[dict] = []
    if nucleoli:
        timed("nucleoli", lambda: space.run("nucleoli"))
        removed = review_fragments(space, plan.get("fragment_review"))
        if removed:
            # The researcher removed fragments from the nuclei; their compartments follow the edit.
            timed("nucleoli-after-review", lambda: space.run("nucleoli"))
        timed("nucleoplasm", lambda: space.run("nucleoplasm"))
    declared = primary_outcome(plan)
    if declared is not None:
        # The measure planned before anything was measured is declared primary before any statistic is calculated
        # (#257 RP-04, NS-06, implementation plan 4.5); the API records when (declared_at is never written here).
        space.persist(space.spec["spec"]["target"], {"primary_outcome": declared})
        log("primary outcome", declared["metric"], declared["region_set_id"], declared["channel_id"])
    saved = {}
    # The last calculation is what the statistics view restores on opening, as after a
    # researcher's own session: the manifest's opening analysis (by default the distribution).
    renders = []
    opening = plan.get("opening", "distribution")
    for name in [*(value for value in ("comparison", "association", "distribution") if value != opening), opening]:
        if name == opening:
            # The source's other recorded changes (planned before measurement) are compared before the
            # opening analysis, so the statistics view still opens on the opening one.
            for companion in plan.get("companions", []):
                key = f"companion-{companion['metric']}"
                saved[key] = timed(f"statistics-{key}", lambda companion=companion: space.calculate(
                    "comparison", companion["target"], companion["metric"], companion.get("channel"),
                    plan["unit_definition"], "area_px", None, companion.get("design") == "paired",
                    plan.get("pairing_basis", "")))
        analysis = plan["statistics"].get(name)
        if not analysis:
            continue
        saved[name] = timed(f"statistics-{name}", lambda analysis=analysis, name=name: space.calculate(
            name, analysis["target"], analysis["metric"], analysis.get("channel"), plan["unit_definition"],
            analysis.get("x_metric", "area_px"), analysis.get("x_channel"), analysis.get("design") == "paired",
            plan.get("pairing_basis", "")))
        if name == "comparison":
            # The layout the comparison was drawn with is rendered last, so the statistics view opens on the
            # run-level figure (F-01) and the other layouts stay in the saved figures.
            drawn = saved["comparison"]["plot"]["kind"]
            layouts = plan.get("comparison_layouts", ["box", "violin", "histogram"])
            for kind in [*(value for value in layouts if value != drawn), drawn]:
                renders.append(timed(f"render-{kind}", lambda kind=kind: space.render(saved["comparison"], kind)))
    directions = direction_checks(plan.get("direction_checks", []), saved)
    example = example_discussion(api, space.wid, plan.get("discussion_example"), saved.get("comparison"))
    # The other recorded comparisons carry their own example, so the frame stays when a visitor switches (AC-08).
    companion_examples = {
        key: example_discussion(api, space.wid, companion.get("discussion_example"), saved[key])
        for companion in plan.get("companions", [])
        if companion.get("discussion_example") and (key := f"companion-{companion['metric']}")}
    # Leave the saved settings on the region the opening comparison measures (scenario.final_target, the
    # nucleus view by default), so the images open on the outlines that are compared. Nuclei and nucleoli
    # can be edited there; nucleoplasm masks are derived and not editable.
    space.persist(plan.get("final_target", "nuclei"))
    drain(api)
    from cytellect_api.db import workspaces

    owner = api.app.state.store.one(workspaces, id=space.wid)["owner"]
    return {"workspace_id": space.wid, "owner": owner, "fields": space.fields, "timings": timings, "fragment_review": removed,
            "statistics": {name: {"job": value["job"], "revision": value["revision"]} for name, value in saved.items()},
            "direction_checks": directions, "discussion_example": example, "companion_examples": companion_examples,
            "renders": renders, "spec_version": space.spec["version"], "space": space}


def primary_outcome(plan: dict) -> dict | None:
    """The scene's declared primary measure (``scenario.primary_outcome``): the name of one of its planned analyses
    (``scenario.statistics``, e.g. ``"comparison"``), whose region set, metric and stain are declared. None when the
    scene declares none."""
    name = plan.get("primary_outcome")
    if not name:
        return None
    analysis = (plan.get("statistics") or {}).get(name)
    if not isinstance(analysis, dict) or not analysis.get("metric") or not analysis.get("target"):
        raise SystemExit(f"scenario.primary_outcome names no planned analysis: {name}")
    return {"version": "1.0.0", "metric": analysis["metric"], "region_set_id": analysis["target"],
            "channel_id": analysis.get("channel")}


def example_discussion(api: Api, workspace: str, example: dict | None, comparison: dict | None) -> dict | None:
    """The demo's discussion of one saved comparison (requirements AC-08): written for the scene, never by a model.

    It is read with the production structure check and stored as `origin: "example"`, which the page shows as
    the demo's example. An earlier example of the same comparison is replaced; an unchanged one is kept as it is.
    """
    if not example:
        return None
    if not comparison or comparison["operation"] != "comparison":
        raise ApiError("discussion_example needs the scene's recorded comparison")
    import time
    import uuid

    from cytellect_analysis.discussion_context import discussion_context
    from cytellect_analysis.discussion_validation import DiscussionRejected, validate_discussion
    from cytellect_api.db import result_discussions

    context = discussion_context(comparison["result"])
    try:
        validated = validate_discussion(example, context, model="demo-example", prompt_version="example", origin="example")
    except DiscussionRejected as error:
        raise ApiError(f"discussion_example rejected: {error.codes}") from None
    stored = validated.model_dump(mode="json")
    key = f"example:{comparison['job']}"
    with api.app.state.store.transaction() as conn:
        earlier = conn.execute(result_discussions.select().where(result_discussions.c.cache_key == key)).mappings().all()
        # The texts decide: an example recorded under an earlier protocol version stays as it was approved.
        texts = lambda value: [value["draft"].get(key) or [] for key in ("implications", "alternatives", "next_steps")]  # noqa: E731
        changed = [texts(row["discussion"]) for row in earlier] != [texts(stored)]
        if changed:
            conn.execute(result_discussions.delete().where(result_discussions.c.cache_key == key))
            conn.execute(result_discussions.insert().values(
                id=str(uuid.uuid4()), workspace_id=workspace, job_id=comparison["job"], cache_key=key,
                request_id=str(uuid.uuid4()), state="complete", created=time.time(), lease_until=0.0,
                discussion=stored))
    return {"job": comparison["job"], "context_sha256": validated.context_sha256, "changed": changed}


def examples(seed_data: Path, recordings: Path, work: Path, out: Path, fiji: str, manifests: list, state: dict) -> dict:
    """Store the manifests' example discussions on the published demo (stage ``examples``, after ``reseed``).

    For a change of the examples only (AC-08): no operation is recorded again and no number changes. Each
    scene's examples (its opening comparison's and its companions') are stored on the working copy of the
    published seed, every recorded read of a discussion is asked again, and the seed is exported anew.
    """
    from cytellect_api.db import jobs

    scenes = state["scenes"]
    first = scenes[manifests[0][1]["id"]]["scenario"]
    api = open_api(seed_data, "http://127.0.0.1", fiji, first["owner"])
    store = api.app.state.store
    report: dict = {"stored": 0, "unchanged": 0, "answers": 0}
    try:
        for _, manifest in manifests:
            scenario_state, plan = scenes[manifest["id"]]["scenario"], manifest["scenario"]
            planned = [("comparison", plan.get("discussion_example")),
                       *((f"companion-{companion['metric']}", companion.get("discussion_example"))
                         for companion in plan.get("companions", []))]
            for name, example in planned:
                if not example:
                    continue
                job = scenario_state["statistics"][name]["job"]
                result = json.loads(store.safe_path(store.one(jobs, id=job)["result_dir"], "result.json").read_text(encoding="utf-8"))
                stored = example_discussion(api, scenario_state["workspace_id"], example,
                                            {"job": job, "operation": "comparison", "result": result})
                report["stored" if stored and stored["changed"] else "unchanged"] += 1
        target = out / "snapshot"
        index_path = target / "index.json"
        index, recorded = json.loads(index_path.read_text()), read_journal(target)
        # A figure drawn during a walk is not in the seed; its discussion is its source comparison's.
        sources = {}
        for entry in recorded["entries"]:
            if entry["method"] == "GET" and entry["path"].endswith("/figure-render") and entry.get("file"):
                source = json.loads((target / entry["file"]).read_text()).get("source_job_id")
                if source:
                    sources[entry["path"].split("/")[3]] = source
        replaced = set()

        def answer(path: str, entry: dict) -> None:
            job = path.split("/")[3]
            response = api.client.get(path)
            if response.status_code == 404 and job in sources:
                response = api.client.get(f"/v1/jobs/{sources[job]}/discussion")
            if response.status_code != 200:
                return  # a result calculated during a walk: it has no discussion (AC-06)
            name = f"{hashlib.sha256(response.content).hexdigest()[:24]}.json"
            if entry.get("file") != name:
                (target / name).write_bytes(response.content)
                replaced.add(entry.get("file"))
                entry["file"] = name
                report["answers"] += 1

        for key, entry in index["entries"].items():
            if key.startswith("GET /v1/jobs/") and key.endswith("/discussion"):
                answer(key.removeprefix("GET "), entry)
        for entry in recorded["entries"]:
            if entry["method"] == "GET" and entry["path"].startswith("/v1/jobs/") and entry["path"].endswith("/discussion"):
                answer(entry["path"], entry)
        index_path.write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8", newline="\n")
        write_journal(target, recorded)
        named = {entry.get("file") for entry in [*index["entries"].values(), *recorded["entries"]]}
        for replaced_name in replaced - named:
            if replaced_name is not None:
                (target / replaced_name).unlink(missing_ok=True)
    finally:
        api.client.close()
    saved = work / "proposals.json"
    state["seed"] = export_seed(seed_data, recordings, json.loads(saved.read_text()) if saved.is_file() else {},
                                seed_description(manifests, scenes), out / "seed.zip")
    log("examples", json.dumps(report))
    return report


def direction_checks(checks: list[dict], saved: dict) -> list[dict]:
    """The scene's text states, for each recorded comparison, whether the per-run differences go the
    source's way (goals C7). The build stops when a recorded result no longer says what the text says."""
    recorded = []
    for check in checks:
        found = [value["result"]["estimates"] for value in saved.values()
                 if value["operation"] == "comparison" and (value["result"].get("estimates") or {}).get("metric") == check["metric"]
                 and (value["result"].get("spec") or {}).get("selection", {}).get("channel_id") == check.get("channel")]
        if len(found) != 1:
            raise ApiError(f"direction check {check['metric']}: {len(found)} recorded comparisons")
        differences = [run["difference"] for run in found[0]["runs"]]
        agrees = bool(differences) and all(value < 0 if check["expected"] == "decrease" else value > 0 for value in differences)
        if agrees != check["agrees"]:
            raise ApiError(f"direction check {check['metric']}: per-run differences {differences} "
                           f"{'go' if agrees else 'do not go'} the source's way; update the scene's text before publishing")
        recorded.append({**check, "differences": differences})
    return recorded


# ---------------------------------------------------------------------------
# 3. Detection grid (preview runs on a copy of the seeded data directory)
# ---------------------------------------------------------------------------

def grid(api: Api, manifest: dict, state: dict) -> dict:
    """Preview runs over the recorded parameter grid; returns recorded-options."""
    plan = manifest["scenario"].get("grid", {})
    base: Workspace = state["space"]
    space = Workspace(api, base.wid, base.fields, api.get(f"/v1/workspaces/{base.wid}/analysis-spec"),
                      base.assignments_version, copy.deepcopy(base.processing), copy.deepcopy(base.settings))
    options: dict[str, dict[str, list]] = {}
    timings: dict[str, float] = {}
    default_settings_value = copy.deepcopy(space.settings)
    default_processing = copy.deepcopy(space.processing)

    def preview(name: str, target: str):
        started = time.perf_counter()
        try:
            space.run(target, purpose="preview")
        except ApiError as error:
            log("grid preview failed", name, error)
            raise
        timings[name] = round(time.perf_counter() - started, 1)
        log("grid", name, timings[name], "s")

    nuclei = plan.get("nuclei")
    if nuclei:
        values = {"probability": nuclei["probability"], "nms": nuclei["nms"],
                  "detection_max_side_px": nuclei["detection_max_side_px"]}
        options["fiji-stardist-2d"] = values
        for probability, nms, side in itertools.product(*values.values()):
            space.settings = {**default_settings_value, "nuclearProbability": probability, "nuclearNms": nms,
                              "nuclearMaxSide": side}
            space.processing = copy.deepcopy(default_processing)
            if (probability, nms, side) == (0.5, 0.3, None):
                continue  # recorded by the scenario's measurement run
            preview(f"nuclei p={probability} nms={nms} side={side}", "nuclei")
    space.settings = copy.deepcopy(default_settings_value)
    marker = manifest["scenario"].get("nucleolar_marker")
    # Every recorded nuclear setting also gets recorded nucleoli: adopt that nuclear result
    # (a measurement run, as 測定 does) and preview each recorded nucleolar definition.
    for probability, nms in plan.get("nucleoli_for_nuclei", []):
        nuclear = {**default_settings_value, "nuclearProbability": probability, "nuclearNms": nms}
        space.settings, space.processing = nuclear, copy.deepcopy(default_processing)
        space.run("nuclei")
        for algorithm, detector in (("cellpose", ncl_cellpose_detector()), ("legacy", None)):
            space.settings = {**nuclear, "nucleolarDefinition": {**nuclear["nucleolarDefinition"], "source": "ncl",
                                                                  "marker": marker, "algorithm": algorithm}}
            space.processing = ({**empty_processing(), "nucleoli": {"channel": marker, "detector": detector}}
                                if detector else {**(copy.deepcopy(default_processing or empty_processing())),
                                                  "nucleoli": None})
            preview(f"nucleoli {algorithm} on nuclei p={probability} nms={nms}", "nucleoli")
    space.settings, space.processing = copy.deepcopy(default_settings_value), copy.deepcopy(default_processing)
    if plan.get("nucleoli_for_nuclei"):
        space.run("nuclei")  # back to the default nuclear result for the grid below
    for kind, detector_default, algorithm in (("cellpose-sam-ncl-parent", ncl_cellpose_detector(), "cellpose"),
                                              ("fiji-nucleolar-compartments", legacy_ncl_detector(), "legacy")):
        values = plan.get(kind)
        if values is None or not marker:
            continue
        options[kind] = values
        keys = list(values)
        for combination in itertools.product(*values.values()):
            detector = {**detector_default, **dict(zip(keys, combination, strict=True))}
            settings = {**default_settings_value, "nucleolarDefinition": {
                **default_settings_value["nucleolarDefinition"], "source": "ncl", "marker": marker,
                "algorithm": algorithm}, "nucleolarSigma": None, "nucleolarMinimumArea": None,
                "nucleolarMaximumArea": None}
            if kind == "fiji-nucleolar-compartments":
                # selectNucleolarSource(..., "legacy") clears processing.nucleoli; the visible
                # sigma/minimum-area inputs then override the default legacy detector.
                settings.update(nucleolarSigma=detector["smoothing_sigma_px"],
                                nucleolarMinimumArea=detector["minimum_area_px"])
                processing = {**(copy.deepcopy(default_processing or empty_processing())), "nucleoli": None}
            else:
                processing = {**empty_processing(), "nucleoli": {"channel": marker, "detector": detector}}
            space.settings = settings
            space.processing = processing
            preview(f"{kind} {dict(zip(keys, combination, strict=True))}", "nucleoli")
    cells = plan.get("cellpose-sam")
    if cells:
        options["cellpose-sam"] = {key: value for key, value in cells.items() if key != "channel"}
        keys = [key for key in cells if key != "channel"]
        for combination in itertools.product(*(cells[key] for key in keys)):
            space.settings = {**default_settings_value, "cellDefinition": {"source": "cellpose", "channel": cells["channel"]}}
            space.processing = {**(copy.deepcopy(default_processing or empty_processing())),
                                "cells": {"channel": cells["channel"],
                                          "detector": {**cellpose_detector(), **dict(zip(keys, combination, strict=True))}}}
            preview(f"cellpose-sam {dict(zip(keys, combination, strict=True))}", "cell")
    return {"options": options, "timings": timings}


# ---------------------------------------------------------------------------
# 4. Export
# ---------------------------------------------------------------------------

def sqlite_copy(source: Path, target: Path) -> None:
    """Consistent single-file copy without build-time sessions/invitations."""
    target.unlink(missing_ok=True)
    with contextlib.closing(sqlite3.connect(source)) as origin, contextlib.closing(sqlite3.connect(target)) as copy_:
        origin.backup(copy_)
        copy_.execute("DELETE FROM sessions")
        copy_.execute("DELETE FROM invitations")
        copy_.commit()
        copy_.execute("VACUUM")
    with contextlib.closing(sqlite3.connect(target)) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")


def deterministic_zip(target: Path, entries: dict[str, Path | bytes]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            # The uploaded planes (uncompressed TIFF, which the in-browser runtime reads without imagecodecs) are
            # most of the seed; bzip2 keeps it under GitHub's 100 MB file limit (four scenes: 114 MB as deflate,
            # about 95 MB). Python's zipfile reads both, in CPython and in Pyodide.
            info.compress_type = zipfile.ZIP_BZIP2 if name.lower().endswith((".tif", ".tiff")) else zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            value = entries[name]
            archive.writestr(info, value if isinstance(value, bytes) else value.read_bytes(), compresslevel=9)
    os.replace(partial, target)


ENGINE_FILE_LIMIT = 1024 * 1024


def rederive_in_browser(seed_zip: Path, seed_data: Path, work: Path) -> dict:
    """Replace the seed's saved statistics and figures with the in-browser runtime's (``rederive.py``)."""
    harness = REPO / "services" / "showcase" / "pyodide" / "harness.mjs"
    if not (harness.parent / "node_modules" / "pyodide").is_dir():
        raise SystemExit("install the pinned Pyodide first: pnpm --dir services/showcase/pyodide install")
    steps = work / "rederive-steps.json"
    steps.write_text(json.dumps([
        {"python": "import json; from cytellect_showcase.rederive import rederive_in_place; json.dumps(rederive_in_place())",
         "save": "redo", "label": "rederive"},
        {"copy_out": "{redo.root}", "items": "{redo.dirs}", "to": str(seed_data)},
    ]))
    # Pyodide prints its minified sources around an error. Its stderr goes to a file: through a pipe, Node
    # exits before the end is written and the Python traceback (the cause) is lost.
    errors = work / "rederive.log"
    with errors.open("w") as stream:
        done = subprocess.run(["node", str(harness), "--seed", str(seed_zip), "--requests", str(steps),
                               "--cache", str(work / "pyodide-cache")], cwd=harness.parent, stdout=subprocess.PIPE,
                              stderr=stream, text=True, env={**os.environ, "NODE_USE_ENV_PROXY": "1"}, timeout=3600)
    if done.returncode:
        sys.stderr.write(done.stdout[-4000:] + errors.read_text()[-4000:])
        raise SystemExit(f"rederive in the in-browser runtime failed (full output: {errors})")
    result = next(json.loads(line) for line in done.stdout.splitlines() if line.startswith('{"step":"rederive"'))["json"]
    return {key: result[key] for key in ("statistics", "figure_render")}


def pack_recordings(recordings: Path) -> dict[str, Path | bytes]:
    """Seed entries for the detector recordings: index, label arrays (``.npz``) and engine files.

    Recordings made by this build hold ``.npy`` arrays, packed here; recordings unpacked from an
    earlier seed already hold ``.npz`` and are published as they are. A missing array fails the
    build when the archive is written, so a seed never lists an array it does not contain.
    """
    import numpy as np

    index = json.loads((recordings / "index.json").read_text())
    entries: dict[str, Path | bytes] = {}
    used = set()
    for entry in index["entries"].values():
        # Label arrays are published compressed (.npz) so unpacking the seed stays small.
        for name, relative in list(entry["outputs"].items()):
            if relative.endswith(".npy"):
                packed = relative[:-4] + ".npz"
                if f"recordings/{packed}" not in entries:
                    buffer = io.BytesIO()
                    np.savez_compressed(buffer, array=np.load(recordings / relative, allow_pickle=False))
                    entries[f"recordings/{packed}"] = buffer.getvalue()
                entry["outputs"][name] = packed
            elif relative.endswith(".npz"):
                if not (recordings / relative).is_file():
                    raise SystemExit(f"showcase_recording_array_missing: {relative}")
                entries[f"recordings/{relative}"] = recordings / relative
            else:
                raise SystemExit(f"showcase_recording_array_unknown: {relative}")
        for item in entry["files"]:
            if item.get("omitted") or item["bytes"] > ENGINE_FILE_LIMIT:
                item.pop("file", None)
                item["omitted"] = True
            else:
                used.add(item["file"])
    entries["recordings/index.json"] = (json.dumps(index, sort_keys=True, indent=1) + "\n").encode()
    for relative in sorted(used):
        entries[f"recordings/{relative}"] = recordings / relative
    return entries


def export_seed(data_dir: Path, recordings: Path, proposals: dict, showcase: dict, target: Path) -> dict:
    staging = data_dir.parent / "seed-db.sqlite"
    sqlite_copy(data_dir / "cytellect.sqlite", staging)
    entries: dict[str, Path | bytes] = {"cytellect.sqlite": staging}
    omitted = []
    for path in sorted(data_dir.rglob("*")):
        relative = path.relative_to(data_dir)
        if not path.is_file() or relative.parts[0] == "tmp" or relative.name.startswith("cytellect.sqlite"):
            continue
        if "engine" in relative.parts and path.stat().st_size > ENGINE_FILE_LIMIT:
            # Detector diagnostics (label/plane copies) that no API route reads.
            omitted.append({"path": relative.as_posix(), "sha256": sha256_file(path), "bytes": path.stat().st_size})
            continue
        entries[relative.as_posix()] = path
    entries.update(pack_recordings(recordings))
    from cytellect_api.db import Store, fields

    from .seed import plan

    channel_arrays = {}
    for row in Store(data_dir).rows(fields):
        folder = f"workspaces/{row['workspace_id']}/fields/{row['id']}"
        for index, channel in enumerate(row["image_info"]["channels"]):
            channel_arrays[f"{folder}/channel-{channel['channel_id']}.npy"] = f"{folder}/ch{index}.tif"
    regenerate = plan({name: value for name, value in entries.items() if isinstance(value, Path)}, channel_arrays)
    for item in regenerate:
        entries.pop(item["path"])
    showcase = {**showcase, "regenerate": regenerate, "omitted_engine_files": omitted,
                "omitted_engine_file_policy": f"engine-directory files larger than {ENGINE_FILE_LIMIT} bytes "
                                              "(detector diagnostics no route reads) are not published; "
                                              "their SHA-256 is listed here and in recordings/index.json"}
    entries["proposals.json"] = (json.dumps(proposals, sort_keys=True, ensure_ascii=False) + "\n").encode()
    entries["showcase.json"] = (json.dumps(showcase, sort_keys=True, ensure_ascii=False, indent=1) + "\n").encode()
    deterministic_zip(target, entries)
    sizes = {"entries": len(entries), "bytes": target.stat().st_size, "regenerated_on_boot": len(regenerate),
             "regenerated_bytes": sum(item["bytes"] for item in regenerate)}
    staging.unlink()
    return sizes


def runtime_versions(fiji: str) -> dict:
    lock = json.loads((REPO / "engines/fiji/runtime.lock.json").read_text())
    cellpose = json.loads((REPO / "engines/cellpose/runtime.lock.json").read_text())
    installed = Path(fiji) / "cytellect-runtime.json"
    receipt = json.loads(installed.read_text()) if installed.is_file() else {}
    return {
        "fiji": {"distribution": lock["fiji"]["linux-x64"], "plugins": [
            {key: item[key] for key in ("path", "sha256")} for item in lock["plugins"]],
            "model": lock["model"], "installed_lock_sha256": receipt.get("lock_sha256")},
        "cellpose": {"packages": cellpose["packages"], "model": {key: cellpose["model"][key] for key in (
            "id", "revision", "url", "sha256", "size", "license")}, "runner_sha256": cellpose["runner_sha256"],
            "requirements_sha256": cellpose["requirements_sha256"]},
        "python": sys.version.split()[0],
    }


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


# ---------------------------------------------------------------------------
# 5. Snapshot
# ---------------------------------------------------------------------------

def serve(data_dir: Path, origin: str, fiji: str, port: int, *, worker: bool = False, **overrides):
    """Real API under uvicorn; with ``worker`` also the in-process job loop."""
    import uvicorn
    from cytellect_api.app import create_app
    from cytellect_api.config import Settings

    settings = Settings(data_dir, app_origin=origin, secure_cookies=False, fiji_executable=fiji,
                        retention_seconds=RETENTION_SECONDS, **overrides)
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    if worker:
        def loop():
            while not server.should_exit:
                drain_store(app.state.store, settings)
                time.sleep(0.3)

        threading.Thread(target=loop, daemon=True).start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    return app, settings, server, thread


def start_next(command: str, web: Path, env: dict, origin_port: int, ready_path: str = "/",
               timeout: float = 5) -> subprocess.Popen:
    """Start ``next dev`` or ``next start`` and wait until it answers. The Next.js CLI sometimes stops
    once to show a notice instead of serving; a server that exits before answering is started again."""
    url = f"http://127.0.0.1:{origin_port}{ready_path}"
    # A server left on the port (an interrupted build's) would answer for the new one and be recorded instead.
    # Any answer counts, an error status included (urllib raises HTTPError, an OSError, for those).
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            pass
    except urllib.error.HTTPError:
        answered = True
    except OSError:
        answered = False
    else:
        answered = True
    if answered:
        raise SystemExit(f"port {origin_port} already answers; stop the server there before building")
    for _attempt in range(4):
        process = subprocess.Popen(["pnpm", "exec", "next", command, "--hostname", "127.0.0.1", "--port", str(origin_port)],
                                   cwd=web, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        for _ in range(240):
            try:
                urllib.request.urlopen(url, timeout=timeout)
                return process
            except OSError:
                if process.poll() is not None:
                    break
                time.sleep(1)
        else:
            return process
    raise SystemExit(f"next {command} did not start")


def snapshot(seed_data: Path, work: Path, origin_port: int, api_port: int, fiji: str, out: Path,
             fields: list[dict], workspace_id: str, regions: list[str] | None = None, fresh: bool = True,
             opening: bool = True) -> dict:
    """Record the opening GETs of one workspace; ``fresh`` starts the snapshot directory anew,
    otherwise the entries are added to those of the scenes recorded before."""
    data = work / "snapshot-data"
    if data.exists():
        shutil.rmtree(data)
    shutil.copytree(seed_data, data, ignore=shutil.ignore_patterns("tmp"))
    origin = f"http://127.0.0.1:{origin_port}"
    api_origin = f"http://127.0.0.1:{api_port}"
    app, settings, server, thread = serve(data, origin, fiji, api_port)
    # A session for the workspace owner, as the showcase runtime creates one.
    import secrets

    from cytellect_api.db import digest, sessions, workspaces

    token = secrets.token_urlsafe(32)
    owner = app.state.store.one(workspaces, id=workspace_id)["owner"]
    with app.state.store.transaction() as conn:
        conn.execute(sessions.insert().values(digest=digest(token), owner=owner, expires=time.time() + 3600,
                                              revoked=False))
    web = REPO / "apps" / "web"
    # `next dev` rewrites these for a custom distDir; restore them afterwards.
    preserved = {name: (web / name).read_bytes() for name in ("next-env.d.ts", "tsconfig.json")}
    env = {**os.environ, "NEXT_PUBLIC_API_ORIGIN": api_origin, "CYTELLECT_NEXT_DIST_DIR": ".next-showcase",
           "NEXT_TELEMETRY_DISABLED": "1", "PORT": str(origin_port)}
    nextjs = start_next("dev", web, env, origin_port)
    try:
        destination = work / "snapshot-out"
        if destination.exists():
            shutil.rmtree(destination)
        config = {"origin": origin, "api": api_origin, "token": token, "cookie": settings.cookie_name,
                  # The opening scene is recorded as a visitor opens /demo (no id: the newest workspace,
                  # read from the workspace list); every other scene by its id.
                  "workspace": None if opening else workspace_id,
                  "out": str(destination), "chromium": os.environ.get("CYTELLECT_CHROMIUM_EXECUTABLE",
                                                                       "/opt/pw-browsers/chromium"),
                  "web": str(web), "fields": len(fields),
                  "regions": regions or ["nuclei", "nucleoli", "nucleoplasm"]}
        script = Path(__file__).with_name("snapshot.mjs")
        result = subprocess.run(["node", str(script)], input=json.dumps(config), text=True, cwd=work,
                                capture_output=True, timeout=1800, env=browser_env())
        sys.stdout.write(result.stdout[-4000:])
        if result.returncode:
            sys.stderr.write(result.stderr[-4000:])
            raise SystemExit("snapshot walk failed")
        report = json.loads((destination / "report.json").read_text())
    finally:
        os.killpg(nextjs.pid, 15)
        nextjs.wait(30)
        server.should_exit = True
        thread.join(10)
        for name, content in preserved.items():
            (web / name).write_bytes(content)
        shutil.rmtree(web / ".next-showcase", ignore_errors=True)
    target = out / "snapshot"
    keep = SNAPSHOT_KEEP
    # The journal stage records again after every snapshot; its files go with the snapshot's.
    if target.exists() and fresh:
        for path in target.iterdir():
            if path.name not in keep:
                path.unlink()
    target.mkdir(parents=True, exist_ok=True)
    for path in (destination / "files").iterdir():
        shutil.copyfile(path, target / path.name)
    recorded = json.loads((destination / "index.json").read_text())
    if not fresh and (target / "index.json").is_file():
        earlier = json.loads((target / "index.json").read_text())["entries"]
        recorded["entries"] = dict(sorted({**earlier, **recorded["entries"]}.items()))
    (target / "index.json").write_text(json.dumps(recorded, indent=1) + "\n")
    return report


# Files of the snapshot directory that no index or journal entry names.
SNAPSHOT_KEEP = {"index.json", "recorded-options.json", "proposal-examples.json", "dataset.json", "scenes.json", "recorded-statistics.json"}


RANK_TESTS = {"mann-whitney-u", "wilcoxon", "kruskal-wallis"}


def rank_examples(manifest: dict) -> list[int]:
    """The AI examples whose draft chooses rank-based methods, which later statistics keep."""
    presets = (manifest["scenario"].get("proposals") or {}).get("presets", [])
    return [index for index, item in enumerate(presets)
            if item["draft"]["statistics"].get("test") in RANK_TESTS
            or item["draft"]["statistics"].get("omnibus") in RANK_TESTS
            or item["draft"]["statistics"].get("association") == "spearman"]


def journal(work: Path, origin_port: int, out: Path, scenes: list[dict], keep: str | None = None,
            previous: Path | None = None, hours: float = 6, concurrency: int = 3) -> dict:
    """Record the tour on /demo (published seed, in-browser API) into ``snapshot/journal.json`` and its parts.

    ``keep`` (a regular expression of walk names) keeps those walks' entries from the journal in
    ``previous`` (a snapshot directory) instead of recording them again: for a change of figures only,
    the walks that draw no figure (deleting and restoring an outline, the AI examples on each field)
    stay as published, with their files.
    """
    reused_from_commit = None
    if keep and previous is not None:
        # Read before the walk: a previous snapshot without its manifest must not cost the recording.
        earlier_manifest = previous.parent / "manifest.json"
        if earlier_manifest.is_file():
            reused_from_commit = json.loads(earlier_manifest.read_text(encoding="utf-8")).get("generated_from_commit")
        if not reused_from_commit:
            raise SystemExit("journal: keeping walks needs the previous manifest.json, with generated_from_commit, "
                             "beside the previous snapshot directory")
    origin = f"http://127.0.0.1:{origin_port}"
    web = REPO / "apps" / "web"
    preserved = {name: (web / name).read_bytes() for name in ("next-env.d.ts", "tsconfig.json")}
    env = {key: value for key, value in os.environ.items() if key not in ("NEXT_PUBLIC_API_ORIGIN", "NEXT_PUBLIC_SHOWCASE_DEV_BACKEND")}
    env.update({"CYTELLECT_NEXT_DIST_DIR": ".next-showcase-journal", "NEXT_TELEMETRY_DISABLED": "1", "PORT": str(origin_port)})
    destination = work / "journal-out"
    # The public build (no analysis API) is the one that serves /demo; `next dev` defaults to a local API.
    # The CLI sometimes stops once to show a notice; the build is run again then.
    for _attempt in range(3):
        built = subprocess.run(["pnpm", "exec", "next", "build"], cwd=web, env=env, capture_output=True, text=True,
                               stdin=subprocess.DEVNULL)
        if not built.returncode:
            break
    if built.returncode:
        for name, content in preserved.items():
            (web / name).write_bytes(content)
        sys.stderr.write(built.stdout[-4000:] + built.stderr[-4000:])
        raise SystemExit("journal: web build failed")
    nextjs = start_next("start", web, env, origin_port, "/demo", timeout=30)
    try:
        if destination.exists():
            shutil.rmtree(destination)
        config = {"origin": origin, "out": str(destination), "web": str(web), "snapshot": str(out / "snapshot"), "scenes": scenes,
                  **({"keep": keep} if keep else {}), "concurrency": concurrency,
                  "chromium": os.environ.get("CYTELLECT_CHROMIUM_EXECUTABLE", "/opt/pw-browsers/chromium")}
        # Each finished walk is logged as it completes (journal.mjs writes progress lines to stderr).
        walker = subprocess.Popen(["node", str(Path(__file__).with_name("journal.mjs"))], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=work, env=browser_env())
        assert walker.stdin is not None and walker.stderr is not None and walker.stdout is not None
        walker.stdin.write(json.dumps(config))
        walker.stdin.close()
        errors: list[str] = []
        # Recording every scene in full (the public demo since 2026-11-21) takes longer than one with story scenes.
        deadline = time.monotonic() + hours * 3600
        for line in walker.stderr:
            if line.startswith('{"progress"'):
                log("journal", line.strip())
            else:
                errors.append(line)
            if time.monotonic() > deadline:
                walker.kill()
                break
        output = walker.stdout.read()
        returncode = walker.wait()
        sys.stdout.write(output[-4000:])
        if returncode:
            sys.stderr.write("".join(errors)[-4000:])
            raise SystemExit("journal walk failed")
        report = json.loads((destination / "journal-report.json").read_text())
        # Choices the walk left out (a scene without the region) or the shared analysis refused: not offered by the demo.
        for key in ("skipped", "unanswered"):
            if report.get(key):
                log(f"journal {key}", len(report[key]), json.dumps(report[key], ensure_ascii=False)[:4000])
        if report["alerts"] or report["consoleErrors"]:
            raise SystemExit(f"journal walk reported problems: {json.dumps(report, ensure_ascii=False)[:2000]}")
    finally:
        os.killpg(nextjs.pid, 15)
        nextjs.wait(30)
        for name, content in preserved.items():
            (web / name).write_bytes(content)
        shutil.rmtree(web / ".next-showcase-journal", ignore_errors=True)
    target = out / "snapshot"
    for path in (destination / "files").iterdir():
        shutil.copyfile(path, target / path.name)
    recorded = json.loads((destination / "journal.json").read_text())
    if keep:
        import re

        if previous is None:
            raise SystemExit("journal: keeping walks needs the previous snapshot directory")
        earlier = read_journal(previous)["entries"]
        kept = [entry for entry in earlier if re.search(keep, entry.get("scene", ""))]
        for entry in kept:
            if entry.get("file") and not (target / entry["file"]).is_file():
                shutil.copyfile(previous / entry["file"], target / entry["file"])
        recorded["entries"] = [*recorded["entries"], *kept]
        report["entries"] = len(recorded["entries"])
        report["kept_scenes"] = sorted({entry["scene"] for entry in kept})
        report["reused_from_commit"] = reused_from_commit
    # One part per scene (journal_files.py): the whole tour is larger than a file may be on GitHub.
    written = set(write_journal(target, recorded))
    write_recorded_statistics(target)
    # The previous recording's answers that this one no longer names are not published.
    named = {entry["file"] for entry in json.loads((target / "index.json").read_text())["entries"].values() if entry.get("file")}
    named |= {entry["file"] for entry in recorded["entries"] if entry.get("file")}
    for path in target.iterdir():
        if path.name not in named and path.name not in SNAPSHOT_KEEP | written:
            path.unlink()
    return {key: report[key] for key in ("entries", "scenes", "kept_scenes", "reused_from_commit") if key in report}


def recorded_statistics(entries: list[dict], saved: list[tuple[str, dict]] | None = None,
                        failed: set[int] | None = None) -> dict:
    """The statistics the tour recorded, scene by scene (``snapshot/recorded-statistics.json``).

    The demo offers only these choices and shows their recorded results as soon as one is chosen
    (genellect/cytellect#257 D-1, owner decision 2026-11-21): a choice the tour did not record would
    end without a result. Each item is what the side panel chooses: the analysis, the region set,
    the metric, the measured stain and the classified stain of a nucleus filter or positivity.
    ``saved``: the seed's saved results (scene, request spec). The demo opens those without calculating
    them again, so the tour records no request for them (seed_statistics). ``failed``: the positions of requests
    whose job the shared analysis then refused (failed_statistics): a run without a nucleus of the kept class, a
    saturated stain. Such a choice has no result to show, so it is not offered.

    A nucleus filter is named by its stain, the measured value it classified by and the nuclei kept
    (``eu5:raw:positive``): the same stain classified by another value keeps other nuclei, and may hold a result
    where this one has none."""
    analyses = {"descriptive": "distribution", "region-experimental-unit": "comparison", "region-association": "association"}
    scenes: dict[str, dict[str, dict]] = {}
    requests = []
    for position, entry in enumerate(entries):
        path = entry.get("path", "").split("?")[0]
        if entry.get("method") != "POST" or not 200 <= int(entry.get("status") or 0) < 300 \
                or not path.endswith(("/descriptive", "/common-statistics")) or not entry.get("body") \
                or position in (failed or set()):
            continue
        requests.append(((entry.get("scene") or "").split(":")[0], json.loads(entry["body"])))
    for scene, body in [*requests, *(saved or [])]:
        analysis = analyses.get(body.get("mode", ""))
        selection = body.get("y_selection") if analysis == "association" else body.get("selection")
        if not analysis or not isinstance(selection, dict):
            continue
        gate = selection.get("channel_gate") or {}
        item = {"analysis": analysis, "region": selection.get("region_set_id"), "metric": selection.get("metric"),
                "channel": selection.get("channel_id"),
                "positivity": (selection.get("positivity") or {}).get("channel_id"),
                "gate": ":".join(str(part) for part in (gate.get("channel_id"), gate.get("values"), gate.get("keep"))
                                 if part is not None) if gate else None}
        if analysis == "association":
            x = body.get("x_selection") or {}
            item["x"] = {"metric": x.get("metric"), "channel": x.get("channel_id")}
        scenes.setdefault(scene, {})[json.dumps(item, sort_keys=True)] = item
    return {"version": 1, "scenes": {scene: [items[key] for key in sorted(items)] for scene, items in sorted(scenes.items())}}


def seed_statistics(target: Path) -> list[tuple[str, dict]]:
    """The saved statistics of the opening state (``snapshot/index.json``) with their scene: each result's request
    spec, found through the scene workspace's job list."""
    import re

    index = json.loads((target / "index.json").read_text())["entries"]
    scenes_path = target / "scenes.json"
    scenes = ({item["workspaceId"]: item["id"] for item in json.loads(scenes_path.read_text())["scenes"]}
              if scenes_path.is_file() else {})
    workspace_of: dict[str, str] = {}
    for key, entry in index.items():
        listed = re.fullmatch(r"GET /v1/workspaces/([^/?]+)/jobs", key)
        if listed and entry.get("file") and entry.get("status") == 200:
            for job in json.loads((target / entry["file"]).read_text()):
                workspace_of[job["id"]] = listed.group(1)
    saved = []
    for key, entry in sorted(index.items()):
        result = re.fullmatch(r"GET /v1/jobs/([^/?]+)/(result|common-statistics)", key)
        if not result or not entry.get("file") or entry.get("status") != 200:
            continue
        spec = json.loads((target / entry["file"]).read_text()).get("spec")
        workspace = workspace_of.get(result.group(1))
        if isinstance(spec, dict) and workspace is not None:
            saved.append((scenes.get(workspace, ""), spec))
    return saved


def failed_statistics(entries: list[dict], target: Path) -> set[int]:
    """Positions of the recorded statistics requests whose job ended failed in its walk: the job the request was
    given (its recorded answer) is failed in the walk's last job list that names it."""
    final: dict[tuple[str, str], str] = {}
    jobs: dict[int, tuple[str, str]] = {}
    for position, entry in enumerate(entries):
        path, scene, name = entry.get("path", "").split("?")[0], entry.get("scene") or "", entry.get("file")
        if not name or not name.endswith(".json") or not 200 <= int(entry.get("status") or 0) < 300:
            continue
        if entry.get("method") == "GET" and path.endswith("/jobs"):
            listed = json.loads((target / name).read_text(encoding="utf-8"))
            for job in listed if isinstance(listed, list) else []:
                if isinstance(job, dict) and job.get("id"):
                    final[(scene, job["id"])] = job.get("state") or ""
        elif entry.get("method") == "POST" and path.endswith(("/descriptive", "/common-statistics")):
            answer = json.loads((target / name).read_text(encoding="utf-8"))
            job = (answer.get("job_id") or answer.get("id")) if isinstance(answer, dict) else None
            if job:
                jobs[position] = (scene, job)
    return {position for position, key in jobs.items() if final.get(key) == "failed"}


def write_recorded_statistics(target: Path) -> None:
    entries = read_journal(target)["entries"]
    (target / "recorded-statistics.json").write_text(
        json.dumps(recorded_statistics(entries, seed_statistics(target), failed_statistics(entries, target)),
                   ensure_ascii=False, separators=(",", ":")) + "\n")


def _owner_session(app, workspace_id: str) -> str:
    """A session for the seeded workspace's owner, as the showcase runtime creates one."""
    import secrets

    from cytellect_api.db import digest, sessions, workspaces

    token = secrets.token_urlsafe(32)
    owner = app.state.store.one(workspaces, id=workspace_id)["owner"]
    with app.state.store.transaction() as conn:
        conn.execute(sessions.insert().values(digest=digest(token), owner=owner, expires=time.time() + 3600,
                                              revoked=False))
    return token


PROPOSAL_URL = "https://proposals.showcase.invalid"


def record_proposals(manifest: dict, seed_data: Path, work: Path, origin_port: int, api_port: int, fiji: str,
                     workspace_id: str, fresh: bool = True) -> dict:
    """Record demo-authored drafts for preset instructions through the production route.

    The proposal service is never contacted: ``request_draft`` returns the authored draft for
    the preset goal, the route validates it with ``validate_draft`` and the UI applies it and
    starts its preview run. Keys are the exact ``context_sha256`` of each context the real
    UI produced: every preset sent first in the seeded state, then every other preset after it
    (``previous_proposal`` and the applied settings are part of the context).
    """
    import cytellect_api.proposals as route
    from cytellect_analysis.proposal_validation import context_sha256, validate_draft

    plan = manifest["scenario"]["proposals"]
    drafts = {item["instruction"]: item["draft"] for item in plan["presets"]}
    entries: dict[str, dict] = {}
    original = route.request_draft

    def authored(settings, context, request_id=None, previews=None):
        draft = drafts.get(context.goal)
        if draft is None:
            raise route.ProposalServiceError(409, "showcase_proposal_not_recorded")
        try:
            validate_draft(context, draft, model=plan["model"], prompt_version=plan["prompt_version"])
        except Exception as error:
            # A preset the production validator refuses is a manifest error: name it.
            log("proposal refused", context.goal, getattr(error, "codes", error))
            raise
        payload = {"model": plan["model"], "prompt_version": plan["prompt_version"], "draft": copy.deepcopy(draft)}
        entries[context_sha256(context)] = {**payload, "source": plan["source"], "goal": context.goal,
                                            "previous_goal": context.previous_goal,
                                            "conditions": sorted({field.condition for field in context.fields if field.condition})}
        return copy.deepcopy(payload)

    count = len(plan["presets"])
    sequences = [[first, second] for first in range(count) for second in range(count) if first != second] or [[0]]
    origin, api_origin = f"http://127.0.0.1:{origin_port}", f"http://127.0.0.1:{api_port}"
    web = REPO / "apps" / "web"
    preserved = {name: (web / name).read_bytes() for name in ("next-env.d.ts", "tsconfig.json")}
    env = {**os.environ, "NEXT_PUBLIC_API_ORIGIN": api_origin, "CYTELLECT_NEXT_DIST_DIR": ".next-showcase",
           "NEXT_TELEMETRY_DISABLED": "1"}
    nextjs = start_next("dev", web, env, origin_port)
    reports = []
    route.request_draft = authored
    try:
        for sequence in sequences:
            data = work / "proposal-data"
            if data.exists():
                shutil.rmtree(data)
            shutil.copytree(seed_data, data, ignore=shutil.ignore_patterns("tmp"))
            app, settings, server, thread = serve(data, origin, fiji, api_port, worker=True,
                                                  proposal_model=plan["model"],
                                                  proposal_prompt_version=plan["prompt_version"],
                                                  proposal_url=PROPOSAL_URL, proposal_token="showcase-offline")
            try:
                config = {"origin": origin, "api": api_origin, "token": _owner_session(app, workspace_id),
                          "cookie": settings.cookie_name, "web": str(web),
                          "chromium": os.environ.get("CYTELLECT_CHROMIUM_EXECUTABLE", "/opt/pw-browsers/chromium"),
                          "instructions": [plan["presets"][index]["instruction"] for index in sequence],
                          "workspace": workspace_id}
                result = subprocess.run(["node", str(Path(__file__).with_name("proposals.mjs"))],
                                        input=json.dumps(config), text=True, cwd=work, capture_output=True,
                                        timeout=1800, env=browser_env())
                if result.returncode:
                    # The cause is at the start (a browser crash appends a long stack trace).
                    sys.stderr.write(result.stderr[:3000] + "\n…\n" + result.stderr[-1500:])
                    raise SystemExit("proposal walk failed")
                report = json.loads(result.stdout.strip().splitlines()[-1])
                if report.get("alerts") or not report.get("sent") or not all(item["answered"] for item in report["sent"]):
                    raise SystemExit("proposal walk did not adopt every authored preset")
                reports.append({"sequence": sequence, **report})
                log("proposals", sequence, report)
            finally:
                server.should_exit = True
                thread.join(10)
                app.state.store.engine.dispose()
    finally:
        route.request_draft = original
        os.killpg(nextjs.pid, 15)
        nextjs.wait(30)
        for name, content in preserved.items():
            (web / name).write_bytes(content)
        shutil.rmtree(web / ".next-showcase", ignore_errors=True)
    # Scenes add their entries to the same recording (contexts differ by workspace).
    path = work / "proposals.json"
    previous = json.loads(path.read_text())["entries"] if path.is_file() and not fresh else {}
    recorded = {"version": 1, "entries": dict(sorted({**previous, **entries}.items()))}
    path.write_text(json.dumps(recorded, ensure_ascii=False, indent=1) + "\n")
    return {"entries": len(entries), "walks": reports}


# ---------------------------------------------------------------------------
# 6. Visual QA (outside the checkout)
# ---------------------------------------------------------------------------

def overlays(data_dir: Path, qa: Path, fields: list[dict], limit: int | None = None) -> list[Path]:
    """Contours of every adopted/preview label mask over its defining channel."""
    import numpy as np
    from cytellect_api.db import Store, revisions
    from PIL import Image
    from skimage.segmentation import find_boundaries

    store = Store(data_dir)
    qa.mkdir(parents=True, exist_ok=True)
    names = {item["id"]: item["key"] for item in fields}
    written = []
    rows = [row for row in store.rows(revisions) if row["state"] == "succeeded" and row["result_dir"]
            and row["config"].get("analysis_kind") == "region-2d" and not row["config"].get("cohort_sources")]
    for row in rows:
        recipe = row["config"]["recipe"]
        for fid in row["config"]["field_ids"]:
            labels_path = store.safe_path(row["result_dir"], fid, "labels.npy")
            if not labels_path.is_file():
                continue
            labels = np.load(labels_path)
            channel = recipe.get("defining_channel_id")
            plane = np.load(store.safe_path("workspaces", row["workspace_id"], "fields", fid, f"channel-{channel}.npy"))
            low, high = np.percentile(plane, [1, 99.8])
            gray = np.uint8(np.clip((plane.astype(float) - low) / max(high - low, 1), 0, 1) * 255)
            rgb = np.stack([gray] * 3, axis=-1)
            rgb[find_boundaries(labels, mode="inner")] = (255, 200, 0)
            detector = recipe.get("detector", {}) or {}
            tag = "-".join(str(part) for part in (recipe.get("region_set_id"), detector.get("engine", recipe.get("source")),
                                                   detector.get("probability", ""), detector.get("nms", ""),
                                                   recipe.get("detection_max_side_px", ""), row["id"][:6]))
            path = qa / f"{names.get(fid, fid)}-{tag}.png"
            Image.fromarray(rgb).save(path)
            written.append(path)
    return written[:limit] if limit else written


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def uses_cellpose(manifest: dict) -> bool:
    """Whether the scenario or the grid runs Cellpose (NCL-positive nucleoli or cell ROI)."""
    plan = manifest.get("scenario", {})
    grid_plan = plan.get("grid", {})
    return bool((plan.get("nucleoli", True) and plan.get("nucleolar_marker")
                 and plan.get("nucleolar_definition", "ncl") == "ncl")
                or "cellpose-sam" in grid_plan or "cellpose-sam-ncl-parent" in grid_plan)


def browser_env() -> dict:
    """The environment for a Node/Chromium step. The in-process API points TMPDIR into its data
    directory; under a long work path Chromium's singleton socket path exceeds the UNIX limit."""
    return {**os.environ, "TMPDIR": "/tmp", "TEMP": "/tmp", "TMP": "/tmp"}


def scene_regions(manifest: dict) -> list[str]:
    return ["nuclei", "nucleoli", "nucleoplasm"] if manifest["scenario"].get("nucleoli", True) else ["nuclei"]


def positive_int(text: str) -> int:
    """An argument that must be 1 or more (no walks would record an empty tour and remove the published one)."""
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", type=Path, nargs="+",
                        help="dataset manifest JSON, one per demo scene; the first is the scene the demo opens")
    parser.add_argument("--work", type=Path, required=True, help="scratch directory outside the checkout")
    parser.add_argument("--cache", type=Path, required=True, help="download cache outside the checkout")
    parser.add_argument("--fiji", required=True, help="pinned Fiji installation (scripts/fiji_setup.py)")
    parser.add_argument("--out", type=Path, default=PUBLIC)
    parser.add_argument("--stages", default="prepare,scenario,grid,proposals,publish,snapshot,journal,qa")
    parser.add_argument("--journal-keep", default=None,
                        help="regular expression of journal walks kept from --journal-previous instead of recorded again")
    parser.add_argument("--journal-previous", type=Path, default=None,
                        help="snapshot directory holding the journal and files the kept walks come from")
    parser.add_argument("--detections-from", type=Path, default=None,
                        help="scenario, grid, proposals: replay the detections recorded in this seed.zip and never run a "
                             "detector (an unrecorded detection fails the build)")
    parser.add_argument("--nuclear-scale", choices=("nuclear-size/1.0.0", "nuclear-size/1.1.0"), default=None,
                        help="the automatic nuclear detection scale of new runs (default: the API's current one)")
    parser.add_argument("--journal-concurrency", type=positive_int, default=3,
                        help="journal: walks recorded at once (each page holds the in-browser API, about 3 GB)")
    parser.add_argument("--journal-hours", type=float, default=6,
                        help="journal: stop the walk after this many hours")
    parser.add_argument("--figures-reuse", action="store_true",
                        help="figures: keep the groups the previous run drew and draw only the rest")
    parser.add_argument("--figure-drawings", type=Path,
                        help="figures: update prose using an earlier snapshot's identical results/settings; keep drawing bytes")
    parser.add_argument("--web-port", type=int, default=3217)
    parser.add_argument("--api-port", type=int, default=8217)
    args = parser.parse_args(argv)
    work, cache = outside_checkout(args.work), outside_checkout(args.cache)
    manifests = []
    for path in args.manifest:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("schema") != "cytellect-showcase-dataset/1":
            raise SystemExit("unknown dataset manifest schema")
        manifests.append((path, manifest))
    if len({manifest["id"] for _, manifest in manifests}) != len(manifests):
        raise SystemExit("duplicate scene id")
    stages = set(args.stages.split(","))
    if args.nuclear_scale:
        # The demo keeps the scale its recorded detections were made with (2026-11-23, owner decision, #257): with the
        # same crops, every detection is then answered by its recording and no measured value changes.
        from cytellect_api import run_recipes

        run_recipes.NUCLEAR_SCALE_PROTOCOL = args.nuclear_scale
        log("nuclear detection scale", args.nuclear_scale)
    detector_stages = stages.intersection({"select", "scenario", "grid"}) or ("proposals" in stages and "reseed" not in stages)
    if detector_stages and any(uses_cellpose(manifest) for _, manifest in manifests):
        for name in ("CYTELLECT_CELLPOSE_PYTHON", "CYTELLECT_CELLPOSE_MODEL_DIR"):
            if not os.environ.get(name):
                raise SystemExit(f"{name} must name the pinned Cellpose runtime")
    work.mkdir(parents=True, exist_ok=True)
    state_path = work / "state.json"
    origin = f"http://127.0.0.1:{args.web_port}"
    from cytellect_showcase.detections import uninstall

    started = time.perf_counter()
    state: dict = json.loads(state_path.read_text()) if state_path.is_file() else {}
    scenes: dict = state.setdefault("scenes", {})
    save = lambda: state_path.write_text(json.dumps(state, indent=1))  # noqa: E731
    for index, (path, manifest) in enumerate(manifests):
        scene = scenes.setdefault(manifest["id"], {})
        if "select" in stages:
            manifest = select_fields(manifest, cache, work, args.fiji)
            path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            manifests[index] = (path, manifest)
            log("selected", [item["id"] for item in manifest["fields"]])
        if "prepare" in stages:
            prepared = prepare(manifest, cache, work / "prepared" / manifest["id"])
            scene["prepared"] = [{**item, "files": {key: str(value) for key, value in item["files"].items()}}
                                 for item in prepared]
            save()

    def prepared_of(manifest):
        return [{**item, "files": {key: Path(value) for key, value in item["files"].items()}}
                for item in scenes[manifest["id"]].get("prepared", [])]

    seed_data, recordings = work / "data", work / "recordings"
    if "scenario" in stages:
        for path in (seed_data, work / "grid-data"):
            if path.exists():
                shutil.rmtree(path)
        if args.detections_from is not None:
            restore_recordings(args.detections_from, recordings)
        recorder = replay_or_record(recordings, args.detections_from)
        owner = None
        # The first scene is created last: with no workspace named, the demo opens the newest one.
        for _, manifest in reversed(manifests):
            api = open_api(seed_data, origin, args.fiji, owner)
            result = scenario(api, manifest, prepared_of(manifest))
            result.pop("space")
            owner = result["owner"]
            scenes[manifest["id"]]["scenario"] = result
            api.client.close()
        uninstall()
        state["recorded_calls"] = recorder.calls if recorder is not None else "replayed"
        save()
    if "grid" in stages:
        grid_data = work / "grid-data"
        if grid_data.exists():
            shutil.rmtree(grid_data)
        shutil.copytree(seed_data, grid_data, ignore=shutil.ignore_patterns("tmp"))
        replay_or_record(recordings, args.detections_from)
        for _, manifest in manifests:
            scenario_state = scenes[manifest["id"]]["scenario"]
            api = open_api(grid_data, origin, args.fiji, scenario_state["owner"])
            wid = scenario_state["workspace_id"]
            space = Workspace(api, wid, scenario_state["fields"], api.get(f"/v1/workspaces/{wid}/analysis-spec"),
                              api.get(f"/v1/workspaces/{wid}/channel-assignments")["version"])
            saved_spec = space.spec["spec"]
            space.settings = saved_spec["settings"]
            space.processing = saved_spec["processing"]
            space.experiment = saved_spec.get("experiment")
            scenes[manifest["id"]]["grid"] = grid(api, manifest, {"space": space})
            api.client.close()
            save()
        uninstall()
    if "reseed" in stages:
        if args.figure_drawings is not None:
            from .figure_text import preserve_seed

            original = args.figure_drawings.parent
            state["seed"] = preserve_seed(original / "seed.zip", args.out / "seed.zip")
            # A seed kept through several prose updates still comes from the commit that first recorded it.
            earlier = json.loads((original / "manifest.json").read_text(encoding="utf-8"))
            state["seed_science_from_commit"] = earlier.get("seed_science_from_commit") or earlier.get("generated_from_commit")
        reseed(args.out, work, manifests, state)
        save()
    if "proposals" in stages:
        if "reseed" in stages:
            from cytellect_showcase.detections import install_replay
            install_replay(recordings)  # A presentation update must never launch a detector.
        else:
            replay_or_record(recordings, args.detections_from)
        fresh = True
        for _, manifest in manifests:
            if not manifest["scenario"].get("proposals"):
                continue
            scenes[manifest["id"]]["proposals"] = record_proposals(
                manifest, seed_data, work, args.web_port, args.api_port, args.fiji,
                scenes[manifest["id"]]["scenario"]["workspace_id"], fresh=fresh)
            fresh = False
            save()
        uninstall()
    if "publish" in stages:
        publish(args, manifests, state, seed_data, recordings, started)
    if "examples" in stages:
        state["examples"] = examples(seed_data, recordings, work, args.out, args.fiji, manifests, state)
        save()
        write_manifest(args, manifests, state)
    if "refigure" in stages:
        first = scenes[manifests[0][1]["id"]]["scenario"]
        state["refigure"] = refigure(seed_data, args.out, args.fiji, first["owner"])
        save()
    if "snapshot" in stages:
        for index, (_, manifest) in enumerate(manifests):
            scenario_state = scenes[manifest["id"]]["scenario"]
            scenes[manifest["id"]]["snapshot"] = snapshot(
                seed_data, work, args.web_port, args.api_port, args.fiji, args.out, scenario_state["fields"],
                scenario_state["workspace_id"], scene_regions(manifest), fresh=index == 0, opening=index == 0)
            save()
        write_manifest(args, manifests, state)
    if "journal" in stages:
        state["journal"] = journal(work, args.web_port, args.out, [
            {"id": manifest["id"] if len(manifests) > 1 else "", "workspace": scenes[manifest["id"]]["scenario"]["workspace_id"],
             "regions": scene_regions(manifest),
             "examples": len((manifest["scenario"].get("proposals") or {}).get("presets", [])),
             "rank": rank_examples(manifest),
             "gateChannels": manifest["scenario"].get("gate_channels", []),
             "scope": journal_scope(manifest), "story": story_metrics(manifest)} for _, manifest in manifests],
            keep=args.journal_keep, previous=args.journal_previous, hours=args.journal_hours,
            concurrency=args.journal_concurrency)
        save()
        write_manifest(args, manifests, state)
    if "figures" in stages:
        first = scenes[manifests[0][1]["id"]]["scenario"]
        state["figures"] = figures(seed_data, work, args.out, args.fiji, first["owner"], reuse=args.figures_reuse,
                                   drawings=args.figure_drawings)
        save()
        write_manifest(args, manifests, state)
    if "manifest" in stages:
        write_manifest(args, manifests, state)
    if "qa" in stages:
        for _, manifest in manifests:
            written = overlays(work / "grid-data" if (work / "grid-data").exists() else seed_data,
                               work / "qa" / manifest["id"], scenes[manifest["id"]]["scenario"]["fields"])
            log("qa overlays", manifest["id"], len(written))
    log("done", round(time.perf_counter() - started, 1), "s")


def restore_recordings(seed: Path, recordings: Path) -> None:
    """The detector recordings of a published seed (``recordings/`` in ``seed.zip``) become the working ones."""
    if recordings.exists():
        shutil.rmtree(recordings)
    recordings.mkdir(parents=True)
    with zipfile.ZipFile(seed) as archive:
        for member in archive.infolist():
            name = member.filename
            if member.is_dir() or not name.startswith("recordings/") or name.startswith("/") or ".." in Path(name).parts:
                continue
            target = recordings / name.removeprefix("recordings/")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("wb") as destination:
                shutil.copyfileobj(source, destination)
    log("restored detector recordings", len(json.loads((recordings / "index.json").read_text())["entries"]))


def replay_or_record(recordings: Path, detections_from: Path | None):
    """With recorded detections only, every detector call is answered by its recording and an unrecorded one fails
    (``showcase_detection_not_recorded``); otherwise calls run and are recorded (a recorded key is reused)."""
    from cytellect_showcase.detections import install_recorder, install_replay

    if detections_from is not None:
        install_replay(recordings)
        return None
    return install_recorder(recordings, reuse=True)


SNAPSHOT_EXTENSIONS = {"application/json": ".json", "image/png": ".png", "image/svg+xml": ".svg", "text/csv": ".csv",
                       "application/pdf": ".pdf", "application/zip": ".zip"}


def refigure(seed_data: Path, out: Path, fiji: str, owner: str) -> dict:
    """Replace the snapshot's recorded statistics results and figure files (stage ``refigure``).

    For a change of figures only: every recorded ``GET /v1/jobs/<id>/result`` and ``…/files/…`` of a
    saved statistics or figure job is asked again from the published seed (``publish`` drew its figures
    anew), and each saved figure's legend draft is added. Images, outlines, tables and every other
    recorded answer stay as they were.
    """
    import re

    api = open_api(seed_data, "http://127.0.0.1", fiji, owner)
    target = out / "snapshot"
    path = target / "index.json"
    index = json.loads(path.read_text())
    entries = index["entries"]
    pattern = re.compile(r"^GET (/v1/jobs/[^/?]+/(?:result|files/[^?]+))$")

    def record(key: str, route: str) -> bool:
        response = api.client.get(route)
        if response.status_code != 200:
            return False
        kind = response.headers.get("content-type", "").split(";")[0].strip()
        body = response.content
        name = f"{hashlib.sha256(body).hexdigest()[:24]}{SNAPSHOT_EXTENSIONS.get(kind, '.bin')}"
        (target / name).write_bytes(body)
        entries[key] = {"status": 200, "headers": [["content-type", response.headers["content-type"]]], "file": name}
        return True

    replaced = added = 0
    figures = set()
    for key in sorted(entries):
        match = pattern.match(key)
        if not match or match.group(1).endswith(".zip"):
            continue
        replaced += record(key, match.group(1))
        if match.group(1).endswith("/files/figure.svg"):
            figures.add(match.group(1).removesuffix("/files/figure.svg"))
    for job in sorted(figures):
        key = f"GET {job}/files/figure-legend.md"
        if key not in entries:
            added += record(key, f"{job}/files/figure-legend.md")
    path.write_text(json.dumps(index, indent=1) + "\n")
    api.client.close()
    log("refigured the snapshot", replaced, "answers replaced,", added, "legend drafts added")
    return {"replaced": replaced, "legends": added}


def figures(seed_data: Path, work: Path, out: Path, fiji: str, owner: str, reuse: bool = False,
            drawings: Path | None = None) -> dict:
    """Draw the demo's figures from its recorded results (stage ``figures``, ``figure_catalog.py``).

    For a change of the renderer or of the figure controls: the tour is not recorded again; its
    results are drawn anew through the production API on a copy of the published seed, and the
    figures it answered with are replaced by ``snapshot/figures.json``. ``reuse`` keeps the groups the
    drawing processes of the previous run wrote (``figures-scratch``) and draws only the rest."""
    from . import figure_catalog

    workers = max(1, min(4, (os.cpu_count() or 2) - 1))
    data, scratch = work / "figures-data", work / "figures-scratch"
    copies = [work / f"figures-data-{index}" for index in range(workers)]
    parts = [scratch / f"shard-{index}" / f"part-{index}.json" for index in range(workers)]
    reuse = drawings is None and reuse and all(part.is_file() for part in parts)
    for path in (data, *([] if reuse else [scratch, *copies])):
        shutil.rmtree(path, ignore_errors=True)
    scratch.mkdir(parents=True, exist_ok=True)
    # The groups of results are drawn in several processes, each on its own copy of the seed;
    # this process then writes the catalogue from their parts.
    processes = []
    for index, copy_dir in enumerate([] if reuse or drawings is not None else copies):
        shutil.copytree(seed_data, copy_dir, ignore=shutil.ignore_patterns("tmp"))
        (scratch / f"shard-{index}").mkdir()
        processes.append(subprocess.Popen(
            [sys.executable, "-m", "cytellect_showcase.figure_catalog", str(copy_dir), str(out / "snapshot"),
             str(scratch / f"shard-{index}"), fiji, owner, str(index), str(workers)], cwd=REPO))
    failed = [process.args for process in processes if process.wait()]
    if failed:
        raise SystemExit(f"figures: {len(failed)} drawing process(es) failed")
    shutil.copytree(seed_data, data, ignore=shutil.ignore_patterns("tmp"))
    api = open_api(data, "http://127.0.0.1", fiji, owner)
    try:
        report = figure_catalog.build(api, out / "snapshot", scratch, parts=parts if drawings is None else None,
                                      drawings=drawings)
    finally:
        api.client.close()
    target = out / "snapshot"
    named = {entry["file"] for entry in json.loads((target / "index.json").read_text())["entries"].values() if entry.get("file")}
    named |= {entry["file"] for entry in read_journal(target)["entries"] if entry.get("file")}
    named |= set(part_names(target))
    catalog = json.loads((target / "figures.json").read_text())
    for group in catalog["groups"].values():
        for item in [group["opening"], *group["figures"]]:
            named |= set(item["files"].values())
    named |= {name for package in catalog["packages"] for name in package["files"].values()}
    named |= {name for saved in catalog.get("saved", {}).values() for name in saved["files"].values()}
    removed = 0
    for path in target.iterdir():
        if path.name not in named and path.name not in SNAPSHOT_KEEP | {"figures.json"}:
            path.unlink()
            removed += 1
    log("figures", json.dumps(report), "unreferenced files removed", removed)
    return {**report, "files_removed": removed}


def reseed(out: Path, work: Path, manifests: list, state: dict) -> None:
    """Start ``publish`` from the published demo instead of new detections (stage ``reseed``).

    For a change of presentation only (figures, screens): the database, files and detector recordings
    of ``out/seed.zip`` become the working data, and each scene's workspace, owner and fields come
    from the published ``manifest.json``. No image is downloaded and no detector runs; ``publish``
    then recomputes the saved statistics and figures in the in-browser runtime as usual.
    """
    from .seed import restore

    data, recordings = work / "data", work / "recordings"
    for path in (data, recordings, work / "grid-data"):
        if path.exists():
            shutil.rmtree(path)
    data.mkdir(parents=True)
    recordings.mkdir(parents=True)
    showcase: dict = {}
    with zipfile.ZipFile(out / "seed.zip") as archive:
        for member in archive.infolist():
            name = member.filename
            if member.is_dir() or name.startswith("/") or ".." in Path(name).parts:
                continue
            if name == "proposals.json":
                (work / "proposals.json").write_bytes(archive.read(member))
                continue
            if name == "showcase.json":
                showcase = json.loads(archive.read(member))
                continue
            target = data / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("wb") as destination:
                shutil.copyfileobj(source, destination)
    # The seed's description lists the files it omits; restoring reads it from the data directory.
    description = data / "showcase.json"
    description.write_text(json.dumps(showcase), encoding="utf-8")
    restored = restore(data)
    description.unlink()
    # The seed keeps the detector recordings beside the data; the build keeps them apart.
    shutil.rmtree(recordings)
    shutil.move(str(data / "recordings"), str(recordings))
    log("restored omitted seed files", restored)
    published = json.loads((out / "manifest.json").read_text())
    records = {scene["id"]: scene for scene in published["scenes"]}
    scenes = state.setdefault("scenes", {})
    for _, manifest in manifests:
        record = records[manifest["id"]]
        scene = scenes.setdefault(manifest["id"], {})
        scene["prepared"] = [{**item, "files": {}} for item in record["fields"]]
        scene["scenario"] = {"workspace_id": record["workspace_id"], "owner": showcase["owner"],
                             "fields": [item["id"] for item in record["fields"]], **record.get("scenario", {})}
        if record.get("grid", {}).get("options"):
            scene["grid"] = record["grid"]
        if record.get("proposals"):
            scene["proposals"] = {"entries": record["proposals"].get("recorded_contexts", 0)}
    state["reseeded_from"] = {"generated_from_commit": published.get("generated_from_commit"),
                              "seed": published.get("seed")}
    log("reseeded from the published demo", len(manifests), "scenes")


def journal_scope(manifest: dict) -> str:
    """``full`` records every operation the screen offers; ``story`` only what tells the scene (journal.mjs)."""
    scope = manifest["scenario"].get("journal", "full")
    if scope not in ("full", "story"):
        raise SystemExit(f"unknown journal scope: {scope}")
    return scope


def story_metrics(manifest: dict) -> list[dict]:
    """The region and metric of the opening analyses and the companions, whose statistics a story scene records."""
    plan = manifest["scenario"]
    items = list((plan.get("statistics") or {}).values()) + list(plan.get("companions") or [])
    seen, story = set(), []
    for item in items:
        key = (item["target"], item["metric"])
        if key not in seen:
            seen.add(key)
            story.append({"region": item["target"], "metric": item["metric"]})
    return story


def opening_channel(manifest: dict) -> dict:
    """The channel the opening analysis measures, so the images open on it (none for a channel-free metric)."""
    plan = manifest["scenario"]
    channel = (plan.get("statistics", {}).get(plan.get("opening", "distribution")) or {}).get("channel")
    return {"channel": channel} if channel and plan.get("final_target") else {}


def opening_request(manifest: dict) -> dict:
    """The measure the opening comparison reads, which the images show on every nucleus until a visitor asks for
    another (#317 B6, plan §13.3 D1). Display only: the web keeps it only where it is a measure a result can have."""
    plan = manifest["scenario"]
    item = plan.get("statistics", {}).get(plan.get("opening", "distribution")) or {}
    if not item.get("metric") or not item.get("target"):
        return {}
    return {"requested": {"metric": item["metric"], "region": item["target"], "channel": item.get("channel")}}


def scene_note(manifest: dict, scene: dict, examples: list[dict]) -> dict:
    """What the demo shows about one scene's public images (snapshot/scenes.json, dataset.json)."""
    dataset = manifest.get("dataset", {})
    return {"version": 1, "id": manifest["id"], "label": manifest.get("scene_label") or manifest.get("workspace_title"),
            "workspaceId": scene["scenario"]["workspace_id"],
            "title": dataset.get("name"), "attribution": dataset.get("attribution"),
            "licence": dataset.get("license"), "licenceUrl": dataset.get("license_url"),
            "sourceUrl": dataset.get("source"), "doi": dataset.get("doi"), "citation": dataset.get("citation"),
            "description": dataset.get("scope"), "modifications": dataset.get("modifications"),
            "caveats": dataset.get("caveats", []), "reportedChange": dataset.get("reported_change"), "explainer": dataset.get("explainer"),
            "regions": scene_regions(manifest), "target": manifest["scenario"].get("final_target", "nuclei"),
            "gateChannels": manifest["scenario"].get("gate_channels", []),
            **opening_channel(manifest), **opening_request(manifest), "examples": examples, "assistantScope": manifest.get("assistant_scope"),
            "fields": [{"field": f"視野 {index + 1}", "source_file": item["id"], **item["metadata"]}
                       for index, item in enumerate(scene.get("prepared", []))]}


def seed_description(manifests: list, scenes: dict) -> dict:
    """What the seed says of itself (`showcase.json`): the scene the demo opens, its owner and every scene."""
    first = scenes[manifests[0][1]["id"]]["scenario"]
    return {"version": 1, "workspace_id": first["workspace_id"], "owner": first["owner"],
            "dataset": manifests[0][1]["id"],
            "scenes": [scenes[manifest["id"]]["scenario"]["workspace_id"] for _, manifest in manifests],
            "retention_seconds": RETENTION_SECONDS}


def publish(args, manifests: list, state: dict, seed_data: Path, recordings: Path, started: float) -> None:
    out = args.out
    (out / "snapshot").mkdir(parents=True, exist_ok=True)
    scenes = state["scenes"]
    # Python-only nucleolar definitions run in the browser and need no recording; they are
    # listed without adjustable fields (docs/showcase.md: unlisted fields stay fixed).
    options: dict = {}
    for _, manifest in manifests:
        nucleolar_defaults: dict = ({"cytellect-nucleolar-v2": {}, "cytellect-ncl-objects": {}}
                              if manifest["scenario"].get("nucleoli", True) else {})
        for source in (manifest["scenario"].get("python_options", nucleolar_defaults),
                       scenes[manifest["id"]].get("grid", {}).get("options", {})):
            for engine, fields in source.items():
                merged = options.setdefault(engine, {})
                for key, values in fields.items():
                    merged[key] = sorted(set(merged.get(key, [])) | set(values), key=lambda value: (value is None, value))
    (out / "snapshot" / "recorded-options.json").write_text(json.dumps(options, sort_keys=True, indent=1) + "\n")
    recorded = args.work / "proposals.json"
    proposals: dict = json.loads(recorded.read_text()) if recorded.is_file() else {}
    notes = []
    for _, manifest in manifests:
        recorded_scene = proposals and "proposals" in scenes[manifest["id"]]
        examples = ([{"label": item["label"], "instruction": item["instruction"]}
                     for item in manifest["scenario"]["proposals"]["presets"]] if recorded_scene else [])
        note = scene_note(manifest, scenes[manifest["id"]], examples)
        notes.append(note)
    # The scene the demo opens keeps the single-scene files the page reads first.
    (out / "snapshot" / "proposal-examples.json").write_text(json.dumps(notes[0]["examples"], ensure_ascii=False, indent=1) + "\n")
    (out / "snapshot" / "dataset.json").write_text(json.dumps(notes[0], ensure_ascii=False, indent=1) + "\n")
    (out / "snapshot" / "scenes.json").write_text(json.dumps({"version": 1, "scenes": notes}, ensure_ascii=False, indent=1) + "\n")
    showcase = seed_description(manifests, scenes)
    state["seed"] = export_seed(seed_data, recordings, proposals, showcase, out / "seed.zip")
    # A visitor's publication package recomputes these in the browser and requires them unchanged.
    state["rederive"] = rederive_in_browser(out / "seed.zip", seed_data, args.work)
    log("rederived in the browser runtime", state["rederive"])
    state["seed"] = export_seed(seed_data, recordings, proposals, showcase, out / "seed.zip")
    (args.work / "state.json").write_text(json.dumps(state, indent=1))
    write_manifest(args, manifests, state)


# The stages that build the workspace from the images again. ``snapshot`` and ``journal`` alone record the walks
# on a seed that ``reseed`` brought back, so its earlier derived updates (the examples) still apply.
RECORDED_ANEW = frozenset({"prepare", "scenario"})


def generation_provenance(previous: dict, stages: set[str], commit: str) -> dict:
    """A derived-only update does not claim to have recorded the initial workspace and its walks."""
    record: dict = {"generated_from_commit": commit}
    if previous.get("generated_from_commit") and not stages.intersection({"prepare", "scenario", "publish", "snapshot", "journal"}):
        record["generated_from_commit"] = previous["generated_from_commit"]
    # A workspace recorded anew holds none of the earlier derived updates.
    updates = {**({} if stages.intersection(RECORDED_ANEW) else previous.get("derived_updates", {})),
               **{stage: commit for stage in sorted(stages.intersection({"examples", "figures", "refigure"}))}}
    if updates:
        record["derived_updates"] = updates
    return record


def write_manifest(args, manifests: list, state: dict) -> None:
    out = args.out
    files = {}
    for path in sorted(out.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            files[path.relative_to(out).as_posix()] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    scenes = state.get("scenes", {})

    def scene_record(manifest):
        scene = scenes.get(manifest["id"], {})
        scenario_state = scene.get("scenario", {})
        return {
            "id": manifest["id"],
            "dataset": {key: manifest.get("dataset", {}).get(key) for key in (
                "name", "source", "doi", "license", "license_quoted", "license_url", "attribution", "citation", "scope",
                "modifications", "caveats", "reported_change", "explainer")},
            "derivation_rule": manifest.get("derivation_rule"),
            "derivation_amendment": manifest.get("derivation_amendment"),
            "selection": {key: value for key, value in manifest.get("selection", {}).items()
                          if key not in ("cells", "checksums")},
            "scenario_notes": {key: manifest.get("scenario", {}).get(key) for key in (
                "unit_definition", "pairing_basis", "design_note", "statistics", "statistics_planned",
                "statistics_amendment", "grid_notes", "fragment_review", "comparison_plan", "opening",
                "final_target", "companions", "direction_checks", "presentation_amendment", "discussion_example")},
            "experiment": manifest.get("experiment"),
            "proposals": ({**{key: manifest["scenario"]["proposals"].get(key) for key in ("model", "prompt_version", "source", "note")},
                           "presets": [item["instruction"] for item in manifest["scenario"]["proposals"]["presets"]],
                           "recorded_contexts": scene.get("proposals", {}).get("entries", 0)}
                          if manifest.get("scenario", {}).get("proposals") else None),
            "sources": {key: {name: value.get(name) for name in ("url", "md5", "sha256", "bytes", "member", "member_sha256")}
                        for key, value in manifest["sources"].items()},
            "fields": [{"id": item["id"], "metadata": item["metadata"], "derivation": item["derivation"]}
                       for item in scene.get("prepared", [])],
            "workspace_id": scenario_state.get("workspace_id"),
            "scenario": {key: scenario_state.get(key) for key in ("timings", "statistics", "renders", "fragment_review")},
            "grid": {"options": scene.get("grid", {}).get("options"), "timings": scene.get("grid", {}).get("timings")},
        }
    previous = out / "manifest.json"
    published = json.loads(previous.read_text()) if previous.is_file() else {}
    stages = set(args.stages.split(","))
    derived_only = bool(published.get("generated_from_commit")) and not stages.intersection(
        {"prepare", "scenario", "publish", "snapshot", "journal"})
    current_runtime = runtime_versions(args.fiji)
    record = {
        "schema": "cytellect-showcase-manifest/2",
        "scenes": [scene_record(manifest) for _, manifest in manifests],
        "seed": state.get("seed"),
        **({"seed_science_from_commit": state["seed_science_from_commit"]}
           if state.get("seed_science_from_commit") else {}),
        **generation_provenance(published, set(args.stages.split(",")), git_commit()),
        "runtime": published.get("runtime") if derived_only else current_runtime,
        "journal": state.get("journal") or (published.get("journal") if derived_only else None),
        "detections_recorded": len(json.loads((args.work / "recordings" / "index.json").read_text())["entries"])
        if (args.work / "recordings" / "index.json").is_file() else 0,
        "files": files,
        "limitations": "Public example images; numbers illustrate the software and do not establish scientific "
                       "validity for any laboratory's images.",
    }
    environments = {} if stages.intersection(RECORDED_ANEW) else dict(published.get("derived_update_environments", {}))
    environments.update({stage: current_runtime for stage in sorted(stages.intersection({"examples", "figures", "refigure"}))})
    if environments:
        record["derived_update_environments"] = environments
    if previous.is_file():
        # Written by scripts/build_showcase_runtime.py for the runtime/ files.
        commit = json.loads(previous.read_text()).get("runtime_generated_from_commit")
        if commit:
            record["runtime_generated_from_commit"] = commit
    (out / "manifest.json").write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    if out.resolve() == PUBLIC.resolve():
        register_public_files(out, [manifest for _, manifest in manifests])


SENSITIVE = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".webp", ".pdf", ".zip", ".npy", ".npz", ".sqlite", ".db"}


def register_public_files(out: Path, manifests: list[dict]) -> None:
    """Allowlist entries (source, licence, SHA-256) for scripts/check_public_tree.py."""
    registry = REPO / "fixtures" / "public" / "allowlist.json"
    allowed = json.loads(registry.read_text(encoding="utf-8"))
    prefix = out.resolve().relative_to(REPO).as_posix() + "/"
    # runtime/ belongs to scripts/build_showcase_runtime.py, which registers its own files.
    allowed = {key: value for key, value in allowed.items()
               if not key.startswith(prefix) or key.startswith(prefix + "runtime/")}
    sources = sorted({manifest["dataset"]["source"] for manifest in manifests})
    licences = sorted({manifest["dataset"]["license"] for manifest in manifests})
    for path in sorted(out.rglob("*")):
        if path.is_file() and path.suffix.lower() in SENSITIVE and path.relative_to(out).parts[0] != "runtime":
            allowed[prefix + path.relative_to(out).as_posix()] = {
                "sha256": sha256_file(path), "source": " ; ".join(sources), "license": " ; ".join(licences),
                "note": "Cytellect showcase output derived from the public dataset; see apps/web/public/showcase/manifest.json"}
    registry.write_text(json.dumps(allowed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
