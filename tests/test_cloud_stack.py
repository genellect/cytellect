"""The Web service on this computer for the browser tests (scripts/cloud_stack.py)."""
import importlib.util
from pathlib import Path

import pytest
from cytellect_api.cloud import job_queue
from cytellect_api.db import Store
from fake_containers import do, job, workspace
from test_cloud_job_queue import reading


@pytest.fixture
def cloud_stack():
    pytest.importorskip("boto3")
    spec = importlib.util.spec_from_file_location("cloud_stack", Path(__file__).resolve().parents[1] / "scripts/cloud_stack.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_chosen_images_are_read_however_many_analyses_wait(tmp_path, cloud_stack):
    """Nothing does the analyses there, unless it is asked for. All browser tests together ask for more than a hundred."""
    store, now, containers = Store(tmp_path, workspace_retention_mode="manual"), 1000.0, {"cpu": cloud_stack.PLACES, "gpu": 4}
    wid = workspace(store, "lab")
    waiting = [job(store, wid, float(index)) for index in range(500)]
    assert len(do(store, job_queue.claim, now, containers=containers)) == len(waiting)
    last = reading(store, workspace(store, "lab"), 600.0)
    assert [one.job for one in do(store, job_queue.claim, now, containers=containers)] == [last]
