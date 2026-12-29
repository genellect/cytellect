"""The analysis containers of the Web service on Modal: each does the jobs that it gets a ticket for, and goes when there is none.

Placed by the deployment (docs/drafts/cloud-migration/units-operations.md, W20-2), with the digest of the image, what reads the
package, how many containers may run at once, and how they get their jobs (the last two as the API has them):

    CYTELLECT_WORKER_IMAGE=ghcr.io/…@sha256:… REGISTRY_USERNAME=… REGISTRY_PASSWORD=… CYTELLECT_CPU_CONTAINERS=9 \\
        CYTELLECT_DISPATCH_MODE=push modal deploy --env staging infra/modal_analysis.py

The image is the stage `cloud-worker` of infra/Dockerfile.python. What is given to a container is a ticket and the address of the
service (cytellect_api/cloud/tickets.py): Modal may keep the inputs of a call. The jobs are done by the unprivileged user of the image,
in a process that sees none of Modal's own variables (cytellect_worker/cloud/runner.py).
"""

import json
import os
import subprocess
import time

import modal

LOADED = time.monotonic()
NEEDED = ("CYTELLECT_WORKER_IMAGE", "REGISTRY_USERNAME", "REGISTRY_PASSWORD", "CYTELLECT_CPU_CONTAINERS", "CYTELLECT_DISPATCH_MODE")
HANDED_ON = (
    "PATH", "HOME", "TMPDIR", "MPLCONFIGDIR", "TF_NUM_INTRAOP_THREADS", "TF_NUM_INTEROP_THREADS", "CYTELLECT_DATA_DIR", "CYTELLECT_FIJI_EXECUTABLE",
    "CYTELLECT_ENGINE_ASSETS", "CYTELLECT_CELLPOSE_ASSETS", "CYTELLECT_FAST_PATHS", "CYTELLECT_CODE_REVISION", "CYTELLECT_WORKER_IMAGE")
EXIT_SECONDS = 28  # of the 30 that Modal gives a container to end: the job that runs is given back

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
app = modal.App("cytellect-analysis")


@app.cls(
    image=image,
    # As much as is asked for and no more: without the second number a container may use 16 cores more, and is billed for them.
    cpu=(1.0, 1.0),
    memory=(4096, 5120),  # 4,096 MB for what calculates (supervision.py), and the runner beside it
    max_containers=int(os.environ.get("CYTELLECT_CPU_CONTAINERS") or 1),
    min_containers=0,
    buffer_containers=0,
    retries=0,  # The database counts the tries.
    scaledown_window=10,
    # Longer than the longest job (job_queue.run_seconds); one that fetches its jobs may begin the last after 600 seconds.
    timeout=1200 if os.environ.get("CYTELLECT_DISPATCH_MODE") == "pull" else 600,
    startup_timeout=180,
    restrict_modal_access=True,
)
class Cpu:
    @modal.enter()
    def start(self):
        self.process = None
        self._begin()
        self.boot_seconds = time.monotonic() - LOADED

    def _begin(self):
        """An error here would let Modal start one container after another. The job that nobody begins goes back to the queue."""
        try:
            self.process = subprocess.Popen(
                ["/opt/venv/bin/python", "-m", "cytellect_worker.cloud.runner"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                env={name: os.environ[name] for name in HANDED_ON if name in os.environ}, user=10001, group=10001, extra_groups=[], cwd="/work")
        except OSError as error:
            print(json.dumps({"event": "runner_not_started", "error": type(error).__name__}), flush=True)

    def _ask(self, **asked):
        if self.process is None or self.process.poll() is not None:
            self._begin()
        boot_seconds, self.boot_seconds = self.boot_seconds, 0.0
        try:
            self.process.stdin.write(json.dumps({**asked, "boot_seconds": boot_seconds}) + "\n")
            self.process.stdin.flush()
            said = self.process.stdout.readline().strip()
        except (AttributeError, OSError):  # None was started, or it has ended.
            said = ""
        print(json.dumps({"event": "runner_answered", "answer": said if said in ("ok", "refused", "failed") else "none"}), flush=True)

    @modal.method()
    def run(self, ticket: str, base: str) -> None:
        """The job of this ticket."""
        self._ask(ticket=ticket, base=base)

    @modal.method()
    def pull(self, ticket: str, base: str) -> None:
        """One job after another, until there is none."""
        self._ask(ticket=ticket, base=base, pull=True)

    @modal.exit()
    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(EXIT_SECONDS)
            except subprocess.TimeoutExpired:
                self.process.kill()
