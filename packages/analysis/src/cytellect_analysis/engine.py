"""Offline fixed Fiji / StarDist bridge. Never substitutes a different detector."""
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path

import numpy as np
import tifffile

from .contracts import Recipe
from .engine_diagnostics import (
    NativeCheckFailure,
    current_policy,
    owned_temporary_directory,
    pinned_java_environment,
    run_native_check,
)
from .field_bands import band_rows, label_areas, let_go
from .masks import validate_label_array, validate_labels
from .measurement import normalize_nucleolar_states
from .nuclear_parts import Part, detect_by_parts, needs_parts
from .options import fast
from .region_contracts import NuclearDetectorSpec
from .regions import _array_digest, _array_hash
from .steps import step_done
from .temporary_storage import ScratchCapacityExceeded, _lock

# What one run of the fixed -Xmx2g bridge holds, not a guarantee for every image. The pinned CSBDeep implementation
# retains predicted tiles; more of its own tiles alone do not bound total memory. Nuclear-only protocol 1.1 records bounded
# detector preprocessing; original quantitative pixels and canonical coordinates survive.
AUTOMATIC_DETECTION_PROFILE = "standard-2g"
MAX_AUTOMATIC_DETECTION_SIDE = 2048
MAX_AUTOMATIC_DETECTION_PIXELS = 2_700_000
# A field up to this side is detected in one run, on a copy that fits into it, unless its nuclei need more (in_tiles). A
# larger one is always detected in tiles (field_tiles.py), at the scale that its nuclei need.
ONE_RUN_FIELD_SIDE = 4096
# Four processor cores need up to twenty minutes for the tiles of so many pixels. A copy that would be larger is made this
# large, and the record says so.
MAX_COPY_PIXELS = 400_000_000

# A prepared engine (CYTELLECT_FAST_PATHS=engine-start) keeps what every start otherwise makes again: the compiled
# bridge, and TensorFlow's library, which the JVM otherwise unpacks from its pinned JAR into the scratch of each start.
SHIPPED_ENGINES = "cytellect-prepared"  # in the Fiji folder of an image (scripts/prepare_engine.py)
PREPARED_SCHEMA = "cytellect-engine-prepared/1"
TENSORFLOW_JAR = "jars/libtensorflow_jni-1.15.0.jar"
TENSORFLOW_LIBRARY = (("windows-x86_64/tensorflow_jni.dll",) if os.name == "nt" else
                      ("linux-x86_64/libtensorflow_jni.so", "linux-x86_64/libtensorflow_framework.so.1"))
# Windows starts no process whose command line is longer than 32,767 characters.
MAX_CLASSPATH_CHARACTERS = 30_000
LARGE_LABELS = "labels-of-tiles.npy"  # in the folder of a detection in tiles; the worker keeps its own copy


class EngineUnavailable(RuntimeError):
    """The pinned engine cannot safely execute the requested operation."""
    diagnostic: dict[str, object] | None = None


def nuclear_detection_shape(shape: tuple[int, int], *, detection_max_side: int | None = None,
                            in_tiles: bool = False) -> tuple[int, int]:
    """The shape of the copy that the detector sees; this is never a measurement-image transform.

    For one run it is bounded by what the engine holds, and never larger than the image. In tiles, as a field beyond
    ``ONE_RUN_FIELD_SIDE`` always is, the copy gets the side that is asked for, also where this enlarges the image.
    """
    if len(shape) != 2 or min(shape) < 1:
        raise ValueError("fiji_input_dimensions")
    if detection_max_side is not None and (type(detection_max_side) is not int or detection_max_side < 64):
        raise ValueError("fiji_detection_max_side_invalid")
    if in_tiles or max(shape) > ONE_RUN_FIELD_SIDE:
        factor = min((detection_max_side or max(shape)) / max(shape), math.sqrt(MAX_COPY_PIXELS / (shape[0] * shape[1])))
        return max(1, round(shape[0] * factor)), max(1, round(shape[1] * factor))
    factor = min(1.0, MAX_AUTOMATIC_DETECTION_SIDE / max(shape),
                 math.sqrt(MAX_AUTOMATIC_DETECTION_PIXELS / (shape[0] * shape[1])))
    if detection_max_side is not None:
        factor = min(factor, detection_max_side / max(shape))
    return max(1, math.floor(shape[0] * factor)), max(1, math.floor(shape[1] * factor))


def needs_tiles(shape: tuple[int, int], side: int | None) -> bool:
    """Whether a copy with this long side is larger than the finest one that a single run takes."""
    return side is not None and side > max(nuclear_detection_shape(shape))


def _fits_one_run(shape: tuple[int, int]) -> bool:
    return max(shape) <= MAX_AUTOMATIC_DETECTION_SIDE and shape[0] * shape[1] <= MAX_AUTOMATIC_DETECTION_PIXELS


def _nuclear_labels_to_original(labels: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """Nearest pixel-centre sampling, exact integer labels, no relabelling/merges."""
    y = ((2 * np.arange(shape[0], dtype=np.int64) + 1) * labels.shape[0]) // (2 * shape[0])
    x = ((2 * np.arange(shape[1], dtype=np.int64) + 1) * labels.shape[1]) // (2 * shape[1])
    return labels[np.ix_(y, x)]


def _assets() -> Path:
    configured = os.environ.get("CYTELLECT_ENGINE_ASSETS")
    assets = Path(configured) if configured else Path(__file__).resolve().parents[4] / "engines" / "fiji"
    if not (assets / "runtime.lock.json").is_file():
        raise EngineUnavailable("fiji_assets_unavailable")
    return assets


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# A process that keeps a bridge session (#317 A1) verifies the pinned runtime once, not for every field: the
# check reads every plugin jar. Keyed by the runtime, the lock file and the way the engine starts, and only kept while a
# session is enabled.
_verified_runtimes: dict[tuple[str, str, bool], tuple[Path, Path, dict]] = {}


def runtime_info(executable: str) -> tuple[Path, Path, dict]:
    if not executable:
        raise EngineUnavailable("fiji_not_configured")
    if _session is not None:
        key = (str(Path(executable).resolve()), _sha(_assets() / "runtime.lock.json"), fast("engine-start"))
        if key not in _verified_runtimes:
            _verified_runtimes[key] = _verify_runtime(executable)
        return _verified_runtimes[key]
    return _verify_runtime(executable)


def _verify_runtime(executable: str) -> tuple[Path, Path, dict]:
    location = Path(executable).resolve()
    runtime = location if location.is_dir() else location.parent
    lock = json.loads((_assets() / "runtime.lock.json").read_text(encoding="utf-8"))
    java_name = "java.exe" if os.name == "nt" else "java"
    candidates = sorted((runtime / "java").glob("**/bin/" + java_name))
    # Where a prepared engine is kept, _tensorflow_jar checks this JAR whenever it is read or on the class path.
    unread = TENSORFLOW_JAR if candidates and _engine_place(runtime, candidates[0], _assets()) is not None else None
    for entry in lock["plugins"]:
        path = runtime / entry["path"]
        if entry["path"] != unread and (not path.is_file() or _sha(path) != entry["sha256"]):
            raise EngineUnavailable("fiji_artifact_hash_mismatch")
    model = lock["model"]
    with zipfile.ZipFile(runtime / model["container"]) as jar:
        if hashlib.sha256(jar.read(model["member"])).hexdigest() != model["sha256"]:
            raise EngineUnavailable("fiji_model_hash_mismatch")
    if not candidates:
        raise EngineUnavailable("fiji_bundled_jdk_unavailable")
    return runtime, candidates[0], lock


def _classpath(runtime: Path, compiled: Path) -> str:
    # TF1.15 protobuf generated classes require the 3.x compatibility runtime.
    # Do not let the distribution's protobuf4 precede the pinned copy.
    return os.pathsep.join(map(str, [compiled, runtime / "jars/protobuf-java-3.25.8.jar", runtime / "jars/*", runtime / "plugins/*"]))


def _listed_classpath(runtime: Path, compiled: Path, assets: Path) -> str | None:
    """The class path of a prepared engine: the JARs the bridge reads classes from (classpath.lock.json), not the more
    than six hundred of the distribution. None, for the whole distribution, when one of them is missing or the list is
    too long for a command line."""
    try:
        listed = json.loads((assets / "classpath.lock.json").read_text(encoding="utf-8"))["jars"]
    except FileNotFoundError:
        return None
    jars = [runtime / name for name in listed]
    classpath = os.pathsep.join(map(str, [compiled, *jars]))
    return classpath if len(classpath) <= MAX_CLASSPATH_CHARACTERS and all(map(Path.is_file, jars)) else None


def _run(command: list[str], directory: Path, timeout: int, env: dict) -> None:
    policy = current_policy()
    if policy is not None:
        policy.record({"operation": "compile_bridge" if Path(command[0]).stem.lower() == "javac" else "run_engine",
                       "state": "running", "timeout_seconds": timeout})
        try:
            event = run_native_check(command, directory, timeout, env)
        except NativeCheckFailure as error:
            error.event["state"] = "failed"
            policy.record(error.event)
            failure = EngineUnavailable(str(error))
            failure.diagnostic = error.event
            raise failure from error
        event["state"] = "passed"
        policy.record(event)
        return
    try:
        completed = subprocess.run(
            command, cwd=directory, env=env, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise EngineUnavailable("fiji_timeout") from exc
    except OSError as exc:
        raise EngineUnavailable("fiji_process_unavailable") from exc
    if completed.returncode:
        raise EngineUnavailable("fiji_execution_failed")


@contextmanager
def _private_java_scratch(output: Path, scratch_root: Path | None):
    base = scratch_root if scratch_root is not None else output.parent
    if base.is_symlink() or base.is_junction():
        raise EngineUnavailable("fiji_temporary_path_invalid")
    base = base.resolve()
    # The legacy TF1.15 Windows binary does not support long model paths.
    longest_suffix = "/j-12345678/models/GenericNetwork_" + "0" * 32 + "/variables/variables.data-00000-of-00001"
    if os.name == "nt" and len(str(base) + longest_suffix) > 240:
        raise EngineUnavailable("fiji_temporary_path_too_long")
    base.mkdir(parents=True, exist_ok=True)
    try:
        with owned_temporary_directory(prefix="j-", directory=base) as temporary:
            yield temporary
    except NativeCheckFailure as error:
        failure = EngineUnavailable(str(error))
        failure.diagnostic = error.event
        raise failure from None
    except ScratchCapacityExceeded:
        raise EngineUnavailable("fiji_temporary_cleanup_pending") from None


def compile_fiji_bridge(runtime: Path, java: Path, assets: Path, compiled: Path, env: dict) -> None:
    compiled.mkdir(exist_ok=True)
    javac = java.with_name("javac.exe" if os.name == "nt" else "javac")
    policy = current_policy()
    _run([str(javac), "-encoding", "UTF-8", "-cp", _classpath(runtime, compiled), "-d", str(compiled),
          str(assets / "CytellectPreferences.java"), str(assets / "CytellectEngine.java")], compiled.parent,
         policy.compile_seconds if policy is not None else 300, env)


# Where a worker keeps the compiled bridge (#317 A1, requirement SP-03); None compiles into each output.
_bridge_cache: Path | None = None


def configure_bridge_cache(directory: Path | None) -> None:
    """Compile the bridge once per installed version into `directory` instead of into every output."""
    global _bridge_cache
    _bridge_cache = directory


def _bridge_identity(runtime: Path, java: Path, assets: Path) -> str:
    """Names what is made from this runtime lock, these bridge sources, this Fiji and this Java executable."""
    identity = hashlib.sha256()
    for path in (assets / "runtime.lock.json", assets / "CytellectPreferences.java", assets / "CytellectEngine.java"):
        identity.update(_sha(path).encode("ascii"))
    identity.update(str(runtime).encode("utf-8"))
    identity.update(str(java).encode("utf-8"))
    return identity.hexdigest()[:24]


def _compiled_bridge(runtime: Path, java: Path, assets: Path, output: Path, env: dict) -> Path:
    """The compiled bridge for this runtime, Java and bridge source.

    With a cache, the classes are compiled once into a directory named after the runtime lock, the bridge sources
    and the Java executable, and moved into place only when complete, so a concurrent compile or an interrupted one
    never leaves partial classes in use. Without one, each output compiles its own copy, as before.
    """
    if _bridge_cache is None:
        compiled = output / "classes"
        compile_fiji_bridge(runtime, java, assets, compiled, env)
        return compiled
    compiled = _bridge_cache / f"bridge-{_bridge_identity(runtime, java, assets)}"
    if (compiled / "CytellectEngine.class").is_file():
        return compiled
    _bridge_cache.mkdir(parents=True, exist_ok=True)
    staging = _bridge_cache / f".compile-{uuid.uuid4().hex[:12]}"
    staging.mkdir()
    try:
        compile_fiji_bridge(runtime, java, assets, staging / "classes", env)
        try:
            os.rename(staging / "classes", compiled)
        except OSError:
            if not (compiled / "CytellectEngine.class").is_file():
                raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return compiled


def _tensorflow_jar(runtime: Path, assets: Path) -> Path:
    """The pinned JAR of TensorFlow's library, checked now."""
    lock = json.loads((assets / "runtime.lock.json").read_text(encoding="utf-8"))
    pinned = {entry["path"]: entry["sha256"] for entry in lock["plugins"]}
    container = runtime / TENSORFLOW_JAR
    if not container.is_file() or _sha(container) != pinned.get(TENSORFLOW_JAR):
        raise EngineUnavailable("fiji_artifact_hash_mismatch")
    return container


def prepare_engine(runtime: Path, java: Path, assets: Path, target: Path, env: dict) -> None:
    """Make a prepared engine in the new directory `target`: classes/, natives/ and prepared.json, the SHA-256 of each.

    The recorded hash of the library is that of the bytes in its JAR, so a copy that was not written completely fails its
    first check.
    """
    container = _tensorflow_jar(runtime, assets)
    (target / "natives").mkdir(parents=True)
    compile_fiji_bridge(runtime, java, assets, target / "classes", env)
    files = {path.relative_to(target).as_posix(): _sha(path)
             for path in sorted((target / "classes").rglob("*")) if path.is_file()}
    with zipfile.ZipFile(container) as jar:
        for member in TENSORFLOW_LIBRARY:
            name, digest = "natives/" + member.rpartition("/")[2], hashlib.sha256()
            with jar.open("org/tensorflow/native/" + member) as source, (target / name).open("xb") as copy:
                while chunk := source.read(1024 * 1024):
                    copy.write(chunk)
                    digest.update(chunk)
            files[name] = digest.hexdigest()
    (target / "prepared.json").write_text(
        json.dumps({"schema": PREPARED_SCHEMA, "files": files}, indent=2) + "\n", encoding="utf-8")


def _intact(engine: Path) -> bool:
    """Whether a prepared engine holds exactly the files its record names, unchanged, and the ones a start needs."""
    needed = {"classes/CytellectEngine.class", *("natives/" + member.rpartition("/")[2] for member in TENSORFLOW_LIBRARY)}
    try:
        record = json.loads((engine / "prepared.json").read_text(encoding="utf-8"))
        files = record["files"]
        present = {path.relative_to(engine).as_posix() for path in engine.rglob("*") if path.is_file()}
        return (record["schema"] == PREPARED_SCHEMA and needed <= files.keys()
                and present == files.keys() | {"prepared.json"}
                and all(_sha(engine / name) == digest for name, digest in files.items()))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _engine_place(runtime: Path, java: Path, assets: Path) -> Path | None:
    """Where the prepared engine of this runtime is, or will be: the one an image ships in its Fiji directory, or one in
    the worker's cache. Never made in the Fiji directory of an installed edition, whose setup compares every file there
    (scripts/fiji_setup.py, verify_existing_runtime). None keeps the earlier way: without the switch, in the Store
    package, which ships its own parts, and in a process without a cache, such as the installation check."""
    if not fast("engine-start") or (runtime.parent / "store-package.json").is_file():
        return None
    name = f"engine-{_bridge_identity(runtime, java, assets)}"
    shipped = runtime / SHIPPED_ENGINES / name
    if shipped.is_dir():
        return shipped
    return None if _bridge_cache is None else _bridge_cache / name


def _prepared_engine(runtime: Path, java: Path, assets: Path, place: Path, env: dict) -> bool:
    """Whether the prepared engine of `place` is there and intact. One in the worker's cache is made, or made again, when
    it is not. It only saves time, so a failure to do so stops no detection (`_prepared_launch`). One that an image ships
    is never made here, and a changed file stops the start."""
    cached = place.parent == _bridge_cache
    if cached:
        _tidy_cache(place)
    if _intact(place):
        return True
    if not cached:
        raise EngineUnavailable("fiji_artifact_hash_mismatch")
    try:
        _make_engine(runtime, java, assets, place, env)
    except (OSError, EngineUnavailable):
        return False
    return _intact(place)


def _make_engine(runtime: Path, java: Path, assets: Path, place: Path, env: dict) -> None:
    """Prepare an engine under another name and rename it when it is complete: one whose preparation was interrupted is
    never used, and of two that were prepared at once the first stays. An OSError when that is not possible within ten
    seconds: on Windows a virus scanner can hold the new files open, and the JVM of another worker the present ones."""
    staging = place.parent / f".prepare-{uuid.uuid4().hex[:12]}"
    try:
        prepare_engine(runtime, java, assets, staging / "engine", env)
        deadline, attempts = time.monotonic() + 10, 0
        while True:
            try:
                if not place.exists():
                    (staging / "engine").rename(place)
                    break
                # One process at a time, so that none moves away the engine that another has just put there.
                with (place.parent / ".lock").open("a+") as handle, _lock(handle):
                    if not _intact(place):
                        place.rename(staging / "replaced")
                        (staging / "engine").rename(place)
                break
            except OSError:
                attempts, remaining = attempts + 1, deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(0.25 * attempts, 1, remaining))
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _tidy_cache(place: Path) -> None:
    """Before each start of a JVM from this engine: renew its time, and remove what no worker uses any more. That is an
    engine of another version from which none was started for a day, far longer than a JVM runs, and a preparation
    interrupted over an hour ago. Each can hold 190 MB."""
    with suppress(OSError):
        os.utime(place)
    with suppress(OSError):
        for path in place.parent.iterdir():
            with suppress(OSError):
                hours = (time.time() - path.stat().st_mtime) / 3600
                if (hours > 24 and path != place and re.fullmatch("engine-[0-9a-f]{24}", path.name)
                        or hours > 1 and path.name.startswith(".prepare-")):
                    shutil.rmtree(path, ignore_errors=True)


def _prepared_launch(runtime: Path, java: Path, assets: Path, place: Path, output: Path,
                     env: dict) -> tuple[Path, list[str]]:
    """The bridge's classes and the arguments of a new JVM where a prepared engine is kept.

    Without that engine it starts the earlier way, from a bridge compiled into this output and the whole distribution, so
    that a detection always goes on. TensorFlow's JAR is checked whenever it is on the class path.
    """
    if _session is not None:
        _session.close()  # on Windows the JVM that ends now holds open the library that may have to be replaced
    if not _prepared_engine(runtime, java, assets, place, env):
        _tensorflow_jar(runtime, assets)
        compile_fiji_bridge(runtime, java, assets, output / "classes", env)
        return output / "classes", []
    compiled = place / "classes"
    native_args = ["-Djava.library.path=" + str(place / "natives"), "-XX:+UseSerialGC"]
    if _session is not None and _session.short:
        native_args.append("-XX:TieredStopAtLevel=1")
    if (classpath := _listed_classpath(runtime, compiled, assets)) is not None:
        native_args += ["-cp", classpath]
    else:
        _tensorflow_jar(runtime, assets)
    return compiled, native_args


# Where a prepared engine is kept: its place, and how the last JVM was started (_prepared_launch). A session's later
# requests have the same launch for as long as that JVM serves them.
_launched: tuple[Path, Path, list[str]] | None = None


def _bridge_launch(runtime: Path, java: Path, output: Path) -> tuple[Path, Path, dict, list[str]]:
    global _launched
    packaged = (runtime.parent / "store-package.json").is_file()
    assets = _assets()
    env = pinned_java_environment(os.environ.copy())
    env.update({"CUDA_VISIBLE_DEVICES": "-1", "TF_CPP_MIN_LOG_LEVEL": "3", "OMP_NUM_THREADS": "1"})
    native_args: list[str] = []
    if packaged:
        compiled = runtime / "cytellect-classes"
        natives = runtime / "cytellect-natives"
        if not (natives / "tensorflow_jni.dll").is_file() or not (compiled / "CytellectEngine.class").is_file():
            raise EngineUnavailable("fiji_package_incomplete")
        native_args = ["-Djava.library.path=" + str(natives), "-Dcytellect.packaged=true"]
    elif (place := _engine_place(runtime, java, assets)) is not None:
        if (_launched is None or _launched[0] != place
                or _session is None or not _session.started_from(_launched[1])):
            _launched = (place, *_prepared_launch(runtime, java, assets, place, output, env))
        _, compiled, native_args = _launched
    else:
        compiled = _compiled_bridge(runtime, java, assets, output, env)
    return assets, compiled, env, native_args


def _java_command(runtime: Path, java: Path, compiled: Path, scratch: Path, native_args: list[str]) -> list[str]:
    return [
        str(java), "--add-opens=java.base/java.lang=ALL-UNNAMED", "-Djava.awt.headless=true",
        "-Djava.util.prefs.PreferencesFactory=CytellectPreferences",
        "-Djava.io.tmpdir=" + str(scratch), "-Duser.home=" + str(scratch),
        "-Dimagej.tensorflow.models.dir=" + str(scratch / "models"),
        "-Dimagej.dir=" + str(runtime), "-Dscijava.log.level=error",
        *native_args, "-Xmx2g", *([] if "-cp" in native_args else ["-cp", _classpath(runtime, compiled)]),
        "CytellectEngine",
    ]


def _execute_bridge(output: Path, runtime: Path, java: Path, scratch_root: Path | None) -> Path:
    """One locked process path for the legacy and nuclear-only operations."""
    assets, compiled, env, native_args = _bridge_launch(runtime, java, output)
    policy = current_policy()
    timeout = policy.execution_seconds if policy is not None else 1800
    if _session is not None and policy is None:
        _session.run(output / "request.json", (runtime, java, compiled, env, native_args), timeout)
    else:
        with _private_java_scratch(output, scratch_root) as scratch:
            _run([*_java_command(runtime, java, compiled, scratch, native_args), str(output / "request.json")],
                 output, timeout, env)
    step_done()
    if "-cp" not in native_args and _engine_place(runtime, java, assets) is not None:
        # The record says when a prepared engine, or only its list of JARs, could not be used.
        result = output / "engine-result.json"
        info = json.loads(result.read_text(encoding="utf-8"))
        info.update({"class_path": "whole-distribution"} if native_args else
                    {"class_path": "whole-distribution", "prepared_engine": "not-used"})
        result.write_text(json.dumps(info), encoding="utf-8")
    return assets


class BridgeSession:
    """One JVM that runs the fixed bridge for the successive requests of one worker process (#317 A1).

    The JVM, its ImageJ context and the loaded StarDist model stay warm between requests, so a field costs its
    detection instead of a JVM start and a model load. Each request is the request.json a one-shot run reads, in its
    own output directory, with the same command line apart from the session flag. Any failure, a timeout or a change
    of runtime ends the JVM, and the next request starts a new one. The JVM's scratch (model files, temporary files)
    is an owned temporary directory under `scratch_root`, released when the JVM ends. A JVM unused for
    `idle_seconds` (five minutes: a researcher's next run in the same sitting starts warm) or after `max_requests`
    requests is ended, which returns its memory and bounds what a long session can accumulate. Used by one thread.
    A `short` session starts a prepared engine with the JVM's quick compiler only: the first field comes sooner and
    each later one takes longer, so that after a few large fields in a row the total is higher.
    """

    def __init__(self, scratch_root: Path, *, idle_seconds: float = 300, max_requests: int = 100, short: bool = False):
        self.scratch_root = scratch_root
        self.idle_seconds = idle_seconds
        self.max_requests = max_requests
        self.short = short
        self._process: subprocess.Popen[str] | None = None
        self._answers: queue.Queue[str | None] | None = None
        self._stack: ExitStack | None = None
        self._key: tuple | None = None
        self._requests = 0
        self._last = 0.0

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def started_from(self, compiled: Path) -> bool:
        """Whether the next request runs in the present JVM, and that JVM was started from these classes."""
        return (self.running and self._requests < self.max_requests and self._key is not None
                and self._key[2] == str(compiled))

    def _start(self, runtime: Path, java: Path, compiled: Path, env: dict, native_args: list[str]) -> None:
        stack = ExitStack()
        try:
            scratch = stack.enter_context(_private_java_scratch(self.scratch_root, self.scratch_root))
            process = subprocess.Popen(
                [*_java_command(runtime, java, compiled, scratch, native_args), "--session"], cwd=scratch, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding="utf-8", bufsize=1,
            )
        except OSError as exc:
            stack.close()
            raise EngineUnavailable("fiji_process_unavailable") from exc
        except BaseException:
            stack.close()
            raise
        answers: queue.Queue[str | None] = queue.Queue()

        def read() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                answers.put(line.strip())
            answers.put(None)

        threading.Thread(target=read, daemon=True).start()
        self._process, self._answers, self._stack, self._requests = process, answers, stack, 0

    def run(self, request: Path, launch: tuple, timeout: float) -> None:
        runtime, java, compiled, env, native_args = launch
        key = (str(runtime), str(java), str(compiled), tuple(native_args))
        if not self.running or self._key != key or self._requests >= self.max_requests:
            self.close()
            self._start(runtime, java, compiled, env, native_args)
            self._key = key
        assert self._process is not None and self._process.stdin is not None and self._answers is not None
        try:
            self._process.stdin.write(str(request) + "\n")
            self._process.stdin.flush()
        except OSError as exc:
            self.close()
            raise EngineUnavailable("fiji_execution_failed") from exc
        try:
            answer = self._answers.get(timeout=timeout)
        except queue.Empty:
            self.close(force=True)
            raise EngineUnavailable("fiji_timeout") from None
        if answer != "ok":
            self.close()
            raise EngineUnavailable("fiji_execution_failed")
        self._requests += 1
        self._last = time.monotonic()

    def close_if_idle(self) -> None:
        if self._process is not None and time.monotonic() - self._last >= self.idle_seconds:
            self.close()

    def close(self, *, force: bool = False) -> None:
        """End the JVM: it ends its session when its input closes; a JVM that timed out is killed at once."""
        process, self._process = self._process, None
        if process is not None:
            try:
                if force:
                    raise subprocess.TimeoutExpired(process.args, 0)
                if process.stdin is not None:
                    process.stdin.close()
                process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait(timeout=10)
        stack, self._stack = self._stack, None
        if stack is not None:
            stack.close()
        self._answers = None


_session: BridgeSession | None = None


def enable_bridge_session(scratch_root: Path, **options) -> BridgeSession:
    """Run the bridge in one JVM for this process's later requests (a worker's analysis session)."""
    global _session
    if _session is None:
        _session = BridgeSession(scratch_root, **options)
    return _session


def close_bridge_session() -> None:
    global _session
    session, _session = _session, None
    if session is not None:
        session.close()
    _verified_runtimes.clear()


def stop_kept_engine() -> None:
    """End the JVM that this process keeps for its next request, for work that needs its two gigabytes. The next
    detection starts it again."""
    if _session is not None:
        _session.close()


def warm_up(executable: str, scratch_root: Path) -> bool:
    """Start this process's bridge session ahead of a run: the JVM, its ImageJ context and the StarDist model (#317,
    requirement SP-10). Returns whether the engine answered.

    One ordinary nuclear-only detection runs on the bundled public installation-check image (with a prepared engine, on
    a corner of it) through the same path as a real request (`runtime_info`, `_bridge_launch`, `BridgeSession.run`), so
    the JVM is keyed and timed as the next real request expects and is not restarted for it. Its output goes to an
    owned temporary directory under `scratch_root` and is discarded: no researcher image is read and nothing is saved.
    Without a bridge session (a one-shot JVM would end at once) or without a usable Fiji, it does nothing.
    """
    if _session is None or not executable:
        return False
    from .install_check import FIXTURE

    try:
        image = tifffile.imread(FIXTURE)
        if fast("engine-start"):
            image = image[:320, :320]  # enough to start every part of the engine
        with owned_temporary_directory(prefix="warm-", directory=scratch_root) as temporary:
            detect_nuclei(image, NuclearDetectorSpec(), temporary / "engine", executable, scratch_root=temporary)
    except (EngineUnavailable, NativeCheckFailure, ScratchCapacityExceeded, OSError, ValueError):
        return False
    return True


def _engine_identity(assets: Path, java: Path, lock: dict, *, automatic: bool) -> dict:
    return {
        "model_sha256": lock["model"]["sha256"],
        "runtime_lock_sha256": _sha(assets / "runtime.lock.json"),
        "bridge_sha256": _sha(assets / "CytellectEngine.java"),
        "coordinate_transform": {"scale_x": 1, "scale_y": 1},
        "artifacts": [{"path": p["path"], "sha256": p["sha256"]} for p in lock["plugins"]],
        "java_executable_sha256": _sha(java),
        "automatic_detection_admission": {
            "profile": AUTOMATIC_DETECTION_PROFILE, "applied": automatic,
            "max_side_px": MAX_AUTOMATIC_DETECTION_SIDE, "max_pixels": MAX_AUTOMATIC_DETECTION_PIXELS,
        },
    }


def detect_nuclei(image: np.ndarray, parameters: NuclearDetectorSpec, output_dir: Path,
                  executable: str, scratch_root: Path | None = None, *,
                  detection_max_side: int | None = None, in_tiles: bool = False) -> tuple[np.ndarray, dict]:
    """Detect nuclei with bounded preprocessing; measure only the original plane.

    Channel identity and explicit nuclear-stain confirmation belong to the
    versioned region recipe. This fixed adapter never changes measurement pixels.
    An explicit maximum is detection-only. Without ``in_tiles`` it never enlarges a small image, and its omission
    preserves the existing capacity-only behavior and its provenance. With ``in_tiles``, and for every field beyond
    ``ONE_RUN_FIELD_SIDE``, the detector sees the copy at the side asked for: what one run cannot hold in overlapping
    tiles. The labels of such a large field are a file in ``output_dir``, read through memory.
    """
    from skimage.transform import resize

    parameters = NuclearDetectorSpec.model_validate(parameters)
    if not isinstance(image, np.ndarray) or image.ndim != 2 or min(image.shape) < 1:
        raise ValueError("fiji_input_dimensions")
    if image.dtype not in (np.uint8, np.uint16):
        raise ValueError("fiji_input_format")
    detection_shape = nuclear_detection_shape(image.shape, detection_max_side=detection_max_side, in_tiles=in_tiles)
    scaled = detection_shape != image.shape
    large = max(image.shape) > ONE_RUN_FIELD_SIDE
    enlarged = max(detection_shape) > max(image.shape)
    runtime, java, lock = runtime_info(executable)
    output = output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sample = "|u1" if image.dtype.itemsize == 1 else "<u2"
    transform = {
        "scale_x": detection_shape[1] / image.shape[1],
        "scale_y": detection_shape[0] / image.shape[0],
        "original_shape_yx": list(image.shape), "detection_shape_yx": list(detection_shape),
        "mapping": "pixel-center", "image_interpolation": "bilinear", "anti_aliasing": True,
        "image_rounding": "numpy-rint-to-source-dtype", "label_interpolation": "nearest",
        "canonical_coordinates": "original-image",
    } if scaled else {
        "scale_x": 1, "scale_y": 1,
        "original_shape_yx": list(image.shape), "detection_shape_yx": list(detection_shape),
        "mapping": "pixel-center", "image_interpolation": "none", "anti_aliasing": False,
        "image_rounding": "none", "label_interpolation": "identity",
        "canonical_coordinates": "original-image",
    }
    received = {"input_shape_yx": list(image.shape), "input_dtype": image.dtype.name, "input_sha256": _array_hash(image, sample)}
    if large or not _fits_one_run(detection_shape):
        labels, info = _detect_in_tiles(image, detection_shape, parameters, output, runtime, java, scratch_root)
        info.update(_engine_identity(_assets(), java, lock, automatic=True))
        info.update({"nuclear_detector_protocol_version": "1.3.0", **received, "coordinate_transform": transform,
                     **({"requested_detection_max_side_px": detection_max_side} if detection_max_side is not None else {}),
                     "detection_resize_policy": "explicit-max-side-in-tiles", "detection_resize_applied": scaled,
                     "canonical_labels_sha256": _array_hash(labels, "<u4")})
        (output / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        return labels, info
    detection_image = image
    if scaled:
        detection_image = np.rint(resize(image, detection_shape, order=1, mode="reflect", clip=True,
                                        preserve_range=True, anti_aliasing=True)).astype(image.dtype)
    labels, info, assets = _run_nuclear(detection_image, parameters, output, runtime, java, scratch_root)
    info.update(_engine_identity(assets, java, lock, automatic=True))
    info.update({"nuclear_detector_protocol_version": "1.0.0", **received})
    if scaled:
        tifffile.imwrite(output / "nuclei-detection.tif", labels, photometric="minisblack")
        labels = _nuclear_labels_to_original(labels, image.shape)
        # Both the returned array consumed by the worker and the canonical engine
        # TIFF use original coordinates. Only this private diagnostic retains the
        # coarse labels; measurements never consume detection_image.
        tifffile.imwrite(output / "nuclei.tif", labels.astype(np.float32), photometric="minisblack")
    hashes = {"detection_input_sha256": _array_hash(detection_image, sample), "canonical_labels_sha256": _array_hash(labels, "<u4")}
    if scaled:
        info.update({"nuclear_detector_protocol_version": "1.1.0", "coordinate_transform": transform, **hashes})
    if detection_max_side is not None:
        info.update({
            "nuclear_detector_protocol_version": "1.3.0" if enlarged else "1.2.0",
            "requested_detection_max_side_px": detection_max_side,
            "detection_resize_policy": "explicit-max-side-in-tiles" if enlarged else "explicit-max-side-with-capacity-bound",
            "detection_resize_applied": scaled, **hashes,
        })
        if not scaled:
            info["coordinate_transform"] = transform
    (output / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return labels, info


def _run_nuclear(plane: np.ndarray, parameters: NuclearDetectorSpec, output: Path, runtime: Path, java: Path,
                 scratch_root: Path | None, *, normalized: bool = False) -> tuple[np.ndarray, dict, Path]:
    """One run of the detector: the labels of the plane it was given, and what it says about itself."""
    tifffile.imwrite(output / "nuclear.tif", plane, photometric="minisblack")
    request = {"directory": str(output), "mode": "nuclear-only",
               "detector": parameters.model_dump(mode="json"), "reuse_nuclei": False}
    if normalized:
        request["normalized"] = True
    (output / "request.json").write_text(json.dumps(request), encoding="utf-8")
    assets = _execute_bridge(output, runtime, java, scratch_root)
    array = tifffile.imread(output / "nuclei.tif")
    if (array.shape != plane.shape or not np.isfinite(array).all() or np.any(array < 0)
            or np.any(array != np.floor(array)) or np.any(array >= 2**24)):
        raise EngineUnavailable("fiji_invalid_output_labels")
    info = json.loads((output / "engine-result.json").read_text(encoding="utf-8"))
    if (info.get("operation") != "nuclear-only" or info.get("model") != parameters.model
            or info.get("parameters") != parameters.model_dump(mode="json")):
        raise EngineUnavailable("fiji_invalid_output_provenance")
    return array.astype(np.uint32), info, assets


@contextmanager
def _running_engine(scratch_root: Path) -> Iterator[None]:
    """One JVM for all tiles of a field, also where the process keeps none for its other requests."""
    if _session is not None or current_policy() is not None:
        yield
        return
    enable_bridge_session(scratch_root)
    try:
        yield
    finally:
        close_bridge_session()


def _detect_in_tiles(image: np.ndarray, shape: tuple[int, int], parameters: NuclearDetectorSpec, output: Path,
                     runtime: Path, java: Path, scratch_root: Path | None) -> tuple[np.ndarray, dict]:
    """Labels in original coordinates, detected on a copy of any size. Every tile is normalized by the percentiles of the
    whole copy, as one run would do it: a tile without nuclei stays as dark as it is."""
    from .field_tiles import (
        CORE_PX,
        MARGIN_PX,
        JoinedNuclei,
        Tile,
        copy_window,
        detector_levels,
        normalized,
        restored,
        tiles,
    )

    counts, digest = np.zeros(2 ** (8 * image.dtype.itemsize), np.int64), _array_digest(shape, "|u1" if image.dtype.itemsize == 1 else "<u2")
    for rows in band_rows(shape, 2 ** 22):
        seen = copy_window(image, shape, (rows, slice(0, shape[1])))
        counts += np.bincount(seen.ravel(), minlength=counts.size)
        digest.update(np.ascontiguousarray(seen, dtype=seen.dtype.newbyteorder("<")))
    low, high = detector_levels(counts, (parameters.percentile_low, parameters.percentile_high))
    whole = (slice(0, shape[0]), slice(0, shape[1]))
    parts = [Tile(whole, whole)] if _fits_one_run(shape) else tiles(shape, core=CORE_PX, margin=MARGIN_PX)
    copied = np.lib.format.open_memmap(output / "nuclei-copy.npy", mode="w+", dtype=np.uint32, shape=shape)
    joined, info = JoinedNuclei(copied, parameters.nms), dict[str, object]()
    with _running_engine(scratch_root if scratch_root is not None else output.parent):
        for part in parts:
            plane = normalized(copy_window(image, shape, part.window), low, high)
            found, info, _ = _run_nuclear(plane, parameters, output, runtime, java, scratch_root, normalized=True)
            joined.add(part, found)
            let_go(image, copied)
        if max(image.shape) > ONE_RUN_FIELD_SIDE:
            stop_kept_engine()
    joined.finish()
    numbers = np.zeros(joined.last + 1, np.uint32)
    numbers[sorted(joined.areas)] = np.arange(1, len(joined.areas) + 1)
    path = output / LARGE_LABELS
    target = np.lib.format.open_memmap(path, mode="w+", dtype=np.uint32, shape=image.shape)
    restored(copied, image.shape, target, numbers)
    target.flush()
    del copied, joined.labels, target  # closed: Windows deletes no file that is open
    for name in ("nuclei-copy.npy", "nuclear.tif", "nuclei.tif"):
        (output / name).unlink()
    labels: np.ndarray = np.load(path, mmap_mode="r", allow_pickle=False)
    info.update({
        "detection_tiles": {"count": len(parts), "core_px": CORE_PX, "margin_px": MARGIN_PX,
                            "normalization_low": low, "normalization_high": high,
                            "seen_by_two_tiles_kept_once": joined.dropped, "pieces_put_together": joined.joined,
                            "on_a_border_taken_from_the_neighbour": joined.beside},
        "detection_input_sha256": digest.hexdigest(),
    })
    if max(image.shape) > ONE_RUN_FIELD_SIDE:
        return labels, info
    small = np.array(labels)
    del labels
    path.unlink()
    return small, info


def detect(
    channels: dict[str, np.ndarray],
    recipe: Recipe,
    output_dir: Path,
    executable: str,
    nuclei: np.ndarray | None = None,
    scratch_root: Path | None = None,
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Detect on original-resolution copies; optional edited nuclei are preserved exactly.

    The worker owns process-tree cancellation and memory/time enforcement. All
    transient pixels stay inside the private attempt directory. Short model/native
    scratch is also private and must be within the owning attempt when used by a
    worker, so forced termination remains covered by attempt-retention cleanup.
    """
    if recipe.id == "ncl-legacy-rgb":
        from .legacy import detect_legacy_nucleoli, labels_to_original, prepare_legacy_channels

        output_dir.mkdir(parents=True, exist_ok=True)
        _, coarse_dapi, transform = prepare_legacy_channels(channels, recipe)
        if nuclei is None:
            coarse_channels = {"dapi": coarse_dapi, "ncl": np.zeros_like(coarse_dapi)}
            coarse, _, info = detect(coarse_channels, recipe.model_copy(update={"id": "ncl-native-2d"}),
                                    output_dir / "coarse-nuclei", executable, scratch_root=scratch_root)
            nuclei = labels_to_original(coarse, channels["dapi"].shape)
        else:
            _, java, lock = runtime_info(executable)
            info = {"engine": "Fiji edited nuclear masks", "nuclei_reused": True,
                    "model_sha256": lock["model"]["sha256"], "java_executable_sha256": _sha(java)}
        nucleoli, statuses = detect_legacy_nucleoli(channels, nuclei, recipe)
        validate_labels(nuclei, nucleoli)
        info.update({"recipe": recipe.id, "coordinate_transform": transform,
                     "nucleolar_status": statuses, "nucleolar_algorithm": "legacy generalized Otsu compatibility pipeline"})
        info.pop("nucleolar_states", None)  # Discard coarse nuclear-pass outcomes.
        info["nucleolar_states"] = normalize_nucleolar_states(info)
        (output_dir / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        return nuclei, nucleoli, info
    shape = channels["dapi"].shape
    input_roles = ("dapi",) if recipe.id == "gfp-nuclear-2d" else ("dapi", "ncl")
    if len(shape) != 2 or any(channels[key].shape != shape for key in input_roles):
        raise ValueError("fiji_input_dimensions")
    if any(channels[key].dtype not in (np.uint8, np.uint16) for key in input_roles):
        raise ValueError("fiji_input_format")
    output = output_dir.resolve()
    if nuclei is None and not _fits_one_run(shape):
        # The nuclei first, in tiles at the resolution of the image; then what is inside them.
        nuclei, nuclear = detect_nuclei(channels["dapi"], NuclearDetectorSpec(
            probability=recipe.probability, nms=recipe.nms, percentile_low=recipe.percentile_low,
            percentile_high=recipe.percentile_high), output / "nuclei-first", executable, scratch_root, in_tiles=True)
        nuclei, nucleoli, info = detect(channels, recipe, output_dir, executable, nuclei=nuclei, scratch_root=scratch_root)
        info.update({"nuclei_reused": False, "nuclear_detection": nuclear})
        (output / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        return nuclei, nucleoli, info
    if nuclei is not None:
        try:
            validate_label_array(nuclei)
        except ValueError:
            raise ValueError("fiji_invalid_input_labels") from None
        if nuclei.shape != shape:
            raise ValueError("fiji_invalid_input_labels")
        if needs_parts(nuclei, max(label_areas(nuclei), default=0)):
            def inside(part: Part, folder: Path) -> tuple[np.ndarray, dict]:
                planes = {role: np.array(channels[role][part.window]) for role in input_roles}
                return _detect_once(planes, recipe, folder, executable, part.nuclei, scratch_root)[1:]

            output.mkdir(parents=True, exist_ok=True)
            with _running_engine(scratch_root if scratch_root is not None else output.parent):
                nucleoli, info = detect_by_parts(nuclei, inside, output)
            info["nuclei_reused"] = True
            (output / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
            return nuclei, nucleoli, info
    return _detect_once(channels, recipe, output_dir, executable, nuclei, scratch_root)


def _detect_once(channels: dict[str, np.ndarray], recipe: Recipe, output_dir: Path, executable: str,
                 nuclei: np.ndarray | None, scratch_root: Path | None) -> tuple[np.ndarray, np.ndarray, dict]:
    """One run of the detector for nuclei and nucleoli."""
    shape = channels["dapi"].shape
    input_roles = ("dapi",) if recipe.id == "gfp-nuclear-2d" else ("dapi", "ncl")
    runtime, java, lock = runtime_info(executable)
    output = output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    for name in input_roles:
        tifffile.imwrite(output / f"{name}.tif", channels[name], photometric="minisblack")
    if nuclei is not None:
        tifffile.imwrite(output / "nuclei-input.tif", nuclei.astype(np.float32), photometric="minisblack")
    request = {"directory": str(output), "recipe": recipe.model_dump(), "reuse_nuclei": nuclei is not None, "has_ncl": "ncl" in input_roles}
    (output / "request.json").write_text(json.dumps(request), encoding="utf-8")
    assets = _execute_bridge(output, runtime, java, scratch_root)
    labels = []
    for name in ("nuclei", "nucleoli"):
        array = tifffile.imread(output / f"{name}.tif")
        if array.shape != shape or not np.isfinite(array).all() or np.any(array < 0) or np.any(array != np.floor(array)):
            raise EngineUnavailable("fiji_invalid_output_labels")
        labels.append(array.astype(np.uint32))
    validate_labels(*labels)
    if nuclei is not None and not np.array_equal(labels[0], nuclei):
        raise EngineUnavailable("fiji_modified_preserved_nuclei")
    info = json.loads((output / "engine-result.json").read_text(encoding="utf-8"))
    info["nucleolar_states"] = normalize_nucleolar_states(info)
    info.update(_engine_identity(assets, java, lock, automatic=nuclei is None))
    # No local paths, image names, or submitted metadata in exported provenance.
    (output / "engine-result.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return labels[0], labels[1], info
