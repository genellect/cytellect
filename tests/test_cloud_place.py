"""The parts of a release of the Web service (scripts/cloud_place.sh), with stand-ins for the makers' tools that write down how they
were called. The commits are those of a small repository with the files of this one that a release reads. No account is asked."""

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="a release runs on Linux")

FILES = ("scripts/cloud_place.sh", "scripts/cloud_release.py", "scripts/ci_changes.py", "infra/cloud/run/api.json", "infra/cloud/run/migrate.json",
         "infra/cloud/run/nightly.json", "services/app-worker/wrangler.toml.example", "services/proposal-worker/wrangler.staging.json")
OLD, NEW = "10000000-0000-4000-8000-000000000001", "20000000-0000-4000-8000-000000000002"
PERSON = "maker@people.example"  # Every tool of a maker says it, on both of its outputs, whatever it is asked.
DIGEST = "sha256:" + "a" * 64
VALUES = {
    "GITHUB_REPOSITORY": "Someone/service", "CLOUD_ENVIRONMENT": "staging", "CLOUD_APP_ORIGIN": "https://app.private.example",
    "CLOUD_API_ORIGIN": "https://api.private.example", "CLOUD_OBJECT_ORIGIN": "https://files.private.example",
    "CLOUD_API_ACCOUNT": "api@private.example", "CLOUD_JOBS_ACCOUNT": "jobs@private.example", "CLOUD_DISPATCH_MODE": "pull",
    "CLOUD_CPU_CONTAINERS": "7", "CLOUD_GPU_CONTAINERS": "3", "CLOUD_RELAY_DATABASE_ID": "private-number",
    "CLOUD_RELAY_OWNER_EMAIL": "owner@private.example", "CLOUD_RELAY_MAIL_FROM": "sender@private.example",
    "CLOUDFLARE_ACCOUNT_ID": "private-account", "CLOUDFLARE_API_TOKEN": "private-token", "MODAL_TOKEN_ID": "private-id",
    "MODAL_TOKEN_SECRET": "private-secret", "REGISTRY_USERNAME": "someone", "REGISTRY_PASSWORD": "private-password"}

# What each tool answers where the script reads it: in `answers`, by the beginning of the call.
STAND_IN = '''#!{python}
import json, os, pathlib, sys
here = pathlib.Path(os.environ["STAND_INS"])
tool, words = pathlib.Path(sys.argv[0]).name, sys.argv[1:]
call = " ".join([tool, *words])
for path in [word for word in words if word.endswith((".json", ".yaml")) and os.path.isfile(word) and "replace" in words]:
    call += " " + pathlib.Path(path).read_text()
with open(here / "calls", "a") as calls:
    calls.write(json.dumps({{"call": call, "folder": os.getcwd(), "env": {{name: os.environ.get(name) for name in {shown}}}}}) + "\\n")
person = "" if tool == "cloud_check.py" or "assets.mjs" in call else "{person}"  # These two are ours.
print(person, file=sys.stderr)
state = json.loads((here / "state").read_text())
if any(part in call for part in state["fails"]):
    print(person)
    sys.exit(1)
if "versions upload" in call:
    pathlib.Path(os.environ["WRANGLER_OUTPUT_FILE_PATH"]).write_text(json.dumps({{"type": "version-upload", "version_id": "{new}"}}) + "\\n")
for begin, answer in state["answers"].items():
    if call.startswith(begin):
        sys.stdout.buffer.write(pathlib.Path(answer[1:]).read_bytes() if answer.startswith("@") else answer.encode())
        break
else:
    print(person)
'''
SHOWN = ["CYTELLECT_WORKER_IMAGE", "CYTELLECT_CODE_REVISION", "CYTELLECT_DISPATCH_MODE", "CYTELLECT_CPU_CONTAINERS", "CYTELLECT_GPU_CONTAINERS", "GH_TOKEN"]


def service(name="cytellect-api-before", **status):
    return json.dumps([{"metadata": {"name": "cytellect-api"}, "status": status or {
        "latestReadyRevisionName": name, "traffic": [{"revisionName": name, "percent": 100}]}}])


def revision(name, commit, created, ready="True"):
    return {"metadata": {"name": name, "labels": {"commit": commit}, "creationTimestamp": created},
            "status": {"conditions": [{"type": "Active", "status": "False"}, {"type": "Ready", "status": ready}]}}


def left_by(number, name, commit, *, branch="main", repository=1, expired=False, created="2027-01-01T00:00:00Z"):
    """An artifact as GitHub lists it. The runs of a pull request have the numbers of the repository that it comes from."""
    return {"id": number, "name": name, "expired": expired, "created_at": created,
            "workflow_run": {"id": number, "repository_id": 1, "head_repository_id": repository, "head_branch": branch,
                             "head_sha": commit}}


class Release:
    def __init__(self, folder: Path):
        self.repository, self.stand_ins, self.kept = folder / "repository", folder / "stand-ins", folder / "kept"
        self.fails, self.answers = [], {}
        (self.stand_ins / "bin").mkdir(parents=True)
        text = STAND_IN.format(python=sys.executable, person=PERSON, new=NEW, shown=SHOWN)
        for tool in ("gcloud", "gh", "modal", "node", "pnpm"):
            (self.stand_ins / "bin" / tool).write_text(text)
            (self.stand_ins / "bin" / tool).chmod(0o755)
        (self.stand_ins / "bin/python3").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        (self.stand_ins / "bin/python3").chmod(0o755)
        for name in FILES:
            (self.repository / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.repository / name)
        (self.repository / "scripts/cloud_check.py").write_text(f"if __name__ == '__main__':\n    exec({text!r})\n")
        for name in ("package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "pyproject.toml", "uv.lock", "README.md", "LICENSE",
                     "packages/p", "engines/e"):
            (self.repository / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repository / name).write_text("text")
        self.git("init", "--quiet", "--initial-branch=main")
        self.commit = self.save("without analysis containers")
        self.answer_with(self.commit)

    def git(self, *arguments):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *arguments], cwd=self.repository, check=True,
                              capture_output=True, text=True).stdout.strip()

    def save(self, message):
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", message)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        return self.git("rev-parse", "HEAD")

    def answer_with(self, commit, images=("api",)):
        """What the tools say when all is well."""
        self.answers = {
            "gcloud run services list": service(), "gcloud run jobs list": "cytellect-migrate\ncytellect-nightly\n",
            "gcloud run jobs describe cytellect-migrate": "the job as it was",
            "gcloud run revisions list": json.dumps([revision("cytellect-api-kept", commit, "2027-01-01T00:00:00Z")]),
            "node node_modules/wrangler/bin/wrangler.js deployments status": self.entry("0" * 40),
            "gh api --paginate repos/Someone/service/actions/runs/": '{"path": ".github/workflows/cloud-staging.yml", "event": "workflow_run"}\n',
            "gcloud run jobs describe cytellect-nightly": "the job as it was",
            "node scripts/assets.mjs": '{"assets":{"files":1,"kept":0,"first":true}}\n', "cloud_check.py": '{"ok": true}\n'}
        for number, part in enumerate((*images, "screen"), 1):
            text = json.dumps({"commit": commit}) if part == "screen" else f"ghcr.io/someone/cytellect-cloud-{part}@{DIGEST}\n"
            self.artifact(number, f"cloud-{commit}-{part}", "version.json" if part == "screen" else f"{part}.txt", text)

    def entry(self, commit):
        """What Wrangler says of the entry that people use."""
        return json.dumps({"author_email": PERSON, "annotations": {"workers/message": commit},
                           "versions": [{"version_id": OLD, "percentage": 100}, {"version_id": NEW, "percentage": 0}]})

    def artifact(self, number, name, file, text, others=()):
        with zipfile.ZipFile(self.stand_ins / f"{number}.zip", "w") as packed:
            packed.writestr(file, text)
        self.answers[f"gh api --paginate repos/Someone/service/actions/artifacts?name={name}&"] = "".join(
            json.dumps(one) + "\n" for one in (*others, left_by(number, name, self.commit)))
        self.answers[f"gh api repos/Someone/service/actions/artifacts/{number}/zip"] = f"@{self.stand_ins}/{number}.zip"

    def run(self, part, *, commit=None, **changes):
        """The exit code, and the calls of the makers' tools. What people can read in the log is in `log`."""
        (self.stand_ins / "state").write_text(json.dumps({"fails": self.fails, "answers": self.answers}))
        (self.stand_ins / "calls").write_text("")
        others = {name: value for name, value in os.environ.items() if not name.startswith(("CLOUD", "CYTELLECT_", "MODAL_", "GITHUB_", "GH_"))}
        given = {**others, **VALUES, "GH_TOKEN": "a-token", "CLOUD_FOLDER": str(self.kept), "STAND_INS": str(self.stand_ins),
                 "PATH": f"{self.stand_ins / 'bin'}:{os.environ['PATH']}", **changes}
        done = subprocess.run(["bash", str(self.repository / "scripts/cloud_place.sh"), part, commit or self.commit], capture_output=True, text=True,
                              cwd=self.stand_ins, env={name: value for name, value in given.items() if value is not None}, timeout=60, check=False)
        self.log = done.stderr
        assert done.stdout == ""
        assert PERSON not in done.stderr and "private" not in done.stderr, done.stderr
        self.said = [json.loads(line) for line in (self.stand_ins / "calls").read_text().splitlines()]
        return done.returncode, [short(one["call"]) for one in self.said]

    def fetched(self):
        assert self.run("fetch")[0] == 0, self.log
        return self

    def replaced(self, kind):
        """The settings that Google was given last for this service or job."""
        texts = [one["call"].split(" ", 6)[-1] for one in self.said if f"/{kind}.json" in one["call"]]
        return json.loads(texts[-1])


def short(call):
    """A call without what is the same in each, or differs from run to run."""
    call = re.sub(r" \S*/(api|migrate|nightly|migrate-before|nightly-before)\.(json|yaml).*", lambda name: f" {name[1]}", call, flags=re.DOTALL)
    call = call.replace("node node_modules/wrangler/bin/wrangler.js", "wrangler").replace(" --region=asia-northeast1", "")
    call = re.sub(r"cytellect-api-[0-9a-f]{8}-\d{10}", "NEW-API", call).replace("--to-revisions=cytellect-api-", "to ").replace(OLD, "OLD").replace(NEW, "NEW")
    return re.sub(r"^cloud_check.py (\w+).*", lambda name: "outside " + name[1] + "".join(
        f" {word}" for word in ("--screens", "--worker-version") if word in call), call)


@pytest.fixture
def release(tmp_path):
    return Release(tmp_path)


@pytest.fixture
def with_containers(tmp_path):
    """A version that has the analysis containers (K12-3)."""
    made = Release(tmp_path)
    (made.repository / "infra/modal_analysis.py").write_text("text")
    made.commit = made.save("with analysis containers")
    made.answer_with(made.commit, ("api", "worker"))
    return made


# The files of a version

def test_a_version_is_fetched_once(release):
    code, calls = release.run("fetch")
    assert code == 0, release.log
    assert [call.split(" ")[0] for call in calls] == ["gh"] * 6 + ["pnpm"]
    assert "GH_TOKEN" in SHOWN and release.said[-1]["env"]["GH_TOKEN"] is None  # Other people's code gets no token.
    assert release.run("fetch") == (0, [])


def test_the_files_are_those_of_the_commit_that_is_placed(release):
    (release.repository / "services/app-worker/wrangler.toml.example").write_text("of a later commit")
    release.save("later")
    release.fetched()
    name = "services/app-worker/wrangler.toml.example"
    assert (release.kept / release.commit / "tree" / name).read_text(encoding="utf-8") == (ROOT / name).read_text(encoding="utf-8")


def test_an_artifact_of_a_pull_request_is_never_used(release):
    """Its run is newer, and its branch can be called main where it comes from a fork."""
    name = f"cloud-{release.commit}-api"
    later = {"created": "2027-02-01T00:00:00Z"}
    others = [left_by(90, name, release.commit, repository=2, **later), left_by(91, name, release.commit, branch="feature", **later),
              left_by(92, name, release.commit, expired=True, **later), left_by(93, name, "0" * 40, **later)]
    release.artifact(1, name, "api.txt", f"ghcr.io/someone/cytellect-cloud-api@{DIGEST}\n", others)
    code, calls = release.run("fetch")
    assert code == 0 and "gh api repos/Someone/service/actions/artifacts/1/zip" in calls
    assert not [call for call in calls if re.search(r"artifacts/9\d/zip", call)]
    release.answers[f"gh api --paginate repos/Someone/service/actions/artifacts?name={name}&"] = "".join(json.dumps(one) + "\n" for one in others)
    shutil.rmtree(release.kept)
    code, calls = release.run("fetch")
    assert code == 1 and f"cloud_release_artifact_missing: {name}" in release.log and not [call for call in calls if call.endswith("/zip")]


@pytest.mark.parametrize("image", [
    f"ghcr.io/other/cytellect-cloud-api@{DIGEST}", f"ghcr.io/someone/cytellect-cloud-check@{DIGEST}", "ghcr.io/someone/cytellect-cloud-api:latest",
    f"registry.example/someone/cytellect-cloud-api@{DIGEST}", f"ghcr.io/someone/cytellect-cloud-api@{DIGEST}\nghcr.io/other/x@{DIGEST}", ""])
def test_another_image_is_refused_and_nothing_can_be_placed(release, image):
    release.artifact(1, f"cloud-{release.commit}-api", "api.txt", image)
    assert release.run("fetch")[0] == 1 and "cloud_release_image_invalid: api" in release.log
    assert release.run("database") == (1, []) and "the version is not fetched" in release.log


def test_screens_of_another_version_are_refused(release):
    release.artifact(2, f"cloud-{release.commit}-screen", "version.json", json.dumps({"commit": "0" * 40}))
    assert release.run("fetch")[0] == 1 and "cloud_release_screens_of_another_version" in release.log


# The parts, in their order

def test_the_database_is_prepared_and_tried_before_the_nightly_job_changes(release):
    code, calls = release.fetched().run("database")
    assert code == 0, release.log
    assert calls == [
        "gcloud run jobs list --format=value(metadata.name)", "gcloud run jobs describe cytellect-migrate --format=export",
        "gcloud run jobs describe cytellect-nightly --format=export",
        "gcloud run jobs replace migrate",
        "gcloud run jobs execute cytellect-migrate --args=cytellect,cloud,migrate --wait",
        "gcloud run jobs execute cytellect-migrate --args=cytellect,cloud,check,--skip-workers --wait", "gcloud run jobs replace nightly"]
    for job in ("migrate", "nightly"):
        [container] = release.replaced(job)["spec"]["template"]["spec"]["template"]["spec"]["containers"]
        assert container["image"] == f"ghcr.io/someone/cytellect-cloud-api@{DIGEST}"


@pytest.mark.parametrize("fails", ["cloud,migrate", "cloud,check", "/nightly.json"])
def test_a_database_that_fails_leaves_the_api_alone_and_the_jobs_as_they_were(release, fails):
    release.fetched().fails = [fails]
    code, calls = release.run("database")
    assert code == 1 and release.log.count("cloud_place_failed: database: ") == 2
    assert calls[-2:] == ["gcloud run jobs replace migrate-before", "gcloud run jobs replace nightly-before"]
    assert not [call for call in calls if "services" in call]


def test_the_new_api_gets_no_request_before_it_has_started(release):
    code, calls = release.fetched().run("api")
    assert code == 0, release.log
    assert calls == ["gcloud run services list --format=json", "gcloud run services replace api",
                     "gcloud run services update-traffic cytellect-api --to-revisions=NEW-API=100"]
    settings = release.replaced("api")
    assert settings["spec"]["traffic"] == [{"revisionName": "cytellect-api-before", "percent": 100}]
    template = settings["spec"]["template"]
    assert template["metadata"]["labels"] == {"commit": release.commit} and f"--to-revisions={template['metadata']['name']}=100" in release.said[-1]["call"]
    given = {entry["name"]: entry.get("value") for entry in template["spec"]["containers"][0]["env"]}
    assert (given["CYTELLECT_DISPATCH_MODE"], given["CYTELLECT_CPU_CONTAINERS"], given["CYTELLECT_GPU_CONTAINERS"]) == ("pull", "7", "3")


def test_an_api_that_does_not_start_gets_no_request(release):
    release.fetched().fails = ["services replace"]
    code, calls = release.run("api")
    assert code == 1 and calls[-1] == "gcloud run services replace api" and "the new API starts, without requests" in release.log


@pytest.mark.parametrize("answer", [
    None, "not JSON", service(traffic=[{"revisionName": "a", "percent": 50}, {"revisionName": "b", "percent": 50}]),
    service(latestReadyRevisionName="cytellect-api-before")])
def test_the_api_is_not_touched_where_nobody_knows_which_one_serves(release, answer):
    """Taken for the first of all, the new one would get the requests as soon as it is placed."""
    release.fetched()
    if answer is None:
        release.fails = ["services list"]
    else:
        release.answers["gcloud run services list"] = answer
    assert release.run("api") == (1, ["gcloud run services list --format=json"])


def test_the_first_api_of_all_gets_the_requests(release):
    release.fetched().answers["gcloud run services list"] = "[]"
    assert release.run("api")[0] == 0 and release.replaced("api")["spec"]["traffic"] == [{"latestRevision": True, "percent": 100}]


def test_a_version_without_analysis_containers_skips_them(release):
    assert release.fetched().run("containers") == (0, []) and "this version has none" in release.log


def test_the_analysis_containers_get_the_numbers_of_the_api_and_are_looked_for(with_containers):
    code, calls = with_containers.fetched().run("containers")
    assert code == 0, with_containers.log
    assert calls == [f"modal deploy --env staging --tag {with_containers.commit} infra/modal_analysis.py",
                     "gcloud run jobs execute cytellect-migrate --args=cytellect,cloud,check --wait"]
    placed = with_containers.said[0]
    assert placed["folder"] == str(with_containers.kept / with_containers.commit / "tree")
    assert placed["env"] | {"GH_TOKEN": None} == {
        "CYTELLECT_WORKER_IMAGE": f"ghcr.io/someone/cytellect-cloud-worker@{DIGEST}", "CYTELLECT_CODE_REVISION": with_containers.commit,
        "CYTELLECT_DISPATCH_MODE": "pull", "CYTELLECT_CPU_CONTAINERS": "7", "CYTELLECT_GPU_CONTAINERS": "3", "GH_TOKEN": None}


def test_the_relay_gets_its_tables_first_and_only_in_staging(release):
    code, calls = release.fetched().run("relay")
    assert code == 0, release.log
    assert calls == ["wrangler d1 migrations apply DB --remote --config wrangler.generated.json", "wrangler deploy --config wrangler.generated.json"]
    release.fails = ["migrations apply"]
    assert len(release.run("relay")[1]) == 1
    assert release.run("relay", CLOUD_ENVIRONMENT="production") == (0, [])


FRONT = ["wrangler deployments status --json", "node scripts/assets.mjs", "wrangler versions upload", "wrangler versions deploy OLD@100 NEW@0",
         "outside page --worker-version", "wrangler versions deploy NEW@100", "outside page"]
FRONT_BACK = [call + " --screens" if call == "outside page" else call.replace("page ", "page --screens ") for call in FRONT]


def begins(calls):
    return [next((known for known in FRONT if known.startswith(("node", "wrangler")) and call.startswith(known)), call) for call in calls]


def test_the_entry_is_tried_while_nobody_gets_it_and_then_given_to_everyone(release):
    code, calls = release.fetched().run("front")
    assert code == 0, release.log
    assert begins(calls) == FRONT
    assert "--live https://app.private.example" in calls[1] and calls[2].endswith("--var API_ORIGIN:https://api.private.example")
    # Each deployment names the commit that people get with it: while the new one is tried, the earlier.
    assert calls[3].endswith(f"--message {'0' * 40} --yes") and calls[5].endswith(f"--message {release.commit} --yes")
    # For minutes, not for the usual three tries: the deployment reaches the places of the network one after the other.
    # Neither when it is asked by its number, nor when it is to answer everyone.
    asked = [one["call"] for one in release.said if one["call"].startswith("cloud_check.py page")]
    assert len(asked) == 2 and all(call.endswith("--tries 12") for call in asked)
    assert '"first":true' in release.log
    assert "--live none" in release.run("front", CLOUD_LIVE="none")[1][1]
    assert release.run("front", CLOUD_LIVE="https://elsewhere.example")[1] == []


@pytest.mark.parametrize(("fails", "last"), [
    ("deployments status", 0), ("assets.mjs", 1), ("versions upload", 2), (f"{NEW}@0", 3), ("--worker-version", 4)])
def test_an_entry_that_fails_never_gets_a_request(release, fails, last):
    release.fetched().fails = [fails]
    code, calls = release.run("front")
    assert code == 1 and begins(calls) == FRONT[:last + 1] and "cloud_place_failed: front: " in release.log


def test_front_settings_only_writes_a_file(release):
    assert release.fetched().run("front-settings", CLOUD_ENVIRONMENT="production") == (0, [])
    written = (release.kept / release.commit / "tree/services/app-worker/wrangler.toml").read_text(encoding="utf-8")
    assert 'name = "cytellect-app"' in written


@pytest.mark.parametrize("fails", ["cloud_check.py page", "cloud_check.py closed"])
def test_the_last_check_asks_both_questions(release, fails):
    assert release.fetched().run("check") == (0, ["outside page", "outside closed"])
    release.fails = [fails]
    assert release.run("check")[0] == 1


# Back

def test_an_earlier_version_goes_back_in_the_opposite_order_and_the_database_stays(with_containers):
    code, calls = with_containers.fetched().run("back")
    assert code == 0, with_containers.log
    # The API may be what is broken: until it is back, only the screens are asked.
    assert begins(calls) == [
        *FRONT_BACK, f"modal deploy --env staging --tag {with_containers.commit} infra/modal_analysis.py",
        "gcloud run revisions list --service=cytellect-api --format=json",
        "gcloud run services update-traffic cytellect-api to kept=100",
        "gcloud run jobs replace migrate", "gcloud run jobs replace nightly"]
    assert not [call for call in calls if "execute" in call or "migrations" in call]


def test_an_entry_that_was_never_changed_is_left_alone(release):
    release.fetched().answers["node node_modules/wrangler/bin/wrangler.js deployments status"] = release.entry(release.commit)
    code, calls = release.run("back")
    assert code == 0 and [call for call in calls if call.startswith(("wrangler", "node", "outside"))] == ["wrangler deployments status --json"]
    # Someone who asks for `none` says that the files that are there are broken.
    assert begins(release.run("back", CLOUD_LIVE="none")[1])[:7] == FRONT_BACK


KEPT, JOBS = "gcloud run services update-traffic cytellect-api to kept=100", ["gcloud run jobs replace migrate", "gcloud run jobs replace nightly"]


def test_containers_that_fail_do_not_keep_the_api_from_going_back(with_containers):
    with_containers.fetched().fails = ["modal deploy"]
    code, calls = with_containers.run("back")
    assert code == 1 and calls[-3:] == [KEPT, *JOBS] and "not done: containers. Run `back` again" in with_containers.log


@pytest.mark.parametrize("fails", ["versions upload", "deployments status", f"{NEW}@100"])
def test_the_api_stays_where_the_screens_do_not_go_back(with_containers, fails):
    """Newer screens are not promised to work with an older API (contracts.md, 10). The rest is done, and the person told."""
    with_containers.fetched().fails = [fails]
    code, calls = with_containers.run("back")
    assert code == 1 and KEPT not in calls and calls[-2:] == JOBS and [call for call in calls if call.startswith("modal")]
    assert "not done: front,api-kept. Run `back` again; to put back the API alone, `api-kept`\n" in with_containers.log


def test_what_a_failed_return_says_can_be_done_while_the_api_is_broken(with_containers):
    broken = "cloud_check.py page --origin"  # Each question that includes the API.
    with_containers.fetched().fails = [broken, "versions upload"]
    assert with_containers.run("back")[0] == 1
    with_containers.fails = [broken]
    assert with_containers.run("front")[0] == 1  # Why the parts are not named one by one.
    code, calls = with_containers.run("back")
    assert code == 0 and KEPT in calls and calls[-2:] == JOBS, with_containers.log
    code, calls = with_containers.run("api-kept")
    assert code == 0 and calls[-1] == KEPT


def test_an_entry_that_the_release_did_not_reach_does_not_hold_the_api(with_containers):
    with_containers.fetched().fails = ["deployments status", "assets.mjs", "cloud_check.py"]
    code, calls = with_containers.run("back", CLOUD_FRONT_REACHED="false")
    assert code == 0 and KEPT in calls and not [call for call in calls if call.startswith(("wrangler", "node"))]


def test_containers_that_the_release_did_not_reach_stay(with_containers):
    code, calls = with_containers.fetched().run("back", CLOUD_CONTAINERS_REACHED="false")
    assert code == 0 and KEPT in calls and not [call for call in calls if call.startswith("modal")]


def test_the_kept_api_is_the_newest_of_the_commit_that_started_and_not_one_that_stops_everything(release):
    release.fetched().answers["gcloud run revisions list"] = json.dumps([
        revision("cytellect-api-first", release.commit, "2027-01-01T00:00:00Z"), revision("cytellect-api-key-1", release.commit, "2027-01-02T00:00:00Z"),
        revision("cytellect-api-off-1", release.commit, "2027-01-03T00:00:00Z"),
        revision("cytellect-api-broken", release.commit, "2027-01-04T00:00:00Z", "False"), revision("cytellect-api-other", "0" * 40, "2027-01-05T00:00:00Z")])
    assert release.run("api-kept")[1][-1] == "gcloud run services update-traffic cytellect-api to key-1=100"
    release.answers["gcloud run revisions list"] = "[]"
    assert len(release.run("api-kept")[1]) == 1 and "cloud_release_version_not_kept" in release.log


# What people read

@pytest.mark.parametrize(("part", "name"), [
    ("database", "CLOUD_JOBS_ACCOUNT"), ("api", "CLOUD_API_ACCOUNT"), ("api", "CLOUD_DISPATCH_MODE"), ("containers", "REGISTRY_PASSWORD"),
    ("relay", "CLOUD_RELAY_MAIL_FROM"), ("front", "CLOUD_API_ORIGIN"), ("check", "CLOUD_API_ORIGIN")])
def test_a_missing_value_is_named_before_anything_changes(with_containers, part, name):
    code, calls = with_containers.fetched().run(part, **{name: ""})
    assert code == 1 and f"cloud_place_value_missing: {name}\n" in with_containers.log
    assert not [call for call in calls if "list" not in call and "describe" not in call and "before" not in call]


def test_a_wrong_part_commit_or_level_does_nothing(release):
    release.fetched()
    assert release.run("everything") == (1, []) and "no such part" in release.log
    assert release.run("api", commit="main") == (1, []) and "usage: " in release.log
    assert release.run("api", CLOUD_CHECK_LEVEL="cpu") == (1, []) and "cloud_place_value_invalid: CHECK_LEVEL" in release.log
