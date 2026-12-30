"""The analysis containers of the Web service on Modal: each does the jobs that it gets a ticket for, and goes when there is none.

Placed by the deployment (docs/drafts/cloud-migration/units-operations.md, W20-2), with the digest of the image, what reads the
package, how many containers may run at once, and how they get their jobs (the last two as the API has them):

    CYTELLECT_WORKER_IMAGE=ghcr.io/…@sha256:… REGISTRY_USERNAME=… REGISTRY_PASSWORD=… CYTELLECT_CODE_REVISION=… \\
        CYTELLECT_CPU_CONTAINERS=9 CYTELLECT_GPU_CONTAINERS=4 CYTELLECT_DISPATCH_MODE=push \\
        modal deploy --env staging infra/modal_analysis.py

The image of `Cpu` is the stage `cloud-worker` of infra/Dockerfile.python. `Gpu` only detects with Cellpose: its image is that of the GPU
server of the PC version (infra/modal_cellpose.py), to which Modal adds our packages when the app is placed. An image with the weights
gets to no other place. The server runs beside the job, and is asked by it alone. What is given to a container is a ticket and the address of the
service (cytellect_api/cloud/tickets.py): Modal may keep the inputs of a call. The jobs are done by the unprivileged user of the image,
in a process that sees none of Modal's own variables (cytellect_worker/cloud/runner.py).
"""

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import modal

LOADED = time.monotonic()
ROOT = Path(__file__).resolve().parents[1]
NEEDED = ("CYTELLECT_WORKER_IMAGE", "REGISTRY_USERNAME", "REGISTRY_PASSWORD", "CYTELLECT_CODE_REVISION", "CYTELLECT_CPU_CONTAINERS",
          "CYTELLECT_GPU_CONTAINERS", "CYTELLECT_DISPATCH_MODE")
HANDED_ON = (
    "PATH", "HOME", "TMPDIR", "MPLCONFIGDIR", "TF_NUM_INTRAOP_THREADS", "TF_NUM_INTEROP_THREADS", "CYTELLECT_DATA_DIR", "CYTELLECT_FIJI_EXECUTABLE",
    "CYTELLECT_ENGINE_ASSETS", "CYTELLECT_CELLPOSE_ASSETS", "CYTELLECT_FAST_PATHS", "CYTELLECT_CODE_REVISION", "CYTELLECT_WORKER_IMAGE")
EXIT_SECONDS = 28  # of the 30 that Modal gives a container to end: the job that runs is given back
# That of infra/modal_cellpose.py: the same runner, models and packages as for the PC version.
GPU_IMAGE = "ghcr.io/genellect/cytellect-cellpose-gpu@sha256:beaf5218535e20e18fda78cad406bf2c0fc6273bf5afaf6ae401f006ced306c5"
GPU_SERVER = "http://127.0.0.1:8080"
SERVER_SECONDS = 150  # of the 180 that a container may take to start

# A container reads this file as well, and has none of them.
if modal.is_local() and (missing := [name for name in NEEDED if not os.environ.get(name)]):
    raise SystemExit(f"modal_analysis_settings_missing: {', '.join(missing)}")
IMAGE = os.environ.get("CYTELLECT_WORKER_IMAGE", "")
if modal.is_local() and "@sha256:" not in IMAGE:
    raise SystemExit("modal_analysis_image_needs_a_digest")
if modal.is_local() and os.environ["CYTELLECT_DISPATCH_MODE"] not in ("push", "pull", "off"):  # as the API has it (cytellect_api/config.py)
    raise SystemExit("modal_analysis_dispatch_mode_unknown")

image = modal.Image.from_registry(
    IMAGE, setup_dockerfile_commands=["USER root"], secret=modal.Secret.from_dict(
        {name: os.environ.get(name, "") for name in ("REGISTRY_USERNAME", "REGISTRY_PASSWORD")})).env({"CYTELLECT_WORKER_IMAGE": IMAGE})
# The packages as in the stage `cloud-packages` of infra/Dockerfile.python, beside the server's own files in /app.
gpu_image = modal.Image.from_registry(GPU_IMAGE, setup_dockerfile_commands=["USER root"]).dockerfile_commands([
    "ENV UV_LINK_MODE=copy UV_NO_CACHE=1 UV_NO_INSTALLER_METADATA=1 UV_PROJECT_ENVIRONMENT=/opt/venv",
    "RUN pip install --no-cache-dir uv==0.12.2",
    "WORKDIR /opt/cytellect",
    "COPY pyproject.toml uv.lock README.md LICENSE ./",
    "COPY packages/analysis packages/analysis",
    "COPY services services",
    "RUN uv sync --frozen --no-dev --no-editable --extra cloud && rm /opt/venv/.lock "
    "&& python -m compileall -q --invalidation-mode unchecked-hash -x '/tests?/' /opt/venv/lib",
    "COPY engines/cellpose engines/cellpose",
    "RUN install -d -o 10001 -g 10001 /work /work/tmp /work/matplotlib",
], context_dir=ROOT).env({
    "CYTELLECT_WORKER_IMAGE": GPU_IMAGE, "CYTELLECT_CODE_REVISION": os.environ.get("CYTELLECT_CODE_REVISION", ""),
    "CYTELLECT_CELLPOSE_ASSETS": "/opt/cytellect/engines/cellpose", "CYTELLECT_DATA_DIR": "/work/job", "TMPDIR": "/work/tmp",
    "MPLCONFIGDIR": "/work/matplotlib", "HOME": "/home/app", "CYTELLECT_FAST_PATHS": "measurement,corrections"})
app = modal.App("cytellect-analysis")

# Longer than the longest job of each (job_queue.run_seconds, LONGEST_IMPORT); a container that fetches its jobs may begin the last one
# after 600 seconds. A job that hangs is ended long before, at its own limit, by the runner (runner.py, OVER_SECONDS).
PULLED = 600 if os.environ.get("CYTELLECT_DISPATCH_MODE") == "pull" else 0
BOTH = {
    "min_containers": 0,
    "buffer_containers": 0,
    "retries": 0,  # The database counts the tries.
    "scaledown_window": 10,
    "startup_timeout": 180,
    "restrict_modal_access": True,
}


def event(name, **more):
    print(json.dumps({"event": name, **more}), flush=True)


class Container:
    """The process that does the jobs, and the lines between it and Modal's calls."""

    process = None
    boot_seconds = 0.0

    def begin(self):
        """An error here would let Modal start one container after another. The job that nobody begins goes back to the queue."""
        try:
            self.process = subprocess.Popen(
                ["/opt/venv/bin/python", "-m", "cytellect_worker.cloud.runner"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                env={name: os.environ[name] for name in HANDED_ON if name in os.environ}, user=10001, group=10001, extra_groups=[], cwd="/work")
        except OSError as error:
            event("runner_not_started", error=type(error).__name__)

    def ask(self, **asked):
        if self.process is None or self.process.poll() is not None:
            self.begin()
        boot_seconds, self.boot_seconds = self.boot_seconds, 0.0
        try:
            self.process.stdin.write(json.dumps({**asked, "boot_seconds": boot_seconds}) + "\n")
            self.process.stdin.flush()
            said = self.process.stdout.readline().strip()
        except (AttributeError, OSError):  # None was started, or it has ended.
            said = ""
        answer = said if said in ("ok", "refused", "failed") else "none"
        event("runner_answered", answer=answer)
        return answer

    def end(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(EXIT_SECONDS)
            except subprocess.TimeoutExpired:
                self.process.kill()


class GpuContainer(Container):
    """The same with the server that has the model."""

    server = None
    stale = False  # whether the server may still calculate for a job that is over, or does not run

    def begin_server(self):
        """Whether it answers in time. If not, the job says that it was interrupted, and has another container."""
        if self.server is not None:
            self.server.kill()
            self.server.wait()
        try:
            self.server = subprocess.Popen(
                ["/opt/cellpose-runtime/bin/python", "-I", "/app/engines/cellpose/server.py"], user=10001, group=10001, extra_groups=[], cwd="/app", env={
                    **{name: value for name, value in os.environ.items() if not name.startswith("MODAL_")},
                    "PYTHONDONTWRITEBYTECODE": "1", "CYTELLECT_CELLPOSE_RUNTIME_LOCK": "gpu.lock.json",
                    "CYTELLECT_CELLPOSE_MODEL": "/opt/cellpose-models/cpsam_v2", "CYTELLECT_CELLPOSE_HOST": "127.0.0.1",
                    "CYTELLECT_CELLPOSE_PORT": GPU_SERVER.rpartition(":")[2], "CYTELLECT_REQUIRE_GPU": "1"})
        except OSError as error:
            event("server_not_started", error=type(error).__name__)
            return False
        end = time.monotonic() + SERVER_SECONDS
        while time.monotonic() < end and self.server.poll() is None:
            try:
                with urllib.request.urlopen(f"{GPU_SERVER}/health", timeout=5) as answer:
                    if answer.status == 200:
                        return True
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.5)
        event("server_not_started", error="no_answer")
        return False

    def ask(self, **asked):
        if self.stale:  # Only now: a container that gets no other job is not paid for another start.
            begun = time.monotonic()
            self.stale = not self.begin_server()
            self.boot_seconds += time.monotonic() - begun
        answer = super().ask(**asked)
        # After a ticket that was refused, or where there was no job, nothing was calculated: a server that did not start is still missing.
        self.stale = self.stale or answer not in ("ok", "refused")
        return answer

    def end(self):
        super().end()
        if self.server is not None:
            self.server.kill()


@app.cls(
    image=image,
    # As much as is asked for and no more: without the second number a container may use 16 cores more, and is billed for them.
    cpu=(1.0, 1.0),
    memory=(4096, 5120),  # 4,096 MB for what calculates (supervision.py), and the runner beside it
    max_containers=int(os.environ.get("CYTELLECT_CPU_CONTAINERS") or 1),
    timeout=4 * 3600 + 600 + PULLED,  # imports
    **BOTH,
)
class Cpu(Container):
    @modal.enter()
    def start(self):
        self.begin()
        self.boot_seconds = time.monotonic() - LOADED

    @modal.method()
    def run(self, ticket: str, base: str) -> None:
        """The job of this ticket."""
        self.ask(ticket=ticket, base=base)

    @modal.method()
    def pull(self, ticket: str, base: str) -> None:
        """One job after another, until there is none."""
        self.ask(ticket=ticket, base=base, pull=True)

    @modal.exit()
    def stop(self):
        self.end()


@app.cls(
    image=gpu_image,
    gpu="L40S",  # its price is in cytellect_api/cloud/ledger.py
    cpu=(2.0, 2.0),
    memory=(8192, 10240),
    # Where the environment has none, nothing asks for one (CYTELLECT_GPU_CONTAINERS=0).
    max_containers=max(1, int(os.environ.get("CYTELLECT_GPU_CONTAINERS") or 1)),
    timeout=600 + PULLED,
    **BOTH,
)
class Gpu(GpuContainer):
    @modal.enter()
    def start(self):
        self.stale = not self.begin_server()
        self.begin()
        self.boot_seconds = time.monotonic() - LOADED

    @modal.method()
    def run(self, ticket: str, base: str) -> None:
        """The detections of the job of this ticket."""
        self.ask(ticket=ticket, base=base)

    @modal.method()
    def pull(self, ticket: str, base: str) -> None:
        """One job after another, until there is none."""
        self.ask(ticket=ticket, base=base, pull=True)

    @modal.exit()
    def stop(self):
        self.end()
