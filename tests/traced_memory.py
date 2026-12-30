"""``start_tracing()``: ``tracemalloc.start()`` for a test of how much memory something takes.

Python keeps every name in one table of the whole process. When it is full, the next new name, whoever has it, makes the table
anew: 7.7 MB at once behind a few hundred thousand names, as in a shard of the suite. Counted within a test, that looks as if a
plane lay in memory twice. So the table is made anew before the counting begins, and has room for all that the test does."""
import itertools
import sys
import tracemalloc

_fresh = (f"a name of no use {number}" for number in itertools.count())
_made_at: int | None = None  # how many names there were when the table was made anew here


def _names_stay() -> bool:
    """Whether a name that nobody uses keeps its place, as in Python 3.12.3. In 3.13 and 3.14 it does not."""
    before = sys.getunicodeinternedsize()
    sys.intern(next(_fresh))
    return sys.getunicodeinternedsize() > before


def start_tracing() -> None:
    global _made_at
    # A new table has room for at least as many names again. Where names stay, their number tells how much of that is left.
    if _made_at is None or not _names_stay() or sys.getunicodeinternedsize() > 1.5 * _made_at:
        tracemalloc.start()
        try:
            for _ in range(10_000):
                before = tracemalloc.get_traced_memory()[0]
                for name in itertools.islice(_fresh, 1000):
                    sys.intern(name)
                if tracemalloc.get_traced_memory()[0] - before > 200_000:  # a thousand names alone take less than half of it
                    break
            else:
                raise AssertionError("Python did not make its table of names anew")
        finally:
            tracemalloc.stop()
        _made_at = sys.getunicodeinternedsize()
    tracemalloc.start()
