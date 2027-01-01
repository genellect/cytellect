"""The switch between the faster ways to calculate, which are in use, and the earlier ones."""
import sys

import cytellect_worker.main as worker
import pytest
from cytellect_analysis import options
from cytellect_api.app import create_app
from cytellect_api.config import Settings


@pytest.mark.parametrize(("value", "names"), [
    (None, set(options.PATHS)), ("", set(options.PATHS)), (",", set()), (" , ", set()),
    ("measurement", {"measurement"}),
    (" measurement , corrections,", {"measurement", "corrections"}),
    ("measurement,engine-start,corrections", set(options.PATHS)),
])
def test_the_names_in_the_variable_are_in_use(value, names, monkeypatch):
    monkeypatch.delenv("CYTELLECT_FAST_PATHS", raising=False)
    if value is not None:
        monkeypatch.setenv("CYTELLECT_FAST_PATHS", value)
    assert options.enabled() == names
    assert {name for name in options.PATHS if options.fast(name)} == names


def test_a_misspelt_name_is_an_error_not_the_earlier_way(monkeypatch):
    with pytest.raises(ValueError, match="fast_path_unknown"):
        options.fast("measurements")
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "measurement,engine_start")
    with pytest.raises(ValueError, match="fast_path_unknown"):
        options.fast("measurement")


def test_a_misspelt_name_stops_the_start(tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "mesurement")
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(ValueError, match="fast_path_unknown"):
        create_app(Settings(tmp_path / "data", "http://localhost:3000", False))
    monkeypatch.setattr(sys, "argv", ["cytellect-worker", "--once"])
    with pytest.raises(ValueError, match="fast_path_unknown"):
        worker.main()
    assert not (tmp_path / "data").exists()
