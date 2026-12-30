"""The settings of the Web service's environments, which stand in this repository (scripts/cloud_release.py, infra/cloud/run):
each setting that the code needs comes from one place, no other setting is given, and nothing private is in a file."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest
from cytellect_analysis import options
from cytellect_api import config
from cytellect_api.cloud import start

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cloud_release  # noqa: E402

FILES = {name: ROOT / f"infra/cloud/run/{name}.json" for name in ("api", "migrate", "nightly")}
RELAY = ROOT / "services/proposal-worker/wrangler.staging.json"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
GIVEN = {"CLOUD_APP_ORIGIN": "https://app.example", "CLOUD_IMAGE": "registry.example/api@sha256:" + "0" * 64, "CLOUD_COMMIT": COMMIT,
         "CLOUD_API_ACCOUNT": "api@accounts.example", "CLOUD_JOBS_ACCOUNT": "jobs@accounts.example", "CLOUD_SERVING": "none",
         "CLOUD_REVISION": "cytellect-api-new", "CLOUD_DISPATCH_MODE": "pull", "CLOUD_CPU_CONTAINERS": "7", "CLOUD_GPU_CONTAINERS": "3"}
# The public key is the example of RFC 8037.
IDENTITY_KEYS = '{"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "example", "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"}]}'
ADDRESS = "postgresql+psycopg://service:a-password@db.invalid/cytellect"
STORAGE = {"CYTELLECT_OBJECT_ENDPOINT": "https://storage.example", "CYTELLECT_OBJECT_BUCKET": "bucket-1",
           "CYTELLECT_OBJECT_ACCESS_KEY_ID": "an-id", "CYTELLECT_OBJECT_SECRET_ACCESS_KEY": "a-password"}
SAFE = {"staging": "?sslmode=require", "production": "?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt"}
# What the service needs in one environment alone, or runs without.
STAGING_ALONE = {"CYTELLECT_RETENTION_SECONDS"}
NOT_REQUIRED = {"CYTELLECT_RUNTIME": "says that this is the service", "CYTELLECT_FAST_PATHS": "the new ways to calculate, contracts.md §1",
                "CYTELLECT_IDENTITY_KEYS": "who asks: required from W06-1 of the plan",
                **dict.fromkeys(("CYTELLECT_DISPATCH_MODE", "CYTELLECT_CPU_CONTAINERS", "CYTELLECT_GPU_CONTAINERS"),
                                "the same for the API as for the containers that are placed (scripts/cloud_place.sh)"),
                "MODAL_ENVIRONMENT": "read by the library that asks for a container (K12-3 of the plan)"}


def rendered(name, environment="staging", **values):
    return cloud_release.render(json.loads(FILES[name].read_text(encoding="utf-8")), {**GIVEN, "CLOUD_ENVIRONMENT": environment, **values})


def task(document):
    """What the containers of a service or a job are made of."""
    spec = document["spec"]["template"]["spec"]
    return spec if "containers" in spec else spec["template"]["spec"]


def settings_of(document, address):
    """The environment variables of its container, where the database is at `address`: what the file says, and the keys as one
    text for each store."""
    stores = {"cytellect-api": {"CYTELLECT_DATABASE_URL": address, "CYTELLECT_IDENTITY_KEYS": IDENTITY_KEYS, "CYTELLECT_TICKET_KEY": "A" * 43,
                                "CYTELLECT_BUDGET_USD": '{"staging": 1, "production": 1}',
                                "CYTELLECT_MAINTENANCE_CALLERS": "tick@example.invalid", **STORAGE},
              "cytellect-jobs": {"CYTELLECT_DATABASE_DIRECT_URL": address}}
    assert {store: set(kept) for store, kept in stores.items()} == {store: set(names) for store, names in cloud_release.SECRETS.items()}
    [container] = task(document)["containers"]
    return {entry["name"]: entry["value"] if "value" in entry else json.dumps(stores[entry["valueFrom"]["secretKeyRef"]["name"]])
            for entry in container["env"]}


def image_settings():
    """Those that the image brings (infra/Dockerfile.python)."""
    stage = (ROOT / "infra/Dockerfile.python").read_text(encoding="utf-8").split(" AS cloud-api\n")[1].split("\nFROM ")[0]
    lines = "\n".join(re.findall(r"^ENV (?:.*\\\n)*.*$", stage, re.MULTILINE))
    return dict(re.findall(r"(CYTELLECT_\w+)=(\S+)", lines))


def sources(document):
    """Where each setting of a container comes from. A name that comes twice is there twice."""
    [container] = task(document)["containers"]
    plain = [(entry["name"], "the file") for entry in container["env"] if entry.keys() == {"name", "value"}]
    held = {entry["name"]: entry["valueFrom"]["secretKeyRef"]["name"] for entry in container["env"] if "valueFrom" in entry}
    assert set(held) <= set(start.SECRETS) and len(plain) + len(held) == len(container["env"])
    assert [entry for entry in container["env"] if "valueFrom" in entry] == [
        {"name": name, "valueFrom": {"secretKeyRef": {"name": store, "key": "latest"}}} for name, store in held.items()]
    kept = [(name, store) for store in held.values() for name in cloud_release.SECRETS[store]]
    return [*((name, "the image") for name in image_settings()), *plain, *kept]


@pytest.mark.parametrize("environment", cloud_release.ENVIRONMENTS)
@pytest.mark.parametrize("name", FILES)
def test_every_setting_that_the_code_needs_comes_from_one_place_and_no_other_is_given(name, environment):
    """A setting that is added to config.CLOUD_REQUIRED needs its place in the same change."""
    names = [setting for setting, _ in sources(rendered(name, environment))]
    needed = {*config.CLOUD_REQUIRED, *NOT_REQUIRED, *(STAGING_ALONE if environment == "staging" else ())}
    if name != "api":
        needed |= set(cloud_release.SECRETS["cytellect-jobs"])
    assert sorted(names) == sorted(needed)


@pytest.mark.parametrize(("environment", "policy"), [
    ("staging", {"retention_mode": "ttl", "retention_hours": 720}), ("production", {"retention_mode": "manual", "retention_hours": None})])
@pytest.mark.parametrize("name", FILES)
def test_the_service_starts_with_what_the_files_give(name, environment, policy):
    """As in a container, which has the image's own settings as well."""
    address = ADDRESS + SAFE[environment]
    given = {**image_settings(), "CYTELLECT_CODE_REVISION": COMMIT, **settings_of(rendered(name, environment), address)}
    others = {key: value for key, value in os.environ.items() if not key.startswith("CYTELLECT_")}
    with mock.patch.dict(os.environ, {**others, **given}, clear=True):
        start.prepare()
        settings = config.Settings.from_env()
        assert os.environ.get("CYTELLECT_DATABASE_DIRECT_URL") == (None if name == "api" else address)
        assert os.environ["CYTELLECT_IDENTITY_KEYS"] == IDENTITY_KEYS
        assert options.enabled() == options.PATHS  # contracts.md §1: the Web service calculates in all of the new ways.
    assert (settings.runtime, settings.environment, settings.app_origin) == ("cloud", environment, "https://app.example")
    assert settings.database_url == address and settings.retention_policy == policy
    assert (settings.dispatch_mode, settings.cpu_containers, settings.gpu_containers) == ("pull", 7, 3)
    assert (settings.object_endpoint, settings.object_bucket) == ("https://storage.example", "bucket-1")


def test_the_jobs_run_with_the_settings_of_the_api():
    """`cytellect cloud migrate` records in the database what the API then finds there."""
    [api], [migrate], [nightly] = (task(rendered(name))["containers"] for name in ("api", "migrate", "nightly"))
    assert migrate["env"] == nightly["env"]
    assert [entry for entry in migrate["env"] if entry["name"] != "CYTELLECT_JOB_SECRETS"] == api["env"]


def described(name, **values):
    """All that Google is told of a service or a job, but for the settings, which the tests above compare."""
    document = rendered(name, **values)
    [container] = task(document)["containers"]
    del container["env"]
    return document


SIZE = {"limits": {"cpu": "1", "memory": "1Gi"}}


def test_the_service_is_described_as_planned_and_with_nothing_else():
    """One more line, such as one of those that say who may call the API or how its CPU is paid for, is to be decided here as well.
    contracts.md §11 and the costs reckon with the numbers."""
    assert described("api", CLOUD_SERVING="cytellect-api-00007-abc") == {
        "apiVersion": "serving.knative.dev/v1", "kind": "Service",
        "metadata": {"name": "cytellect-api", "annotations": {
            "run.googleapis.com/ingress": "all", "run.googleapis.com/minScale": "0", "run.googleapis.com/maxScale": "3"}},
        "spec": {
            "template": {
                "metadata": {"name": "cytellect-api-new", "labels": {"commit": COMMIT}, "annotations": {
                    "autoscaling.knative.dev/minScale": "0", "autoscaling.knative.dev/maxScale": "3",
                    "run.googleapis.com/startup-cpu-boost": "true"}},
                "spec": {"serviceAccountName": "api@accounts.example", "containerConcurrency": 40, "timeoutSeconds": 900, "containers": [{
                    "image": GIVEN["CLOUD_IMAGE"], "ports": [{"name": "http1", "containerPort": 8080}], "resources": SIZE,
                    # Not /v1/ready: a container that starts while the database stops for a moment is to stay.
                    "startupProbe": {"httpGet": {"path": "/v1/health", "port": 8080}, "periodSeconds": 2, "failureThreshold": 60}}]}},
            # The version that people use keeps them until the new one was tried.
            "traffic": [{"revisionName": "cytellect-api-00007-abc", "percent": 100}]}}
    # Only the first of all has none before it.
    assert rendered("api", CLOUD_SERVING="none")["spec"]["traffic"] == [{"latestRevision": True, "percent": 100}]


@pytest.mark.parametrize(("name", "seconds", "retries"), [("migrate", "600", 0), ("nightly", "3600", 1)])
def test_a_job_is_described_as_planned_and_with_nothing_else(name, seconds, retries):
    assert described(name) == {
        "apiVersion": "run.googleapis.com/v1", "kind": "Job", "metadata": {"name": f"cytellect-{name}"},
        "spec": {"template": {"spec": {"taskCount": 1, "template": {"spec": {
            "serviceAccountName": "jobs@accounts.example", "timeoutSeconds": seconds, "maxRetries": retries, "containers": [{
                "image": GIVEN["CLOUD_IMAGE"], "args": ["cytellect", "cloud", name], "resources": SIZE}]}}}}}}


def run(*arguments, **values):
    # What Python needs to start differs from computer to computer: it gets all variables but those of a release.
    others = {name: value for name, value in os.environ.items() if not name.startswith("CLOUD_")}
    ended = subprocess.run([sys.executable, str(ROOT / "scripts/cloud_release.py"), *arguments], capture_output=True, text=True,
                           encoding="utf-8", env={**others, "PYTHONUTF8": "1", **values})
    return ended.returncode, ended.stdout, ended.stderr


@pytest.mark.parametrize(("name", "missing"), [
    *(("api", name) for name in ("APP_ORIGIN", "IMAGE", "COMMIT", "API_ACCOUNT", "SERVING", "ENVIRONMENT", "REVISION", "GPU_CONTAINERS")),
    *(("migrate", name) for name in ("APP_ORIGIN", "IMAGE", "JOBS_ACCOUNT", "ENVIRONMENT"))])
def test_a_missing_value_is_named_and_no_other_is_shown(name, missing):
    values = {**GIVEN, "CLOUD_ENVIRONMENT": "staging"}
    done = run("render", str(FILES[name]), **values)
    assert (done[0], json.loads(done[1]), done[2]) == (0, rendered(name), "")
    for less in ({key: value for key, value in values.items() if key != f"CLOUD_{missing}"}, {**values, f"CLOUD_{missing}": ""}):
        assert run("render", str(FILES[name]), **less) == (1, "", f"cloud_release_value_missing: {missing}\n")


def test_an_environment_that_does_not_exist_is_refused():
    assert run("render", str(FILES["api"]), **GIVEN, CLOUD_ENVIRONMENT="live") == (1, "", "cloud_release_value_invalid: ENVIRONMENT\n")


def test_a_value_stays_one_text_whatever_it_holds():
    odd = 'a "quoted" ${IMAGE}\n}, "x": {'
    code, shown, reason = run("render", str(FILES["api"]), **{**GIVEN, "CLOUD_ENVIRONMENT": "staging", "CLOUD_APP_ORIGIN": odd})
    assert (code, reason) == (0, "")
    [container] = task(json.loads(shown))["containers"]
    assert {entry["name"]: entry.get("value") for entry in container["env"]}["CYTELLECT_APP_ORIGIN"] == odd


# The entry and the relay

def test_the_entry_of_production_differs_in_two_names():
    example = (ROOT / "services/app-worker/wrangler.toml.example").read_text(encoding="utf-8")
    assert cloud_release.front("staging", example) == example
    production = cloud_release.front("production", example)
    changed = [pair for pair in zip(example.splitlines(), production.splitlines(), strict=True) if pair[0] != pair[1]]
    assert changed == [('name = "cytellect-app-staging"', 'name = "cytellect-app"'),
                       ('service = "cytellect-proposal-staging"', 'service = "cytellect-proposal"')]


@pytest.mark.parametrize("change", [
    lambda text: text.replace('name = "cytellect-app-staging"', 'name = "cytellect-entry-staging"'),
    lambda text: text.replace('service = "cytellect-proposal-staging"\n', ""),
    lambda text: text + '\n[[services]]\nbinding = "RELAY"\nservice = "cytellect-proposal-staging"\n',
])
@pytest.mark.parametrize("environment", cloud_release.ENVIRONMENTS)
def test_an_example_whose_names_were_changed_is_refused(environment, change):
    example = change((ROOT / "services/app-worker/wrangler.toml.example").read_text(encoding="utf-8"))
    with pytest.raises(cloud_release.ReleaseError, match="^cloud_release_front_example_changed$"):
        cloud_release.front(environment, example)


def test_production_never_gets_another_name_of_staging():
    """Such as that of a store of files, which a later change adds to the example."""
    example = (ROOT / "services/app-worker/wrangler.toml.example").read_text(encoding="utf-8") + '\nbucket_name = "files-staging"\n'
    assert cloud_release.front("staging", example) == example
    with pytest.raises(cloud_release.ReleaseError, match="^cloud_release_front_example_changed$"):
        cloud_release.front("production", example)


def test_front_writes_the_settings_that_wrangler_reads(tmp_path, monkeypatch):
    example = (ROOT / "services/app-worker/wrangler.toml.example").read_text(encoding="utf-8")
    (tmp_path / "wrangler.toml.example").write_text(example, encoding="utf-8")
    monkeypatch.setattr(cloud_release, "ENTRY", tmp_path)
    monkeypatch.setattr("sys.argv", ["cloud_release.py", "front", "--environment", "production"])
    assert cloud_release.main() == 0
    assert (tmp_path / "wrangler.toml").read_text(encoding="utf-8") == cloud_release.front("production", example)


def test_the_relay_of_staging_gets_its_values_as_the_runbook_says():
    values = {"CLOUD_RELAY_DATABASE_ID": "a-number", "CLOUD_RELAY_OWNER_EMAIL": "owner@people.example",
              "CLOUD_RELAY_MAIL_FROM": "Name <sender@people.example>", "CLOUD_APP_ORIGIN": "https://app.example"}
    code, shown, reason = run("render", str(RELAY), **values)
    assert (code, reason) == (0, "")
    settings = json.loads(shown)
    assert settings["d1_databases"][0]["database_id"] == "a-number"
    assert (settings["vars"]["OWNER_EMAIL"], settings["vars"]["MAIL_FROM"]) == ("owner@people.example", "Name <sender@people.example>")
    # Its environment is in the file: there is no such relay for production.
    assert (settings["vars"]["WEB_ENVIRONMENT"], settings["vars"]["WEB_APP_ORIGIN"]) == ("staging", "https://app.example")
    steps = (ROOT / "docs/drafts/cloud-migration/runbooks.md").read_text(encoding="utf-8")
    for name in values:
        assert run("render", str(RELAY), **{key: value for key, value in values.items() if key != name}) == (
            1, "", f"cloud_release_value_missing: {name.removeprefix('CLOUD_')}\n")
        assert name + "=" in steps


# What anyone can read

PRIVATE = {"an e-mail address": r"[\w.+-]+@[\w-]+\.\w", "an address of the API": r"run\.app", "a project": r"projects/|gserviceaccount",
           "a number of an account or a database": r"(?i)(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-",
           "an address with a password": r"://[^/\s]*:[^/\s]*@", "a registry": r"ghcr\.io|sha256:"}


def test_no_file_names_an_account_or_an_address():
    for what, example in {"an e-mail address": "a.b@example.org", "an address of the API": "https://api-x.a.run.app", "a project": "projects/12/x",
                          "a number of an account or a database": "0123456789abcdef0123456789ABCDEF",
                          "an address with a password": "postgresql://a:b@c", "a registry": "ghcr.io/someone/image"}.items():
        assert re.search(PRIVATE[what], example)
    entry = ROOT / "services/app-worker/wrangler.toml.example"
    found = [(path.name, what) for path in (*FILES.values(), RELAY, entry) for what, pattern in PRIVATE.items()
             if re.search(pattern, path.read_text(encoding="utf-8"))]
    assert found == [] and sorted(path.name for path in FILES["api"].parent.iterdir()) == ["api.json", "migrate.json", "nightly.json"]


def test_everything_in_the_stores_is_in_the_runbook():
    """The keys in its table, with how each is changed, and the values that are no keys in the line below it
    (docs/drafts/cloud-migration/runbooks.md §4)."""
    text = (ROOT / "docs/drafts/cloud-migration/runbooks.md").read_text(encoding="utf-8")
    section = text.split("\n## 4. ")[1].split("\n## ")[0].splitlines()
    rows = [row.split("|") for row in section if row.startswith("| `")]
    kept = {(name, store) for cells in rows for name in re.findall(r"`(\w+)`", cells[1]) for store in re.findall(r"`([\w-]+)`", cells[2])}
    assert len(rows) > 10
    [others] = [line for line in section if line.startswith("鍵ではないが、同じ入れ物に置く値：")]
    for part in others.split("：", 1)[1].split("。"):
        if store := re.match(r"`([\w-]+)` に ", part):
            kept |= {(name, store[1]) for name in re.findall(r"`(CYTELLECT_\w+)`", part)}
    assert {(name, store) for store, names in cloud_release.SECRETS.items() for name in names} <= kept


# Whether a commit is placed

@pytest.fixture
def history(tmp_path):
    """The commits of a small main, by what each changed, and one that was never merged."""
    def git(*arguments):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *arguments], cwd=tmp_path, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(path):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(str(len(commits)), encoding="utf-8")
        git("add", "--all")
        git("commit", "--quiet", "--message", path)
        return git("rev-parse", "HEAD")

    commits = {}
    git("init", "--quiet", "--initial-branch=main")
    for name, path in (("first", "services/api/a.py"), ("document", "docs/a.md"), ("code", "services/api/a.py"), ("text", "docs/図.md")):
        commits[name] = commit(path)
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    commits["unmerged"] = commit("services/api/b.py")
    return lambda name, live, asked=False: cloud_release.decide(
        commits[name], commits.get(live, live), asked, tmp_path, commits.get(live))["answer"], commits, tmp_path


def test_a_commit_is_placed_when_more_than_documents_changed_since_the_live_version(history):
    decide, commits, root = history
    assert (decide("code", "document"), decide("document", "first"), decide("code", "code"), decide("document", "code")) == (
        "release", "nothing", "same", "older")
    # The live version is far behind: a merge of documents places what came before it.
    assert decide("text", "document") == "release"
    assert cloud_release.decide(commits["code"], commits["first"], False, root) == {
        "answer": "release", "commit": commits["code"], "before": commits["first"], "found": commits["first"]}


def test_a_commit_that_a_person_asks_for_is_placed_also_when_it_is_older(history):
    decide, commits, root = history
    assert decide("document", "code", True) == "release" == decide("document", "first", True)
    assert cloud_release.decide(commits["document"], commits["code"], True, root)["before"] == commits["code"]


def test_without_a_known_live_version_there_is_none_to_go_back_to(history):
    decide, commits, root = history
    for live in (None, "0" * 40):
        assert cloud_release.decide(commits["document"], live, False, root) == {
            "answer": "release", "commit": commits["document"], "before": "", "found": live or ""}
    assert cloud_release.decide(commits["code"], commits["code"], False, root) == {
        "answer": "same", "commit": commits["code"], "before": "", "found": commits["code"]}


def test_screens_that_a_cancelled_release_left_behind_are_placed_with_the_next_merge(history):
    decide, commits, root = history
    git = ["git", "-C", str(root)]
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", commits["unmerged"]], check=True)
    (root / "docs/b.md").write_text("b", encoding="utf-8")
    subprocess.run([*git, "add", "--all"], check=True)
    subprocess.run([*git, "-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "--quiet", "--message", "text"], check=True)
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    for screens, answer in ((commits["unmerged"], "nothing"), (None, "release"), ("0" * 40, "release"), (commits["code"], "release")):
        assert cloud_release.decide(head, commits["unmerged"], False, root, screens)["answer"] == answer


def test_the_command_compares_with_the_api_and_with_the_screens(monkeypatch, capsys):
    given = {}
    monkeypatch.setattr(cloud_release, "live_version", lambda origin: f"api of {origin}")
    monkeypatch.setattr(cloud_release, "screens_version", lambda origin: f"screens of {origin}")
    monkeypatch.setattr(cloud_release, "decide", lambda commit, live, asked, screens: given.update(live=live, screens=screens) or {"answer": "same"})
    monkeypatch.setenv("CLOUD_APP_ORIGIN", "https://app.example")
    monkeypatch.setattr("sys.argv", ["cloud_release.py", "decide", "--commit", COMMIT])
    assert cloud_release.main() == 0 and capsys.readouterr().out == "answer=same\n"
    assert given == {"live": "api of https://app.example", "screens": "screens of https://app.example"}


@pytest.mark.parametrize(("found", "live", "code"), [(COMMIT, COMMIT, 0), ("", None, 0), (COMMIT, "f" * 40, 1), ("", COMMIT, 1), (COMMIT, None, 1)])
def test_a_release_that_is_run_again_stops_where_another_one_came_since(monkeypatch, capsys, found, live, code):
    monkeypatch.setattr(cloud_release, "live_version", lambda origin: live)
    monkeypatch.setenv("CLOUD_APP_ORIGIN", "https://app.example")
    monkeypatch.setattr("sys.argv", ["cloud_release.py", "unchanged", found])
    assert cloud_release.main() == code and capsys.readouterr().err == "cloud_release_live_version_changed: start a new run\n" * code


@pytest.mark.parametrize("commit", ["unmerged", "main", "0" * 40, "--help"])
def test_only_a_commit_of_main_is_placed(history, commit):
    _, commits, root = history
    with pytest.raises(cloud_release.ReleaseError, match="^cloud_release_commit_not_on_main$"):
        cloud_release.decide(commits.get(commit, commit), None, True, root)


@pytest.mark.parametrize(("versions", "found", "times"), [
    ([COMMIT], COMMIT, 1), ([None, COMMIT], COMMIT, 2), ([None, None, None], None, 3), (["development"] * 3, None, 3)])
def test_the_live_version_is_that_of_the_api_even_where_it_is_not_ready(monkeypatch, versions, found, times):
    asked = []

    def ask(origin, path):
        asked.append(origin + path)
        return cloud_release.cloud_check.Answer(503, "{}", versions[len(asked) - 1])

    monkeypatch.setattr(cloud_release.cloud_check, "ask", ask)
    monkeypatch.setattr(cloud_release.cloud_check, "PAUSE_SECONDS", 0)
    assert cloud_release.live_version("https://app.example") == found and asked == ["https://app.example/v1/ready"] * times


def job(name, conclusion="success", attempt=1):
    return {"name": name, "conclusion": conclusion, "run_attempt": attempt}


def test_the_checks_are_those_of_the_last_attempt_and_windows_does_not_count():
    def asked(*jobs):
        return cloud_release.checks("\n".join(map(json.dumps, jobs)), "")

    passed = [job(name) for name in cloud_release.CHECKS]
    assert asked(*passed, job("local-windows", "failure")) == "passed"
    assert asked(job("web", "failure"), *passed[:1], *passed[2:], job("web", attempt=2)) == "passed"
    for bad in (job("web", "failure", 2), job("web", None, 2), job("web", "skipped", 2)):
        with pytest.raises(cloud_release.ReleaseError, match="^cloud_release_checks_not_passed: web$"):
            asked(*passed, bad)
    with pytest.raises(cloud_release.ReleaseError, match="python, web, fiji-browser, browser-e2e$"):
        asked()
    names = set(re.findall(r"^  ([\w-]+):$", (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8").split("\njobs:\n")[1], re.MULTILINE))
    assert set(cloud_release.CHECKS) <= names


def test_an_artifact_of_a_fork_or_a_tag_called_main_or_of_another_workflow_is_refused(monkeypatch):
    paths = {9: ".github/workflows/ci.yml"}

    def left(number, created, branch="main", repository=1, own=1, expired=False, name="cloud-x-api", commit=COMMIT):
        return {"id": number, "name": name, "expired": expired, "created_at": created,
                "workflow_run": {"id": number, "repository_id": own, "head_repository_id": repository, "head_branch": branch, "head_sha": commit}}

    def asked(*found):
        monkeypatch.setattr(cloud_release, "github", lambda path, fields: list(found) if path.startswith("artifacts?name=cloud-x-api&") else [
            {"path": paths.get(int(path.removeprefix("runs/")), cloud_release.STAGING),
             "event": {11: "pull_request", 12: "push"}.get(int(path.removeprefix("runs/")), "workflow_dispatch")}])
        return cloud_release.artifact("cloud-x-api", {COMMIT})

    good = left(1, "2027-01-01T00:00:00Z")
    later = "2027-01-02T00:00:00Z"
    bad = [left(2, later, repository=2), left(3, later, branch="feature"), left(4, later, repository=None, own=None),
           left(5, later, expired=True), left(6, later, name="cloud-x-api-2"), {**left(7, later), "workflow_run": None},
           left(9, later), left(10, later, commit="f" * 40),  # Of another workflow; from a tag called main, on a commit that main never had.
           left(11, later), left(12, later)]  # Of a pull request whose branch and commit are those of main; of a push.
    assert asked(*bad, good) == "1" and asked(good, left(8, later)) == "8"
    for one in bad:
        with pytest.raises(cloud_release.ReleaseError, match="^cloud_release_artifact_missing: cloud-x-api$"):
            asked(one)


def test_what_a_tool_says_is_not_shown_where_it_cannot_be_read():
    assert cloud_release.entry_commit('{"annotations": {"workers/message": "Secret changed"}}', "") == cloud_release.entry_commit("{}", "") == "unknown"
    for command in cloud_release.READERS:
        if command == "entry-commit":
            continue
        ended = subprocess.run([sys.executable, str(ROOT / "scripts/cloud_release.py"), command], input='["a@people.example"]',
                               capture_output=True, text=True, check=False)
        assert (ended.returncode, ended.stdout) == (1, "") and "people" not in ended.stderr and ended.stderr.count("\n") == 1


def test_only_what_was_merged_to_main_starts_a_release_and_reaches_its_values():
    """The conditions of docs/drafts/cloud-migration/units-operations.md, W20-2."""
    staging, place = ((ROOT / f".github/workflows/cloud-{name}.yml").read_text(encoding="utf-8") for name in ("staging", "place"))
    decide = staging.split("\n  decide:\n")[1].split("\n    steps:")[0]
    for condition in ("vars.CLOUD_STAGING_ENABLED == 'true'", "github.ref == 'refs/heads/main'", "workflow_run.event == 'push'",
                      "workflow_run.head_branch == 'main'", "workflow_run.head_repository.id == github.event.repository.id"):
        assert condition in decide
    assert "pull_request" not in staging.split("\njobs:")[0] + place.split("\njobs:")[0]
    assert "cancel-in-progress: false" in staging and "    if: github.ref == 'refs/heads/main'\n" in place
    # The values reach the steps that use them, never a whole job. Only the address of the screens is read outside of the environment's own workflow.
    assert re.findall(r"secrets\.(\w+)", staging) == ["APP_ORIGIN"]
    assert "secrets." not in place.split("\n    steps:\n")[0]
    # What is built has no environment, and what places it cannot write an image.
    assert "environment:" not in staging.split("\n  build:\n")[1].split("\n  place:\n")[0] and "packages: write" not in place


def test_the_parts_of_a_release_are_run_in_their_order_and_a_failed_one_goes_back():
    staging, place = ((ROOT / f".github/workflows/cloud-{name}.yml").read_text(encoding="utf-8") for name in ("staging", "place"))
    parts = re.findall(r"run: scripts/cloud_place\.sh (\S+) \"\$COMMIT\"\n", place)
    assert parts == ["fetch", "database", "api", "containers", "relay", "front", "back", "check"]
    assert place.index("cloud_release.py unchanged") < place.index("cloud_place.sh fetch")
    steps = {part: place.split(f"cloud_place.sh {part} ")[0].rsplit("- name:", 1)[1] for part in parts}
    for part, step in steps.items():
        condition = re.findall(r"^        if: (.*)$", step, re.MULTILINE)
        assert condition == ({"fetch": [], "check": [], "back": ["inputs.back"]}.get(part, ['"!inputs.back"'])), part
    header = staging.split("\njobs:\n")[0]
    assert "\n  queue: max\n" in header
    back = staging.split("\n  back:\n")[1]
    assert " ".join(re.search(r"    if: >-\n(.*?)\n    permissions:", back, re.DOTALL)[1].split()) == (
        """!cancelled() && contains(fromJSON('["failure", "cancelled"]'), needs.place.result) && """
        "needs.place.outputs.untouched != 'true' && needs.decide.outputs.before != ''")
    assert "needs: [decide, place]" in back and "commit: ${{ needs.decide.outputs.before }}\n      back: true\n" in back
    # What `decide` found reaches `place`, and how far that came reaches `back`.
    assert "      found: ${{ steps.decide.outputs.found }}\n" in staging
    assert "      found: ${{ needs.decide.outputs.found }}\n" in staging.split("\n  place:\n")[1].split("\n  back:\n")[0]
    assert "FOUND: ${{ inputs.found }}\n" in place
    for part in ("containers", "front"):
        assert f"      {part}-reached: ${{{{ steps.{part}.outcome != 'skipped' }}}}\n" in place and f"        id: {part}\n" in steps[part]
        assert f"value: ${{{{ jobs.place.outputs.{part}-reached }}}}\n" in place
        assert f"      {part}-reached: ${{{{ needs.place.outputs.{part}-reached }}}}\n" in back
        assert f"      CLOUD_{part.upper()}_REACHED: ${{{{ inputs.{part}-reached }}}}\n" in place
    # No image that a registry has under a name is taken for ours. It is only asked whether the sources are there, which come before the image.
    assert re.findall(r"imagetools.*", staging) == ['imagetools inspect "$image:$sources" > /dev/null 2>&1; then']
    order = [staging.index(words) for words in ("--target cloud-list", "image_sources.py fetch", 'name=$image:$sources,push=true', 'name=$image:$COMMIT,push=true')]
    assert order == sorted(order) and staging.count("push=true") == 2
