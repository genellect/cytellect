import hashlib
import json
import sys
from pathlib import Path

import pytest
from cytellect_analysis import held_files, install_check
from cytellect_analysis.engine_diagnostics import current_policy


def test_failed_installation_check_removes_only_owned_attempt(tmp_path, monkeypatch):
    existing = tmp_path / "preserved.txt"
    existing.write_text("keep")

    def failure(image, detector, output, fiji, **kwargs):
        (kwargs["scratch_root"] / "partial.tif").write_bytes(b"generated incomplete output")
        raise RuntimeError("fiji_execution_failed")

    monkeypatch.setattr(install_check, "detect_nuclei", failure)
    with pytest.raises(RuntimeError, match="fiji_execution_failed"):
        install_check.verify_installation("unused", tmp_path)
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_text() == "keep"


def test_bundled_installation_image_matches_registered_public_draq_fixture():
    root = Path(__file__).resolve().parents[1]
    registered = json.loads((root / "fixtures/public/bbbc013/manifest.json").read_text())
    source = registered["images"][0]["channels"]["dapi"]
    assert registered["dataset"] == "BBBC013v1" and source["stain"] == "DRAQ (DNA)"
    assert hashlib.sha256(install_check.FIXTURE.read_bytes()).hexdigest() == source["sha256"]
    assert install_check.FIXTURE_PIXEL_SHA256 == source["pixel_sha256"]
    notice = json.loads(install_check.FIXTURE.with_name("NOTICE.json").read_text())
    assert notice["license"] == "CC-BY-3.0" and notice["sha256"] == source["sha256"]


def test_transient_check_failure_is_retained_when_one_retry_succeeds(tmp_path, monkeypatch):
    calls = []

    def verify(*args):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("fiji_timeout")
        return {"scope": "unit test of retry control flow only"}

    monkeypatch.setattr(install_check, "verify_installation", verify)
    monkeypatch.setattr(install_check.time, "sleep", lambda seconds: None)
    result = tmp_path / "check.json"
    report = install_check.run_check("unused", tmp_path / "scratch", result)
    assert report["status"] == "passed" and len(calls) == 2
    assert [attempt["status"] for attempt in report["attempts"]] == ["failed", "passed"]
    assert report["attempts"][0]["error_code"] == "fiji_timeout"
    assert report["maximum_seconds"] == 1320
    assert json.loads(result.read_text()) == report
    assert not list(tmp_path.glob("check-*.tmp"))


@pytest.mark.parametrize("code", ["installation_arithmetic_check_failed", "installation_pixels_changed",
                                  "windows_application_control_blocked", "installation_fixture_invalid"])
def test_permanent_check_errors_are_never_retried(tmp_path, monkeypatch, code):
    calls = []

    def failure(*args):
        calls.append(1)
        raise RuntimeError(code)

    monkeypatch.setattr(install_check, "verify_installation", failure)
    report = install_check.run_check("unused", tmp_path, tmp_path / "check.json")
    assert report["status"] == "failed" and report["error_code"] == code
    assert len(calls) == 1


def test_unknown_exception_text_never_enters_persistent_report(tmp_path, monkeypatch):
    private = "\\".join(("C:", "Users", "PrivateUser", "study-secret.tif user@example.test token=not-for-logs"))

    def failure(*args):
        raise RuntimeError(private)

    monkeypatch.setattr(install_check, "verify_installation", failure)
    path = tmp_path / "check.json"
    report = install_check.run_check("unused", tmp_path, path)
    assert report["error_code"] == "installation_check_failed"
    assert all(value not in path.read_text() for value in ("PrivateUser", "study-secret", "example.test", "not-for-logs"))


def test_corrupt_fixture_stops_before_engine_or_scratch_attempt(tmp_path, monkeypatch):
    fixture = tmp_path / "bad.tif"
    fixture.write_bytes(b"wrong bytes")
    monkeypatch.setattr(install_check, "FIXTURE", fixture)
    with pytest.raises(RuntimeError, match="installation_fixture_invalid"):
        install_check.verify_installation("unused", tmp_path / "scratch")
    assert not list((tmp_path / "scratch").iterdir())


@pytest.mark.parametrize("compile_seconds,execution_seconds", [(0, 300), (301, 300), (120, 1801), (True, 300)])
def test_invalid_check_budget_never_starts_or_writes_report(tmp_path, monkeypatch, compile_seconds,
                                                          execution_seconds):
    def unexpected(*args):
        raise AssertionError("engine must not start")

    monkeypatch.setattr(install_check, "verify_installation", unexpected)
    with pytest.raises(ValueError, match="installation_timeout_invalid"):
        install_check.run_check("unused", tmp_path, tmp_path / "report.json",
                                compile_seconds=compile_seconds, execution_seconds=execution_seconds)
    assert not (tmp_path / "report.json").exists()


def test_diagnostic_write_failure_does_not_replace_execution_error(tmp_path, monkeypatch):
    def failure(*args):
        raise RuntimeError("installation_fixture_invalid")

    def unavailable(*args):
        raise PermissionError("not retained")

    monkeypatch.setattr(install_check, "verify_installation", failure)
    monkeypatch.setattr(install_check, "_write_json", unavailable)
    report = install_check.run_check("unused", tmp_path, tmp_path / "report.json")
    assert report["error_code"] == "installation_fixture_invalid"
    assert report["report_error_code"] == "installation_report_write_failed"


def finished(argv, monkeypatch):
    """The exit code of a check whose engine passes after three recorded steps."""
    def passes(*args):
        for operation in ("compile_bridge", "run_engine", "cleanup_scratch"):
            current_policy().record({"operation": operation, "state": "passed"})
        return {"nuclei": 350}

    monkeypatch.setattr(install_check, "verify_installation", passes)
    monkeypatch.setattr(held_files, "WAITS", (0, 0))
    monkeypatch.setattr("sys.argv", ["install_check", "--fiji", "unused", *map(str, argv)])
    return install_check.main()


def test_a_missed_progress_text_does_not_fail_the_installation(tmp_path, monkeypatch):
    """The text is only shown; the report of the check itself is complete."""
    status = tmp_path / "missing" / "status.txt"
    argv = ["--scratch", tmp_path, "--result", tmp_path / "check.json", "--status-file", status]
    assert finished(argv, monkeypatch) == 0
    report = json.loads((tmp_path / "check.json").read_text())
    assert report["status"] == "passed" and "report_error_code" not in report
    assert len(report["attempts"][0]["events"]) == 3


@pytest.mark.parametrize(("refused", "code"), [
    ({1, 2}, 0),  # the first report, then it succeeds
    ({1, 2, 3, 4, 5, 6}, 0),  # the first two reports are lost; the last one holds everything
    ({5, 6, 7}, 2),  # the fifth and last report never arrives
])
def test_only_the_last_report_has_to_be_written(refused, code, tmp_path, monkeypatch, capsys):
    calls, replace = [], Path.replace

    def sometimes(self, target):
        calls.append(target)
        if len(calls) in refused:
            raise PermissionError(13, "in use")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", sometimes)
    argv = ["--scratch", tmp_path, "--result", tmp_path / "check.json", "--status-file", tmp_path / "status.txt"]
    assert finished(argv, monkeypatch) == code
    assert ("installation_report_write_failed" in capsys.readouterr().err) is (code == 2)
    if code == 0:
        report = json.loads((tmp_path / "check.json").read_text())
        assert report["status"] == "passed" and "report_error_code" not in report
    assert not list(tmp_path.glob("check-*.tmp"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file sharing")
def test_the_installer_reading_the_progress_text_does_not_fail_the_installation(tmp_path, monkeypatch):
    """Inno Setup opens the file for reading and lets others only read meanwhile (LoadStringFromFile)."""
    import ctypes
    from ctypes import wintypes

    status = tmp_path / "status.txt"
    status.write_text("check_analysis", encoding="ascii")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE]
    generic_read, share_read, open_existing = 0x80000000, 1, 3
    handle = kernel.CreateFileW(str(status), generic_read, share_read, None, open_existing, 0, None)
    assert handle not in (None, wintypes.HANDLE(-1).value)
    try:
        with pytest.raises(PermissionError):
            status.write_text("refused", encoding="ascii")
        argv = ["--scratch", tmp_path, "--result", tmp_path / "check.json", "--status-file", status]
        assert finished(argv, monkeypatch) == 0
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


@pytest.mark.parametrize("count", [0, 1, 2000])
def test_detection_outside_the_public_image_band_fails_the_check(tmp_path, monkeypatch, count):
    """A broken runtime that finds nothing (or far too much) in the registered public image is refused."""
    import numpy as np

    def detected(image, detector, output, fiji, **kwargs):
        labels = np.zeros(image.shape, dtype=np.int32)
        flat = labels.reshape(-1)
        flat[:count] = np.arange(1, count + 1)
        return labels, {"model_sha256": "m", "runtime_lock_sha256": "r", "bridge_sha256": "b"}

    monkeypatch.setattr(install_check, "detect_nuclei", detected)
    with pytest.raises(RuntimeError, match="installation_detection_check_failed"):
        install_check.verify_installation("unused", tmp_path)
