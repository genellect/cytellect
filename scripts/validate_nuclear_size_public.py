"""Choice of the nuclear detection scale on public images it was not developed on (docs/public-nuclear-size-validation.md).

``fixtures/public/nuclear-size/manifest.json`` names every source with its licence, address, size and SHA-256, and says
which images were used for development and which only for the evaluation. No source serves both. The evaluation images
below were drawn by ``SEED`` from lists of names, before any of them was opened or any method had been chosen; images
and results stay outside the checkout.

    uv run python scripts/validate_nuclear_size_public.py draw --data DIR     # the evaluation images, by name
    uv run python scripts/validate_nuclear_size_public.py build --data DIR    # those with outlines, to DIR/evaluation
    uv run python scripts/validate_nuclear_size_public.py fetch --data DIR    # the planes without outlines, to DIR/evaluation
    uv run python scripts/validate_nuclear_size_public.py run --data DIR      # both protocols, with Fiji (CYTELLECT_FIJI_EXECUTABLE)
    uv run python scripts/validate_nuclear_size_public.py score --data DIR    # results by kind of image

``run`` and ``score`` read DIR/SET (``--set``, evaluation unless told otherwise): ID.npz with ``image`` and, if drawn,
``truth``, and list.json with the kind of every ID. An annotated image is scored against its drawn outlines: objects matched at IoU above 0.5 and 0.7, the count, the area of
matched objects, the largest object's share of the field, and a gross failure when the count is off by more than a factor
of two or nuclei are found where none is drawn. Images without outlines are judged by eye, blind to the method.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import random
import re
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import tifffile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "fixtures/public/nuclear-size/manifest.json"
SEED = 20261225
WINDOW = 2048  # side of the window taken from a scan of a whole section
PROTOCOLS = ("nuclear-size/1.1.0", "nuclear-size/1.2.0")


def names(archive: Path, pattern: str) -> list[str]:
    with zipfile.ZipFile(archive) as z:
        return sorted(n for n in z.namelist() if re.search(pattern, n) and "__MACOSX" not in n)


def draw(data: Path) -> list[dict]:
    """The evaluation images. Reads names, never pixels. One generator per source, so that a source can be left out."""
    found: list[dict] = []

    def take(source: str, kind: str, picks, **more) -> None:
        for image_id, item in picks:
            found.append({"id": f"{source}-{image_id}", "source": source, "kind": kind, **more, **item})

    def rng(source: str) -> random.Random:
        return random.Random(f"{SEED}:{source}")

    # Cultured cells: the published test split of one screen, ten fields of a live-cell series.
    items = names(data / "aitslab/test_nuclei.zip", r"/images/.*\.png$")
    take("aitslab", "culture", ((Path(n).stem[-12:], {"member": n, "truth": n.replace("/images/", "/annotations/")
                                                      .replace(".png", "_objects.png")}) for n in items))
    items = names(data / "turku/training_dataset.zip", r"Training_Source/.*\.tif$")
    take("turku", "culture", ((f"{k:02d}", {"member": n, "truth": n.replace("Training_Source", "Training_Target")})
                              for k, n in enumerate(sorted(rng("turku").sample(items, 10)))))
    # Tissue sections: neighbouring 256 px crops of one slide are put back together, one field per slide.
    tiles: dict[tuple[str, str], dict[tuple[int, int], str]] = {}
    for n in names(data / "cellbindb/CellBinDB.zip", r"^CellBinDB/(DAPI|ssDNA|mIF)/.*-img\.tif$"):
        stain, folder = n.split("/")[1:3]
        if place := re.fullmatch(r"(.+)-x(\d+)_y(\d+)_w256_h256", folder):
            tiles.setdefault((stain, place[1]), {})[int(place[3]), int(place[2])] = n
    for stain, count in (("ssDNA", 16), ("DAPI", 12), ("mIF", 5)):
        slides = sorted(slide for kind, slide in tiles if kind == stain)
        choose = rng(f"cellbindb-{stain}")
        for slide in sorted(choose.sample(slides, min(count, len(slides)))):
            have = tiles[stain, slide]
            blocks = [[[(y + i * 256, x + j * 256) for j in range(width)] for i in range(height)]
                      for height, width in ((2, 2), (1, 2), (2, 1), (1, 1)) for y, x in sorted(have)]
            whole = [b for b in blocks if all(place in have for row in b for place in row)]
            largest = max(len(b) * len(b[0]) for b in whole)
            block = choose.choice([b for b in whole if len(b) * len(b[0]) == largest])
            take("cellbindb", "tissue", [(f"{stain}-{slide}", {"mosaic": [[have[place] for place in row] for row in block]})])
    items = names(data / "weizmann/train_v2.zip", r"/images/.*\.tif$")
    take("weizmann", "tissue", ((f"train-{k}", {"file": "train_v2.zip", "member": n, "truth": n.replace("/images/", "/masks/")})
                                for k, n in enumerate(sorted(rng("weizmann").sample(items, 8)))))
    items = names(data / "weizmann/test_regions.zip", r"/images/.*\.tif$")
    take("weizmann", "tissue", ((f"test-{k}", {"file": "test_regions.zip", "member": n,
                                               "truth": n.replace("/images/", "/masks/")}) for k, n in enumerate(items)))
    # Planes of annotated volumes.
    take("ratbrain", "tissue", ((f"z{z}", {"plane": z}) for z in (15, 31, 46)))
    take("zebrafish", "embryo or whole animal", ((f"z{z}", {"plane": z}) for z in (30, 61, 92)))
    items = names(data / "celegans/c_elegans_nuclei.zip", r"/images/.*\.tif$")
    take("celegans", "embryo or whole animal", ((Path(n).stem, {"member": n, "truth": n.replace("/images/", "/masks/"), "plane": 70})
                                                for n in sorted(rng("celegans").sample(items, 4))))
    return found + without_outlines()


def without_outlines() -> list[dict]:
    """The other evaluation images: the manifest holds the files drawn from the lists of each study."""
    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"]
    return [{"id": f"{source}-{number}", "source": source, "kind": kind, "file": entry["name"]}
            for source, kind in (("rpe1", "culture"), ("idr0160", "culture"), ("idr0123", "high magnification"),
                                 ("cellcyclenet-60x", "high magnification"), ("cellcyclenet-40x", "high magnification"),
                                 ("mouse-liver", "tissue"), ("mouse-muscle", "tissue"), ("mouse-tumour", "tissue"),
                                 ("mouse-pancreas", "tissue"), ("squid-retina", "tissue"))
            for number, entry in enumerate(sources[source]["files"])]


def read(data: Path, item: dict) -> tuple[np.ndarray, np.ndarray]:
    """The pixels and the drawn outlines of one annotated image, as the source gives them."""
    folder = data / item["source"]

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
        masks, last = put_together("instancemask"), 0
        for row in masks:
            for mask in row:  # numbers start again in every crop
                mask[mask > 0] += last
                last = max(last, int(mask.max()))
        return image.astype(np.uint8 if image.max() < 256 else np.uint16), np.block(masks)
    if item["source"] == "ratbrain":
        volume = "_CCK_6_ACQ_8 #19_019_manual_manual.tif"
        return (tiff("annotations_BIOP.zip", f"images/{volume}")[item["plane"]],
                tiff("annotations_BIOP.zip", f"masks/{volume}")[item["plane"]])
    if item["source"] == "zebrafish":
        images, masks = [], []
        with zipfile.ZipFile(folder / "Embryo3.zip") as z:
            for y in ("0000", "0256"):
                images.append([tifffile.imread(io.BytesIO(z.read(f"Embryo3/image_cropped_{y}_{x}.tif")))[item["plane"]]
                               for x in ("0000", "0256")])
                rows = []
                for x in ("0000", "0256"):
                    header, _, body = z.read(f"Embryo3/labelled_{y}_{x}.nrrd").partition(b"\n\n")
                    if b"type: unsigned short" not in header or b"encoding: raw" not in header:
                        raise ValueError("unexpected label volume")
                    plane = np.frombuffer(body, "<u2").reshape(122, 256, 256)[item["plane"]].astype(np.int64)
                    rows.append(np.where(plane > 0, plane + 100_000 * (2 * (y != "0000") + (x != "0000")), 0))
                masks.append(rows)
        return np.block(images), np.block(masks)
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
        for attempt in range(8):
            try:
                with urllib.request.urlopen(request, timeout=120) as answer:
                    data = answer.read()
                    if answer.status == 206 and len(data) == stop - start:
                        return data, answer.headers["Content-Range"]
            except OSError:
                if attempt == 7:
                    raise
            time.sleep(attempt + 1)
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


def fetch(data: Path) -> None:
    """The planes of the evaluation images that have no outlines. The manifest says which, and their SHA-256."""
    folder = data / "evaluation"
    folder.mkdir(parents=True, exist_ok=True)
    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"]
    added = []
    for item in without_outlines():
        entry = next(f for f in sources[item["source"]]["files"] if f["name"] == item["file"])
        target = folder / f"{item['id']}.npz"
        if not target.exists():
            image = plane(entry["url"], entry.get("page", 0), entry.get("window"))
            if "channel" in entry:  # a colour picture
                image = image[..., entry["channel"]]
            np.savez_compressed(target, image=image)
        image = np.load(target)["image"]
        digest = hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()
        if entry.get("pixels_sha256", digest) != digest:
            raise SystemExit(f"{item['id']}: another image than the one evaluated")
        print(item["id"], image.shape, image.dtype, digest, flush=True)
        added.append({key: item[key] for key in ("id", "source", "kind")})
    listed = folder / "list.json"
    known = json.loads(listed.read_text(encoding="utf-8")) if listed.exists() else []
    known = [item for item in known if item["id"] not in {new["id"] for new in added}]
    listed.write_text(json.dumps(known + added, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def windows(images: list[dict], load) -> list[dict]:
    """Square windows of annotated evaluation images: ten with one to three whole nuclei, ten without any."""
    choose, out = random.Random(f"{SEED}:windows"), []
    for kind, wanted in (("1-3 nuclei", 10), ("no nuclei", 10)):
        order = choose.sample(images, len(images))
        for item in order:
            if sum(o["kind"] == kind for o in out) == wanted:
                break
            image, truth = load(item)
            areas = np.bincount(truth.ravel())[1:]
            if truth is None or not (areas > 0).any() or min(image.shape) < 256:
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


def build(data: Path) -> None:
    """Every annotated image as DIR/evaluation/ID.npz (image, truth), then the windows of them."""
    folder = data / "evaluation"
    folder.mkdir(exist_ok=True)
    annotated = [item for item in draw(data) if "truth" in item or "mosaic" in item or "plane" in item]

    def save(name: str, image: np.ndarray, truth: np.ndarray) -> None:
        if image.ndim != 2 or image.shape != truth.shape or image.dtype not in (np.uint8, np.uint16):
            raise ValueError(f"{name}: {image.shape} {image.dtype}, outlines {truth.shape}")
        numbered = np.unique(np.append(truth.ravel(), 0), return_inverse=True)[1][:-1].reshape(truth.shape)
        np.savez_compressed(folder / f"{name}.npz", image=image, truth=numbered.astype(np.uint16))

    for item in annotated:
        save(item["id"], *read(data, item))
    part = windows(annotated, lambda item: tuple(np.load(folder / f"{item['id']}.npz")[k] for k in ("image", "truth")))
    for item in part:
        whole, (y, x, side) = np.load(folder / f"{item['of']}.npz"), item["window"]
        save(item["id"], *(whole[k][y:y + side, x:x + side] for k in ("image", "truth")))
    (folder / "list.json").write_text(json.dumps(annotated + part, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(annotated)} annotated images and {len(part)} windows")


def find(image: np.ndarray, protocol: str, work: Path, executable: str) -> tuple[np.ndarray, dict]:
    """The nuclei as the worker finds them (services/worker/src/cytellect_worker/regions.py)."""
    from cytellect_analysis.engine import detect_nuclei
    from cytellect_analysis.nuclear_detection import PROTOCOL, detect_sized_nuclei
    from cytellect_analysis.nuclear_scale import automatic_detection_max_side, estimate_nuclear_diameter
    from cytellect_analysis.region_contracts import NuclearDetectorSpec

    def detect(side: int | None, number: int) -> tuple[np.ndarray, dict]:
        return detect_nuclei(image, NuclearDetectorSpec(), work / f"engine-{number}", executable, scratch_root=work.parent,
                             detection_max_side=side)

    if protocol == PROTOCOL:
        labels, _, scale = detect_sized_nuclei(image, detect)
    else:
        scale = estimate_nuclear_diameter(image, protocol)
        scale["detection_max_side_px"] = automatic_detection_max_side(image.shape, scale["diameter_px"])
        labels, _ = detect(scale["detection_max_side_px"], 0)
    return labels, scale


def run(folder: Path, results: Path) -> None:
    """Every image with every protocol, in one running engine. Starts where an earlier run stopped."""
    from cytellect_analysis import engine

    results.mkdir(parents=True, exist_ok=True)
    engine.configure_bridge_cache(results / "bridge")
    scratch = results / "scratch"
    scratch.mkdir(exist_ok=True)
    engine.enable_bridge_session(scratch, idle_seconds=3600, max_requests=400)
    with (results / "runs.jsonl").open("a", encoding="utf-8") as log:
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
    engine.close_bridge_session()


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
    parser.add_argument("command", choices=("draw", "build", "fetch", "run", "score"))
    parser.add_argument("--data", type=Path, required=True, help="folder of the downloaded sources, outside the checkout")
    parser.add_argument("--set", default="evaluation", help="folder in DIR that run and score read")
    arguments = parser.parse_args()
    folder, results = arguments.data / arguments.set, arguments.data / f"{arguments.set}-results"
    if arguments.command == "draw":
        for item in draw(arguments.data):
            print(json.dumps(item, ensure_ascii=False))
    elif arguments.command == "build":
        build(arguments.data)
    elif arguments.command == "fetch":
        fetch(arguments.data)
    elif arguments.command == "run":
        run(folder, results)
    else:
        score(folder, results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
