"""A prepared engine: made once, checked before every start of a JVM, never used when it is not intact.

The Fiji directory, its JARs and the JVM are small stand-ins; tests/test_fiji_engine.py compares the real detections.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis import engine
from cytellect_analysis.region_contracts import NuclearDetectorSpec
from cytellect_analysis.temporary_storage import _lock

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ["natives/" + member.rpartition("/")[2] for member in engine.TENSORFLOW_LIBRARY]
PARTS = {"classes/CytellectEngine.class", "classes/CytellectPreferences.class", *LIBRARY}
LISTED = ["jars/protobuf-java-3.25.8.jar", "jars/ij-1.54p.jar", "plugins/StarDist_-0.3.0.jar"]
IMAGE = np.zeros((6, 9), dtype=np.uint16)
JVM = """
import json, pathlib, shutil, sys
def answer(request):
    body = json.loads(request.read_text())
    shutil.copyfile(sys.argv[1], request.parent / "nuclei.tif")
    (request.parent / "engine-result.json").write_text(json.dumps({
        "operation": "nuclear-only", "model": body["detector"]["model"], "parameters": body["detector"]}))
if sys.argv[-1] == "--session":
    for line in sys.stdin:
        answer(pathlib.Path(line.strip()))
        print("ok", flush=True)
else:
    answer(pathlib.Path(sys.argv[-1]))
"""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def listing(folder: Path) -> dict[str, str]:
    return {path.relative_to(folder).as_posix(): sha(path.read_bytes()) for path in folder.rglob("*") if path.is_file()}


class Fiji:
    """A Fiji directory with its pinned files, and what was compiled and started from it."""

    def __init__(self, root: Path):
        self.path, self.assets, self.cache = root / "app/fiji", root / "assets", root / "data/engine-cache"
        self.work, self.compiled, self.commands = root / "work", [], []
        self.java = self.path / "java/x64/jdk/bin" / ("java.exe" if os.name == "nt" else "java")
        self.java.parent.mkdir(parents=True)
        self.java.write_bytes(b"java")
        self.library = {name: os.urandom(1_100_000) for name in LIBRARY}
        (self.path / "jars").mkdir()
        (self.path / "plugins").mkdir()
        for name in LISTED:
            with zipfile.ZipFile(self.path / name, "w") as jar:
                jar.writestr("models/2D/model.zip", b"the pinned model")
        with zipfile.ZipFile(self.path / engine.TENSORFLOW_JAR, "w", zipfile.ZIP_DEFLATED) as jar:
            for member, name in zip(engine.TENSORFLOW_LIBRARY, LIBRARY):
                jar.writestr("org/tensorflow/native/" + member, self.library[name])
        self.assets.mkdir()
        for name in ("CytellectEngine.java", "CytellectPreferences.java"):
            (self.assets / name).write_text(name)
        pinned = [engine.TENSORFLOW_JAR, "jars/protobuf-java-3.25.8.jar", "plugins/StarDist_-0.3.0.jar"]
        (self.assets / "runtime.lock.json").write_text(json.dumps({
            "plugins": [{"path": name, "sha256": sha((self.path / name).read_bytes())} for name in pinned],
            "model": {"container": pinned[-1], "member": "models/2D/model.zip", "sha256": sha(b"the pinned model")}}))
        (self.assets / "classpath.lock.json").write_text(json.dumps({"jars": LISTED}))
        # As the released versions name it.
        named = "".join(sha((self.assets / name).read_bytes()) for name in (
            "runtime.lock.json", "CytellectPreferences.java", "CytellectEngine.java"))
        self.identity = sha(f"{named}{self.path}{self.java}".encode())[:24]
        self.place = self.cache / f"engine-{self.identity}"

    def compile(self, runtime, java, assets, target, env):
        target.mkdir(exist_ok=True)
        for name in ("CytellectEngine.class", "CytellectPreferences.class"):
            (target / name).write_bytes(b"compiled " + name.encode())
        self.compiled.append(target)

    def ship(self) -> Path:
        """What scripts/prepare_engine.py does while an image is built."""
        place = self.path / "cytellect-prepared" / self.place.name
        engine.prepare_engine(self.path, self.java, self.assets, place, {})
        self.compiled.clear()
        return place

    def detect(self) -> dict:
        output = self.work / f"field-{len(list(self.work.iterdir()))}"
        labels, info = engine.detect_nuclei(IMAGE, NuclearDetectorSpec(), output, str(self.path), scratch_root=self.work)
        assert labels.shape == IMAGE.shape
        return info

    def command(self) -> list[str]:
        """The one command started since the last call, without the random name of its scratch directory."""
        (command,), self.commands = self.commands, []
        scratch = next(item for item in command if item.startswith("-Djava.io.tmpdir=")).partition("=")[2]
        return [item.replace(scratch, "<scratch>") for item in command]


@pytest.fixture
def fiji(tmp_path, monkeypatch):
    made = Fiji(tmp_path.resolve())
    made.work.mkdir()
    script, labels = tmp_path / "jvm.py", tmp_path / "labels.tif"
    script.write_text(JVM)
    tifffile.imwrite(labels, IMAGE.astype(np.float32), photometric="minisblack")
    original = engine._java_command

    def command(*arguments):
        made.commands.append(original(*arguments))
        return [sys.executable, str(script), str(labels)]

    monkeypatch.setattr(engine, "_java_command", command)
    monkeypatch.setattr(engine, "compile_fiji_bridge", made.compile)
    monkeypatch.setenv("CYTELLECT_ENGINE_ASSETS", str(made.assets))
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "engine-start")
    engine.configure_bridge_cache(made.cache)
    yield made
    engine.close_bridge_session()
    engine.configure_bridge_cache(None)


def earlier_command(fiji: Fiji, compiled: Path, *own: str) -> list[str]:
    """Word for word as the versions before this one started the JVM."""
    distribution = os.pathsep.join(map(str, (
        compiled, fiji.path / "jars/protobuf-java-3.25.8.jar", fiji.path / "jars/*", fiji.path / "plugins/*")))
    return [str(fiji.java), "--add-opens=java.base/java.lang=ALL-UNNAMED", "-Djava.awt.headless=true",
            "-Djava.util.prefs.PreferencesFactory=CytellectPreferences", "-Djava.io.tmpdir=<scratch>",
            "-Duser.home=<scratch>", "-Dimagej.tensorflow.models.dir=" + str(Path("<scratch>") / "models"),
            f"-Dimagej.dir={fiji.path}", "-Dscijava.log.level=error", *own, "-Xmx2g", "-cp", distribution,
            "CytellectEngine"]


def noted(info: dict) -> tuple:
    """What the engine record of a result says when a prepared engine, or its list of JARs, could not be used."""
    return info.get("prepared_engine"), info.get("class_path")


def went_on(fiji: Fiji, info: dict) -> bool:
    """Whether the last JVM was started the earlier way in full, from its own copy of the bridge, and the record says so."""
    return (fiji.command() == earlier_command(fiji, fiji.compiled[-1]) and fiji.compiled[-1].name == "classes"
            and fiji.compiled[-1].is_relative_to(fiji.work) and noted(info) == ("not-used", "whole-distribution"))


class Windows:
    """Moves no folder while a program holds a file in it open: the JVM started from it, or, until the given second, a
    virus scanner or the JVM of another worker (`held`). Waiting takes no time here."""

    def __init__(self):
        self.now, self.held, self.time = 0.0, {}, time.time

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def holds(self, folder: Path) -> bool:
        session = engine._session
        return self.now < self.held.get(folder.name, 0) or (
            session is not None and session.running and Path(session._key[2]).is_relative_to(folder))


@pytest.fixture
def windows(monkeypatch):
    system = Windows()

    def rename(path, target, original=Path.rename):
        if system.holds(path):
            raise PermissionError(13, "a file in it is open")
        return original(path, target)

    monkeypatch.setattr(engine, "time", system)
    monkeypatch.setattr(Path, "rename", rename)
    return system


def test_without_the_switch_the_engine_starts_as_before(fiji, monkeypatch):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", ",")
    fiji.ship()
    before = listing(fiji.path)
    info = fiji.detect()
    compiled = fiji.cache / f"bridge-{fiji.identity}"
    assert fiji.command() == earlier_command(fiji, compiled)
    assert list(fiji.cache.iterdir()) == [compiled] and len(fiji.compiled) == 1
    assert listing(fiji.path) == before and noted(info) == (None, None)
    engine.configure_bridge_cache(None)
    fiji.detect()
    assert fiji.command() == earlier_command(fiji, fiji.compiled[-1]) and fiji.compiled[-1].name == "classes"
    # Every start reads the JAR that the JVM unpacks.
    (fiji.path / engine.TENSORFLOW_JAR).write_bytes(b"changed")
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()


@pytest.mark.parametrize("paths", [",", "engine-start"])
def test_the_store_package_starts_as_before(fiji, monkeypatch, paths):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
    (fiji.path.parent / "store-package.json").write_text("{}")
    compiled, natives = fiji.path / "cytellect-classes", fiji.path / "cytellect-natives"
    for file in (compiled / "CytellectEngine.class", natives / "tensorflow_jni.dll"):
        file.parent.mkdir()
        file.write_bytes(b"shipped")
    before = listing(fiji.path)
    info = fiji.detect()
    assert fiji.command() == earlier_command(fiji, compiled, f"-Djava.library.path={natives}", "-Dcytellect.packaged=true")
    assert listing(fiji.path) == before and not fiji.cache.exists() and not fiji.compiled and noted(info) == (None, None)
    (fiji.path / engine.TENSORFLOW_JAR).write_bytes(b"changed")
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()


def test_an_engine_is_prepared_once_and_starts_every_jvm(fiji):
    before = listing(fiji.path)
    info = fiji.detect()
    command = fiji.command()
    assert command == [*earlier_command(fiji, fiji.place / "classes")[:9],
                       f"-Djava.library.path={fiji.place / 'natives'}", "-XX:+UseSerialGC",
                       "-cp", os.pathsep.join(map(str, [fiji.place / "classes", *(fiji.path / name for name in LISTED)])),
                       "-Xmx2g", "CytellectEngine"]
    assert noted(info) == (None, None)
    record = json.loads((fiji.place / "prepared.json").read_text())
    parts = listing(fiji.place)
    parts.pop("prepared.json")
    assert record == {"schema": "cytellect-engine-prepared/1", "files": parts} and parts.keys() == PARTS
    assert all((fiji.place / name).read_bytes() == data for name, data in fiji.library.items())
    # The JAR is not read again; the other pinned files are, at every start.
    (fiji.path / engine.TENSORFLOW_JAR).write_bytes(b"changed")
    fiji.detect()
    assert fiji.command() == command and len(fiji.compiled) == 1
    assert list(fiji.cache.iterdir()) == [fiji.place]
    before[engine.TENSORFLOW_JAR] = sha(b"changed")
    assert listing(fiji.path) == before
    (fiji.path / "plugins/StarDist_-0.3.0.jar").write_bytes(b"changed")
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()


def test_the_check_of_an_installed_edition_sees_an_engine_that_was_not_used(fiji, tmp_path, monkeypatch):
    """The detection itself succeeds all the same, so only its record tells (job windows-installed)."""
    check = script("verify_windows_recovery")
    tifffile.imwrite(tmp_path / "fixture.tif", IMAGE, photometric="minisblack")
    monkeypatch.setattr(check.install_check, "FIXTURE", tmp_path / "fixture.tif")

    def used(name):
        (fiji.work / name).mkdir()
        return check.prepared_engine_used(str(fiji.path), fiji.work / name)

    assert used("first")
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", ",")
    assert not used("switched-off")
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "engine-start")
    monkeypatch.setattr(engine, "_listed_classpath", lambda *_: None)
    assert not used("whole-distribution")
    monkeypatch.setattr(engine, "_make_engine", lambda *_: (_ for _ in ()).throw(OSError()))
    assert not used("not-prepared")


def test_an_image_ships_its_engine(fiji):
    shipped = fiji.ship()
    before = listing(fiji.path)
    fiji.detect()
    assert f"-Djava.library.path={shipped / 'natives'}" in fiji.command()
    engine.configure_bridge_cache(None)  # such as the installation check
    fiji.detect()
    assert f"-Djava.library.path={shipped / 'natives'}" in fiji.command()
    assert not fiji.compiled and not fiji.cache.exists() and listing(fiji.path) == before


def change(place: Path, how: str) -> None:
    record = json.loads((place / "prepared.json").read_text())
    if how == "another class":
        (place / "classes/Another.class").write_bytes(b"not recorded")
    elif how == "a missing library":
        (place / LIBRARY[0]).unlink()
    elif how == "neither a library nor its record":
        (place / LIBRARY[0]).unlink()
        del record["files"][LIBRARY[0]]
        (place / "prepared.json").write_text(json.dumps(record))
    elif how == "no record":
        (place / "prepared.json").unlink()
    elif how == "a cut record":
        (place / "prepared.json").write_text(json.dumps(record)[:-9])
    elif how == "another kind of record":
        (place / "prepared.json").write_text("[]")
    elif how == "a later record":
        (place / "prepared.json").write_text(json.dumps({**record, "schema": "cytellect-engine-prepared/2"}))
    else:  # one byte of a file
        data = bytearray((place / how).read_bytes())
        data[-1] ^= 1
        (place / how).write_bytes(data)


CHANGES = pytest.mark.parametrize("how", [
    LIBRARY[-1], "classes/CytellectEngine.class", "another class", "a missing library", "neither a library nor its record",
    "no record", "a cut record", "another kind of record", "a later record"])


@CHANGES
def test_a_changed_engine_in_the_cache_is_made_again(fiji, how):
    fiji.detect()
    intact = listing(fiji.place)
    change(fiji.place, how)
    fiji.detect()
    assert len(fiji.compiled) == 2 and listing(fiji.place) == intact
    assert {path.name for path in fiji.cache.iterdir()} == {fiji.place.name, ".lock"}


@CHANGES
def test_a_changed_engine_of_an_image_stops_the_start(fiji, how):
    shipped = fiji.ship()
    change(shipped, how)
    changed = listing(fiji.path)
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()
    assert not fiji.commands and not fiji.compiled and not fiji.cache.exists() and listing(fiji.path) == changed


def test_an_engine_that_changed_while_its_jvm_ran_is_made_again(fiji, windows):
    session = engine.enable_bridge_session(fiji.work / "runs", max_requests=1)
    fiji.detect()
    before = fiji.command()
    change(fiji.place, "classes/CytellectEngine.class")
    assert session.running  # and holds the library that has to be moved away
    info = fiji.detect()
    assert engine._intact(fiji.place) and len(fiji.compiled) == 2 and windows.now == 0
    assert fiji.command() == before and noted(info) == (None, None)


def test_a_detection_goes_on_while_another_jvm_holds_a_changed_engine(fiji, windows):
    session = engine.enable_bridge_session(fiji.work / "runs", max_requests=3)
    fiji.detect()
    session.close()
    fiji.command()
    change(fiji.place, LIBRARY[0])
    changed = listing(fiji.cache)
    windows.held[fiji.place.name] = float("inf")
    info = fiji.detect()
    assert went_on(fiji, info) and windows.now == pytest.approx(10)
    process, compiled = session._process, len(fiji.compiled)
    # Not tried again for every field: this JVM serves its other requests, whose records say the same.
    for _ in range(2):
        assert noted(fiji.detect()) == ("not-used", "whole-distribution")
    assert session._process is process and not fiji.commands and len(fiji.compiled) == compiled
    assert windows.now == pytest.approx(10)
    changed.setdefault(".lock", sha(b""))
    assert listing(fiji.cache) == changed
    windows.held.clear()  # the other worker has ended its JVM
    assert noted(fiji.detect()) == (None, None)
    assert f"-Djava.library.path={fiji.place / 'natives'}" in fiji.command() and engine._intact(fiji.place)


def damage_every_new_engine(monkeypatch) -> list[Path]:
    made = []

    def damaged(runtime, java, assets, target, env, prepare=engine.prepare_engine):
        prepare(runtime, java, assets, target, env)
        change(target, LIBRARY[0])
        made.append(target)

    monkeypatch.setattr(engine, "prepare_engine", damaged)
    return made


def test_an_engine_that_cannot_be_kept_intact_is_made_only_once_more(fiji, monkeypatch):
    fiji.detect()
    fiji.commands.clear()
    made = damage_every_new_engine(monkeypatch)
    change(fiji.place, LIBRARY[0])
    assert went_on(fiji, fiji.detect()) and len(made) == 1


@pytest.mark.parametrize("short", [False, True])
def test_a_detection_goes_on_without_a_folder_for_the_cache(fiji, windows, short):
    fiji.cache.parent.mkdir()
    fiji.cache.write_bytes(b"not a folder")
    engine.enable_bridge_session(fiji.work / "runs", short=short)
    assert went_on(fiji, fiji.detect()) and windows.now == 0


def test_a_detection_goes_on_when_the_bridge_cannot_be_compiled_in_the_cache(fiji, monkeypatch):
    def compile_bridge(runtime, java, assets, target, env):
        if target.is_relative_to(fiji.cache):
            raise engine.EngineUnavailable("fiji_execution_failed")
        fiji.compile(runtime, java, assets, target, env)

    monkeypatch.setattr(engine, "compile_fiji_bridge", compile_bridge)
    assert went_on(fiji, fiji.detect()) and not list(fiji.cache.iterdir())


def test_the_library_comes_only_from_the_pinned_jar(fiji):
    (fiji.path / engine.TENSORFLOW_JAR).write_bytes(b"changed")
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()
    assert not fiji.commands and not list(fiji.cache.glob("*"))
    # Without a place for a prepared engine the JVM unpacks the JAR, so the start checks it as before.
    engine.configure_bridge_cache(None)
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        engine.runtime_info(str(fiji.path))


def test_a_library_that_was_not_written_completely_is_not_used(fiji, monkeypatch):
    """As after a power loss: the file has its name, not all of its bytes. The record is of the bytes in the JAR."""
    def cut(path, mode="r", *arguments, original=Path.open, **options):
        stream = original(path, mode, *arguments, **options)
        if mode == "xb":
            stream.write = lambda data, write=stream.raw.write: write(bytes(data)[:-1])
        return stream

    with monkeypatch.context() as during:
        during.setattr(Path, "open", cut)
        assert went_on(fiji, fiji.detect())
    fiji.detect()
    assert all((fiji.place / name).read_bytes() == data for name, data in fiji.library.items())


PREPARE = """
import os, sys, time
from pathlib import Path
from cytellect_analysis import engine
runtime, java, cache, ready, go = map(Path, sys.argv[1:])
def compile_bridge(runtime, java, assets, target, env):
    target.mkdir()
    (target / "CytellectEngine.class").write_text(f"compiled by {os.getpid()}")
    ready.touch()
    while not go.exists():
        time.sleep(0.005)
engine.compile_fiji_bridge = compile_bridge
engine.configure_bridge_cache(cache)
place = engine._engine_place(runtime, java, engine._assets())
assert engine._prepared_engine(runtime, java, engine._assets(), place, {})
print((place / "classes/CytellectEngine.class").read_text())
"""


def preparing(fiji: Fiji, count: int, go: Path) -> list[subprocess.Popen]:
    """Processes that have all begun to prepare the engine and end it when `go` appears."""
    ready = [go.with_name(f"ready-{index}") for index in range(count)]
    started = [subprocess.Popen([sys.executable, "-c", PREPARE, *map(str, (fiji.path, fiji.java, fiji.cache, mark, go))],
                                stdout=subprocess.PIPE, text=True) for mark in ready]
    deadline = time.monotonic() + 60
    while not all(mark.exists() for mark in ready):
        assert time.monotonic() < deadline and all(process.poll() is None for process in started)
        time.sleep(0.01)
    return started


def test_an_interrupted_preparation_is_never_used(fiji, tmp_path):
    (process,) = preparing(fiji, 1, tmp_path / "go")
    process.kill()
    process.communicate(timeout=30)
    (unfinished,) = fiji.cache.iterdir()
    assert unfinished.name.startswith(".prepare-") and (unfinished / "engine/classes/CytellectEngine.class").is_file()
    fiji.detect()
    assert len(fiji.compiled) == 1 and engine._intact(fiji.place)
    assert unfinished.exists()  # as far as this process can tell, another one may still be at work
    long_ago = time.time() - 7200
    os.utime(unfinished, (long_ago, long_ago))
    fiji.detect()
    assert list(fiji.cache.iterdir()) == [fiji.place] and len(fiji.compiled) == 1


@pytest.mark.parametrize("changed", [False, True])
def test_processes_that_prepare_at_once_leave_one_intact_engine(fiji, tmp_path, changed):
    if changed:
        fiji.detect()
        change(fiji.place, LIBRARY[0])
    processes = preparing(fiji, 3, tmp_path / "go")
    assert len(list(fiji.cache.glob(".prepare-*"))) == 3
    (tmp_path / "go").touch()
    answers = {process.communicate(timeout=60)[0].strip() for process in processes}
    assert [process.returncode for process in processes] == [0, 0, 0]
    assert engine._intact(fiji.place) and not list(fiji.cache.glob(".prepare-*"))
    # The first one stays: a JVM may have started from it.
    assert answers == {(fiji.place / "classes/CytellectEngine.class").read_text()}


def test_an_engine_that_another_process_has_replaced_stays(fiji, tmp_path):
    fiji.detect()
    intact = shutil.copytree(fiji.place, tmp_path / "intact")
    change(fiji.place, LIBRARY[0])
    (process,) = preparing(fiji, 1, tmp_path / "go")
    with (fiji.cache / ".lock").open("a+") as handle, _lock(handle):
        (tmp_path / "go").touch()
        with pytest.raises(subprocess.TimeoutExpired):
            process.communicate(timeout=2)
        shutil.rmtree(fiji.place)
        shutil.copytree(intact, fiji.place)
    assert process.communicate(timeout=60)[0].strip() == "compiled CytellectEngine.class" and not process.returncode


def aged(folder: Path, hours: float) -> Path:
    folder.mkdir(exist_ok=True)
    os.utime(folder, (time.time() - hours * 3600,) * 2)
    return folder


@pytest.mark.parametrize("in_a_session", [False, True])
def test_the_engine_of_another_version_leaves_the_cache_after_a_day_without_a_start(fiji, monkeypatch, in_a_session):
    """Its worker may be running. Each start of a JVM renews the time of the engine that it uses."""
    def files(folder, original=Path.iterdir):
        yield folder / "engine-another-worker-has-just-removed"
        yield from original(folder)

    if in_a_session:
        engine.enable_bridge_session(fiji.work / "runs", max_requests=1)
    fiji.detect()
    in_use, unused = (aged(fiji.cache / f"engine-{hours:024x}", hours) for hours in (23, 25))
    bridge = aged(fiji.cache / "bridge-0123456789abcdef01234567", 1000)
    aged(fiji.place, 1000)
    with monkeypatch.context() as during:
        during.setattr(Path, "iterdir", files)
        fiji.detect()
    assert {path.name for path in fiji.cache.iterdir()} == {fiji.place.name, in_use.name, bridge.name}
    assert time.time() - fiji.place.stat().st_mtime < 600 and len(fiji.compiled) == 1 and not unused.exists()


def test_an_engine_whose_time_cannot_be_renewed_stays(fiji, monkeypatch):
    def refused(*arguments, **options):
        raise PermissionError(13, "refused")

    fiji.detect()
    aged(fiji.place, 1000)
    monkeypatch.setattr(os, "utime", refused)
    assert noted(fiji.detect()) == (None, None) and len(fiji.compiled) == 1


def test_a_changed_bridge_has_an_engine_of_its_own(fiji):
    engine.enable_bridge_session(fiji.work / "runs")
    fiji.detect()
    with (fiji.assets / "CytellectEngine.java").open("a") as source:
        source.write("// changed")
    fiji.detect()
    assert len(list(fiji.cache.glob("engine-*"))) == len(fiji.compiled) == len(fiji.commands) == 2


@pytest.mark.parametrize("seconds", [9, 11])
def test_a_virus_scanner_that_reads_the_new_files_is_waited_for(fiji, windows, seconds):
    fiji.cache.mkdir(parents=True)
    interrupted = aged(fiji.cache / ".prepare-0123456789ab", 2)
    windows.held["engine"] = seconds
    info = fiji.detect()
    if seconds == 9:
        assert noted(info) == (None, None) and engine._intact(fiji.place) and 9 <= windows.now < 10
    else:
        assert went_on(fiji, info) and windows.now == pytest.approx(10)
        assert not list(fiji.cache.iterdir()) and not interrupted.exists()


def test_another_process_that_replaces_the_engine_is_waited_for_no_longer(fiji, windows):
    fiji.detect()
    fiji.command()
    change(fiji.place, LIBRARY[0])
    with (fiji.cache / ".lock").open("a+") as handle, _lock(handle):
        info = fiji.detect()
    assert went_on(fiji, info) and windows.now == pytest.approx(10)


def test_a_session_checks_the_engine_before_every_start_of_its_jvm(fiji):
    session = engine.enable_bridge_session(fiji.work / "runs", max_requests=2)
    fiji.detect()
    process = session._process
    change(fiji.place, "classes/CytellectEngine.class")
    fiji.detect()
    # The running JVM has read its parts; hashing 190 MB for every field would undo what it saves.
    assert session._process is process and len(fiji.commands) == 1 and len(fiji.compiled) == 1
    fiji.detect()  # its two requests are used up
    assert session._process is not process and len(fiji.commands) == 2 and len(fiji.compiled) == 2
    session.close()
    change(fiji.place, LIBRARY[0])
    fiji.detect()
    assert len(fiji.commands) == 3 and len(fiji.compiled) == 3 and engine._intact(fiji.place)


def test_a_jvm_of_the_earlier_way_does_not_stand_for_a_checked_engine(fiji, monkeypatch):
    engine.enable_bridge_session(fiji.work / "runs")
    fiji.detect()
    change(fiji.place, LIBRARY[0])
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", ",")
    fiji.detect()
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "engine-start")
    fiji.detect()
    assert engine._intact(fiji.place) and len(fiji.commands) == 3


def test_the_two_ways_do_not_share_a_check_of_the_runtime(fiji, monkeypatch):
    engine.enable_bridge_session(fiji.work / "runs")
    fiji.detect()
    (fiji.path / engine.TENSORFLOW_JAR).write_bytes(b"changed")
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", ",")
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()


@pytest.mark.parametrize("paths", [",", "engine-start"])
def test_only_a_short_session_of_a_prepared_engine_leaves_out_the_slow_compiler(fiji, monkeypatch, paths):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", paths)
    found = {}
    for short in (False, True):
        engine.close_bridge_session()
        engine.enable_bridge_session(fiji.work / "runs", short=short)
        fiji.detect()
        found[short] = fiji.command()
    added = [item for item in found[True] if item not in found[False]]
    assert added == (["-XX:TieredStopAtLevel=1"] if paths == "engine-start" else [])
    assert [item for item in found[True] if item not in added] == found[False]


@pytest.mark.parametrize("reason", ["a missing jar", "no list", "a long path"])
def test_without_its_list_of_jars_the_engine_reads_the_whole_distribution(fiji, monkeypatch, reason):
    if reason == "a missing jar":
        (fiji.path / "jars/ij-1.54p.jar").unlink()
    elif reason == "no list":
        (fiji.assets / "classpath.lock.json").unlink()
    else:
        monkeypatch.setattr(engine, "MAX_CLASSPATH_CHARACTERS", 40)
    info = fiji.detect()
    command = fiji.command()
    assert command[command.index("-cp") + 1] == earlier_command(fiji, fiji.place / "classes")[-2]
    assert f"-Djava.library.path={fiji.place / 'natives'}" in command
    assert noted(info) == (None, "whole-distribution")


@pytest.mark.parametrize("in_a_session", [False, True])
@pytest.mark.parametrize("reason", ["a missing jar", "a cache that cannot be written"])
def test_the_library_of_the_whole_distribution_is_checked(fiji, reason, in_a_session):
    """The class path has its JAR then, and the record of the result names the pinned hash."""
    if in_a_session:
        engine.enable_bridge_session(fiji.work / "runs", max_requests=1)
    fiji.detect()
    fiji.command()
    if reason == "a missing jar":
        (fiji.path / "jars/ij-1.54p.jar").unlink()
    else:
        shutil.rmtree(fiji.cache)
        fiji.cache.write_bytes(b"not a folder")
    fiji.detect()
    fiji.command()
    (fiji.path / engine.TENSORFLOW_JAR).write_bytes(b"changed")
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()
    assert not fiji.commands


def script(name="prepare_engine"):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_list_of_jars_belongs_to_the_pinned_runtime():
    """The Windows edition reads the same list: its distribution has every JAR on it (corresponding-source.lock.json)."""
    assert script("build_local_bundle").source_allowed("engines/fiji/classpath.lock.json")
    assets = ROOT / "engines/fiji"
    listed, lock, windows = (json.loads((assets / f"{name}.lock.json").read_text(encoding="utf-8"))
                             for name in ("classpath", "runtime", "corresponding-source"))
    names = listed["jars"]
    assert listed["schema"] == "cytellect-fiji-classpath/1"
    # After a change of the runtime: uv run python scripts/prepare_engine.py --list-jars
    assert listed["runtime_lock_sha256"] == engine._sha(assets / "runtime.lock.json")
    pinned = {entry["path"] for entry in lock["plugins"]}
    assert set(names) <= pinned | {entry["path"].removeprefix("Fiji/") for entry in windows["files"]}
    # The order of the whole class path, and never the JAR that a prepared engine leaves unchecked.
    assert names == ["jars/protobuf-java-3.25.8.jar", *sorted(set(names) - {"jars/protobuf-java-3.25.8.jar"})]
    assert engine.TENSORFLOW_JAR in pinned and engine.TENSORFLOW_JAR not in names


def test_the_image_command_puts_the_engine_where_a_worker_looks_first(fiji):
    shipped = fiji.path / "cytellect-prepared" / fiji.place.name
    for _ in range(2):  # a second run finds it intact
        assert script().prepare(str(fiji.path)) == {
            "prepared": str(shipped), "bytes": sum(path.stat().st_size for path in shipped.rglob("*") if path.is_file())}
    assert len(fiji.compiled) == 1 and list(shipped.parent.iterdir()) == [shipped]
    engine.configure_bridge_cache(fiji.cache)
    fiji.detect()
    assert f"-Djava.library.path={shipped / 'natives'}" in fiji.command() and not fiji.cache.exists()


def test_the_image_command_fails_without_an_intact_engine(fiji, monkeypatch):
    """A worker goes on without one; an image is not to be published without one."""
    (fiji.path / "cytellect-prepared").write_bytes(b"not a folder")
    with pytest.raises(OSError):
        script().prepare(str(fiji.path))
    (fiji.path / "cytellect-prepared").unlink()
    damage_every_new_engine(monkeypatch)
    with pytest.raises(SystemExit):
        script().prepare(str(fiji.path))


def test_the_worker_image_runs_the_command_and_ends_unprivileged():
    dockerfile = (ROOT / "infra/Dockerfile.python").read_text(encoding="utf-8")
    lines = dockerfile.split("\nFROM base AS worker\n", 1)[1].split("\nFROM ", 1)[0].splitlines()
    prepared = lines.index("RUN /opt/venv/bin/python /app/scripts/prepare_engine.py")
    assert any("CYTELLECT_FIJI_EXECUTABLE=/opt/fiji" in line for line in lines[:prepared])
    assert [line for line in lines if line.startswith("USER ")][-1] == "USER 10001"


def test_the_jars_are_those_that_classes_were_loaded_from(tmp_path):
    runtime = tmp_path / "Fiji 2"
    log = tmp_path / "classes.log"
    log.write_text("\n".join([
        "java.lang.Object source: shared objects file", "java.util.List source: jrt:/java.base",
        f"ij.IJ source: {(runtime / 'jars/ij-1.54p.jar').as_uri()}", f"ij.Menus source: {(runtime / 'jars/ij-1.54p.jar').as_uri()}",
        f"StarDist2D source: {(runtime / 'plugins/StarDist_-0.3.0.jar').as_uri()}",
        "ij.IJ$$Lambda/0x01 source: ij.IJ", f"CytellectEngine source: {(tmp_path / 'classes').as_uri()}/",
        f"Other source: {(tmp_path / 'elsewhere.jar').as_uri()}"]) + "\n", encoding="utf-8")
    assert re.search("Fiji%202", log.read_text())
    assert script().loaded_jars(log, runtime) == {"jars/ij-1.54p.jar", "plugins/StarDist_-0.3.0.jar"}


def test_of_fiji_only_what_the_engine_reads_stays_in_a_public_image(tmp_path, monkeypatch):
    assets, runtime = tmp_path / "assets", tmp_path / "fiji"
    monkeypatch.setenv("CYTELLECT_ENGINE_ASSETS", str(assets))
    files = {"jars/a.jar": b"PK", "jars/b.jar": b"PK", "plugins/c.jar": b"PK", "jars/linux64/d.jar": b"PK", "lib/linux64/e.so.1": b"\x7fELF", "fiji-linux-x64": b"\x7fELF",
             "macros/f.ijm": b"words", "fiji.bat": b"words", "licenses/a.txt": b"words", "README.md": b"words", "java/linux64/jdk/bin/java": b"\x7fELF", "java/linux64/jdk/lib/g.jar": b"PK", "cytellect-prepared/engine/natives/h.so": b"\x7fELF"}
    for name, data in files.items():
        (runtime / name).parent.mkdir(parents=True, exist_ok=True)
        (runtime / name).write_bytes(data)
    assets.mkdir()
    for name, content in {"classpath": {"jars": ["jars/a.jar"]}, "images": {"jars": ["jars/a.jar", "jars/b.jar", "jars/jai-core-1.1.3.jar"]}, "runtime": {"plugins": [{"path": "plugins/c.jar"}]}}.items():
        (assets / f"{name}.lock.json").write_text(json.dumps(content))
    assert script().keep_what_is_read(str(runtime)) == {"jars": 3, "removed": 5}
    assert set(listing(runtime)) == set(files) - {"jars/linux64/d.jar", "lib/linux64/e.so.1", "fiji-linux-x64", "macros/f.ijm", "fiji.bat"}
    assert not (runtime / "macros").exists() and not (runtime / "jars/linux64").exists()
    (runtime / "jars/b.jar").unlink()
    with pytest.raises(SystemExit, match="jars/b.jar"):
        script().keep_what_is_read(str(runtime))
    # The files are taken out in a stage of their own: a layer above would only hide them.
    dockerfile = (ROOT / "infra/Dockerfile.python").read_text(encoding="utf-8")
    assert "prepare_engine.py --only-read\nFROM cloud-worker-base AS cloud-worker\nCOPY --from=cloud-engine /opt/fiji /opt/fiji\n" in dockerfile
    assert "fiji-build" not in dockerfile.split(" AS cloud-worker\n")[1]
