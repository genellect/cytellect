"""Bounded child execution with durable lease fencing and sanitized diagnostics."""

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path

import psutil
from cytellect_api.capacity import DATABASE_BYTES, disk_is_full
from cytellect_api.db import attempts, jobs
from cytellect_api.outcomes import attempt_outcome
from cytellect_api.storage import read_json, write_json
from sqlalchemy import update

from .leftovers import END_NOT_SAVED, forget_run


def interpreter_flags() -> list[str]:
    """The worker's own isolation (-I or -E) and -B, for the analysis child it starts."""
    flags = ["-B"] if sys.dont_write_bytecode else []
    if sys.flags.isolated:
        flags.append("-I")
    elif sys.flags.ignore_environment:
        flags.append("-E")
    return flags


def terminate_tree(pid):
    try:
        parent = psutil.Process(pid)
        processes = list(reversed(parent.children(recursive=True))) + [parent]
    except psutil.NoSuchProcess:
        return
    for process in processes:
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(processes, timeout=2)
    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(alive, timeout=2)


def _stop_attempt_processes(process, observed):
    # Linux children (including Fiji) inherit the dedicated session/process group.
    # This also reaches descendants if the direct Python child exited first.
    if sys.platform != "win32":
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for child in reversed(list(observed.values())):
        if child.is_running():
            terminate_tree(child.pid)
    if process.poll() is None:
        terminate_tree(process.pid)
    process.wait(timeout=10)
    if sys.platform != "win32":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    for child in observed.values():
        try:
            if child.is_running() and child.status() != psutil.STATUS_ZOMBIE:
                return False
        except psutil.NoSuchProcess:
            pass
    return True


def engine_option(session):
    """What a session's child is told about its engine, with each job and warm-up: nothing unless it is short-lived."""
    return {"short_engine": True} if session is not None and session.short_engine else {}


class AnalysisSession:
    """One analysis child kept for the successive jobs of one workspace (#317 A1, requirement SP-01).

    The child imports the analysis code, verifies the Fiji runtime and starts its JVM once instead of for every job.
    Every job keeps its own attempt directory, descriptor, status file, lease and heartbeat, and the same time and
    memory limits as a one-shot child (`execute`). A job that fails, times out, exceeds memory, loses its lease or
    is cancelled stops the session's whole process tree, as a one-shot child is stopped; the next job starts a new
    session. A session serves one workspace: a job of another workspace starts a new one. One session per worker
    thread. `short_engine` starts the engine for a short life (`BridgeSession`), as a cloud machine that is started
    for a few jobs needs it.
    """

    MAX_JOBS = 200
    # A little under the engine's own idle limit (BridgeSession.idle_seconds), so a slot never counts a JVM that
    # has just ended as warm.
    WARM_SECONDS = 240

    def __init__(self, short_engine=False):
        self.short_engine = short_engine
        self.process: subprocess.Popen[str] | None = None
        self.observed: dict[int, psutil.Process] = {}
        self.workspace: str | None = None
        self.jobs = 0
        self._answers: queue.Queue[str | None] | None = None
        self._analysed: float | None = None

    def warm_for(self):
        """The workspace this session ran an analysis for recently, so its engine is likely started, or None. The
        session is cold for every other workspace: a job of another workspace restarts its child (`submit`)."""
        if (self.process is not None and self._analysed is not None
                and time.monotonic() - self._analysed < self.WARM_SECONDS):
            return self.workspace
        return None

    def serves(self, workspace_id):
        """Whether a job of `workspace_id` would run in the present child: it is running, below its job limit and has
        served no other workspace. Otherwise `submit` and `prepare` replace it first. A stopped child keeps its
        `workspace` but serves none."""
        return (self.process is not None and self.process.poll() is None and self.jobs < self.MAX_JOBS
                and self.workspace in (None, workspace_id))

    def warm_age(self):
        """Seconds since the session was last counted warm (an analysis or a warm-up that answered), or None."""
        return None if self._analysed is None else time.monotonic() - self._analysed

    def has_engine(self):
        """Whether the child has a running descendant of its own (a Fiji JVM, say), checked now. On Windows a virtual
        environment's `python.exe` is a launcher whose child is the interpreter, with the same arguments, and a
        console host may hang below it: neither is an engine. When the processes cannot be read the answer is True,
        so an engine is never stopped by mistake."""
        if self.process is None:
            return False
        try:
            child = psutil.Process(self.process.pid)
            arguments = child.cmdline()[1:]
            for descendant in child.children(recursive=True):
                try:
                    if (not descendant.is_running() or descendant.name().lower() == "conhost.exe"
                            or descendant.cmdline()[1:] == arguments):
                        continue
                except psutil.NoSuchProcess:
                    continue
                return True
            return False
        except psutil.Error:
            return True

    def warmed(self):
        if self.process is not None:
            self._analysed = time.monotonic()

    def start(self):
        process = subprocess.Popen(
            [sys.executable, *interpreter_flags(), "-m", "cytellect_worker.child", "--session",
             str(psutil.Process().pid)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            start_new_session=sys.platform != "win32",
        )
        answers: queue.Queue[str | None] = queue.Queue()

        def read():
            assert process.stdout is not None
            for line in process.stdout:
                answers.put(line.strip())
            answers.put(None)

        threading.Thread(target=read, daemon=True).start()
        self.process, self._answers, self.observed, self.jobs, self.workspace = process, answers, {}, 0, None
        self._analysed = None

    def submit(self, workspace_id, descriptor):
        # A session that ended after the check below (a crash, or its watchdog) refuses the descriptor; the job is
        # then sent once to a fresh session instead of failing.
        for last in (False, True):
            if self.process is not None and not self.serves(workspace_id):
                self.stop()
            if self.process is None:
                self.start()
            # Only processes that are still running are watched; a finished JVM's entry is dropped.
            self.observed = {pid: child for pid, child in self.observed.items() if child.is_running()}
            assert self.process is not None and self.process.stdin is not None
            try:
                self.process.stdin.write(str(descriptor) + "\n")
                self.process.stdin.flush()
            except OSError:
                self.stop()
                if last:
                    raise
                continue
            self.workspace = workspace_id
            self.jobs += 1
            return

    def prepare(self, workspace_id, settings, store, timeout, stopped=None):
        """Start the analysis engine for `workspace_id` before its first job (#317, requirement SP-10); None starts it
        before it is known which workspace's job comes first. Returns whether the engine started: the child answered
        "done" within `timeout`.

        As for a job, a child that served another workspace (or ended, or reached its job limit) is replaced first. The
        child receives a warm descriptor (settings, no job) and starts its engine on the bundled public image
        (`engine.warm_up`); nothing of the workspace is read. The descriptor holds the settings, the proposal token
        included, and belongs to no attempt: it is removed as soon as the child answers "read", and here whatever
        happens. An engine that could not start ("cold") leaves the healthy child for the next job. A timeout, a child
        that ended or answered otherwise, and the worker stopping (`stopped`, an event) stop the session, so no late
        answer reaches the next job.
        """
        if self.process is not None and not self.serves(workspace_id):
            self.stop()
        if self.process is None:
            self.start()
        assert self.process is not None and self.process.stdin is not None and self._answers is not None
        runs = store.files.work("runs")
        runs.mkdir(parents=True, exist_ok=True)
        configuration = asdict(settings)
        configuration["data_dir"] = str(settings.data_dir)
        handle, name = tempfile.mkstemp(prefix=".warm-", suffix=".json", dir=runs)
        descriptor = Path(name)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump({"settings": configuration, "warm": True, **engine_option(self)}, stream)
            self.process.stdin.write(str(descriptor) + "\n")
            self.process.stdin.flush()
            self.workspace = workspace_id
            deadline = time.monotonic() + timeout
            answer = None
            while stopped is None or not stopped.is_set():
                try:
                    # The JVM is watched as a job's would be, so a stop reaches it even after the child ended.
                    self.observed.update({child.pid: child for child in
                                          psutil.Process(self.process.pid).children(recursive=True)})
                except psutil.Error:
                    pass
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    line = self._answers.get(timeout=min(remaining, 0.5))
                except queue.Empty:
                    continue
                if line == "read":
                    descriptor.unlink(missing_ok=True)
                    continue
                if line in ("done", "cold"):
                    answer = line
                break
            if answer is None:
                self.stop()
            return answer == "done"
        finally:
            descriptor.unlink(missing_ok=True)

    def answer(self):
        """The session's answer to the job it runs: "done", None at its end, or "" while it works."""
        if self._answers is None:
            return None
        try:
            return self._answers.get_nowait()
        except queue.Empty:
            return ""

    def stop(self):
        process, self.process = self.process, None
        if process is None:
            return True
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        return _stop_attempt_processes(process, self.observed)


# In the folder of an attempt: the file that the child touches whenever a step of the job is done (cytellect_analysis.steps).
SIGN = "step-done"


def _last_step(attempt):
    try:
        return (attempt / SIGN).stat().st_mtime_ns
    except OSError:
        return None  # none yet, or the job is at its end


class _DiskFull(Exception):
    """The disk has only the database's part left (`capacity.DATABASE_BYTES`): the job ends as `disk_full`."""


# How a job ends that could not say why. On a full disk that is why: its status file cannot be written then either.
UNEXPLAINED = {"worker_process_start_failed", "worker_supervision_failed", "worker_process_failed"}


def execute(store, settings, job, session=None, extra=None):
    """`extra` goes into the descriptor of the job as it is (cloud/run.py)."""
    # Every attempt owns a distinct directory; a stale attempt cannot delete a successor.
    attempt = store.files.work("runs", job["lease"])
    descriptor = attempt / "request.json"
    process = None
    observed = {}
    error = None
    relative = None
    outcome = None
    committed = False
    stopped = True
    answered = None
    try:
        with store.transaction() as conn:
            conn.execute(attempts.insert().values(
                id=job["lease"], workspace_id=job["workspace_id"], job_id=job["id"], created=time.time()
            ))
        if disk_is_full(store, DATABASE_BYTES):
            raise _DiskFull
        attempt.mkdir(parents=True, exist_ok=False)
        configuration = asdict(settings)
        configuration["data_dir"] = str(settings.data_dir)
        write_json(descriptor, {"settings": configuration, "job": job, **engine_option(session), **(extra or {})})
        if session is None:
            process = subprocess.Popen(
                [sys.executable, *interpreter_flags(), "-m", "cytellect_worker.child", str(descriptor),
                 str(psutil.Process().pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
                start_new_session=sys.platform != "win32",
            )
        else:
            session.submit(job["workspace_id"], descriptor)
            process, observed = session.process, session.observed

        def running():
            nonlocal answered
            if session is not None and answered is None:
                answer = session.answer()
                if answer != "":
                    answered = answer
            return process.poll() is None and (session is None or answered is None)

        # A job may take as long as its images need: it is taken to hang when no step of it was done for so long.
        moved, last_step = time.monotonic(), None
        heartbeat = 0.0
        while running():
            now = time.monotonic()
            if now - heartbeat >= 1:
                # First: the heartbeat is a write, which a full disk refuses.
                if disk_is_full(store, DATABASE_BYTES):
                    error = "disk_full"
                    break
                if not store.heartbeat(job):
                    error = "job_cancelled_or_lease_lost"
                    break
                heartbeat = now
            if (step := _last_step(attempt)) != last_step:
                moved, last_step = now, step
            if now - moved > settings.job_timeout_seconds:
                error = "job_time_limit"
                break
            try:
                parent = psutil.Process(process.pid)
                children = parent.children(recursive=True)
                observed.update({child.pid: child for child in children})
                used = sum(child.memory_info().rss for child in [parent, *children] if child.is_running())
                if used > settings.worker_memory_mb * 1024**2:
                    error = "job_memory_limit"
                    break
            except psutil.NoSuchProcess:
                pass  # Child exited between poll and inspection; validate status below.
            except psutil.AccessDenied:
                error = "job_resource_monitor_failed"
                break
            time.sleep(0.1)
        if not error:
            status_path = attempt / "status.json"
            status = read_json(status_path) if status_path.exists() else {"error": "worker_process_failed"}
            if not isinstance(status, dict) or "error" not in status:
                raise ValueError("invalid_internal_status")
            from .child import ERROR_CODES
            from .errors import SAFE_ERRORS
            child_error = status["error"]
            error = (child_error if isinstance(child_error, str) and child_error in ERROR_CODES | SAFE_ERRORS
                     else "worker_process_failed") if child_error is not None else None
            output = attempt / "output"
            ended = process.returncode != 0 if session is None else answered != "done"
            if not error and (ended or not output.is_dir()):
                error = "worker_process_failed"
            if not error:
                relative = store.files.publish_run(job, output)
                outcome = attempt_outcome(job, output)
    except _DiskFull:
        error = "disk_full"
    except Exception:
        # DB/OS messages may contain private paths or submitted metadata.
        error = "worker_process_start_failed" if process is None else "worker_supervision_failed"
    finally:
        try:
            if process is not None:
                if session is None:
                    if process.poll() is None and error is None:
                        error = "job_cancelled_or_lease_lost"
                    stopped = _stop_attempt_processes(process, observed)
                elif error is not None or answered != "done":
                    # Only a job the session answered and that succeeded keeps the session for the next job.
                    if error is None:
                        error = "job_cancelled_or_lease_lost"
                    stopped = session.stop()
        except Exception:
            stopped = False
            error = "worker_process_stop_failed"
        refused, saved = False, False
        if error in UNEXPLAINED and disk_is_full(store, DATABASE_BYTES):
            error = "disk_full"
        if stopped and error == "disk_full":
            # What the job had written is what the disk lacks now, also for the record of its end. Nothing refers to it.
            shutil.rmtree(attempt / "output", ignore_errors=True)
        try:
            if stopped:
                committed = store.finish(job, relative if error is None else None,
                                         error or ("worker_process_start_failed" if process is None else None), outcome)
                # Another attempt has the job, the workspace is gone, or the choice of images was changed: nobody took the result.
                refused = not committed or (error is None and store.one(jobs, id=job["id"])["result_dir"] != relative)
                saved = True
        except Exception:
            # Keep the failed/unknown attempt unpublished. DB lease recovery retries
            # it later; a database outage must not leave the child computing.
            committed = False
        finally:
            try:
                if not saved and attempt.is_dir():  # the next cleanup asks the database whether a result needs the files
                    (attempt / END_NOT_SAVED).touch()
            except OSError:
                pass
            try:
                descriptor.unlink(missing_ok=True)
            except OSError:
                pass  # Still private; workspace expiry cleanup removes the attempt.
            if stopped and (error is not None or refused):
                forget_run(attempt, job["kind"])
            if stopped:
                try:
                    with store.transaction() as conn:
                        conn.execute(update(jobs).where(
                            jobs.c.id == job["id"], jobs.c.lease == job["lease"]
                        ).values(lease_until=0))
                except Exception:
                    pass  # Existing finite lease expires; never extend on error.
    return committed
