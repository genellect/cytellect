"""Measure the cloud on registered public images, and decide its settings by rules fixed before the measurement.

    python3 scripts/cloud_measure.py plan [--once]     # calls, containers and the most container seconds; no connection
    M="uv run --with-requirements infra/modal-requirements.txt python scripts/cloud_measure.py"
    $M start    --limit-container-seconds N --output DIR [--once]               # 40 cold containers, one after another
    $M cpu      --limit-container-seconds N --output DIR --cache DIR [--once]   # public images on 3 containers
    $M dispatch --limit-container-seconds N --output DIR                        # 54 empty jobs on up to 9 containers
    $M gpu      --limit-container-seconds N --output DIR --cache DIR --gpu L4|A10|L40S [--once]
    $M network  --limit-container-seconds N --output DIR --from container|cloud-run
    $M storage  --limit-container-seconds N --output DIR --from container|cloud-run|pc --provider r2|tigris
    uv run python scripts/cloud_measure.py decide DIR [--price L4=… …]          # the settings, from complete records only

Every command but plan and decide uses paid containers. Run it after the owner allowed the seconds `plan` prints: the
order, the settings and how to undo it are in docs/drafts/cloud-migration/runbooks.md §18, the rules in units-analysis.md
(M1-1 and M1-2). Nothing starts without that number or when more could be used, and a command ends when it uses more than
it counted. `--once` is the first try: one container instead of all. Neither a record nor the terminal shows an account,
an address, an environment or the number of a call; text of the provider's errors is replaced by a code.
"""
from __future__ import annotations

import _thread
import argparse
import ast
import contextlib
import http.client
import io
import json
import logging
import math
import os
import pickle
import platform
import queue
import random
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
import traceback
import uuid
import warnings
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "infra/modal_measure.py"
SCHEMA = "cytellect-measurement/1"
ENVIRONMENT = "staging"  # the only one this app runs in (contracts.md §11)
FAST_PATHS = "corrections,engine-start,measurement"  # contracts.md §1; only containers with all three decide settings
RUN_SECONDS, WORKER_MEMORY_MB = 180, 4096  # one image's job: contracts.md §6.1, units-worker.md K12-3

# What the count of container seconds adds to the container's own limits.
STOP_SECONDS = 40  # the provider ends a call some seconds after its time limit and gives a container 30 s to end
BUILD_SECONDS = 1800  # building the image, which any command can have to do; a build that takes longer is ended
CLOUD_RUN_SECONDS = 600  # the time limit of the Cloud Run job (runbooks.md §18)
CLOCK_SECONDS = 30  # how far two machines' clocks may differ
RETRY_SECONDS = 2  # between two tries to delete an object that was written
SAME_OBJECT_SECONDS = 1.1  # R2 takes one write a second for one object and answers 429 to more
SLOWEST_UPLOAD = 250_000  # bytes a second: how long the input of a call may be on its way (2 Mbps)
SENT_AT_ONCE = 1_000_000  # bytes of a body: the time limit of a connection counts for each part

GPUS = ("L4", "A10", "L40S")  # what the other types detect is compared with the first
GPU_SERVER = "http://127.0.0.1:8080"  # inside its container: infra/modal_measure.py starts it there

PROVIDERS, PLACES = ("r2", "tigris"), ("pc", "cloud-run", "container")
FEATURES = ("no-overwrite", "signed-condition", "kept-14-days", "cors")
TRANSFERS = {"put-25mb": 50, "put-25mb-18-at-once": 5, "get-5mb": 50, "get-0.1mb": 50}
AT_ONCE, PUT_BYTES, READ_BYTES = 18, 25_000_000, {"get-5mb": 5_000_000, "get-0.1mb": 100_000}


def numbered(series: str, count: int) -> list[str]:
    return [f"{series}/{number}" for number in range(1, count + 1)]


# Every run a decision needs. A record names its run: the series and a number.
RUNS: dict[str, list[str]] = {
    "start": numbered("cold", 40),
    "cpu": [*numbered("actd", 3), *numbered("large", 3)],
    "dispatch": numbered("job", 54),
    "gpu": [run for gpu in GPUS for series in ("cold", "awake") for run in numbered(f"{gpu}/{series}", 3)],
    "network": [*numbered("api", 200), *numbered("database", 200)],
    "storage": [run for provider in PROVIDERS for run in (
        *(f"{provider}/features/{feature}" for feature in FEATURES),
        *(run for place in PLACES for name, count in TRANSFERS.items()
          for run in numbered(f"{provider}/{place}/{name}", count)))],
}


class Stopped(Exception):
    """A command ends early. The text is for the terminal: it holds nothing the provider said."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def processor() -> str:
    """The model of the processor, as the system names it."""
    info = Path("/proc/cpuinfo")
    found = re.search(r"^model name\s*:\s*(.*)$", info.read_text(encoding="utf-8"), re.M) if info.is_file() else None
    return found.group(1) if found else platform.processor()


def known_processor(name: str) -> str:
    return name if re.fullmatch(r"(Intel|AMD|Arm|ARM|Apple|Ampere)[\w ()@.,-]{0,80}", name) else "other"


def git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def written(path: Path, name: str) -> Any:
    """A value of another file, read without running it: that would need the provider's client."""
    return next(ast.literal_eval(node.value) for node in ast.parse(path.read_text(encoding="utf-8")).body
                if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name)


def outside(folder: Path, option: str) -> Path:
    found = folder.expanduser().resolve()
    if found.is_relative_to(ROOT):
        raise SystemExit(f"{option} must be outside the checkout: neither images nor results are kept in the repository")
    return found


def commit() -> str | None:
    """The commit a measurement is named by. None when a file that is measured or measures was changed since."""
    if not (ROOT / ".git").exists():  # an image: the commit it was built from (contracts.md §2.1)
        built = os.environ.get("CYTELLECT_CODE_REVISION", "")
        return built if re.fullmatch("[0-9a-f]{40}", built) else None
    changed = git("status", "--porcelain", "--", "pyproject.toml", "uv.lock", "packages", "services", "engines", "infra",
                  "scripts")
    head = git("rev-parse", "HEAD")
    return head if re.fullmatch("[0-9a-f]{40}", head) and not changed else None


# --- how much a command can use --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Work:
    """What one command hands over: the function of infra/modal_measure.py, a type of GPU for its class `Gpu`, or the place
    the command itself runs in."""
    function: str
    calls: int
    at_once: int


class Limits:
    """The containers' limits, read from infra/modal_measure.py without running it: `plan` needs nothing installed. A
    command inside Cloud Run, whose image does not hold that file, needs none of them."""

    @cached_property
    def container(self) -> dict[str, Any]:
        return written(APP, "CPU")

    @cached_property
    def gpu(self) -> dict[str, Any]:
        return {**self.container, **written(APP, "GPU")}

    @cached_property
    def pause(self) -> int:
        return written(APP, "PAUSE_TIMEOUT")

    def of(self, function: str) -> dict[str, Any]:
        return self.gpu if function in GPUS else self.container

    def one_call(self, function: str) -> int:
        """The most container seconds of one call: a cold start, work that hangs until its time limit, the wait for the
        next call and the end, for each time the provider may deliver it."""
        if function in PLACES:
            return CLOUD_RUN_SECONDS if function == "cloud-run" else 0
        size = self.of(function)
        run = self.pause if function == "pause" else size["timeout"]
        return (1 + size["retries"]) * (size["startup_timeout"] + run + size["scaledown_window"] + STOP_SECONDS)

    def estimate(self, work: Work) -> int:
        return (0 if work.function in PLACES else BUILD_SECONDS) + work.calls * self.one_call(work.function)

    def work(self, kind: str, place: str = "container", once: bool = False) -> Work:
        if place in GPUS:
            return Work(place, 1 if once else 3, 1)  # one for each cold container
        if place != "container":
            return Work(place, 1, 1)
        return {"start": Work("Cpu", 1 if once else len(RUNS["start"]), 1),
                "cpu": Work("Cpu", 2 if once else len(RUNS["cpu"]), 1 if once else 3),
                "dispatch": Work("pause", len(RUNS["dispatch"]), self.container["max_containers"]),
                "network": Work("trips", 1, 1), "storage": Work("trips", 1, 1)}[kind]


def plan_command(args) -> int:
    """What the owner is asked to allow. Reads one file and connects to nothing."""
    limits = Limits()
    works = [(f"`{kind}{' --once' if args.once else ''}`", limits.work(kind, once=args.once))
             for kind in (("start", "cpu") if args.once else ("start", "cpu", "dispatch"))]
    if args.once:
        works += [(f"`gpu --gpu {GPUS[0]} --once`", limits.work("gpu", GPUS[0], once=True))]
    else:
        works += [*((f"`gpu --gpu {gpu}`", limits.work("gpu", gpu)) for gpu in GPUS),
                  ("`network --from container`", limits.work("network")),
                  ("`network --from cloud-run`", limits.work("network", "cloud-run")),
                  *((f"`storage --provider {provider} --from {place}`", limits.work("storage", place))
                    for provider in PROVIDERS for place in PLACES)]
    print("| 命令 | 呼び出し | 同時の台 | 台を使う秒数の上限 |\n|---|---|---|---|")
    for name, work in works:
        print(f"| {name} | {work.calls} | {0 if work.function == 'pc' else work.at_once} | {limits.estimate(work):,} |")
    print(f"| 合計 | | | {sum(limits.estimate(work) for _, work in works):,} |\n")
    size, large = limits.container, limits.gpu
    print(f"- 台は {size['cpu'][1]:g} コア、{size['memory'][0]:,} から {size['memory'][1]:,} MiB。"
          f"Cloud Run のジョブは、手順書 §18 の大きさ。")
    print(f"- `gpu` の台は、GPU 1 つ、{large['cpu'][1]:g} コア、{large['memory'][0]:,} から {large['memory'][1]:,} MiB。"
          "1 秒の料金が種類ごとに違うので、許可も種類ごと。")
    print(f"- 1 回の呼び出しの上限は、起動 {size['startup_timeout']} + 実行 {size['timeout']}（`dispatch` は {limits.pause}）"
          f" + 次を待つ {size['scaledown_window']} + 止まるまで {STOP_SECONDS} 秒。自動のやり直しは {size['retries']} 回。")
    print(f"- Modal で動かす命令には、イメージの組み立てを {BUILD_SECONDS:,} 秒まで数えた。同じファイルのままなら、2 回目からは組み立てない。"
          "組み立てに GPU は使わない。")
    if not args.once:
        sent = (TRANSFERS["put-25mb"] + AT_ONCE * TRANSFERS["put-25mb-18-at-once"]) * PUT_BYTES / 1e9
        print(f"- `storage` は、1 行につき {sent:g} GB を保管先へ送り、終わりに消す。外へ送る量に料金がかかる場所がある。")
    print("- 秒数は、起こりうるいちばん多い場合。金額は、測る日の公式の価格表で計算する。")
    return 0


class Meter:
    """The container seconds of one command. The most a call can use is set aside before it is made, and replaced by
    what it can have used once its end was seen. A call that could pass the estimate is not made."""

    def __init__(self, allowed: float) -> None:
        self.allowed, self.used, self.held = allowed, 0.0, 0.0
        self.lock = threading.Lock()

    def hold(self, most: float) -> None:
        with self.lock:
            if self.used + self.held + most > self.allowed + 1e-6:
                raise Stopped("the next call could use more container seconds than were counted: nothing more is started")
            self.held += most

    def settle(self, most: float, used: float) -> None:
        with self.lock:
            self.held -= most
            self.used += used


# --- records ---------------------------------------------------------------------------------------------------------

def known_gpu(name: str) -> str | None:
    return name if re.fullmatch(r"(NVIDIA|Tesla) [\w -]{1,40}", name) else None


def known_code(code: str) -> str:
    """A code is one word of ours or of the analysis. Anything else could be text of the provider."""
    return code if re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)+", code) and len(code) <= 64 else "failed"


class Log:
    """The records of one command: one JSON line for each run, in the folder's file of that kind and on the terminal."""

    def __init__(self, kind: str, folder: Path, runs: Sequence[str], version: str) -> None:
        self.kind, self.version, self.path = kind, version, folder / f"{kind}.jsonl"
        self.lock, self.failed, self.count, self.closed = threading.Lock(), 0, 0, False
        self.expected = len(runs)
        lines = self.path.read_text(encoding="utf-8").splitlines() if self.path.is_file() else []
        self.before: list[dict] = []  # what other commands have recorded there
        try:
            self.before = [json.loads(line) for line in lines]
            again = {line["run"] for line in self.before} & set(runs)
        except (ValueError, KeyError, TypeError):
            again = {"a line of something else"}
        if again:
            raise SystemExit(f"{self.path.name} in the output folder already has these runs: give another folder")
        folder.mkdir(parents=True, exist_ok=True)

    def add(self, run: str, parts: dict[str, float], code: str | None = None, cpu: str = "", at: str | None = None,
            gpu: str = "", **more) -> None:
        """Only names of this file, numbers and a code are written. A time between two machines can come out below 0 by
        what their clocks differ."""
        line = json.dumps({
            "schema": SCHEMA, "kind": self.kind, "at": at or now(), "run": run,
            "parts": {name: round(max(0.0, seconds), 6) for name, seconds in parts.items()},
            "ok": code is None, "code": None if code is None else known_code(code),
            "machine": {"cpu": known_processor(cpu), "gpu": known_gpu(gpu)}, "version": self.version, **more},
            ensure_ascii=False)
        with self.lock:
            if self.closed:  # a slot that was still at work when its command ended
                return
            self.count, self.failed = self.count + 1, self.failed + (code is not None)
            with self.path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(line + "\n")
            print(line, flush=True)

    def close(self) -> int:
        """The command's exit code: 0 only when every run was recorded and none failed, so that `start --once && start …`
        does not go on after a try that failed."""
        with self.lock:
            self.closed = True
        return int(self.failed > 0 or self.count < self.expected)

    def __str__(self) -> str:
        return f"Recorded {self.count} of {self.expected} runs, {self.failed} failed"


# --- the provider, and the calls of one command ----------------------------------------------------------------------

def interrupt() -> None:
    """Ctrl+C for this program, heard also while its main thread waits inside the provider's client."""
    if hasattr(signal, "pthread_kill"):
        signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
    else:
        _thread.interrupt_main()


class Provider:
    """One app of infra/modal_measure.py at the provider, for as long as one command runs. The tests put another in its
    place: nothing else in this file knows Modal."""

    def __init__(self, app: str = "app") -> None:
        try:
            import modal  # noqa: F401
        except ImportError:
            raise SystemExit("the provider's client is missing: start this command with `uv run --with-requirements "
                             "infra/modal-requirements.txt python scripts/cloud_measure.py …`") from None
        # What the client says by itself, also about an error in one of its own threads, can name the account.
        warnings.simplefilter("ignore")
        logging.disable(logging.CRITICAL)
        threading.excepthook = sys.unraisablehook = lambda problem: None
        sys.path[:0] = [str(APP.parent), str(ROOT / "scripts")]
        import modal_measure

        self.module, self.app = modal_measure, getattr(modal_measure, app)
        self.functions: dict[str, Any] = {}

    @contextlib.contextmanager
    def running(self) -> Iterator[None]:
        ended: BaseException | None = None
        with self.app.run(environment_name=ENVIRONMENT):
            # Its own way out would swallow Ctrl+C and go on as if nothing had happened.
            try:
                yield
            except BaseException as error:
                ended = error
        if ended is not None:
            raise ended

    def function(self, name: str):
        if name not in self.functions:
            self.functions[name] = (self.module.Cpu().run if name == "Cpu" else self.module.gpu(name).run if name in GPUS
                                    else getattr(self.module, name))
        return self.functions[name]

    def spawn(self, name: str, *arguments):
        return self.function(name).spawn(*arguments)

    def containers(self, name: str) -> int:
        stats = self.function(name).get_current_stats()
        return stats.num_total_runners + stats.backlog

    def stop_command(self) -> str | None:
        """The app's number stops it whatever else is set on this machine; its name finds deployed apps only."""
        number = self.app.app_id
        return number and f"uv run --with-requirements infra/modal-requirements.txt modal app stop {number} --yes"


@dataclass
class Made:
    """One call: its answer or why there is none, and when it was handed over, in this machine's time."""
    at: str
    answer: dict
    code: str | None = None
    handover: float = 0.0
    returned: float = 0.0  # when the hand-over had returned, seconds since 1970
    total: float = 0.0


class Calls:
    """The calls of one command. Each is counted before it is made, given up when its time is over, and cancelled with
    its container when the command ends early. A failed call is a result: it is never made again."""

    def __init__(self, provider, meter: Meter, limits: Limits, work: Work) -> None:
        self.provider, self.meter, self.limits, self.work = provider, meter, limits, work
        self.size = limits.of(work.function)
        self.live: dict[int, object] = {}
        self.lock, self.over, self.in_a_row = threading.Lock(), threading.Event(), 0

    def make(self, *arguments) -> Made:
        most = self.limits.one_call(self.work.function)
        self.meter.hold(most)
        used: float = 0
        call, made, begun = None, Made(now(), {}), time.monotonic()
        try:
            if self.over.is_set():
                raise Stopped("the command has ended")
            # A call the provider delivers again after this moment does nothing (infra/modal_measure.py).
            # The hand-over returns only when the input is sent, with that of the other slots on the same line.
            sending = len(pickle.dumps(arguments)) * self.work.at_once // SLOWEST_UPLOAD
            expires = time.time() + sending + self.size["startup_timeout"] + CLOCK_SECONDS
            used = most  # from here on it can run, and as long as its end was not seen it does
            call = self.provider.spawn(self.work.function, expires, *arguments)
            with self.lock:
                self.live[id(call)] = call
            if self.over.is_set():
                raise Stopped("the command has ended")
            made.handover, made.returned = time.monotonic() - begun, time.time()
            made.answer = call.get(timeout=most - STOP_SECONDS)
            made.total = time.monotonic() - begun
            made.code = made.answer.get("code")
            used = made.total + self.size["scaledown_window"] + STOP_SECONDS
            with self.lock:
                self.live.pop(id(call), None)
        except BaseException as error:
            if call is not None and self.cancel(call):
                used = time.monotonic() - begun + STOP_SECONDS
            if isinstance(error, (KeyboardInterrupt, SystemExit, Stopped)) or self.over.is_set():
                raise
            made.code = "hand_over_failed" if call is None else {
                "TimeoutError": "no_answer", "FunctionTimeoutError": "time_limit"}.get(type(error).__name__, "call_failed")
        finally:
            self.meter.settle(most, used)
        return made

    def note(self, code: str | None) -> None:
        """Three failures in a row are no accident. More calls would cost their full time limit and show nothing new."""
        with self.lock:
            self.in_a_row = self.in_a_row + 1 if code else 0
            if code and self.in_a_row >= 3:
                raise Stopped(f"three calls in a row failed, the last with {known_code(code)}: nothing more is started")

    def none_left(self) -> None:
        """Waits until the container of the last call is gone. What it runs longer than was counted for it is added."""
        counted, begun = self.size["scaledown_window"] + STOP_SECONDS, time.monotonic()
        time.sleep(self.size["scaledown_window"])  # it stays that long, whatever the statistics say
        while self.running():
            if time.monotonic() - begun > 300:
                raise Stopped("a container still runs five minutes after its last call: the command ends it")
            time.sleep(2)
        self.meter.settle(0, max(0.0, time.monotonic() - begun - counted))

    def running(self) -> bool:
        """Whether a container is there. While the provider does not answer that, there may be one."""
        try:
            return bool(self.provider.containers(self.work.function))
        except Exception:
            return True

    def cancel(self, call) -> bool:
        """A call that could not be cancelled stays among the live ones: the end of the command tries again, and the end
        of the app stops its container."""
        try:
            call.cancel(terminate_containers=True)
        except Exception:
            return False
        with self.lock:
            self.live.pop(id(call), None)
        return True

    def end(self) -> None:
        self.over.set()
        with self.lock:
            live = list(self.live.values())
        for call in live:
            self.cancel(call)


def begin(args, kind: str, runs: Sequence[str] = (), place: str = "container") -> tuple[Limits, Work, Log]:
    """The checks that come before anything else: the seconds, the folder and the commit. Without ``runs`` the command
    makes all of its kind that belong to this place."""
    once = getattr(args, "once", False)
    limits = Limits()
    work = limits.work(kind, place, once)
    if (estimate := limits.estimate(work)) > args.limit_container_seconds:
        raise SystemExit(f"{kind} can use up to {estimate:,} container seconds, more than the "
                         f"{args.limit_container_seconds:,} that were allowed: nothing was started")
    folder = outside(args.output, "--output")
    version = commit()
    if version is None and not once:
        raise SystemExit("the code was changed since its last commit, and a measurement is named by its commit: commit "
                         "first, or try the tool with --once")
    return limits, work, Log(kind, folder, runs or RUNS[kind], version or "changed")


def one_commit(log: Log, beside: str | None = None) -> None:
    """For the kinds whose commands are compared with each other: `decide` refuses two commits, after both were paid for.
    ``beside`` is the commit of the runs in a folder that this place cannot read."""
    if beside not in (None, "none", log.version):
        raise SystemExit(f"this is commit {log.version[:8]}, and the runs beside it are of {beside[:8]}. Nothing was started")
    if any(line.get("version") != log.version for line in log.before):
        raise SystemExit(f"{log.path.name} in the output folder has runs of another commit: give another folder")


@contextlib.contextmanager
def one_way_out() -> Iterator[None]:
    """A program that ends this one and a terminal that closes take the same way out as Ctrl+C. So does Ctrl+C itself where
    a shell started this in the background, which ignores it: the time limit of the build uses it, too. What `nohup` had
    this program ignore stays ignored."""
    before = {}
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)  # Windows has no SIGHUP
        if number is not None and not (name == "SIGHUP" and signal.getsignal(number) == signal.SIG_IGN):
            before[number] = signal.signal(number, signal.default_int_handler)
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


@contextlib.contextmanager
def calling(provider, limits: Limits, work: Work, log: Log) -> Iterator[Calls]:
    """The app and its calls. On every way out, Ctrl+C included, the calls that still run are cancelled with their
    containers, the app ends, and the terminal shows how to stop it by hand."""
    meter = Meter(limits.estimate(work))
    calls = Calls(provider, meter, limits, work)
    late, built = threading.Event(), False

    def show_how_to_stop() -> None:
        command = provider.stop_command()  # told to end, or missing this command, the provider ends the app by itself
        print(f"The app ends with this command. To stop it by hand: {command}" if command else "No app was started",
              file=sys.stderr, flush=True)

    def too_long() -> None:
        late.set()
        interrupt()

    building = threading.Timer(BUILD_SECONDS, too_long)
    building.daemon = True
    print("Building the image if it changed (some minutes), then starting", file=sys.stderr, flush=True)
    begun = time.monotonic()
    building.start()
    try:
        with provider.running():
            building.cancel()
            built = True
            meter.settle(0, time.monotonic() - begun)
            show_how_to_stop()
            try:
                yield calls
            finally:
                calls.end()
    except KeyboardInterrupt:
        if late.is_set():
            raise Stopped(f"building the image took more than {BUILD_SECONDS:,} seconds") from None
        raise
    finally:
        building.cancel()
        if not built:
            meter.settle(0, time.monotonic() - begun)
        log.close()
        print(f"{log}, at most {math.ceil(meter.used + meter.held):,} container seconds used", file=sys.stderr)
        show_how_to_stop()


def side_by_side(work: Callable, items: Sequence, slots: int) -> list:
    """``work(item)`` for every item, ``slots`` at a time, the next as soon as one ends; the first error ends it. The
    threads never keep the program from ending."""
    waiting, done, results = queue.Queue(), queue.Queue(), {}
    for number, item in enumerate(items):
        waiting.put((number, item))

    def slot() -> None:
        while True:
            try:
                number, item = waiting.get_nowait()
            except queue.Empty:
                return
            try:
                done.put((number, work(item), None))
            except BaseException as error:
                done.put((number, None, error))
                return

    for _ in range(slots):
        threading.Thread(target=slot, daemon=True).start()
    while len(results) < len(items):
        try:
            number, result, error = done.get(timeout=0.5)  # never one long wait: Windows would not hear Ctrl+C
        except queue.Empty:
            continue
        if error is not None:
            raise error
        results[number] = result
    return [results[number] for number in range(len(items))]


# --- start, cpu and dispatch -----------------------------------------------------------------------------------------

def start_command(args) -> int:
    """PF-07: from the hand-over to the first answer of the engine, 40 times, each time with no container left."""
    runs = RUNS["start"][:1 if args.once else None]
    limits, work, log = begin(args, "start", runs)
    with calling(Provider(), limits, work, log) as calls:
        for number, run in enumerate(runs):
            if number:
                calls.none_left()
            made = calls.make()
            boot = made.answer
            code = made.code or (None if boot["calls"] == 1 else "container_was_warm")
            # `total` is this machine's time alone, and the only part a rule reads. `container` spans two clocks.
            log.add(run, {} if code else {
                "handover": made.handover, "container": boot["loaded"] - made.returned, "python": boot["python"],
                "fiji": boot["fiji"], "answer": boot["answer"], "total": made.total},
                code, boot.get("cpu", ""), made.at, fast_paths=boot.get("fast_paths", ""))
            calls.note(code)
    return log.close()


def public_images(name: str, cache: Path) -> dict:
    """What the containers analyse: the registered set `actd`, or the first field of `large` (scripts/baseline.py)."""
    import baseline

    dataset, prepared = baseline.images(name, cache)
    return {"set": name, "dataset": dataset, "fields": [
        {"id": item["id"], "metadata": item["metadata"], "files": {
            stain: path.read_bytes() for stain, path in item["files"].items()}}
        for item in (prepared[:1] if name == "large" else prepared)]}


def cpu_command(args) -> int:
    """How long an awake container takes and how much memory it needs, and what it measures (E1-1)."""
    runs = [run for run in RUNS["cpu"] if not args.once or run.endswith("/1")]
    limits, work, log = begin(args, "cpu", runs)
    cache = outside(args.cache, "--cache")
    provider = Provider()  # before the images: without its client nothing has to be downloaded
    images = {name: public_images(name, cache) for name in dict.fromkeys(run.split("/")[0] for run in runs)}
    folders: list[str] = []
    with calling(provider, limits, work, log) as calls:
        def one(run: str) -> None:
            made = calls.make(images[run.split("/")[0]])
            answer = made.answer
            if not made.code:
                folder = log.path.parent / run.replace("/", "-")
                folder.mkdir(exist_ok=True)
                for name, data in answer["files"].items():
                    (folder / Path(name).name).write_bytes(data)
                folders.append(folder.name)
            log.add(run, answer.get("parts", {}), made.code, answer.get("cpu", ""), made.at,
                    fast_paths=answer.get("fast_paths", ""), peak_rss_mb=answer.get("peak_rss_mb"))
            calls.note(made.code)

        side_by_side(one, runs, work.at_once)
    print("Compare each result with the baseline (EQ-02, EQ-03; docs/validation.md):", file=sys.stderr)
    for name in sorted(folders):
        print(f"  uv run python scripts/baseline.py compare fixtures/public/baseline {args.output / name} --outlines cpu"
              + (" --partial" if name.startswith("large") else ""), file=sys.stderr)
    return log.close()


def gaps(answers: Sequence[dict]) -> list[float | None]:
    """For each empty job, the seconds since the job before it on the same container ended; None for its first."""
    last: dict[str, float] = {}
    found: list[float | None] = [None] * len(answers)
    for index in sorted((i for i, answer in enumerate(answers) if "began" in answer), key=lambda i: answers[i]["began"]):
        before = last.get(answers[index]["container"])
        found[index] = None if before is None else answers[index]["began"] - before
        last[answers[index]["container"]] = answers[index]["ended"]
    return found


def dispatch_command(args) -> int:
    """Hand-over as `push` does it: the next of 54 empty jobs is handed over as soon as one ends."""
    limits, work, log = begin(args, "dispatch")
    made: dict[str, Made] = {}

    def one(run: str) -> None:
        made[run] = calls.make()
        calls.note(made[run].code)

    with calling(Provider(), limits, work, log) as calls:
        try:
            side_by_side(one, RUNS["dispatch"], work.at_once)
        finally:  # of a command that ends early, too: what failed is a result
            done = {run: made[run] for run in RUNS["dispatch"] if run in made}
            for run, gap in zip(done, gaps([item.answer for item in done.values()])):
                log.add(run, {} if gap is None else {"gap": gap}, done[run].code, done[run].answer.get("cpu", ""), done[run].at)
    return log.close()


# --- gpu -------------------------------------------------------------------------------------------------------------

def through_the_client(field: dict, answer: bytes | None = None) -> Any:
    """The product's own client of the GPU server (cytellect_analysis.cellpose_engine), with this function in the place of
    its connection. Without an answer: the bytes it sends for this field, so that a container is asked as the product asks.
    With a container's answer: the raw labels and the record of the run, after the client's checks of who made them."""
    from unittest import mock

    from cytellect_analysis import cellpose_engine as client

    sent: list[bytes] = []

    class Noted(Exception):
        pass

    class Connection:
        @staticmethod
        def open(request, timeout):
            if answer is None:
                sent.append(request.data)
                raise Noted
            return io.BytesIO(answer)

    with mock.patch.object(client, "_OPENER", Connection), mock.patch.dict(
            os.environ, CYTELLECT_CELLPOSE_REMOTE_URL=GPU_SERVER):
        try:
            return client._remote_inference(field["image"], field["nuclei"], field["detector"])
        except Noted:
            return sent[0]


def gpu_command(args) -> int:
    """What one type of GPU detects on six public images, and how long it takes (EQ-04): on three cold containers, one after
    another, and three times more in a row on the last of them, in the same call."""
    runs = [run for run in RUNS["gpu"] if run.startswith(f"{args.gpu}/")]
    rows = [runs[:1]] if args.once else [runs[:1], runs[1:2], runs[2:]]
    limits, work, log = begin(args, "gpu", [run for row in rows for run in row], args.gpu)
    one_commit(log)
    cache = outside(args.cache, "--cache")
    import baseline
    import numpy as np

    provider = Provider("gpu_app")  # before the images: without its client nothing has to be downloaded
    fields = baseline.gpu_fields(cache)
    # The server loads its model for the first request. One pixel without signal lets it do that and nothing else.
    empty = {"image": np.zeros((1, 1), np.uint8), "nuclei": None, "detector": fields[0]["detector"]}
    images = [("model", through_the_client(empty)), *((field["id"], through_the_client(field)) for field in fields)]
    nuclei = baseline.nuclei_given(fields)
    if any((line.get("outlines") or {}).get(name, value) != value for line in log.before for name, value in nuclei.items()):
        # What was detected in other nuclei cannot be compared, and `decide` would say so after all was paid for.
        raise SystemExit("the runs in the output folder looked for nucleoli in other nuclei: run every type of GPU from one "
                         "machine with one Fiji, or all of them again in another folder. Nothing was started")

    def detected(found: dict) -> tuple[Any, str, str | None]:
        """What one run detected, on which GPU, and why it does not count: a code of ours or of the product's client."""
        if "code" in found:
            return None, "", found["code"]
        if found["network"].pop("model")["calls"] or not all(seen["calls"] for seen in found["network"].values()):
            return None, "", "network_not_seen"
        try:
            read = [through_the_client(field, found["answers"][field["id"]]) for field in fields]
        except ValueError as error:
            return None, "", str(error)
        device = read[0][1].get("gpu", "")
        return baseline.gpu_record(fields, read), device, None if re.search(rf"\b{args.gpu}G?\b", device) else "another_gpu"

    with calling(provider, limits, work, log) as calls:
        for row in rows:
            if row != rows[0]:
                calls.none_left()
            made = calls.make(images, len(row))
            answer, code = made.answer, made.code
            if not code and answer["calls"] != 1:
                code = "container_was_warm"
            for run, found in zip(row, [{"code": code}] * len(row) if code else answer["runs"]):
                record, device, code = detected(found)
                parts, outlines = {}, {}
                if not code:
                    # `health` is what this machine's clock alone can tell: without the images on their way, and without
                    # what the container did after its server had answered.
                    start = {"health": made.total - made.handover - answer["since_ready"], "server": answer["server"]}
                    parts, outlines = {**(start if "/cold/" in run else {}), **found["parts"]}, record.masks()
                    baseline.write(record, log.path.parent / run.replace("/", "-"), {
                        "release": {"tag": None, "commit": log.version}, "software": {
                            "edition": "container", "image": written(ROOT / "infra/modal_cellpose.py", "IMAGE")},
                        "engine": record.origin["engine"], "machine": {"gpu": device}, "recorded": made.at})
                log.add(run, parts, code, answer.get("cpu", ""), made.at, device,
                        network={} if code else found["network"], outlines=outlines)
            calls.note(code)
    return log.close()


# --- network and storage: loops that need only a network, run here or in a container -----------------------------------

class Wire:
    """One connection, kept for the next request, as the analysis container keeps its own."""

    def __init__(self, address: str, timeout: float = 30) -> None:
        parts = urlsplit(address)
        make = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        self.connection = make(parts.hostname or "", parts.port, timeout=timeout)

    def ask(self, method: str, address: str, body: bytes | None = None, headers: dict | None = None) -> dict:
        """The status, headers and body of the answer, and the seconds to its first byte and to its end."""
        parts = urlsplit(address)
        length = {} if body is None else {"Content-Length": str(len(body))}
        # In parts: sent as one, 25 MB would have to be gone within the time limit of the connection.
        pieces = None if body is None else (body[at:at + SENT_AT_ONCE] for at in range(0, len(body), SENT_AT_ONCE))
        begun = time.perf_counter()
        try:
            # The entrance's network refuses requests of a program that does not say what it is.
            self.connection.request(method, parts.path + (f"?{parts.query}" if parts.query else ""), pieces,
                                    {"User-Agent": "Cytellect-measure/1", **length, **(headers or {})})
            answer = self.connection.getresponse()
            first = time.perf_counter() - begun
            content = answer.read()
        except (OSError, http.client.HTTPException) as error:
            self.connection.close()  # the next request opens a new one
            return {"status": 0, "headers": {}, "body": b"", "bytes": 0, "first_byte": 0.0, "all": 0.0,
                    "waited": isinstance(error, TimeoutError)}
        return {"status": answer.status, "headers": {key.lower(): value for key, value in answer.getheaders()},
                "body": content, "bytes": len(content), "first_byte": first, "all": time.perf_counter() - begun}


def repeated(runs: Sequence[str], trip: Callable[[int], tuple[dict, str | None]], until: float) -> Iterator[dict]:
    """``trip(number)`` for every run. It ends at the time limit, or after three failures in a row; the runs that are
    then missing keep `decide` from deciding."""
    in_a_row = 0
    for number, run in enumerate(runs):
        if time.monotonic() > until or in_a_row >= 3:
            return
        parts, code = trip(number)
        in_a_row = in_a_row + 1 if code else 0
        yield {"run": run, "parts": {} if code else parts, "code": code}


def api_trips(request: dict, until: float) -> Iterator[dict]:
    """Through the entrance to the API and back.

    The entrance answers GET /v1/ready from its memory for ten seconds (contracts.md §8.2), so that route would time the
    entrance alone. The route a container uses is passed on every time. This ticket is none: the API refuses it before it
    does anything. An answer counts when it carries the version the API puts on its own (contracts.md §10).
    """
    wire = Wire(request["origin"])
    headers = {"Authorization": "Bearer v1.measure.measure", "Content-Type": "application/json"}

    def trip(_: int) -> tuple[dict, str | None]:
        got = wire.ask("POST", request["origin"] + "/v1/internal/worker/start", b'{"worker": {}}', headers)
        answered = 0 < got["status"] < 500 and "x-cytellect-version" in got["headers"]
        return {"api": got["all"]}, None if answered else "api_did_not_answer"

    yield from repeated(numbered("api", 200), trip, until)


def database_trips(url: str, until: float) -> Iterator[dict]:
    """`SELECT 1` on one connection, opened as contracts.md §3.1 says."""
    from sqlalchemy import create_engine, text

    options = {"prepare_threshold": None, "connect_timeout": 10} if url.startswith("postgresql") else {}
    engine = create_engine(url, connect_args=options, isolation_level="AUTOCOMMIT")
    kept: list = []

    def trip(_: int) -> tuple[dict, str | None]:
        try:
            if not kept:
                kept.append(engine.connect())
            begun = time.perf_counter()
            kept[0].execute(text("SELECT 1")).scalar_one()
            return {"database": time.perf_counter() - begun}, None
        except Exception:  # its text holds the address
            kept.clear()
            return {}, "database_did_not_answer"

    try:
        yield from repeated(numbered("database", 200), trip, until)
    finally:
        engine.dispose()


def transfers(place: str, objects: dict, address: Callable[[str, str], str], until: float) -> Iterator[dict]:
    """Files as an analysis moves them: 25 MB written, one after another and 18 at once, then the first 5 MB and 0.1 MB
    read, each from another object as far as they were written. The bytes are random numbers, not an image."""
    data = random.Random(0).randbytes(PUT_BYTES)
    wire: Wire
    written: dict[str, list[str]] = {"alone": [], "together": []}  # a failed PUT is one failure, not that of a GET, too

    def put(line: Wire, key: str) -> dict:
        return line.ask("PUT", address("PUT", key), data, {"If-None-Match": "*"})

    def alone(number: int) -> tuple[dict, str | None]:
        got = put(wire, objects["alone"][number])
        written["alone"] += [objects["alone"][number]] if got["status"] == 200 else []
        return {"first_byte": got["first_byte"], "all": got["all"]}, None if got["status"] == 200 else "put_failed"

    def together(number: int) -> tuple[dict, str | None]:
        keys = objects["together"][number * AT_ONCE:(number + 1) * AT_ONCE]
        begun = time.perf_counter()
        got = side_by_side(lambda key: put(Wire(address("PUT", key)), key), keys, AT_ONCE)
        written["together"] += [key for key, item in zip(keys, got) if item["status"] == 200]
        return ({"first_byte": max(item["first_byte"] for item in got), "all": time.perf_counter() - begun},
                None if all(item["status"] == 200 for item in got) else "put_failed")

    def read(name: str, keys: Sequence[str]) -> Callable[[int], tuple[dict, str | None]]:
        size = READ_BYTES[name]

        def trip(number: int) -> tuple[dict, str | None]:
            got = wire.ask("GET", address("GET", keys[number % len(keys)]), headers={"Range": f"bytes=0-{size - 1}"})
            return ({"first_byte": got["first_byte"], "all": got["all"]},
                    None if got["status"] == 206 and got["bytes"] == size else "get_failed")
        return trip

    trips = {"put-25mb": alone, "put-25mb-18-at-once": together, "get-5mb": read("get-5mb", written["alone"]),
             "get-0.1mb": read("get-0.1mb", written["together"])}
    reads = {"get-5mb": written["alone"], "get-0.1mb": written["together"]}
    for name, count in TRANSFERS.items():
        if name in reads and not reads[name]:
            continue  # nothing to read: the missing runs keep `decide` from deciding
        # Not the one of the kind before: the storage may have closed it while 18 others were at work.
        wire = Wire(address("PUT", objects["alone"][0]))
        yield from repeated(numbered(f"{objects['provider']}/{place}/{name}", count), trips[name], until)


# What a container runs for `network` and `storage` (infra/modal_measure.py, `trips`).
TRIPS: dict[str, Callable[[dict, float], Iterator[dict]]] = {
    "network": api_trips,
    "storage": lambda request, until: transfers("container", request["objects"], lambda method, key: request["addresses"][
        f"{method} {key}"], until),
}


def given(name: str) -> str:
    """One setting of contracts.md §2.1. Cloud Run receives them together, as the JSON text in CYTELLECT_SECRETS."""
    value = os.environ.get(name)
    if value is None:
        with contextlib.suppress(ValueError, AttributeError):
            value = json.loads(os.environ.get("CYTELLECT_SECRETS", "")).get(name)
    return str(value or "").strip()


def setting(name: str, start: str, made_by: str) -> str:
    """A setting the command cannot do without. Its value is an address or a key: it is never shown."""
    value = given(name)
    if not value.startswith(start) or not value:
        raise SystemExit(f"set {name}{f' (it starts with {start})' if start else ''}: {made_by}. Nothing was started")
    return value


def in_cloud_run() -> bool:
    return bool(os.environ.get("CLOUD_RUN_JOB") or os.environ.get("K_SERVICE"))


def there(provider, limits: Limits, work: Work, log: Log, request: Callable[[], dict]) -> None:
    """One call that runs a whole loop in a container. The request is made when the image is ready: the addresses in it
    are valid for 15 minutes."""
    with calling(provider, limits, work, log) as calls:
        made = calls.make(log.kind, request())
        for item in made.answer.get("trips", []):
            log.add(item["run"], item["parts"], item["code"], made.answer["cpu"], made.at)
        if made.code:
            raise Stopped(f"the call failed with {known_code(made.code)}: nothing was measured")


def network_command(args) -> int:
    if args.place == "container":
        origin = setting("CYTELLECT_APP_ORIGIN", "https://", "the address of the test environment's screen, which W20-1 makes")
        limits, work, log = begin(args, "network", numbered("api", 200))
        there(Provider(), limits, work, log, lambda: {"origin": origin.rstrip("/")})
        return log.close()
    if not in_cloud_run():
        raise SystemExit("--from cloud-run is run by the Cloud Run job itself (runbooks.md §18). Nothing was started")
    url = setting("CYTELLECT_DATABASE_URL", "", "the address of the test environment's database, which W20-1 needs too")
    _, _, log = begin(args, "network", numbered("database", 200), "cloud-run")
    for item in database_trips(url, time.monotonic() + CLOUD_RUN_SECONDS - 60):
        log.add(item["run"], item["parts"], item["code"], processor())
    print(log, file=sys.stderr)
    return log.close()


def signer() -> Callable[..., str]:
    """Addresses for one object, or one version of it, and 15 minutes, as contracts.md §5.3 makes them. A PUT is signed with
    If-None-Match."""
    made_by = "the bucket of the test environment and its key, which runbooks.md §1 makes"
    values = {name: setting(f"CYTELLECT_OBJECT_{name}", "https://" if name == "ENDPOINT" else "", made_by)
              for name in ("ENDPOINT", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY")}
    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        raise SystemExit("storage needs boto3: add `--with boto3` to `uv run`. Nothing was started") from None
    client = boto3.client(
        "s3", endpoint_url=values["ENDPOINT"], region_name=given("CYTELLECT_OBJECT_REGION") or "auto",
        aws_access_key_id=values["ACCESS_KEY_ID"], aws_secret_access_key=values["SECRET_ACCESS_KEY"],
        # The bucket in the host's name: Tigris takes no other form for a new bucket, and R2 takes it, too.
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"},
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"))

    def address(method: str, key: str, version: str = "") -> str:
        condition = {"IfNoneMatch": "*"} if method == "PUT" else {"VersionId": version} if version else {}
        return client.generate_presigned_url(f"{method.lower()}_object", ExpiresIn=900,
                                             Params={"Bucket": values["BUCKET"], "Key": key, **condition})
    return address


def features(provider: str, address: Callable[..., str], origin: str) -> Iterator[dict]:
    """What the product needs from the storage. A storage that does not answer, or does not take a first object, shows
    nothing about them. The 14 days leave one object of 0.1 MB behind for that long."""
    data, wire = random.Random(1).randbytes(100_000), Wire(address("PUT", "x"))
    lab = str(uuid.uuid4())
    written, kept = f"incoming/{lab}/{uuid.uuid4()}/0.tif", f"labs/{lab}/{uuid.uuid4()}/runs/{uuid.uuid4()}/0.cyz"
    bare = written.replace("/0.tif", "/1.tif")

    def ask(method: str, key: str, headers: dict | None = None, wanted: int = 0, version: tuple[str, ...] = ()) -> dict:
        got = wire.ask(method, address("PUT" if method == "OPTIONS" else method, key, *version), data if method == "PUT" else None, headers)
        # No answer, "too many requests" and an error of its own say nothing about what a storage can do.
        if got["status"] in (0, 429) or got["status"] >= 500 or (wanted and got["status"] != wanted):
            raise Stopped(f"the storage answered a plain {method} with {got['status'] or 'nothing'}: nothing was checked. See "
                          "that its settings are right and that this machine reaches it")
        return got

    def allowed(from_origin: str) -> str | None:
        return ask("OPTIONS", written, {
            "Origin": from_origin, "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type,if-none-match"})["headers"].get("access-control-allow-origin")

    def still_there(version: str) -> bool:
        """After a DELETE: R2 refuses it. The lock of Tigris keeps versions: the DELETE hides the object, and the one that
        names the version is refused."""
        if ask("GET", kept)["status"] == 200:
            return True
        if not version:
            return False
        ask("DELETE", kept, version=(version,))
        return ask("GET", kept, version=(version,))["status"] == 200

    only_once = {"If-None-Match": "*"}
    try:
        ask("PUT", written, only_once, wanted=200)
        version = ask("PUT", kept, only_once, wanted=200)["headers"].get("x-amz-version-id", "")
        time.sleep(SAME_OBJECT_SECONDS)  # both objects are written to again
        ask("DELETE", kept)
        found = {
            "no-overwrite": ask("PUT", written, only_once)["status"] == 412,
            # An address that was signed with the condition is refused without it.
            "signed-condition": ask("PUT", bare)["status"] in (400, 403),
            "kept-14-days": still_there(version),
            "cors": allowed(origin) == origin and allowed("https://example.com") is None,
        }
    finally:
        clean_up([written, bare], address)
    for name in FEATURES:
        yield {"run": f"{provider}/features/{name}", "parts": {}, "code": None if found[name] else "not_supported"}


def clean_up(keys: Sequence[str], address: Callable[[str, str], str]) -> int:
    """Deletes what was written, trying each object up to three times. Shows and returns how many are left."""
    left = list(keys)
    for attempt in range(3):
        time.sleep(RETRY_SECONDS * attempt)
        wire, still = Wire(address("DELETE", keys[0])), []
        for number, key in enumerate(left):
            status = wire.ask("DELETE", address("DELETE", key))["status"]
            if status not in (200, 204, 404):
                still.append(key)
            if not status:  # no connection: the others would each wait for it as long
                still += left[number + 1:]
                break
        left = still
        if not left:
            break
    if left:
        print(f"{len(left)} objects are left under incoming/: delete them on the storage's page", file=sys.stderr)
    return len(left)


def storage_command(args) -> int:
    if (args.place == "cloud-run") != in_cloud_run():
        raise SystemExit("--from has to name the place this command runs in; only `container` is started from elsewhere. "
                         "Nothing was started")
    if args.place == "cloud-run" and args.beside is None:
        raise SystemExit("Cloud Run cannot read the records of the other places: name their commit with --beside, or `none`. "
                         "Nothing was started")
    origin = setting("CYTELLECT_APP_ORIGIN", "https://", "the address of the test environment's screen, which W20-1 makes").rstrip("/")
    address = signer()
    speeds = [run for run in RUNS["storage"] if run.startswith(f"{args.provider}/{args.place}/")]
    checks = [f"{args.provider}/features/{name}" for name in FEATURES] if args.place == "pc" else []
    limits, work, log = begin(args, "storage", [*checks, *speeds], args.place)
    one_commit(log, args.beside)
    provider = Provider() if args.place == "container" else None
    if checks:
        lacking = []
        for item in features(args.provider, address, origin):
            log.add(item["run"], item["parts"], item["code"], processor())
            lacking += [item["run"].rsplit("/", 1)[1]] if item["code"] else []
        if lacking:
            print(f"{args.provider} lacks {', '.join(lacking)}: its speed is not measured", file=sys.stderr)
            return log.close()
    batch = f"incoming/{uuid.uuid4()}/{uuid.uuid4()}"
    objects = {"provider": args.provider, "alone": [f"{batch}/{number}.tif" for number in range(50)],
               "together": [f"{batch}/{number}.tif" for number in range(50, 50 + 5 * AT_ONCE)]}
    keys = [*objects["alone"], *objects["together"]]
    try:
        if args.place == "container":
            there(provider, limits, work, log, lambda: {"objects": objects, "addresses": {
                f"{method} {key}": address(method, key) for method in ("PUT", "GET") for key in keys}})
        else:
            until = time.monotonic() + (CLOUD_RUN_SECONDS - 60 if args.place == "cloud-run" else 3600)
            for item in transfers(args.place, objects, address, until):
                log.add(item["run"], item["parts"], item["code"], processor())
            print(log, file=sys.stderr)
    finally:
        clean_up(keys, address)
    return log.close()


# --- inside a container ----------------------------------------------------------------------------------------------

def answers() -> Callable[[dict], None]:
    """How a process says one line to the container that started it. What a library prints goes nowhere from here on."""
    channel = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)

    def say(value: dict) -> None:
        channel.write(json.dumps(value) + "\n")
        channel.flush()

    return say


def inside_command(args) -> int:
    """The analysis process of a container (infra/modal_measure.py starts it as K12-3 starts its own).

    It starts the engine as soon as it runs. Its first line says how long that took; then each line it reads names one
    set of images, and it answers with one line. No path, name or value leaves it except the result's folder.
    """
    for name in ("TMPDIR", "MPLCONFIGDIR"):
        Path(os.environ[name]).mkdir(parents=True, exist_ok=True)
    say = answers()
    try:
        from cytellect_api.config import Settings
        from cytellect_api.db import Store
        from cytellect_worker.supervision import AnalysisSession

        settings = Settings(Path(os.environ["CYTELLECT_DATA_DIR"]), worker_memory_mb=WORKER_MEMORY_MB,
                            fiji_executable=os.environ["CYTELLECT_FIJI_EXECUTABLE"], job_timeout_seconds=RUN_SECONDS)
        store, session = Store(settings.data_dir), AnalysisSession()
        say({**started(session, settings, store, args.loaded), "cpu": processor(),
             "fast_paths": ",".join(sorted(filter(None, os.environ.get("CYTELLECT_FAST_PATHS", "").split(","))))})
    except Exception:
        say({"code": "analysis_not_started"})
        return 1
    for line in sys.stdin:
        try:
            say(analysed(json.loads(line), session, settings, store))
        except Exception as error:  # its text can hold a path; a job's own code is a word
            say({"code": known_code(str(error))})
    session.stop()
    return 0


def started(session, settings, store, loaded: float) -> dict:
    """The seconds of a container's start after its first Python: until the analysis code is loaded (`python`), until the
    engine's files are checked and its Java process runs (`fiji`), until it answered on the bundled image (`answer`)."""
    import psutil

    session.start()
    begun, heard, put = time.time(), {}, session._answers.put

    def noted(line, *arguments, **options) -> None:
        heard.setdefault(line, time.time())
        put(line, *arguments, **options)

    session._answers.put = noted
    if not session.prepare(None, settings, store, timeout=settings.job_timeout_seconds):
        return {"code": "engine_not_started"}
    child = psutil.Process(session.process.pid)
    java = next(process for process in child.children(recursive=True) if process.name().startswith("java"))
    # Both processes' start times come from one clock, which can be up to a second off: only their difference is used.
    engine = begun + java.create_time() - child.create_time()
    return {"python": heard["read"] - loaded, "fiji": engine - heard["read"], "answer": heard["done"] - engine}


def analysed(request: dict, session, settings, store) -> dict:
    """One set through the API and the supervised analysis process, timed job by job, and its record (E1-1)."""
    import baseline
    from cytellect_api.db import jobs, revisions
    from cytellect_api.workspace_selection import revision_target
    from cytellect_showcase import build
    from cytellect_worker import supervision

    # The set before used the engine of its own workspace. This one starts with an engine that is awake.
    if not session.prepare(None, settings, store, timeout=settings.job_timeout_seconds):
        raise RuntimeError("engine_not_started")
    timeline: list[dict] = []

    def execute(store, settings, job) -> None:
        with watched(session) as seen:
            begun = time.perf_counter()
            supervision.execute(store, settings, job, session)
            ended = time.perf_counter()
        config = store.one(revisions, id=job["revision_id"])["config"]
        timeline.append({
            **seen, "begun": begun, "ended": ended, "error": store.one(jobs, id=job["id"])["error"],
            "region": revision_target({"config": config}), "raw": config["measurement"]["mode"] == "raw_intensity",
            "one_image": job["kind"] == "analysis" and len(config["field_ids"]) == 1})

    build.execute_job = execute  # what `baseline.measure` runs its jobs with
    api = build.open_api(settings.data_dir, "http://127.0.0.1", settings.fiji_executable)
    api.settings = settings
    try:
        fields = [{**field, "files": {stain: Path(path) for stain, path in field["files"].items()}}
                  for field in request["fields"]]
        space = baseline.open_set(api, request["set"], request["dataset"], fields)
        record = baseline.measure(space, request["set"], request["dataset"])
    except Exception:
        failed = next((item["error"] for item in timeline if item["error"]), None)
        raise RuntimeError(failed or "analysis_failed") from None
    finally:
        api.client.close()
    folder = settings.data_dir / f"result-{uuid.uuid4().hex}"
    software = dict(record.origin["software"])
    baseline.write(record, folder, {
        "release": {"tag": None, "commit": software.pop("git_commit", None)}, "software": {"edition": "container", **software},
        "engine": record.origin["engine"], "machine": baseline.machine(), "recorded": now()})
    images = [item for item in timeline if item["one_image"]]
    raw = [item for item in images if item["raw"]]
    regions = ("nuclei", "nucleoli", "nucleoplasm")
    # A second definition of the nucleoli takes the nuclei of the first.
    if len(raw) != len(fields) * (1 + 2 * len(baseline.SETS[request["set"]]["nucleoli"])):
        raise RuntimeError("jobs_missing")
    peak = max(item["peak_rss_mb"] for item in timeline)
    if not peak:
        raise RuntimeError("memory_not_measured")
    return {"result": str(folder), "peak_rss_mb": peak, "parts": {
        **{region: sum(item["ended"] - item["begun"] for item in raw if item["region"] == region) for region in regions},
        **{f"{region}_cpu": sum(item["cpu"] for item in raw if item["region"] == region) for region in regions},
        "in_a_row": raw[-1]["ended"] - raw[0]["begun"], "longest": max(item["ended"] - item["begun"] for item in images)}}


@contextlib.contextmanager
def watched(session) -> Iterator[dict]:
    """The processor seconds of the analysis process and its engine, and the most memory they held together."""
    import psutil

    def family() -> list:
        if session.process is None:  # it ended with a failed job
            return []
        top = psutil.Process(session.process.pid)
        return [top, *top.children(recursive=True)]

    def spent() -> float:
        return sum(sum(process.cpu_times()[:2]) for process in family())

    seen, over = {"cpu": 0.0, "peak_rss_mb": 0}, threading.Event()

    def watch() -> None:
        while not over.wait(0.1):
            with contextlib.suppress(psutil.Error):
                held = sum(process.memory_info().rss for process in family())
                seen["peak_rss_mb"] = max(seen["peak_rss_mb"], math.ceil(held / 2**20))

    before = spent()
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield seen
    finally:
        over.set()
        watcher.join()
        with contextlib.suppress(psutil.Error):
            seen["cpu"] = spent() - before


def serve_command(args) -> int:
    """The GPU server of a container: engines/cellpose/server.py of its image as it is, with a clock at its network.

    Cellpose gives every batch of tiles to `cellpose.core._forward` and gets numbers of this machine back, so the clock
    sees all of the network and changes nothing of it. For each request one line says how often it ran and for how long.
    """
    import importlib.util

    say = answers()
    spec = importlib.util.spec_from_file_location("cellpose_server", args.server)
    assert spec is not None and spec.loader is not None
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    infer = server.Service.infer

    def timed(service, body: bytes) -> bytes:
        # Not before: the server prepares the import of Cellpose, and has done it when it answers.
        from cellpose import core

        forward, seen = core._forward, {"calls": 0, "seconds": 0.0}

        def counted(*tiles, **options):
            begun = time.perf_counter()
            result = forward(*tiles, **options)
            seen["seconds"] += time.perf_counter() - begun
            seen["calls"] += 1
            return result

        core._forward = counted
        try:
            return infer(service, body)
        finally:
            core._forward = forward
            say({"calls": seen["calls"], "seconds": round(seen["seconds"], 6)})

    server.Service.infer = timed
    sys.argv = [str(args.server)]
    server.main()
    return 0


def healthy() -> bool:
    return Wire(GPU_SERVER, timeout=5).ask("GET", f"{GPU_SERVER}/health")["status"] == 200


def detections(images: Sequence[tuple[str, bytes]], seen: Callable[[float], dict], until: float) -> dict:
    """The images through the server of this container, one after another, as K12-4 will ask it: the seconds of each, how
    often and how long its network ran, and the answers as they came."""
    parts, network, found = {}, {}, {}
    for name, body in images:
        got = Wire(GPU_SERVER, max(1.0, until - time.monotonic())).ask(
            "POST", f"{GPU_SERVER}/v1/cellpose", body, {"Content-Type": "application/octet-stream"})
        if got["status"] != 200:
            with contextlib.suppress(ValueError):  # the server's own code, such as that of a memory that is full
                return {"code": json.loads(got["body"])["error"]}
            # A wait can end a little early by this clock, as it does on Windows: that it ended says enough.
            return {"code": "time_limit" if got.get("waited") or time.monotonic() > until else "server_ended"}
        network[name] = seen(until)
        if "code" in network[name]:
            return network[name]
        parts[name], found[name] = got["all"], got["body"]
    return {"parts": parts, "network": network, "answers": found}


# --- decide ----------------------------------------------------------------------------------------------------------

INFINITY = Decimal("Infinity")
KEYS = {"schema", "kind", "at", "run", "parts", "ok", "code", "machine", "version"}


class Undecided(Exception):
    """Why a rule says nothing: records that are missing, partial or doubtful never decide anything."""


def refuse(constant: str):
    raise ValueError(constant)  # NaN and Infinity are no seconds


class Records:
    """The records of one folder, each file read once, and the prices of a second on each type of GPU."""

    def __init__(self, folder: Path, prices: dict[str, Decimal] | None = None) -> None:
        self.folder, self.prices = folder, prices or {}
        self.kinds: dict[str, dict[str, dict]] = {}
        self.versions: set[str] = set()  # of all that the present rule has read
        self.differences: dict[str, tuple[bool, str]] = {}  # of what each run on a GPU detected

    def read(self, kind: str) -> dict[str, dict]:
        path = self.folder / f"{kind}.jsonl"
        if not path.is_file():
            raise Undecided(f"`{kind}` の記録がない")
        found: dict[str, dict] = {}
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                # Decimal keeps a limit exact: 13.1 s and 41.9 s add up to 55 s.
                record = json.loads(line, parse_float=Decimal, parse_constant=refuse)
                sound = (KEYS <= record.keys() and record["schema"] == SCHEMA and record["kind"] == kind
                         and record["run"] in RUNS[kind] and record["ok"] is (record["code"] is None)
                         and all(type(value) in (int, Decimal) and value >= 0 for value in record["parts"].values()))
            except (ValueError, AttributeError, KeyError, TypeError):
                sound = False
            if not sound:
                raise Undecided(f"`{kind}` の {number} 行目が、この道具の記録ではない")
            if record["run"] in found:
                raise Undecided(f"`{kind}` に、同じ回が 2 つある（{record['run']}）")
            found[record["run"]] = record
        return found

    def complete(self, kind: str, series: str = "") -> list[dict]:
        """The records of the runs that begin with ``series``: every run once, all of one commit, which is also that of
        whatever else the same rule has read."""
        if kind not in self.kinds:
            self.kinds[kind] = self.read(kind)
        wanted = [run for run in RUNS[kind] if run.startswith(series)]
        missing = [run for run in wanted if run not in self.kinds[kind]]
        if missing:
            raise Undecided(f"`{kind}` の {len(wanted)} 回のうち、{len(missing)} 回の記録がない（{missing[0]} など）")
        found = [self.kinds[kind][run] for run in wanted]
        self.versions |= {record["version"] for record in found}
        if len(self.versions) != 1 or not re.fullmatch("[0-9a-f]{40}", found[0]["version"]):
            raise Undecided(f"この設定を決める記録が、1 つのコミットのものではない（`{kind}`）")
        return found


def part(records: Sequence[dict], name: str) -> list[Decimal]:
    """One time of every run, a failed run as the longest there is."""
    if any(record["ok"] and name not in record["parts"] for record in records):
        raise Undecided(f"`{records[0]['kind']}` に、`{name}` の秒数がない記録がある")
    return [Decimal(record["parts"][name]) if record["ok"] else INFINITY for record in records]


def p95(values: Sequence[Decimal]) -> Decimal:
    """The ceil(0.95 × count)-th in ascending order."""
    return sorted(values)[(95 * len(values) + 99) // 100 - 1]


def failures(records: Sequence[dict]) -> int:
    return sum(not record["ok"] for record in records)


def shown(value: Decimal | int, digits: int = 4) -> str:
    return "失敗" if value == INFINITY else f"{round(Decimal(value), digits).normalize():f}"


def second_time(records: Sequence[dict]) -> None:
    """The first measurement, before K8 and K10, only tries the tool."""
    if any(record["ok"] and record.get("fast_paths") != FAST_PATHS for record in records):
        raise Undecided(f"`{records[0]['kind']}` が、`CYTELLECT_FAST_PATHS` に 3 つを入れた台の記録ではない（K8 と K10 の後に測り直す）")


def awake_and_cold(records: Records) -> tuple[Decimal, Decimal, int | None, str]:
    """Rule 3: S, W, the number of containers (None when no number is enough) and the sum in words."""
    start, cpu = records.complete("start"), records.complete("cpu", "actd/")
    second_time(start)
    second_time(cpu)
    cold, awake = p95(part(start, "total")), max(part(cpu, "in_a_row"))
    if INFINITY in (cold, awake):
        raise Undecided(f"失敗が多く、秒数が決まらない（`start` {failures(start)} 回、`cpu` {failures(cpu)} 回）")
    left = 60 - cold - 5
    count = math.ceil(awake / left) if left > 0 else None
    return cold, awake, count, (f"S {shown(cold)} 秒、W {shown(awake)} 秒、n = "
                                + ("なし（S が 55 秒以上）" if count is None else f"ceil(W ÷ (60 - S - 5)) = {count}"))


def rule_cold_start(records: Records) -> tuple[str, str]:
    starts = records.complete("start")
    cold = p95(part(starts, "total"))
    good = [record for record in starts if record["ok"]]
    parts = sorted(((statistics.median(part(good, name)), name) for name in (
        "handover", "container", "python", "fiji", "answer")), reverse=True) if good else []
    return ("合格" if cold <= 14 else "不合格（長い部分から直す。合格まで、PF-01 の「止まった状態」の秒数を決め直さない）",
            f"{len(starts)} 回の 38 番目が {shown(cold)} 秒、失敗 {failures(starts)} 回。中央値は、"
            + "、".join(f"`{name}` {shown(value, 2)}" for value, name in parts))


def rule_staging_containers(records: Records) -> tuple[str, str]:
    _, _, count, source = awake_and_cold(records)
    if count is None or count > 27:
        return "オーナーが決める（下の案）", source
    return str(max(9, count)), source


def rule_production_containers(records: Records) -> tuple[str, str]:
    _, _, count, source = awake_and_cold(records)
    return ("オーナーが決める（下の案）" if count is None else str(max(27, count))), f"K12-3 の表の 27 と n の大きいほう。{source}"


def rule_all_fields(records: Records) -> tuple[str, str]:
    cold, awake, count, source = awake_and_cold(records)
    if count is None or count > 27:
        return f"オーナーに示す案：{math.ceil(cold + awake / 27 + 5)} 秒", f"27 台の時の ceil(S + W ÷ 27 + 5)。{source}"
    return "変えない（60 秒）", source


def rule_dispatch(records: Records) -> tuple[str, str]:
    jobs, trips = records.complete("dispatch"), records.complete("network", "api/")
    first = sum(record["ok"] and "gap" not in record["parts"] for record in jobs)
    if first > 9:
        raise Undecided(f"`dispatch` の {first} 件に、前の仕事からの秒数がない（1 台に 1 件まで、9 台まで）")
    gap = statistics.median([Decimal(record["parts"]["gap"]) if record["ok"] else INFINITY for record in jobs
                             if not record["ok"] or "gap" in record["parts"]])
    trip = 3 * statistics.median(part(trips, "api"))
    push = gap <= 1 and failures(jobs) * 100 <= len(jobs) and trip <= Decimal("1.5")
    return ("push" if push else "pull",
            f"次の仕事まで、中央値 {shown(gap)} 秒（1.0 秒以内）。失敗 {failures(jobs)} / {len(jobs)}（1% 以下）。"
            f"API まで、中央値の 3 倍が {shown(trip)} 秒（1.5 秒以内）")


def rule_database(records: Records) -> tuple[str, str]:
    trip = 1000 * statistics.median(part(records.complete("network", "database/"), "database"))
    return ("段階 2 に早める" if trip > 5 else "段階 4 のまま"), f"`SELECT 1` の中央値が {shown(trip)} ミリ秒（5 ミリ秒以内）"


def sound_sets(records: Records) -> list[dict]:
    """The public images on every container; a set that failed shows neither its longest job nor its memory."""
    sets = records.complete("cpu")
    if failures(sets):
        raise Undecided(f"`cpu` に失敗がある（{next(record['code'] for record in sets if not record['ok'])}）")
    return sets


def rule_run_seconds(records: Records) -> tuple[str, str]:
    sets = sound_sets(records)
    longest = max(part(sets, "longest"))
    return ("180 秒では足りない。契約 §6.1 の値を直す PR を先に出す" if longest > 90 else "変えない（180 秒）",
            f"画像 1 枚の仕事の最大が {shown(longest)} 秒（90 秒以内）")


def rule_memory(records: Records) -> tuple[str, str]:
    sets = sound_sets(records)
    if any(type(record.get("peak_rss_mb")) is not int or record["peak_rss_mb"] <= 0 for record in sets):
        raise Undecided("`cpu` に、最大のメモリーがない記録がある")
    peak = max(record["peak_rss_mb"] for record in sets)
    # 3.2 GiB, in tenths of a MiB: 32,768.
    return ("`memory` を `(6144, 7168)`、`worker_memory_mb` を 6144。K6-2 の単価も直す" if 10 * peak > 32768
            else "変えない（`(4096, 5120)`、4096）", f"子プロセスの最大が {peak:,} MiB（3.2 GiB 以内）")


def rule_storage(records: Records) -> tuple[str, str]:
    checks = {provider: records.complete("storage", f"{provider}/features/") for provider in PROVIDERS}
    if failures(checks["r2"]):
        raise Undecided("R2 でも、要る機能の確認が通らない。設定か道具を直す")
    if failures(checks["tigris"]):
        return "R2", "Tigris に足りない機能：" + "、".join(
            record["run"].rsplit("/", 1)[1] for record in checks["tigris"] if not record["ok"])
    failed, slower = dict.fromkeys(PROVIDERS, 0), []
    for place in PLACES:
        for name in TRANSFERS:
            ends = {}
            for provider in PROVIDERS:
                found = records.complete("storage", f"{provider}/{place}/{name}/")
                failed[provider] += failures(found)
                ends[provider] = p95(part(found, "all"))
            if ends["r2"] == INFINITY:
                raise Undecided(f"R2 の失敗が多く、比べられない（{place} の {name}）")
            if 10 * ends["tigris"] > 12 * ends["r2"]:
                slower.append(f"{place} の {name} が {shown(ends['tigris'])} 秒と {shown(ends['r2'])} 秒")
    source = f"失敗は Tigris {failed['tigris']}、R2 {failed['r2']}。終わりまでの 95% の値が R2 の 1.2 倍を超えたもの："
    return "R2" if slower or failed["tigris"] > failed["r2"] else "Tigris", source + ("、".join(slower) or "なし")


def rule_wake(records: Records) -> tuple[str, str]:
    starts = records.complete("start")
    second_time(starts)
    cold = p95(part(starts, "total"))
    return ("画像を選んだ時と、解析の画面を開いた時" if cold > 3 else "画像を選んだ時"), f"S {shown(cold)} 秒（3 秒以内なら 1 回だけ）"


# The rules of M1-2. PF-01 allows 150 s for 18 images, 40 of them for the CPU; K12-4 has at most 4 containers.
GPU_SECONDS, CPU_PART, MOST_GPUS, IMAGES = 150, 40, 4, 18
REGIONS = {"cell": "細胞", "nucleoli": "核小体"}


def compared(records: Records, run: str) -> tuple[bool, str]:
    """Whether what a run detected agrees with the first run of the first type at level D (E1-1), and how it differs."""
    import baseline

    first, other = (records.kinds["gpu"][name] for name in (f"{GPUS[0]}/cold/1", run))
    if not first.get("outlines") or not other.get("outlines"):
        raise Undecided("`gpu` に、輪郭の記録がない回がある")
    if run not in records.differences and first["outlines"] == other["outlines"]:
        records.differences[run] = True, "1 画素も違わない"
    if run not in records.differences:
        sides = []
        for record in (first, other):
            try:
                side = baseline.load(records.folder / record["run"].replace("/", "-"))
            except (Exception, SystemExit) as error:  # a damaged folder, or a Python without numpy
                raise Undecided(f"`{record['run']}` の輪郭を読めない（{type(error).__name__}。`uv run` で動かす）") from None
            if side.masks() != record["outlines"]:
                raise Undecided(f"`{record['run']}` のフォルダーの輪郭が、記録の時のものではない")
            sides.append(side)
        summary, report = baseline.compare(sides[0], sides[1], "gpu")
        if any(level != "D" for level, *_ in report.found):
            raise Undecided(f"`{run}` は、別の画像か、別の核の中で検出している")
        records.differences[run] = not report.found, "、".join(
            f"{REGIONS[kind]}の個数の差 {level['changes of the number per field']} / {level['regions']}、"
            f"重なりの一致 {level['overlap agreement']:.6f}" for kind, level in summary["D"].items() if kind in REGIONS)
    return records.differences[run]


def agreeing(records: Records) -> tuple[list[str], str]:
    """Rule 1: the types of which every run that did not fail agrees, and what was found for each."""
    first = records.complete("gpu")[0]
    if not first["ok"]:
        raise Undecided(f"比べる元になる {GPUS[0]} の 1 回目が失敗している（{first['code']}）")
    types, words = [], []
    for gpu in GPUS:
        runs = [run for run in records.complete("gpu", f"{gpu}/") if run["ok"]]
        found = [compared(records, run["run"]) for run in runs]
        if found and all(same for same, _ in found):
            types.append(gpu)
        elif gpu == GPUS[0]:
            raise Undecided(f"比べる元になる {gpu} の中でも、回ごとに D を超えて違う")
        devices = "、".join(sorted({str(run["machine"]["gpu"]) for run in runs}))
        words.append(f"{gpu}（{devices}）：" + "／".join(dict.fromkeys(text for _, text in found)) if runs
                     else f"{gpu}：全部の回が失敗")
    return types, f"{GPUS[0]} の 1 回目との差。" + "。".join(words)


def on_gpus(slowest: Decimal, image: Decimal, count: int) -> Decimal:
    """Rule 2: the seconds of 18 images on so many cold containers, with the part of the CPU."""
    return slowest + math.ceil(IMAGES / count) * image + CPU_PART


def gpu_times(records: Records) -> dict[str, tuple[Decimal, Decimal]]:
    """Of each type that agrees: s, the slowest cold start up to a loaded model, and t, the 95 % value of the images in a
    row."""
    import baseline

    times = {}
    for gpu in agreeing(records)[0]:
        cold, awake = (records.complete("gpu", f"{gpu}/{series}/") for series in ("cold", "awake"))
        times[gpu] = (max(health + model for health, model in zip(part(cold, "health"), part(cold, "model"))),
                      p95([seconds for name in baseline.listed("cellpose") for seconds in part(awake, name)]))
    if all(INFINITY in pair for pair in times.values()):
        raise Undecided(f"どの種類にも失敗があり、秒数が決まらない（{failures(records.complete('gpu'))} 回）")
    return times


def chosen_gpu(records: Records) -> tuple[str | None, str]:
    """Rules 2 and 3: of the types that are fast enough, the one an image costs least on, or a faster one within 10 %."""
    times = gpu_times(records)
    source = "。".join(f"{gpu} は、失敗した回がある" if INFINITY in pair else
                      f"{gpu} は s {shown(pair[0])} 秒、t {shown(pair[1])} 秒、{MOST_GPUS} 台で {shown(on_gpus(*pair, MOST_GPUS))} 秒"
                      for gpu, pair in times.items())
    fast = [gpu for gpu, pair in times.items() if on_gpus(*pair, MOST_GPUS) <= GPU_SECONDS]
    if len(fast) < 2:
        return fast[0] if fast else None, source
    if missing := [gpu for gpu in fast if gpu not in records.prices]:
        raise Undecided(f"1 秒の単価がない（{'、'.join(f'`--price {gpu}=…`' for gpu in missing)}。値は別紙）")
    image = {gpu: times[gpu][1] * records.prices[gpu] for gpu in fast}
    near = [gpu for gpu in fast if 10 * image[gpu] <= 11 * min(image.values())]
    # No price and no amount is shown: this table goes into a pull request.
    return min(near, key=lambda gpu: (times[gpu][1], image[gpu])), (
        f"{source}。t × 単価がいちばん小さいのは {min(image, key=lambda gpu: image[gpu])}、10% 以内は {'、'.join(near)}")


def rule_gpu_detection(records: Records) -> tuple[str, str]:
    types, source = agreeing(records)
    return "、".join(types), source


def rule_gpu(records: Records) -> tuple[str, str]:
    gpu, source = chosen_gpu(records)
    return gpu or f"オーナーが決める（{MOST_GPUS} 台でも、{GPU_SECONDS} 秒に収まる種類がない）", source


def rule_gpu_containers(records: Records) -> tuple[str, str]:
    gpu, source = chosen_gpu(records)
    if gpu is None:
        return "オーナーが決める", source
    seconds = {count: on_gpus(*gpu_times(records)[gpu], count) for count in range(1, MOST_GPUS + 1)}
    count = min(count for count in seconds if seconds[count] <= GPU_SECONDS)
    return str(count), f"{gpu} で、" + "、".join(f"{number} 台 {shown(seconds[number])} 秒" for number in seconds) + (
        f"（{GPU_SECONDS} 秒以内）")


def rule_gpu_seconds(records: Records) -> tuple[str, str]:
    gpu, _ = chosen_gpu(records)
    images = {name: image for name, (_, image) in gpu_times(records).items() if gpu in (None, name) and image != INFINITY}
    slow = "、".join(name for name, image in images.items() if image > 60)
    return (f"{slow} では 180 秒に余裕がない。契約 §6.1 の値を直す PR を先に出す" if slow else "変えない（180 秒）",
            "、".join(f"{name} の t が {shown(image)} 秒" for name, image in images.items()) + "（60 秒以内）")


RULES: tuple[tuple[str, Callable[[Records], tuple[str, str]]], ...] = (
    ("PF-07（冷えた台の 1 回目の答えが 14 秒以内）", rule_cold_start),
    ("`CYTELLECT_CPU_CONTAINERS`（検証）", rule_staging_containers),
    ("`CYTELLECT_CPU_CONTAINERS`（本番）", rule_production_containers),
    ("PF-01 と PF-08 の、CPU だけの「全部」", rule_all_fields),
    ("`CYTELLECT_DISPATCH_MODE`", rule_dispatch),
    ("K15 をする段階", rule_database),
    ("`run_seconds`（画像 1 枚）", rule_run_seconds),
    ("`memory` と `worker_memory_mb`", rule_memory),
    ("EQ-04（検出が D で合う GPU の種類）", rule_gpu_detection),
    ("GPU の種類（K12-4 の `gpu` と、K6-2 の単価）", rule_gpu),
    ("`CYTELLECT_GPU_CONTAINERS`（K12-4 の `max_containers`）", rule_gpu_containers),
    ("`run_seconds`（GPU の工程）", rule_gpu_seconds),
    ("保管先", rule_storage),
    ("台を起こす時（W15）", rule_wake),
)


def decide_command(args) -> int:
    """The rules, and nothing else, on the records of one folder. No option takes a choice from a person: a price is what the
    official list says on the day of the measurement."""
    if len(prices := dict(args.price)) != len(args.price):
        raise SystemExit("--price names one type of GPU twice")  # one of them is that of another
    records, undecided = Records(args.folder, prices), 0
    print("| 設定 | 値 | もとの数 |\n|---|---|---|")
    for name, rule in RULES:
        records.versions = set()
        try:
            value, source = rule(records)
        except Undecided as reason:
            undecided += 1
            value, source = "**決めない**", str(reason)
        print(f"| {name} | {value} | {source} |")
    print()
    for kind, found in ((kind, found) for kind, found in records.kinds.items() if found):
        times, versions = sorted(record["at"] for record in found.values()), {record["version"] for record in found.values()}
        print(f"- `{kind}`：{len(found)} 件、失敗 {failures(list(found.values()))}。{times[0]} から {times[-1]}。"
              f"コミット {'、'.join(sorted(versions))}")
    if undecided:
        print(f"{undecided} of {len(RULES)} settings are not decided: their records are missing or not complete",
              file=sys.stderr)
    return 1 if undecided else 0


# --- the command line ------------------------------------------------------------------------------------------------

def where(error: BaseException) -> str:
    """The type of an error and our line it came from. Its text can hold a name, an address or a path."""
    frames = [frame for frame in traceback.extract_tb(error.__traceback__) if Path(frame.filename) in (Path(__file__), APP)]
    return type(error).__name__ + (f" at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else "")


def price(text: str) -> tuple[str, Decimal]:
    gpu, _, value = text.partition("=")
    if gpu not in GPUS or not re.fullmatch(r"\d+(\.\d+)?", value) or not Decimal(value):
        raise argparse.ArgumentTypeError(f"give {', '.join(f'{name}=PRICE' for name in GPUS)}")
    return gpu, Decimal(value)


def one_or_none(text: str) -> str:
    if text != "none" and not re.fullmatch("[0-9a-f]{40}", text):
        raise argparse.ArgumentTypeError("give the 40 characters of one commit, or `none`")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="the calls, containers and most container seconds of every command")
    plan.add_argument("--once", action="store_true", help="the first try of start, cpu and gpu")
    plan.set_defaults(run=plan_command)

    def measuring(name: str, run: Callable, about: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=about)
        command.add_argument("--limit-container-seconds", type=int, required=True, metavar="N",
                             help="the container seconds the owner allowed for this command; see `plan`")
        command.add_argument("--output", type=Path, required=True, help="a folder outside the checkout")
        command.set_defaults(run=run)
        return command

    for name, run, about in (("start", start_command, "40 cold starts, one after another"),
                             ("cpu", cpu_command, "public images on 3 containers")):
        measuring(name, run, about).add_argument("--once", action="store_true", help="one container, to try the tool")
    commands.choices["cpu"].add_argument("--cache", type=Path, required=True,
                                         help="where public images are kept, outside the checkout")
    measuring("dispatch", dispatch_command, "54 empty jobs, handed over as push does")
    gpu = measuring("gpu", gpu_command, "six public images on one type of GPU, on cold containers and in a row")
    gpu.add_argument("--gpu", choices=GPUS, required=True)
    gpu.add_argument("--once", action="store_true", help="one container and one run, to try the tool")
    gpu.add_argument("--cache", type=Path, required=True, help="where public images are kept, outside the checkout")
    network = measuring("network", network_command, "a container to the API, or Cloud Run to the database")
    network.add_argument("--from", dest="place", choices=("container", "cloud-run"), required=True)
    storage = measuring("storage", storage_command, "writing and reading objects")
    storage.add_argument("--from", dest="place", choices=PLACES, required=True)
    storage.add_argument("--provider", choices=PROVIDERS, required=True)
    storage.add_argument("--beside", type=one_or_none, metavar="COMMIT", help=(
        "the commit of the storage runs of the other places, or `none`; needed in Cloud Run, which cannot read them"))
    decide = commands.add_parser("decide", help="the settings, from complete records only")
    decide.add_argument("folder", type=Path)
    decide.add_argument("--price", type=price, action="append", default=[], metavar="TYPE=PRICE", help=(
        "of one second of a container with this type of GPU, 2 cores and 8 GiB, by the official list on the day of the "
        "measurement; it is not shown"))
    decide.set_defaults(run=decide_command)
    inside = commands.add_parser("inside")  # for infra/modal_measure.py
    inside.add_argument("loaded", type=float)
    inside.set_defaults(run=inside_command)
    serve = commands.add_parser("serve")  # for infra/modal_measure.py, too
    serve.add_argument("server", type=Path)
    serve.set_defaults(run=serve_command)
    args = parser.parse_args(argv)
    try:
        with contextlib.nullcontext() if args.command in ("plan", "decide", "inside", "serve") else one_way_out():
            return args.run(args)
    except Stopped as reason:
        print(f"Stopped: {reason}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
    except Exception as error:
        if args.command in ("plan", "decide"):
            raise
        print(f"Failed: {where(error)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
