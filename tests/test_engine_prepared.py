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


def test_without_the_switch_the_engine_starts_as_before(fiji, monkeypatch):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", ",")
    fiji.ship()
    before = listing(fiji.path)
    info = fiji.detect()
    compiled = fiji.cache / f"bridge-{fiji.identity}"
    assert fiji.command() == earlier_command(fiji, compiled)
    assert list(fiji.cache.iterdir()) == [compiled] and len(fiji.compiled) == 1
    assert listing(fiji.path) == before and "class_path" not in info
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
    assert listing(fiji.path) == before and not fiji.cache.exists() and not fiji.compiled and "class_path" not in info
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
    assert "class_path" not in info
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


def test_an_engine_that_cannot_be_kept_intact_is_made_only_once_more(fiji, monkeypatch):
    fiji.detect()
    fiji.commands.clear()
    made = []

    def damaged(runtime, java, assets, target, env, prepare=engine.prepare_engine):
        prepare(runtime, java, assets, target, env)
        change(target, LIBRARY[0])
        made.append(target)

    monkeypatch.setattr(engine, "prepare_engine", damaged)
    change(fiji.place, LIBRARY[0])
    with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
        fiji.detect()
    assert len(made) == 1 and not fiji.commands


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
        with pytest.raises(engine.EngineUnavailable, match="fiji_artifact_hash_mismatch"):
            fiji.detect()
    assert not fiji.commands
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
print((engine._prepared_engine(runtime, java, engine._assets(), {}) / "classes/CytellectEngine.class").read_text())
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


@pytest.mark.parametrize("in_a_session", [False, True])
def test_the_engine_of_an_earlier_bridge_leaves_the_cache(fiji, in_a_session):
    if in_a_session:
        engine.enable_bridge_session(fiji.work / "runs")
    fiji.detect()
    earlier = fiji.place
    (fiji.cache / "bridge-0123456789abcdef01234567").mkdir()
    with (fiji.assets / "CytellectEngine.java").open("a") as source:
        source.write("// changed")
    fiji.detect()
    names = {path.name for path in fiji.cache.iterdir()}
    assert not earlier.exists() and len(names) == 2 and "bridge-0123456789abcdef01234567" in names
    assert len(fiji.compiled) == len(fiji.commands) == 2


@pytest.mark.parametrize("failures", [2, 3])
def test_a_file_that_windows_holds_open_is_waited_for(fiji, monkeypatch, failures):
    waited, renamed = [], []
    monkeypatch.setattr(engine.time, "sleep", waited.append)

    def rename(path, target, original=Path.rename):
        renamed.append(path.name)
        if len(renamed) <= failures:
            raise PermissionError(13, "in use")
        return original(path, target)

    monkeypatch.setattr(Path, "rename", rename)
    if failures == 3:
        with pytest.raises(engine.EngineUnavailable, match="fiji_process_unavailable"):
            fiji.detect()
        assert not list(fiji.cache.iterdir())
    else:
        fiji.detect()
        assert engine._intact(fiji.place)
    assert renamed == ["engine"] * 3 and waited.count(0.5) == 2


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
    assert info["class_path"] == "whole-distribution"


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
