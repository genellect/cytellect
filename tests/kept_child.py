"""The worker of a test file with one analysis child for all its jobs, as the product keeps one (AnalysisSession): a child of its own
for every job starts Python and imports the analysis each time, which takes longer than a small job itself.

Importing both names is all that a file needs. Every job still runs in a child process with its own folder, lease and status; a
job of another workspace, and one that failed, get a new child. The child of a single job is tested in test_analysis_sessions.py."""
import pytest
from cytellect_worker import main
from cytellect_worker.supervision import AnalysisSession

_kept: list[AnalysisSession] = []


@pytest.fixture(scope="module", autouse=True)
def kept_child():
    session = AnalysisSession()
    _kept.append(session)
    yield
    _kept.remove(session)
    session.stop()


def process_one(store, settings):
    return main.process_one(store, settings, _kept[-1] if _kept else None)
