"""The containers of the first cloud measurement (docs/drafts/cloud-migration/units-analysis.md, M1-1 and M1-2).

scripts/cloud_measure.py runs one of these two Modal apps while one of its commands runs, and nothing deploys them. The
provider then stops the app when the command ends or its machine disappears, and gives up on a container that keeps
crashing; the container of a deployed app would be started again without end.

The image of the CPU containers is built from the working folder, from the files Git tracks or would add: a private file
that Git ignores stays out. It holds Fiji, so it is not published. The GPU containers run the published image of
infra/modal_cellpose.py. Containers receive registered public images only.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import modal

LOADED = time.time()  # the container has begun to run our code
CONTAINER = uuid.uuid4().hex  # tells the calls of one container from those of another; never recorded
ROOT = Path(__file__).resolve().parents[1]
WORK = Path("/work")
IN_IMAGE = WORK.as_posix()  # as text for the image and the environment, also when the command runs on Windows

# The container of K12-3 (docs/drafts/cloud-migration/units-worker.md, the table of its settings). It is written here
# only: scripts/cloud_measure.py reads the limits from this file to count the seconds a command can use.
CPU = {
    "cpu": (1.0, 1.0),
    "memory": (4096, 5120),
    "max_containers": 9,
    "min_containers": 0,
    "buffer_containers": 0,
    "retries": 0,
    "scaledown_window": 10,
    "timeout": 600,
    "startup_timeout": 180,
    "restrict_modal_access": True,
}
PAUSE_TIMEOUT = 30  # the same container for an empty job, which has no reason to run longer
# What the container of K12-4 (`Gpu` there) has instead. The type of its GPU comes with the command. One at a time: how many
# the product gets is what the measurement decides.
GPU = {"cpu": (2.0, 2.0), "memory": (8192, 10240), "max_containers": 1}
# The earlier ways: this image has no prepared engine yet. "measurement,engine-start,corrections" comes here together with the
# preparation of K10. Empty would mean all three, too. The settings are decided from containers with all three only.
FAST_PATHS = ","

# What K12-3 hands to the analysis process, and nothing of the provider.
ANALYSIS = {
    "PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/home/app",
    "TMPDIR": f"{IN_IMAGE}/tmp", "MPLCONFIGDIR": f"{IN_IMAGE}/matplotlib",
    "TF_NUM_INTRAOP_THREADS": "2", "TF_NUM_INTEROP_THREADS": "2",
    "CYTELLECT_DATA_DIR": f"{IN_IMAGE}/data", "CYTELLECT_FIJI_EXECUTABLE": "/opt/fiji",
    "CYTELLECT_ENGINE_ASSETS": "/app/engines/fiji", "CYTELLECT_FAST_PATHS": FAST_PATHS,
}
# What infra/modal_cellpose.py hands to the same server. Only this container reaches it here.
SERVER = {
    "PYTHONDONTWRITEBYTECODE": "1", "CYTELLECT_CELLPOSE_RUNTIME_LOCK": "gpu.lock.json",
    "CYTELLECT_CELLPOSE_MODEL": "/opt/cellpose-models/cpsam_v2", "CYTELLECT_CELLPOSE_HOST": "127.0.0.1",
    "CYTELLECT_CELLPOSE_PORT": "8080", "CYTELLECT_REQUIRE_GPU": "1",
}


def stage(name: str) -> list[str]:
    """The base image and the instructions of one stage of infra/Dockerfile.python, so that both images take one path."""
    text = (ROOT / "infra/Dockerfile.python").read_text(encoding="utf-8").replace("\\\n", " ")
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
    first = next(index for index, line in enumerate(lines) if re.fullmatch(rf"FROM \S+ AS {name}", line))
    rest = lines[first + 1:]
    last = next((index for index, line in enumerate(rest) if line.startswith("FROM ")), len(rest))
    return [lines[first].split()[1], *rest[:last]]


def files_of(steps: list[list[str]]) -> Path:
    """A folder with the files these steps copy, as far as Git tracks them or would add them. The provider's client reads
    this folder only, so nothing else of the checkout can get into the image."""
    sources = sorted({source for lines in steps for line in lines if line.startswith("COPY ") for source in line.split()[1:-1]})
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *sources], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8", check=True).stdout
    folder = Path(tempfile.mkdtemp(prefix="cytellect-image-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    for name in listed.split("\0"):
        if name and (ROOT / name).is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, folder / name)
            # The analysis is not root there, and a checkout made under `umask 077` (runbooks.md §0) is its owner's alone.
            (folder / name).chmod(stat.S_IMODE((ROOT / name).stat().st_mode) | 0o444)
    return folder


def build(revision: str) -> modal.Image:
    """The image of K12-3 as far as it exists: the shared base and Fiji, with the measuring scripts."""
    name, *base = stage("base")
    steps = [[
        # Fiji first: it rarely changes, and the provider keeps each of these three until a file of it does.
        "RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*",
        "COPY engines/fiji/runtime.lock.json /app/engines/fiji/runtime.lock.json",
        "COPY scripts/fiji_setup.py /app/scripts/fiji_setup.py",
        "RUN python /app/scripts/fiji_setup.py /opt/fiji --platform linux-x64",
    ], base, [
        "USER root",
        # scripts/baseline.py talks to the API through FastAPI's test client, which needs httpx: the locked one.
        "RUN cd /app && uv export --frozen --only-group dev --no-hashes -o /tmp/dev.txt > /dev/null"
        " && uv pip install --python /opt/venv/bin/python --constraint /tmp/dev.txt httpx && rm /tmp/dev.txt",
        "COPY engines/fiji /app/engines/fiji",
        "COPY scripts/baseline.py scripts/cloud_measure.py /app/scripts/",
        f"RUN mkdir {IN_IMAGE} && chown 10001 {IN_IMAGE}",
        # The provider looks for its python and pip in PATH, and /opt/venv has no pip.
        "ENV PATH=/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin TMPDIR=/tmp",
        "ENTRYPOINT []",
    ]]
    image, folder = modal.Image.from_registry(name), files_of(steps)
    for lines in steps:
        image = image.dockerfile_commands(lines, context_dir=folder, ignore=[])
    return image.env({"CYTELLECT_CODE_REVISION": revision})


def published() -> modal.Image:
    """The image of the deployed GPU server, by its digest, with the measuring script next to it. It adds no weights."""
    name, script = cloud_measure.written(ROOT / "infra/modal_cellpose.py", "IMAGE"), "scripts/cloud_measure.py"
    folder = files_of([[f"COPY {script} /app/scripts/"]])
    return modal.Image.from_registry(name, setup_dockerfile_commands=["USER root"]).add_local_file(
        folder / script, f"/app/{script}")


if modal.is_local():
    import cloud_measure

    IMAGE, GPU_IMAGE = build(cloud_measure.commit() or ""), published()
else:  # in the container, which already is the image
    IMAGE = GPU_IMAGE = None

# An app builds the image of everything in it, and no command needs both.
app, gpu_app = modal.App("cytellect-measure"), modal.App("cytellect-measure")


class Supervised:
    """A process of this container that answers line by line."""

    ENDED = "analysis_process_ended"

    def begin(self, command: list[str], environment: dict[str, str], folder: Path) -> None:
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.process: subprocess.Popen[str] | None = None
        try:
            self.process = subprocess.Popen(
                command, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", bufsize=1, cwd=folder, user=10001, group=10001)
            threading.Thread(target=self.read, args=(self.process, self.lines), daemon=True).start()
        except Exception:
            self.lines.put(None)

    def read(self, process: subprocess.Popen[str], lines: queue.Queue[str | None]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    def answer(self, until: float) -> dict:
        """The next line of the process. One that is late is stopped, so that it uses no more time."""
        try:
            line = self.lines.get(timeout=max(0.0, until - time.monotonic()))
        except queue.Empty:
            self.end()
            return {"code": "time_limit"}
        if line is None:
            self.lines.put(None)
            self.end()
            return {"code": self.ENDED}
        return json.loads(line)

    def end(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()


@app.cls(image=IMAGE, **CPU)
class Cpu(Supervised):
    """One container as K12-3 runs it: the analysis in a process of its own, started before the first call arrives.

    Nothing here raises. After an exception, or while a start fails, the provider would start container after container.
    """

    @modal.enter()
    def start(self) -> None:
        self.calls = 0
        self.launch(ANALYSIS["CYTELLECT_DATA_DIR"])

    def launch(self, data: str) -> None:
        """Starts the analysis process, with a folder of its own: a process that ended can have left jobs in the last."""
        self.boot: dict | None = None
        self.begin(["/opt/venv/bin/python", "/app/scripts/cloud_measure.py", "inside", repr(LOADED)],
                   {**ANALYSIS, "CYTELLECT_DATA_DIR": data,
                    "CYTELLECT_CODE_REVISION": os.environ.get("CYTELLECT_CODE_REVISION", "")}, WORK)

    @modal.method()
    def run(self, expires: float, request: dict | None = None) -> dict:
        """The start-up of this container and, with a request, one set of public images analysed."""
        until = time.monotonic() + CPU["timeout"] - 30
        self.calls += 1
        if time.time() > expires:
            # The provider can deliver a call again after its container ended. Nobody waits for this one any more.
            return {"code": "call_expired"}
        try:
            if self.calls > 1 and (self.process is None or self.process.poll() is not None):
                # It ended with the call before. This container is the idle one, so it gets the next calls, too.
                self.launch(f"{ANALYSIS['CYTELLECT_DATA_DIR']}-{self.calls}")
            self.boot = self.boot or self.answer(until)
            if request is None or self.boot.get("code"):
                return {**self.boot, "loaded": LOADED, "calls": self.calls}
            folder = WORK / f"images-{self.calls}"
            folder.mkdir()
            fields = []
            for number, field in enumerate(request["fields"]):
                names = {}
                for stain, data in field["files"].items():
                    names[stain] = str(folder / f"{number}-{stain}.tif")
                    Path(names[stain]).write_bytes(data)
                fields.append({**field, "files": names})
            assert self.process is not None and self.process.stdin is not None
            self.process.stdin.write(json.dumps({**request, "fields": fields}) + "\n")
            answer = self.answer(until)
            result = answer.pop("result", None)
            if result:
                answer["files"] = {path.name: path.read_bytes() for path in Path(result).iterdir()}
            return {**answer, "fast_paths": self.boot["fast_paths"], "cpu": self.boot["cpu"]}
        except Exception:
            self.end()
            return {"code": "container_failed"}

    @modal.exit()
    def stop(self) -> None:
        self.end()


@gpu_app.cls(image=GPU_IMAGE, **{**CPU, **GPU})
class Gpu(Supervised):
    """One container as K12-4 runs it: the published server in a process of its own, started before the first call arrives
    and asked from here. Nothing here raises, for the same reason as above."""

    ENDED = "server_ended"

    @modal.enter()
    def start(self) -> None:
        self.calls = 0
        self.ready: float | None = None
        self.started = time.monotonic()
        environment = {name: value for name, value in os.environ.items() if not name.startswith("MODAL")}
        self.begin(["/opt/cellpose-runtime/bin/python", "-I", "/app/scripts/cloud_measure.py", "serve",
                    "/app/engines/cellpose/server.py"], {**environment, **SERVER}, Path("/app"))
        threading.Thread(target=self.wait, daemon=True).start()

    def wait(self) -> None:
        """Notes when the server first answers, whatever the calls do meanwhile."""
        while self.process is not None and self.process.poll() is None:
            if tool().healthy():
                self.ready = time.monotonic()
                return
            time.sleep(0.05)

    @modal.method()
    def run(self, expires: float, images: list[tuple[str, bytes]], count: int) -> dict:
        """Every image through the server, so many times in a row. After a failure the row is over: what is left failed,
        too."""
        until = time.monotonic() + {**CPU, **GPU}["timeout"] - 30
        self.calls += 1
        if time.time() > expires:
            return {"code": "call_expired"}
        try:
            while self.ready is None:
                if self.process is None or self.process.poll() is not None or time.monotonic() > until:
                    self.end()
                    return {"code": "server_not_started"}
                time.sleep(0.05)
            runs: list[dict] = []
            for _ in range(count):
                over = bool(runs) and "code" in runs[-1]
                runs.append(runs[-1] if over else tool().detections(images, self.answer, until))
            if "code" in runs[-1]:  # the server can be still at work, for nobody
                self.end()
            return {"runs": runs, "calls": self.calls, "server": self.ready - self.started,
                    "since_ready": time.monotonic() - self.ready, "cpu": tool().processor()}
        except Exception:
            self.end()
            return {"code": "container_failed"}

    @modal.exit()
    def stop(self) -> None:
        self.end()


def gpu(kind: str):
    """`Gpu` with one GPU of this type. Its size is given again: a GPU alone would go out as a container of no cores and no
    memory, and what the provider makes of that is not documented."""
    return Gpu.with_options(gpu=kind, **GPU)()


@app.function(image=IMAGE, **{**CPU, "timeout": PAUSE_TIMEOUT})
def pause(expires: float) -> dict:
    """An empty job of half a second, with the container that did it and when, on that container's own clock."""
    began = time.monotonic()
    if time.time() > expires:
        return {"code": "call_expired"}
    cpu = tool().processor()  # part of the job: after its end it would count as the wait for the next one
    time.sleep(0.5)
    return {"container": CONTAINER, "began": began, "cpu": cpu, "ended": time.monotonic()}


@app.function(image=IMAGE, **CPU)
def trips(expires: float, kind: str, request: dict) -> dict:
    """The loops of scripts/cloud_measure.py that need a network only, run in this container."""
    if time.time() > expires:
        return {"code": "call_expired"}
    try:
        until = time.monotonic() + CPU["timeout"] - 30
        return {"trips": list(tool().TRIPS[kind](request, until)), "cpu": tool().processor()}
    except Exception:
        return {"code": "container_failed"}


def tool():
    """scripts/cloud_measure.py in the container: the standard library is all it needs here."""
    if "/app/scripts" not in sys.path:
        sys.path.insert(0, "/app/scripts")
    import cloud_measure

    return cloud_measure
