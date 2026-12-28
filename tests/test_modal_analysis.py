"""The Modal app of the analysis containers (infra/modal_analysis.py), loaded as the deployment loads it. Nothing is sent to Modal."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GIVEN = {"CYTELLECT_WORKER_IMAGE": f"ghcr.io/somebody/an-image@sha256:{'0' * 64}", "REGISTRY_USERNAME": "somebody", "REGISTRY_PASSWORD": "a-password",
         "CYTELLECT_CPU_CONTAINERS": "9", "CYTELLECT_DISPATCH_MODE": "push"}
# In the place of the runner: answers each line with what it got, and ends when it is told to.
ANSWERS = """
import json, os, signal, sys
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
for line in sys.stdin:
    asked = json.loads(line)
    if asked["ticket"] == "dies":
        sys.exit(1)
    open(sys.argv[1], "a").write(json.dumps([asked, sorted(os.environ)]) + "\\n")
    print("ok", flush=True)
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
        module.asked, module.images = options[0], images
        return module

    return loaded


def test_a_container_costs_what_is_asked_for_and_none_waits(load):
    module = load(**GIVEN)
    asked = {name: value for name, value in module.asked.items() if name != "image"}
    assert asked == {"cpu": (1.0, 1.0), "memory": (4096, 5120), "max_containers": 9, "min_containers": 0, "buffer_containers": 0, "retries": 0,
                     "scaledown_window": 10, "timeout": 600, "startup_timeout": 180, "restrict_modal_access": True}
    [(tag, about)] = module.images
    assert tag == GIVEN["CYTELLECT_WORKER_IMAGE"] and about["secret"] is not None
    assert load(**{**GIVEN, "CYTELLECT_DISPATCH_MODE": "pull"}).asked["timeout"] == 1200


def test_the_times_of_a_container_are_longer_than_those_of_a_job(load):
    from cytellect_api.cloud import job_queue
    from cytellect_worker.cloud import runner

    longest = max(job_queue.run_seconds(stage, images) for stage in ("main", "gpu") for images in (1, 100, None))
    assert load(**GIVEN).asked["timeout"] > longest
    assert load(**{**GIVEN, "CYTELLECT_DISPATCH_MODE": "pull"}).asked["timeout"] >= runner.PULL_SECONDS + longest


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
        assert load(**given).asked["timeout"] == (1200 if mode == "pull" else 600)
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
    made = type("Plain", (), {name: (part.raw_f if hasattr(part, "raw_f") else part) for name, part in vars(user_class(module)).items()
                              if name in ("start", "_begin", "_ask", "run", "pull", "stop")})()
    yield made, log, module
    made.stop()


def user_class(module):
    return module.Cpu._get_user_cls()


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
