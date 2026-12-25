"""The containers of the first cloud measurement (docs/drafts/cloud-migration/units-analysis.md, M1-1).

scripts/cloud_measure.py runs this Modal app while one of its commands runs, and nothing deploys it. The provider
then stops the app when the command ends or its machine disappears, and gives up on a container that keeps crashing;
the container of a deployed app would be started again without end.

The image is built from the working folder, from the files Git tracks or would add: a private file that Git ignores
stays out. It holds Fiji, so it is not published. Containers receive registered public images only.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import re
import shutil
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
# K8-1 to K8-3 and K10 write "measurement,engine-start,corrections" here together with the preparation K10 adds to the
# image. The settings are decided from containers with all three only.
FAST_PATHS = ""

# What K12-3 hands to the analysis process, and nothing of the provider.
ANALYSIS = {
    "PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/home/app",
    "TMPDIR": f"{IN_IMAGE}/tmp", "MPLCONFIGDIR": f"{IN_IMAGE}/matplotlib",
    "TF_NUM_INTRAOP_THREADS": "2", "TF_NUM_INTEROP_THREADS": "2",
    "CYTELLECT_DATA_DIR": f"{IN_IMAGE}/data", "CYTELLECT_FIJI_EXECUTABLE": "/opt/fiji",
    "CYTELLECT_ENGINE_ASSETS": "/app/engines/fiji", "CYTELLECT_FAST_PATHS": FAST_PATHS,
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


if modal.is_local():
    import cloud_measure

    IMAGE = build(cloud_measure.commit() or "")
else:  # in the container, which already is the image
    IMAGE = None

app = modal.App("cytellect-measure")


@app.cls(image=IMAGE, **CPU)
class Cpu:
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
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.process: subprocess.Popen[str] | None = None
        try:
            self.process = subprocess.Popen(
                ["/opt/venv/bin/python", "/app/scripts/cloud_measure.py", "inside", repr(LOADED)],
                env={**ANALYSIS, "CYTELLECT_DATA_DIR": data,
                     "CYTELLECT_CODE_REVISION": os.environ.get("CYTELLECT_CODE_REVISION", "")},
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                bufsize=1, cwd=WORK, user=10001, group=10001)
            threading.Thread(target=self.read, args=(self.process, self.lines), daemon=True).start()
        except Exception:
            self.lines.put(None)

    def read(self, process: subprocess.Popen[str], lines: queue.Queue[str | None]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    def answer(self, until: float) -> dict:
        """The next line of the analysis process. One that is late is stopped, so that it uses no more time."""
        try:
            line = self.lines.get(timeout=max(0.0, until - time.monotonic()))
        except queue.Empty:
            self.end()
            return {"code": "time_limit"}
        if line is None:
            self.lines.put(None)
            self.end()
            return {"code": "analysis_process_ended"}
        return json.loads(line)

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

    def end(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()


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
