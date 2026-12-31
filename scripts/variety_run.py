"""Takes the images of the list through the product as a researcher does, from choosing the files to the saved figure, and compares
what it says of them with another reader and with numpy (scripts/variety.py run, docs/varied-images.md).

For each image a new analysis: its files are sent and read by the import that the screens use, one field is outlined by hand (two
rectangles) and measured, its nuclei are detected where the product knows or asks which colour shows them, and a figure and the ZIP
of the analysis are saved. A failure is a result: it is recorded with its kind, and the next image follows. Whether the detected
outlines fit is not judged here: people see them on the sheets (`outlines-*.jpg`).

What is expected comes from the pixels of the file, its record as another reader has it, its name, or the list, never from what the
product says of itself. An image for which something else is right has it in the list, with the reason (`exception`, `colours`, `part_of`).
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
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import tifffile
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import web_access  # noqa: E402 (beside this file)

AXES = {"target": "対象と染色", "mode": "撮り方", "file": "ファイル", "look": "写り"}
ANSWERS = {"automatic": "自動で検出", "outline": "囲んで測定", "part": "一部を使用", "aside": "脇に置いた", "refused": "断った", "absent": "動かしていない"}
# What can go wrong, in words, and the work that repairs it (docs/drafts/cloud-migration/units-images.md, open-any-image/plan.md).
FAILURES = {
    "stopped": ("途中で止まった", "原因による"),
    "refused": ("画像を取り出せない", "R2"),
    "unreasoned": ("断った理由か、次にすることの文がない", "R4"),
    "vanished": ("選んだファイルのことが、どこにも出ない", "R2"),
    "listed": ("一覧の記録が、ファイルと違う", "一覧"),
    "lines": ("使った Z か時刻の番号が、画面の文では違う", "R4"),
    "apart": ("1 つの視野の色が、別々の視野になる", "F8"),
    "colours": ("色が、知らせずに落ちる", "R2"),
    "invented": ("ファイルより多い色が出る", "R2"),
    "z": ("Z が、知らせずに落ちる", "R2"),
    "t": ("時刻が、知らせずに落ちる", "R2"),
    "choice": ("Z か時刻を選び直せない", "R4"),
    "shape": ("縦横の画素数が違う", "R2"),
    "values": ("測った値が、元の画素から計算した値と違う", "R2"),
    "names": ("色の名前が、その色の画素と合わない", "R2"),
    "size": ("画素の大きさが、ファイルの記録と違う", "R2"),
    "bits": ("検出器のビット数の記録が落ちる", "R2"),
    "saturation": ("飽和した画素の割合が違う", "F9"),
    "aside": ("領域の番号の画像を、測る画像として扱う", "R2"),
    "asked": ("画像を開いた時に、どの色が核かを尋ねる", "F8"),
    "nuclear_colour": ("核の色の推測が外れる", "F8"),
    "detection": ("核の検出が失敗する", "F7"),
    "no_nuclei": ("核があるのに 0 個", "F7"),
    "nuclei_in_nothing": ("核のない視野で、核を検出する", "F7"),
    "figure": ("図か保存ができない", "J6"),
}
READY_SECONDS = 11  # after which the entry asks the API again whether it is ready (services/app-worker/src/index.ts, READY_MS)
FEWEST_FREE = 1024**3  # bytes on the disk: below it no further image is begun
JOB_SECONDS = 7200  # the nuclei of a field of 40 million pixels took 28 minutes on a busy computer
SHEET = 12  # images on a sheet of outlines


class Broken(Exception):
    """The way of an image ends here; what was found before stays."""

    def __init__(self, kind: str, said: str):
        super().__init__(said)
        self.kind = kind


# --- another reader ------------------------------------------------------------------------------------------------------

RGB = (("Red",), ("Green",), ("Blue",))  # a colour can have several names: of the channel and of the dye


def of_ome(record: str) -> tuple[dict[str, int], str, list[tuple[str, ...]]]:
    """The sizes, the order and the names of the colours of the first picture of an OME record, in the older ways to write it, too."""
    pixels = re.search(r"<(?:\w+:)?Pixels\b[^>]*>", record)
    said = dict(re.findall(r'(\w+)="([^"]*)"', pixels[0])) if pixels else {}
    names = [tuple(filter(None, map(dict(re.findall(r'(\w+)="([^"]*)"', node)).get, ("Name", "Fluor")))) for node in re.findall(r"<(?:\w+:)?(?:Logical)?Channel\b([^>]*)", record)]
    sizes = {axis: int(said.get(f"Size{axis}", 1)) for axis in "CZT"}
    return sizes, said.get("DimensionOrder", "XYCZT")[2:], names[:sizes["C"]] if len(names) >= sizes["C"] else []


def of_tiff(path: Path, image: dict, picture: int):
    with tifffile.TiffFile(path, _multifile=False) as file:
        own = (file.stk_metadata or {}) if file.is_stk else {}  # MetaMorph: the name of the picture, and the filter that was set
        filters = {str(one["value"]) for one in own.get("PlaneProperty") or [] if one.get("name") == "_IllumSetting_"}
        series = file.series[:1] if file.is_lsm else file.series  # the second one of an LSM is its small picture
        if file.is_stk and series[0].ndim == 3 and max(image["channels"], image["z"], image["t"]) == 1:  # a plane for each place of a plate
            return series[0].asarray()[picture][None, None, None], [tuple(filters)], series[0].shape[0]
        if series:
            pixels, axes, names = series[picture].asarray(), series[picture].axes.replace("S", "C"), list[Any]()
            if "S" in series[picture].axes:
                names = [*RGB]
        else:  # the record names other files: the planes that are in this one
            pixels, axes, names = np.stack([page.asarray() for page in file.pages]), "IYX", []
        if file.is_ome and file.ome_metadata:
            sizes, order, names = of_ome(file.ome_metadata)
            names = names or ([*RGB] if "S" in series[picture].axes else []) if series else names
            if math.prod(sizes.values()) == math.prod(pixels.shape[:-2]) and pixels.ndim > 2 and axes[-2:] == "YX":
                pixels, axes = pixels.reshape(*(sizes[axis] for axis in reversed(order)), *pixels.shape[-2:]), order[::-1] + "YX"
        elif file.is_lsm:
            tracks = ((file.lsm_metadata or {}).get("ScanInformation") or {}).get("Tracks") or []
            names = [(channel["DyeName"],) for track in tracks for channel in track.get("DetectionChannels", []) if channel.get("Acquire") and channel.get("DyeName")]
        elif file.is_stk:
            names = [(str(own.get("Name") or ""), *filters)]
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
    return arranged(pixels, "YXC"), [*RGB] if pixels.shape[2] == 3 else [], 1


def of_nd2(path: Path, image: dict, picture: int):
    import nd2  # uv run --with nd2 --with h5py

    with nd2.ND2File(path) as file:
        sizes = dict(file.sizes)
        pixels = file.asarray()
        names = [(one.channel.name,) for one in file.metadata.channels or []]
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
        names = [(b"".join(file[f"DataSetInfo/Channel {c}"].attrs["Name"].tolist()).decode("latin-1"),) for c in range(colours)]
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
        while True:
            runs, jobs = (api.get(f"/v1/workspaces/{wid}/{kind}") for kind in ("runs", "jobs"))
            web_access.meter().saw(jobs)
            if not any(item["state"] in ("queued", "running") for item in (*runs, *jobs)):
                return 0
            web_access.held_back(jobs)
            if api.failed:
                raise api.failed[0]
            if api.ending.is_set():
                raise web_access.Away("the run was stopped")
            if time.monotonic() > end:
                web_access.held_back(jobs, late=True)
                raise Broken("stopped", f"{JOB_SECONDS} 秒で終わらない")
            time.sleep(0.3 if args.here else 1)

    build.drain, build.log = wait, lambda *said: None
    with tempfile.TemporaryDirectory(prefix="variety-", dir=args.output, ignore_cleanup_errors=True) as work:
        if not args.here:
            if (session := web_access.given(args.api, args.session_file, args.session_added)) is not None:
                api = web_access.web_api(session)
                now, whose = api.version, api.account
            else:
                import baseline  # beside this file

                api, version = baseline.open_server(args, Path(work))
                web_access.counted(api.client)

                whose = ""

                def now() -> str:
                    return version  # an edition says no more of itself

            place = hashlib.sha256(f"{args.api} {whose}".strip().encode()).hexdigest()[:12]  # The analyses of another laboratory are not there.
            api.failed, api.engine, api.ending, api.version_now = [], True, threading.Event(), lambda: f"{now()} at {place}"
            yield api
            return
        from cytellect_worker.main import cleanup, start_slots

        fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE", "")
        api = build.open_api(Path(work) / "data", "http://127.0.0.1", fiji)
        store, stopped = api.app.state.store, threading.Event()
        threads, api.failed = start_slots(store, api.settings, stopped)
        web_access.counted(api.client)
        import flow_yardsticks  # beside this file: which state of the checkout this is

        state = f"{flow_yardsticks.version()} here"
        api.engine, api.tidy, api.ending, api.version_now = bool(fiji), lambda: cleanup(store), threading.Event(), lambda: state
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

    if isinstance(api, web_access.WebApi):
        api.send_files(f"{base}/{view['id']}", [path for _, path in files])
        files = []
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
    if isinstance(api, web_access.WebApi):
        content = api.zip_of(job, "analysis.zip")
    else:
        answer = api.client.get(f"/v1/jobs/{job}/files/analysis.zip")
        if answer.status_code != 200:
            raise build.ApiError(f"analysis.zip: {answer.status_code}")
        content = answer.content
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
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


def plain(label: str) -> str:
    """A label without the number that tells two of one name apart: "GFP (2)"."""
    return re.sub(r" \(\d+\)$", "", label)


def folded(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.casefold())


def readable(said: str | None) -> bool:
    """Whether it is a sentence for a researcher, and no code (E1234) or sign."""
    return len(re.findall(r"[ぁ-んァ-ヶ一-龠]", said or "")) >= 4


def within(word: str, text: str) -> bool:
    """Whether a name is told by a text: as it is, as one of its words, or as a part that is long enough to be no accident ("D" is in DAPI)."""
    own, words = folded(word), [folded(one) for one in re.split(r"[\W_]+", text)]
    return bool(own) and own == folded(text) or len(own) > 1 and (own in words or len(own) >= (3 if own.isalpha() else 2) and own in folded(text))


def own_part(name: str, others: list[str]) -> str:
    """What tells the name of a file from those of its set, with the whole words that it stands in: w1248254b0 of a_w1248254b0.tif."""
    stems = [re.sub(r"\.[^.]+$", "", one) for one in (name, *others)]
    first = len(os.path.commonprefix(stems))
    last = len(os.path.commonprefix([one[first:][::-1] for one in stems]))
    stem, end = stems[0], len(stems[0]) - last
    while first and stem[first - 1].isalnum():
        first -= 1
    while end < len(stem) and stem[end].isalnum():
        end += 1
    return folded(stem[first:end])


def one_colour(planes: list[np.ndarray]) -> str:
    """What red, green and blue of a picture are, by their pixels: `equal` (one grey picture), `one_hue` (one stain in a colour of the
    screen) or `three`."""
    if all(np.array_equal(planes[0], one) for one in planes[1:]):
        return "equal"
    values = [one.astype(np.float64).ravel() for one in planes]
    tops = [one.max() for one in values]
    leading = int(np.argmax(tops))
    # A step of the values, and what a JPEG adds, are no second hue.
    return "one_hue" if all(np.percentile(np.abs(one - values[leading] * top / max(tops[leading], 1)), 99.9) <= 2 for one, top in zip(values, tops, strict=True)) else "three"


def lines_of(lines: list[str]) -> dict[str, tuple[int, int, int] | None]:
    """What the screen says of the planes along Z and of the moment: how many there are, and the first and the last one used, from 1."""
    said: dict[str, tuple[int, int, int] | None] = {"Z": None, "T": None}
    for line in lines:
        if found := re.match(r"Z (\d+) 枚(?:（[^）]*）)?(?:のうち、(\d+)(?:〜(\d+))? 枚目)?(：明るさは合計)?", line):
            count, first, last, summed = int(found[1]), found[2], found[3], found[4]
            said["Z"] = (count, int(first), int(last or first)) if first else (count, 1, count) if summed else (count, 0, 0)
        elif found := re.match(r"並びの記録がない (\d+) 枚のうち、真ん中の (\d+) 枚目", line):
            said["Z"] = (int(found[1]), int(found[2]), int(found[2]))
        elif found := re.match(r"時刻 (\d+) のうち、(\d+) 番目", line):
            said["T"] = (int(found[1]), int(found[2]), int(found[2]))
    return said


def share_at_limit(pixels: np.ndarray, plane: np.ndarray) -> float | None:
    """The part of a region that lies at the end of a detector of 8 to 16 bits, where the largest value of the image is that; else None."""
    top = plane.max()
    if plane.dtype.kind != "u" or int(top) not in {2**bits - 1 for bits in (8, 10, 12, 14, 16)} or top == 255 and plane.dtype != np.uint8 or (plane == top).sum() < 10:
        return None
    return float((pixels == top).mean())


def left_behind(api, opened: Path, own: str | None = None) -> None:
    """Deletes analyses of this run, with what the service keeps of them: those of a run that ended in the middle, too."""
    for wid in [own] if own else [path.name for path in opened.glob("*")]:
        try:
            answer = api.client.delete(f"/v1/workspaces/{wid}", headers={"x-cytellect-request": "1", "origin": api.origin})
        except httpx.TransportError:
            continue  # the next run does it
        if answer.status_code in (200, 204, 404):
            (opened / wid).unlink(missing_ok=True)


class Way:
    """One image on its way through the product."""

    def __init__(self, api, image: dict, files: list[tuple[str, Path]], output: Path):
        self.api, self.image, self.files, self.output, self.keep = api, image, files, output, False
        self.failures: list[dict[str, str]] = []
        self.unchecked: list[str] = []
        self.record: dict[str, Any] = {"id": image["id"], "fields": 0, "answer": "refused", "said": [], "nuclei": [], "chosen": [], "asked": "none", "readers": {}}

    def fails(self, kind: str, said: str) -> None:
        said = web_access.without_addresses(said)
        if {"kind": kind, "said": said} not in self.failures:
            self.failures.append({"kind": kind, "said": said})

    def go(self) -> dict:
        started, wid, meter, stays = time.monotonic(), None, web_access.new_meter(), self.keep
        opened = self.output / "open"
        try:
            wid = self.api.post("/v1/workspaces", {"title": self.image["id"]})["id"]
            opened.mkdir(exist_ok=True)
            (opened / wid).touch()
            self.through(wid)
        except (web_access.Away, KeyboardInterrupt):
            stays = False  # there is no record that names it
            raise
        except Broken as end:
            self.fails(end.kind, str(end))
        except Exception as error:  # noqa: BLE001 (the other images follow)
            self.fails("stopped", f"{type(error).__name__}: {str(error)[:300]}")
        finally:
            if wid is not None and stays:
                self.record["analysis"] = wid
            elif wid is not None:
                left_behind(self.api, opened, wid)
        return {**self.said(started), "asked_of_service": meter.said()}

    def said(self, started: float) -> dict:
        return {**self.record, "failures": self.failures, "unchecked": [*dict.fromkeys(self.unchecked)], "seconds": round(time.monotonic() - started)}

    def through(self, wid: str) -> None:
        from cytellect_showcase import build

        view = brought(self.api, wid, self.files)
        fields = self.api.get(f"/v1/workspaces/{wid}/region-fields")
        self.record["fields"] = len(fields)
        web_access.meter().part = "outline"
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
        for place, field in [(0, fields[0]), *([(-1, fields[-1])] if len(fields) > 1 else [])]:
            colours, matched = self.looked_at(space, field, place, self.usual())
            self.detected(space, field, colours, matched)
        if self.record["answer"] == "part":
            self.other_plane(space, fields[0])

    def usual(self) -> dict[str, tuple[int, int]]:
        """The planes that are used when nobody chooses: all along Z, and the first moment. Counted from 0, the last one included."""
        count, middle = self.image["z"], self.image.get("exception", {}).get("plane") == "middle"
        return {"Z": (count // 2, count // 2) if middle else (0, count - 1), "T": (0, 0)}

    def looked_at(self, space, field: dict, place: int, used: dict[str, tuple[int, int]]) -> tuple[list[dict], dict[str, dict]]:
        space.fields = [{"id": field["id"], "key": field["display_name"], "metadata": {}}]
        self.told(field, used)
        colours = self.read_again(field, place)
        return colours, self.measured(space, field, colours, used) if colours else {}

    def other_plane(self, space, field: dict) -> None:
        """Other planes or another moment than the usual ones, as a researcher chooses them: the one in the middle, and all along Z where
        that is the usual one."""
        from cytellect_showcase import build

        axis = "Z" if self.image["z"] > 1 else "T"
        at, whole = self.image[axis.lower()] // 2, "exception" in self.image
        self.api.put(f"/v1/workspaces/{space.wid}/reading", {"field_id": field["id"], "scope": "form", "reading":
                     {"heights": {"mode": "projection"} if whole else {"mode": "plane", "first": at}} if axis == "Z" else {"time": at}})
        build.drain(self.api, space.wid)
        changed = self.api.get(f"/v1/workspaces/{space.wid}/region-fields")[0]
        if changed["id"] == field["id"]:
            self.fails("choice", f"{axis} の{'全部' if whole else f' {at + 1} '}を選んでも、視野が変わらない")
            return
        # The image that took the place of the other one is in the saved settings now, too.
        space.spec = self.api.get(f"/v1/workspaces/{space.wid}/analysis-spec")
        space.assignments_version = self.api.get(f"/v1/workspaces/{space.wid}/channel-assignments")["version"]
        self.looked_at(space, changed, 0, {**self.usual(), axis: (0, self.image["z"] - 1) if whole else (at, at)})

    def accounted(self, view: dict, fields: list[dict]) -> None:
        """Every file is an image, or is named with a reason and what helps."""
        named = {source["path"] for field in fields for source in field["image_info"]["reading"]["sources"]}
        for one in (*view["aside"], *view["without_picture"]):
            named |= {one["path"]} if "path" in one else set(one["files"])
            self.record["said"].append(one["reason"])
            if not all(map(readable, [one["reason"], *([one["next"]] if "next" in one else [])])):
                self.fails("unreasoned", f"{one['why']}：{one['reason'] or '理由なし'}、次にすること：{one.get('next') or 'なし'}")
        if view["problem"] or view["state"] != "done":
            self.fails("stopped", json.dumps(view["problem"], ensure_ascii=False) if view["problem"] else view["state"])
        used, parts = {source["path"] for field in fields for source in field["image_info"]["reading"]["sources"]}, {file.get("path", file["name"]) for file in self.image["files"] if "part_of" in file}
        if lost := [name for name, _ in self.files if name not in named | parts]:
            self.fails("vanished", "、".join(lost))
        if fields and (left := [name for name, _ in self.files if name in named - used - parts]):
            self.fails("refused", f"一緒に選んだ {'、'.join(left)} が、どの視野にも入らない：{'；'.join(one['reason'] for one in view['without_picture']) or '脇に置いた'}")

    def told(self, field: dict, used: dict[str, tuple[int, int]]) -> None:
        """The lines of the screen name the number of planes and moments that the file has, and those that are used."""
        lines, note = lines_of(field["reading_lines"]), field["axis_note"] or ""
        self.record["said"] += [line for line in field["reading_lines"] if line not in self.record["said"]]
        for axis, kind in (("Z", "z"), ("T", "t")):
            count, (first, last), told = self.image[kind], used[axis], lines[axis]
            if (told[0] if told else 1) != count:
                self.fails(kind, f"ファイルに {count}、画面の文では {told[0] if told else 'なし'}（{' '.join(field['reading_lines']) or '文がない'}）")
            elif told and told[1:] != (first + 1, last + 1):
                self.fails("lines", f"{axis} の {first + 1}〜{last + 1} を使うはずが、画面の文では {told[1]}〜{told[2]}")
        # A value in the resolution of a TIFF that may be the size of a pixel, or not (`resolution_um`): it is told, and not used.
        beside, listed = [line for line in field["reading_lines"] if "解像度の欄" in line], self.image.get("resolution_um")
        value = re.search(r"1 画素 ([\d.]+) µm", beside[0]) if beside else None
        if len(beside) != (listed is not None) or listed and not (value and math.isclose(float(value[1]), listed, rel_tol=5e-3)):
            self.fails("size", f"解像度の欄の値：一覧は {listed or 'なし'}、画面の文では {'、'.join(beside) or 'なし'}（µm）")
        first, last = used["Z"]
        if last > first and f"Z {last - first + 1} 枚の合計" not in note:
            self.fails("lines", f"図の軸に、Z {last - first + 1} 枚の合計と出ない（{note or 'なし'}）")

    def read_again(self, field: dict, place: int) -> list[dict]:
        """The colours that another reader finds in the files of a field, with their planes along Z and T. ``place``: which picture of a
        file with several it is, the first (0) or the last (-1)."""
        reading, info, found = field["image_info"]["reading"], field["image_info"], list[dict[str, Any]]()
        self.record["readers"][reading["format"]] = f"{reading['reader']} {reading['reader_version'] or ''}".strip()
        count = self.record["fields"] if len(self.files) == 1 else 1
        for name, path in self.files:
            if not any(name == source["path"] for source in reading["sources"]) or any("part_of" in file for file in self.image["files"] if file.get("path", file["name"]) == name):
                continue
            reader, read = other_reader(path)
            if reader == reading["reader"] == "Bio-Formats":
                self.unchecked.append(f"{reading['format']}：製品と別の読み手がない（Z と時刻の数と番号だけ、一覧の記録と比べた）")
                return []
            try:
                pixels, names, pictures = read(path, self.image, place % count)
            except ImportError as error:
                self.unchecked.append(f"{reading['format']}：別の読み手がここにない（{error.name or error}）")
                return []
            if pictures != count:
                self.fails("vanished", f"{name}：{pictures} 枚の絵が、{count} 視野")
                return []
            found += [{"path": name, "c": c, "names": names[c] if c < len(names) else (), "planes": pixels[c], "samples": [name[0].casefold() if name else "" for name in names] == ["red", "green", "blue"], "number": len(found) + c} for c in range(len(pixels))]
        first = found[0]["planes"]
        if first.shape[:2] != (self.image["z"], self.image["t"]):
            self.fails("listed", f"Z と時刻は、ファイルに {first.shape[:2]}、一覧に {(self.image['z'], self.image['t'])}")
            return []
        if [*first.shape[2:]] != info["shape"]:
            self.fails("shape", f"{first.shape[2:]} が {info['shape']}")
            return []
        recorded, calibration = self.image["pixel_size_um"], info["calibration"] or {}
        for axis in "xy":  # every image of the list has square pixels
            size = calibration.get(f"pixel_size_{axis}_um")
            if (recorded is None) != (size is None) or recorded and size and not math.isclose(recorded, size, rel_tol=2e-3):
                self.fails("size", f"{axis}：記録は {recorded or 'なし'}、製品は {size or 'なし'}（µm）")
        bits = self.image["bits"]
        if first.dtype.kind == "u" and bits < first.dtype.itemsize * 8 and bits not in info.get("recorded_bits", {}).values():
            self.fails("bits", f"記録は {bits} ビット")
        return found

    def measured(self, space, field: dict, colours: list[dict], used: dict[str, tuple[int, int]]) -> dict[str, dict]:
        """Two rectangles, measured by the product and by numpy on the planes that have to be used. Which colour of the file each channel
        is follows from the values alone, whatever its name says. The colour behind each channel."""
        fid, channels = field["id"], field["image_info"]["channels"]
        (first, last), (moment, _) = used["Z"], used["T"]
        for one in colours:
            planes = one.pop("planes")[first:last + 1, moment]
            one["top"], one["near"] = planes.max(axis=0), 1e-6 if planes.dtype.kind == "f" else 1e-9  # a sum of fractions is kept as float32
            one["plane"] = planes[0] if len(planes) == 1 else planes.sum(axis=0, dtype=np.float64 if planes.dtype.kind == "f" else np.int64 if planes.dtype.kind == "i" else np.uint64)
        boxes = rectangles(colours[0]["plane"])
        for one in colours:
            one["marks"] = [(part.size, float(part.sum(dtype=np.float64)), float(np.median(part))) for part in (one["plane"][top:bottom, left:right] for top, bottom, left, right in boxes)]
        revision = outlined(self.api, space, fid, channels[0]["channel_id"], boxes)
        rows: dict[str, list[dict]] = {channel["channel_id"]: [] for channel in channels}
        size = self.image["pixel_size_um"]
        for row in self.api.get(f"/v1/revisions/{revision}/region-measurements")["field_tables"][fid]["rows"]:
            rows[row["channel_id"]].append(row)
            area = row["area_um2"]
            if (size is None) != (area is None) or size and area and not math.isclose(area, row["area_px"] * size**2, rel_tol=5e-3):
                self.fails("size", f"面積：{row['area_px']} 画素が {area} µm²")
        matched: dict[str, dict] = {}
        for channel in channels:
            cid, own = channel["channel_id"], sorted(rows[channel["channel_id"]], key=lambda row: row["region_id"])
            alike = [one for one in colours if len(own) == len(boxes) and all(
                row["area_px"] == area and same(row["integrated"], total, one["near"]) and same(row["mean"], total / area, one["near"]) and same(row["median"], middle, one["near"])
                for row, (area, total, middle) in zip(own, one["marks"], strict=True))]
            alike.sort(key=lambda one: any(one is other for other in matched.values()))  # two empty colours have the same values
            if not alike:
                self.fails("values", f"{channel['label']}：平均 {[row['mean'] for row in own]}、元の画素では {[[round(total / area, 3) for area, total, _ in one['marks']] for one in colours][:4]}")
                continue
            one = matched[cid] = alike[0]
            for row, (top, bottom, left, right) in zip(own, boxes, strict=True):
                share = share_at_limit(one["top"][top:bottom, left:right], one["top"])
                if share is not None and not same(row["storage_limit_fraction"], share):
                    self.fails("saturation", f"{channel['label']}：製品 {row['storage_limit_fraction']}、画素を数えると {share:.6f}")
        self.named(channels, matched, colours)
        self.saved(space, "cell", revision, field, next(iter(matched), channels[0]["channel_id"]), matched)
        return matched

    def named(self, channels: list[dict], matched: dict[str, dict], colours: list[dict]) -> None:
        """No colour of the files is missing, and each is called what the list, the record of its file, red, green and blue, or the name
        of its file call it. Where nobody names it, it has its number, or in a file of one colour a word of the file name."""
        kept, missing, counts = [one["marks"] for one in matched.values()], list[str](), {0}
        for name in dict.fromkeys(one["path"] for one in colours):
            own = [one for one in colours if one["path"] == name]
            kind = one_colour([one["plane"] for one in own]) if len(own) == 3 else None
            kind = kind if own[0]["samples"] or kind == "equal" else None  # three planes without a name are one hue by accident only
            # Nearly grey: whether the few pixels are a stain or the edge of a caption is for the list to say (`grey`).
            unsure = kind == "one_hue" and min(float(one["plane"].max()) for one in own) >= 0.9 * max(float(one["plane"].max()) for one in own) and "grey" not in self.image
            counts = {before + more for before in counts for more in ({1, len(own)} if unsure else {1 if kind in ("equal", "one_hue") else len(own)})}
            leading = max(own, key=lambda one: float(one["plane"].sum(dtype=np.float64)))
            for one in own:
                one["leads"], one["kind"] = one is leading or kind == "equal", kind
                needed = one is leading if kind == "one_hue" else np.ptp(one["plane"]) > 0
                if needed and one["marks"] not in kept:
                    missing.append(f"{name} の {one['c'] + 1} 色目{'（' + '、'.join(one['names']) + '）' if one['names'] else ''}")
        if len(missing) > len(channels) - len(matched):  # else they are there, with other values
            self.fails("colours", "、".join(missing))
        elif len(channels) not in counts:
            self.fails("colours" if len(channels) < min(counts) else "invented", f"ファイルに {min(counts)} 色、製品に {len(channels)} 色")
        files, words, before = [name for name, _ in self.files], Counter(
            word for channel in channels for word in {plain(channel["label"]), channel["stain"] or plain(channel["label"])}), dict[str, int]()
        for channel in channels:
            if (one := matched.get(channel["channel_id"])) is None:
                continue
            said = [plain(channel["label"]), *([channel["stain"]] if channel["stain"] else [])]  # each of them has to be right
            if any(one is other for cid, other in matched.items() if cid != channel["channel_id"]):
                self.fails("invented", f"「{channel['label']}」と、もう 1 つの色が、ファイルの同じ {one['c'] + 1} 色目")
            if one["c"] < before.get(one["path"], -1):
                self.fails("names", f"「{said[0]}」は、ファイルの {one['c'] + 1} 色目。順番が違う")
            before[one["path"]] = one["c"]
            listed = (self.image.get("colours") or [None] * len(colours))[one["number"]]
            part = own_part(one["path"], [name for name in files if name != one["path"]]) if len(files) > 1 else ""
            recorded = [name for name in one["names"] if spoken(name)]
            shades = one["samples"] and one["kind"] != "equal"
            if listed and self.image.get("colours_not_in_file") and [*map(folded, said)] == [f"c{one['c'] + 1}"]:
                # The list knows it from elsewhere. That the product only counts it is nothing false, and it is said.
                expected, right = listed, True
                self.unchecked.append(f"色の名前：{one['c'] + 1} 色目は{listed}。ファイルに記録がなく、製品では番号だけ")
            elif listed or recorded and not one["samples"]:
                known = [listed] if listed else recorded
                expected, right = "、".join(known), all(any(within(word, name) or within(name, word) for name in known) for word in said)
            elif shades or part:
                shade, part = one["names"][0] if shades else "", part if one["leads"] or not shades else ""
                expected, right = "、".join(filter(None, (shade, part))), all(shade and within(shade, word) or within(word, part) for word in said)
            else:
                # The name of a file tells the colour of one that has no other.
                expected, alone = f"{one['c'] + 1} 色目", all(words[word] == 1 for word in said) and sum(other["path"] == one["path"] for other in colours) == 1
                right = all(folded(word) in (f"c{one['c'] + 1}", *map(folded, one["names"])) or alone and within(word, one["path"]) for word in said)
            if not right:
                self.fails("names", f"{one['path']} の {one['c'] + 1} 色目（{expected}）が、製品では「{channel['label']}」{'（染色 ' + channel['stain'] + '）' if channel['stain'] and channel['stain'] != said[0] else ''}")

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
        """The nuclei, on the colour that the screen takes: always one, and never a question. Where the list knows another one, that is a
        failure, and the way goes on with the right colour, as with a researcher who corrects it. Where it knows none, the choice is
        only recorded: what is outlined there are no nuclei, and the image is still one to be outlined by hand."""
        from cytellect_showcase import build

        fid, channels = field["id"], field["image_info"]["channels"]
        proposed, at = screen(fields=[field]).get(fid), self.image.get("nuclei")
        # Of a picture on a bright ground, and of light through the sample, the screen neither chooses nor asks.
        if self.record["asked"] != "asked":
            self.record["asked"] = "asked" if proposed == "" else "decided" if proposed else "none"
        known = None if at is None else next((cid for cid, one in matched.items() if one["number"] == at), None)
        if proposed == "":
            self.fails("asked", field["display_name"])
        if at is not None and not colours:
            self.unchecked.append("核の色：ファイルの色を、別の読み手で確かめていない")
        if proposed:
            verdict = "unknown" if at is None else "unread" if not colours else "right" if proposed == known else "wrong"
            self.record["chosen"].append({"field": field["display_name"], "colour": proposed, "listed": known, "verdict": verdict})
            if verdict == "wrong":
                self.fails("nuclear_colour", f"「{proposed}」を核とした。一覧では「{known}」（{at + 1} 色目）")
        if not self.api.engine:
            self.unchecked.append("核の検出：Fiji がない")
            return
        nuclear = known or proposed
        if not nuclear:
            if self.image["expect"]["answer"] == "automatic" and at is None:
                self.unchecked.append("核の検出：画面が色を選ばず、一覧にも答えがない")
            return
        space.assignments_version = self.api.put(f"/v1/workspaces/{space.wid}/channel-assignments", {"version": space.assignments_version, "assignments": [
            {"channel_id": channel["channel_id"], "stain": channel["stain"], "role": "nuclear" if channel["channel_id"] == nuclear else "measure"} for channel in channels]})["version"]
        web_access.meter().part = "nuclei"
        try:
            space.run("nuclei")
        except build.ApiError as error:
            self.fails("detection", str(error)[:300])
            return
        web_access.meter().part = "outline"
        revision = space.adopted("nuclei")[fid]
        count = len({row["region_id"] for row in self.api.get(f"/v1/revisions/{revision}/region-measurements")["field_tables"][fid]["rows"]})
        empty = "何も写っていない視野" in self.image["kinds"]["look"]
        self.record["nuclei"].append({"field": field["display_name"], "count": count, "colour": nuclear})
        if self.record["answer"] == "outline" and known:
            self.record["answer"] = "automatic"
        if count == 0 and not empty and self.image["expect"]["answer"] == "automatic":
            self.fails("no_nuclei", f"{field['display_name']}：0 個")
        if count and empty:
            self.fails("nuclei_in_nothing", f"{count} 個")
        if count and (labels := self.saved(space, "nuclei", revision, field, nuclear, matched)) is not None and known and nuclear in matched:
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


@contextmanager
def alone(output: Path) -> Iterator[None]:
    """One run at a time in a folder: the second one would delete the analyses of the first as left behind."""
    with (output / "running").open("w") as file:
        if sys.platform != "win32":
            import fcntl

            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("Another run is under way in the output folder") from None
        yield


def newest(results: Path) -> dict[str, dict]:
    """The records by their images: of one that ran twice the last."""
    return {record["id"]: record for record in map(json.loads, results.read_text(encoding="utf-8").splitlines())} if results.is_file() else {}


def run(args, images: list[dict]) -> int:
    """Takes the images through the product, `args.at_once` at the same time. One that fails does not stop the others. A run that was stopped
    goes on with those that have no record yet, on the same state of the product. Where nobody answers any more, each of the images under way
    can be the cause: the next run begins with them, one alone after the other. One that gets no answer then, while the service is there, is
    recorded so, and the others follow. The number of images with a failure; all of them where
    none was there."""
    args.output = args.output.expanduser().resolve()
    if args.output.is_relative_to(ROOT):
        raise SystemExit("The output folder must be outside the checkout")
    (args.output / "outlines").mkdir(parents=True, exist_ok=True)
    results, state, turn = args.output / "results.jsonl", args.output / "product.txt", threading.Lock()
    done = {} if args.again else {ident for ident, record in newest(results).items() if record["answer"] != "absent"}
    silent = args.output / "silent.txt"  # the images that were under way when nobody answered any more
    under_way = set[str]()
    before = {*silent.read_text(encoding="utf-8").split()} if silent.is_file() else set[str]()
    warning, error = ("::warning::", "::error::") if os.environ.get("GITHUB_ACTIONS") else ("", "")

    first: list[BaseException] = []  # why the run ends. The others under way are stopped by it, and say no more than that.

    def ends(api, problem: BaseException) -> None:
        first.append(problem)
        api.ending.set()

    def one(api, image: dict, alone: bool = False) -> None:
        record: dict[str, Any] = {}
        if api.ending.is_set():
            return
        files = [(file.get("path", file["name"]), args.images / image["id"] / file["name"]) for file in image["files"]]
        if missing := [file["name"] for file, (_, path) in zip(image["files"], files, strict=True) if not intact(path, file)]:
            # Its publisher may not answer now. That is said, and says nothing of the product.
            record = {"id": image["id"], "answer": "absent", "nuclei": [], "asked": "none", "failures": [], "unchecked": [f"画像がない：{'、'.join(missing)}"]}
            with turn:
                note(results, record)
                print(f"{warning}{image['id']} was not run: {missing[0]} is not there", flush=True)
            return
        try:
            if shutil.disk_usage(args.output).free < FEWEST_FREE + 3 * args.at_once * sum(path.stat().st_size for _, path in files):
                raise web_access.Away("the disk is nearly full")
            for old in (args.output / "outlines").glob(f"{image['id']}-*.jpg"):
                old.unlink()
            way, started = Way(api, image, files, args.output), time.monotonic()
            way.keep = args.keep
            with turn:
                under_way.add(image["id"])
            try:
                record = way.go()
            except web_access.Silent as problem:
                if not alone:
                    with turn:
                        if not api.ending.is_set():  # else those that were under way are noted
                            ends(api, problem)
                            silent.write_text("\n".join(sorted(before | under_way)), encoding="utf-8")
                    raise
                time.sleep(READY_SECONDS)  # and if the service is away, version_now() ends the run
                way.fails("stopped", f"1 点だけで動かしても、答えがなかった。原因は分からない（{problem}）")
                record = way.said(started)
            if api.failed:
                raise api.failed[0]
            if api.version_now() != version:
                raise web_access.Replaced("the service has another version now: give another folder")
        except BaseException as problem:
            ends(api, problem)  # the others under way end, too, and none is begun
            if kept := record.get("analysis"):  # Nothing will name it.
                left_behind(api, args.output / "open", kept)
            raise
        with turn:
            note(results, record)
            if kept := record.get("analysis"):
                (args.output / "open" / kept).unlink(missing_ok=True)  # else the next run would delete it
            under_way.discard(image["id"])
            if image["id"] in before:
                before.remove(image["id"])
                silent.write_text("\n".join(before), encoding="utf-8")
            print(image["id"], record["answer"], record["nuclei"] and record["nuclei"][0]["count"], [failure["kind"] for failure in record["failures"]] or "ok", f"{record['seconds']} s", flush=True)
            if args.here:
                api.tidy()

    with alone(args.output), product(args) as api:
        version, opened = api.version_now(), args.output / "open"
        kept = state.read_text(encoding="utf-8") if state.is_file() else ""
        # Those that a record names are to stay. The run ended before their numbers were taken away here.
        named = {record.get("analysis") for record in map(json.loads, results.read_text(encoding="utf-8").splitlines())} if results.is_file() else set()
        for path in [*opened.glob("*")]:
            if path.name in named:
                path.unlink()
        if any(opened.glob("*")) and kept.partition(" ")[2] != version.partition(" ")[2]:
            raise SystemExit("The output folder names analyses that are still open at another address: run there once more, or give another folder")
        left_behind(api, opened)  # also those of an earlier version
        if results.is_file() and not (web_access.known(version.split()[0]) and kept == version):
            raise SystemExit("The output folder holds the results of another state of the product, or of one that cannot be told: give another folder")
        state.write_text(version, encoding="utf-8")
        with ThreadPoolExecutor(args.at_once) as together:
            left_over = [image for image in images if image["id"] not in done]
            suspects = [image for image in left_over if image["id"] in before]
            try:
                for image in suspects:
                    together.submit(one, api, image, True).result()
                for own in [together.submit(one, api, image) for image in left_over if image not in suspects]:
                    own.result()
            except web_access.Away:
                if not isinstance(first[0], web_access.Away):
                    raise first[0] from None
                raise SystemExit(f"Stopped: {first[0]}" + (
                    "" if isinstance(first[0], web_access.Replaced) else ". The same command goes on with the images that have no record yet")) from None
            finally:
                if sys.exc_info()[0] is not None:
                    api.ending.set()
                    together.shutdown(cancel_futures=True)
                if left := len([*opened.glob("*")]):
                    print(f"{left} analyses could not be deleted. The next run into this folder deletes them", flush=True)
    sheets(args.output)
    ran = [record for ident, record in newest(results).items() if record["answer"] != "absent" and ident in {image["id"] for image in images}]
    if not ran:  # nothing is known of the product then
        print(f"{error}NOTHING WAS CHECKED: none of the {len(images)} images is there", flush=True)
        return len(images)
    failed = sum(bool(record["failures"]) for record in ran)
    print(f"{len(ran)} of {len(images)} images ran, {failed} with a failure, {sum(bool(record['unchecked']) for record in ran)} with something that was not checked (`report` says what)", flush=True)
    return failed


def report(catalog: dict, output: Path) -> str:
    """The tables of docs/varied-images.md: for each kind the answers and the images with a failure, and every failure."""
    results = newest(output / "results.jsonl")
    images = [image for image in catalog["images"] if image["id"] in results]
    ran = [image for image in images if results[image["id"]]["answer"] != "absent"]
    said = [f"{len(ran)} 点を動かした（選んだのは {len(images)} 点、一覧は {len(catalog['images'])} 点）\n", *([] if ran else ["**何も確かめていない。** 画像が 1 枚もなかった。\n"])]
    expected = Counter((image["expect"]["answer"], results[image["id"]]["answer"]) for image in images)
    said += [f"| 期待した答え | {' | '.join(ANSWERS.values())} |", "|---|" + "---|" * len(ANSWERS),
             *(f"| {ANSWERS[wanted]} | {' | '.join(str(expected[wanted, answer]) for answer in ANSWERS)} |" for wanted in ANSWERS if any(key[0] == wanted for key in expected))]
    asked, decided = ([image for image in images if results[image["id"]]["asked"] == how] for how in ("asked", "decided"))
    chosen = {verdict: [image["id"] for image in decided if verdict in {one["verdict"] for one in results[image["id"]].get("chosen", ())}] for verdict in ("right", "wrong", "unknown", "unread")}
    said.append(f"\n核の色を、画像を開いた時に尋ねる：{len(asked)} 点{'（' + '、'.join(image['id'] for image in asked) + '）' if asked else ''}。画面が選ぶ：{len(decided)} 点。"
                f"一覧と同じ {len(chosen['right'])} 点、違う {len(chosen['wrong'])} 点{'（' + '、'.join(chosen['wrong']) + '）' if chosen['wrong'] else ''}、"
                f"一覧に核の色がない {len(chosen['unknown'])} 点：{'、'.join(chosen['unknown'])}"
                f"{'、別の読み手で確かめていない ' + str(len(chosen['unread'])) + ' 点：' + '、'.join(chosen['unread']) if chosen['unread'] else ''}\n")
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


def estimate(catalog: dict, output: Path) -> str:
    """What the whole list would ask of the service, from the images that have run: those from which the list expects the same answer are taken
    as alike, whatever came out. The higher number takes the longest job of each kind for every one. In dollars at the price that the service
    calculates with (cloud/ledger.py)."""
    from cytellect_api.cloud.ledger import UNIT_USD_PER_SECOND

    results, measured, alike = newest(output / "results.jsonl"), dict[str, list[dict]](), dict[str, list[dict]]()
    for image in catalog["images"]:
        alike.setdefault(image["expect"]["answer"], []).append(image)
        if own := results.get(image["id"], {}).get("asked_of_service"):
            measured.setdefault(image["expect"]["answer"], []).append(own)
    if not any(own["jobs"] for owns in measured.values() for own in owns):
        return "見積もれない：動かした画像がない"
    if any("longest" not in jobs for owns in measured.values() for own in owns for jobs in own["jobs"].values()):
        return "見積もれない：結果が、前の版の道具のもの。別のフォルダーに動かし直す"
    longest: dict[str, float] = {}
    for own in (own for owns in measured.values() for own in owns):
        for kind, jobs in own["jobs"].items():
            longest[kind] = max(longest.get(kind, 0), jobs["longest"])
    kinds, total = {kind: [0.0, 0.0, 0.0] for kind in sorted(longest)}, Counter[str]()
    for answer, owns in measured.items():
        images = alike[answer]
        total["images"] += len(images)
        total["sent"] += sum(file["bytes"] for image in images for file in image["files"])  # that is known
        for what in ("requests", "received"):
            total[what] += round(len(images) * sum(own[what] for own in owns) / len(owns))
        for kind, row in kinds.items():
            jobs, seconds = (len(images) * sum(own["jobs"].get(kind, {what: 0})[what] for own in owns) / len(owns) for what in ("count", "seconds"))
            for at, more in enumerate((jobs, seconds, jobs * longest[kind])):
                row[at] += more
    said = [f"{sum(map(len, measured.values()))} 点から見積もった、一覧の {total['images']} 点", "", "| 仕事 | 回数 | 秒（平均から） | 秒（いちばん長い 1 件から） |", "|---|---|---|---|",
            *(f"| {kind} | {jobs:,.0f} | {low:,.0f} | {high:,.0f} |" for kind, (jobs, low, high) in kinds.items())]
    jobs, low, high = (sum(row[at] for row in kinds.values()) for at in range(3))
    price = UNIT_USD_PER_SECOND["cpu"]
    said += [f"| 合計 | {jobs:,.0f} | {low:,.0f} | {high:,.0f} |", "",
             f"台の費用：{low * price:.2f}〜{high * price:.2f} ドル（CPU の台、1 秒 {price:.8f} ドル）。台が起きる時間は、動かした所で起きた分が、もう秒に入っている。仕事の後に台が待つ時間は、入っていない。"
             "この道具が頼む検出は Fiji で、GPU を使わない。GPU の仕事は見積もらない",
             f"依頼 {total['requests']:,} 回、送る {total['sent'] / 1e6:,.0f} MB、受け取る {total['received'] / 1e6:,.0f} MB",
             "20 通りの実験（scripts/flow_yardsticks.py）は、画像の大きさが違うので、ここからは見積もらない"]
    if left := [answer for answer in ANSWERS if answer in alike and answer not in measured]:
        said.append(f"見積もれない {sum(len(alike[answer]) for answer in left)} 点：同じ答えになるはずの画像を、まだ動かしていない（{'、'.join(ANSWERS[answer] for answer in left)}）")
    return "\n".join(said)


def arguments(**given) -> SimpleNamespace:
    """What `run` needs of the command line, for the tests."""
    return SimpleNamespace(**{"here": True, "api": None, "origin": None, "invite": None, "local": False, "session_file": None, "session_added": False, "at_once": 1, "again": False, "keep": False, **given})
