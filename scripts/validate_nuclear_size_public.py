"""Choice of the nuclear detection scale on public images it was not developed on (docs/public-nuclear-size-validation.md).

``fixtures/public/nuclear-size/manifest.json`` names every source with its licence, address, size and SHA-256, and says
which images were used for development and which only for the evaluation. No source serves both. The evaluation images
below were drawn by ``SEED`` from lists of names, before any of them was opened or any method had been chosen; images
and results stay outside the checkout.

    uv run python scripts/validate_nuclear_size_public.py draw --data DIR    # the evaluation images, by name

An annotated image is scored against its drawn outlines: objects matched at IoU above 0.5 and 0.7, the count, the area of
matched objects, the largest object's share of the field, and a gross failure when the count is off by more than a factor
of two or nuclei are found where none is drawn. Images without outlines are judged by eye, blind to the method.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "fixtures/public/nuclear-size/manifest.json"
SEED = 20261225
WINDOW = 2048  # side of the window taken from a scan of a whole section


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
    # Without outlines: the manifest holds the files drawn from the lists of each study.
    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources"]
    for source, kind in (("rpe1", "culture"), ("idr0160", "culture"), ("idr0123", "high magnification"),
                         ("cellcyclenet-60x", "high magnification"), ("cellcyclenet-40x", "high magnification"),
                         ("mouse-liver", "tissue"), ("mouse-muscle", "tissue"), ("mouse-tumour", "tissue"),
                         ("mouse-pancreas", "tissue"), ("squid-retina", "tissue")):
        take(source, kind, ((str(k), {"file": f["name"]}) for k, f in enumerate(sources[source]["files"])))
    return found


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("draw",))
    parser.add_argument("--data", type=Path, required=True, help="folder of the downloaded sources, outside the checkout")
    arguments = parser.parse_args()
    for item in draw(arguments.data):
        print(json.dumps(item, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
