"""One file under two names: what a result takes over from an earlier one is not written to the disk again.

A comparison of a thousand images takes over all their outlines, and a figure drawn again repeats the values it shows. A
saved file is never written to, and is gone from the disk when its last name is."""
import filecmp
import os
from contextlib import suppress
from pathlib import Path

from cytellect_analysis.held_files import replace_file
from cytellect_analysis.steps import copy_file


def keep_file(source: Path, destination: Path) -> None:
    """`source` as it is, as `destination`: a second name, or a copy where the disk has no such names."""
    try:
        os.link(source, destination)
    except OSError:
        copy_file(source, destination)


def share_unchanged(files, result_dir: str, output: Path) -> None:
    """Keeps each file of `output` that is the same, byte for byte, in the earlier result `result_dir` as that result's
    file (`files`: the Store's)."""
    for path in list(output.iterdir()):
        if path.is_symlink() or not path.is_file() or not files.has(result_dir, path.name):
            continue
        source = files.get(result_dir, path.name)
        if not filecmp.cmp(source, path, shallow=False):
            continue
        spare = path.with_name(f"{path.name}.same")
        try:
            os.link(source, spare)
        except OSError:
            return  # The disk has no second names: the files stay as they were written.
        try:
            replace_file(spare, path)
        except PermissionError:
            with suppress(OSError):
                spare.unlink()  # Another program goes on holding the file, which stays as it was written.
