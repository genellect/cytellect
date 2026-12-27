"""What only the Web service uses stays out of the PC and Docker versions: they start without it, and no address is shown."""

import subprocess
import sys

import pytest
from conftest import DEVELOPER_SERVICES
from cytellect_api import cli
from cytellect_api.config import Settings
from cytellect_api.db import Store
from cytellect_worker import main as worker

ADDRESS = "postgresql+psycopg://cytellect:a-password@db.invalid/cytellect"

START = """
import os
import sys
from pathlib import Path

import cytellect_api.cli, cytellect_api.desktop, cytellect_api.local, cytellect_api.local_worker, cytellect_api.packaged
import cytellect_worker.child, cytellect_worker.main
from cytellect_api.app import create_app
from cytellect_api.config import Settings
from cytellect_api.db import jobs

store = create_app(Settings(Path(sys.argv[1]))).state.store
store.claim()
store.rows(jobs)
assert store.engine.dialect.name == "sqlite"

# The command itself, up to where the server starts.
import uvicorn
uvicorn.run = lambda *_arguments, **_options: print("served")
os.environ["CYTELLECT_DATA_DIR"], sys.argv[1:] = sys.argv[1], ["serve"]
cytellect_api.cli.main()
print(*(name for name in sys.modules if name == "cytellect_api.cloud" or name.startswith(("cytellect_api.cloud.", "psycopg", "boto"))))
"""


def test_the_pc_version_does_not_load_the_web_services_code(tmp_path):
    ended = subprocess.run([sys.executable, "-c", START, str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert (ended.returncode, ended.stdout.split()) == (0, ["served"]), ended.stdout + ended.stderr


def test_the_address_of_the_database_is_read_from_the_environment_and_not_shown(tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CYTELLECT_DATABASE_URL", ADDRESS)
    settings = Settings.from_env()
    assert settings.database_url == ADDRESS
    assert "a-password" not in repr(settings) and "database_url" not in repr(settings)
    monkeypatch.delenv("CYTELLECT_DATABASE_URL")
    assert Settings.from_env().database_url != ADDRESS


def test_the_database_of_a_developer_does_not_reach_the_tests():
    """A worker that a test starts reads the environment, and cleans up in the database that it names."""
    assert all(DEVELOPER_SERVICES.fullmatch(name) for name in ("CYTELLECT_DATABASE_URL", "CYTELLECT_DATABASE_DIRECT_URL",
                                                               "CYTELLECT_OBJECT_ENDPOINT", "CYTELLECT_OBJECT_SECRET_ACCESS_KEY"))
    assert not DEVELOPER_SERVICES.fullmatch("CYTELLECT_TEST_DATABASE_URL")


def test_the_migration_of_the_pc_version_does_not_pass_over_the_web_services_database(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CYTELLECT_DATABASE_URL", ADDRESS)
    monkeypatch.setattr("sys.argv", ["cytellect", "migrate"])
    with pytest.raises(SystemExit) as ended:
        cli.main()
    shown = capsys.readouterr()
    assert ended.value.code == 2 and "cytellect cloud migrate" in shown.err and "a-password" not in shown.out + shown.err


def test_the_worker_does_not_start_on_the_web_services_database(tmp_path, monkeypatch, capsys):
    """It would write the address, with the password, to the file of each job."""
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CYTELLECT_DATABASE_URL", ADDRESS)
    monkeypatch.setattr("sys.argv", ["cytellect-worker", "--once"])
    with pytest.raises(SystemExit) as ended:
        worker.main()
    shown = capsys.readouterr()
    assert ended.value.code == 2 and "CYTELLECT_DATABASE_URL" in shown.err and "a-password" not in shown.out + shown.err


def test_the_store_opens_the_database_that_the_settings_name(tmp_path, monkeypatch):
    asked = {}
    monkeypatch.setattr(Store, "__init__", lambda self, root, **options: asked.update(root=root, **options))
    Store.open(Settings(tmp_path, workspace_retention_mode="manual", database_url=ADDRESS))
    assert asked == {"root": tmp_path, "workspace_retention_mode": "manual", "database_url": ADDRESS}
