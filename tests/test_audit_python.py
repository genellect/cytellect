"""An advisory is left out of pip-audit only while its exception still holds (scripts/audit_python.py)."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit_python as audit  # noqa: E402

ENTRY = {"package": "pillow", "version": "13.0.0", "advisory": "CVE-2026-137940", "unused": "ImageMath",
         "expires": "2027-01-22", "reason": "no fixed release"}
IN_TIME = dt.date(2027, 1, 22)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "app.py").write_text("from PIL import Image\n", encoding="utf-8")
    (tmp_path / "uv.lock").write_text('[[package]]\nname = "Pillow"\nversion = "13.0.0"\n', encoding="utf-8")
    register(tmp_path, ENTRY)
    monkeypatch.setattr(audit.importlib.metadata, "distributions", lambda: [])
    calls: list[list[str]] = []
    monkeypatch.setattr(audit.subprocess, "run", lambda command: calls.append(command) or SimpleNamespace(returncode=0))
    return SimpleNamespace(path=tmp_path, calls=calls)


def register(root: Path, *entries: dict) -> None:
    (root / audit.REGISTRY).write_text(json.dumps({"schema": 1, "exceptions": list(entries)}), encoding="utf-8")


def ignored(repo, today=IN_TIME) -> list[str]:
    assert audit.main(["--local"], repo.path, today) == 0
    command = repo.calls[-1]
    assert command[:2] == ["pip-audit", "--local"]
    return command[2:]


def test_only_the_excepted_advisory_is_left_out_through_its_last_day(repo):
    assert ignored(repo) == ["--ignore-vuln", "CVE-2026-137940"]


def test_it_stops_applying_after_its_last_day(repo, capsys):
    assert ignored(repo, dt.date(2027, 1, 23)) == []
    assert "expired after 2027-01-22" in capsys.readouterr().out


def test_it_stops_applying_when_the_locked_version_changes(repo):
    (repo.path / "uv.lock").write_text('[[package]]\nname = "pillow"\nversion = "13.0.1"\n', encoding="utf-8")
    assert ignored(repo) == []


def test_it_stops_applying_once_this_repository_uses_the_feature(repo, capsys):
    (repo.path / "services" / "app.py").write_text("from PIL import ImageMath\n", encoding="utf-8")
    assert ignored(repo) == []
    assert "services/app.py" in capsys.readouterr().out


def test_it_stops_applying_once_another_installed_package_uses_the_feature(repo, monkeypatch, tmp_path_factory):
    site = tmp_path_factory.mktemp("site")
    (site / "other.py").write_text("import PIL.ImageMath\n", encoding="utf-8")

    def distribution(name):
        return SimpleNamespace(metadata={"Name": name}, files=[Path("other.py")], locate_file=lambda file: site / file)
    # The excepted package itself names its own feature.
    monkeypatch.setattr(audit.importlib.metadata, "distributions", lambda: [distribution("pillow")])
    assert ignored(repo) == ["--ignore-vuln", "CVE-2026-137940"]
    monkeypatch.setattr(audit.importlib.metadata, "distributions", lambda: [distribution("other")])
    assert ignored(repo) == []


def test_a_package_without_a_file_list_may_use_the_feature(repo, monkeypatch):
    unknown = SimpleNamespace(metadata={"Name": "other"}, files=None)
    monkeypatch.setattr(audit.importlib.metadata, "distributions", lambda: [unknown])
    assert ignored(repo) == []


def test_the_last_day_is_at_most_31_days_away(repo):
    assert ignored(repo, dt.date(2026, 12, 22)) == ["--ignore-vuln", "CVE-2026-137940"]
    assert ignored(repo, dt.date(2026, 12, 21)) == []


def test_every_folder_with_shipped_python_is_searched():
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*.py"], capture_output=True, text=True, check=True).stdout.split()
    assert {path.split("/")[0] for path in tracked} - {"tests"} <= set(audit.SOURCES)


@pytest.mark.parametrize("change", [{"advisory": "*"}, {"unused": "PIL.*"}, {"unused": "x"}, {"expires": "later"}, {"reason": " "}],
                         ids=["advisory", "pattern", "too-short", "date", "reason"])
def test_an_unclear_exception_fails_the_audit(repo, change):
    register(repo.path, {**ENTRY, **change})
    assert audit.main(["--local"], repo.path, IN_TIME) == 1
    assert repo.calls == []


def test_the_result_of_pip_audit_stands(repo, monkeypatch):
    monkeypatch.setattr(audit.subprocess, "run", lambda command: SimpleNamespace(returncode=1))
    assert audit.main(["--local"], repo.path, IN_TIME) == 1


def test_the_recorded_exceptions_are_readable_and_their_features_unused():
    for entry in audit.read(ROOT):
        assert audit.users(ROOT, entry["unused"], entry["package"]) == [], entry["advisory"]
