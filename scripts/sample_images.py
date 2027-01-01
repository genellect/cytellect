"""The images of 「見本の画像で試す」 (apps/web/public/samples/try): crops of public images, one ZIP for each set.

    python scripts/sample_images.py make      # fetches the public files, chooses the windows, writes the ZIPs and sets.json
    python scripts/sample_images.py check     # compares the ZIPs with the public files

The rule by which a window is chosen is the same for every set, and was fixed before its windows were analysed. The percentile of 2. came
later (2027-01-01): in one field of S-BIAD1013 a saturated blob had set the threshold so high that the nuclei hardly counted, and the window
showed the blob. The 99.9th percentile was tried first and changed no window, as the blob covers 0.14 % of the field. The 99th was taken from
the brightness of that field alone (the nuclei cover about 2 %), before anybody saw which windows it gives or what is detected in them.

1. Two groups and the first three replicates of the study (wells or plates where it has no others); of each, the first field that is there, by name.
2. What is brighter than the threshold of Otsu over all of the nuclear stain of the field counts as stained. Values above the 99th
   percentile of the field count as that percentile for it: a bright blob that covers less than 1 % does not move the threshold.
3. The window of 640 × 640 px, moved by 64 px, in which most is stained; of two alike, the first row and column.

Pixel values are those of the public file. Nothing is looked at in the outlines or the values that the product finds in them: when a set
does not suit, another study takes its place, not another window.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import tifffile
from PIL import Image
from skimage.filters import threshold_otsu

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow_files as ff  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "apps/web/public/samples/try"
LISTED = json.loads((ROOT / "fixtures/public/flow/experiments.json").read_text(encoding="utf-8"))
# BBBC013 is not among the listed experiments. Its images are 8-bit BMPs in one archive.
LISTED["studies"]["BBBC013"] = {
    "title": "Human U2OS cells cytoplasm–nucleus translocation", "page": "https://bbbc.broadinstitute.org/BBBC013", "licence": "CC BY 3.0",
    "citation": "Image set BBBC013v1 provided by Ilya Ravkin, available from the Broad Bioimage Benchmark Collection (Ljosa et al., Nature Methods, 2012)."}
LISTED["sources"]["fkhr"] = {"study": "BBBC013", "url": "https://data.broadinstitute.org/bbbc/BBBC013/BBBC013_v1_images_bmp.zip",
                             "member": "BBBC013_v1_images_bmp/Channel{colour}-{number}-{row}-{column}.BMP"}
LICENCES = {"CC0": "https://creativecommons.org/publicdomain/zero/1.0/", "CC BY 3.0": "https://creativecommons.org/licenses/by/3.0/",
            "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/"}
SPDX = {"CC0": "CC0-1.0", "CC BY 3.0": "CC-BY-3.0", "CC BY 4.0": "CC-BY-4.0"}
SIDE, STEP = 640, 64
RULE = ("Of each field the window of 640 x 640 px, moved by 64 px, in which the nuclear stain covers most. Stained is what lies above Otsu's "
        "threshold of the field, for which values above its 99th percentile count as that percentile.")
CHANGED = ("2027-01-01: the percentile was added for every set, before its windows and detections were seen. A saturated blob in Palbociclib_Rep3 "
           "had raised the threshold so far that the nuclei hardly counted. The 99.9th was tried first and changed no window: the blob covers "
           "0.14 % of the field. With the 99th, ActD 1uM_Rep3, PBS_Rep1 and Palbociclib_Rep3 changed.")


def first_fields(experiment: str, names: dict[str, str]) -> list[dict]:
    """The first field of each group and replicate of an experiment that is already listed, and where its planes lie."""
    found, taken = [], set()
    files = next(item for item in LISTED["experiments"] if item["id"] == experiment)["files"]
    for file in sorted(files, key=lambda item: item["path"]):
        key = (file.get("group"), file.get("unit"))
        if key[0] in names and key not in taken:
            taken.add(key)
            found.append({"name": f"{names[key[0]]}_{key[1]}", "of": file["of"]})
    return found


def fkhr() -> list[dict]:
    """The wells without a drug and those with 150 nM wortmannin, the study's negative and positive control, in the first rows of its plate
    (BBBC013_v1_platemap_wortmannin.txt). It is one plate, and its folder says so: the three wells of a group are three images of one experiment."""
    return [{"name": f"Plate1/{group}_{number}", "of": [["fkhr", {"colour": colour, "number": f"{12 * (number - 1) + int(column):02d}", "row": row, "column": column}] for colour in ("2", "1")]}
            for group, column in (("Control", "01"), ("Wortmannin", "12")) for number, row in enumerate("ABC", 1)]


def edu() -> list[dict]:
    """Groups as the study's own table of wells names them (Primary_analysis.xlsx): 「PBS Control」 and 「CDK4/6 Inhibitor Control」, which
    is 1 µM palbociclib for 72 hours. A plate is a replicate; of each, the first well of the group and the first field that is
    there. Well B04 of plate 1093684368 has no field 1, neither in the folder nor in the study's list of files."""
    return [{"name": f"{group}_Rep{number}", "of": [["edu", {"plate": plate, "well": well, "field": field, "colour": colour}]
                                                     for colour in ("A01Z01C01", "A02Z01C04")]}
            for number, plate, pbs in ((1, "1093684368", "2"), (2, "1093684382", "1"), (3, "1093684412", "1"))
            for group, well, field in (("PBS", "B04", pbs), ("Palbociclib", "B02", "1"))]


def actd() -> list[dict]:
    fields = first_fields("F09", {"Untreated": "Untreated", "ActD1": "ActD 1uM"})
    for field in fields:
        _fbl, npm1, rna, hoechst = (take[:2] for take in field.pop("of"))
        field["of"] = [hoechst, npm1, rna]
    return fields


SETS = {
    "nucleoli": {"folder": "見本：核小体と ActD", "study": "6643470", "colours": ["Hoechst", "NPM1", "5-EU"], "um": 0.1625, "fields": actd},
    "fkhr": {"folder": "見本：FKHR と Wortmannin", "study": "BBBC013", "colours": ["DRAQ", "FKHR-EGFP"], "um": None, "fields": fkhr},
    "edu": {"folder": "見本：EdU と Palbociclib", "study": "S-BIAD1013", "colours": ["Hoechst", "EdU"], "um": None, "fields": edu},
}


def most_stained(plane: np.ndarray) -> tuple[list[int], float]:
    """The window of the rule, and how much of it is stained."""
    threshold = threshold_otsu(np.minimum(plane, np.percentile(plane, 99).astype(plane.dtype)))
    best, sums = (-1.0, 0, 0), np.pad(np.cumsum(np.cumsum(plane > threshold, 0), 1), ((1, 0), (1, 0)))
    for top in range(0, plane.shape[0] - SIDE + 1, STEP):
        for left in range(0, plane.shape[1] - SIDE + 1, STEP):
            part = (sums[top + SIDE, left + SIDE] - sums[top, left + SIDE] - sums[top + SIDE, left] + sums[top, left]) / SIDE ** 2
            if part > best[0]:
                best = (float(part), top, left)
    return [best[1], best[2], SIDE, SIDE], round(best[0], 4)


@functools.lru_cache(maxsize=1)
def public(url: str) -> bytes:
    return ff.ask(url)


def whole(take: list) -> np.ndarray:
    """The plane of a colour as it lies on the server, fetched with the whole of its file."""
    source, index = LISTED["sources"][take[0]], take[1]
    if "member" in source:
        with zipfile.ZipFile(io.BytesIO(public(source["url"]))) as held:
            return np.asarray(Image.open(io.BytesIO(held.read(source["member"].format(**index)))))
    shape = index.get("shape", source["shape"])
    return np.frombuffer(public(ff.address(source, index)[0]), source["dtype"], int(np.prod(shape)), index.get("at", source["at"])).reshape(shape)


def cut(take: list, window: list[int]) -> np.ndarray:
    top, left, height, width = window
    plane = whole(take)[top:top + height, left:left + width]
    return np.ascontiguousarray(plane, plane.dtype.newbyteorder("="))


def made(name: str, field: dict, kept: Path | None) -> tuple[dict, list[np.ndarray]]:
    """The entry of a field in the record, and its crops. `kept`: a folder where both stay, so that a broken fetch goes on."""
    if kept and (held := kept / f"{name}-{field['name'].replace('/', '-')}.npz").is_file():
        with np.load(held) as file:
            return json.loads(str(file["entry"])), list(file["planes"])
    window, part = most_stained(whole(field["of"][0]))
    crops = [cut(take, window) for take in field["of"]]
    entry = {"file": f"{field['name']}.ome.tif", "of": [[*take, window] for take in field["of"]], "stained": part, "pixels": ff.pixels(crops)}
    if kept:
        np.savez(held, entry=json.dumps(entry), planes=np.stack(crops))
    return entry, crops


def ome(listed: dict, file: dict, planes: list[np.ndarray]) -> bytes:
    """What the file says of itself: the colours, the size of a pixel where the public file has it, and where it is from."""
    height, width = planes[0].shape
    size = "".join(f' PhysicalSize{axis}="{listed["um"]}" PhysicalSize{axis}Unit="µm"' for axis in "XY") if listed["um"] else ""
    colours = "".join(f'<Channel ID="Channel:0:{number}" Name="{escape(name)}" SamplesPerPixel="1"/>' for number, name in enumerate(listed["colours"]))
    return ('<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
            f'<Image ID="Image:0" Name="{escape(Path(file["file"]).name.split(".")[0])}"><Description>{escape(listed["citation"])} {listed["licence"]}, {listed["licence_page"]}</Description>'
            f'<Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="{planes[0].dtype.name}" SizeX="{width}" SizeY="{height}" SizeC="{len(listed["colours"])}" SizeZ="1" SizeT="1"{size}>'
            f'{colours}<TiffData/></Pixels></Image></OME>').encode()


def packed(listed: dict, files: list[tuple[dict, list[np.ndarray]]], path: Path) -> None:
    with zipfile.ZipFile(path, "w") as out:  # The images are packed already.
        for entry, planes in files:
            data = io.BytesIO()
            tifffile.imwrite(data, np.stack(planes), photometric="minisblack", compression="zlib", compressionargs={"level": 9}, predictor=True,
                             description=ome(listed, entry, planes), metadata=None, software=False)
            out.writestr(zipfile.ZipInfo(f"{listed['folder']}/{entry['file']}", (2026, 1, 1, 0, 0, 0)), data.getvalue())


def make(folder: Path, kept: Path | None) -> None:
    sets = []
    for name, what in SETS.items():
        study, files = LISTED["studies"][what["study"]], []
        for field in what["fields"]():
            files.append(made(name, field, kept))
            print(name, json.dumps(files[-1][0], ensure_ascii=False), flush=True)
        listed = {"id": name, "folder": what["folder"], "title": study["title"], "page": study["page"], "licence": study["licence"], "licence_page": LICENCES[study["licence"]],
                  "citation": study["citation"], "colours": what["colours"], "um": what["um"], "files": [entry for entry, _ in files]}
        packed(listed, files, folder / f"{name}.zip")
        sets.append({**listed, "sha256": hashlib.sha256((folder / f"{name}.zip").read_bytes()).hexdigest()})
    record = {"schema": "cytellect-sample-images/1", "script": "scripts/sample_images.py", "side": SIDE, "step": STEP, "rule": RULE, "rule_changed": CHANGED,
              "changes": "A window of each public image, its colours in one OME-TIFF with a new name. Pixel values are those of the public file.", "sets": sets}
    (folder / "sets.json").write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if folder == FOLDER:  # scripts/check_public_tree.py lets no other image data into the repository.
        registry = ROOT / "fixtures/public/allowlist.json"
        allowed = json.loads(registry.read_text(encoding="utf-8"))
        allowed.update({(FOLDER / f"{one['id']}.zip").relative_to(ROOT).as_posix(): {"sha256": one["sha256"], "source": one["page"], "license": SPDX[one["licence"]]} for one in sets})
        registry.write_text(json.dumps(allowed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def check(folder: Path) -> None:
    """The pixels in the ZIPs, against those that lie at the recorded places on the servers now."""
    for listed in json.loads((folder / "sets.json").read_text(encoding="utf-8"))["sets"]:
        with zipfile.ZipFile(folder / f"{listed['id']}.zip") as held:
            for entry in listed["files"]:
                ours = tifffile.imread(io.BytesIO(held.read(f"{listed['folder']}/{entry['file']}")))
                theirs = [cut(take[:2], take[2]) for take in entry["of"]]
                if not np.array_equal(ours, np.stack(theirs)) or ff.pixels(theirs) != entry["pixels"]:
                    raise SystemExit(f"{listed['id']} {entry['file']}: not the pixels of the public file")
                print(listed["id"], entry["file"], "as published", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["make", "check"])
    parser.add_argument("--folder", type=Path, default=FOLDER)
    parser.add_argument("--kept", type=Path, help="a folder outside the checkout for the crops of a fetch that may break")
    asked = parser.parse_args()
    if asked.step == "make":
        asked.folder.mkdir(parents=True, exist_ok=True)
        make(asked.folder, asked.kept)
    else:
        check(asked.folder)
