"""Varied real public images: the list of them, fetching them, and drawing images that nobody has looked at yet.

    python3 scripts/variety.py check
    python3 scripts/variety.py fetch --output <outside the checkout> [--id Z01 …] [--kind 飽和 …]
    python3 scripts/variety.py draw --count 30 --seed 7
    uv run python scripts/variety.py run --here --images <where fetch put them> --output <outside the checkout> [--id …] [--ci]
    uv run python scripts/variety.py run --api http://127.0.0.1:8001 --invite <code> --images … --output …
    uv run python scripts/variety.py run --api https://app.example --session-added --at-once 4 --images … --output …
    uv run python scripts/variety.py report --output <that of run>
    uv run python scripts/variety.py estimate --output <that of a run with a few images>

`fixtures/public/variety/catalog.json` names what each image shows, where it comes from and the answer that is expected of
the product; `sources.json` names public files to draw from. No image is kept in the repository (docs/varied-images.md).
"""
import argparse
import collections
import datetime
import hashlib
import http.client
import io
import json
import random
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "fixtures/public/variety"
ANSWERS = {"automatic", "outline", "part", "aside"}
LICENCES = {"CC0", "CC BY 3.0", "CC BY 4.0", "CC BY-SA 4.0", "パブリックドメイン"}
AXES = ("target", "mode", "file", "look")
SHARE = 5  # Of the images chosen by hand, one source has a fifth at most.
IN_CI = 60_000_000  # bytes of the images that the CI takes
STEP = 8 * 1024 * 1024
SILENCE = 30  # seconds that a host may say nothing
AT_ONCE = 8  # hosts
BROKEN = (OSError, EOFError, http.client.HTTPException, zlib.error, zipfile.BadZipFile)


def load(name: str) -> dict:
    return json.loads((FOLDER / name).read_text(encoding="utf-8"))


def plain(name: str) -> bool:
    """Whether a file or a folder of this name stays where it is put."""
    return bool(re.fullmatch(r"[^/\\:\x00-\x1f]+", name)) and name not in (".", "..")


def questions(catalog: dict) -> collections.Counter:
    """How many images a rule chose for each question."""
    return collections.Counter(image["chosen_for"] for image in catalog["images"] if "chosen_for" in image)


def problems(catalog: dict) -> list[str]:
    """What is wrong with the list: its form, its kinds, and the share of one source among the images chosen by hand."""
    images, found = catalog["images"], []
    for name, count in collections.Counter(image["id"] for image in images).items():
        if count > 1:
            found.append(f"{name}: listed {count} times")
    for image in images:
        name = image["id"]
        if not plain(name):  # It names a folder.
            found.append(f"{name}: not the name of a folder")
        if image["expect"]["answer"] not in ANSWERS or not image["expect"]["why"]:
            found.append(f"{name}: no expected answer with its reason")
        if "chosen_for" in image and (image["chosen_for"] not in catalog["chosen_for"] or "draw" in image):
            found.append(f"{name}: chosen for a question that is not listed, or drawn as well")
        if image["licence"] not in LICENCES:
            found.append(f"{name}: licence {image['licence']}")
        # A drawn image is listed with its answer before the product sees it: `seen` is false until then.
        if not isinstance(image["seen"], bool) or not re.fullmatch(r"\d{4}-\d\d-\d\d", image["decided"]):
            found.append(f"{name}: when its answer was decided")
        lot = image.get("draw", {"seed": 0, "drawn": image["decided"]})
        if not (isinstance(lot, dict) and isinstance(lot.get("seed"), int) and re.fullmatch(r"\d{4}-\d\d-\d\d", str(lot.get("drawn")))):
            found.append(f"{name}: the draw it comes from")
        for file in image["files"]:
            if not (re.fullmatch(r"[0-9a-f]{64}", file["sha256"]) and file["bytes"] > 0 and file["url"].startswith("https://")
                    and plain(file["name"]) and all(map(plain, file.get("path", file["name"]).split("/")))):
                found.append(f"{name}: {file['name']}")
        colours = image.get("colours")
        if colours is not None and not (len(colours) == image["channels"] and image.get("colours_why")) or "exception" in image and not image["exception"].get("why"):
            found.append(f"{name}: what is right for this image alone has no reason")
        if "colours_not_in_file" in image and colours is None:
            found.append(f"{name}: names that are not in the file, and none is listed")
        if "resolution_um" in image and image["pixel_size_um"] is not None:
            found.append(f"{name}: a resolution beside the recorded size of a pixel")
        if any("part_of" in file and file["part_of"] not in [other["name"] for other in image["files"]] for file in image["files"]):
            found.append(f"{name}: a file is part of one that is not listed")
        # Which colour shows the nuclei, counted from 0 over the files in their order; none where nobody knows.
        if "nuclei" in image and not (isinstance(image["nuclei"], int) and image["nuclei"] >= 0):
            found.append(f"{name}: the colour of the nuclei")
        for axis in AXES:
            kinds = image["kinds"][axis]
            found += [f"{name}: unknown kind {kind}" for kind in ([kinds] if isinstance(kinds, str) else kinds)
                      if kind not in catalog["kinds"][axis]]
    for axis in AXES:
        held = {kind for image in images for kind in ([image["kinds"][axis]] if isinstance(image["kinds"][axis], str) else image["kinds"][axis])}
        for kind, missing in catalog["kinds"][axis].items():
            if (kind in held) == bool(missing):  # `missing` says why no image of the kind was found.
                found.append(f"{axis}: {kind} {'is said to be missing' if missing else 'has no image and no reason'}")
    # Those that a rule chose for one question (`chosen_for` lists the questions) are no part of the sample that people put together.
    asked = questions(catalog)
    for question, about in catalog["chosen_for"].items():
        if not (about.get("rule") and about.get("written")) or not asked[question]:
            found.append(f"{question}: a question without its rule, the place where that is written, or an image")
    by_hand = [image["source"] for image in images if "draw" not in image and "chosen_for" not in image]
    for source, count in collections.Counter(by_hand).items():
        if count * SHARE > len(by_hand):
            found.append(f"{source}: {count} of {len(by_hand)} images chosen by hand")
    if (size := sum(file["bytes"] for image in images if image.get("ci") for file in image["files"])) > IN_CI:
        found.append(f"{size} bytes of images in the CI")
    return found


def ask(url: str, span: tuple[int, int] | None = None):
    """The answer to a request, asked again when the host is busy or the connection breaks."""
    request = urllib.request.Request(url, headers={"User-Agent": "image-fetch/1.0", **({"Range": f"bytes={span[0]}-{span[1]}"} if span else {})})
    for wait in (2, 8, 20, None):
        try:
            return urllib.request.urlopen(request, timeout=SILENCE)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if wait is None or isinstance(error, urllib.error.HTTPError) and error.code not in (429, 500, 502, 503, 504):
                raise
            time.sleep(wait)


class RemoteFile(io.RawIOBase):
    """A file on a server, read by ranges: one image of an archive is taken without the rest."""

    def __init__(self, url: str, size: int):
        self.url, self.at, self.size = url, 0, size

    def seekable(self):
        return True

    def readable(self):
        return True

    def seek(self, offset, whence=io.SEEK_SET):
        self.at = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self.at, io.SEEK_END: self.size}[whence]
        return self.at

    def tell(self):
        return self.at

    def readinto(self, buffer):
        count = min(len(buffer), self.size - self.at)
        if count <= 0:
            return 0
        with ask(self.url, (self.at, self.at + count - 1)) as answer:
            if answer.status != 206:
                raise ConnectionError("a range was answered with the whole file")
            data = answer.read(count)
        buffer[:len(data)] = data
        self.at += len(data)
        return len(data)


def opened(url: str, folder: Path) -> zipfile.ZipFile:
    """An archive, read by ranges. A host that sends whole files only gives all of it, into a file without a name."""
    with ask(url, (0, 0)) as answer:
        if answer.status == 206 and (size := re.fullmatch(r"bytes 0-0/(\d+)", answer.headers.get("Content-Range", ""))):
            return zipfile.ZipFile(io.BufferedReader(RemoteFile(url, int(size[1])), STEP))
        whole = tempfile.TemporaryFile(dir=folder)
        shutil.copyfileobj(answer, whole, STEP)
    return zipfile.ZipFile(whole)


def take(file: dict, target: Path) -> None:
    """One file of the list, taken again when the connection breaks."""
    for wait in (2, 8, 20, None):
        try:
            return once(file, target)
        except BROKEN as error:
            if wait is None or isinstance(error, urllib.error.URLError):  # `ask` has asked again already
                raise
            time.sleep(wait)


def once(file: dict, target: Path) -> None:
    """One file of the list, kept only when its size and hash are the recorded ones."""
    digest, size, part = hashlib.sha256(), 0, target.with_name(target.name + ".part")
    archive = opened(file["url"], target.parent) if "member" in file else None
    try:
        with (archive.open(file["member"]) if archive else ask(file["url"])) as source, part.open("wb") as out:
            while size <= file["bytes"] and (data := source.read(1024 * 1024)):
                out.write(data)
                digest.update(data)
                size += len(data)
        if size < file["bytes"]:
            raise ConnectionError(f"ended after {size} of {file['bytes']} bytes")
        if (size, digest.hexdigest()) != (file["bytes"], file["sha256"]):
            raise ValueError("not the recorded file")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
        if archive:
            archive.close()


def chosen(catalog: dict, ids=(), kinds=(), ci=False) -> list[dict]:
    """The images of the list with one of these numbers, all of these kinds, and those of the CI only."""
    found = [image for image in catalog["images"] if (not ids or image["id"] in ids) and (not ci or image.get("ci"))
             and (not kinds or {image["kinds"][axis] for axis in AXES[:3]} | set(image["kinds"]["look"]) >= set(kinds))]
    if not found or set(ids) - {image["id"] for image in found}:
        raise SystemExit("No such image in the list")
    return found


def fetch(catalog: dict, output: Path, ids=(), kinds=(), ci=False) -> int:
    """Fetches the chosen images; a file that is there already is checked and kept. The number of files that failed."""
    output = output.expanduser().resolve()
    if output == ROOT or ROOT in output.parents:
        raise SystemExit("The output folder must be outside the checkout")
    images = chosen(catalog, ids, kinds, ci)
    if not all(plain(name) for image in images for name in (image["id"], *(file["name"] for file in image["files"]))):
        raise SystemExit("A name in the list would leave the output folder")
    hosts = collections.defaultdict[str, list[tuple[dict, dict]]](list)
    for image in images:
        (output / image["id"]).mkdir(parents=True, exist_ok=True)
        for file in image["files"]:
            hosts[urllib.parse.urlsplit(file["url"]).netloc].append((image, file))

    def of_one_host(files: list[tuple[dict, dict]]) -> int:
        """One file after the other. Of a host that does not answer the rest is not waited for."""
        failed, silent = 0, False
        for image, file in files:
            target = output / image["id"] / file["name"]
            try:
                if not (target.is_file() and target.stat().st_size == file["bytes"]
                        and hashlib.sha256(target.read_bytes()).hexdigest() == file["sha256"]):
                    if silent:
                        raise ConnectionError("its host does not answer")
                    take(file, target)
                print(image["id"], file["name"], flush=True)
            except (*BROKEN, ValueError, KeyError) as error:
                failed += 1
                silent = silent or isinstance(error, OSError) and not isinstance(error, urllib.error.HTTPError)
                print(f"{image['id']} {file['name']}: {type(error).__name__} {error}", file=sys.stderr, flush=True)
        return failed

    with ThreadPoolExecutor(AT_ONCE) as together:
        return sum(together.map(of_one_host, hosts.values()))


def draw(sources: dict, catalog: dict, count: int, seed: int) -> list[dict]:
    """Files that nobody has looked at, by lot: the study first, then the file, so that a study with many files does not
    fill the draw. One file per study, whichever collection keeps it: a collection is a place, not a laboratory. The studies of
    the list are left out, so that the next draw takes others once the drawn ones are listed."""
    seen = {image["page"] for image in catalog["images"]} | {file["url"] for image in catalog["images"] for file in image["files"]}
    studies = [(name, study) for name, part in sorted(sources["collections"].items()) for study in part["studies"]
               if study["page"] not in seen and not any(url.startswith(study["base"]) for url in seen)]
    if len(studies) < count:
        raise SystemExit(f"Only {len(studies)} studies to draw from")
    lot = random.Random(seed)
    drawn: list[dict] = []
    for name, study in lot.sample(studies, count):
        path, size, *member = lot.choice(study["files"])
        drawn.append({"collection": name, "study": study["id"], "licence": study["licence"], "page": study["page"], "url": study["base"] + path,
                      **({"member": member[0]} if member else {}), "bytes": size})
    return drawn


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    fetching = commands.add_parser("fetch")
    fetching.add_argument("--output", type=Path, required=True)
    fetching.add_argument("--id", action="append", default=[])
    fetching.add_argument("--kind", action="append", default=[])
    drawing = commands.add_parser("draw")
    drawing.add_argument("--count", type=int, default=30)
    drawing.add_argument("--seed", type=int, required=True)
    running = commands.add_parser("run")
    where = running.add_mutually_exclusive_group(required=True)
    where.add_argument("--here", action="store_true", help="the API and the worker of this checkout, in this process")
    where.add_argument("--api", help="a running Cytellect")
    running.add_argument("--origin")
    running.add_argument("--invite")
    running.add_argument("--local", action="store_true", help="--api is an installed Windows edition")
    running.add_argument("--session-file", type=Path, help="the stack of this computer (scripts/cloud_stack.py --session-file): the file with the session of its made-up person; or the variable CYTELLECT_WEB_SESSION holds it")
    running.add_argument("--session-added", action="store_true", help="the test environment, as the check person alone: the proxy of the development environment adds its session to every request for the host of --api (docs/varied-images.md)")
    running.add_argument("--at-once", type=int, default=1, help="images at the same time")
    running.add_argument("--keep", action="store_true", help="leave the analyses in the product; each record says which one is its own")
    running.add_argument("--again", action="store_true", help="also the images that have a record in the output folder")
    running.add_argument("--images", type=Path, required=True)
    reporting, estimating = commands.add_parser("report"), commands.add_parser("estimate")
    for command in (running, reporting, estimating):
        command.add_argument("--output", type=Path, required=True)
    for command in (fetching, running):
        command.add_argument("--ci", action="store_true", help="the images that the CI takes")
    running.add_argument("--id", action="append", default=[])
    running.add_argument("--kind", action="append", default=[])
    args = parser.parse_args(arguments)
    catalog = load("catalog.json")
    if args.command in ("run", "report", "estimate"):
        sys.path.insert(0, str(ROOT / "scripts"))
        import variety_run  # it needs the environment of the product

        if args.command != "run":
            print(getattr(variety_run, args.command)(catalog, args.output))
            return 0
        if args.at_once < 1:
            parser.error("--at-once begins at 1")
        return bool(variety_run.run(args, chosen(catalog, args.id, args.kind, args.ci)))
    if args.command == "check":
        found = problems(catalog)
        print("\n".join(found) or f"{len(catalog['images'])} images")
        for question, count in questions(catalog).items():
            print(f"{count} of them chosen for {question}, not counted in the share of a source")
        return bool(found)
    if args.command == "fetch":
        return bool(fetch(catalog, args.output, args.id, args.kind, args.ci))
    # The list matters as well: its studies are left out.
    text = {name: (FOLDER / f"{name}.json").read_bytes() for name in ("sources", "catalog")}
    print(json.dumps({"seed": args.seed, "drawn": datetime.date.today().isoformat(),
                      **{f"{name}_sha256": hashlib.sha256(data).hexdigest() for name, data in text.items()},
                      "images": draw(json.loads(text["sources"]), catalog, args.count, args.seed)}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
