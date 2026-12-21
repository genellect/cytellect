"""The dependency cooldown stays on, and every exception carries an advisory (scripts/check_dependency_cooldown.py)."""
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_dependency_cooldown import REGISTRY, CooldownError, check, pnpm_settings  # noqa: E402

TODAY = dt.date(2026, 12, 21)
NPM = {"ecosystem": "npm", "package": "@scope/pkg", "version": "1.2.4", "advisory": "GHSA-c2qf-rxjj-qqgw",
       "remove_after": "2027-01-04", "reason": "Fixes a remote code execution in the dev server."}
PYPI = {"ecosystem": "pypi", "package": "Some_Package", "exclude_newer": "2026-12-21T00:00:00Z",
        "advisory": "CVE-2026-12345", "remove_after": "2027-01-04", "reason": "Fixes a path traversal."}


def repo(tmp_path: Path, *, excludes: str = "", uv_extra: str = "", exceptions: list | None = None,
         age: str = "4320", span: str = '"3 days"') -> Path:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "pnpm-workspace.yaml").write_text(
        f"packages:\n  - apps/*\nminimumReleaseAge: {age}\n{excludes}", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "x"\n\n[tool.uv]\nexclude-newer = {span}\n{uv_extra}', encoding="utf-8")
    (tmp_path / REGISTRY).write_text(json.dumps({"schema": 1, "exceptions": exceptions or []}), encoding="utf-8")
    return tmp_path


def test_repository_keeps_the_cooldown_with_registered_exceptions_only(tmp_path):
    for name in ("pnpm-workspace.yaml", "pyproject.toml", REGISTRY):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    check(tmp_path, TODAY)
    assert 'exclude-newer-span = "P3D"' in (ROOT / "uv.lock").read_text(encoding="utf-8")


def test_registered_security_exceptions_pass(tmp_path):
    root = repo(tmp_path, excludes="minimumReleaseAgeExclude:\n  - '@scope/pkg@1.2.4'  # GHSA\n",
                uv_extra='exclude-newer-package = { some-package = "2026-12-21T00:00:00Z" }\n', exceptions=[NPM, PYPI])
    assert check(root, TODAY) == []


def test_an_exception_past_its_removal_date_is_reported_not_failed(tmp_path):
    root = repo(tmp_path, excludes="minimumReleaseAgeExclude:\n- '@scope/pkg@1.2.4'\n", exceptions=[NPM])
    notices = check(root, dt.date(2027, 1, 5))
    assert len(notices) == 1 and "GHSA-c2qf-rxjj-qqgw" in notices[0]


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"excludes": "minimumReleaseAgeExclude:\n  - left-pad@1.3.0\n"}, "does not list with an advisory"),
    ({"exceptions": [NPM]}, "does not except"),
    ({"excludes": "minimumReleaseAgeExclude:\n  - next@^16.0.0\n"}, "exact name@version"),
    ({"excludes": "minimumReleaseAgeExclude:\n  - '@types/*'\n"}, "exact name@version"),
    ({"excludes": "minimumReleaseAgeExclude: ['next@16.0.0']\n"}, "block list"),
    ({"uv_extra": 'exclude-newer-package = { some-package = "2026-12-21T00:00:00Z" }\n'}, "does not list with an advisory"),
    ({"uv_extra": 'exclude-newer-package = { some-package = "2026-12-22T00:00:00Z" }\n', "exceptions": [PYPI]},
     "records 2026-12-21"),
    ({"exceptions": [PYPI]}, "does not except"),
    ({"age": "1440"}, "must be 4320"),
    ({"age": "0"}, "must be 4320"),
    ({"span": '"1 day"'}, "must be '3 days'"),
    ({"excludes": "minimumReleaseAgeExclude:\n  - '@scope/pkg@1.2.4'\n",
      "exceptions": [{**NPM, "advisory": "see issue 12"}]}, "GHSA-, CVE- or PYSEC-"),
    ({"excludes": "minimumReleaseAgeExclude:\n  - '@scope/pkg@1.2.4'\n",
      "exceptions": [{**NPM, "reason": " "}]}, "reason"),
    ({"excludes": "minimumReleaseAgeExclude:\n  - '@scope/pkg@1.2.4'\n",
      "exceptions": [{k: v for k, v in NPM.items() if k != "remove_after"}]}, "fields must be exactly"),
], ids=["unregistered-npm", "unapplied-npm", "range", "pattern", "flow-list", "unregistered-pypi", "pypi-date",
        "unapplied-pypi", "pnpm-shortened", "pnpm-off", "uv-shortened", "no-advisory", "no-reason", "no-removal-date"])
def test_unregistered_or_weakened_exceptions_fail(tmp_path, kwargs, message):
    with pytest.raises(CooldownError, match=message.replace("*", r"\*").replace("^", r"\^")):
        check(repo(tmp_path, **kwargs), TODAY)


def test_a_missing_cooldown_fails(tmp_path):
    root = repo(tmp_path)
    (root / "pnpm-workspace.yaml").write_text("packages:\n  - apps/*\n", encoding="utf-8")
    with pytest.raises(CooldownError, match="found None"):
        check(root, TODAY)


def test_pnpm_settings_read_the_block_list_up_to_the_next_key():
    text = "minimumReleaseAge: 4320 # 3 days\nminimumReleaseAgeExclude:\n  # fix\n  - \"a@1.0.0\"\n\n  - b@2.0.0-rc.1\nother: 1\n"
    assert pnpm_settings(text) == (4320, ["a@1.0.0", "b@2.0.0-rc.1"])


def test_the_weekly_scan_fails_on_an_expired_exception_and_pull_requests_do_not(tmp_path):
    import subprocess

    root = repo(tmp_path, excludes="minimumReleaseAgeExclude:\n  - '@scope/pkg@1.2.4'\n", exceptions=[NPM])
    script = [sys.executable, str(ROOT / "scripts/check_dependency_cooldown.py"), "--repo", str(root), "--today", "2027-01-05"]
    pull_request = subprocess.run(script, capture_output=True, text=True, env={**os.environ, "GITHUB_ACTIONS": "true"})
    assert pull_request.returncode == 0 and "::notice title=Dependency cooldown exception::" in pull_request.stdout
    weekly = subprocess.run([*script, "--fail-on-expired"], capture_output=True, text=True, env={**os.environ, "GITHUB_ACTIONS": "true"})
    assert weekly.returncode == 1 and "::error title=Dependency cooldown exception::" in weekly.stdout
    assert "past their removal date" in weekly.stderr
    workflow = (ROOT / ".github/workflows/dependency-scan.yml").read_text(encoding="utf-8")
    assert "python3 scripts/check_dependency_cooldown.py --fail-on-expired" in workflow


@pytest.mark.parametrize(("name", "text"), [
    ("pnpm-workspace.yaml", "packages:\n  - apps/*\nminimumReleaseAge: 4320\n'minimumReleaseAgeExclude':\n  - evil@1.0.0\n"),
    ("pnpm-workspace.yaml", "packages:\n  - apps/*\nminimumReleaseAge: 4320\nminimumReleaseAgeExclude :\n  - evil@1.0.0\n"),
    (".npmrc", "minimum-release-age=0\n"),
    ("package.json", '{"pnpm": {"minimumReleaseAgeExclude": ["evil@1.0.0"]}}'),
], ids=["quoted-key", "spaced-key", "npmrc", "package-json"])
def test_cooldown_settings_outside_the_checked_form_fail(tmp_path, name, text):
    root = repo(tmp_path)
    (root / name).write_text(text, encoding="utf-8")
    with pytest.raises(CooldownError):
        check(root, TODAY)
