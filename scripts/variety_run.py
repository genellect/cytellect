"""Takes the images of the list through the product as a researcher does, from choosing the files to the saved figure, and compares
what it says of them with another reader and with numpy (scripts/variety.py run, docs/varied-images.md).

For each image a new analysis: its files are sent and read by the import that the screens use, one field is outlined by hand (two
rectangles) and measured, its nuclei are detected where the product knows or asks which colour shows them, and a figure and the ZIP
of the analysis are saved. A failure is a result: it is recorded with its kind, and the next image follows. Whether the detected
outlines fit is not judged here: people see them on the sheets (`outlines-*.jpg`).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import tifffile
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
AXES = {"target": "対象と染色", "mode": "撮り方", "file": "ファイル", "look": "写り"}
ANSWERS = {"automatic": "自動で検出", "outline": "囲んで測定", "part": "一部を使用", "aside": "脇に置いた", "refused": "断った", "absent": "動かしていない"}
# What can go wrong, in words, and the work that repairs it (docs/drafts/cloud-migration/units-images.md, open-any-image/plan.md).
FAILURES = {
    "stopped": ("途中で止まった", "原因による"),
    "refused": ("画像を取り出せない", "R2"),
    "unreasoned": ("断った理由か、次にすることの文がない", "R4"),
    "vanished": ("選んだファイルのことが、どこにも出ない", "R2"),
    "apart": ("1 つの視野の色が、別々の視野になる", "F8"),
    "colours": ("色が、知らせずに落ちる", "R2"),
    "z": ("Z が、知らせずに落ちる", "R2"),
    "t": ("時刻が、知らせずに落ちる", "R2"),
    "choice": ("Z か時刻を選び直せない", "R4"),
    "shape": ("縦横の画素数が違う", "R2"),
    "values": ("測った値が、元の画素から計算した値と違う", "R2"),
    "names": ("ファイルにある色の名前が出ない", "R2"),
    "size": ("画素の大きさが、ファイルの記録と違う", "R2"),
    "bits": ("検出器のビット数の記録が落ちる", "R2"),
    "saturation": ("飽和した画素の割合が違う", "F9"),
    "aside": ("領域の番号の画像を、測る画像として扱う", "R2"),
    "nuclear_colour": ("核の色を取り違える", "F8"),
    "detection": ("核の検出が失敗する", "F7"),
    "no_nuclei": ("核があるのに 0 個", "F7"),
    "nuclei_in_nothing": ("核のない視野で、核を検出する", "F7"),
    "figure": ("図か保存ができない", "J6"),
}
FEWEST_FREE = 1024**3  # bytes on the disk: below it no further image is begun
JOB_SECONDS = 1800
SHEET = 12  # images on a sheet of outlines


class Broken(Exception):
    """The way of an image ends here; what was found before stays."""

    def __init__(self, kind: str, said: str):
        super().__init__(said)
        self.kind = kind


# --- another reader ------------------------------------------------------------------------------------------------------

def of_ome(record: str) -> tuple[dict[str, int], str, list[str | None]]:
    """The sizes, the order and the names of the colours of the first picture of an OME record, in the older ways to write it, too."""
    pixels = re.search(r"<(?:\w+:)?Pixels\b[^>]*>", record)
    said = dict(re.findall(r'(\w+)="([^"]*)"', pixels[0])) if pixels else {}
    names = [dict(re.findall(r'(\w+)="([^"]*)"', node)).get("Name") for node in re.findall(r"<(?:\w+:)?(?:Logical)?Channel\b([^>]*)", record)]
    sizes = {axis: int(said.get(f"Size{axis}", 1)) for axis in "CZT"}
    return sizes, said.get("DimensionOrder", "XYCZT")[2:], names[:sizes["C"]] if len(names) >= sizes["C"] else []


def of_tiff(path: Path, image: dict, picture: int):
    with tifffile.TiffFile(path, _multifile=False) as file:
        series = file.series[:1] if file.is_lsm else file.series  # the second one of an LSM is its small picture
        if file.is_stk and series[0].ndim == 3 and max(image["channels"], image["z"], image["t"]) == 1:  # a plane for each place of a plate
            return series[0].asarray()[picture][None, None, None], [], series[0].shape[0]
        if series:
            pixels, axes, names = series[picture].asarray(), series[picture].axes.replace("S", "C"), list[Any]()
        else:  # the record names other files: the planes that are in this one
            pixels, axes, names = np.stack([page.asarray() for page in file.pages]), "IYX", []
        if file.is_ome and file.ome_metadata:
            sizes, order, names = of_ome(file.ome_metadata)
            if math.prod(sizes.values()) == math.prod(pixels.shape[:-2]) and pixels.ndim > 2 and axes[-2:] == "YX":
                pixels, axes = pixels.reshape(*(sizes[axis] for axis in reversed(order)), *pixels.shape[-2:]), order[::-1] + "YX"
        elif file.is_lsm:
            names = ((file.lsm_metadata or {}).get("ChannelColors") or {}).get("ColorNames") or []
        elif file.is_stk:
            names = [str((file.stk_metadata or {}).get("Name") or "")]
    counts = {"C": image["channels"], "Z": image["z"], "T": image["t"]}
    if "I" in axes and pixels.shape[0] == math.prod(counts.values()) not in counts.values():
        # The record that says their order lies in another file. The usual order is taken: other values than the product's would show it.
        pixels, axes = pixels.reshape(counts["T"], counts["Z"], counts["C"], *pixels.shape[1:]), "TZCYX"
    for at, axis in enumerate(axes):
        if axis not in "CZTYX":  # nobody says what these planes are: the list does
            axes = axes[:at] + next((name for name, count in counts.items() if name not in axes and count == pixels.shape[at]), "Z") + axes[at + 1:]
    return arranged(pixels, axes), names, max(1, len(series))


def arranged(pixels: np.ndarray, axes: str) -> np.ndarray:
    """The pixels along C, Z, T, Y and X."""
    for axis in "CZT":
        if axis not in axes:
            pixels, axes = pixels[None], axis + axes
    return pixels.transpose([axes.index(axis) for axis in "CZTYX"])


def of_picture(path: Path, image: dict, picture: int):
    """PNG, JPEG and their like, with Pillow. An opacity that is the same everywhere is no colour."""
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(path) as file:
        pixels = np.asarray(file)
    pixels = pixels[..., None] if pixels.ndim == 2 else pixels
    if pixels.shape[2] in (2, 4) and np.ptp(pixels[..., -1]) == 0:
        pixels = pixels[..., :-1]
    return arranged(pixels, "YXC"), [], 1


def of_nd2(path: Path, image: dict, picture: int):
    import nd2  # uv run --with nd2 --with h5py

    with nd2.ND2File(path) as file:
        sizes = dict(file.sizes)
        pixels = file.asarray()
        names = [one.channel.name for one in file.metadata.channels or []]
    places = sizes.get("P", 1)
    if "P" in sizes:
        pixels = pixels.take(picture, axis=list(sizes).index("P"))
    return arranged(pixels, "".join(sizes).replace("P", "")), names, places


def of_ims(path: Path, image: dict, picture: int):
    import h5py

    with h5py.File(path) as file:
        times = file["DataSet/ResolutionLevel 0"]
        colours = len(times["TimePoint 0"])
        # The blocks of the file can be larger than the image: the list says how large that is.
        pixels = np.stack([np.stack([times[f"TimePoint {t}/Channel {c}/Data"][:image["z"], :image["height"], :image["width"]] for t in range(len(times))], axis=1)
                           for c in range(colours)])
        names = [b"".join(file[f"DataSetInfo/Channel {c}"].attrs["Name"].tolist()).decode("latin-1") for c in range(colours)]
    return pixels, names, 1


def of_dv(path: Path, image: dict, picture: int):
    """DeltaVision: a head of 1,024 bytes and its extension, then the planes, whose first row is the lowest one."""
    head = path.read_bytes()[:1024]
    order = "<" if np.frombuffer(head, "<i2", 1, 96)[0] == -16224 else ">"
    x, y, planes, mode = np.frombuffer(head, order + "i4", 4)
    times, turn = np.frombuffer(head, order + "i2", 2, 180)
    colours = int(np.frombuffer(head, order + "i2", 1, 196)[0])
    kind = {0: "u1", 1: "i2", 2: "f4", 6: "u2"}[int(mode)]
    pixels = np.fromfile(path, order + kind, x * y * planes, offset=1024 + int(np.frombuffer(head, order + "i4", 1, 92)[0]))
    heights = int(planes // (times * colours))
    shape = {0: ("CTZYX", (colours, times, heights)), 1: ("TZCYX", (times, heights, colours)), 2: ("TCZYX", (times, colours, heights))}[int(turn)]
    return arranged(pixels.reshape(*shape[1], y, x)[..., ::-1, :], shape[0]), [], 1


def of_bio_formats(path: Path, image: dict, picture: int):
    fiji = Path(os.environ.get("CYTELLECT_FIJI_EXECUTABLE") or "/nowhere")
    fiji = fiji if fiji.is_dir() else fiji.parent
    java = next(iter(sorted((fiji / "java").glob("**/bin/java*"))), None)
    if java is None:
        raise ImportError("Fiji")
    with tempfile.TemporaryDirectory(prefix="variety-") as folder:
        record, planes = Path(folder) / "record.xml", Path(folder) / "planes.raw"
        done = subprocess.run([str(java), "-Djava.awt.headless=true", "-cp", str(fiji / "jars/*"), str(ROOT / "scripts/variety_planes.java"), str(path), str(picture),
                               str(record), str(planes)], capture_output=True, text=True, encoding="utf-8", timeout=600)
        if done.returncode:
            raise ValueError(f"Bio-Formats: {done.stderr[-200:]}")
        said = json.loads(done.stdout.splitlines()[-1])
        kind = np.dtype({"float": "f4", "double": "f8"}.get(said["type"]) or said["type"]).newbyteorder("<" if said["little"] else ">")
        text = record.read_text(encoding="utf-8")
        own = re.split(r"(?=<Image[ >])", text)[1:][picture]
        return np.fromfile(planes, kind).reshape([said[axis] for axis in "CZTYX"]), of_ome(own)[2], said["pictures"]


def other_reader(path: Path) -> tuple[str, Callable]:
    """Who reads a file here, by what it begins with. None of them is the product's own code."""
    with path.open("rb") as file:
        head = file.read(8)
    if head[:4] in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+") and path.suffix.lower() != ".vsi":
        return "tifffile", of_tiff
    if head[:4] == b"\x89PNG" or head[:2] in (b"\xff\xd8", b"BM"):
        return "Pillow", of_picture
    return {".nd2": ("nd2", of_nd2), ".ims": ("h5py", of_ims), ".dv": ("numpy", of_dv)}.get(path.suffix.lower(), ("Bio-Formats", of_bio_formats))


# --- the product ---------------------------------------------------------------------------------------------------------

def screen(**asked) -> dict:
    """What the screen decides by itself, by the product's own source (apps/web/scripts/screen-decides.mjs). It needs Node 24."""
    done = subprocess.run(["node", "--no-warnings", "--experimental-transform-types", str(ROOT / "apps/web/scripts/screen-decides.mjs")], input=json.dumps(asked),
                          capture_output=True, text=True, encoding="utf-8", timeout=300)
    if done.returncode:
        raise SystemExit(f"node: {done.stderr[-600:]}")
    return json.loads(done.stdout)


@contextmanager
def product(args) -> Iterator[Any]:
    """The API with its worker: both in this process, or a running Cytellect."""
    from cytellect_showcase import build

    def wait(api, wid=None) -> int:
        """Until no job of an analysis is left."""
        end = time.monotonic() + JOB_SECONDS
        while any(item["state"] in ("queued", "running") for kind in ("runs", "jobs") for item in api.get(f"/v1/workspaces/{wid}/{kind}")):
            if api.failed:
                raise api.failed[0]
            if time.monotonic() > end:
                raise Broken("stopped", f"{JOB_SECONDS} 秒で終わらない")
            time.sleep(0.3)
        return 0

    build.drain, build.log = wait, lambda *said: None
    with tempfile.TemporaryDirectory(prefix="variety-", dir=args.output, ignore_cleanup_errors=True) as work:
        if not args.here:
            import baseline  # beside this file

            api, _ = baseline.open_server(args, Path(work))
            api.failed, api.engine = [], True
            yield api
            return
        from cytellect_worker.main import cleanup, start_slots

        fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE", "")
        api = build.open_api(Path(work) / "data", "http://127.0.0.1", fiji)
        store, stopped = api.app.state.store, threading.Event()
        threads, api.failed = start_slots(store, api.settings, stopped)
        api.engine, api.tidy = bool(fiji), lambda: cleanup(store)
        try:
            yield api
        finally:
            stopped.set()
            for thread in threads:
                thread.join(60)


def brought(api, wid: str, files: list[tuple[str, Path]]) -> dict:
    """The import of the chosen files, as the screen makes it: announced with the plan of their names, sent in pieces, and read."""
    base = f"/v1/workspaces/{wid}/imports"
    view = api.post(base, {"client_import_id": str(uuid.uuid4()), "files": [{"path": name, "bytes": path.stat().st_size, "modified": 1_766_000_000_000} for name, path in files],
                           "plan": screen(paths=[name for name, _ in files])})
    from cytellect_showcase.build import HEADERS

    for number, (_, path) in enumerate(files):
        with path.open("rb") as file:
            at = 0
            while content := file.read(view["piece_bytes"]):
                sent = api.client.put(f"{base}/{view['id']}/files/{number}?offset={at}", headers={**HEADERS, "origin": api.origin}, content=content)
                if sent.status_code != 200:
                    raise Broken("stopped", f"送信：{sent.status_code} {sent.text[:200]}")
                at += len(content)
    api.post(f"{base}/{view['id']}/start")
    from cytellect_showcase import build

    build.drain(api, wid)
    return api.get(f"{base}/{view['id']}")


def outlined(api, space, fid: str, channel: str, boxes: list[tuple[int, int, int, int]]) -> str:
    """Rectangles that are drawn on a field by hand. The revision that has them."""
    from cytellect_showcase import build

    recipe = {"id": "region-2d", "version": "1.0.0", "source": "manual", "region_set_id": "cell", "label": "細胞ROI", "defining_channel_id": channel}
    made = api.post(f"/v1/workspaces/{space.wid}/region-analyses", {"field_ids": [fid], "recipe": recipe, "measurement": build.RAW, "backgrounds": {}, "exclusions": []})
    build.wait_job(api, space.wid, made["job_id"])
    for top, bottom, left, right in boxes:
        made = api.post(f"/v1/revisions/{made['revision_id']}/region-edits", {"field_id": fid, "region_set_id": "cell", "operation": "add", "ids": [],
                                                                              "polygon": [[left, top], [right, top], [right, bottom], [left, bottom]]})
        build.wait_job(api, space.wid, made["job_id"])
    return made["revision_id"]


def saved_labels(api, space, revision: str, fid: str) -> np.ndarray:
    """The outlines as they are in the ZIP that a researcher saves."""
    from cytellect_showcase import build

    job = api.post(f"/v1/revisions/{revision}/export")["job_id"]
    build.wait_job(api, space.wid, job)
    answer = api.client.get(f"/v1/jobs/{job}/files/analysis.zip")
    answer.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        return np.load(io.BytesIO(archive.read(f"masks/{fid}/labels.npy")), allow_pickle=False)


# --- what is compared ----------------------------------------------------------------------------------------------------

def rectangles(plane: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Two places to outline, by one rule for every image: a twelfth of its sides where it is brightest, away from the border, and the
    whole height on the wider side of that."""
    height, width = plane.shape
    h, w = max(4, height // 12), max(4, width // 12)
    means = np.nan_to_num(plane[:height // h * h, :width // w * w].astype(np.float64)).reshape(height // h, h, width // w, w).mean((1, 3))
    row, column = np.unravel_index(int(np.argmax(means[1:-1, 1:-1])), (means.shape[0] - 2, means.shape[1] - 2))
    top, left = int(row + 1) * h, int(column + 1) * w
    return [(top, top + h, left, left + w), (0, height, 0, left - 1) if left > width - left - w else (0, height, left + w + 1, width)]


def same(one: float | None, other: float, near: float = 1e-9) -> bool:
    return one is not None and math.isclose(one, other, rel_tol=near, abs_tol=near)


def spoken(name: str | None) -> str:
    """A name of a colour that says something, in one way to write it; "" for a number alone (c1, Channel:0:1)."""
    folded = re.sub(r"[\W_]+", "", (name or "").casefold())
    return "" if re.fullmatch(r"(?:channel|track|ch|c|t|w)*\d*", folded) else folded


def share_at_limit(pixels: np.ndarray, plane: np.ndarray) -> float | None:
    """The part of a region that lies at the end of a detector of 8 to 16 bits, where the largest value of the image is that; else None."""
    top = plane.max()
    if plane.dtype.kind != "u" or int(top) not in {2**bits - 1 for bits in (8, 10, 12, 14, 16)} or top == 255 and plane.dtype != np.uint8 or (plane == top).sum() < 10:
        return None
    return float((pixels == top).mean())


class Way:
    """One image on its way through the product."""

    def __init__(self, api, image: dict, files: list[tuple[str, Path]], output: Path):
        self.api, self.image, self.files, self.output = api, image, files, output
        self.failures: list[dict[str, str]] = []
        self.unchecked: list[str] = []
        self.record: dict[str, Any] = {"id": image["id"], "fields": 0, "answer": "refused", "said": [], "nuclei": [], "asked": False, "readers": {}}

    def fails(self, kind: str, said: str) -> None:
        if {"kind": kind, "said": said} not in self.failures:
            self.failures.append({"kind": kind, "said": said})

    def go(self) -> dict:
        started, wid = time.monotonic(), None
        try:
            wid = self.api.post("/v1/workspaces", {"title": self.image["id"]})["id"]
            self.through(wid)
        except Broken as end:
            self.fails(end.kind, str(end))
        except Exception as error:  # noqa: BLE001 (the other images follow)
            self.fails("stopped", f"{type(error).__name__}: {str(error)[:300]}")
        finally:
            if wid is not None:
                self.api.client.delete(f"/v1/workspaces/{wid}", headers={"x-cytellect-request": "1", "origin": self.api.origin})
        return {**self.record, "failures": self.failures, "unchecked": [*dict.fromkeys(self.unchecked)], "seconds": round(time.monotonic() - started)}

    def through(self, wid: str) -> None:
        from cytellect_showcase import build

        view = brought(self.api, wid, self.files)
        fields = self.api.get(f"/v1/workspaces/{wid}/region-fields")
        self.record["fields"] = len(fields)
        self.accounted(view, fields)
        if not fields:
            if view["aside"] and not view["without_picture"]:
                self.record["answer"] = "aside"
                if self.image["expect"]["answer"] != "aside":
                    self.fails("refused", "測る画像を脇に置いた：" + "、".join(one["reason"] for one in view["aside"]))
            else:
                self.fails("refused", "；".join(one["reason"] for one in view["without_picture"]) or "視野がない")
            return
        if self.image["expect"]["answer"] == "aside":
            self.fails("aside", "；".join(fields[0]["reading_lines"]) or "ふつうの画像として並ぶ")
        if len(self.files) > 1 and len(fields) > 1:
            self.fails("apart", f"{len(self.files)} ファイルが {len(fields)} 視野")
        self.record["answer"] = "part" if any(field["image_info"]["reading"].get(axis) for field in fields for axis in ("heights", "times")) else "outline"
        space = build.Workspace(self.api, wid)
        # Of a file with many places the first and the last.
        for field in [fields[0], *fields[1:][-1:]]:
            colours, matched = self.looked_at(space, field)
            self.detected(space, field, colours, matched)
        if self.record["answer"] == "part":
            self.other_plane(space, fields[0])

    def looked_at(self, space, field: dict) -> tuple[list[dict], dict[str, dict]]:
        space.fields = [{"id": field["id"], "key": field["display_name"], "metadata": {}}]
        colours = self.read_again(field)
        return colours, self.measured(space, field, colours) if colours else {}

    def other_plane(self, space, field: dict) -> None:
        """One plane or moment instead of the usual ones, as a researcher chooses it: that in the middle."""
        from cytellect_showcase import build

        reading = field["image_info"]["reading"]
        choice = {"heights": {"mode": "plane", "first": reading["heights"]["count"] // 2}} if reading["heights"] else {"time": reading["times"]["count"] // 2}
        self.api.put(f"/v1/workspaces/{space.wid}/reading", {"field_id": field["id"], "scope": "form", "reading": choice})
        build.drain(self.api, space.wid)
        changed = self.api.get(f"/v1/workspaces/{space.wid}/region-fields")[0]
        reading = changed["image_info"]["reading"]
        if choice != ({"heights": {name: reading["heights"][name] for name in ("mode", "first")}} if "heights" in choice else {"time": reading["times"]["used"]}):
            self.fails("choice", f"{choice} を選んだ後の読み方：{' '.join(changed['reading_lines'])}")
            return
        # The image that took the place of the other one is in the saved settings now, too.
        space.spec = self.api.get(f"/v1/workspaces/{space.wid}/analysis-spec")
        space.assignments_version = self.api.get(f"/v1/workspaces/{space.wid}/channel-assignments")["version"]
        self.looked_at(space, changed)

    def accounted(self, view: dict, fields: list[dict]) -> None:
        """Every file is an image, or is named with a reason and what helps."""
        named = {source["path"] for field in fields for source in field["image_info"]["reading"]["sources"]}
        for one in (*view["aside"], *view["without_picture"]):
            named |= {one["path"]} if "path" in one else set(one["files"])
            self.record["said"].append(one["reason"])
            if not one["reason"] or "next" in one and not one["next"]:
                self.fails("unreasoned", f"{one['why']}：{one['reason'] or '理由なし'}")
        if view["problem"] or view["state"] != "done":
            self.fails("stopped", json.dumps(view["problem"], ensure_ascii=False) if view["problem"] else view["state"])
        if lost := [name for name, _ in self.files if not any(name in one or one in name for one in named)]:
            # A file that belongs to another one (the .ets of a .vsi) is read with it.
            self.unchecked.append(f"どの視野に使ったか書かれていないファイル：{'、'.join(lost)}") if fields else self.fails("vanished", "、".join(lost))

    def read_again(self, field: dict) -> list[dict]:
        """The colours that another reader finds in the files of a field, with their planes along Z and T, and what the product says of them."""
        reading, info, found = field["image_info"]["reading"], field["image_info"], list[dict[str, Any]]()
        self.record["said"] += [line for line in field["reading_lines"] if line not in self.record["said"]]
        self.record["readers"][reading["format"]] = f"{reading['reader']} {reading['reader_version'] or ''}".strip()
        for source in reading["sources"]:
            name, path = next(((name, path) for name, path in self.files if name == source["path"]), (None, None))
            if path is None or path.suffix == ".ets":
                continue
            reader, read = other_reader(path)
            if reader == reading["reader"] == "Bio-Formats":
                self.unchecked.append(f"{reading['format']}：製品と別の読み手がない（Z と時刻の数だけ、一覧の記録と比べた）")
                self.counted(field, {"Z": self.image["z"], "T": self.image["t"]})
                return []
            try:
                pixels, names, pictures = read(path, self.image, reading["number"])
            except ImportError as error:
                self.unchecked.append(f"{reading['format']}：別の読み手がここにない（{error.name or error}）")
                self.counted(field, {"Z": self.image["z"], "T": self.image["t"]})
                return []
            found += [{"path": name, "c": c, "name": names[c] if c < len(names) else None, "planes": pixels[c]} for c in range(len(pixels))]
            if reading["of"] < pictures:
                self.fails("vanished", f"{name}：{pictures} 枚の絵のうち {reading['of']}")
        first = found[0]["planes"]
        if [*first.shape[2:]] != info["shape"]:
            self.fails("shape", f"{first.shape[2:]} が {info['shape']}")
            return []
        self.counted(field, {"Z": max(first.shape[0], self.image["z"]), "T": max(first.shape[1], self.image["t"])})
        recorded, size = self.image["pixel_size_um"], (info["calibration"] or {}).get("pixel_size_x_um")
        if (recorded is None) != (size is None) or recorded and size and not math.isclose(recorded, size, rel_tol=2e-3):
            self.fails("size", f"記録は {recorded or 'なし'}、製品は {size or 'なし'}（µm）")
        bits = self.image["bits"]
        if first.dtype.kind == "u" and bits < first.dtype.itemsize * 8 and bits not in info.get("recorded_bits", {}).values():
            self.fails("bits", f"記録は {bits} ビット")
        return found

    def counted(self, field: dict, sizes: dict[str, int]) -> None:
        """Z and time: as many as another reader finds, and said on the screen. A record can have them the wrong way round (A15)."""
        reading, lines = field["image_info"]["reading"], " ".join(field["reading_lines"])
        held = {"Z": reading["heights"], "T": reading["times"]}
        counts = {axis: value["count"] if value else 1 for axis, value in held.items()}
        for axis, kind in (("Z", "z"), ("T", "t")):
            if counts[axis] != sizes[axis] and [*counts.values()] != [sizes["T"], sizes["Z"]] or sizes[axis] > 1 and str(sizes[axis]) not in lines:
                self.fails(kind, f"ファイルに {sizes[axis]}、製品は {counts[axis]}（画面の文：{lines or 'なし'}）")

    def measured(self, space, field: dict, colours: list[dict]) -> dict[str, dict]:
        """Two rectangles, measured by the product and by numpy. Which colour of the file each channel is follows from the values alone,
        whatever its name says. The colour behind each channel."""
        reading, fid, channels = field["image_info"]["reading"], field["id"], field["image_info"]["channels"]
        heights, moment = reading["heights"], (reading["times"] or {"used": 0})["used"]
        planes = slice(heights["first"], heights["last"] + 1) if heights else slice(0, 1)
        if heights and colours[0]["planes"].shape[0] < heights["count"]:  # Z and time the wrong way round
            colours = [{**one, "planes": one["planes"].swapaxes(0, 1)} for one in colours]
        for one in colours:
            used = one.pop("planes")[planes, moment if moment < one.get("times", 10**9) else 0]
            one["top"], one["near"] = used.max(axis=0), 1e-6 if used.dtype.kind == "f" else 1e-9  # a sum of fractions is kept as float32
            one["plane"] = used[0] if len(used) == 1 else used.sum(axis=0, dtype=np.float64 if used.dtype.kind == "f" else np.int64 if used.dtype.kind == "i" else np.uint64)
        if reading["exported"] == "largest":
            colours = [*colours, {"path": colours[0]["path"], "c": None, "name": None, "plane": np.max([one["plane"] for one in colours], axis=0), "top": colours[0]["top"], "near": 1e-9}]
        boxes = rectangles(colours[0]["plane"])
        for one in colours:
            one["marks"] = [(part.size, float(part.sum(dtype=np.float64)), float(np.median(part))) for part in (one["plane"][top:bottom, left:right] for top, bottom, left, right in boxes)]
        revision = outlined(self.api, space, fid, channels[0]["channel_id"], boxes)
        rows: dict[str, list[dict]] = {channel["channel_id"]: [] for channel in channels}
        for row in self.api.get(f"/v1/revisions/{revision}/region-measurements")["field_tables"][fid]["rows"]:
            rows[row["channel_id"]].append(row)
        matched: dict[str, dict] = {}
        for channel in channels:
            cid, own = channel["channel_id"], sorted(rows[channel["channel_id"]], key=lambda row: row["region_id"])
            alike = [one for one in colours if len(own) == len(boxes) and all(
                row["area_px"] == area and same(row["integrated"], total, one["near"]) and same(row["mean"], total / area, one["near"]) and same(row["median"], middle, one["near"])
                for row, (area, total, middle) in zip(own, one["marks"], strict=True))]
            alike.sort(key=lambda one: one in matched.values())  # two empty colours have the same values
            if not alike:
                self.fails("values", f"{channel['label']}：平均 {[row['mean'] for row in own]}、元の画素では {[[round(total / area, 3) for area, total, _ in one['marks']] for one in colours][:4]}")
                continue
            one = matched[cid] = alike[0]
            said = {spoken(name) for name in (channel["label"], channel["stain"], *(colour.get(what) for colour in reading["colours"] if colour["channel_id"] == cid for what in ("name", "dye")))} - {""}
            shade = reading["exported"] and spoken(one["name"]) in ("red", "green", "blue")  # the colours of a picture that shows one stain in grey
            if (name := spoken(one["name"])) and not shade and not any(name in other or other in name for other in said):
                self.fails("names", f"ファイルでは「{one['name']}」、製品では「{channel['label']}」")
            for row, (top, bottom, left, right) in zip(own, boxes, strict=True):
                share = share_at_limit(one["top"][top:bottom, left:right], one["top"])
                if share is not None and not same(row["storage_limit_fraction"], share):
                    self.fails("saturation", f"{channel['label']}：製品 {row['storage_limit_fraction']}、画素を数えると {share:.6f}")
        kept = [one["marks"] for one in matched.values()]
        lost = [one["name"] or f"{one['path']} の {one['c'] + 1} 色目" for one in colours if one["c"] is not None and one["marks"] not in kept and np.ptp(one["plane"])]
        if lost and reading["exported"] not in ("one_hue", "largest"):
            self.fails("colours", "、".join(lost))
        self.saved(space, "cell", revision, field, next(iter(matched), channels[0]["channel_id"]), matched)
        return matched

    def saved(self, space, target: str, revision: str, field: dict, channel: str, matched: dict[str, dict]) -> np.ndarray | None:
        """The figure and the ZIP, and the values of the outlines in it, all of them measured by numpy."""
        from cytellect_showcase import build

        try:
            chosen = space.selection()
            entries = [{**entry, "target_revisions": {**(entry.get("target_revisions") or {}), target: revision}} if entry["field_id"] == field["id"] else entry for entry in chosen["entries"]]
            if entries != chosen["entries"]:
                self.api.post(f"/v1/workspaces/{space.wid}/selection", {"version": chosen["version"], "entries": entries})
            result = space.calculate("distribution", target, "mean", channel, "画像")
            self.drawn(result["job"])
            labels = saved_labels(self.api, space, revision, field["id"])
        except (build.ApiError, KeyError, zipfile.BadZipFile) as error:
            self.fails("figure", f"{target}：{str(error)[:300]}")
            return None
        table = self.api.get(f"/v1/revisions/{revision}/region-measurements")["field_tables"][field["id"]]["rows"]
        areas = np.bincount(labels.ravel())
        for cid, one in matched.items():
            totals = np.bincount(labels.ravel(), weights=np.asarray(one["plane"], np.float64).ravel())
            wrong = [row for row in table if row["channel_id"] == cid and not (row["area_px"] == areas[row["region_id"]] and same(row["mean"], totals[row["region_id"]] / areas[row["region_id"]], one["near"]))]
            if wrong:
                self.fails("values", f"{target}：{len(wrong)} 個の平均か面積が違う")
        return labels

    def drawn(self, job: str) -> None:
        figure = self.api.client.get(f"/v1/jobs/{job}/files/figure-001.svg")
        if figure.status_code != 200 or b"<svg" not in figure.content[:2000]:
            self.fails("figure", f"図のファイル：{figure.status_code}")

    def detected(self, space, field: dict, colours: list[dict], matched: dict[str, dict]) -> None:
        """The nuclei, on the colour that the screen takes. Where it asks, the answer is what the list knows of the stains."""
        if not self.api.engine:
            self.unchecked.append("核の検出：Fiji がない")
            return
        from cytellect_showcase import build

        fid, channels = field["id"], field["image_info"]["channels"]
        proposed, at = screen(fields=[field]).get(fid), self.image.get("nuclei")
        known = None if at is None else next((cid for cid, one in matched.items() if at < len(colours) and one is colours[at]), None)
        if proposed and known and proposed != known:
            self.fails("nuclear_colour", f"「{colours[at]['name'] or at + 1}」ではなく「{matched[proposed]['name'] or proposed}」を核とした")
        if not proposed and known:
            self.record["asked"] = True
        nuclear = proposed or known
        if not nuclear:
            if self.image["expect"]["answer"] == "automatic":
                self.unchecked.append("核の検出：どの色が核かを、画面が尋ねる。一覧にも答えがない")
            return
        space.assignments_version = self.api.put(f"/v1/workspaces/{space.wid}/channel-assignments", {"version": space.assignments_version, "assignments": [
            {"channel_id": channel["channel_id"], "stain": channel["stain"], "role": "nuclear" if channel["channel_id"] == nuclear else "measure"} for channel in channels]})["version"]
        try:
            space.run("nuclei")
        except build.ApiError as error:
            self.fails("detection", str(error)[:300])
            return
        revision = space.adopted("nuclei")[fid]
        count = len({row["region_id"] for row in self.api.get(f"/v1/revisions/{revision}/region-measurements")["field_tables"][fid]["rows"]})
        empty = "何も写っていない視野" in self.image["kinds"]["look"]
        self.record["nuclei"].append({"field": field["display_name"], "count": count, "colour": nuclear})
        if self.record["answer"] == "outline":
            self.record["answer"] = "automatic"
        if count == 0 and not empty and self.image["expect"]["answer"] == "automatic":
            self.fails("no_nuclei", f"{field['display_name']}：0 個")
        if count and empty:
            self.fails("nuclei_in_nothing", f"{count} 個")
        if count and (labels := self.saved(space, "nuclei", revision, field, nuclear, matched)) is not None and nuclear in matched:
            view(matched[nuclear]["top"], labels).save(self.output / "outlines" / f"{self.image['id']}-{len(self.record['nuclei'])}.jpg", quality=85)


# --- what people judge ---------------------------------------------------------------------------------------------------

def view(plane: np.ndarray, labels: np.ndarray, side: int = 640) -> Image.Image:
    """The outlines on the image: all of it, and a part of it in its own pixels where most outlines are."""
    from skimage.segmentation import find_boundaries

    low, high = np.percentile(plane[np.isfinite(plane)] if plane.dtype.kind == "f" else plane, (1, 99.8))
    shown = np.clip((plane.astype(np.float32) - low) / max(float(high - low), 1e-9), 0, 1)
    height, width = labels.shape
    cell = min(320, height, width)
    counts = {(y, x): len(np.unique(labels[y:y + cell, x:x + cell])) for y in range(0, height - cell + 1, max(cell // 2, 1)) for x in range(0, width - cell + 1, max(cell // 2, 1))}
    y, x = max(counts, key=lambda place: counts[place])
    step = max(height, width) / side
    sheet = Image.new("RGB", (2 * side + 10, side), "white")
    for at, (top, left, tall, wide, scale) in enumerate(((0, 0, height, width, step), (y, x, cell, cell, cell / side))):
        rows, columns = max(1, round(tall / scale)), max(1, round(wide / scale))
        grey = Image.fromarray((shown[top:top + tall, left:left + wide] * 255).astype(np.uint8)).resize((columns, rows), Image.Resampling.BILINEAR)
        picture = np.stack([np.asarray(grey)] * 3, axis=-1).copy()
        small = labels[top + (np.arange(rows) * tall // rows)[:, None], left + np.arange(columns) * wide // columns]
        picture[find_boundaries(small, mode="inner")] = (255, 200, 0)
        sheet.paste(Image.fromarray(picture), (at * (side + 10), 0))
    return sheet


def sheets(output: Path) -> list[Path]:
    """Twelve images on a sheet, with a number and nothing else: whoever judges them does not see what was expected. The table says
    which image each one is, and has a column for the judgement (合っている, 一部, 外れ)."""
    from PIL import ImageDraw, ImageFont

    pictures, made = sorted((output / "outlines").glob("*.jpg")), list[Path]()
    table, before = output / "outlines.csv", dict[str, str]()
    if table.is_file():
        with table.open(encoding="utf-8-sig", newline="") as file:
            before = {row["image"]: row["judgement"] for row in csv.DictReader(file)}
    with table.open("w", encoding="utf-8-sig", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["sheet", "number", "image", "judgement"])
        for start in range(0, len(pictures), SHEET):
            some = pictures[start:start + SHEET]
            sheet = Image.new("RGB", (2 * 1310, math.ceil(len(some) / 2) * 680), "white")
            for at, path in enumerate(some):
                place = (at % 2 * 1310 + 10, at // 2 * 680 + 30)
                sheet.paste(Image.open(path), place)
                ImageDraw.Draw(sheet).text((place[0], place[1] - 28), str(start + at + 1), fill="black", font=ImageFont.load_default(24))
                rows.writerow([start // SHEET + 1, start + at + 1, path.stem, before.get(path.stem, "")])
            made.append(output / f"outlines-{start // SHEET + 1}.jpg")
            sheet.save(made[-1], quality=85)
    return made


# --- the commands --------------------------------------------------------------------------------------------------------

def intact(path: Path, file: dict) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest() == file["sha256"]


def note(results: Path, record: dict) -> None:
    with results.open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


def run(args, images: list[dict]) -> int:
    """Takes the images through the product, one after the other. The number of those with a failure."""
    args.output = args.output.expanduser().resolve()
    if args.output.is_relative_to(ROOT):
        raise SystemExit("The output folder must be outside the checkout")
    (args.output / "outlines").mkdir(parents=True, exist_ok=True)
    results = args.output / "results.jsonl"
    sys.path.insert(0, str(ROOT / "scripts"))
    failed = 0
    with product(args) as api:
        for image in images:
            files = [(file.get("path", file["name"]), args.images / image["id"] / file["name"]) for file in image["files"]]
            if missing := [file["name"] for file, (_, path) in zip(image["files"], files, strict=True) if not intact(path, file)]:
                # Its publisher may not answer now. That is said, and says nothing of the product.
                record = {"id": image["id"], "answer": "absent", "nuclei": [], "asked": False, "failures": [], "unchecked": [f"画像がない：{'、'.join(missing)}"]}
                note(results, record)
                print(f"{'::warning::' if os.environ.get('GITHUB_ACTIONS') else ''}{image['id']} was not run: {missing[0]} is not there", flush=True)
                continue
            if shutil.disk_usage(args.output).free < FEWEST_FREE + 3 * sum(path.stat().st_size for _, path in files):
                raise SystemExit(f"{image['id']}: the disk is nearly full; the images before it are recorded")
            for old in (args.output / "outlines").glob(f"{image['id']}-*.jpg"):
                old.unlink()
            record = Way(api, image, files, args.output).go()
            note(results, record)
            failed += bool(record["failures"])
            print(image["id"], record["answer"], record["nuclei"] and record["nuclei"][0]["count"], [failure["kind"] for failure in record["failures"]] or "ok", f"{record['seconds']} s", flush=True)
            if api.failed:
                raise api.failed[0]
            if args.here:
                api.tidy()
    sheets(args.output)
    return failed


def report(catalog: dict, output: Path) -> str:
    """The tables of docs/varied-images.md: for each kind the answers and the images with a failure, and every failure."""
    lines = (output / "results.jsonl").read_text(encoding="utf-8").splitlines()
    results = {record["id"]: record for record in map(json.loads, lines)}  # of an image that ran twice the last
    images = [image for image in catalog["images"] if image["id"] in results]
    said = [f"{len(images)} 点（一覧は {len(catalog['images'])} 点）\n"]
    expected = Counter((image["expect"]["answer"], results[image["id"]]["answer"]) for image in images)
    said += [f"| 期待した答え | {' | '.join(ANSWERS.values())} |", "|---|" + "---|" * len(ANSWERS),
             *(f"| {ANSWERS[wanted]} | {' | '.join(str(expected[wanted, answer]) for answer in ANSWERS)} |" for wanted in ANSWERS if any(key[0] == wanted for key in expected))]
    said.append(f"\n画面が、どの色が核かを尋ねた：{'、'.join(ident for ident, record in results.items() if record['asked']) or 'なし'}\n")
    for axis, title in AXES.items():
        said += [f"### {title}\n", f"| 種類 | 点数 | {' | '.join(ANSWERS.values())} | 不合格のある点 |", "|---|" + "---|" * (len(ANSWERS) + 2)]
        for kind in catalog["kinds"][axis]:
            own = [results[image["id"]] for image in images if kind in np.atleast_1d(image["kinds"][axis])]
            if own:
                counts, bad = Counter(record["answer"] for record in own), [record["id"] for record in own if record["failures"]]
                said.append(f"| {kind} | {len(own)} | {' | '.join(str(counts[answer]) for answer in ANSWERS)} | {len(bad)}{'（' + '、'.join(bad) + '）' if bad else ''} |")
        said.append("")
    said += ["### 不合格\n", "| 起きたこと | 直す作業 | 番号と中身 |", "|---|---|---|"]
    for kind, (words, unit) in FAILURES.items():
        if own := [f"{ident}（{failure['said']}）" for ident, record in results.items() for failure in record["failures"] if failure["kind"] == kind]:
            said.append(f"| {words} | {unit} | {'<br>'.join(own).replace('|', '／')} |")
    said += ["\n### 確かめていないこと\n", *(f"- {ident}：{'；'.join(record['unchecked'])}" for ident, record in results.items() if record["unchecked"])]
    if (table := output / "outlines.csv").is_file():
        with table.open(encoding="utf-8-sig", newline="") as file:
            judged = Counter(row["judgement"] or "まだ見ていない" for row in csv.DictReader(file))
        said.append(f"\n輪郭の見比べ：{'、'.join(f'{name} {count}' for name, count in judged.items())}")
    return "\n".join(said)


def arguments(**given) -> SimpleNamespace:
    """What `run` needs of the command line, for the tests."""
    return SimpleNamespace(**{"here": True, "api": None, "origin": None, "invite": None, "local": False, **given})
