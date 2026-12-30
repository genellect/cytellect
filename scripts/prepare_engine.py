"""Prepare what a start of the engine would otherwise make again, and list the JARs the engine reads.

    python scripts/prepare_engine.py [FIJI] [--only-read] # while an image is built
    uv run python scripts/prepare_engine.py --list-jars   # after a change of engines/fiji/runtime.lock.json

FIJI is the runtime directory (default: CYTELLECT_FIJI_EXECUTABLE).

The first command puts the compiled bridge and TensorFlow's library into FIJI/cytellect-prepared, where a start with
CYTELLECT_FAST_PATHS=engine-start looks first. It is for the Fiji of an image only: a worker keeps a prepared engine in
its own data directory, and the setup of the Windows edition refuses a Fiji directory with files of its own.
With --only-read it then takes away all of Fiji that the engine does not read (docs/oss.md): a public image holds no part whose
source nobody publishes. Java, about 150 of the 670 JARs and the texts of licenses stay, as they were released.

The second runs the four kinds of detection with the whole distribution, notes the JARs that Java loads classes from,
and writes them to engines/fiji/classpath.lock.json. The Fiji directory stays as it is.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from cytellect_analysis import engine
from cytellect_analysis.engine_diagnostics import pinned_java_environment

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/public/bbbc013"
CLASS_LOG = "classes.log"  # in the scratch directory of the JVM


def prepare(fiji: str) -> dict:
    os.environ["CYTELLECT_FAST_PATHS"] = "engine-start"
    runtime, java, _ = engine.runtime_info(fiji)
    assets = engine._assets()
    engine.configure_bridge_cache(runtime / engine.SHIPPED_ENGINES)
    place = engine._engine_place(runtime, java, assets)
    if place is None:
        raise SystemExit("The Microsoft Store package ships these parts in its own way.")
    if not engine._intact(place):
        engine._make_engine(runtime, java, assets, place, pinned_java_environment(os.environ.copy()))
    # The place where a worker, whose cache is another directory, looks first.
    engine.configure_bridge_cache(None)
    if engine._engine_place(runtime, java, assets) != place or not engine._intact(place):
        raise SystemExit("A worker would not start from this prepared engine.")
    return {"prepared": str(place), "bytes": sum(path.stat().st_size for path in place.rglob("*") if path.is_file())}


# On the class path of the reader, and of no use to it: Sun's Java Advanced Imaging. Bio-Formats asks it for a TIFF that its own reader
# cannot open, and hands out no picture then either (docs/oss.md). Nobody says under which terms these two files may be passed on.
WITHOUT_USE = {"jars/jai-core-1.1.3.jar", "jars/jai-codec-1.1.3.jar"}


def jars_read() -> set[str]:
    """The JARs of the class path of the engine, those of the reader of the makers' formats, and the pinned ones, which each
    start checks."""
    def lock(name: str) -> dict:
        return json.loads((engine._assets() / name).read_text(encoding="utf-8"))

    listed = {*lock("classpath.lock.json")["jars"], *lock("images.lock.json")["jars"], *(entry["path"] for entry in lock("runtime.lock.json")["plugins"])}
    return listed - WITHOUT_USE


def keep_what_is_read(fiji: str) -> dict:
    """Removes each other file, but for Java, the prepared engine and the license texts."""
    runtime, needed = Path(fiji).resolve(), jars_read()
    if missing := sorted(name for name in needed if not (runtime / name).is_file()):
        raise SystemExit(f"Fiji has no {missing[0]}")
    removed = 0
    for path in sorted(runtime.rglob("*"), reverse=True):  # a folder after what is in it
        inside = path.relative_to(runtime)
        if inside.parts[0] in ("java", engine.SHIPPED_ENGINES, "licenses", "README.md") or inside.as_posix() in needed:
            continue
        if path.is_dir() and not path.is_symlink():
            if not any(path.iterdir()):
                path.rmdir()
        else:
            path.unlink()
            removed += 1
    return {"jars": len(needed), "removed": removed}


def loaded_jars(log: Path, runtime: Path) -> set[str]:
    """The JARs of the distribution that a class loading log names."""
    urls = re.findall(r" source: (file:\S+\.jar)$", log.read_text(encoding="utf-8", errors="replace"), re.M)
    paths = [Path(urllib.request.url2pathname(urllib.parse.urlsplit(url).path)) for url in set(urls)]
    return {path.relative_to(runtime).as_posix() for path in paths if path.is_relative_to(runtime)}


def detect_each_kind(fiji: str, work: Path) -> None:
    """Nuclei, positive regions, the former NCL procedure, and the legacy one. Only the classes they load count, not what
    they find, so the last two take the GFP stain of a public image as mere pixels of a second channel."""
    import numpy as np
    import tifffile
    from cytellect_analysis.contracts import Recipe
    from cytellect_analysis.region_contracts import NuclearDetectorSpec
    from cytellect_analysis.signal_engine import SignalDetectorSpec, detect_positive_regions

    pixels = {"dapi": tifffile.imread(FIXTURES / "A01-dapi.tif"), "ncl": tifffile.imread(FIXTURES / "A01-gfp.tif")}
    nuclei = np.load(FIXTURES.parent / "baseline/outlines.npz")["bbbc013/A01/nuclei"]
    engine.detect_nuclei(pixels["dapi"], NuclearDetectorSpec(), work / "nuclei", fiji)
    detect_positive_regions(pixels["ncl"], SignalDetectorSpec(
        threshold_method="otsu", smoothing_sigma_px=1, split_touching=True), work / "signal", fiji)
    engine.detect(pixels, Recipe(smoothing_sigma_px=1, split_touching=True), work / "ncl", fiji, nuclei=nuclei)
    engine.detect(pixels, Recipe(id="ncl-legacy-rgb"), work / "legacy", fiji)


def list_jars(fiji: str) -> dict:
    os.environ["CYTELLECT_FAST_PATHS"] = ","  # the class path that the list replaces
    runtime, _, lock = engine.runtime_info(fiji)
    command = engine._java_command

    def logged(*arguments):
        java, *rest = command(*arguments)
        return [java, f"-Xlog:class+load:file={CLASS_LOG}:none:filecount=0", *rest]

    engine._java_command = logged
    with tempfile.TemporaryDirectory(prefix="cytellect-jars-") as directory:
        work = Path(directory)
        engine.configure_bridge_cache(work / "cache")
        engine.enable_bridge_session(work / "scratch")  # one JVM for all four, as a worker keeps it
        try:
            detect_each_kind(fiji, work)
            log = next((work / "scratch").glob(f"*/{CLASS_LOG}"))
            jars: set[str] = set()
            while (found := loaded_jars(log, runtime)) != jars:  # ImageJ goes on loading its tools for a moment
                jars = found
                time.sleep(5)
        finally:
            engine.close_bridge_session()
    first = next(entry["path"] for entry in lock["plugins"] if entry["path"].startswith("jars/protobuf-java-"))
    names = [first, *sorted(jars - {first})]  # the order of engine._classpath: this JAR, jars/, plugins/
    (engine._assets() / "classpath.lock.json").write_text(json.dumps({
        "schema": "cytellect-fiji-classpath/1", "runtime_lock_sha256": engine._sha(engine._assets() / "runtime.lock.json"),
        "jars": names}, indent=1) + "\n", encoding="utf-8", newline="\n")
    return {"jars": len(names), "bytes": sum((runtime / name).stat().st_size for name in names)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("fiji", nargs="?", default=os.environ.get("CYTELLECT_FIJI_EXECUTABLE", ""))
    parser.add_argument("--list-jars", action="store_true")
    parser.add_argument("--only-read", action="store_true", help="Then remove what the engine does not read")
    args = parser.parse_args()
    print(json.dumps((list_jars if args.list_jars else prepare)(args.fiji)))
    if args.only_read:
        print(json.dumps(keep_what_is_read(args.fiji)))


if __name__ == "__main__":
    main()
