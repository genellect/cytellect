"""Prepare what a start of the engine would otherwise make again, and list the JARs the engine reads.

    python scripts/prepare_engine.py [FIJI]               # while an image is built
    uv run python scripts/prepare_engine.py --list-jars   # after a change of engines/fiji/runtime.lock.json

FIJI is the runtime directory (default: CYTELLECT_FIJI_EXECUTABLE).

The first command puts the compiled bridge and TensorFlow's library into FIJI/cytellect-prepared, where a start with
CYTELLECT_FAST_PATHS=engine-start looks first. It is for the Fiji of an image only: a worker keeps a prepared engine in
its own data directory, and the setup of the Windows edition refuses a Fiji directory with files of its own.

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


def loaded_jars(log: Path, runtime: Path) -> set[str]:
    """The JARs of the distribution that a class loading log names."""
    urls = re.findall(r" source: (file:\S+\.jar)$", log.read_text(encoding="utf-8", errors="replace"), re.M)
    paths = [Path(urllib.request.url2pathname(urllib.parse.urlsplit(url).path)) for url in set(urls)]
    return {path.relative_to(runtime).as_posix() for path in paths if path.is_relative_to(runtime)}


def detect_each_kind(fiji: str, work: Path) -> None:
    """Nuclei, positive regions, nucleoli defined by NCL, and the legacy procedure. Only the classes they load count,
    not what they find, so the last two take the generated arrays of the tests."""
    import numpy as np
    import tifffile
    from cytellect_analysis.contracts import Recipe
    from cytellect_analysis.region_contracts import NuclearDetectorSpec
    from cytellect_analysis.signal_engine import SignalDetectorSpec, detect_positive_regions
    from cytellect_analysis.synthetic import synthetic_field

    channels, nuclei, _ = synthetic_field()
    double = {name: np.kron(plane, np.ones((2, 2), plane.dtype)) for name, plane in channels.items()}
    engine.detect_nuclei(tifffile.imread(FIXTURES / "A01-dapi.tif"), NuclearDetectorSpec(), work / "nuclei", fiji)
    detect_positive_regions(tifffile.imread(FIXTURES / "A01-gfp.tif"), SignalDetectorSpec(
        threshold_method="otsu", smoothing_sigma_px=1, split_touching=True), work / "signal", fiji)
    engine.detect(channels, Recipe(smoothing_sigma_px=1, split_touching=True), work / "ncl", fiji, nuclei=nuclei)
    engine.detect(double, Recipe(id="ncl-legacy-rgb"), work / "legacy", fiji)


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
    args = parser.parse_args()
    print(json.dumps((list_jars if args.list_jars else prepare)(args.fiji)))


if __name__ == "__main__":
    main()
