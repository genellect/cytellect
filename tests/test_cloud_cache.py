"""What a container of the Web service holds of its files (cytellect_api/cloud/cache.py): two limits that nothing passes, and files that
stay as long as somebody needs them. The files hold zeros and numbers; no storage is needed. How much memory the works take that are
counted here is measured in test_cloud_compression.py, test_stored_arrays.py and test_preview_display.py."""

import contextlib
import gc
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from types import SimpleNamespace

import numpy as np
import pytest
from cytellect_api.cloud import cache as module
from cytellect_api.cloud.cache import Cache, Held, Work
from cytellect_api.cloud.objects import StorageError


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "cache"


def there(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


def size(folder):
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


@contextlib.contextmanager
def highest(cache, folder):
    """The most that all files in the folder took at any moment, and the memory that was counted. A thread looks all the time, as often
    as it gets a turn; the test looks itself (`look`) at the moments that have to be seen."""
    most, ended = SimpleNamespace(files=0, memory=0), threading.Event()

    def look():
        with cache._changed:  # Nothing comes or goes while the files are looked at one after the other.
            most.files, most.memory = max(most.files, size(folder)), max(most.memory, cache._memory)

    def all_the_time():
        while not ended.wait(0.001):
            look()

    most.look, watcher = look, threading.Thread(target=all_the_time)
    watcher.start()
    try:
        yield most
    finally:
        ended.set()
        watcher.join(60)


def until(holds):
    """Waits for what another thread does, however slow the computer is."""
    end = time.monotonic() + 100
    while not holds():
        assert time.monotonic() < end
        time.sleep(0.001)


def idle(cache):
    """Nothing is taken any more, and nobody waits."""
    with cache._changed:
        cache._settle()
    return (cache._coming, cache._memory, cache._hands, len(cache._for_room), len(cache._for_memory), cache._under_way) == (0, 0, {}, 0, 0, {})


def file(path, length, memory=0, then=lambda: None):
    """One file with so many bytes."""
    def write(targets):
        targets[path].write_bytes(path.name[:1].encode() * length)
        then()
    return Work({path: length}, memory, write)


class Image:
    """An original with four colours, and the arrays that are made of it together."""

    def __init__(self, folder, number, then=lambda: None, made=lambda: None):
        self.original, self.arrays = folder / str(number) / "original", [folder / str(number) / f"colour{colour}" for colour in range(4)]
        self.fetched = self.made = 0
        self.then, self.all_there = then, made
        self.works = Work({self.original: 40_000}, 20_000, self.fetch), Work(dict.fromkeys(self.arrays, 10_000), 120_000, self.make)

    def fetch(self, targets):
        self.then()
        self.fetched += 1
        targets[self.original].write_bytes(bytes(40_000))

    def make(self, targets):
        assert self.original.read_bytes() == bytes(40_000)
        self.made += 1
        for path, target in targets.items():
            target.write_bytes(path.name[-1].encode() * 10_000)
        self.all_there()


# The limits

@pytest.mark.parametrize("most", [80_000, 100_000, 330_000])
def test_a_workspace_is_opened_within_the_limits(folder, monkeypatch, most):
    """Every colour of every image is asked for at the same moment, and a picture is drawn of each. All together is five times as much as
    there is room for in the largest of these folders. The smallest holds one image, and what is made of it."""
    monkeypatch.setattr(module, "AT_ONCE", 200_000)
    cache, images, all_asked, asked = Cache(folder, most), 20, threading.Event(), []

    def wait():
        assert all_asked.wait(100)

    def hold(*arguments, held=cache.hold):
        """An image stays from here on for whoever has asked. A thread that has only begun may be the last to come."""
        kept = held(*arguments)
        if arguments[0] != cache._folder:  # As a work holds all that it writes.
            asked.append(str(kept))  # Not `kept`: whoever has that needs the file.
        if len(asked) == 4 * images:
            all_asked.set()
        return kept

    monkeypatch.setattr(cache, "hold", hold)

    def picture(image, colour):
        path = cache.get(image.arrays[colour], *image.works)
        with cache.memory(60_000):
            assert path.read_bytes() == str(colour).encode() * 10_000
            time.sleep(0.002)
            assert path.is_file()  # As long as it is needed.

    with highest(cache, folder) as taken, ThreadPoolExecutor(4 * images) as threads:
        space = [Image(folder, number, wait, taken.look) for number in range(images)]
        for done in [threads.submit(picture, image, colour) for image in space for colour in range(4)]:
            done.result(100)
    assert 80_000 <= taken.files <= most and 120_000 <= taken.memory <= 200_000
    assert [image.fetched for image in space] == [image.made for image in space] == [1] * images  # For all four colours.
    assert idle(cache) and size(folder) == cache._size <= most


def test_what_is_larger_than_a_limit_comes_alone_and_in_its_turn(folder, monkeypatch):
    """Small files do not pass it, or it would never come."""
    monkeypatch.setattr(module, "AT_ONCE", 1000)
    for limit in ("room", "memory"):
        cache, order, together = Cache(folder / limit, 1000 if limit == "room" else 10**6), [], set()

        def work(name, much, begun=lambda: None):
            path = cache._folder / name

            def write(targets):
                order.append(name)
                together.add(name)
                begun()
                time.sleep(0.05)
                seen.append(sorted(together))
                together.discard(name)
                targets[path].write_bytes(bytes(much if limit == "room" else 1))
            return path, Work({path: much if limit == "room" else 1}, much if limit == "memory" else 0, write)

        seen, go, line = [], threading.Event(), cache._for_room if limit == "room" else cache._for_memory
        with ThreadPoolExecutor(5) as threads:
            answers = [threads.submit(cache.get, *work("a", 400, lambda: go.wait(100)))]
            for number, (name, much) in enumerate((("large", 5000), ("b", 400), ("c", 400), ("larger", 9000))):
                until(lambda: len(line) == number and order)
                answers.append(threads.submit(cache.get, *work(name, much)))
            until(lambda: len(line) == 4)
            go.set()
            # Whoever has a file lets it go.
            for number in range(5):
                assert answers[number].result(100).is_file()
                answers[number] = None
        assert order[0] == "a" and order[1] == "large" and order[-1] == "larger" and {*order[2:4]} == {"b", "c"}
        assert ["large"] in seen and ["larger"] in seen and not [names for names in seen if len(names) > 1 and {"large", "larger"} & {*names}]
        assert idle(cache)


THREADS = """
import sys, threading
import numpy as np
from cytellect_api.cloud.cache import give_memory_back

def taken():
    return int(next(line for line in open("/proc/self/status") if line.startswith("VmRSS")).split()[1]) // 1024

def work():
    for size in (3, 9, 20) * 4:
        np.ones(size * 2**20, np.uint8).sum()
    together.wait(60)

give_memory_back()
together, before = threading.Barrier(9), taken()
threads = [threading.Thread(target=work) for _ in range(8)]
[thread.start() for thread in threads]
together.wait(60)
print(taken() - before)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="of the C library of the container")
def test_the_memory_of_large_arrays_is_not_kept_by_the_threads_that_had_them():
    """What is counted would be less than what is taken. In a process of its own, since this holds from then on."""
    ended = subprocess.run([sys.executable, "-c", THREADS], capture_output=True, text=True, timeout=120)
    assert ended.returncode == 0 and int(ended.stdout) < 15, ended.stdout + ended.stderr


def test_whoever_does_not_get_a_turn_is_told_that_the_service_is_busy(folder, monkeypatch):
    monkeypatch.setattr(module, "WAIT", 0.2)
    cache = Cache(folder, 1000)
    kept = cache.get(folder / "a", file(folder / "a", 900))
    with ThreadPoolExecutor(3) as threads:
        answers = [threads.submit(cache.get, folder / name, file(folder / name, 200)) for name in "bcd"]
        for answer in answers:
            with pytest.raises(StorageError, match="^no_room$"):
                answer.result(100)
    with cache.memory(module.AT_ONCE), pytest.raises(StorageError, match="^no_room$"), cache.memory(1):
        pass
    assert there(folder) == ["a"] and kept.read_bytes() == b"a" * 900
    del kept, answers, answer
    assert idle(cache) and cache.get(folder / "b", file(folder / "b", 200)).is_file()


def test_nobody_is_told_so_as_long_as_others_have_their_turn(folder, monkeypatch):
    """However long the line is. The clock is that of the test: on a slow computer a thread may get no turn for a second."""
    now = [0.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(module, "AT_ONCE", 100)
    cache = Cache(folder, 1000)

    def take(_number):
        with cache.memory(60):  # One after the other.
            now[0] += module.WAIT * 0.9

    with ThreadPoolExecutor(30) as threads:
        with cache.memory(60):
            taken = [threads.submit(take, number) for number in range(30)]
            until(lambda: len(cache._for_memory) == 30)
        for one in taken:
            one.result(100)
    assert now[0] > 26 * module.WAIT and idle(cache)


def test_in_a_standstill_all_who_have_waited_long_enough_are_told_at_once(folder, monkeypatch):
    """That one of them gives up does not let the others wait anew. The clock stands still after the wait."""
    now = [0.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    cache = Cache(folder, 1000)

    def take():
        with cache.memory(1):
            pass

    with ThreadPoolExecutor(5) as threads:
        with cache.memory(module.AT_ONCE):
            answers = [threads.submit(take) for _ in range(5)]
            until(lambda: len(cache._for_memory) == 5)
            now[0] += module.WAIT * 1.1
            for answer in answers:
                with pytest.raises(StorageError, match="^no_room$"):
                    answer.result(30)
    del answers, answer
    assert idle(cache)


def test_whoever_asks_for_a_folder_without_files_leaves_nothing(folder):
    """As an export of a result does that has none in the folder, twice in one request."""
    cache = Cache(folder, 1000)
    first, second = cache.hold(folder, []), cache.hold(folder, [])
    assert first == second == folder
    del first, second
    assert idle(cache) and cache.get(folder / "a", file(folder / "a", 200)).is_file()


def test_several_files_that_are_needed_together_come_even_if_they_are_larger_together(folder):
    cache, paths = Cache(folder, 1000), [folder / name for name in "abc"]
    needed = cache.hold(folder, paths)
    for path in paths:
        cache.get(path, file(path, 600))
    assert [(needed / path.name).read_bytes() for path in paths] == [path.name.encode() * 600 for path in paths]
    del needed
    assert cache.get(folder / "d", file(folder / "d", 600)).is_file() and there(folder) == ["d"]


def test_whoever_has_a_file_and_needs_another_does_not_wait_for_those_who_wait_for_him(folder):
    """Each of many keeps his files while he asks for the next one, and all of these files together do not fit. When all of them stand
    still, one goes on beyond the limit until he is ready, and only one."""
    cache, names = Cache(folder, 1000), "abcdefghijklmnop"

    def walk(start):
        path = None
        for step in range(24):
            name = names[(start * 5 + step) % len(names)]  # Of one size each, and "a" needs more than others leave as long as they wait.
            path = cache.get(folder / name, file(folder / name, 800 if name == "a" else 100 + 10 * (ord(name) % 7)))
            assert path.read_bytes()[:1] == name.encode()

    with ThreadPoolExecutor(12) as threads:
        for done in [threads.submit(walk, start) for start in range(12)]:
            done.result(100)
    # Where the last to end was the one who went beyond, whoever comes next makes the room again.
    assert idle(cache) and cache.get(folder / "next", file(folder / "next", 10)).is_file() and size(folder) <= 1000

    # Another one brings the file, who came last and has nothing himself.
    kept = cache.get(folder / "large", file(folder / "large", 600))
    with ThreadPoolExecutor(3) as threads:
        first = threads.submit(cache.get, folder / "first", file(folder / "first", 480))
        until(lambda: len(cache._for_room) == 1)
        brings = threads.submit(lambda: cache.get(folder / "wanted", file(folder / "wanted", 300)).is_file())
        until(lambda: len(cache._for_room) == 2)
        assert not first.done() and not brings.done()
        assert cache.get(folder / "wanted", file(folder / "wanted", 300)).is_file() and brings.result(100)
        assert kept.is_file() and not first.done()
        del kept
        assert first.result(100).is_file()


def test_only_one_goes_on_beyond_the_limit(folder):
    """Three have a file each, and nobody finds room for his second one. The one who goes on brings his third one, too."""
    cache, together = Cache(folder, 1000), threading.Barrier(3)

    def three(name):
        needed = []
        for number in range(3):
            needed.append(cache.get(folder / f"{name}{number}", file(folder / f"{name}{number}", 300)))
            taken.look()
            if number == 0:
                together.wait(100)
        return all(path.is_file() for path in needed)

    with highest(cache, folder) as taken, ThreadPoolExecutor(3) as threads:
        assert list(threads.map(three, "abc")) == [True] * 3
    assert 1000 < taken.files <= 1500 and idle(cache) and size(folder) <= 1000


def test_nobody_goes_beyond_the_limit_as_long_as_somebody_will_end(folder, monkeypatch):
    cache, looked = Cache(folder, 1000), []
    working, take_room = cache.get(folder / "a", file(folder / "a", 600)), cache._take_room
    monkeypatch.setattr(cache, "_take_room", lambda files, paths, *rest: looked.append(sorted(path.name for path in paths)) or take_room(files, paths, *rest))

    def two():
        needed = [cache.get(folder / name, file(folder / name, 300)) for name in "bc"]
        return [path.is_file() for path in needed]

    with ThreadPoolExecutor(1) as threads:
        asked = threads.submit(two)
        until(lambda: looked.count(["c"]) == 5)  # Four times there was no room.
        assert there(folder) == ["a", "b"] and working.is_file() and not asked.done()
        del working
        assert asked.result(100) == [True, True] and there(folder) == ["b", "c"]


# How long a file stays

def test_a_file_stays_as_long_as_somebody_has_its_path_or_one_that_was_made_of_it(folder):
    cache = Cache(folder, 1000)
    path = cache.get(folder / "x/a", file(folder / "x/a", 500))
    assert isinstance(path, Held) and path == folder / "x/a" and hash(path) == hash(folder / "x/a")
    for made in (lambda path: path, lambda path: path.parent, lambda path: path.parent / "a", lambda path: path.with_name("b"), lambda path: path.resolve(),
                 lambda path: next(path.parent.iterdir()), lambda path: [path.parent][0].parent):
        other = made(cache.get(folder / "x/a", file(folder / "x/a", 500)))
        path = None
        for name in ("b", "c", "d"):  # Two of three have room beside it.
            cache.get(folder / name, file(folder / name, 400))
        assert there(folder) == ["d", "x/a"], other
        del other
        for name in ("b", "c", "d"):
            cache.get(folder / name, file(folder / name, 400))
        assert there(folder) == ["c", "d"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows deletes no file that a program has open; the containers run Linux")
def test_a_program_that_has_a_file_open_can_go_on_reading_it(folder):
    cache = Cache(folder, 1000)
    with cache.get(folder / "x/a", file(folder / "x/a", 500)).open("rb") as opened:
        for name in ("b", "c", "d"):
            cache.get(folder / name, file(folder / name, 400))
        assert there(folder) == ["c", "d"] and opened.read() == b"a" * 500


def test_a_file_stays_as_long_as_an_array_is_read_through_it(folder):
    """What such an array shows is the memory of the file."""
    cache, path = Cache(folder, 1000), folder / "a.npy"
    values = np.arange(100, dtype=np.uint32)
    array = np.load(cache.get(path, Work({path: 528}, 0, lambda targets: np.save(targets[path].open("wb"), values))), mmap_mode="r")
    part = array[50:]
    for left in ("array", "part"):
        cache.get(folder / "b", file(folder / "b", 400))
        with ThreadPoolExecutor(1) as threads:
            threads.submit(cache.get, folder / "c", file(folder / "c", 400)).result(100)
        assert there(folder) == ["a.npy", "c"] and part.sum() == values[50:].sum(), left
        array = None
    part = None
    cache.get(folder / "b", file(folder / "b", 600))
    assert there(folder) == ["b"]


def test_the_files_that_were_not_used_for_the_longest_time_make_room(folder):
    cache = Cache(folder, 1000)
    first, second, third = [cache.get(folder / name, file(folder / name, 300)) for name in "abc"]
    del second, third
    cache.get(folder / "b", file(folder / "b", 300))  # Asked for again.
    del first  # In use until now.
    cache.get(folder / "d", file(folder / "d", 300))
    assert there(folder) == ["a", "b", "d"]
    cache.get(folder / "e", file(folder / "e", 600))
    assert there(folder) == ["d", "e"]


def test_an_error_leaves_nothing_and_is_told_to_all_who_waited_for_the_same_file(folder):
    cache, begun, fail = Cache(folder, 1000), threading.Event(), threading.Event()
    path = folder / "x/y/a"

    def broken(targets):
        targets[path].write_bytes(b"half")
        begun.set()
        assert fail.wait(100)
        raise StorageError("SlowDown")

    def ask(work):
        with pytest.raises(StorageError, match="^SlowDown$"):
            cache.get(path, work)

    gc.collect()
    gc.disable()  # Nothing is left that only a search for circles would find.
    try:
        with ThreadPoolExecutor(4) as threads:
            answers = [threads.submit(ask, Work({path: 500}, 10, broken))]
            assert begun.wait(100)
            answers += [threads.submit(ask, file(path, 500)) for _ in range(3)]
            until(lambda: len(cache._waiting) == 3)
            fail.set()
            for answer in answers:
                answer.result(100)
        assert idle(cache) and list(folder.iterdir()) == []
    finally:
        gc.enable()
    # Another time it comes.
    assert cache.get(path, file(path, 500)).read_bytes() == b"a" * 500


def test_whoever_waited_for_a_file_at_an_old_place_brings_it_from_the_one_he_knows(folder):
    cache, begun, go, path = Cache(folder, 1000), threading.Event(), threading.Event(), folder / "a"

    def nothing_there(_targets):
        begun.set()
        assert go.wait(100)
        raise FileNotFoundError("stored_file_missing")

    with ThreadPoolExecutor(2) as threads:
        old = threads.submit(cache.get, path, Work({path: 500}, 0, nothing_there))
        assert begun.wait(100)
        new = threads.submit(cache.get, path, file(path, 500))
        until(lambda: len(cache._waiting) == 1)
        go.set()
        with pytest.raises(FileNotFoundError):
            old.result(100)
        assert new.result(100).read_bytes() == b"a" * 500


def test_a_path_that_an_old_error_still_has_does_not_block_the_folder(folder, monkeypatch):
    clock = count()
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: next(clock) / 2))  # Each look comes half a second later.
    cache = Cache(folder, 1000)

    def leaves_it_in_a_circle():
        circle = []
        circle += [circle, cache.get(folder / "a", file(folder / "a", 900))]

    gc.collect()
    gc.disable()
    try:
        with ThreadPoolExecutor(1) as threads:
            threads.submit(leaves_it_in_a_circle).result(100)
        assert cache.get(folder / "b", file(folder / "b", 900)).is_file()
    finally:
        gc.enable()


def test_only_what_is_not_there_is_written(folder):
    cache, image = Cache(folder, 10**6), Image(folder, 1)
    cache.get(image.original, image.works[0])
    cache.get(image.arrays[2], *image.works)
    assert (image.fetched, image.made) == (1, 1)
    image.original.unlink()  # Of what is there, nothing else is asked for.
    cache.get(image.arrays[0], *image.works)
    assert (image.fetched, image.made) == (1, 1)
    image.arrays[1].unlink()
    image.arrays[3].write_bytes(b"untouched")
    cache.get(image.arrays[1], *image.works)
    assert (image.fetched, image.made) == (2, 2) and image.arrays[3].read_bytes() == b"untouched"


@pytest.mark.parametrize("most", [60_000, 100_000], ids=["larger than the limit", "with another file"])
def test_an_original_that_is_there_stays_until_its_arrays_are_made(folder, most):
    cache, image = Cache(folder, most), Image(folder, 1)
    cache.get(image.original, image.works[0])
    if most == 100_000:
        cache.get(folder / "b", file(folder / "b", 40_000))
    assert cache.get(image.arrays[0], *image.works).read_bytes() == b"0" * 10_000 and image.fetched == 1
    assert there(folder) == ["1/colour0", "1/colour1", "1/colour2", "1/colour3", "1/original"]


def test_folders_without_a_file_are_deleted(folder):
    cache = Cache(folder, 1000)
    for number in range(20):
        cache.get(folder / f"{number}/fields/previews/a", file(folder / f"{number}/fields/previews/a", 900))
    assert [path.relative_to(folder).as_posix() for path in sorted(folder.rglob("*"))] == ["19", "19/fields", "19/fields/previews", "19/fields/previews/a"]


def test_what_a_stopped_process_left_goes_first(folder):
    (folder / "x").mkdir(parents=True)
    (folder / "x/a").write_bytes(bytes(500))
    (folder / "x/b.0123.partial").write_bytes(bytes(400))
    cache = Cache(folder, 1000)
    cache.get(folder / "c", file(folder / "c", 100))
    assert there(folder) == ["c", "x/a", "x/b.0123.partial"]
    cache.get(folder / "d", file(folder / "d", 900))
    assert there(folder) == ["c", "d"] and not (folder / "x").exists()


# What can be made again

def test_a_picture_is_kept_when_there_is_room_and_drawn_again_when_there_was_none(folder):
    cache, drawn, paths = Cache(folder, 1000), [], [folder / "previews/k.json", folder / "previews/k.png"]

    def draw():
        drawn.append(cache._memory)
        return b"{}", b"picture" * 10

    for _ in range(2):
        assert cache.again(paths, draw, 77) == [b"{}", b"picture" * 10]
    assert drawn == [77] and size(folder) == cache._size == 72
    # Nobody waits for the room of a picture.
    needed = cache.get(folder / "a", file(folder / "a", 950))
    for _ in range(2):
        assert cache.again(paths, draw, 77) == [b"{}", b"picture" * 10]
    assert drawn == [77] * 3 and there(folder) == ["a"]
    del needed
    assert cache.again(paths, draw, 77) == [b"{}", b"picture" * 10] and there(folder) == ["previews/k.json", "previews/k.png"] and idle(cache)
    # One that is larger than the whole folder is never kept.
    small = Cache(folder.with_name("small"), 71)
    assert small.again([small._folder / "k.json", small._folder / "k.png"], draw, 77) == [b"{}", b"picture" * 10] and there(small._folder) == []


# What comes and goes without being asked for

def test_files_that_were_written_here_are_moved_into_the_folder_when_there_is_room(folder, tmp_path):
    cache, own = Cache(folder, 1000), tmp_path / "own"
    own.mkdir()

    def written(**sizes):
        for name, length in sizes.items():
            (own / name).write_bytes(name.encode() * length)
        return {folder / "f" / name: own / name for name in sizes}

    cache.take(written(a=300, b=400))
    assert there(folder) == ["f/a", "f/b"] and list(own.iterdir()) == [] and size(folder) == cache._size == 700
    # The same time for all, however they came, and one that a file in a ZIP can have.
    cache.get(folder / "c", file(folder / "c", 10))
    assert {path.stat().st_mtime for path in folder.rglob("*") if path.is_file()} == {module.SAME_TIME} and time.gmtime(module.SAME_TIME).tm_year == 1980
    needed = cache.get(folder / "f/a", Work({folder / "f/a": 300}, 0, None))
    cache.take(written(d=800))  # Nobody waits for that.
    assert there(folder) == ["c", "f/a", "f/b"] and (own / "d").is_file() and needed.read_bytes() == b"a" * 300
    del needed
    cache.take(written(d=800))
    assert there(folder) == ["f/d"] and idle(cache)


def test_a_folder_is_deleted_with_what_somebody_needs_and_what_is_coming(folder):
    cache, begun, go = Cache(folder, 1000), threading.Event(), threading.Event()
    needed = cache.get(folder / "w1/x/a", file(folder / "w1/x/a", 300))
    cache.get(folder / "w10/a", file(folder / "w10/a", 300))

    def write(targets):
        begun.set()
        assert go.wait(100)
        targets[folder / "w1/b"].write_bytes(bytes(300))

    with ThreadPoolExecutor(1) as threads:
        asked = threads.submit(cache.get, folder / "w1/b", Work({folder / "w1/b": 300}, 0, write))
        assert begun.wait(100)
        cache.forget(folder / "w1")
        go.set()
        with pytest.raises(FileNotFoundError):
            asked.result(100)
        del asked
    cache.forget(folder / "w2")
    assert there(folder) == ["w10/a"] and [path.name for path in folder.iterdir()] == ["w10"] and cache._size == 300
    del needed
    assert idle(cache) and cache.get(folder / "b", file(folder / "b", 700)).is_file() and there(folder) == ["b", "w10/a"]
