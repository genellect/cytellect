"""The Defender scan of built Windows artifacts reports and never blocks (scripts/scan_windows_artifacts.py)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scan_windows_artifacts as defender  # noqa: E402

MPCMDRUN = r"C:\Defender\MpCmdRun.exe"
EICAR_FOUND = "Threat                  : Virus:DOS/EICAR_Test_File\nResources               : 1 total\n"


@pytest.fixture(autouse=True)
def harmless_canary(monkeypatch):
    # Never write the real test file from the suite: Windows developers and runners have Defender.
    monkeypatch.setattr(defender, "EICAR", b"canary")


def fake(artifact=(0, ""), canary=(2, EICAR_FOUND), exclusions="", calls=None):
    def runner(argv, timeout):
        if calls is not None:
            calls.append(argv)
        if argv[0] == "powershell.exe":
            command = argv[-1]
            if "ExclusionPath" in command and command.startswith("("):
                return 0, exclusions
            if "AntivirusSignatureVersion" in command:
                return 0, "1.441.0.0\n"
            return 0, ""
        if argv[1] == "-SignatureUpdate":
            return 0, ""
        return canary if Path(argv[5]).name == defender.CANARY_NAME else artifact
    return runner


def artifact(tmp_path, name="Cytellect-Setup-1.0.0.exe"):
    path = tmp_path / name
    path.write_bytes(b"MZ" + b"\0" * 64)
    return str(path)


def test_a_proven_clean_scan_has_no_warning(tmp_path):
    receipt = defender.scan([artifact(tmp_path)], lift_exclusions=False, runner=fake(), mpcmdrun=MPCMDRUN, platform="win32")
    assert receipt["status"] == "clean" and receipt["detection_proven"] is True
    assert receipt["signature_update"] == "updated" and receipt["signature_version"] == "1.441.0.0"
    assert [(f["name"], f["result"]) for f in receipt["files"]] == [("Cytellect-Setup-1.0.0.exe", "clean")]
    assert defender.report(receipt) == []


def test_a_detection_is_a_named_warning(tmp_path):
    found = (2, "Threat                  : Trojan:Win32/Example!ml\n")
    receipt = defender.scan([artifact(tmp_path)], lift_exclusions=False, runner=fake(artifact=found), mpcmdrun=MPCMDRUN,
                            platform="win32")
    assert receipt["status"] == "threats" and receipt["files"][0]["threats"] == ["Trojan:Win32/Example!ml"]
    [message] = defender.report(receipt)
    assert "Cytellect-Setup-1.0.0.exe: Trojan:Win32/Example!ml" in message and "report-only" in message


def test_a_scanner_that_misses_the_test_file_proves_nothing(tmp_path):
    receipt = defender.scan([artifact(tmp_path)], lift_exclusions=False, runner=fake(canary=(0, "")), mpcmdrun=MPCMDRUN,
                            platform="win32")
    assert receipt["status"] == "unverified" and "proves nothing" in defender.report(receipt)[0]


def test_the_canary_is_written_outside_the_artifact_directory(tmp_path, monkeypatch):
    scratch = tmp_path / "runner-temp"
    scratch.mkdir()
    release = tmp_path / "release"
    release.mkdir()
    monkeypatch.setenv("RUNNER_TEMP", str(scratch))
    seen: list[str] = []
    runner = fake()

    def recording(argv, timeout):
        if argv[0] != "powershell.exe" and argv[1] == "-Scan":
            seen.append(argv[5])
        return runner(argv, timeout)

    defender.scan([artifact(release)], lift_exclusions=False, runner=recording, mpcmdrun=MPCMDRUN, platform="win32")
    assert Path(seen[0]).parent.parent == scratch and not list(release.glob("defender-canary-*"))
    assert not list(scratch.glob("defender-canary-*")), "the canary directory is removed"


def test_scan_errors_missing_files_and_other_platforms_are_reported(tmp_path):
    failed = defender.scan([artifact(tmp_path)], lift_exclusions=False, runner=fake(artifact=(-2147024894, "")),
                           mpcmdrun=MPCMDRUN, platform="win32")
    assert failed["status"] == "error" and "exit -2147024894" in defender.report(failed)[0]
    missing = defender.scan([str(tmp_path / "absent.msix")], lift_exclusions=False, platform="win32")
    assert missing["status"] == "error" and missing["missing"] == ["absent.msix"]
    linux = defender.scan([artifact(tmp_path)], lift_exclusions=False, platform="linux")
    assert linux["status"] == "unavailable" and "not Windows" in defender.report(linux)[0]


def test_only_the_exclusions_that_cover_an_artifact_are_lifted():
    exclusions = "D:\\\nC:\\Tools\nN/A: Must be an administrator to view exclusions\n"
    paths, _ = defender.covering_exclusions([r"D:\a\_temp\installer\Cytellect-Setup-1.0.0.exe"],
                                            fake(exclusions=exclusions))
    assert paths == ["D:\\"]
    calls: list[list[str]] = []
    assert defender.lift(["D:\\", "C:\\it's"], [], fake(calls=calls))
    assert calls[-1][-1] == "Remove-MpPreference -ExclusionPath 'D:\\','C:\\it''s'"


def test_exclusions_are_lifted_only_when_asked(tmp_path, monkeypatch):
    calls: list[list[str]] = []
    target = artifact(tmp_path)
    monkeypatch.setattr(defender, "covering_exclusions", lambda targets, runner: (["D:\\"], []))
    defender.scan([target], lift_exclusions=False, runner=fake(calls=calls), mpcmdrun=MPCMDRUN, platform="win32")
    assert not any("Remove-MpPreference" in call[-1] for call in calls)
    receipt = defender.scan([target], lift_exclusions=True, runner=fake(calls=calls), mpcmdrun=MPCMDRUN, platform="win32")
    assert receipt["exclusions_lifted"] == ["D:\\"]


def test_the_command_always_exits_zero_and_keeps_paths_out_of_the_receipt(tmp_path):
    output = tmp_path / "receipt.json"
    result = subprocess.run([sys.executable, str(ROOT / "scripts/scan_windows_artifacts.py"), artifact(tmp_path),
                             str(tmp_path / "absent.zip"), "--output", str(output)],
                            capture_output=True, text=True, env={**os.environ, "GITHUB_ACTIONS": "true"})
    assert result.returncode == 0 and "::warning title=Defender scan::" in result.stdout
    receipt = json.loads(output.read_text(encoding="utf-8"))
    assert receipt["status"] == "error" and str(tmp_path) not in output.read_text(encoding="utf-8")


def test_the_source_does_not_carry_the_test_file_in_clear():
    assert b"EICAR-STANDARD" not in (ROOT / "scripts/scan_windows_artifacts.py").read_bytes()


def test_release_and_package_workflows_scan_without_blocking():
    for workflow, needle in (("windows-msix.yml", "$env:CYTELLECT_MSIX"),
                             ("local-release.yml", "$env:CYTELLECT_RELEASE_INSTALLER")):
        text = (ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8")
        step = text[text.index("scripts/scan_windows_artifacts.py") - 600:text.index("scripts/scan_windows_artifacts.py") + 300]
        assert "continue-on-error: true" in step and needle in step and "--lift-runner-exclusions" in step


def test_a_spent_time_budget_ends_commands_so_the_receipt_is_still_written(monkeypatch):
    monkeypatch.setattr(defender, "DEADLINE", defender.time.monotonic() - 1)
    assert defender.run([sys.executable, "-c", "pass"], 60) == (-1, "time budget exhausted")


def test_the_workflow_budgets_end_before_the_step_timeouts():
    import re
    for workflow in ("windows-msix.yml", "local-release.yml"):
        text = (ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8")
        step = text[text.index("Microsoft Defender (report-only)"):text.index("scripts/scan_windows_artifacts.py") + 400]
        timeout = int(re.search(r"timeout-minutes: (\d+)", step).group(1))
        budget = float(re.search(r"--budget-minutes (\d+)", step).group(1))
        assert budget <= timeout - 3
