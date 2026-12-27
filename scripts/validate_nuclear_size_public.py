"""Choice of the nuclear detection scale on public images it was not developed on (docs/public-nuclear-size-validation.md).

``fixtures/public/nuclear-size/manifest.json`` names every source with its licence, address, size and SHA-256, and says
which images were used for development and which only for an evaluation. The evaluation images below were drawn by
``SEED`` from lists of names, before any of them was opened; images and results stay outside the checkout.

    uv run python scripts/validate_nuclear_size_public.py draw --set SET --data DIR    # the images, by name
    uv run python scripts/validate_nuclear_size_public.py build --set SET --data DIR   # their pixels and outlines, to DIR/SET
    uv run python scripts/validate_nuclear_size_public.py run --set SET --data DIR     # both protocols, with Fiji
    uv run python scripts/validate_nuclear_size_public.py score --set SET --data DIR   # results by kind of image

SET is ``evaluation``, ``evaluation-2`` for the one that followed a change of the method, or ``evaluation-3`` for the one
that followed the repair after the independent review: whole images at 10 to 100 times, and windows of them in which a
nucleus is a tenth to two thirds as wide as the window. The archives that the manifest names lie in DIR/SOURCE; of large
files on a server only the plane and the window that are used are read.
``run`` needs CYTELLECT_FIJI_EXECUTABLE. ``run`` and ``score`` read any folder DIR/SET: ID.npz with ``image`` and, if
drawn, ``truth``, and list.json with the kind of every ID.

An annotated image is scored against its drawn outlines: objects matched at IoU above 0.5 and 0.7, the count, the area
of matched objects, the largest object's share of the field, and a gross failure when the count is off by more than a
factor of two or nuclei are found where none is drawn. Images without outlines are judged by eye, blind to the method;
those of ``evaluation-3`` are scored against the detection on one copy, whose size was chosen by eye and written into the
manifest before any method was run (``build`` then needs CYTELLECT_FIJI_EXECUTABLE, too).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import io
import json
import os
import random
import re
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import tifffile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "fixtures/public/nuclear-size/manifest.json"
SEED = 20261225
WINDOW = 2048  # side of the window taken from a scan of a whole section
PROTOCOLS = ("nuclear-size/1.1.0", "nuclear-size/1.2.0", "nuclear-size/1.3.0")
WIDTHS = (0.1, 0.25, 0.4, 0.65)  # of the typical nucleus, as part of the side of a window (evaluation-3)


def names(archive: Path, pattern: str) -> list[str]:
    with zipfile.ZipFile(archive) as z:
        return sorted(n for n in z.namelist() if re.search(pattern, n) and "__MACOSX" not in n)


def chance(source: str) -> random.Random:
    return random.Random(f"{SEED}:{source}")


def draw(data: Path) -> list[dict]:
    """The evaluation images. Reads names, never pixels. One generator per source, so that a source can be left out."""
    found: list[dict] = []

    def take(source: str, kind: str, picks, **more) -> None:
        for image_id, item in picks:
            found.append({"id": f"{source}-{image_id}", "source": source, "kind": kind, **more, **item})

    # Cultured cells: the published test split of one screen, ten fields of a live-cell series.
    items = names(data / "aitslab/test_nuclei.zip", r"/images/.*\.png$")
    take("aitslab", "culture", ((Path(n).stem[-12:], {"member": n, "truth": n.replace("/images/", "/annotations/")
                                                      .replace(".png", "_objects.png")}) for n in items))
    items = names(data / "turku/training_dataset.zip", r"Training_Source/.*\.tif$")
    take("turku", "culture", ((f"{k:02d}", {"member": n, "truth": n.replace("Training_Source", "Training_Target")})
                              for k, n in enumerate(sorted(chance("turku").sample(items, 10)))))
    take("cellbindb", "tissue", mosaics(data, (("ssDNA", 16), ("DAPI", 12), ("mIF", 5)), chance))
    items = names(data / "weizmann/train_v2.zip", r"/images/.*\.tif$")
    take("weizmann", "tissue", ((f"train-{k}", {"file": "train_v2.zip", "member": n, "truth": n.replace("/images/", "/masks/")})
                                for k, n in enumerate(sorted(chance("weizmann").sample(items, 8)))))
    items = names(data / "weizmann/test_regions.zip", r"/images/.*\.tif$")
    take("weizmann", "tissue", ((f"test-{k}", {"file": "test_regions.zip", "member": n,
                                               "truth": n.replace("/images/", "/masks/")}) for k, n in enumerate(items)))
    # Planes of annotated volumes.
    take("ratbrain", "tissue", ((f"z{z}", {"plane": z}) for z in (15, 31, 46)))
    take("zebrafish", "embryo or whole animal", ((f"z{z}", {"plane": z}) for z in (30, 61, 92)))
    items = names(data / "celegans/c_elegans_nuclei.zip", r"/images/.*\.tif$")
    take("celegans", "embryo or whole animal", ((Path(n).stem, {"member": n, "truth": n.replace("/images/", "/masks/"), "plane": 70})
                                                for n in sorted(chance("celegans").sample(items, 4))))
    return found


def draw_again(data: Path) -> list[dict]:
    """The second evaluation, after the first had led to a change of the method: slides of the mouse tissues that the
    first left out, and the files that the manifest lists for it, of sources that had not been used."""
    opened = {image_id for image_id, _ in mosaics(data, (("ssDNA", 16), ("DAPI", 12)), chance)}
    slides = [{"id": f"cellbindb-{image_id}", "source": "cellbindb", "kind": "tissue", **item}
              for image_id, item in mosaics(data, (("ssDNA", 16), ("DAPI", 12)),
                                            lambda source: chance(f"2:{source}"), opened)]
    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"]
    return slides + [{"id": f"{name}-{number}", "source": name, "kind": source["kind"], "listed": number}
                     for name, source in sources.items() if source.get("round") == 2
                     for number in range(len(source["files"]))]


def draw_third() -> list[dict]:
    """The third evaluation, after the repair: the files that the manifest lists for it, of sources used for nothing else."""
    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"]
    return [{"id": f"{name}-{number}", "source": name, "kind": entry.get("kind", source["kind"]), "listed": number}
            for name, source in sources.items() if source.get("round") == 3 for number, entry in enumerate(source["files"])]


def mosaics(data: Path, wanted, generator, opened=frozenset()) -> list[tuple[str, dict]]:
    """Tissue sections: neighbouring 256 px crops of one slide are put back together, one field per slide."""
    tiles: dict[tuple[str, str], dict[tuple[int, int], str]] = {}
    for n in names(data / "cellbindb/CellBinDB.zip", r"^CellBinDB/(DAPI|ssDNA|mIF)/.*-img\.tif$"):
        stain, folder = n.split("/")[1:3]
        if place := re.fullmatch(r"(.+)-x(\d+)_y(\d+)_w256_h256", folder):
            tiles.setdefault((stain, place[1]), {})[int(place[3]), int(place[2])] = n
    found = []
    for stain, count in wanted:
        slides = sorted(slide for kind, slide in tiles if kind == stain and f"{stain}-{slide}" not in opened)
        choose = generator(f"cellbindb-{stain}")
        for slide in sorted(choose.sample(slides, min(count, len(slides)))):
            have = tiles[stain, slide]
            blocks = [[[(y + i * 256, x + j * 256) for j in range(width)] for i in range(height)]
                      for height, width in ((2, 2), (1, 2), (2, 1), (1, 1)) for y, x in sorted(have)]
            whole = [b for b in blocks if all(place in have for row in b for place in row)]
            largest = max(len(b) * len(b[0]) for b in whole)
            block = choose.choice([b for b in whole if len(b) * len(b[0]) == largest])
            found.append((f"{stain}-{slide}", {"mosaic": [[have[place] for place in row] for row in block]}))
    return found


def separate(drawn: np.ndarray) -> np.ndarray:
    """Every piece as a nucleus of its own: in these studies a number mostly only tells neighbours apart."""
    from skimage.measure import label

    return label(drawn.astype(np.int64), connectivity=1)


def put_side_by_side(masks: list[list[np.ndarray]]) -> np.ndarray:
    """The outlines of neighbouring crops as one image. Numbers start again in every crop."""
    last, joined = 0, []
    for row in masks:
        joined.append([])
        for mask in row:
            joined[-1].append(np.where(mask > 0, mask.astype(np.int64) + last, 0))
            last += int(mask.max())
    return np.block(joined)


def read(data: Path, item: dict) -> tuple[np.ndarray, np.ndarray | None]:
    """The pixels of one image, and the outlines drawn for it if there are any, as the source gives them."""
    folder = data / item["source"]
    if "listed" in item:
        entry = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"][item["source"]]["files"][item["listed"]]
        if entry.get("read") == "whole":
            return whole(entry, item["id"])
        image = plane(entry["url"], entry.get("page", 0), entry.get("window"))
        if "channel" in entry:  # a colour picture
            image = image[..., entry["channel"]]
        digest = hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()
        if entry.get("pixels_sha256", digest) != digest:
            raise ValueError(f"{item['id']}: another image than the one evaluated")
        return image, separate(plane(entry["outlines"], entry["page"], None)) if "outlines" in entry else None

    def tiff(archive: str, member: str) -> np.ndarray:
        with zipfile.ZipFile(folder / archive) as z:
            return np.asarray(tifffile.imread(io.BytesIO(z.read(member))))

    if item["source"] == "aitslab":
        from PIL import Image

        with zipfile.ZipFile(folder / "test_nuclei.zip") as z:
            image = np.asarray(Image.open(io.BytesIO(z.read(item["member"]))))
            colours = np.asarray(Image.open(io.BytesIO(z.read(item["truth"]))).convert("RGB")).astype(np.int64)
        # Every drawn object has a colour of its own; the background is black.
        code = colours[..., 0] * 65536 + colours[..., 1] * 256 + colours[..., 2]
        return image, np.unique(np.append(code.ravel(), 0), return_inverse=True)[1][:-1].reshape(code.shape)
    if item["source"] == "cellbindb":
        def put_together(kind: str) -> list[list[np.ndarray]]:
            return [[tiff("CellBinDB.zip", m.replace("-img.", f"-{kind}.")).astype(np.int64) for m in row]
                    for row in item["mosaic"]]
        image = np.block(put_together("img"))
        return image.astype(np.uint8 if image.max() < 256 else np.uint16), put_side_by_side(put_together("instancemask"))
    if item["source"] == "ratbrain":
        volume = "_CCK_6_ACQ_8 #19_019_manual_manual.tif"
        return (tiff("annotations_BIOP.zip", f"images/{volume}")[item["plane"]],
                tiff("annotations_BIOP.zip", f"masks/{volume}")[item["plane"]])
    if item["source"] == "zebrafish":
        # Sixteen crops of 256 px side by side, named by half their offset.
        images, masks, offsets = [], [], ("0000", "0128", "0256", "0384")
        with zipfile.ZipFile(folder / "Embryo3.zip") as z:
            for y in offsets:
                images.append([tifffile.imread(io.BytesIO(z.read(f"Embryo3/image_cropped_{y}_{x}.tif")))[item["plane"]]
                               for x in offsets])
                rows = []
                for x in offsets:
                    header, _, body = z.read(f"Embryo3/labelled_{y}_{x}.nrrd").partition(b"\n\n")
                    if b"type: unsigned short" not in header or b"encoding: raw" not in header:
                        raise ValueError("unexpected label volume")
                    rows.append(separate(np.frombuffer(body, "<u2").reshape(122, 256, 256)[item["plane"]]))
                masks.append(rows)
        return np.block(images), put_side_by_side(masks)
    archive = item.get("file") or {"turku": "training_dataset.zip", "celegans": "c_elegans_nuclei.zip"}[item["source"]]
    image, truth = tiff(archive, item["member"]), tiff(archive, item["truth"])
    return (image[item["plane"]], truth[item["plane"]]) if "plane" in item else (image, truth)


class Remote(io.RawIOBase):
    """A file on a server, read where it is asked for: one plane of a stack of a gigabyte."""

    def __init__(self, url: str) -> None:
        self.url, self.place = url, 0
        self.size = int(self.ask(0, 1)[1].rpartition("/")[2])

    def ask(self, start: int, stop: int) -> tuple[bytes, str]:
        request = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{stop - 1}"})
        for attempt in range(20):
            try:
                with urllib.request.urlopen(request, timeout=120) as answer:
                    data = answer.read()
                    if answer.status == 206 and len(data) == stop - start:
                        return data, answer.headers["Content-Range"]
            except (OSError, http.client.HTTPException):
                if attempt == 19:
                    raise
            time.sleep(min(attempt + 1, 10))
        raise OSError(f"no part of {self.url}")

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.place

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self.place = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self.place, io.SEEK_END: self.size}[whence]
        return self.place

    def readinto(self, buffer) -> int:
        view = memoryview(buffer).cast("B")
        length = max(0, min(len(view), self.size - self.place))
        if length:
            view[:length] = self.ask(self.place, self.place + length)[0]
            self.place += length
        return length


def plane(url: str, page_number: int, window: list[int] | None) -> np.ndarray:
    """One page of a TIFF on a server, or a square window (y, x, side) of it, from the strips or tiles that hold it."""
    with tifffile.TiffFile(io.BufferedReader(Remote(url), 1 << 18)) as tiff:
        page = tiff.pages[page_number]
        assert isinstance(page, tifffile.TiffPage | tifffile.TiffFrame)
        if window is None:
            return page.asarray()
        (y, x, side), columns, colours = window, page.imagewidth, page.samplesperpixel
        height, width = (page.tilelength, page.tilewidth) if page.is_tiled else (page.rowsperstrip, columns)
        found = np.zeros((side, side, colours), page.dtype)
        if page.compression == 1 and not page.is_tiled and len(page.dataoffsets) == 1:
            line = columns * colours * page.dtype.itemsize
            tiff.filehandle.seek(page.dataoffsets[0] + y * line)
            rows = np.frombuffer(tiff.filehandle.read(side * line), page.dtype.newbyteorder(tiff.byteorder))
            found[:] = rows.reshape(side, columns, colours)[:, x:x + side]
        else:
            across = -(-columns // width)
            for row in range(y // height, (y + side - 1) // height + 1):
                for column in range(x // width, (x + side - 1) // width + 1):
                    index = row * across + column
                    tiff.filehandle.seek(page.dataoffsets[index])
                    part = page.decode(tiff.filehandle.read(page.databytecounts[index]), index)[0]
                    part = np.asarray(part).reshape(-1, width, colours)
                    top, left = row * height - y, column * width - x
                    inside = part[max(0, -top):side - top, max(0, -left):side - left]
                    top, left = max(0, top), max(0, left)
                    found[top:top + inside.shape[0], left:left + inside.shape[1]] = inside
        return found[..., 0] if colours == 1 else found


def picture(url: str, name: str, member: str | None) -> np.ndarray:
    """A picture on a server, by itself or in an archive there. TIFF, PNG or WebP."""
    remote = Remote(url)
    if member is None:
        data = remote.ask(0, remote.size)[0]
    else:
        with zipfile.ZipFile(io.BufferedReader(remote, 1 << 20)) as z:
            data = z.read(member)
    if (member or name).lower().endswith((".tif", ".tiff")):
        return np.asarray(tifffile.imread(io.BytesIO(data)))
    from PIL import Image

    return np.asarray(Image.open(io.BytesIO(data)))


def whole(entry: dict, image_id: str) -> tuple[np.ndarray, np.ndarray | None]:
    """The plane of a picture that the manifest names (``index``: its place on the leading axes), and its outlines."""
    def part(array: np.ndarray, **chosen) -> np.ndarray:
        for index in chosen.get("index", []):
            array = array[index]
        if "channel" in chosen:
            array = array[..., chosen["channel"]]
        y, x, side = entry.get("window", (0, 0, max(array.shape)))
        return np.ascontiguousarray(array[y:y + side, x:x + side])

    image = part(picture(entry["url"], entry["name"], entry.get("member")), **entry)
    image = image.astype(image.dtype.newbyteorder("="))
    if hashlib.sha256(image.tobytes()).hexdigest() != entry["pixels_sha256"]:
        raise ValueError(f"{image_id}: another image than the one evaluated")
    return image, part(picture(entry["url"], entry["name"], entry["outlines"])).astype(np.int64) if "outlines" in entry else None


@contextlib.contextmanager
def running_engine(folder: Path) -> Iterator[Path]:
    """One engine for all detections, as the worker keeps it, and the folder for its files."""
    from cytellect_analysis import engine

    engine.configure_bridge_cache(folder / "bridge")
    scratch = folder / "scratch"
    scratch.mkdir(exist_ok=True)
    engine.enable_bridge_session(scratch, idle_seconds=3600, max_requests=400)
    try:
        yield scratch
    finally:
        engine.close_bridge_session()


def reference(image: np.ndarray, side: int, work: Path) -> np.ndarray:
    """The nuclei on the copy that was chosen by eye."""
    from cytellect_analysis.engine import detect_nuclei
    from cytellect_analysis.region_contracts import NuclearDetectorSpec

    with tempfile.TemporaryDirectory(dir=work, prefix="reference-") as folder:
        labels, _ = detect_nuclei(image, NuclearDetectorSpec(), Path(folder) / "engine", os.environ["CYTELLECT_FIJI_EXECUTABLE"],
                                  scratch_root=Path(folder), detection_max_side=side)
    return labels.astype(np.int64)


def typical(areas: np.ndarray) -> float:
    """The area of the nucleus that covers half of what the nuclei cover."""
    areas = np.sort(areas[areas > 0])
    return float(areas[np.searchsorted(np.cumsum(areas), areas.sum() / 2)])


def windows_by_width(images: list[dict], load, seed: str) -> list[dict]:
    """Two windows of every image and width: a nucleus drawn by chance, whole, somewhere in a window of the size in which
    the typical nucleus of the image has that part of the side."""
    choose, out = random.Random(seed), []
    for item in images:
        image, truth = load(item)
        areas = np.bincount(truth.ravel())[1:]
        if not (areas > 0).any():
            continue
        diameter = 2 * np.sqrt(typical(areas) / np.pi)
        for width in WIDTHS:
            side, found = round(diameter / width), 0
            if not 64 <= side <= min(image.shape):
                continue
            for number in choose.sample([int(n) for n in np.flatnonzero(areas) + 1], min(40, int((areas > 0).sum()))):
                rows, columns = np.nonzero(truth == number)
                low = [max(0, int(place.max()) + 1 - side) for place in (rows, columns)]
                high = [min(length - side, int(place.min())) for place, length in zip((rows, columns), image.shape, strict=True)]
                if areas[number - 1] < 0.5 * typical(areas) or low[0] > high[0] or low[1] > high[1]:
                    continue
                y, x = (choose.randint(a, b) for a, b in zip(low, high, strict=True))
                out.append({"id": f"w{round(100 * width)}-{found}-{item['id']}", "source": item["source"],
                            "kind": f"window, nucleus {round(100 * width)} % of its side", "of": item["id"], "window": [y, x, side]})
                found += 1
                if found == 2:
                    break
    return out


def windows(images: list[dict], load, seed: str) -> list[dict]:
    """Square windows of annotated evaluation images: ten with one to three whole nuclei, ten without any."""
    choose, out = random.Random(seed), []
    for kind, wanted in (("1-3 nuclei", 10), ("no nuclei", 10)):
        order = choose.sample(images, len(images))
        for item in order:
            if sum(o["kind"] == kind for o in out) == wanted:
                break
            image, truth = load(item)
            areas = np.bincount(truth.ravel())[1:]
            if not (areas > 0).any() or min(image.shape) < 256:
                continue
            diameter = 2 * np.sqrt(np.median(areas[areas > 0]) / np.pi)
            side = 256 if kind == "no nuclei" else int(np.clip(3 * diameter, 192, min(image.shape)))
            for _ in range(80):
                y, x = (choose.randrange(length - side + 1) for length in image.shape)
                part = truth[y:y + side, x:x + side]
                inside = set(np.unique(part).tolist()) - {0}
                cut = set(np.concatenate([part[0], part[-1], part[:, 0], part[:, -1]]).tolist())
                if (not inside if kind == "no nuclei" else len(inside) <= 3 and inside - cut):
                    out.append({"id": f"{kind.split()[0].replace('-', 'to')}-{item['id']}", "source": item["source"],
                                "kind": kind, "of": item["id"], "window": [y, x, side]})
                    break
    return out


def build(data: Path, name: str) -> None:
    """Every image as DIR/NAME/ID.npz (image, and truth if drawn), then the windows. Goes on where it stopped."""
    folder = data / name
    folder.mkdir(exist_ok=True)
    items = {"evaluation-2": lambda: draw_again(data), "evaluation-3": draw_third}.get(name, lambda: draw(data))()

    def save(image_id: str, image: np.ndarray, truth: np.ndarray | None) -> None:
        if image.ndim != 2 or image.dtype not in (np.uint8, np.uint16) or truth is not None and truth.shape != image.shape:
            raise ValueError(f"{image_id}: {image.shape} {image.dtype}")
        drawn = {}
        if truth is not None:
            numbered = np.unique(np.append(truth.ravel(), 0), return_inverse=True)[1][:-1].reshape(truth.shape)
            drawn["truth"] = numbered.astype(np.uint16)
        np.savez_compressed(folder / f"{image_id}.npz", image=image, **drawn)
        print(image_id, image.shape, image.dtype, hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest(),
              flush=True)

    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"]
    results = data / f"{name}-results"
    results.mkdir(exist_ok=True)
    with running_engine(results) as scratch:
        for item in items:
            if not (folder / f"{item['id']}.npz").exists():
                image, truth = read(data, item)
                if "listed" in item and (side := sources[item["source"]]["files"][item["listed"]].get("reference_side_px")):
                    truth = reference(image, side, scratch)
                save(item["id"], image, truth)

    def load(item: dict) -> tuple[np.ndarray, ...]:
        with np.load(folder / f"{item['id']}.npz") as saved:
            return tuple(saved[key] for key in ("image", "truth"))
    annotated = [item for item in items if "truth" in np.load(folder / f"{item['id']}.npz").files]
    third = name == "evaluation-3"
    part = (windows_by_width(annotated, load, f"{SEED}:3:windows") if third else
            windows(annotated, load, f"{SEED}:2:windows" if name == "evaluation-2" else f"{SEED}:windows"))
    for item in part:
        (image, truth), (y, x, side) = load({"id": item["of"]}), item["window"]
        cut = truth[y:y + side, x:x + side].copy()
        if third:  # slivers at the edge are no nuclei that one could find
            cut[np.bincount(cut.ravel())[cut] < 0.1 * typical(np.bincount(truth.ravel())[1:])] = 0
        save(item["id"], image[y:y + side, x:x + side], cut)
    (folder / "list.json").write_text(json.dumps(items + part, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(items)} images, {len(annotated)} of them with outlines, and {len(part)} windows")


def find(image: np.ndarray, protocol: str, work: Path, executable: str) -> tuple[np.ndarray, dict]:
    """The nuclei as the worker finds them (services/worker/src/cytellect_worker/regions.py)."""
    from cytellect_analysis.engine import detect_nuclei, needs_tiles
    from cytellect_analysis.nuclear_detection import PROTOCOL, PROTOCOL_1_2, detect_sized_nuclei
    from cytellect_analysis.nuclear_scale import automatic_detection_max_side, estimate_nuclear_diameter
    from cytellect_analysis.region_contracts import NuclearDetectorSpec

    def detect(side: int | None, number: int) -> tuple[np.ndarray, dict]:
        return detect_nuclei(image, NuclearDetectorSpec(), work / f"engine-{number}", executable, scratch_root=work.parent,
                             detection_max_side=side, in_tiles=needs_tiles(image.shape, side))

    if protocol in (PROTOCOL_1_2, PROTOCOL):
        labels, _, scale = detect_sized_nuclei(image, detect, protocol=protocol)
    else:
        scale = estimate_nuclear_diameter(image, protocol)
        scale["detection_max_side_px"] = automatic_detection_max_side(image.shape, scale["diameter_px"])
        labels, _ = detect(scale["detection_max_side_px"], 0)
    return labels, scale


def run(folder: Path, results: Path) -> None:
    """Every image with every protocol, in one running engine. Starts where an earlier run stopped."""
    results.mkdir(parents=True, exist_ok=True)
    with running_engine(results) as scratch, (results / "runs.jsonl").open("a", encoding="utf-8") as log:
        for path in sorted(folder.glob("*.npz")):
            image = np.load(path)["image"]
            for protocol in PROTOCOLS:
                target = results / f"{path.stem}.{protocol.split('/')[1]}.npz"
                if target.exists():
                    continue
                with tempfile.TemporaryDirectory(dir=scratch, prefix="field-") as work:
                    started = time.monotonic()
                    labels, scale = find(image, protocol, Path(work), os.environ["CYTELLECT_FIJI_EXECUTABLE"])
                    seconds = time.monotonic() - started
                log.write(json.dumps({"id": path.stem, "protocol": protocol, "nuclei": len(np.unique(labels)) - 1,
                                      "seconds": round(seconds, 3), "scale": scale}) + "\n")
                log.flush()
                np.savez_compressed(target, labels=labels.astype(np.uint16 if labels.max() < 65536 else np.uint32))
            print(path.stem, image.shape, flush=True)


def compare(truth: np.ndarray, found: np.ndarray) -> dict:
    """Object scores of one image. A pair above IoU 0.5 is unique by itself."""
    size_truth, size_found = np.bincount(truth.ravel()), np.bincount(found.ravel())
    drawn, seen = int((size_truth[1:] > 0).sum()), int((size_found[1:] > 0).sum())
    pair, pixels = np.unique(truth.ravel().astype(np.int64) * size_found.size + found.ravel(), return_counts=True)
    a, b = np.divmod(pair, size_found.size)
    both = (a > 0) & (b > 0)
    a, b, pixels = a[both], b[both], pixels[both]
    iou = pixels / (size_truth[a] + size_found[b] - pixels)
    matched = iou > 0.5
    return {"drawn": drawn, "found": seen, "matched_50": int(matched.sum()), "matched_70": int((iou > 0.7).sum()),
            "area_ratio": float(np.median(size_found[b[matched]] / size_truth[a[matched]])) if matched.any() else None,
            "gross": seen > 0 if drawn == 0 else seen == 0 or not 0.5 <= seen / drawn <= 2}


def score(folder: Path, results: Path) -> list[dict]:
    """One row for every image and protocol, and a table by kind of image."""
    kinds = {item["id"]: item["kind"] for item in json.loads((folder / "list.json").read_text(encoding="utf-8"))}
    runs = {(row["id"], row["protocol"]): row
            for row in map(json.loads, (results / "runs.jsonl").read_text(encoding="utf-8").splitlines())}
    rows = []
    for (image_id, protocol), row in sorted(runs.items()):
        saved = np.load(folder / f"{image_id}.npz")
        found = np.load(results / f"{image_id}.{protocol.split('/')[1]}.npz")["labels"].astype(np.int64)
        sizes = np.bincount(found.ravel())[1:]
        rows.append({"id": image_id, "kind": kinds[image_id], "protocol": protocol, "seconds": row["seconds"],
                     "detections": len(row["scale"].get("looks", [0])), "found": row["nuclei"],
                     "largest_share": float(sizes.max(initial=0) / found.size),
                     **(compare(saved["truth"].astype(np.int64), found) if "truth" in saved.files else {})})
    (results / "scores.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    print("kind | images | protocol | gross failures | F1 (IoU 0.5) | F1 (IoU 0.7) | count found / drawn | area | "
          "largest / field | detections | seconds")
    for kind in dict.fromkeys(kinds.values()):
        for protocol in PROTOCOLS:
            part = [row for row in rows if row["kind"] == kind and row["protocol"] == protocol and "drawn" in row]
            if not part:
                continue
            f1 = [np.mean([2 * row[key] / (row["drawn"] + row["found"]) if row["drawn"] + row["found"] else 1.0
                           for row in part]) for key in ("matched_50", "matched_70")]
            counts = [row["found"] / row["drawn"] for row in part if row["drawn"]]
            areas = [row["area_ratio"] for row in part if row["area_ratio"] is not None]
            print(" | ".join([kind, str(len(part)), protocol, str(sum(row["gross"] for row in part)),
                              f"{f1[0]:.3f}", f"{f1[1]:.3f}", f"{np.median(counts):.2f}" if counts else "-",
                              f"{np.median(areas):.2f}" if areas else "-",
                              f"{max(row['largest_share'] for row in part):.3f}",
                              f"{np.mean([row['detections'] for row in part]):.2f}",
                              f"{np.mean([row['seconds'] for row in part]):.2f}"]))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("draw", "build", "run", "score"))
    parser.add_argument("--data", type=Path, required=True, help="folder of the downloaded sources, outside the checkout")
    parser.add_argument("--set", default="evaluation", help="folder in DIR that run and score read")
    arguments = parser.parse_args()
    folder, results = arguments.data / arguments.set, arguments.data / f"{arguments.set}-results"
    if arguments.command == "draw":
        third = arguments.set == "evaluation-3"
        for item in draw_third() if third else (draw_again if arguments.set == "evaluation-2" else draw)(arguments.data):
            print(json.dumps(item, ensure_ascii=False))
    elif arguments.command == "build":
        build(arguments.data, arguments.set)
    elif arguments.command == "run":
        run(folder, results)
    else:
        score(folder, results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
