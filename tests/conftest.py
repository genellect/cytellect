"""Optional full-suite collection receipt; no diagnostics or parameter values. Watches every test's transactions and results."""

import functools
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import warnings
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

# A development environment's own cloud services (CONTRIBUTING.md, 外部サービス) stay out of the tests:
# CI has none, so a configured environment runs the same tests as CI. Tests that need one set it. The runtime stays out as
# well: the image of the Web service names its own.
DEVELOPER_SERVICES = re.compile(
    r"CYTELLECT_(CELLPOSE_REMOTE_\w+|MODAL_PROXY_\w+|PROPOSAL_URL|PROPOSAL_TOKEN|CLOUD_ACCOUNT_FILE|DATABASE_(DIRECT_)?URL"
    r"|OBJECT_\w+|ERROR_DSN"
    r"|RUNTIME|ENVIRONMENT)")


@pytest.fixture(autouse=True)
def _without_developer_services(monkeypatch):
    for name in [name for name in os.environ if DEVELOPER_SERVICES.fullmatch(name)]:
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _a_disk_with_room(monkeypatch):
    """The tests do not depend on what is free on this computer; those of a full disk make one (test_capacity.py)."""
    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(total=2**40, used=0, free=2**40))


@pytest.fixture(autouse=True)
def _the_log_of_the_service_ends_with_its_test(monkeypatch):
    """A command of the Web service that runs in the process of the tests takes over the log and the errors of it (cloud/logs.py)."""
    root = logging.getLogger()
    level = root.level
    for place, name in ((sys, "excepthook"), (sys, "unraisablehook"), (threading, "excepthook"), (warnings, "showwarning")):
        monkeypatch.setattr(place, name, getattr(place, name))
    yield
    if taken := [handler for handler in root.handlers if type(handler).__module__ == "cytellect_api.cloud.logs"]:
        root.setLevel(level)
        for handler in taken:
            root.removeHandler(handler)


# Every other writer waits for an open write transaction, so it touches the database only (docs/architecture.md, Database
# access). A test fails when the code it runs asks for a stored file (Store.files, Store.safe_path) or opens, makes, moves
# or deletes one meanwhile, publishes a draft or keeps it before its row is saved, or borrows a second connection while one
# is open. Finds are kept and reported after the test: raised on the spot, they would be lost in an endpoint's `except
# Exception`. Python's audit events of files, and how many of their arguments are paths:
FILE_EVENTS = {"open": 1, "os.mkdir": 1, "os.remove": 1, "os.rename": 2, "os.rmdir": 1, "os.scandir": 1,
               "os.listdir": 1, "shutil.rmtree": 1, "shutil.copyfile": 2}
_finds: list[str] = []


def _watch_transactions():
    """Installed once per pytest process; an audit hook cannot be taken back."""
    from cytellect_api import db
    from cytellect_api.files import Draft, LocalFiles
    from sqlalchemy import event
    from sqlalchemy.pool import Pool

    folders: dict[int, set[str]] = {}

    def found(what):
        frame, lines = sys._getframe(2), []
        while frame is not None:
            path = frame.f_code.co_filename
            if "cytellect_" in path or os.path.basename(path).startswith("test_"):
                lines.append(f"{os.path.basename(path)}:{frame.f_lineno}")
            frame = frame.f_back
        _finds.append(f"{what} at {' < '.join(lines[:6]) or 'an unknown place'}")

    def spelled(path):
        # One form for the several ways to write a path on Windows.
        return os.path.normcase(os.path.abspath(os.fsdecode(path))).removeprefix("\\\\?\\")

    def files(event_name, args, events=FILE_EVENTS, writing=db._WRITING):
        if event_name not in events or not writing.get():
            return
        roots = tuple(root for store in writing.get() for root in folders.get(store, ()))
        for path in args[:events[event_name]]:
            if isinstance(path, (str, bytes, os.PathLike)):
                name = spelled(path)
                if os.path.join(name, "").startswith(roots) and not os.path.basename(name).startswith("cytellect.sqlite"):
                    found(event_name)

    def connections(_connection, _record, borrowed):
        if any(not open_.closed and open_.engine.pool is borrowed._pool for open_ in db._OPEN.get().values()):
            found("a second connection")

    opened = db.Store.__init__

    @functools.wraps(opened)
    def init(self, root, *args, **kwargs):
        folders[id(self)] = {os.path.join(spelled(value), "") for value in (root, os.path.realpath(root))}
        opened(self, root, *args, **kwargs)

    def watched(what, method, writing):
        @functools.wraps(method)
        def call(self, *args, **kwargs):
            # What the window calls to answer has been found as the method that was asked.
            if writing(self) and sys._getframe(1).f_globals["__name__"] != LocalFiles.__module__:
                found(what)
            return method(self, *args, **kwargs)
        return call

    db.Store.__init__ = init
    db.Store.safe_path = watched("Store.safe_path", db.Store.safe_path, lambda store: store.writing())
    for name, method in list(vars(LocalFiles).items()):
        if not name.startswith("_"):
            setattr(LocalFiles, name, watched(f"Store.files.{name}", method, lambda files: files._store.writing()))
    for name in ("publish", "keep"):
        setattr(Draft, name, watched(f"Draft.{name}", getattr(Draft, name), lambda _draft: db._WRITING.get()))
    event.listen(Pool, "checkout", connections)
    sys.addaudithook(files)


# The Web service keeps of a result only the files that it knows, and a job of it fails with a file that it does not know
# (cytellect_api/cloud/outputs.py). A PC keeps the whole folder, so whoever adds a file would not hear of that before a job fails
# there: every result that a test publishes on a PC is looked at as the Web service would.
def _watch_results():
    from cytellect_api.cloud import outputs
    from cytellect_api.files import LocalFiles

    publish = LocalFiles.publish_run

    @functools.wraps(publish)
    def call(self, job, output):
        place = publish(self, job, output)
        try:
            outputs.kept_files(job["kind"], job.get("stage"), output)
        except Exception as refused:  # Reported after the test, as the finds above.
            known = outputs.KINDS.get(job.get("kind"))
            names = [path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_symlink() or not path.is_dir()]
            unknown = sorted(name for name in names if known and not re.fullmatch(f"{known.kept}|{known.left_out}", name))
            _results.append(" ".join([str(job.get("kind")), type(refused).__name__, str(refused), *unknown]))
        return place

    LocalFiles.publish_run = call


_results: list[str] = []


# Where CYTELLECT_TEST_DATABASE_URL is set, the tests run on PostgreSQL (postgres_store.py), without those marked `sqlite_only`
# and these modules, which are of the PC version or the public demo as a whole. They are skipped and not deselected: the same
# command then splits the suite into the same shards.
SQLITE_ONLY = re.compile(r"tests/test_(app_update|local|showcase_\w+)\.py")
if os.environ.get("CYTELLECT_TEST_DATABASE_URL"):
    import postgres_store

    @pytest.fixture(autouse=True)
    def _schemas_of_the_test_are_dropped(request):
        yield
        if folder := request.node.funcargs.get("tmp_path"):
            postgres_store.drop(folder.resolve())

    @pytest.fixture(autouse=True, scope="session")
    def _every_schema_is_dropped():
        yield
        postgres_store.remove_all()
else:
    postgres_store = None


def _report_finds():
    finds, results = sorted(set(_finds)), sorted(set(_results))
    _finds.clear()
    _results.clear()
    if finds:
        pytest.fail("In an open transaction (docs/architecture.md, Database access): " + "; ".join(finds), pytrace=False)
    if results:
        pytest.fail("A result that the Web service refuses (cytellect_api/cloud/outputs.py): " + "; ".join(results), pytrace=False)


@pytest.fixture(autouse=True)
def _transactions_stay_short():
    yield
    _report_finds()


@pytest.fixture(autouse=True, scope="session")
def _transactions_of_the_last_module_stay_short():
    yield
    _report_finds()


def pytest_addoption(parser):
    parser.addoption("--scientific-collection", metavar="PATH", default=None,
                     help="Write a collection receipt bound to this run's JUnit XML")
    parser.addoption("--shard", metavar="INDEX/COUNT", default=None,
                     help="Run one of COUNT deterministic shards of whole test modules "
                          "(CI; scripts/merge_test_shards.py rebuilds the full receipt)")


def _shard(value):
    match = re.fullmatch(r"([0-9]+)/([1-9][0-9]*)", value or "")
    if not match or int(match.group(1)) >= int(match.group(2)):
        raise pytest.UsageError("--shard must be INDEX/COUNT with 0 <= INDEX < COUNT")
    return int(match.group(1)), int(match.group(2))


def _module(item):
    return item.nodeid.split("::", 1)[0].replace("\\", "/")


WEIGHTS = Path(__file__).with_name("shard_weights.json")


def module_weights(counts):
    """Recorded seconds per module (scripts/merge_test_shards.py weights); new modules get the average per test."""
    try:
        recorded = json.loads(WEIGHTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        recorded = {}
    known = [module for module in counts if isinstance(recorded.get(module), (int, float))]
    per_test = sum(recorded[m] for m in known) / sum(counts[m] for m in known) if known else 1.0
    return {module: float(recorded[module]) if module in known else per_test * count for module, count in counts.items()}


def assign_modules(weights, shards):
    """Whole modules to shards, heaviest first onto the lightest shard; the same collection always splits the same way."""
    loads, assignment = [0.0] * shards, {}
    for module, weight in sorted(weights.items(), key=lambda entry: (-entry[1], entry[0])):
        target = min(range(shards), key=lambda index: (loads[index], index))
        assignment[module] = target
        loads[target] += weight
    return assignment


def pytest_configure(config):
    if postgres_store:
        postgres_store.install()
    _watch_transactions()
    _watch_results()
    if config.getoption("shard"):
        _shard(config.getoption("shard"))
    if config.getoption("scientific_collection"):
        config._cytellect_collection = {"collected": [], "deselected": [], "other_shards": [],
                                        "collection_errors": 0}


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    state = getattr(config, "_cytellect_collection", None)
    if state is not None:
        state["collected"] = list(items)
    if postgres_store:
        for item in items:
            if item.get_closest_marker("sqlite_only") or SQLITE_ONLY.fullmatch(_module(item)):
                item.add_marker(pytest.mark.skip(reason="sqlite_only"))
    yield
    # After marker deselection, keep this shard's modules. Items of other shards are not
    # "deselected": the receipt records them separately so one shard never reads as a full run.
    if config.getoption("shard"):
        index, count = _shard(config.getoption("shard"))
        assignment = assign_modules(module_weights(Counter(_module(item) for item in items)), count)
        others = [item for item in items if assignment[_module(item)] != index]
        items[:] = [item for item in items if assignment[_module(item)] == index]
        if state is not None:
            state["other_shards"] = others


def pytest_deselected(items):
    if items:
        state = getattr(items[0].config, "_cytellect_collection", None)
        if state is not None:
            state["deselected"].extend(items)


def pytest_collection_finish(session):
    state = getattr(session.config, "_cytellect_collection", None)
    if state is not None:
        # Before tests execute, testsfailed counts collection errors only.
        state["collection_errors"] = session.testsfailed


def _modules(items):
    result: Counter[str] = Counter()
    invalid = False
    for item in items:
        module = item.nodeid.split("::", 1)[0].replace("\\", "/")
        if not re.fullmatch(r"tests/test_[a-z0-9_]+\.py", module):
            invalid = True
            continue
        result[module] += 1
    return dict(sorted(result.items())), invalid


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_sessionfinish(session, exitstatus):
    # The outer wrapper resumes after pytest's JUnit plugin has written XML.
    yield
    config = session.config
    destination = config.getoption("scientific_collection")
    if not destination:
        return
    state = config._cytellect_collection
    collected, deselected, selected = state["collected"], state["deselected"], session.items
    others = state["other_shards"]
    reasons = []
    if list(config.args) != ["tests"]:
        reasons.append("full_tests_tree_required")
    if config.option.keyword:
        reasons.append("keyword_selection_not_allowed")
    mark = config.option.markexpr.strip()
    if mark not in {"", "not fiji"}:
        reasons.append("marker_selection_not_allowed")
    for option in ("ignore", "ignore_glob", "deselect", "lf", "ff", "nf", "stepwise",
                   "stepwise_skip", "stepwise_reset", "pyargs", "collectonly", "keepduplicates",
                   "override_ini", "inifilename"):
        if getattr(config.option, option, None):
            reasons.append("partial_selection_option_not_allowed")
            break
    if deselected and (mark != "not fiji" or any(item.get_closest_marker("fiji") is None for item in deselected)):
        reasons.append("only_fiji_deselection_allowed")
    collected_ids = {item.nodeid for item in collected}
    selected_ids = {item.nodeid for item in selected}
    deselected_ids = {item.nodeid for item in deselected}
    other_ids = {item.nodeid for item in others}
    if (len(collected_ids) != len(collected) or len(selected_ids) != len(selected)
            or len(deselected_ids) != len(deselected) or selected_ids & deselected_ids
            or (selected_ids | deselected_ids) & other_ids
            or collected_ids != selected_ids | deselected_ids | other_ids):
        reasons.append("collection_selection_mismatch")
    selected_modules, selected_invalid = _modules(selected)
    deselected_modules, deselected_invalid = _modules(deselected)
    if selected_invalid or deselected_invalid:
        reasons.append("unrecognized_test_module")
    if state["collection_errors"]:
        reasons.append("collection_errors")
    if not selected:
        reasons.append("no_selected_tests")
    junit_path = getattr(config.option, "xmlpath", None)
    try:
        junit_sha = hashlib.sha256(Path(junit_path).read_bytes()).hexdigest() if junit_path else None
    except OSError:
        junit_sha = None
    if junit_sha is None:
        reasons.append("junit_not_written")
    receipt = {"format": "cytellect-test-collection", "version": "1.0.0",
               "full_collection": not reasons, "selection_issues": sorted(set(reasons)),
               "marker_selection": mark if mark in {"", "not fiji"} else "unsupported",
               "collection_errors": int(state["collection_errors"]), "exit_status": int(exitstatus),
               "collected": len(collected), "selected": len(selected), "deselected": len(deselected),
               "selected_modules": selected_modules, "deselected_modules": deselected_modules,
               "junit_sha256": junit_sha}
    if config.getoption("shard"):
        index, count = _shard(config.getoption("shard"))
        identities = "\n".join(sorted(item.nodeid.replace("\\", "/") for item in collected)).encode()
        receipt["shard"] = {"index": index, "count": count, "other_shards": len(others),
                            "collected_sha256": hashlib.sha256(identities).hexdigest()}
    output = Path(destination)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="utf-8")
