"""The saved result of a revision, for the endpoints that read one."""

from pathlib import Path

from fastapi import HTTPException


def require_result(store, rev) -> None:
    """409 while the analysis has no saved result; ValueError when it is recorded outside the data folder."""
    if rev["state"] != "succeeded" or not rev["result_dir"]:
        raise HTTPException(409, "analysis_not_ready")
    store.files.folder(rev["result_dir"], ())


def result_file(store, rev, *names: str) -> Path:
    """A file of the revision's saved result."""
    require_result(store, rev)
    return store.files.get(rev["result_dir"], *names)
