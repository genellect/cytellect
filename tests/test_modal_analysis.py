"""The Modal app of the analysis containers (infra/modal_analysis.py), loaded as the deployment loads it. Nothing is sent to Modal."""

import importlib.util
import json
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GIVEN = {"CYTELLECT_WORKER_IMAGE": f"ghcr.io/somebody/an-image@sha256:{'0' * 64}", "REGISTRY_USERNAME": "somebody", "REGISTRY_PASSWORD": "a-password",
         "CYTELLECT_CODE_REVISION": "0" * 40, "CYTELLECT_CPU_CONTAINERS": "9", "CYTELLECT_GPU_CONTAINERS": "4",
         "CYTELLECT_DISPATCH_MODE": "push"}
# In the place of the runner: answers each line with what it got, and ends when it is told to.
ANSWERS = """
import json, os, signal, sys
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
for line in sys.stdin:
    asked = json.loads(line)
    if asked["ticket"] == "dies":
        sys.exit(1)
    open(sys.argv[1], "a").write(json.dumps([asked, sorted(os.environ)]) + "\\n")
    print(asked["ticket"] if asked["ticket"] in ("refused", "failed") else "ok", flush=True)
"""


@pytest.fixture
def load(monkeypatch):
    """The module, and what it asks Modal for."""
    modal = pytest.importorskip("modal")

    def loaded(**given):
        for name in GIVEN:
            monkeypatch.delenv(name, raising=False)
        for name, value in given.items():
            monkeypatch.setenv(name, value)
        options, images, place = [], [], modal.App.cls
        monkeypatch.setattr(modal.App, "cls", lambda app, **asked: options.append(asked) or place(app, **asked))
        read = modal.Image.from_registry
        monkeypatch.setattr(modal.Image, "from_registry", lambda tag, **asked: images.append((tag, asked)) or read(tag, **asked))
        specification = importlib.util.spec_from_file_location("modal_analysis_tried", ROOT / "infra/modal_analysis.py")
        module = importlib.util.module_from_spec(specification)
        monkeypatch.setitem(sys.modules, specification.name, module)
        specification.loader.exec_module(module)
        module.asked, module.asked_gpu, module.images = *options, images
        return module

    return loaded


def test_a_container_costs_what_is_asked_for_and_none_waits(load):
    module = load(**GIVEN)
    asked = {name: value for name, value in module.asked.items() if name != "image"}
    assert asked == {"cpu": (1.0, 1.0), "memory": (4096, 5120), "max_containers": 9, "min_containers": 0, "buffer_containers": 0, "retries": 0,
                     "scaledown_window": 10, "timeout": 15000, "startup_timeout": 180, "restrict_modal_access": True}
    gpu = {name: value for name, value in module.asked_gpu.items() if name != "image"}
    assert gpu == {**asked, "timeout": 600, "gpu": "L40S", "cpu": (2.0, 2.0), "memory": (8192, 10240), "max_containers": 4}
    [(tag, about), (published, about_gpu)] = module.images
    assert tag == GIVEN["CYTELLECT_WORKER_IMAGE"] and about["secret"] is not None
    assert published == module.GPU_IMAGE and "secret" not in about_gpu
    assert load(**{**GIVEN, "CYTELLECT_GPU_CONTAINERS": "0"}).asked_gpu["max_containers"] == 1  # Modal takes no 0, and nothing asks.
    assert load(**{**GIVEN, "CYTELLECT_DISPATCH_MODE": "pull"}).asked_gpu["timeout"] == 1200


def test_the_gpu_image_starts_from_the_published_digest_and_has_the_packages_of_the_other(load, monkeypatch):
    source = (ROOT / "infra/modal_analysis.py").read_text(encoding="utf-8")
    [published] = re.findall(r'^IMAGE = "([^"]+)"$', (ROOT / "infra/modal_cellpose.py").read_text(encoding="utf-8"), re.M)
    assert re.findall(r'^GPU_IMAGE = "([^"]+)"$', source, re.M) == [published]
    stage = (ROOT / "infra/Dockerfile.python").read_text(encoding="utf-8").split(" AS cloud-packages\n")[1].split("\nFROM ")[0]
    lines = [line for line in re.sub(r" \\\n\s*", " ", stage).splitlines() if re.match("(ENV|RUN|COPY) ", line)]
    placed, image = [], pytest.importorskip("modal").Image
    real = image.dockerfile_commands
    monkeypatch.setattr(image, "dockerfile_commands", lambda self, commands, **asked: placed.extend(commands) or real(self, commands, **asked))
    load(**GIVEN)
    assert len(lines) == 6 and any("compileall" in line for line in lines) and [line for line in lines if line not in placed] == []


def test_the_times_of_a_container_are_longer_than_those_of_a_job(load):
    from cytellect_api.cloud import job_queue
    from cytellect_worker.cloud import runner

    usual = max(job_queue.run_seconds(stage, images) for stage in ("main", "gpu") for images in (1, 100, None))
    pushed, pulled = load(**GIVEN), load(**{**GIVEN, "CYTELLECT_DISPATCH_MODE": "pull"})
    for name, longest in (("asked", job_queue.LONGEST_IMPORT), ("asked", job_queue.LONGEST_SEARCH), ("asked_gpu", usual)):  # imports are read without a GPU
        assert getattr(pushed, name)["timeout"] >= longest + runner.OVER_SECONDS
        assert getattr(pulled, name)["timeout"] >= runner.PULL_SECONDS + longest


def test_the_longest_start_with_a_gpu_is_in_what_a_job_can_cost(load):
    from cytellect_api.cloud import job_queue

    module = load(**GIVEN)
    assert job_queue.ACCEPT_SECONDS >= module.asked_gpu["startup_timeout"] > module.SERVER_SECONDS


@pytest.mark.parametrize("without", sorted(GIVEN))
def test_it_is_not_placed_without_what_it_needs(load, without):
    with pytest.raises(SystemExit, match=f"modal_analysis_settings_missing: {without}"):
        load(**{name: value for name, value in GIVEN.items() if name != without})


def test_it_is_not_placed_with_an_image_that_can_change(load):
    with pytest.raises(SystemExit, match="needs_a_digest"):
        load(**{**GIVEN, "CYTELLECT_WORKER_IMAGE": "ghcr.io/somebody/an-image:latest"})


@pytest.mark.parametrize("mode", ["push", "pull", "off", "Pull", "pull ", "both"])
def test_it_is_placed_with_the_ways_to_get_jobs_that_the_api_knows(load, mode):
    """Another one would give the containers the shorter time without a word."""
    from cytellect_api.config import CLOUD_OPTIONAL

    given = {**GIVEN, "CYTELLECT_DISPATCH_MODE": mode}
    if CLOUD_OPTIONAL["CYTELLECT_DISPATCH_MODE"](mode, "staging"):
        assert load(**given).asked_gpu["timeout"] == (1200 if mode == "pull" else 600)
    else:
        with pytest.raises(SystemExit, match="modal_analysis_dispatch_mode_unknown"):
            load(**given)


@pytest.fixture
def container(load, tmp_path, monkeypatch):
    """The object that Modal makes in a container, with another program in the place of the runner."""
    module = load(**GIVEN)
    real, log = module.subprocess.Popen, tmp_path / "asked.jsonl"

    def begin(command, *, user, group, extra_groups, cwd, **options):
        assert command == ["/opt/venv/bin/python", "-m", "cytellect_worker.cloud.runner"] and (user, group, extra_groups, cwd) == (10001, 10001, [], "/work")
        return real([sys.executable, "-c", ANSWERS, str(log)], **options)

    monkeypatch.setattr(module.subprocess, "Popen", begin)
    monkeypatch.setenv("MODAL_TASK_SECRET", "of Modal")
    monkeypatch.setenv("CYTELLECT_FAST_PATHS", "measurement")
    # Without Modal's wrapper: its methods are called as those of any object.
    made = plain(module.Cpu, module.Container)
    yield made, log, module
    made.stop()


def plain(placed, base):
    return type("Plain", (base,), {name: getattr(part, "raw_f", part) for name, part in vars(placed._get_user_cls()).items()
                                   if name in ("start", "run", "pull", "stop")})()


def test_the_runner_sees_nothing_of_modal_and_the_start_is_counted_once(container):
    made, log, module = container
    made.start()
    made.run("a ticket", "https://app.example")
    made.pull("another", "https://app.example")
    (first, names), (second, _) = [json.loads(line) for line in log.read_text().splitlines()]
    assert first.pop("boot_seconds") > 0 and first == {"ticket": "a ticket", "base": "https://app.example"}
    assert second == {"ticket": "another", "base": "https://app.example", "pull": True, "boot_seconds": 0}
    assert not [name for name in names if name.startswith("MODAL")] and {*names} <= {*module.HANDED_ON, "LC_CTYPE"}
    assert {"CYTELLECT_FAST_PATHS", "CYTELLECT_WORKER_IMAGE"} <= {*names}


def test_a_runner_that_ended_is_no_error_and_the_next_job_has_another_one(container, capsys):
    made, log, _ = container
    made.start()
    made.run("dies", "https://app.example")
    made.process.wait(10)
    made.run("a ticket", "https://app.example")
    assert [json.loads(line)["answer"] for line in capsys.readouterr().out.splitlines()] == ["none", "ok"] and len(log.read_text().splitlines()) == 1


def test_a_runner_that_does_not_start_is_no_error(container, monkeypatch, capsys):
    made, _, module = container
    monkeypatch.setattr(module.subprocess, "Popen", lambda *_arguments, **_options: (_ for _ in ()).throw(FileNotFoundError("/a/path")))
    made.start()
    made.run("a ticket", "https://app.example")
    said = capsys.readouterr().out
    assert '"none"' in said and "/a/path" not in said


def test_a_server_that_did_not_start_is_started_again_for_the_next_job(load, monkeypatch):
    """Whatever was answered in between: for a ticket that was refused, or without a job, nobody needed it."""
    module, begun, asked = load(**GIVEN), [], []
    made = plain(module.Gpu, module.GpuContainer)
    comes_up = iter([False, False, False, True])
    monkeypatch.setattr(made, "begin_server", lambda: begun.append(1) or next(comes_up), raising=False)
    monkeypatch.setattr(made, "begin", lambda: None)
    monkeypatch.setattr(module.Container, "ask", lambda self, **said: asked.append(len(begun)) or said["ticket"])
    made.start()
    for answer in ("refused", "ok", "ok", "ok"):
        made.pull(answer, "https://app.example")
    assert asked == [2, 3, 4, 4] and not made.stale


SERVER = """
import http.server, sys, time
class Answers(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404); self.end_headers()
    def log_message(self, *_): pass
time.sleep(0.3)
server = http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Answers)
server.serve_forever()
"""


def test_the_container_with_a_gpu_waits_for_its_server_and_starts_it_again_for_the_job_after_a_failure(load, tmp_path, monkeypatch):
    import socket

    module = load(**GIVEN)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    monkeypatch.setattr(module, "GPU_SERVER", f"http://127.0.0.1:{port}")
    real, servers, log = module.subprocess.Popen, [], tmp_path / "asked.jsonl"

    def begin(command, *, user, group, extra_groups, cwd, env, **options):
        assert (user, group, extra_groups) == (10001, 10001, []) and not [name for name in env if name.startswith("MODAL_")]
        if command[-1].endswith("server.py"):
            assert env["CYTELLECT_REQUIRE_GPU"] == "1" and env["CYTELLECT_CELLPOSE_HOST"] == "127.0.0.1"
            servers.append(real([sys.executable, "-c", SERVER, str(port)], env=env))
            return servers[-1]
        return real([sys.executable, "-c", ANSWERS, str(log)], env=env, **options)

    monkeypatch.setattr(module.subprocess, "Popen", begin)
    monkeypatch.setenv("MODAL_TASK_SECRET", "of Modal")
    made = plain(module.Gpu, module.GpuContainer)
    begun = time.monotonic()
    made.start()
    try:
        assert time.monotonic() - begun > 0.3 and made.boot_seconds > 0
        made.run("a ticket", "https://app.example")
        assert len(servers) == 1 and servers[0].poll() is None
        made.run("refused", "https://app.example")
        made.run("another", "https://app.example")
        assert len(servers) == 1  # Nothing was calculated for a ticket that was refused.
        for number, how in enumerate(("dies", "failed"), 1):
            made.run(how, "https://app.example")
            assert len(servers) == number and servers[-1].poll() is None  # Nobody may come any more.
            made.pull("the next", "https://app.example")
            assert len(servers) == number + 1 and servers[-2].poll() is not None and servers[-1].poll() is None
        paid = [(asked["ticket"], asked["boot_seconds"] > 0.3) for asked, _ in map(json.loads, log.read_text().splitlines())]
        assert paid == [("a ticket", True), ("refused", False), ("another", False), ("the next", True), ("failed", False), ("the next", True)]
        made.run("failed", "https://app.example")
    finally:
        made.stop()
    assert len(servers) == 3 and servers[-1].wait(10) is not None
