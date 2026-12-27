"""The files that a container of the Web service has fetched or made, and the memory that this takes. Its data folder is memory, too.

Two limits hold at every moment, whatever is asked for at the same time:

- The files in the folder are together not larger than `most`, those included that are just being written.
- What it takes to fetch files, to make them again and to draw from them (`memory`) is together at most AT_ONCE bytes of memory.

What does not fit waits for its turn. Only what is larger than a limit by itself goes beyond it, and then it is alone. And when all who
have files wait for another one, which would never end, one of them goes on beyond the first limit until he needs no file any more.

A file stays as long as anybody has the path that was given out for it, a path that was made of that one (Held), or an array that is
read through it (`mmap_mode`). After that it stays until others need its room: those go first that were not used for the longest time.
"""

import contextlib
import ctypes
import gc
import os
import secrets
import sys
import threading
import time
from collections import Counter, OrderedDict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path

from ..files import StorageError, delete_folder

AT_ONCE = 256 * 1024**2  # bytes of memory
SAME_TIME = 315_619_200.0  # of the last change of every file: 2 January 1980, before which no file in a ZIP can be
WAIT = 120.0  # seconds in which nobody has had his turn and nobody has ended: then those who wait are told that the service is busy


def give_memory_back() -> None:
    """From here on the memory of a large array goes back to the computer when the array is gone. Else each thread keeps what it had
    once, for the next one, and all of them together keep more than the limit."""
    if sys.platform == "linux":
        ctypes.CDLL(None).mallopt(-3, 1024**2)  # M_MMAP_THRESHOLD: from so many bytes on


class _Use:
    """That a thread needs files. It ends with the last path that has it."""

    def __init__(self, thread: int, files: tuple[Path, ...], ended: "deque[tuple[int, tuple[Path, ...]]]"):
        self._what, self._ended = (thread, files), ended

    def __del__(self) -> None:
        self._ended.append(self._what)  # This can come at any moment, so it takes no lock. Whoever needs room looks here.


class Held(Path):
    """A path into the folder. What it was given out for stays, as long as somebody has it or a path that was made of it."""
    _use: _Use | None = None

    def with_segments(self, *segments) -> "Held":
        made = type(self)(*segments)
        made._use = self._use
        return made


@dataclass(frozen=True)
class Work:
    """How files come into the folder, one or several together: their sizes, how they are written, and how much memory that takes
    (asked, where it is a function, when the files of the works before this one are there). `write` is told where to put each of them that is not there."""
    files: Mapping[Path, int]
    memory: int | Callable[[], int]
    write: Callable[[Mapping[Path, Path]], None]


class Cache:
    def __init__(self, folder: Path, most: int):
        self._folder, self.most = folder, most
        self._changed = threading.Condition()  # held for every look at what follows
        self._there: OrderedDict[Path, int] = OrderedDict()  # the files and their sizes; the first was not used for the longest time
        self._size = self._coming = self._memory = 0  # bytes of these files, of those that are being written, and of memory
        self._moved = time.monotonic()  # when somebody had his turn, or ended
        self._hands: dict[int, Counter[Path]] = {}  # what each thread needs: files that are there, and those that will come
        self._ended: deque[tuple[int, tuple[Path, ...]]] = deque()  # what is not needed any more, since somebody looked
        self._waiting: dict[int, frozenset[Path]] = {}  # the threads that wait, and for which files that they or others bring
        self._goes_on = 0  # the one that does not wait for the others; no thread has this number
        self._under_way: dict[Path, Future[None]] = {}
        self._for_room: OrderedDict[object, frozenset[Path]] = OrderedDict()  # those who wait, as they came, and what they bring
        self._for_memory: OrderedDict[object, frozenset[Path]] = OrderedDict()
        for path in sorted(folder.rglob("*")):  # What a process before this one has left goes first.
            if path.is_file():
                self._add(path, path.stat().st_size)

    # --- for the window ---

    def hold(self, path: Path, files: Iterable[Path]) -> Held:
        """`path`, for somebody who needs `files`: those that are there, and those that will come."""
        held, each, thread = Held(path), tuple(files), threading.get_ident()
        if not each:
            return held  # Whoever needs nothing has no hand: nothing would ever take an empty one away in time.
        with self._changed:
            self._hands.setdefault(thread, Counter()).update(each)
            held._use = _Use(thread, each, self._ended)
        return held

    def get(self, path: Path, *works: Work) -> Path:
        """A file. When it is not there, the last of `works` writes it, from what those before it write: once for all who ask
        meanwhile."""
        held, first = self.hold(path, [path]), next(iter(works[0].files))
        while True:
            with self._changed:
                if self._is_there(path):
                    return held
                others = self._under_way.get(first)
                if others is None:
                    mine = self._under_way[first] = Future()
                    break
            try:
                with self._waits(frozenset([first])):
                    others.result()
            except FileNotFoundError:
                pass  # There is no such object. This request may know a newer place.
            finally:
                del others  # The error has this frame, and would have itself through it.
        try:
            self._do(works)
            mine.set_result(None)
        except BaseException as error:
            mine.set_exception(error)
            raise
        finally:
            with self._changed:
                del self._under_way[first]
            del mine
        return held

    def again(self, paths: Sequence[Path], make: Callable[[], Sequence[bytes]], memory: int) -> list[bytes]:
        """Small files that can be made again at any time: what they hold, or what `make` gives, which is kept if there is room now."""
        needed = self.hold(self._folder, paths)
        with self._changed:
            there = all([self._is_there(path) for path in paths])
        if there:
            made = [path.read_bytes() for path in paths]
        else:
            with self.memory(memory):
                made = list(make())
            contents = dict(zip(paths, made, strict=True))
            self._if_there_is_room({path: len(content) for path, content in contents.items()},
                                   lambda path, target: target.write_bytes(contents[path]))
        del needed
        return made

    def take(self, files: Mapping[Path, Path]) -> None:
        """Files that this container has written, by the places that they get here. Those that find no room now are fetched when somebody
        asks for them."""
        self._if_there_is_room({path: own.stat().st_size for path, own in files.items()}, lambda path, target: files[path].replace(target))

    def forget(self, folder: Path) -> None:
        """Delete what is in a folder of this one, also what somebody still needs: whose it was does not exist any more."""
        with self._changed:
            for path in [path for path in self._there if path.is_relative_to(folder)]:
                self._size -= self._there.pop(path)
            delete_folder(folder)
            self._move()

    @contextlib.contextmanager
    def memory(self, taken: int) -> Iterator[None]:
        """Meanwhile so many bytes of memory are taken. Who has them does not ask for a file: whoever has room for that one may be
        waiting for memory."""
        def fits() -> bool:
            if self._memory and self._memory + taken > AT_ONCE:
                return False
            self._memory += taken
            return True

        self._wait(self._for_memory, frozenset(), fits)
        try:
            yield
        finally:
            with self._changed:
                self._memory -= taken
                self._move()

    # --- how files come and go ---

    def _do(self, works: Sequence[Work]) -> None:
        """Write what is not there. All the room for it is taken at once, so that nobody has some and waits for more."""
        paths = frozenset(path for work in works for path in work.files)
        absent: list[dict[Path, int]] = []
        needed: list[Held] = []

        def fits() -> bool:
            absent[:] = [{path: size for path, size in work.files.items() if not self._is_there(path)} for work in works]
            if not self._take_room(absent, paths):
                return False
            needed.append(self.hold(self._folder, paths))
            return True

        def write(number: int, targets: Mapping[Path, Path]) -> None:
            taken = works[number].memory
            with self.memory(taken() if callable(taken) else taken):
                works[number].write(targets)

        with self._waits(paths):
            self._wait(self._for_room, paths, fits)
        self._write(absent, write)

    def _if_there_is_room(self, sizes: dict[Path, int], write: Callable[[Path, Path], object]) -> None:
        """Write files for which nobody waits."""
        with self._changed:
            room = self._take_room([sizes], frozenset(sizes), beyond=False)
        if room:
            self._write([sizes], lambda _, targets: [write(path, target) for path, target in targets.items()])

    def _write(self, files: Sequence[dict[Path, int]], write: Callable[[int, Mapping[Path, Path]], object]) -> None:
        """Write files, whose room has been taken, one group after the other. Those of a group are there all at once or not at all."""
        targets: dict[Path, Path] = {}
        try:
            for number, sizes in enumerate(files):
                if not sizes:
                    continue
                # A name of its own for each: another process that has the same folder may write the same file at the same time.
                targets = {path: path.with_name(f"{path.name}.{secrets.token_hex(8)}.partial") for path in sizes}
                with self._changed:  # Nobody takes a new folder for one in which nothing is left.
                    for target in targets.values():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.touch()
                write(number, targets)
                with self._changed:
                    for path, target in targets.items():
                        os.utime(target, (SAME_TIME, SAME_TIME))  # The same whenever it comes: a preview is found by that of its image.
                        target.replace(path)
                        self._coming -= sizes[path]
                        self._add(path, sizes.pop(path))
        finally:
            with self._changed:
                self._coming -= sum(size for sizes in files for size in sizes.values())  # of what has not come
                for target in targets.values():
                    target.unlink(missing_ok=True)
                    self._tidy(target.parent)
                self._move()

    @contextlib.contextmanager
    def _waits(self, paths: frozenset[Path]) -> Iterator[None]:
        with self._changed:
            self._waiting[threading.get_ident()] = paths
        try:
            yield
        finally:
            with self._changed:
                del self._waiting[threading.get_ident()]

    def _wait(self, line: OrderedDict[object, frozenset[Path]], paths: frozenset[Path], fits: Callable[[], bool]) -> None:
        """Until `fits`, and after all who came before."""
        me, begun, swept = object(), time.monotonic(), False
        with self._changed:
            line[me] = paths
        try:
            while True:
                with self._changed:
                    turn = self._turn(line) is me
                    if turn and fits():
                        self._moved = time.monotonic()
                        return
                    still = time.monotonic() - max(begun, self._moved)
                    if still > WAIT:
                        raise StorageError("no_room")
                    self._changed.wait(0.02 if turn else 1)  # That a file is not needed any more is not announced.
                if still > 1 and not swept:
                    gc.collect()  # An error that is over may still have a path, in a circle with itself.
                    swept = True
        finally:
            with self._changed:  # To give up is no progress: whoever else has waited as long hears it at once, not after another wait.
                del line[me]
                self._changed.notify_all()

    # The rest is called with the lock.

    def _move(self) -> None:
        """Somebody has ended: whoever waits looks again."""
        self._moved = time.monotonic()
        self._changed.notify_all()

    def _settle(self) -> None:
        """Forget what is not needed any more. It was in use until now."""
        while self._ended:
            thread, files = self._ended.popleft()
            hand = self._hands[thread]
            hand.subtract(files)
            for path in files:
                if not hand[path]:
                    del hand[path]
                if path in self._there:
                    self._there.move_to_end(path)
            if not hand:
                del self._hands[thread]

    def _turn(self, line: Mapping[object, frozenset[Path]]) -> object:
        """Whose turn it is among those who wait for memory, or for room for the `paths` that they bring. First comes what somebody waits
        for who has files already, since the others would wait for him, and he for them; and of all these the one who goes on."""
        self._settle()
        waited = {thread: self._waiting.get(thread, frozenset()) for thread in self._with_files()}
        for wanted in (waited.get(self._goes_on, frozenset()), frozenset().union(*waited.values())):
            for one, paths in line.items():
                if not paths.isdisjoint(wanted):
                    return one
        return next(iter(line))

    def _with_files(self) -> set[int]:
        """The threads that have files, and not only wait for some."""
        return {thread for thread, hand in self._hands.items() if any(path in self._there for path in hand)}

    def _who_waits(self, paths: frozenset[Path]) -> set[int]:
        """Of these, the ones that wait for one of `paths`."""
        return {thread for thread in self._with_files() if not paths.isdisjoint(self._waiting.get(thread, ()))}

    def _goes_beyond(self, paths: frozenset[Path]) -> bool:
        """Whether these are for the one who does not wait for the others. There is one when nothing ends by itself any more: nothing is
        being fetched, made or drawn, and whoever has a file waits for another one."""
        having = self._with_files()
        if self._goes_on not in having:
            stand_still = not self._coming and not self._memory and having <= self._waiting.keys()
            self._goes_on = min(self._who_waits(paths), default=0) if stand_still else 0
        return self._goes_on in self._who_waits(paths)

    def _add(self, path: Path, size: int) -> None:
        self._size += size - self._there.pop(path, 0)
        self._there[path] = size

    def _is_there(self, path: Path) -> bool:
        if path not in self._there:
            return False
        if not path.is_file():  # Another process has deleted it.
            self._size -= self._there.pop(path)
            return False
        return True

    def _take_room(self, files: Sequence[Mapping[Path, int]], paths: frozenset[Path], beyond: bool = True) -> bool:
        """Takes room for `files`, and deletes for them what nobody needs. Where that is not enough, it does nothing and says no.
        `paths` are these files, and those of them that are there already. What nobody makes room for goes `beyond` the limit."""
        self._settle()
        used = {path for hand in self._hands.values() for path in hand if path in self._there}
        size = self._coming + sum(sum(sizes.values()) for sizes in files)
        together = size + sum(self._there[path] for path in used.union(path for path in paths if path in self._there))
        alone = not self._coming and self._with_files() <= self._who_waits(paths)
        if together > self.most and not (beyond and (alone or self._goes_beyond(paths))):
            return False
        if self._size + size > self.most:
            for path in [path for path in self._there if path not in used and path not in paths]:
                self._size -= self._there.pop(path)
                path.unlink(missing_ok=True)
                self._tidy(path.parent)
                if self._size + size <= self.most:
                    break
        self._coming = size
        return True

    def _tidy(self, folder: Path) -> None:
        """Delete a folder in which nothing is left, and those above it."""
        with contextlib.suppress(OSError):
            while folder != self._folder:
                folder.rmdir()
                folder = folder.parent
