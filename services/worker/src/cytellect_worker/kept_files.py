"""One file under two names: what a result takes over from an earlier one is not written to the disk again.

A comparison of a thousand images takes over all their outlines, and a figure drawn again repeats the values it shows. A
saved file is never written to, and is gone from the disk when its last name is."""
import filecmp
import os
import shutil
from pathlib import Path


def keep_file(source: Path, destination: Path) -> None:
    """`source` as it is, as `destination`: a second name, or a copy where the disk has no such names."""
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def share_unchanged(earlier: Path, output: Path) -> None:
    """Keeps each file of `output` that is the same, byte for byte, in the earlier result as that result's file."""
    for path in list(output.iterdir()):
        source = earlier / path.name
        if path.is_symlink() or source.is_symlink() or not path.is_file() or not source.is_file():
            continue
        if not filecmp.cmp(source, path, shallow=False):
            continue
        spare = path.with_name(f"{path.name}.same")
        try:
            os.link(source, spare)
        except OSError:
            return  # The disk has no second names: the files stay as they were written.
        os.replace(spare, path)
