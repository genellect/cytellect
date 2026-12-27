"""Windows refuses to replace a file while another program (a virus scanner, for example) has it open."""
import time
from pathlib import Path

WAITS = (0.1, 0.2, 0.4, 0.8)


def replace_file(source: Path, destination: Path) -> None:
    """`source` becomes `destination`; tried again after each wait while another program holds one of them."""
    for wait in WAITS:
        try:
            source.replace(destination)
            return
        except PermissionError:
            time.sleep(wait)
    source.replace(destination)
