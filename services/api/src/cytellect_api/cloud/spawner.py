"""What starts the containers of the Web service (dispatch.py, Spawner): those of Modal (infra/modal_analysis.py), or threads of this
computer, for the tests and for a try without a provider. A container gets a ticket and the address of the service, and nothing else.
"""

import os
import queue
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from ..config import Settings
from ..db import uid
from .dispatch import Spawner

APP = "cytellect-analysis"
CLASSES = {"cpu": "Cpu", "gpu": "Gpu"}  # of the app, by the pool whose jobs they do


def spawner_of(settings: Settings) -> Spawner | None:
    """None where the environment names no account: the jobs wait."""
    return ModalSpawner(settings.app_origin, [pool for pool in CLASSES if pool != "gpu" or settings.gpu_containers]) if os.environ.get("MODAL_TOKEN_ID") else None


class ModalSpawner:
    """The library reads the account and its environment from MODAL_TOKEN_ID, MODAL_TOKEN_SECRET and MODAL_ENVIRONMENT."""

    def __init__(self, base: str, pools: Sequence[str] = tuple(CLASSES)):
        self.base, self.pools, self._classes, self._lock = base, pools, dict[str, Any](), threading.Lock()

    def _container(self, pool: str) -> Any:
        with self._lock:
            if pool not in self._classes:
                import modal  # Takes two seconds: when the first job is handed over, not at each start of the API.

                self._classes[pool] = modal.Cls.from_name(APP, CLASSES[pool])()
            return self._classes[pool]

    def spawn(self, pool: str, ticket: str) -> str:
        return self._container(pool).run.spawn(ticket, self.base).object_id

    def wake(self, pool: str, count: int, ticket: str) -> None:
        for _ in range(count):
            self._container(pool).pull.spawn(ticket, self.base)

    def check(self) -> None:
        """Whether the containers of each pool are placed. Nothing asks for a GPU where the environment has none. An error of the library where one is not, or the account is refused."""
        import modal

        for pool in self.pools:
            modal.Cls.from_name(APP, CLASSES[pool]).hydrate()


class LocalSpawner:
    """`containers` threads at most, each with a runner of its own. One that has had nothing to do for `idle` seconds ends."""

    def __init__(self, base: str, make: Callable[[Path], Any], folder: Path, containers: int, idle: float = 1.0):
        self.base, self.make, self.folder, self.containers, self.idle = base, make, folder, containers, idle
        self.threads: list[threading.Thread] = []
        self._asked: queue.Queue[tuple[str, str]] = queue.Queue()
        self._lock, self._alive = threading.Lock(), 0

    def spawn(self, pool: str, ticket: str) -> str:
        self._put("do", ticket)
        return uid()

    def wake(self, pool: str, count: int, ticket: str) -> None:
        for _ in range(count):
            self._put("pull", ticket)

    def _put(self, how: str, ticket: str) -> None:
        with self._lock:
            self._asked.put((how, ticket))
            if self._alive < self.containers:
                self._alive += 1
                thread = threading.Thread(target=self._container, args=(self.folder / str(len(self.threads)),), daemon=True)
                self.threads.append(thread)
                thread.start()

    def _container(self, folder: Path) -> None:
        runner = self.make(folder)
        try:
            while True:
                try:
                    how, ticket = self._asked.get(timeout=self.idle)
                except queue.Empty:
                    with self._lock:
                        if self._asked.empty():
                            self._alive -= 1
                            return
                    continue
                getattr(runner, how)(ticket, self.base)
        finally:
            runner.close()
