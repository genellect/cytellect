"""The images of the Web service, built and started as Cloud Run starts them (infra/Dockerfile.python, stages cloud-api and
cloud-check). Needs Docker: CYTELLECT_TEST_CLOUD_IMAGE and CYTELLECT_TEST_CLOUD_CHECK_IMAGE name the two (CONTRIBUTING.md)."""

import json
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scan_secrets  # noqa: E402
from test_cloud_release import rendered, settings_of  # noqa: E402

IMAGE = os.environ.get("CYTELLECT_TEST_CLOUD_IMAGE", "")
CHECK_IMAGE = os.environ.get("CYTELLECT_TEST_CLOUD_CHECK_IMAGE", "")
pytestmark = pytest.mark.skipif(not IMAGE, reason="CYTELLECT_TEST_CLOUD_IMAGE is not set")
# Port 9 of the container answers nobody.
ADDRESS = "postgresql+psycopg://service:a-password@127.0.0.1:9/none?sslmode=require"
# As small as Cloud Run makes it (infra/cloud/run/api.json), without a network, and with a root that cannot be written to: a file
# that the service puts elsewhere than in /tmp is found here.
CONTAINER = ["--network", "none", "--read-only", "--tmpfs", "/tmp:size=512m", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges", "--memory", "2g", "--cpus", "1"]


def docker(*arguments, **options):
    return subprocess.run(["docker", *arguments], check=True, capture_output=True, text=True, encoding="utf-8", **options).stdout


def inside(code, image=None):
    """What Python in the image prints, as its own user."""
    return json.loads(docker("run", "--rm", *CONTAINER, "--entrypoint", "python", image or IMAGE, "-c", code))


@pytest.fixture(scope="module")
def described():
    return json.loads(docker("inspect", IMAGE))[0]["Config"]


@pytest.fixture(scope="module")
def commit(described):
    [value] = [entry.split("=", 1)[1] for entry in described["Env"] if entry.startswith("CYTELLECT_CODE_REVISION=")]
    assert re.fullmatch("[0-9a-f]{40}", value)
    return value


# Asked from inside. The service listens to every address of the container: Cloud Run does not come to 127.0.0.1.
ASK = """
import json, sys, urllib.error, urllib.request
try:
    answer = urllib.request.urlopen("http://127.0.0.2:8080" + sys.argv[1], timeout=30)
except urllib.error.HTTPError as refused:
    answer = refused
print(json.dumps([answer.status, dict(answer.headers), json.load(answer)]))
"""


def test_it_answers_and_stops_as_cloud_run_wants(commit):
    """With the settings of staging and a database that does not answer."""
    settings = settings_of(rendered("api"), ADDRESS)
    names = [part for name in settings for part in ("-e", name)]
    started = docker("run", "-d", *CONTAINER, *names, IMAGE, env={**os.environ, **settings}).strip()

    def ask(path):
        return json.loads(docker("exec", started, "python", "-c", ASK, path))

    try:
        until = time.monotonic() + 120  # As long as Cloud Run waits (startupProbe).
        while True:
            try:
                status, headers, _ = ask("/v1/health")
                break
            except subprocess.CalledProcessError:  # It does not listen yet.
                assert docker("inspect", "--format", "{{.State.Running}}", started) == "true\n", docker("logs", started)
                assert time.monotonic() < until, "no answer"
                time.sleep(0.5)
        assert (status, headers["x-cytellect-version"], "server" in headers) == (200, commit, False)
        status, _, answer = ask("/v1/ready")
        assert (status, answer) == (503, {"detail": "database_unreachable"})
        docker("stop", "-t", "10", started)
        assert docker("inspect", "--format", "{{.State.ExitCode}} {{.State.OOMKilled}}", started) == "0 false\n"
        logs = subprocess.run(["docker", "logs", started], capture_output=True, text=True, check=True)
        assert "a-password" not in logs.stdout + logs.stderr
    finally:
        docker("rm", "-f", started)


def test_its_user_can_change_nothing_that_it_runs(described):
    assert described["User"] == "10001"
    # Cloud Run runs an image whose user has no name as root.
    found = inside("""
import json, os, pwd
paths = [path for start in ("/app", "/opt", "/usr", "/etc", "/bin/.", "/lib/.") for root, _, files in os.walk(start)
         for path in (root, *(os.path.join(root, name) for name in files)) if not os.path.islink(path)]
print(json.dumps({"user": os.getuid(), "group": os.getgid(), "name": pwd.getpwuid(os.getuid()).pw_name, "looked": len(paths) > 20000,
                  "open": [path for path in paths if os.stat(path).st_uid == os.getuid() or os.stat(path).st_mode & 0o002]}))
""")
    assert found == {"user": 10001, "group": 10001, "name": "app", "looked": True, "open": []}


def test_its_settings_are_public_and_no_key_has_a_place_there(described):
    """contracts.md §2 and tests.md CO-07. The base image brings the others."""
    names = {entry.split("=", 1)[0] for entry in described["Env"]}
    assert {name for name in names if name.startswith(("CYTELLECT_", "MODAL_"))} == {
        "CYTELLECT_CODE_REVISION", "CYTELLECT_RUNTIME", "CYTELLECT_DATA_DIR"}
    assert names - {"CYTELLECT_CODE_REVISION", "CYTELLECT_RUNTIME", "CYTELLECT_DATA_DIR"} == {
        "PATH", "TMPDIR", "MPLCONFIGDIR", "PYTHONDONTWRITEBYTECODE", "PYTHONUNBUFFERED", "LANG", "PYTHON_VERSION", "PYTHON_SHA256", "GPG_KEY"}


CONTENT = """
import importlib.metadata, importlib.util, json, os, pathlib, re, shutil
import cytellect_api.app, numpy, psycopg, sqlalchemy

def compiled(module):
    path = importlib.util.cache_from_source(module.__file__)
    return os.path.exists(path) and open(path, "rb").read(8)[4:] == bytes([1, 0, 0, 0])  # Does not name the time of its source.

print(json.dumps({
    "packages": {package.metadata["Name"]: package.version for package in importlib.metadata.distributions()},
    "commands": [name for name in ("uv", "pip", "pip3", "gcc", "cc", "make", "git", "curl", "wget", "node", "java", "pytest", "docker")
                 if shutil.which(name)],
    "app": sorted(os.listdir("/app")),
    "engines": [os.path.join(root, name) for root, _, files in os.walk("/") if not root.startswith(("/proc", "/sys"))
                for name in files if name.endswith((".jar", ".pt", ".safetensors", ".onnx"))],
    "compiled": [compiled(module) for module in (cytellect_api.app, numpy, sqlalchemy)],
    "not_compiled": [path.name for path in pathlib.Path(os.__file__).parent.glob("*.py")
                     if not os.path.exists(importlib.util.cache_from_source(path))],
    "notes": [str(file) for package in importlib.metadata.distributions() for file in package.files
              if file.name in ("uv_cache.json", "direct_url.json", "INSTALLER")],
    "libraries": sorted({file.name for package in importlib.metadata.distributions() for file in package.files if ".libs/" in str(file)}),
    "texts": sorted({text for text in re.findall(r"; its text: (/\\S+)", open("/app/THIRD_PARTY_NOTICES.txt").read()) if os.path.isfile(text)}),
    "driver": psycopg.pq.__impl__,
    "authorities": open("/etc/ssl/certs/ca-certificates.crt").read().count("BEGIN CERTIFICATE"),
    "notices": open("/app/THIRD_PARTY_NOTICES.txt").read(),
}))
"""


@pytest.fixture(scope="module")
def content():
    return inside(CONTENT)


def test_it_holds_the_api_and_nothing_to_build_or_to_detect_cells_with(content):
    development = {re.split("[<>=]", name)[0] for name in tomllib.loads(
        (ROOT / "pyproject.toml").read_text(encoding="utf-8"))["dependency-groups"]["dev"]}
    assert {"pytest", "mypy", "ruff"} <= development
    assert not {name.lower() for name in content["packages"]} & {*development, "uv", "pip", "setuptools", "torch", "cellpose"}
    assert (content["commands"], content["engines"]) == ([], [])
    assert content["app"] == ["LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_SOURCES.json", "runtime-entrypoint.py"]


def test_it_reaches_the_database_of_production(content):
    """With the driver that brings its own libpq, and the authorities at the place that config.is_cloud_database asks for."""
    assert content["driver"] == "binary" and content["authorities"] > 100


def test_it_starts_from_compiled_modules_and_names_no_time_of_its_build(content):
    """Compiled modules take two thirds off the start. A note of the time would make each build another image."""
    assert (content["compiled"], content["not_compiled"], content["notes"]) == ([True] * 3, [], [])


def test_its_notices_name_everything_in_it(content, commit):
    """docs/oss.md: with the license and the place of the source."""
    packages = content["notices"].split("Python packages\n")[1].split("Debian packages\n")[0]
    assert dict(re.findall(r"^- (\S+) (\S+)$", packages, re.MULTILINE)) == content["packages"]
    for line in (r"^  License: ", r"^  Source: https://"):
        assert len(re.findall(line, packages, re.MULTILINE)) == len(content["packages"])
    assert f"/tree/{commit}\n" in content["notices"] and "LGPL-3.0-only" in packages
    debian = docker("run", "--rm", *CONTAINER, "--entrypoint", "dpkg-query", IMAGE, "-W", "-f", "- ${Package} ${Version}\\n")
    assert len(debian.splitlines()) > 50 and set(debian.splitlines()) <= set(content["notices"].splitlines())


def test_its_notices_name_the_libraries_inside_the_packages_and_what_others_made_in_ours(content):
    notices = content["notices"]
    assert len(content["libraries"]) > 50 and all(f"\n    {name}\n" in notices for name in content["libraries"])
    # The source of exactly this build of each library whose license asks for it.
    asking = [name for name in content["libraries"] if re.match("lib(crypt|keyutils|quadmath)-", name)]
    places = [notices.split(f"\n    {name}\n")[1].split("\n    lib")[0] for name in asking]
    assert len(asking) >= 5 and all("      Source: https://" in place for place in places)
    # Their texts, where the packages bring none: of Debian's packages in the image, or in the list itself.
    texts = set(re.findall(r"; its text: (\S+)", notices))
    assert {text for text in texts if text.startswith("/")} == set(content["texts"])
    assert all(f"\n{text}\n\n" in notices.split("\nLicense texts\n")[1] for text in texts - set(content["texts"]))
    ours = notices.split("\n- cytellect ")[1].split("\n- ")[0]
    assert ours.count("      License: OFL-1.1") >= 2 and "BBBC013-A01-draq.tif\n      License: CC-BY-3.0" in ours


def test_no_secret_is_in_what_anyone_can_download(tmp_path, monkeypatch):
    """In no layer that the build added to its base image, also not in one that a later step hides, in no setting, and in no step."""
    cache = os.environ.get("CYTELLECT_GITLEAKS_TEST_CACHE")
    if not cache:
        pytest.skip("set CYTELLECT_GITLEAKS_TEST_CACHE to scan with the pinned external tool")
    images, scanned, added = [name for name in (IMAGE, CHECK_IMAGE) if name], set(), scan_secrets.added

    def noted(*arguments):
        for name, file in added(*arguments):
            scanned.add(name)
            yield name, file

    monkeypatch.setattr(scan_secrets, "added", noted)
    saved = tmp_path / "images.tar"
    docker("save", "--output", str(saved), *images)
    try:
        receipt = scan_secrets.scan_images(saved, Path(cache))
    finally:
        saved.unlink()
    assert (receipt["images"]["count"], receipt["images"]["rules"]) == (len(images), {})
    # All that is not public already: our own packages, what the build wrote, and the tests beside them.
    site = "opt/venv/lib/python3.12/site-packages/"
    assert {"settings", "etc/passwd", "app/LICENSE", "app/THIRD_PARTY_NOTICES.txt", "app/THIRD_PARTY_SOURCES.json", "opt/venv/bin/cytellect", "opt/venv/pyvenv.cfg",
            *(f"{site}cytellect_{name}.py" for name in ("api/app", "analysis/options", "worker/main", "showcase/__init__")),
            *(("app/tests/test_concurrent_actions.py", "app/scripts/cloud_measure.py") if CHECK_IMAGE else ())} <= scanned
    assert not {name for name in scanned if name.startswith((site + "numpy/", site + "psycopg_binary/", "usr/share/"))}
    assert receipt["images"]["public_files"] > 5000 > receipt["images"]["files_scanned"]


@pytest.mark.skipif(not CHECK_IMAGE, reason="CYTELLECT_TEST_CLOUD_CHECK_IMAGE is not set")
def test_the_image_beside_it_runs_the_tests_of_its_database_and_the_measurement():
    """As the runbook calls it (docs/drafts/cloud-migration/runbooks.md §14 and §18), here on SQLite, and with nothing to measure."""
    run = ["run", "--rm", "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "4g"]
    ran = docker(*run, CHECK_IMAGE, "pytest", "-q", "tests/test_concurrent_actions.py", "--collect-only")
    assert re.search(r"^tests/test_concurrent_actions\.py::test_\w+", ran, re.MULTILINE)
    assert "network" in docker(*run, CHECK_IMAGE, "python", "scripts/cloud_measure.py", "--help")
    names, notices, images = inside("""
import importlib.metadata, json
print(json.dumps([[package.metadata["Name"] for package in importlib.metadata.distributions()],
                  open("/app/THIRD_PARTY_NOTICES.txt").read(), json.load(open("/app/fixtures/public/allowlist.json"))]))
""", CHECK_IMAGE)
    assert {"pytest", "httpx"} <= set(names) and not {"mypy", "ruff", "pip-audit", "uv"} & set(names)
    assert all(f"\n- {name} " in notices for name in names) and "fixtures/public/allowlist.json" in notices
    assert images["fixtures/public/bbbc013/A01-dapi.tif"]["license"] == "CC-BY-3.0"
