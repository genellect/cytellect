"""The first cloud measurement (scripts/cloud_measure.py, infra/modal_measure.py) without a cloud.

It will spend money, so most of this is about when it must not start, must stop, or must not decide. No connection leaves
this machine and the provider's SDK is not imported; every record here is invented and only checks a rule's arithmetic.
"""
import contextlib
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cloud_measure", ROOT / "scripts/cloud_measure.py")
assert spec is not None and spec.loader is not None
tool = importlib.util.module_from_spec(spec)
sys.modules["cloud_measure"] = tool
spec.loader.exec_module(tool)

COMMIT, SECOND_TIME = "a" * 40, tool.FAST_PATHS


# --- the rules (2 to 6 of units-analysis.md, M1-1), just inside and just outside of each limit ------------------------

def write(folder, kind, runs, version=COMMIT, **more):
    """Invented records: run -> its parts, or the code of a failure."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{kind}.jsonl").open("a", encoding="utf-8") as stream:
        for run, parts in runs.items():
            failed = isinstance(parts, str)
            stream.write(json.dumps({
                "schema": tool.SCHEMA, "kind": kind, "at": "2027-01-05T00:00:00Z", "run": run, "parts": {} if failed else parts,
                "ok": not failed, "code": parts if failed else None, "machine": {"cpu": "", "gpu": None},
                "version": version, **more}) + "\n")


def measured(folder, *, cold=10.0, slower=2, awake=100.0, longest=20.0, peak=2000, gap=0.5, lost=0, api=0.2, database=0.002,
             r2=1.0, tigris=1.0, lost_r2=0, lost_tigris=0, lacking=None, fast_paths=SECOND_TIME, leave_out=()):
    """A folder with every record. ``slower`` cold starts take longer than ``cold``, so that the 38th of 40 is ``cold``
    with 2 of them; one speed of the storage takes ``r2`` and ``tigris``, all others are the same."""
    def cold_start(number):
        return {"handover": 0.1, "container": 1.0, "python": 2.0, "fiji": 3.0, "answer": 3.5,
                "total": 999.0 if number <= slower else cold}

    def speeds(provider, lost):
        for index, run in enumerate(run for run in tool.RUNS["storage"] if run.startswith(provider) and "/features/" not in run):
            special = run.startswith(f"{provider}/container/get-0.1mb/")
            yield run, "get_failed" if index < lost else {
                "first_byte": 0.1, "all": {"r2": r2, "tigris": tigris}[provider] if special else 1.0}

    kinds = {
        "start": {f"cold/{n}": cold_start(n) for n in range(1, 41)},
        "cpu": {f"{name}/{n}": {"in_a_row": awake - n + 1 if name == "actd" else 9999.0, "longest": longest - n + 1}
                for name in ("actd", "large") for n in (1, 2, 3)},
        "dispatch": {f"job/{n}": "hand_over_failed" if n > 54 - lost else {} if n <= 9 else {"gap": gap} for n in range(1, 55)},
        "network": {**{f"api/{n}": {"api": api} for n in range(1, 201)},
                    **{f"database/{n}": {"database": database} for n in range(1, 201)}},
        "storage": {**{f"{provider}/features/{name}": "not_supported" if (provider, name) == lacking else {}
                       for provider in tool.PROVIDERS for name in tool.FEATURES},
                    **dict(speeds("r2", lost_r2)), **dict(speeds("tigris", lost_tigris))}}
    for kind, runs in kinds.items():
        write(folder, kind, {run: parts for run, parts in runs.items() if run not in leave_out},
              **({"fast_paths": fast_paths} if kind in ("start", "cpu") else {}),
              **({"peak_rss_mb": peak} if kind == "cpu" else {}))
    return folder


def decided(folder):
    found, records = {}, tool.Records(folder)
    for name, rule in tool.RULES:
        records.versions = set()
        try:
            found[name] = rule(records)[0]
        except tool.Undecided:
            found[name] = None
    return found


COLD, STAGING, PRODUCTION, ALL, HAND_OVER, K15, LIMIT, MEMORY, STORAGE, WAKE = (name for name, _ in tool.RULES)
LIMITS = {
    "PF-07: 14 s": (COLD, {"cold": 14.0}, "合格", {"cold": 14.0001}, "不合格"),
    "PF-07: 2 and 3 of 40 slower": (COLD, {"slower": 2}, "合格", {"slower": 3}, "不合格"),
    "n: 9 and 10": (STAGING, {"awake": 405.0}, "9", {"awake": 405.0001}, "10"),
    # 55 - 13.1 is exactly 41.9 here, and 377.1 / 41.9 exactly 9; with binary fractions n would be 10.
    "n: decimal seconds": (STAGING, {"cold": 13.1, "awake": 377.1}, "9", {"cold": 13.1, "awake": 377.2}, "10"),
    "n: 27 and 28": (STAGING, {"awake": 1215.0}, "27", {"awake": 1215.0001}, "オーナーが決める"),
    "n in production": (PRODUCTION, {"awake": 1215.0}, "27", {"awake": 1215.0001}, "28"),
    "all fields: n = 27": (ALL, {"awake": 1215.0}, "変えない", {"awake": 1216.0}, "オーナーに示す案：61 秒"),
    "all fields: S = 55 s": (ALL, {"cold": 54.0, "awake": 27.0}, "変えない", {"cold": 55.0, "awake": 27.0}, "オーナーに示す案：61 秒"),
    "gap: 1.0 s": (HAND_OVER, {"gap": 1.0}, "push", {"gap": 1.0001}, "pull"),
    "hand-over: 0 and 1 of 54 failed": (HAND_OVER, {"lost": 0}, "push", {"lost": 1}, "pull"),
    "API: 3 trips in 1.5 s": (HAND_OVER, {"api": 0.5}, "push", {"api": 0.5001}, "pull"),
    "database: 5 ms": (K15, {"database": 0.005}, "段階 4 のまま", {"database": 0.0051}, "段階 2 に早める"),
    "one image: 90 s": (LIMIT, {"longest": 90.0}, "変えない", {"longest": 90.0001}, "180 秒では足りない"),
    "memory: 3.2 GiB": (MEMORY, {"peak": 3276}, "変えない", {"peak": 3277}, "`memory` を `(6144, 7168)`"),
    "storage: 1.2 times": (STORAGE, {"r2": 0.7, "tigris": 0.84}, "Tigris", {"r2": 0.7, "tigris": 0.8401}, "R2"),
    "storage: failures": (STORAGE, {"lost_r2": 1, "lost_tigris": 1}, "Tigris", {"lost_r2": 1, "lost_tigris": 2}, "R2"),
    "wake: 3 s": (WAKE, {"cold": 3.0}, "画像を選んだ時", {"cold": 3.0001}, "画像を選んだ時と、解析の画面を開いた時"),
    **{f"storage: {name}": (STORAGE, {}, "Tigris", {"lacking": ("tigris", name)}, "R2") for name in tool.FEATURES},
}


@pytest.mark.parametrize("limit", LIMITS)
def test_a_rule_changes_its_answer_just_over_its_limit(limit, tmp_path):
    setting, inside, answer, outside, other = LIMITS[limit]
    assert decided(measured(tmp_path / "inside", **inside))[setting].startswith(answer)
    assert decided(measured(tmp_path / "outside", **outside))[setting].startswith(other)
    if limit == "wake: 3 s":
        assert decided(tmp_path / "inside")[setting] == answer


def test_complete_records_decide_every_setting(tmp_path, capsys):
    assert tool.main(["decide", str(measured(tmp_path))]) == 0
    table = capsys.readouterr().out
    assert table.count("\n| ") == len(tool.RULES) and "決めない" not in table
    assert "n = ceil(W ÷ (60 - S - 5)) = 3" in table  # 100 s in 45 s
    assert "38 番目が 10 秒" in table and "`answer` 3.5、`fiji` 3、`python` 2、`container` 1、`handover` 0.1" in table
    assert f"- `start`：40 件、失敗 0。2027-01-05T00:00:00Z から 2027-01-05T00:00:00Z。コミット {COMMIT}" in table


@pytest.mark.parametrize("lost, settings", [
    ("cold/40", {COLD, STAGING, PRODUCTION, ALL, WAKE}),
    ("actd/2", {STAGING, PRODUCTION, ALL, LIMIT, MEMORY}),
    ("large/3", {LIMIT, MEMORY}),
    ("job/54", {HAND_OVER}),
    ("api/200", {HAND_OVER}),
    ("database/1", {K15}),
    ("r2/pc/put-25mb-18-at-once/5", {STORAGE}),
    ("tigris/features/cors", {STORAGE}),
])
def test_one_missing_record_keeps_its_settings_open(lost, settings, tmp_path, capsys):
    folder = measured(tmp_path, leave_out={lost})
    assert {name for name, value in decided(folder).items() if value is None} == settings
    assert tool.main(["decide", str(folder)]) == 1
    shown = capsys.readouterr()
    assert f"（{lost} など）" in shown.out and f"{len(settings)} of {len(tool.RULES)} settings are not decided" in shown.err


@pytest.mark.parametrize("spoil, reason", [
    (lambda lines: [], "40 回のうち、40 回の記録がない"),
    (lambda lines: [*lines, lines[0]], "同じ回が 2 つある（cold/1）"),
    (lambda lines: [*lines[:-1], lines[-1][:80]], "40 行目が、この道具の記録ではない"),
    (lambda lines: [*lines, "null"], "41 行目が、この道具の記録ではない"),
    (lambda lines: [line.replace('"total": 10.0', '"total": NaN') for line in lines], "この道具の記録ではない"),
    (lambda lines: [line.replace('"total": 10.0', '"total": -1.0') for line in lines], "この道具の記録ではない"),
    (lambda lines: [line.replace('"total": 10.0', '"other": 10.0') for line in lines], "`total` の秒数がない記録がある"),
    (lambda lines: [line.replace('"ok": true', '"ok": false') for line in lines], "この道具の記録ではない"),
    (lambda lines: [lines[0].replace("a" * 40, "b" * 40), *lines[1:]], "1 つのコミットのものではない"),
    (lambda lines: [line.replace("a" * 40, "changed") for line in lines], "1 つのコミットのものではない"),
])
def test_records_that_cannot_be_trusted_decide_nothing(spoil, reason, tmp_path, capsys):
    file = measured(tmp_path) / "start.jsonl"
    file.write_text("".join(f"{line}\n" for line in spoil(file.read_text("utf-8").splitlines())), encoding="utf-8")
    assert decided(tmp_path)[COLD] is None
    assert tool.main(["decide", str(tmp_path)]) == 1
    assert reason in capsys.readouterr().out


@pytest.mark.parametrize(("kind", "runs", "settings"), [
    ("storage", "tigris/", {STORAGE}), ("cpu", "", {STAGING, PRODUCTION, ALL}), ("network", "api/", {HAND_OVER})])
def test_one_rule_never_compares_two_commits(kind, runs, settings, tmp_path):
    """Each command is of one commit, but a rule reads two of them. What reads only one of them is decided."""
    folder = measured(tmp_path)
    file = folder / f"{kind}.jsonl"
    file.write_text("".join(line.replace(COMMIT, "b" * 40) if f'"run": "{runs}' in line else line
                            for line in file.read_text("utf-8").splitlines(keepends=True)), encoding="utf-8")
    assert {name for name, value in decided(folder).items() if value is None} == settings


def test_an_empty_folder_decides_nothing(tmp_path):
    assert set(decided(tmp_path).values()) == {None}


def test_only_containers_with_the_new_paths_decide_their_number(tmp_path):
    """Rule 2: the first measurement, before K8 and K10 are in, tries the tool."""
    before = decided(measured(tmp_path / "before", fast_paths=""))
    assert {name for name, value in before.items() if value is None} == {STAGING, PRODUCTION, ALL, WAKE}
    two = decided(measured(tmp_path / "two", fast_paths="engine-start,measurement"))
    assert two[STAGING] is None and before[COLD] == "合格"


def test_failures_count_as_the_slowest(tmp_path):
    """Two failed cold starts are the 39th and 40th; a third is the 38th. A failed set leaves no W and no memory. A call that
    failed before its container answered says nothing about the paths of that container."""
    for count, answer in ((2, "合格"), (3, "不合格")):
        folder = measured(tmp_path / str(count), slower=0, leave_out={f"cold/{n}" for n in range(1, count + 1)})
        write(folder, "start", {f"cold/{n}": "no_answer" for n in range(1, count + 1)}, fast_paths="")
        assert decided(folder)[COLD].startswith(answer)
        assert (decided(folder)[STAGING] is None) == (count == 3)
    folder = measured(tmp_path / "cpu", leave_out={"actd/3"})
    write(folder, "cpu", {"actd/3": "job_memory_limit"}, fast_paths=SECOND_TIME, peak_rss_mb=None)
    assert {name for name, value in decided(folder).items() if value is None} == {STAGING, PRODUCTION, ALL, LIMIT, MEMORY}


def test_jobs_without_a_gap_are_the_first_of_nine_containers_at_most(tmp_path):
    folder = measured(tmp_path, leave_out={"job/54"})
    write(folder, "dispatch", {"job/54": {}})
    assert decided(folder)[HAND_OVER] is None


def test_memory_that_was_not_measured_is_not_little_memory(tmp_path):
    assert decided(measured(tmp_path, peak=0))[MEMORY] is None


def test_a_check_that_fails_at_r2_too_is_a_fault_of_the_check(tmp_path):
    assert decided(measured(tmp_path, lacking=("r2", "cors")))[STORAGE] is None
    many = decided(measured(tmp_path / "many", lost_r2=3))
    assert many[STORAGE] is None  # 3 of 50 failed: the 48th of R2 is a failure, and nothing compares with it


def test_a_time_is_kept_finer_than_every_limit(tmp_path):
    """5.04 ms is more than 5 ms."""
    log = tool.Log("network", tmp_path, ["database/1"], COMMIT)
    log.add("database/1", {"database": 0.00504})
    assert json.loads((tmp_path / "network.jsonl").read_text("utf-8"))["parts"] == {"database": 0.00504}


def test_the_slowest_five_percent_are_left_out():
    values = [tool.Decimal(number) for number in range(1, 201)]
    assert [int(tool.p95(values[:count])) for count in (5, 40, 50, 200)] == [5, 38, 48, 190]


# --- what may start ---------------------------------------------------------------------------------------------------

def test_the_container_has_the_settings_of_the_plan():
    """The table of K12-3 in docs/drafts/cloud-migration/units-worker.md; 9 is its number for the staging environment."""
    limits = tool.Limits()
    assert limits.container == {
        "cpu": (1.0, 1.0), "memory": (4096, 5120), "max_containers": 9, "min_containers": 0, "buffer_containers": 0,
        "retries": 0, "scaledown_window": 10, "timeout": 600, "startup_timeout": 180, "restrict_modal_access": True}
    # contracts.md §6.1: a job of one image ends before the container's own limit; K12-3: the child's memory.
    assert (tool.RUN_SECONDS, tool.WORKER_MEMORY_MB) == (180, limits.container["memory"][0])


def test_the_estimate_counts_every_second_a_container_can_run():
    limits = tool.Limits()
    # A start, work that hangs until its limit, the wait for another call and the end.
    assert limits.one_call("Cpu") == limits.one_call("trips") == 180 + 600 + 10 + 40
    assert limits.one_call("pause") == 180 + 30 + 10 + 40
    assert limits.estimate(limits.work("start")) == 1800 + 40 * 830
    assert limits.estimate(limits.work("start", once=True)) == 1800 + 830
    assert limits.estimate(limits.work("cpu")) == 1800 + 6 * 830
    assert limits.estimate(limits.work("dispatch")) == 1800 + 54 * 260
    limits.container = {**limits.container, "retries": 2}
    assert limits.one_call("Cpu") == 3 * 830


@pytest.fixture
def no_cloud(monkeypatch):
    """Any connection, any program and the SDK are errors."""
    def refuse(*args, **kwargs):
        raise AssertionError("a connection or a program was started")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(tool.http.client.socket.socket, name, refuse)
    monkeypatch.setattr(tool.http.client.socket, "getaddrinfo", refuse)
    monkeypatch.setattr(tool.subprocess, "Popen", refuse)
    monkeypatch.setitem(sys.modules, "modal", None)


def test_plan_prints_the_seconds_to_allow_and_connects_to_nothing(no_cloud, capsys):
    assert tool.main(["plan"]) == 0
    table = capsys.readouterr().out
    limits = tool.Limits()
    for name, calls, at_once, seconds in (("`start`", 40, 1, 35_000), ("`cpu`", 6, 3, 6_780), ("`dispatch`", 54, 9, 15_840),
                                          ("`network --from container`", 1, 1, 2_630)):
        assert f"| {name} | {calls} | {at_once} | {seconds:,} |" in table
    assert limits.estimate(limits.work("start")) == 35_000
    assert tool.main(["plan", "--once"]) == 0
    assert "| `start --once` | 1 | 1 | 2,630 |" in capsys.readouterr().out


MEASURING = {
    "start": [], "cpu": ["--cache", "CACHE"], "dispatch": [], "network": ["--from", "container"],
    "storage": ["--from", "container", "--provider", "r2"],
}


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setattr(tool, "commit", lambda: COMMIT)
    for name in [name for name in os.environ if name.startswith("CYTELLECT_")] + ["CLOUD_RUN_JOB", "K_SERVICE"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "https://marker-origin.example.com")
    for name in ("ENDPOINT", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY"):
        monkeypatch.setenv(f"CYTELLECT_OBJECT_{name}", f"https://marker-{name.lower()}.example.com")
    # Nobody answers there: no test may ask a name server for an address.
    monkeypatch.setattr(tool, "signer", lambda: lambda method, key: f"http://127.0.0.1:9/marker-storage/{method}/{key}")
    monkeypatch.setattr(tool, "RETRY_SECONDS", 0)
    return monkeypatch


def command(kind, folder, seconds=None, *more):
    options = [str(folder / "cache") if option == "CACHE" else option for option in MEASURING[kind]]
    limit = [] if seconds is None else ["--limit-container-seconds", str(seconds)]
    return [kind, "--output", str(folder / "out"), *options, *limit, *more]


@pytest.mark.parametrize("kind", MEASURING)
def test_nothing_starts_without_the_allowed_seconds_or_with_too_few(kind, no_cloud, settings, tmp_path, capsys):
    settings.setattr(tool, "Provider", lambda: pytest.fail("the provider was opened"))
    with pytest.raises(SystemExit) as missing:
        tool.main(command(kind, tmp_path))
    assert missing.value.code == 2 and "--limit-container-seconds" in capsys.readouterr().err
    limits = tool.Limits()
    with pytest.raises(SystemExit, match="nothing was started"):
        tool.main(command(kind, tmp_path, limits.estimate(limits.work(kind)) - 1))
    assert list(tmp_path.iterdir()) == []


def test_a_measurement_is_named_by_its_commit(no_cloud, settings, tmp_path):
    settings.setattr(tool, "Provider", lambda: pytest.fail("the provider was opened"))
    settings.setattr(tool, "commit", lambda: None)
    with pytest.raises(SystemExit, match="changed since its last commit"):
        tool.main(command("start", tmp_path, 35_000))
    settings.setattr(tool, "commit", lambda: COMMIT)
    with pytest.raises(SystemExit, match="outside the checkout"):
        tool.main(["start", "--output", str(ROOT / "work"), "--limit-container-seconds", "35000"])


def test_a_changed_or_new_file_leaves_no_commit(monkeypatch, tmp_path):
    def git(*arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments], cwd=tmp_path, check=True,
                       capture_output=True)

    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setenv("CYTELLECT_CODE_REVISION", "b" * 40)  # left over in the shell: the checkout knows better
    git("init", "-q")
    (tmp_path / "services").mkdir()
    (tmp_path / "services/a.py").write_text("1\n")
    (tmp_path / "notes.md").write_text("1\n")
    git("add", ".")
    git("commit", "-q", "-m", "first")
    named = tool.commit()
    assert named and named != "b" * 40
    (tmp_path / "notes.md").write_text("2\n")
    assert tool.commit() == named
    (tmp_path / "services/b.py").write_text("1\n")
    assert tool.commit() is None
    monkeypatch.setattr(tool, "ROOT", tmp_path / "services")  # no repository: an image carries its commit
    assert tool.commit() == "b" * 40


# --- the calls: a stand-in for the provider ---------------------------------------------------------------------------

ACCOUNT = ("marker-workspace", "https://marker-app.example.com/x", "marker-environment", "fc-MARKER01CALL", tool.ENVIRONMENT)


class ProviderError(Exception):
    """What the provider says: every kind of name that must not be shown."""

    def __init__(self):
        super().__init__(f"{ACCOUNT}: not found")


class Fake:
    """``behave(call)`` gives the answer of the call or raises; ``containers`` still run when the next call is due."""

    def __init__(self, behave):
        self.behave, self.handed, self.cancelled, self.ended = behave, [], [], 0
        self.running_containers = 0
        self.lock = threading.Lock()

    @contextlib.contextmanager
    def running(self):
        try:
            yield
        finally:
            self.ended += 1

    def spawn(self, name, expires, *arguments):
        call = FakeCall(self, name, expires, arguments)
        with self.lock:
            self.handed.append(call)
            call.number = len(self.handed)
        if call.number in getattr(self, "refused", ()):
            raise ProviderError()
        return call

    def containers(self, name):
        return self.running_containers

    def stop_command(self):
        return "modal app stop ap-MARKER --yes"


class FakeCall:
    def __init__(self, provider, name, expires, arguments):
        self.provider, self.name, self.expires, self.arguments = provider, name, expires, arguments
        self.over, self.number, self.object_id = threading.Event(), 0, "fc-MARKER01CALL"

    def get(self, timeout):
        self.timeout = timeout
        return self.provider.behave(self)

    def cancel(self, terminate_containers=False):
        assert terminate_containers
        self.provider.cancelled.append(self.number)
        self.over.set()


def awake(call):
    """A container that did what it was asked for."""
    if call.name == "pause":
        begun = time.monotonic()
        return {"container": str(call.number % 9), "began": begun, "ended": begun + 1e-6, "cpu": "Intel test"}
    return {"loaded": time.time(), "calls": 1, "python": 2.0, "fiji": 3.0, "answer": 1.0, "cpu": "Intel test",
            "fast_paths": "", "parts": {"in_a_row": 5.0, "longest": 1.0}, "peak_rss_mb": 900,
            **({"files": {"manifest.json": b"{}"}} if call.arguments else {})}


class Clock:
    """The time, with sleep that only moves it on."""

    def __init__(self):
        self.slept = 0.0

    def sleep(self, seconds):
        self.slept += seconds

    def monotonic(self):
        return time.monotonic() + self.slept

    def time(self):
        return time.time() + self.slept

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.fixture
def fake(settings):
    """Puts a provider with the given behaviour in the place of the real one."""
    settings.setattr(tool, "time", Clock())

    def use(behave=awake):
        provider = Fake(behave)
        settings.setattr(tool, "Provider", lambda: provider)
        return provider

    settings.setattr(tool, "public_images", lambda name, cache: {"set": name, "fields": []})
    return use


def most_used(shown):
    """The container seconds the last line of a command says it can have used."""
    return int(re.search(r"at most ([\d,]+) container seconds used", shown).group(1).replace(",", ""))


def records(folder, kind):
    return [json.loads(line) for line in (folder / "out" / f"{kind}.jsonl").read_text("utf-8").splitlines()]


def test_cold_starts_are_made_one_by_one_and_recorded(fake, tmp_path, capsys):
    provider = fake()
    assert tool.main(command("start", tmp_path, 35_000)) == 0
    found = records(tmp_path, "start")
    assert [record["run"] for record in found] == tool.RUNS["start"] and len(provider.handed) == 40
    first = found[0]
    assert first.keys() == tool.KEYS | {"fast_paths"}
    assert first["parts"].keys() == {"handover", "container", "python", "fiji", "answer", "total"}
    assert (first["ok"], first["code"], first["version"], first["machine"]) == (True, None, COMMIT,
                                                                             {"cpu": "Intel test", "gpu": None})
    # The provider may deliver a call again; after this moment the container does nothing with it.
    assert 0 < provider.handed[0].expires - time.time() <= 180 + 30
    assert provider.handed[0].timeout == 790  # what a call can take without the time of its end
    assert tool.time.slept == 39 * 10  # before each of the others the container of the last one was left alone
    shown = capsys.readouterr()
    assert shown.out.splitlines() == (tmp_path / "out/start.jsonl").read_text("utf-8").splitlines()
    assert shown.err.count("modal app stop ap-MARKER --yes") == 2  # when it starts, should it be killed, and at the end
    assert "Recorded 40 of 40 runs, 0 failed" in shown.err
    assert 0 <= most_used(shown.err) - 40 * (10 + 40) < 60  # and the moment each call took here
    assert provider.ended == 1 and provider.cancelled == []


def test_a_call_stays_valid_while_its_input_is_on_its_way(settings):
    limits, provider = tool.Limits(), Fake(awake)
    settings.setattr(tool, "SLOWEST_UPLOAD", 1_000)
    tool.Calls(provider, tool.Meter(10_000), limits, limits.work("cpu")).make({"fields": b"x" * 100_000})
    assert 3 * 100 + 200 < provider.handed[0].expires - time.time() < 3 * 101 + 210  # three inputs share the line


def test_a_warm_container_is_no_cold_start(fake, tmp_path):
    provider = fake(lambda call: {**awake(call), "calls": 2 if call.number == 5 else 1})
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    assert [record["run"] for record in records(tmp_path, "start") if record["code"] == "container_was_warm"] == ["cold/5"]
    assert len(provider.handed) == 40


def test_a_failed_call_is_recorded_and_not_made_again(fake, tmp_path):
    class FunctionTimeoutError(Exception):
        pass

    def behave(call):
        if call.number == 2:
            raise TimeoutError  # the client waited as long as the call can take
        if call.number == 4:
            raise FunctionTimeoutError
        if call.number == 6:
            raise ProviderError
        return {"code": "engine_not_started"} if call.number == 8 else awake(call)

    provider = fake(behave)
    provider.refused = {10}
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    failed = {record["run"]: record["code"] for record in records(tmp_path, "start") if not record["ok"]}
    assert failed == {"cold/2": "no_answer", "cold/4": "time_limit", "cold/6": "call_failed", "cold/8": "engine_not_started",
                      "cold/10": "hand_over_failed"}
    assert len(provider.handed) == 40 and provider.cancelled == [2, 4, 6]


@pytest.mark.parametrize("kind", ["start", "cpu", "dispatch"])
def test_three_failures_in_a_row_end_a_command(kind, fake, tmp_path, capsys):
    def behave(call):
        raise ProviderError

    provider = fake(behave)
    assert tool.main(command(kind, tmp_path, 100_000)) == 1
    assert len(provider.handed) < 3 + 9 and provider.ended == 1  # those already on their way in the other slots
    shown = capsys.readouterr().err
    assert "three calls in a row failed, the last with call_failed" in shown and "modal app stop" in shown
    assert {record["code"] for record in records(tmp_path, kind)} == {"call_failed"} and len(records(tmp_path, kind)) >= 3


@pytest.mark.parametrize("kind", ["start", "cpu", "dispatch", "network"])
def test_ctrl_c_cancels_what_runs_ends_the_app_and_shows_how_to_stop_it(kind, fake, tmp_path, capsys):
    at_once = {"start": 1, "cpu": 3, "dispatch": 9, "network": 1}[kind]
    waiting = threading.Semaphore(0)

    def behave(call):
        waiting.release()
        assert call.over.wait(30)
        raise ProviderError

    def press():
        for _ in range(at_once):
            waiting.acquire()
        tool.interrupt()

    provider = fake(behave)
    if kind in ("start", "network"):  # the main thread itself waits for the call, and no signal ends its wait on Windows
        def behave_in_main(call):
            raise KeyboardInterrupt
        provider.behave = behave_in_main
    else:
        threading.Thread(target=press, daemon=True).start()
    assert tool.main(command(kind, tmp_path, 100_000)) == 130
    assert sorted(set(provider.cancelled)) == list(range(1, at_once + 1)) and provider.ended == 1
    assert len(provider.handed) == at_once
    shown = capsys.readouterr().err
    assert "Interrupted" in shown and "modal app stop ap-MARKER --yes" in shown


def test_a_call_handed_over_while_the_command_ends_is_cancelled_too(settings):
    limits = tool.Limits()
    provider = Fake(awake)
    calls = tool.Calls(provider, tool.Meter(10_000), limits, limits.work("start"))
    hand_over = provider.spawn

    def slowly(*arguments):
        call = hand_over(*arguments)
        calls.end()  # just before the hand-over returned
        return call

    provider.spawn = slowly
    with pytest.raises(tool.Stopped):
        calls.make()
    assert provider.cancelled == [1] and calls.live == {}


def test_a_call_that_could_not_be_cancelled_is_cancelled_again_at_the_end(fake, settings, tmp_path, capsys):
    def behave(call):
        if call.number == 1:
            raise ProviderError
        return awake(call)

    provider, cancel, tries = fake(behave), FakeCall.cancel, []

    def fails_once(call, terminate_containers=False):
        tries.append(call.number)
        if len(tries) == 1:
            raise ProviderError
        cancel(call, terminate_containers)

    settings.setattr(FakeCall, "cancel", fails_once)
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    assert tries == [1, 1] and provider.cancelled == [1]
    # Until then its container can run as long as a call can.
    assert 0 <= most_used(capsys.readouterr().err) - (830 + 39 * 50) < 60


def test_a_call_that_uses_more_than_was_counted_ends_the_command(fake, settings, tmp_path, capsys):
    def behave(call):
        tool.time.sleep(40_000)  # an answer long after the call should have been over
        return awake(call)

    provider = fake(behave)
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    assert len(provider.handed) == 1 and provider.ended == 1
    assert "more container seconds than were counted" in capsys.readouterr().err
    # A container that stays for good.
    provider = fake()
    provider.running_containers = 1
    assert tool.main(["start", "--output", str(tmp_path / "again"), "--limit-container-seconds", "35000"]) == 1
    assert len(provider.handed) == 1 and provider.ended == 1
    assert "a container still runs" in capsys.readouterr().err


def test_what_a_container_runs_longer_than_expected_is_added(fake, settings, tmp_path, capsys):
    provider = fake()
    left = iter([1] * 45 + [0])  # looked at every 2 s after the first 10: gone after 100 s, and 50 were counted
    provider.containers = lambda name: next(left)
    settings.setitem(tool.RUNS, "start", tool.RUNS["start"][:2])
    assert tool.main(command("start", tmp_path, 35_000)) == 0
    assert 0 <= most_used(capsys.readouterr().err) - (50 + 50 + 50) < 10  # two calls with 50 each, and 50 more


def test_a_lost_answer_about_the_containers_ends_nothing(fake, settings, tmp_path, capsys):
    """While the provider does not say, a container may be there: the next start waits, and none is made again."""
    provider = fake()
    answers = iter([ProviderError(), 1, ProviderError(), 0])

    def containers(name):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    provider.containers = containers
    settings.setitem(tool.RUNS, "start", tool.RUNS["start"][:2])
    assert tool.main(command("start", tmp_path, 35_000)) == 0
    shown = capsys.readouterr().err
    assert len(provider.handed) == 2 and not any(marker in shown for marker in ACCOUNT)


@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_every_way_to_end_the_program_is_the_one_of_ctrl_c(name):
    """Also Ctrl+C where a shell started the command in the background, which has it ignored: the time limit of the build
    uses it."""
    number = getattr(signal, name, None)
    if number is None:
        pytest.skip("not on this system")
    before = signal.signal(number, signal.SIG_DFL if name == "SIGHUP" else signal.SIG_IGN)
    try:
        ignored = signal.getsignal(number)
        with pytest.raises(KeyboardInterrupt), tool.one_way_out():
            signal.raise_signal(number)
        assert signal.getsignal(number) == ignored
        if name == "SIGHUP":  # `nohup`
            signal.signal(number, signal.SIG_IGN)
            with tool.one_way_out():
                signal.raise_signal(number)
    finally:
        signal.signal(number, before)


def test_an_image_that_takes_too_long_is_ended(fake, settings, tmp_path, capsys):
    settings.setattr(tool, "BUILD_SECONDS", 0.2)
    provider = fake()

    @contextlib.contextmanager
    def building():
        for _ in range(1000):
            time.sleep(0.02)
        pytest.fail("the build was not ended")
        yield

    provider.running = building
    assert tool.main(command("start", tmp_path, 100_000)) == 1
    assert "building the image took more than" in capsys.readouterr().err and provider.handed == []


@pytest.mark.parametrize("kind", MEASURING)
def test_neither_a_record_nor_the_terminal_shows_a_name_an_address_or_a_number(kind, fake, tmp_path, capsys):
    """The provider's errors and the settings hold markers. The app's own number, in the command that stops it, is all
    that may be shown."""
    def behave(call):
        if call.number == 1:
            raise ProviderError
        return {"code": " ".join(ACCOUNT), "cpu": ACCOUNT[1]} if call.number == 2 else awake(call)

    provider = fake(behave)
    tool.main(command(kind, tmp_path, 100_000))
    shown = capsys.readouterr()
    files = "".join(path.read_text("utf-8") for path in tmp_path.rglob("*.jsonl"))
    text = files + shown.out + shown.err.replace("ap-MARKER", "")
    assert provider.handed and "modal app stop" in text
    assert "marker" not in text.lower() and not any(name in text for name in ACCOUNT)


def test_an_unexpected_error_shows_its_type_and_our_line_only(fake, tmp_path, capsys):
    provider = fake()

    @contextlib.contextmanager
    def refused():
        raise ProviderError
        yield

    provider.running = refused
    assert tool.main(command("start", tmp_path, 35_000)) == 1
    shown = capsys.readouterr().err
    assert "Failed: ProviderError at cloud_measure.py:" in shown and "marker" not in shown.replace("ap-MARKER", "").lower()


def test_a_run_is_never_recorded_twice_in_one_folder(fake, tmp_path):
    provider = fake()
    assert tool.main(command("start", tmp_path, 2_630, "--once")) == 0
    assert len(provider.handed) == 1 and [record["run"] for record in records(tmp_path, "start")] == ["cold/1"]
    with pytest.raises(SystemExit, match="give another folder"):
        tool.main(command("start", tmp_path, 35_000))
    assert len(provider.handed) == 1
    (tmp_path / "out/dispatch.jsonl").write_text("something else\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="give another folder"):
        tool.main(command("dispatch", tmp_path, 100_000))


def test_the_results_of_the_containers_are_kept_in_the_form_of_the_baseline(fake, tmp_path, capsys):
    provider = fake()
    assert tool.main(command("cpu", tmp_path, 6_780)) == 0
    assert {record["run"] for record in records(tmp_path, "cpu")} == set(tool.RUNS["cpu"])
    assert all(record["peak_rss_mb"] == 900 for record in records(tmp_path, "cpu"))
    assert sorted(path.name for path in (tmp_path / "out").iterdir() if path.is_dir()) == [
        "actd-1", "actd-2", "actd-3", "large-1", "large-2", "large-3"]
    assert (tmp_path / "out/large-3/manifest.json").read_bytes() == b"{}"
    lines = [line for line in capsys.readouterr().err.splitlines() if "baseline.py compare" in line]
    assert len(lines) == 6 and all(("--partial" in line) == ("large" in line) for line in lines)
    assert len(provider.handed) == 6


def test_gaps_are_between_jobs_of_one_container():
    def job(container, began, ended):
        return {"container": container, "began": began, "ended": ended}

    # Two containers with clocks of their own; the last call failed.
    answers = [job("a", 5.0, 5.5), job("b", 900.0, 900.5), job("a", 6.0, 6.5), job("b", 900.75, 901.0), job("a", 6.625, 7.0), {}]
    assert tool.gaps(answers) == [None, None, 0.5, 0.25, 0.125, None]


def test_push_hands_over_54_jobs_to_at_most_nine_containers(fake, tmp_path):
    running, most, lock = [0], [0], threading.Lock()

    def behave(call):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.01)
        with lock:
            running[0] -= 1
        return awake(call)

    provider = fake(behave)
    assert tool.main(command("dispatch", tmp_path, 15_840)) == 0
    found = records(tmp_path, "dispatch")
    assert [record["run"] for record in found] == tool.RUNS["dispatch"] and len(provider.handed) == 54
    assert sum("gap" in record["parts"] for record in found) == 54 - 9 and most[0] <= 9


# --- network and storage ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("arguments, missing", [
    (["network", "--from", "container"], "CYTELLECT_APP_ORIGIN"),
    (["network", "--from", "cloud-run"], "Cloud Run job itself"),
    (["storage", "--from", "pc", "--provider", "r2"], "CYTELLECT_APP_ORIGIN"),
    (["storage", "--from", "cloud-run", "--provider", "r2"], "place this command runs in"),
])
def test_network_and_storage_refuse_until_their_settings_are_given(arguments, missing, no_cloud, settings, tmp_path):
    settings.setattr(tool, "Provider", lambda: pytest.fail("the provider was opened"))
    settings.delenv("CYTELLECT_APP_ORIGIN")
    with pytest.raises(SystemExit) as refused:
        tool.main([*arguments, "--limit-container-seconds", "100000", "--output", str(tmp_path / "out")])
    assert missing in str(refused.value) and "othing was started" in str(refused.value)
    assert tool.ENVIRONMENT not in str(refused.value)
    assert list(tmp_path.iterdir()) == []


def test_a_wrong_setting_is_named_without_its_value(monkeypatch):
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "http://marker.example.com")
    with pytest.raises(SystemExit) as refused:
        tool.setting("CYTELLECT_APP_ORIGIN", "https://", "W20-1")
    assert "CYTELLECT_APP_ORIGIN (it starts with https://)" in str(refused.value) and "marker" not in str(refused.value)


@pytest.fixture
def server():
    """A small server on this machine; ``answer(handler)`` returns the status, the headers and the body."""
    servers = []

    def start(answer):
        class Handler(BaseHTTPRequestHandler):
            protocol_version, disable_nagle_algorithm = "HTTP/1.1", True

            def do(self):
                self.data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, headers, body = answer(self)
                self.send_response(status)
                for name, value in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_PUT = do_POST = do_DELETE = do_OPTIONS = do

            def log_message(self, *args):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads, request_queue_size = True, 64

        servers.append(Server(("127.0.0.1", 0), Handler))
        threading.Thread(target=servers[-1].serve_forever, args=(0.02,), daemon=True).start()
        return f"http://127.0.0.1:{servers[-1].server_port}"

    yield start
    for one in servers:
        one.shutdown()
        one.server_close()


def test_a_trip_counts_only_when_the_api_itself_answered(server):
    """The entrance answers /v1/ready from its memory for ten seconds, so the containers' own route is asked."""
    asked = []

    def staging(handler):
        asked.append((handler.command, handler.path, handler.headers["Authorization"], handler.headers["User-Agent"]))
        return 401, {"X-Cytellect-Version": COMMIT, "Content-Type": "application/json"}, b'{"detail": "ticket_invalid"}'

    trips = list(tool.api_trips({"origin": server(staging)}, time.monotonic() + 60))
    assert [trip["run"] for trip in trips] == [run for run in tool.RUNS["network"] if run.startswith("api/")]
    assert all(trip["code"] is None and 0 < trip["parts"]["api"] < 5 for trip in trips)
    assert set(asked) == {("POST", "/v1/internal/worker/start", "Bearer v1.measure.measure", "Cytellect-measure/1")}
    # The entrance alone, without the version of the API, or an address nobody answers.
    alone = server(lambda handler: (503, {}, b'{"detail": "busy_try_again"}'))
    for origin in (alone, "http://127.0.0.1:9"):
        codes = [trip["code"] for trip in tool.api_trips({"origin": origin}, time.monotonic() + 60)]
        assert codes == ["api_did_not_answer"] * 3  # and then no more


def test_the_loops_end_at_the_time_limit(server):
    origin = server(lambda handler: (401, {"X-Cytellect-Version": COMMIT}, b""))
    assert list(tool.api_trips({"origin": origin}, time.monotonic() - 1)) == []


def test_a_loop_that_ran_out_of_time_is_no_success(fake, settings, tmp_path, capsys):
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com")
    fake(lambda call: {"trips": [{"run": "api/1", "parts": {"api": 0.1}, "code": None}], "cpu": "Intel test"})
    assert tool.main(["network", "--from", "container", "--limit-container-seconds", "2630", "--output",
                      str(tmp_path / "out")]) == 1
    assert "Recorded 1 of 200 runs, 0 failed" in capsys.readouterr().err


def test_the_database_is_asked_on_one_connection(tmp_path):
    trips = list(tool.database_trips(f"sqlite:///{tmp_path / 'db.sqlite'}", time.monotonic() + 60))
    assert len(trips) == 200 and all(trip["code"] is None for trip in trips)
    broken = list(tool.database_trips(f"sqlite:///{tmp_path / 'none' / 'db.sqlite'}", time.monotonic() + 60))
    assert [trip["code"] for trip in broken] == ["database_did_not_answer"] * 3 and "db.sqlite" not in str(broken)


def test_the_job_in_cloud_run_needs_only_the_tool_and_the_settings_of_the_api(no_cloud, settings, tmp_path, capsys):
    """Its image holds no infra/modal_measure.py, and the settings come together as one JSON text (contracts.md §2.1)."""
    settings.setattr(tool, "APP", tmp_path / "not-in-this-image.py")
    settings.setenv("CLOUD_RUN_JOB", "measure")
    job = ["network", "--from", "cloud-run", "--limit-container-seconds", "600", "--output", str(tmp_path / "out")]
    for unusable in ("", "marker", "[]", "{}"):
        settings.setenv("CYTELLECT_SECRETS", unusable)
        with pytest.raises(SystemExit, match="set CYTELLECT_DATABASE_URL"):
            tool.main(job)
    settings.setenv("CYTELLECT_SECRETS", json.dumps({"CYTELLECT_DATABASE_URL": f"sqlite:///{tmp_path / 'marker.sqlite'}"}))
    with pytest.raises(SystemExit, match="more than the 599 that were allowed"):
        tool.main([*job[:4], "599", *job[5:]])
    assert tool.main(job) == 0
    shown = capsys.readouterr()
    assert [json.loads(line)["run"] for line in shown.out.splitlines()] == tool.RUNS["network"][200:]
    assert "marker" not in shown.out + shown.err and "Recorded 200 of 200 runs, 0 failed" in shown.err


@pytest.fixture
def bucket(server, monkeypatch):
    """A storage with the rules of contracts.md §5 (or without those named), and small objects."""
    monkeypatch.setattr(tool, "SAME_OBJECT_SECONDS", 0)
    monkeypatch.setattr(tool, "PUT_BYTES", 5_000)
    monkeypatch.setattr(tool, "READ_BYTES", {"get-5mb": 1_000, "get-0.1mb": 100})

    def open_bucket(*without):
        held = {}

        def answer(handler):
            method, key = handler.command, urllib.parse.urlsplit(handler.path).path[1:]
            if method == "OPTIONS":
                allowed = handler.headers["Origin"] == "https://app.example.com" or "cors" in without
                return 200 if allowed else 403, {"Access-Control-Allow-Origin": handler.headers["Origin"]} if allowed else {}, b""
            if method == "PUT":
                if handler.headers["If-None-Match"] != "*" and "signed-condition" not in without:
                    return 403, {}, b""
                if key in held and "no-overwrite" not in without:
                    return 412, {}, b""
                held[key] = handler.data
                return 200, {}, b""
            if method == "DELETE":
                if key.startswith("labs/") and "kept-14-days" not in without:
                    return 403, {}, b""
                return 204 if held.pop(key, None) is not None else 404, {}, b""
            if key not in held:
                return 404, {}, b""
            wanted = handler.headers["Range"]
            return (206, {}, held[key][:int(wanted.split("-")[1]) + 1]) if wanted else (200, {}, held[key])

        origin = server(answer)
        return held, lambda method, key: f"{origin}/{key}?signed={method}"

    return open_bucket


@pytest.mark.parametrize("without", [(), *((name,) for name in tool.FEATURES)])
def test_a_missing_feature_of_the_storage_is_found(without, bucket):
    held, address = bucket(*without)
    found = {item["run"]: item["code"] for item in tool.features("tigris", address, "https://app.example.com")}
    assert found == {f"tigris/features/{name}": "not_supported" if name in without else None for name in tool.FEATURES}
    assert all(key.startswith("labs/") for key in held)  # what may not be deleted for 14 days


@pytest.mark.parametrize("locked", [True, False])
def test_a_lock_that_keeps_versions_keeps_the_object(locked, server):
    """The Object Lock of Tigris: a DELETE hides the object, and only the one that names the version is refused. Versions
    without a lock are no protection. One object is written to at most once a second, as R2 asks."""
    held, hidden, writes = {}, set(), {}

    def answer(handler):
        url = urllib.parse.urlsplit(handler.path)
        key, version = url.path, urllib.parse.parse_qs(url.query).get("versionId")
        if handler.command == "OPTIONS":
            allowed = handler.headers["Origin"] == "https://app.example.com"
            return 200, {"Access-Control-Allow-Origin": handler.headers["Origin"]} if allowed else {}, b""
        if handler.command == "PUT" and handler.headers["If-None-Match"] != "*":
            return 403, {}, b""
        if handler.command in ("PUT", "DELETE") and not version:
            before, writes[key] = writes.get(key, 0.0), time.monotonic()
            if writes[key] - before < 1:
                return 429, {}, b""
        if handler.command == "PUT":
            if key in held:
                return 412, {}, b""
            held[key] = handler.data
            return 200, {"x-amz-version-id": "v1"}, b""
        if handler.command == "DELETE":
            if version and locked:
                return 403, {}, b""
            if version:
                held.pop(key)
            hidden.add(key)
            return 204, {}, b""
        return (200, {}, held[key]) if key in held and (version or key not in hidden) else (404, {}, b"")

    origin = server(answer)
    found = {item["run"]: item["code"] for item in tool.features(
        "tigris", lambda method, key, version="": f"{origin}/{key}" + (f"?versionId={version}" if version else ""),
        "https://app.example.com")}
    assert found == {f"tigris/features/{name}": None if locked or name != "kept-14-days" else "not_supported"
                     for name in tool.FEATURES}


@pytest.mark.parametrize("number", range(3, 9))
@pytest.mark.parametrize("answer", [429, 503])
def test_one_busy_moment_of_a_storage_is_no_missing_feature(answer, number, bucket, server, settings, tmp_path, capsys):
    """Nor a feature that is there: a refusal of a check can be the good answer. The two first requests write; from the
    third on a check follows the other."""
    held, address = bucket()
    asked = iter(range(1, 100))

    def ask(wire, method, target, *arguments, **options):
        if next(asked) == number:
            return {"status": answer, "headers": {}, "bytes": 0, "first_byte": 0.0, "all": 0.0}
        return real(wire, method, target, *arguments, **options)

    real = tool.Wire.ask
    settings.setattr(tool.Wire, "ask", ask)
    with pytest.raises(tool.Stopped, match="nothing was checked"):
        list(tool.features("tigris", address, "https://app.example.com"))


@pytest.mark.parametrize("answer", [None, 403, 500])
def test_a_storage_that_cannot_be_used_says_nothing_about_its_features(answer, server, settings, tmp_path, capsys):
    """No connection, or a wrong key: every check would look like a missing feature, and the rule would choose R2."""
    origin = server(lambda handler: (answer, {}, b"")) if answer else "http://127.0.0.1:9"
    settings.setattr(tool, "signer", lambda: lambda method, key: f"{origin}/{key}")
    assert tool.main(storage("pc", tmp_path)) == 1
    assert "nothing was checked" in capsys.readouterr().err and not (tmp_path / "out/storage.jsonl").exists()


def storage(place, folder, provider="tigris"):
    return ["storage", "--from", place, "--provider", provider, "--limit-container-seconds", "2630", "--output", str(folder / "out")]


def test_storage_is_measured_from_here_and_cleaned_up(bucket, settings, tmp_path):
    held, address = bucket()
    settings.setattr(tool, "signer", lambda: address)
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com/")
    assert tool.main(storage("pc", tmp_path)) == 0
    found = records(tmp_path, "storage")
    assert [record["run"] for record in found] == [run for run in tool.RUNS["storage"]
                                                   if run.startswith(("tigris/features/", "tigris/pc/"))]
    assert all(record["ok"] for record in found) and found[-1]["parts"].keys() == {"first_byte", "all"}
    assert [key.split("/")[0] for key in held] == ["labs"]


def moved(address):
    objects = {"provider": "tigris", "alone": [f"incoming/{n}" for n in range(50)],
               "together": [f"incoming/{n}" for n in range(50, 50 + 5 * tool.AT_ONCE)]}
    return list(tool.transfers("pc", objects, address, time.monotonic() + 60))


@pytest.mark.parametrize("number, run", [(7, "put-25mb/7"), (55, "put-25mb-18-at-once/1")])
def test_a_failed_write_is_one_failure_and_not_that_of_a_read_too(number, run, bucket, settings):
    held, address = bucket()
    real, asked, lock = tool.Wire.ask, iter(range(1, 1000)), threading.Lock()

    def ask(wire, method, *arguments, **options):
        with lock:
            refused = next(asked) == number
        return {"status": 503, "headers": {}, "bytes": 0, "first_byte": 0.0, "all": 0.0} if refused else real(
            wire, method, *arguments, **options)

    settings.setattr(tool.Wire, "ask", ask)
    found = moved(address)
    assert len(found) == 155 and [item["run"] for item in found if item["code"]] == [f"tigris/pc/{run}"]


def test_a_connection_the_storage_closed_meanwhile_is_no_failure(bucket, settings):
    held, address = bucket()
    real, used = tool.Wire.ask, {}

    def ask(wire, method, *arguments, **options):
        used.setdefault(id(wire), (wire, set()))[1].add(method)
        return real(wire, method, *arguments, **options)

    settings.setattr(tool.Wire, "ask", ask)
    assert all(item["code"] is None for item in moved(address))
    assert all(len(methods) == 1 for _, methods in used.values())  # none waits while 18 others are at work


def test_nothing_is_read_where_nothing_was_written(server):
    origin = server(lambda handler: (503, {}, b""))
    found = moved(lambda method, key: f"{origin}/{key}")
    assert {item["run"].split("/")[2] for item in found} == {"put-25mb", "put-25mb-18-at-once"}


def test_the_time_limit_of_a_connection_is_not_that_of_a_whole_file(server, settings):
    """A slow line that never stops: every part is sent within the limit, and all of them together are not."""
    settings.setattr(tool, "SENT_AT_ONCE", 1_000)
    origin = server(lambda handler: (200, {}, str(len(handler.data)).encode()))
    wire = tool.Wire(origin)
    wire.connection.connect()
    wire.connection.sock.settimeout(0.3)
    send, sizes = wire.connection.send, []

    def slowly(data):
        sizes.append(len(data))
        time.sleep(0.05)
        send(data)

    settings.setattr(wire.connection, "send", slowly)
    got = wire.ask("PUT", origin + "/x", b"x" * 10_500)
    assert got["status"] == 200 and got["bytes"] == len("10500") and got["all"] > 0.3
    assert sizes[1:] == [1_000] * 10 + [500]


def test_an_address_names_the_bucket_in_its_host(monkeypatch):
    pytest.importorskip("boto3")
    for name, value in {"ENDPOINT": "https://storage.example.com", "BUCKET": "bucket", "ACCESS_KEY_ID": "a",
                        "SECRET_ACCESS_KEY": "b"}.items():
        monkeypatch.setenv(f"CYTELLECT_OBJECT_{name}", value)
    address = tool.signer()
    assert urllib.parse.urlsplit(address("PUT", "incoming/a")).hostname == "bucket.storage.example.com"
    assert "versionId=v1" in address("GET", "labs/a", "v1") and "versionId" not in address("GET", "labs/a")


def test_a_storage_that_lacks_a_feature_is_not_timed(bucket, settings, tmp_path, capsys):
    held, address = bucket("cors")
    settings.setattr(tool, "signer", lambda: address)
    settings.setenv("CYTELLECT_APP_ORIGIN", "https://app.example.com")
    assert tool.main(storage("pc", tmp_path)) == 1
    assert len(records(tmp_path, "storage")) == 4 and "tigris lacks cors" in capsys.readouterr().err
    folder = measured(tmp_path / "decide", leave_out={run for run in tool.RUNS["storage"] if run.startswith("tigris/")})
    write(folder, "storage", {record["run"]: record["code"] or {} for record in records(tmp_path, "storage")})
    assert decided(folder)[STORAGE] == "R2"


def test_a_container_gets_addresses_and_no_key(bucket, fake, settings, tmp_path):
    held, address = bucket()

    def behave(call):
        kind, request = call.arguments
        assert kind == "storage" and request.keys() == {"objects", "addresses"} and "marker" not in json.dumps(request)
        assert order == ["the image is ready", "addresses"]  # they are valid for 15 minutes only
        return {"trips": list(tool.TRIPS[kind](request, time.monotonic() + 60)), "cpu": "Intel test"}

    provider, order = fake(behave), []
    running = provider.running

    @contextlib.contextmanager
    def building():
        with running():
            order.append("the image is ready")
            yield

    def noted(method, key):
        if "addresses" not in order:
            order.append("addresses")
        return address(method, key)

    provider.running = building
    settings.setattr(tool, "signer", lambda: noted)
    assert tool.main(storage("container", tmp_path)) == 0
    assert {record["run"] for record in records(tmp_path, "storage")} == {
        run for run in tool.RUNS["storage"] if run.startswith("tigris/container/")}
    assert held == {}


def test_objects_are_deleted_after_a_failure_and_what_is_left_is_reported(bucket, fake, settings, tmp_path, capsys):
    held, address = bucket("no-overwrite")

    def behave(call):
        for item in list(call.arguments[1]["addresses"])[:3]:
            held[item.split(" ", 1)[1]] = b"written"
        raise ProviderError

    fake(behave)
    settings.setattr(tool, "signer", lambda: address)
    assert tool.main(storage("container", tmp_path)) == 1
    assert held == {} and "are left" not in capsys.readouterr().err
    assert tool.clean_up(["incoming/a", "incoming/b", "incoming/c"], lambda method, key: "http://127.0.0.1:9/" + key) == 3
    assert "3 objects are left under incoming/" in capsys.readouterr().err


# --- the containers (infra/modal_measure.py), with a stand-in for the SDK, which CI does not install ---------------------

class Image:
    """Notes how the image is built."""

    def __init__(self, name):
        self.name, self.groups, self.values = name, [], {}

    @classmethod
    def from_registry(cls, name):
        return cls(name)

    def dockerfile_commands(self, lines, context_dir, ignore):
        self.groups.append((lines, context_dir, ignore))
        return self

    def env(self, values):
        self.values.update(values)
        return self


class App:
    def __init__(self, name):
        self.name, self.options, self.app_id = name, {}, None

    @contextlib.contextmanager
    def run(self, environment_name):
        self.app_id, self.environment = "ap-1", environment_name
        with contextlib.suppress(KeyboardInterrupt):  # the real one goes on after Ctrl+C as if nothing had happened
            yield

    def keep(self, **options):
        def note(thing):
            self.options[thing.__name__] = options
            return thing
        return note

    cls = function = keep


@pytest.fixture
def app(monkeypatch):
    modal = types.ModuleType("modal")
    modal.Image, modal.App, modal.is_local = Image, App, lambda: True
    modal.enter = modal.exit = modal.method = lambda: lambda method: method
    monkeypatch.setitem(sys.modules, "modal", modal)
    loading = importlib.util.spec_from_file_location("modal_measure", ROOT / "infra/modal_measure.py")
    module = importlib.util.module_from_spec(loading)
    loading.loader.exec_module(module)
    return module


def test_the_provider_runs_the_app_in_the_test_environment_and_ctrl_c_ends_it(app, monkeypatch):
    for owner, name in ((threading, "excepthook"), (sys, "unraisablehook")):
        monkeypatch.setattr(owner, name, getattr(owner, name))  # put back afterwards
    monkeypatch.setattr(sys, "path", [*sys.path])
    silenced = []
    monkeypatch.setattr(tool.logging, "disable", silenced.append)
    monkeypatch.setitem(sys.modules, "modal_measure", app)
    monkeypatch.setenv("MODAL_ENVIRONMENT", "production")  # left over in the shell
    with tool.warnings.catch_warnings():
        provider = tool.Provider()
    assert provider.stop_command() is None and provider.function("pause") is app.pause
    assert silenced == [tool.logging.CRITICAL]  # what the client logs can name the account
    with pytest.raises(KeyboardInterrupt), provider.running():
        raise KeyboardInterrupt
    assert app.app.environment == "staging" and provider.stop_command().endswith(" modal app stop ap-1 --yes")


def test_every_container_has_the_settings_of_the_plan(app):
    assert app.app.name == "cytellect-measure" and app.app.options.keys() == {"Cpu", "pause", "trips"}
    limits = tool.Limits()
    for name, options in app.app.options.items():
        assert options == {"image": app.IMAGE, **limits.container,
                           **({"timeout": limits.pause} if name == "pause" else {})}


def test_the_image_takes_the_steps_of_the_shared_base(app):
    """`base` of infra/Dockerfile.python as it is, before it Fiji and after it the scripts."""
    text = (ROOT / "infra/Dockerfile.python").read_text("utf-8")
    base = text.split(" AS base\n", 1)[1].split("\nFROM ", 1)[0].splitlines()
    fiji, shared, rest = (lines for lines, _, _ in app.IMAGE.groups)
    assert app.IMAGE.name == "python:3.12.14-slim-bookworm" and shared == base
    assert "RUN uv sync --frozen --no-dev --no-editable" in shared
    assert fiji[-1] == "RUN python /app/scripts/fiji_setup.py /opt/fiji --platform linux-x64"
    assert "COPY engines/fiji /app/engines/fiji" in rest and rest[-1] == "ENTRYPOINT []"
    assert app.IMAGE.values.keys() == {"CYTELLECT_CODE_REVISION"}
    folder, = {folder for _, folder, _ in app.IMAGE.groups}
    for name in ("uv.lock", "packages/analysis/src/cytellect_analysis/engine.py", "services/api/src/cytellect_api/app.py",
                 "infra/runtime-entrypoint.py", "engines/fiji/CytellectEngine.java", "scripts/cloud_measure.py"):
        assert (folder / name).read_bytes() == (ROOT / name).read_bytes()
    assert {path.name for path in folder.iterdir()} == {
        "pyproject.toml", "uv.lock", "README.md", "LICENSE", "packages", "services", "engines", "infra", "scripts"}


def test_a_private_file_in_the_checkout_stays_out_of_the_image(app, monkeypatch, tmp_path):
    """An operator's Worker configuration names the account, and Git ignores it. Docker's own list does not."""
    for name, text in {".gitignore": "wrangler.toml\n", "services/a.py": "1", "services/wrangler.toml": "account",
                       "services/new.py": "2", "services/gone.py": "3"}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "services/a.py", "services/gone.py"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "services/gone.py").unlink()
    monkeypatch.setattr(app, "ROOT", tmp_path)
    folder = app.files_of([["COPY services /app/services", "RUN true"]])
    assert sorted(path.name for path in folder.rglob("*") if path.is_file()) == ["a.py", "new.py"]


def test_the_analysis_gets_what_the_plan_lists_and_nothing_of_the_provider(app):
    """K12-3 names the variables; the last two of its seven belong to the image it will use."""
    assert app.ANALYSIS.keys() == {
        "PATH", "HOME", "TMPDIR", "MPLCONFIGDIR", "TF_NUM_INTRAOP_THREADS", "TF_NUM_INTEROP_THREADS", "CYTELLECT_DATA_DIR",
        "CYTELLECT_FIJI_EXECUTABLE", "CYTELLECT_ENGINE_ASSETS", "CYTELLECT_FAST_PATHS"}
    assert app.ANALYSIS["CYTELLECT_DATA_DIR"] == "/work/data"
    assert app.ANALYSIS["CYTELLECT_FAST_PATHS"] == ""  # until K8 and K10 are in: then all three, with their preparation


BOOT = '{"python": 1.0, "fiji": 2.0, "answer": 3.0, "cpu": "Intel test", "fast_paths": ""}'


@pytest.fixture
def container(app, monkeypatch, tmp_path):
    """A container whose analysis process is the given program."""
    started = []
    popen = subprocess.Popen

    def begin(program):
        def start(command, env, user, group, cwd, **options):
            assert command[1:3] == ["/app/scripts/cloud_measure.py", "inside"] and user == group == 10001
            assert not any(name.startswith("MODAL") for name in env)
            return popen([sys.executable, "-c", program], **options)

        monkeypatch.setenv("MODAL_TOKEN_SECRET", "must not be handed on")
        monkeypatch.setattr(app, "WORK", tmp_path)
        monkeypatch.setattr(app.subprocess, "Popen", start)
        one = app.Cpu()
        one.start()
        started.append(one)
        return one

    yield begin
    for one in started:
        one.end()


def test_a_container_answers_with_its_start_and_its_result(container, tmp_path):
    result = tmp_path / "result"
    result.mkdir()
    (result / "manifest.json").write_bytes(b"{}")
    one = container(f"""
import json, sys
print({BOOT!r}, flush=True)
for line in sys.stdin:
    request = json.loads(line)
    seen = {{stain: open(path, "rb").read().decode() for stain, path in request["fields"][0]["files"].items()}}
    print(json.dumps({{"parts": {{"in_a_row": 1.0}}, "seen": seen, "result": {str(result)!r}}}), flush=True)
""")
    boot = one.run(time.time() + 60)
    assert boot["calls"] == 1 and boot["python"] == 1.0 and boot["loaded"] <= time.time()
    answer = one.run(time.time() + 60, {"set": "actd", "dataset": {}, "fields": [{"id": "a", "files": {"npm1": b"pixels"}}]})
    assert answer["files"] == {"manifest.json": b"{}"} and answer["seen"] == {"npm1": "pixels"}
    assert one.run(time.time() + 60)["calls"] == 3


def test_a_call_delivered_again_after_its_time_does_nothing(container, app):
    one = container(f"print({BOOT!r}, flush=True); input()")
    assert one.run(time.time() - 1) == {"code": "call_expired"} and one.boot is None
    assert app.pause(time.time() - 1) == app.trips(time.time() - 1, "network", {}) == {"code": "call_expired"}


@pytest.mark.parametrize("program, code", [
    ("raise SystemExit(1)", "analysis_process_ended"),
    ("print('not an answer', flush=True)", "container_failed"),
    ('print(\'{"code": "engine_not_started"}\', flush=True)', "engine_not_started"),
])
def test_a_container_never_raises(program, code, container):
    """After an exception the provider would start container after container for the same call."""
    one = container(program)
    assert one.run(time.time() + 60)["code"] == code
    assert one.run(time.time() + 60, {"set": "actd", "fields": []})["code"]


def test_a_container_whose_analysis_ended_starts_it_again(container, app, monkeypatch, tmp_path):
    """It is the idle container, so the next calls reach it: they must not fail in its place."""
    one = container(f"""
import json, sys
print({BOOT!r}, flush=True)
sys.stdin.readline()
if not list(__import__("pathlib").Path({str(tmp_path)!r}).glob("images-2")):
    raise SystemExit(1)
print(json.dumps({{"parts": {{}}}}), flush=True)
""")
    folders, launch = [], one.launch
    monkeypatch.setattr(one, "launch", lambda data: (folders.append(data), launch(data)))
    request = {"set": "actd", "fields": []}
    assert one.run(time.time() + 60, request)["code"] == "analysis_process_ended"
    assert one.run(time.time() + 60, request) == {"parts": {}, "fast_paths": "", "cpu": "Intel test"}
    assert folders == ["/work/data-2"]  # what the first left in its folder is no work of the second


def test_an_analysis_that_hangs_is_stopped_before_the_providers_limit(container, app, monkeypatch):
    monkeypatch.setitem(app.CPU, "timeout", 31)  # it stops 30 s before
    one = container("import time; time.sleep(600)")
    assert one.run(time.time() + 60)["code"] == "time_limit"
    assert one.process.wait(timeout=30) is not None


def test_a_program_that_cannot_start_is_a_code(app, monkeypatch, tmp_path):
    monkeypatch.setattr(app, "WORK", tmp_path)
    monkeypatch.setattr(app.subprocess, "Popen", lambda *args, **options: (_ for _ in ()).throw(OSError("no such file")))
    one = app.Cpu()
    one.start()
    assert one.run(time.time() + 60) == {"code": "analysis_process_ended", "loaded": app.LOADED, "calls": 1}
    one.stop()


def analysis(folder, fiji):
    """The real analysis process of a container, on this machine."""
    return subprocess.Popen(
        [sys.executable, "-W", "ignore", str(ROOT / "scripts/cloud_measure.py"), "inside", str(time.time())], text=True,
        encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, "TMPDIR": str(folder / "tmp"), "MPLCONFIGDIR": str(folder / "matplotlib"),
             "CYTELLECT_DATA_DIR": str(folder / "data"), "CYTELLECT_FIJI_EXECUTABLE": fiji, "CYTELLECT_FAST_PATHS": ""})


def test_the_analysis_process_says_that_its_engine_did_not_start(tmp_path):
    process = analysis(tmp_path, str(tmp_path / "no-fiji"))
    out, _ = process.communicate(timeout=120)
    answer, = [json.loads(line) for line in out.splitlines()]
    assert answer["code"] == "engine_not_started" and answer["fast_paths"] == "" and process.returncode == 0


@pytest.mark.fiji
def test_a_container_measures_a_public_image_and_gets_the_baseline(tmp_path, monkeypatch):
    """What the paid containers run, on this machine with the real engine: a cold start in parts, then one registered
    image of `actd`, whose outlines and values are those of the baseline (E1-1)."""
    fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not fiji:
        pytest.skip("Real Fiji runtime not configured; this check has NOT passed")
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import baseline

    dataset, prepared = baseline.images("actd", tmp_path / "cache")
    dataset = {**dataset, "scenario": {**dataset["scenario"], "background": "none"}}  # one image has no comparison
    process = analysis(tmp_path, fiji)
    try:
        boot = json.loads(process.stdout.readline())
        assert boot.get("code") is None and all(boot[name] > 0 for name in ("python", "fiji", "answer"))
        field = {**prepared[0], "files": {stain: str(path) for stain, path in prepared[0]["files"].items()}}
        process.stdin.write(json.dumps({"set": "actd", "dataset": dataset, "fields": [
            {key: field[key] for key in ("id", "metadata", "files")}]}) + "\n")
        process.stdin.flush()
        answer = json.loads(process.stdout.readline())
    finally:
        process.stdin.close()
        process.wait(timeout=60)
    assert answer.get("code") is None
    parts = answer["parts"]
    regions = [parts[region] for region in ("nuclei", "nucleoli", "nucleoplasm")]
    assert all(regions) and sum(regions) <= parts["in_a_row"] and parts["nuclei_cpu"] > 0 and answer["peak_rss_mb"] > 100
    summary, report = baseline.compare(baseline.load(baseline.BASELINE), baseline.load(Path(answer["result"])), "cpu", True)
    assert report.found == [] and summary["recorded fields"] == {"actd": "1 of 18"}
