"""A dependency audit fails CI only for a change to the dependencies (scripts/dependency_audit_gate.py)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dependency_audit_gate as gate  # noqa: E402

PASS = [sys.executable, "-c", "pass"]
FAIL = [sys.executable, "-c", "import sys; sys.exit(1)"]


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    (tmp_path / "uv.lock").write_text("a\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def commit(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "commit", "-q", "-am", "change")


def test_a_passing_audit_passes(repo):
    assert gate.main(["--base", "", "--paths", "uv.lock", "--", *PASS]) == 0


def test_a_new_advisory_does_not_fail_a_change_that_left_the_dependencies_alone(repo, capsys, monkeypatch):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "app.py", "x = 2\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert gate.main(["--base", base, "--paths", "uv.lock", "pyproject.toml", "--", *FAIL]) == 0
    assert "::warning title=Dependency audit::" in capsys.readouterr().out


def test_a_change_to_the_dependencies_still_fails(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "uv.lock", "b\n")
    assert gate.main(["--base", base, "--paths", "uv.lock", "pyproject.toml", "--", *FAIL]) == 1


@pytest.mark.parametrize("base", ["", "0" * 40, "f" * 40, "not-a-sha"], ids=["none", "new-branch", "unknown", "malformed"])
def test_without_a_usable_base_the_audit_result_stands(repo, base):
    assert gate.main(["--base", base, "--paths", "uv.lock", "--", *FAIL]) == 1


def test_the_ci_step_eases_only_pull_requests_so_main_still_holds_the_releases():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    step = workflow[workflow.index("Audit Python dependencies and emit CycloneDX SBOM"):]
    step = step[:step.index("- name: Retain successful Python dependency SBOM")]
    # Without a base (push to main, manual runs) the audit result stands and a failure holds the releases.
    assert "BASE: ${{ github.event.pull_request.base.sha }}\n" in step
    assert ('scripts/dependency_audit_gate.py --base "$BASE" --paths uv.lock pyproject.toml -- uv run python scripts/audit_python.py'
            in step)
