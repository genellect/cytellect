"""Content identifiers for the scientific code, independent of a mutable Git checkout."""

import hashlib
import importlib.metadata
import os
import platform
import re
from functools import cache
from pathlib import Path


@cache
def _source_files() -> dict[str, str]:
    """The code of this process, which does not change while it runs."""
    import cytellect_analysis
    import cytellect_api

    import cytellect_worker

    files = {}
    for module in (cytellect_analysis, cytellect_api, cytellect_worker):
        source_file = module.__file__
        if source_file is None:
            raise RuntimeError("source_identity_unavailable")
        directory = Path(source_file).parent
        for path in sorted(directory.rglob("*.py")):
            key = module.__name__ + "/" + path.relative_to(directory).as_posix()
            files[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def software_identity():
    files = dict(_source_files())
    aggregate = hashlib.sha256(
        "".join(k + ":" + v + "\n" for k, v in sorted(files.items())).encode()
    ).hexdigest()
    revision: str | None = os.environ.get("CYTELLECT_CODE_REVISION", "")
    if not revision or not re.fullmatch(r"[a-f0-9]{40}", revision):
        revision = None
    return {
        "version": importlib.metadata.version("cytellect"),
        "git_commit": revision,
        "source_sha256": aggregate,
        "source_files": files,
        "python": platform.python_version(),
        "platform": platform.system(),
    }
