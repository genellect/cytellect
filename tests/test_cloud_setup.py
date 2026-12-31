"""The owner's setup of staging (scripts/cloud_setup.py), against tools that are imitated: they fail, answer
late and answer nonsense, as the real ones can. No service is asked. What gcloud says when a version is not there, or destroyed, and
that it sends again when an answer is lost, was seen with the real gcloud against a stand-in of Secret Manager."""
import contextlib
import functools
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tarfile
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from cytellect_api import config
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the setup runs in Google's Cloud Shell, which is Linux")

ROOT = Path(__file__).resolve().parents[1]
ORIGIN, RELAY, NUMBER = "https://app-staging.example.com", "cytellect-proposal-staging", "a" * 32
PROJECT, IDENTITY, API, JOBS = "demo-staging-1", "cytellect-identity", "cytellect-api", "cytellect-jobs"
SERVES = json.dumps({"latestReadyRevisionName": "one", "traffic": [{"revisionName": "one", "percent": 100}]})
POOLER = "postgresql://postgres.abc:{}@aws-0-ap-northeast-1.pooler.supabase.com".format("[YOUR-PASSWORD]")  # as the screen of Supabase shows it
TYPED = {"Transaction pooler": f"{POOLER}:6543/postgres", "Session pooler": f"{POOLER}:5432/postgres", "DB のパスワード": "p@ss/w:rd#1",
         "Cloudflare のアカウント ID": NUMBER, "R2 の Access": "KEYID", "R2 の Secret": "R2-SECRET", "MODAL_TOKEN_ID": "modal-id",
         "MODAL_TOKEN_SECRET": "MODAL-SECRET", "月の枠": "3", "プロジェクトの ID": PROJECT, "保管先の名前": "demo-store-1", "画面の住所": ORIGIN,
         "反映用": "CLOUDFLARE-SECRET", "D1": "11111111-2222-3333-4444-555555555555", "管理者": "owner@example.com", "差出人": "Cytellect <no-reply@example.com>"}
# One program for all tools. Its state is a file. FAIL: the call that contains this fails. LOST: it is done, as often as TIMES says, but
# its answer is lost. ANSWER: what the call that contains ASKED answers instead.
TOOL = r'''
import datetime, json, os, sys
from pathlib import Path
name, args, state = Path(sys.argv[0]).name, sys.argv[1:], Path(os.environ["IMITATED"])
said = " ".join([name, *args])
now = json.loads(state.read_text()) if state.exists() else {"secrets": {}, "calls": [], "relay": None, "gh": {}}
now["calls"].append({"said": said, "account": os.environ.get("CLOUDFLARE_ACCOUNT_ID"), "token": os.environ.get("CLOUDFLARE_API_TOKEN"), "logs": os.environ.get("WRANGLER_WRITE_LOGS"),
                     "more": [n for n in os.environ if n.startswith("WRANGLER_") and n != "WRANGLER_WRITE_LOGS" or n.startswith("CF_")
                              or n in ("CLOUDFLARE_ENV", "CLOUDFLARE_API_BASE_URL", "CLOUDFLARE_API_KEY", "CLOUDFLARE_EMAIL")]})
option = {a[2:].split("=", 1)[0]: a.split("=", 1)[1] for a in args if a.startswith("--") and "=" in a}
secrets, out, resource = now["secrets"], None, "projects/123456789012/secrets/"
def leave(code=0):
    state.write_text(json.dumps(now)); sys.exit(code)
def option_of(flag): return args[args.index(flag) + 1] if flag in args else None
def no(words):
    print(f"ERROR: ({' '.join(args[:4])}) {words}", file=sys.stderr); leave(1)
if os.environ.get("FAIL") and os.environ["FAIL"] in said:
    now["failed"] = now.get("failed", 0) + 1
    if now["failed"] <= int(os.environ.get("FAILS", "999")): no("the service did not answer")
if os.environ.get("ASKED") and os.environ["ASKED"] in said: sys.stdout.write(os.environ["ANSWER"]); leave()
if "wrangler.js" in said: os.chdir(option_of("--cwd"))
worker = option_of("--name") or (json.loads(Path(option_of("--config")).read_text())["name"] if option_of("--config") else "cytellect-app-staging") if "wrangler.js" in said else None
workers = now.setdefault("workers", {})
if args == ["--version"]:
    out = {"node": "v24.1.0", "pnpm": os.environ.get("PNPM", "11.19.0"), "gh": "gh version 2"}[name]
elif worker and "deployments status" in said:
    if worker not in workers and not os.environ.get("RELAY_THERE"):
        print("\x1b[31mX [ERROR] A request to the Cloudflare API (/accounts/" + "a" * 32 + "/x) failed.\x1b[0m\n\n  This Worker does not exist on your account. [code: 10007]\n\nLogs", file=sys.stderr); leave(1)
    out = "{}"
elif worker and "secret put" in said:
    lost, text = bool(os.environ.get("LOST")) and os.environ["LOST"] in said, sys.stdin.read()
    if lost and os.environ.get("LATE"): now["late"] = [worker, args[3], text]  # It arrives after the command has given up.
    else: workers.setdefault(worker, {})[args[3]] = text
    if args[3] == "IDENTITY_SIGNING_KEY": now["relay"] = text
    if lost: print("X [ERROR] fetch failed", file=sys.stderr); leave(1)
elif worker and "secret list" in said:
    out = json.dumps([{"name": one} for one in workers.get(worker, {}) if one not in os.environ.get("UNSEEN", "").split()])
elif worker and "d1 list" in said:
    out = json.dumps([{"name": "cytellect-proposal", "uuid": "9" * 36}, {"name": "cytellect-proposal-staging", "uuid": "1" * 36}])
elif worker and "d1 execute" in said:
    import sqlite3
    base = sqlite3.connect(state.with_name("relay.db"), isolation_level=None)
    base.row_factory = sqlite3.Row
    base.execute("PRAGMA foreign_keys = ON")
    if not base.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
        for one in sorted(Path(os.environ["MIGRATIONS"]).glob("*.sql")): base.executescript(one.read_text())
    if option_of("--file"):
        now["file"] = option_of("--file")
        script = Path(option_of("--file")).read_text()
        if os.environ.get("MEANWHILE"): base.executescript(os.environ["MEANWHILE"])
        try: base.executescript("BEGIN;" + script + "COMMIT;")
        except sqlite3.Error as reason: base.execute("ROLLBACK"); print(f"X [ERROR] {reason}", file=sys.stderr); leave(1)
        now["rows"] = now.get("rows", 0) + 1
        if os.environ.get("LOST") and os.environ["LOST"] in said: print("X [ERROR] fetch failed", file=sys.stderr); leave(1)
    else:
        out = json.dumps([{"success": True, "results": [dict(row) for row in base.execute(one)]} for one in option_of("--command").split(";")])
elif worker and " deploy " in said:
    workers.setdefault(worker, {}); now["screen"] = Path("dist/index.html").read_text()
    if "--domain" in args: now["domain"] = option_of("--domain")
    if os.environ.get("LOST") and os.environ["LOST"] in said: print("X [ERROR] fetch failed", file=sys.stderr); leave(1)
elif name == "node":
    out = json.dumps({"kty": "OKP", "crv": "Ed25519", "kid": args[-1], "x": f"x{len(now['calls'])}".ljust(43, "A"), "d": "PRIVATE-HALF"})
elif said.startswith("gcloud secrets create"):
    if args[2] in secrets: no(f"Resource in projects [demo] is the subject of a conflict: Secret [{resource}{args[2]}] already exists.")
    secrets[args[2]] = {}
elif said.startswith("gcloud secrets versions add"):
    there, text = secrets[args[3]], sys.stdin.read()
    lost = bool(os.environ.get("LOST")) and os.environ["LOST"] in said
    for _ in range(int(os.environ.get("TIMES", "1"))): there[str(len(there) + 1)] = text
    now["lost"] = now.get("lost", 0) + lost
    if lost: print("ERROR: gcloud crashed (ConnectionError): ('Connection aborted.')\n\n  gcloud info --run-diagnostics", file=sys.stderr); leave(1)
    out = f"{resource}{args[3]}/versions/{len(there)}"
elif said.startswith("gcloud secrets versions access"):
    where = option["secret"]
    if not secrets.get(where): no(f"NOT_FOUND: Secret [{resource}{where}] not found or has no versions.")
    if args[3] not in secrets[where]: no(f"NOT_FOUND: Secret Version [{resource}{where}/versions/{args[3]}] not found.")
    out = secrets[where][args[3]]
    if out == "DISABLED": no(f"FAILED_PRECONDITION: Secret Version [{resource}{where}/versions/{args[3]}] is in DISABLED state.")
    if out is None: no(f"FAILED_PRECONDITION: Secret Version [{resource}{where}/versions/{args[3]}] is in DESTROYED state.")
elif said.startswith("gcloud secrets versions destroy"):
    secrets[option["secret"]][args[3]] = None
elif said.startswith("gcloud secrets") and "add-iam-policy-binding" not in said:
    no("the setup must not decide by a list of Secret Manager, and must not delete a whole secret")
elif said.startswith("gcloud run services list"):
    out = json.dumps([now["service"]] if now.get("service") else [{"metadata": {"name": "cytellect-api"}, "status": json.loads(os.environ["PLACED"])}] if os.environ.get("PLACED") else [])
elif said.startswith("gcloud run services add-iam"):
    now["callers"] = sorted({*now.get("callers", []), option["member"]})
elif said.startswith("gcloud run services get-iam"):
    out = json.dumps({"bindings": [{"role": "roles/run.invoker", "members": now["callers"] + os.environ.get("CALLER", "").split()}]})
elif said.startswith("gcloud iam service-accounts keys list"):
    out = json.dumps([{"name": f"projects/p/serviceAccounts/s/keys/{one}", "validAfterTime": made} for one, made in now.get("keys", {}).items()
                      if one not in os.environ.get("UNSEEN", "").split()])
elif said.startswith("gcloud iam service-accounts keys create"):
    for _ in range(int(os.environ.get("TIMES", "1"))):  # gcloud asks again where it gets no answer
        number, made = f"key{len(now.setdefault('keys', {}))}", datetime.datetime.fromtimestamp(float(os.environ["CLOCK_AT"]) + len(now["keys"]), datetime.UTC)
        now["keys"][number] = made.strftime("%Y-%m-%dT%H:%M:%SZ")
    if os.environ.get("LOST") and os.environ["LOST"] in said: no("Connection aborted.")
    now["file"] = args[4]; Path(args[4]).write_text(json.dumps({"private_key": "FRONT-KEY", "private_key_id": number}))
elif said.startswith("gcloud scheduler jobs list"):
    out = json.dumps([{"name": "projects/p/locations/l/jobs/cytellect-tick"}] if now.get("clock") else [])
elif said.startswith(("gcloud scheduler jobs create", "gcloud scheduler jobs update")):
    if "create" in said and now.get("clock"): no("ALREADY_EXISTS")
    now["clock"] = option
    if os.environ.get("LOST") and os.environ["LOST"] in said: no("Connection aborted.")
elif said.startswith("gcloud scheduler jobs describe"):
    out = json.dumps({"state": os.environ.get("CLOCK", "ENABLED")})
elif said.startswith("gcloud logging read"):
    out = "cloud_check_failed: database: schema_outdated\nsomebody@people.example"
elif name == "git":
    if "remote get-url" in said: out = os.environ.get("REMOTE", "https://github.com/genellect/cytellect.git")
    elif "diff" in said: out = os.environ.get("CHANGED", "")
    elif "rev-list" in said: out = "\n".join(("c" * 40, "b" * 40, "d" * 40))
elif said.startswith("gh variable list"):
    out = json.dumps([{"name": "CLOUD_STAGING_ENABLED", "value": "true"}] if os.environ.get("ENABLED") or now.get("enabled") else [])
elif said.startswith(("gh variable set CLOUD_STAGING_ENABLED", "gh variable delete CLOUD_STAGING_ENABLED")):
    now["enabled"] = "delete" not in said
elif said.startswith("gh workflow run"):
    now["runs"] = now.get("runs", 0) + 1
elif said.startswith("gh run list"):
    out = json.dumps([{"status": os.environ.get("RUNS", "completed")}])
elif name == "gh" and "artifacts?name=" in said:
    which = args[2].split("name=")[1].split("&")[0]
    out = "" if which in os.environ.get("MISSING", "").split() else json.dumps({"id": 1, "name": which, "expired": False, "created_at": "2027", "workflow_run": {
        "id": 5, "repository_id": 1, "head_repository_id": 1, "head_branch": "main", "head_sha": "c" * 40}})
elif name == "gh" and "/runs/" in said:
    out = json.dumps({"path": ".github/workflows/cloud-staging.yml", "event": "workflow_run"})
elif said.startswith("gcloud projects describe"):
    out = json.dumps({"projectNumber": "123456789012"})
elif said.startswith("gcloud billing"):
    out = json.dumps({"billingEnabled": not os.environ.get("UNBILLED")})
elif said.startswith("gcloud iam service-accounts list"):
    out = json.dumps([{"email": e} for e in now.get("accounts", [])])
elif said.startswith("gcloud iam service-accounts create"):
    now.setdefault("accounts", []).append(f"{args[3]}@{os.environ['CLOUDSDK_CORE_PROJECT']}.iam.gserviceaccount.com")
elif said.startswith("gcloud iam workload-identity-pools providers list"):
    out = json.dumps(now.get("providers", []))
elif said.startswith("gcloud iam workload-identity-pools providers create"):
    now["providers"] = [{"name": "projects/1/providers/cytellect", "attributeCondition": option["attribute-condition"]}]
elif said.startswith("gcloud iam workload-identity-pools list"):
    out = json.dumps([{"name": "projects/1/pools/github"}] if now.get("providers") else [])
elif said.startswith("gcloud logging sinks describe"):
    out = json.dumps({"exclusions": [{"name": "run-requests"}]} if now.get("sink") else {"name": "_Default"})
elif said.startswith("gcloud logging sinks update"):
    now["sink"] = True
elif said.startswith("gh api -X PUT"):
    sys.stdin.read()
elif said.startswith("gh api repos"):
    rows = now.setdefault("policies", [dict(zip(("name", "type"), one.split(":"))) for one in os.environ.get("POLICIES", "").split()])
    out = json.dumps({"total_count": len(rows), "branch_policies": rows})
elif said.startswith("gh api -X POST"):
    now["policies"].append({"name": "main", "type": "branch"})
elif said.startswith("gh secret set"):
    now["gh"][args[2]] = sys.stdin.read()
if out is not None: sys.stdout.write(out)
leave()
'''


@functools.cache
def compiled(text: str):
    return compile(text, "an imitated tool", "exec")


class Setup:
    def __init__(self, home: Path, patch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
        self.home, self.patch, self.capsys, self.typed, self.asked = home, patch, capsys, dict(TYPED), []
        tools = home / "bin"
        tools.mkdir()
        for name in ("gcloud", "gh", "pnpm", "node", "git"):
            (tools / name).write_text(f"#!{sys.executable} -IS\n{TOOL}")
            (tools / name).chmod(0o755)
        patch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
        patch.setenv("MIGRATIONS", str(ROOT / "services/proposal-worker/migrations"))
        patch.setenv("IMITATED", str(home / "state.json"))
        patch.setenv("HOME", str(home))
        patch.setenv("CLOUDSDK_CORE_PROJECT", "")
        for name in ("FAIL", "LOST", "TIMES", "ASKED", "ANSWER", "PLACED", "UNBILLED", "POLICIES", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "WRANGLER_WRITE_LOGS", "LATE", "UNSEEN", "FAILS", "MEANWHILE"):
            patch.delenv(name, raising=False)
        spec = importlib.util.spec_from_file_location("cloud_setup", ROOT / "scripts/cloud_setup.py")
        assert spec and spec.loader
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)
        self.later = 0
        patch.setattr(self.tool, "time", SimpleNamespace(sleep=lambda _: None, time=lambda: time.time() + self.later, strftime=time.strftime, gmtime=time.gmtime))
        patch.setattr(self.tool, "repository_number", lambda: 4242)
        patch.setattr("builtins.input", self.answer)
        patch.setattr(self.tool.getpass, "getpass", self.answer)
        self.words, self.terminal = "", True
        patch.setattr(self.tool, "subprocess", SimpleNamespace(run=self.process, DEVNULL=subprocess.DEVNULL))

    def process(self, command, *, input=None, env=None, **options):
        """Runs an imitated tool without a process of its own: there are thousands of these calls. Any other program is started."""
        environment = dict(os.environ if env is None else env)
        found = shutil.which(command[0], path=environment.get("PATH"))
        script = Path(command[1]).with_name("place.py") if command[0] == "bash" else Path(found) if found and Path(found).parent == self.home / "bin" else None
        if not found or not script:
            return subprocess.run(command, input=input, env=env, **options)
        out, err, folder, code = io.StringIO(), io.StringIO(), os.getcwd(), 0
        try:
            with (mock.patch.dict(os.environ, environment, clear=True), mock.patch.object(sys, "argv", [str(script), *command[2 if command[0] == "bash" else 1:]]),
                  mock.patch.object(sys, "stdin", io.StringIO(input or "")), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
                exec(compiled(script.read_text()), {"__name__": "__main__"})
        except SystemExit as end:
            code = end.code or 0
        finally:
            os.chdir(folder)
        return subprocess.CompletedProcess(command, code, out.getvalue(), err.getvalue())

    def answer(self, line: str) -> str:
        self.asked.append(line)
        return next((value for words, value in self.typed.items() if words in line), "")

    def run(self, *command: str, **environment: str) -> int:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("CLOCK_AT", str(time.time() + self.later))
            for name, value in environment.items():
                patch.setenv(name, value)
            patch.setattr(sys.stdout, "isatty", lambda: self.terminal, raising=False)
            code = self.tool.main(list(command))
        said = self.capsys.readouterr()
        self.words = said.out + said.err
        return code

    def put(self, name: str, **versions: str | None) -> None:
        """What somebody has done by hand: v1="…" puts a version there, v1=None destroys it."""
        state = self.state
        for number, text in versions.items():
            state["secrets"].setdefault(name, {})[number[1:]] = text
        (self.home / "state.json").write_text(json.dumps(state))

    @property
    def state(self) -> dict:
        return json.loads((self.home / "state.json").read_text())

    def alive(self, name: str) -> dict[str, str]:
        return {number: text for number, text in self.state["secrets"].get(name, {}).items() if text is not None}

    def value(self, name: str) -> dict:
        """Of the newest version."""
        there = self.alive(name)
        return json.loads(there[max(there, key=int)])

    def signing(self) -> tuple[str, str]:
        """The signing key and the key of the tickets, by what the API knows of them."""
        api = self.value(API)
        return json.loads(api["CYTELLECT_IDENTITY_KEYS"])["keys"][0]["x"], api["CYTELLECT_TICKET_KEY"]

    def relay_folder(self, **changed: object) -> str:
        folder = self.home / "proposal-worker"
        (folder / "node_modules/wrangler/bin").mkdir(parents=True, exist_ok=True)
        (folder / "node_modules/wrangler/bin/wrangler.js").touch()
        self.patch.setenv("RELAY_THERE", "yes")
        said = {"name": RELAY, "vars": {"WEB_ENVIRONMENT": "staging", "WEB_APP_ORIGIN": ORIGIN}, **changed}
        (folder / "wrangler.generated.json").write_text(json.dumps(said))
        return str(folder)


@pytest.fixture
def setup(tmp_path, monkeypatch, capsys):
    return Setup(tmp_path, monkeypatch, capsys)


def test_what_keys_puts_there_is_what_the_service_starts_with(setup, monkeypatch):
    assert setup.run("keys") == 0, setup.words
    api = setup.value(API)
    for name, value in {**api, "CYTELLECT_ENVIRONMENT": "staging", "CYTELLECT_APP_ORIGIN": ORIGIN, "CYTELLECT_DATA_DIR": str(setup.home),
                        "CYTELLECT_WORKSPACE_RETENTION_MODE": "ttl", "CYTELLECT_RETENTION_SECONDS": "2592000", "CYTELLECT_CODE_REVISION": "a" * 40}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(config, "is_key_set", lambda value: "PRIVATE-HALF" not in value)  # the imitated pair is no real one
    monkeypatch.setitem(config.CLOUD_REQUIRED, "CYTELLECT_IDENTITY_KEYS", lambda value, _: "PRIVATE-HALF" not in value)
    config.check_cloud_settings()
    address = make_url(api["CYTELLECT_DATABASE_URL"])
    assert (address.password, address.port) == ("p@ss/w:rd#1", 6543)
    assert config.is_cloud_database(setup.value(JOBS)["CYTELLECT_DATABASE_DIRECT_URL"], "staging")


@pytest.mark.parametrize("name", [IDENTITY, API, JOBS])
def test_a_run_that_stops_anywhere_goes_on_with_the_same_keys(setup, name):
    assert setup.run("keys", FAIL=f"gcloud secrets versions add {name}") == 1
    before = setup.alive(IDENTITY)
    assert setup.run("keys") == 1 and "まだ決まりません" in setup.words, "what was sent may still arrive"
    assert setup.alive(IDENTITY) == before
    setup.later = 601
    assert setup.run("keys") == 0, setup.words
    if before:
        assert setup.alive(IDENTITY) == before
    keys = setup.signing()
    setup.typed = {}  # Enter only: every value stays
    assert setup.run("keys") == 0, setup.words
    assert setup.signing() == keys and all(len(setup.alive(one)) == 1 for one in (IDENTITY, API, JOBS))


def test_a_changed_value_makes_one_new_version_and_no_new_key(setup):
    setup.run("keys")
    keys = setup.signing()
    setup.typed = {"R2 の Secret": "ANOTHER"}
    assert setup.run("keys") == 0
    assert list(setup.alive(API)) == ["2"] and setup.value(API)["CYTELLECT_OBJECT_SECRET_ACCESS_KEY"] == "ANOTHER" and setup.signing() == keys


@pytest.mark.parametrize("times", ["1", "3"])
@pytest.mark.parametrize("name", [IDENTITY, API, JOBS])
def test_a_lost_answer_costs_no_key(setup, name, times):
    """The version is there and nobody was told: also when gcloud has sent it again and again."""
    assert setup.run("keys", LOST=f"versions add {name}", TIMES=times) == 0, setup.words
    assert setup.state["lost"] == 1, "and only here"
    keys = setup.signing()
    assert all(len(setup.alive(one)) == 1 for one in (IDENTITY, API, JOBS))
    assert setup.run("keys") == 0 and setup.signing() == keys and setup.value(IDENTITY)["x"] == keys[0]


def test_a_command_that_ends_right_after_it_has_sent_the_key_costs_no_key(setup):
    real = setup.tool.call

    def cut(*command, **given):
        answer = real(*command, **given)
        if command[:5] == ("gcloud", "secrets", "versions", "add", IDENTITY):
            raise KeyboardInterrupt
        return answer

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(setup.tool, "call", cut)
        assert setup.run("keys") == 1
    ((_, text),) = setup.alive(IDENTITY).items()
    assert setup.run("keys") == 0, setup.words
    assert setup.signing()[0] == json.loads(text)["x"] and len(setup.alive(IDENTITY)) == 1


@pytest.mark.parametrize("command", [("keys",), ("keys", "--new-signing-keys"), ("relay",), ("forget", "--sign-in-works")])
@pytest.mark.parametrize("broken", [{"FAIL": "gcloud secrets versions access"}, {"FAIL": "gcloud run services list"},
                                    *({"ASKED": "gcloud run services list", "ANSWER": answer} for answer in
                                      (" ", "null", "{}", "[null]", "[{}]", '[{"name": "cytellect-api"}]', '[{"metadata": {}}]', '[{"service": {"name": "cytellect-api"}}]'))])
def test_what_cannot_be_read_is_not_taken_for_empty(setup, broken, command):
    setup.run("keys")
    before = setup.state["secrets"]
    if command == ("relay",):
        command = ("relay", setup.relay_folder())
    if "keys" in command or "access" in broken.get("FAIL", ""):
        assert setup.run(*command, **broken) == 1 and "止まりました" in setup.words
    assert setup.state["secrets"] == before


@pytest.mark.parametrize("words", ["PERMISSION_DENIED: Permission denied on resource project demo.", "NOT_FOUND: Project [demo] not found.", "command not found",
                                   "NOT_FOUND: Secret [projects/1/secrets/another] not found or has no versions."])
def test_only_the_word_of_secret_manager_on_this_very_secret_means_that_it_is_not_there(setup, words):
    def refused(*command, **_):
        raise setup.tool.Stop("failed", f"ERROR: (gcloud.secrets.versions.access) {words}")

    setup.patch.setattr(setup.tool, "call", refused)
    with pytest.raises(setup.tool.Stop):
        setup.tool.Store(setup.tool.Notes()).newest(IDENTITY)


def test_a_number_that_was_left_out_hides_nothing(setup):
    setup.run("keys")
    state = setup.state
    state["secrets"][IDENTITY] = {"3": state["secrets"][IDENTITY]["1"]}
    (setup.home / "state.json").write_text(json.dumps(state))
    keys = setup.signing()
    assert setup.run("keys") == 0 and setup.signing() == keys


def test_nothing_is_destroyed_when_the_new_version_cannot_be_read_back(setup):
    setup.run("keys")
    setup.typed = {"R2 の Secret": "ANOTHER"}
    assert setup.run("keys", FAIL=f"access 2 --secret={API}") == 1
    assert setup.state["secrets"][API]["1"], "not even sent: what is there could not be read"
    assert setup.run("keys", FAIL=f"destroy 1 --secret={API}") == 1 and set(setup.alive(API)) == {"1", "2"}
    assert setup.run("keys") == 0 and set(setup.alive(API)) == {"2"}


@pytest.mark.parametrize("name", ["SIGHUP", "SIGTERM", "SIGINT"])
def test_a_closed_window_leaves_no_token_of_modal(setup, name):
    seen: list[Path] = []

    def cut(*_, env, **__):
        seen.append(Path(env["MODAL_CONFIG_PATH"]))
        seen[0].write_text("token")
        os.kill(os.getpid(), getattr(signal, name))

    before = {one: signal.getsignal(getattr(signal, one)) for one in ("SIGHUP", "SIGTERM", "SIGINT")}
    setup.patch.setattr(setup.tool, "call", lambda *_, **__: "")
    setup.patch.setattr(setup.tool, "subprocess", SimpleNamespace(run=cut))
    try:
        assert setup.run("modal") == 1 and "中止しました" in setup.words
    finally:
        for one, handler in before.items():
            signal.signal(getattr(signal, one), handler)
    assert str(seen[0]).startswith("/dev/shm/") and not seen[0].parent.exists()


def test_one_command_at_a_time(setup):
    notes = setup.tool.Notes()
    assert setup.run("keys") == 1 and "別の画面" in setup.words
    notes.lock.close()
    assert setup.run("keys") == 0


def test_new_keys_only_when_somebody_says_so(setup):
    setup.run("keys")
    keys = setup.signing()
    assert setup.run("keys", "--new-signing-keys") == 0
    assert not set(keys) & set(setup.signing())
    state = setup.state["secrets"]
    assert setup.run("keys", "--new-signing-keys", PLACED=SERVES) == 1 and setup.state["secrets"] == state


def test_the_relay_of_staging_gets_the_key_in_the_account_of_the_bucket(setup):
    setup.run("keys")
    assert setup.run("relay", setup.relay_folder()) == 0, setup.words
    assert json.loads(setup.state["relay"]) == setup.value(IDENTITY)
    assert {call["account"] for call in setup.state["calls"] if "wrangler.js" in call["said"]} == {NUMBER}


@pytest.mark.parametrize("changed", [{"name": "cytellect-proposal"}, {"name": None}, {"env": {"production": {}}}, {"account_id": "b" * 32}, {"vars": {}},
                                     {"vars": {"WEB_ENVIRONMENT": "production", "WEB_APP_ORIGIN": ORIGIN}},
                                     {"vars": {"WEB_ENVIRONMENT": "staging", "WEB_APP_ORIGIN": "https://app.example.com"}}])
def test_no_other_relay_gets_the_key(setup, changed):
    setup.run("keys")
    assert setup.run("relay", setup.relay_folder(**changed)) == 1
    assert setup.state["relay"] is None and not any("wrangler.js" in call["said"] for call in setup.state["calls"])


def test_another_account_or_a_relay_that_is_not_there_gets_no_key(setup):
    setup.run("keys")
    folder = setup.relay_folder()
    assert setup.run("relay", folder, CLOUDFLARE_ACCOUNT_ID="b" * 32) == 1
    assert setup.run("relay", folder, FAIL="deployments status") == 1
    assert setup.state["relay"] is None


def test_settings_of_wrangler_do_not_change_the_target(setup):
    setup.run("keys")
    assert setup.run("relay", setup.relay_folder(), CLOUDFLARE_ENV="production", CLOUDFLARE_API_BASE_URL="https://example.com", WRANGLER_LOG_SANITIZE="false",
                     CF_API_BASE_URL="https://example.com", CLOUDFLARE_API_KEY="key", CLOUDFLARE_EMAIL="a@people.example", CLOUDFLARE_API_TOKEN="CLOUDFLARE-SECRET") == 0
    assert not [call for call in setup.state["calls"] if "wrangler.js" in call["said"] and call["more"]]
    assert {(call["token"], call["logs"]) for call in setup.state["calls"] if "wrangler.js" in call["said"]} == {("CLOUDFLARE-SECRET", "false")}


def test_the_key_leaves_secret_manager_only_after_the_relay_has_it_and_somebody_has_signed_in(setup):
    setup.run("keys")
    assert setup.run("forget", "--sign-in-works") == 1 and setup.alive(IDENTITY)
    assert setup.run("relay", setup.relay_folder(), FAIL="secret put") == 1
    assert setup.run("forget", "--sign-in-works") == 1 and setup.alive(IDENTITY)
    setup.run("relay", setup.relay_folder())
    assert setup.run("forget") == 1 and setup.alive(IDENTITY)
    assert setup.run("forget", "--sign-in-works") == 0, setup.words
    assert not setup.alive(IDENTITY) and setup.alive(API) and setup.alive(JOBS)
    assert setup.run("forget", "--sign-in-works") == 0
    assert setup.run("keys") == 1 and not setup.alive(IDENTITY), "another key only when somebody says so"


def test_a_key_made_after_the_hand_over_is_not_forgotten(setup):
    setup.run("keys")
    setup.run("relay", setup.relay_folder())
    setup.run("keys", "--new-signing-keys")
    assert setup.run("forget", "--sign-in-works") == 1 and setup.alive(IDENTITY)


def test_a_new_key_whose_answer_was_lost_is_not_forgotten(setup):
    setup.run("keys")
    setup.run("relay", setup.relay_folder())
    old = setup.signing()
    assert setup.run("keys", "--new-signing-keys", LOST=f"versions add {IDENTITY}", FAIL=f"versions add {API}") == 1
    assert set(setup.alive(IDENTITY)) == {"1", "2"} and setup.signing() == old, "the earlier key still fits what the API knows"
    new = json.loads(setup.alive(IDENTITY)["2"])["x"]
    assert setup.run("forget", "--sign-in-works") == 1 and set(setup.alive(IDENTITY)) == {"1", "2"}
    setup.later = 601
    assert setup.run("forget", "--sign-in-works") == 0 and set(setup.alive(IDENTITY)) == {"2"} and "版 2 は残して" in setup.words
    assert setup.run("keys") == 0 and setup.signing()[0] == new and "relay をもう一度" in setup.words
    assert setup.run("forget", "--sign-in-works") == 1 and setup.alive(IDENTITY)


def test_a_renewal_that_stopped_half_way_leaves_a_pair_that_can_be_handed_over(setup):
    setup.run("keys")
    known = setup.signing()[0]
    assert setup.run("keys", "--new-signing-keys", FAIL=f"versions add {API}") == 1
    assert setup.run("relay", setup.relay_folder()) == 1 and "まだ決まりません" in setup.words
    setup.later = 601
    assert setup.run("keys", PLACED=SERVES) == 1
    assert setup.run("relay", setup.relay_folder()) == 0 and json.loads(setup.state["relay"])["x"] == known


def test_what_is_sent_is_noted_before_it_is_sent(setup):
    real = setup.tool.call

    def gone(*command, **given):
        if command[:5] == ("gcloud", "secrets", "versions", "add", IDENTITY):
            raise KeyboardInterrupt  # on its way, and nobody knows whether it arrives
        return real(*command, **given)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(setup.tool, "call", gone)
        assert setup.run("keys") == 1
    assert setup.run("keys") == 1 and "まだ決まりません" in setup.words and not setup.alive(IDENTITY)


@pytest.mark.parametrize("name", [IDENTITY, API, JOBS])
def test_a_newest_version_that_is_switched_off_is_not_taken_for_none(setup, name):
    setup.run("keys")
    setup.put(name, v2="DISABLED")
    before = setup.state["secrets"]
    for command in (("keys",), ("keys", "--new-signing-keys"), ("show",)):
        assert setup.run(*command) == 1 and "有効にして" in setup.words
    assert setup.state["secrets"] == before


@pytest.mark.parametrize("text", ["no JSON", "[]", '{"a": 1}', '{"x": "x", "kid": 1}', None])
def test_a_newest_version_without_a_key_gives_way_to_the_one_that_fits(setup, text):
    setup.run("keys")
    keys = setup.signing()
    setup.put(IDENTITY, v2=text)
    assert setup.run("relay", setup.relay_folder()) == 0 and json.loads(setup.state["relay"])["x"] == keys[0]
    assert setup.run("keys") == 0, setup.words
    assert setup.signing() == keys and [json.loads(one)["x"] for one in setup.alive(IDENTITY).values()] == [keys[0]]


def test_the_same_key_twice_is_forgotten_twice_and_the_end_is_said(setup):
    setup.run("keys")
    setup.run("relay", setup.relay_folder())
    setup.put(IDENTITY, v2=setup.alive(IDENTITY)["1"], v3=json.dumps({**setup.value(IDENTITY), "x": "N" * 43}), v4="no JSON")
    assert setup.run("forget", "--sign-in-works") == 0 and set(setup.alive(IDENTITY)) == {"3", "4"} and "版 3、4 は残して" in setup.words
    assert setup.run("forget") == 0 and "もう Secret Manager にありません" in setup.words and set(setup.alive(IDENTITY)) == {"3", "4"}
    assert setup.run("relay", setup.relay_folder()) == 1 and "することはありません" in setup.words


def test_after_the_api_is_placed_the_readers_can_still_be_set(setup):
    assert setup.run("keys", FAIL="secrets add-iam-policy-binding") == 1
    before, calls = setup.state["secrets"], len(setup.state["calls"])
    assert setup.run("keys", PLACED=SERVES) == 1 and "権限だけ" in setup.words
    assert setup.state["secrets"] == before and sum("add-iam-policy-binding" in call["said"] for call in setup.state["calls"][calls:]) == 3


def test_a_half_that_is_missing_or_does_not_fit_is_said_and_not_made_anew(setup):
    setup.run("keys")
    state = setup.state
    fitting = state["secrets"][IDENTITY]["1"]
    for broken in (None, json.dumps({**json.loads(fitting), "x": "Z" * 43})):
        state["secrets"][IDENTITY]["1"] = broken
        (setup.home / "state.json").write_text(json.dumps(state))
        assert setup.run("relay", setup.relay_folder()) == 1 and setup.state["relay"] is None
    state["secrets"][IDENTITY]["1"] = None
    (setup.home / "state.json").write_text(json.dumps(state))
    keys = setup.signing()
    assert setup.run("keys") == 1 and setup.signing() == keys and not setup.alive(IDENTITY)


def test_the_notes_may_be_gone_or_damaged(setup):
    setup.run("keys")
    keys, notes = setup.signing(), setup.home / ".cytellect-staging.json"
    for text in ("null", "[]", "{", ""):
        notes.write_text(text)
        assert setup.run("keys") == 1 and "読めません" in setup.words
    notes.unlink()
    assert setup.run("keys") == 0 and setup.signing() == keys


def test_every_value_has_the_readers_that_need_it_and_no_other(setup):
    setup.run("keys")
    given = {tuple(re.findall(r"cytellect-(\w+)", call["said"])) for call in setup.state["calls"] if "secrets add-iam-policy-binding" in call["said"]}
    assert given == {("api", "api"), ("api", "jobs"), ("jobs", "jobs")}


@pytest.mark.parametrize("answer", ['[{"name": "OLD_IDENTITY_SIGNING_KEY"}]', '[{"name": "IDENTITY_SIGNING_KEY_OLD"}]', "[]", "IDENTITY_SIGNING_KEY", '{"name": "IDENTITY_SIGNING_KEY"}'])
def test_the_hand_over_counts_only_when_the_relay_names_this_very_secret(setup, answer):
    setup.run("keys")
    assert setup.run("relay", setup.relay_folder(), ASKED="secret list", ANSWER=answer) == 1
    assert setup.run("forget", "--sign-in-works") == 1 and setup.alive(IDENTITY)


def test_google_is_prepared_once_and_another_way_in_is_noticed(setup):
    assert setup.run("google") == 0, setup.words
    calls = len(setup.state["calls"])
    assert setup.run("google") == 0
    assert not [call for call in setup.state["calls"][calls:] if re.search(r" create|sinks update", call["said"])]
    (provider,) = setup.state["providers"]
    assert provider["attributeCondition"] == ("assertion.repository_id == '4242' && assertion.ref == 'refs/heads/main' "
                                              "&& assertion.environment == 'cloud-staging'")
    state = setup.state
    state["providers"][0]["attributeCondition"] = "true"
    (setup.home / "state.json").write_text(json.dumps(state))
    assert setup.run("google") == 1
    assert setup.run("google", UNBILLED="yes") == 1


def test_github_gets_every_secret_of_the_deployment_but_the_address_that_is_not_known_yet(setup):
    assert setup.run("github") == 0, setup.words
    runbook = (ROOT / "docs/drafts/cloud-migration/units-operations.md").read_text()
    named = re.search(r"^\| シークレット \| (`GOOGLE_PROJECT`.*) \|$", runbook, re.M)
    assert named and set(re.findall(r"`([A-Z_]+)`", named[1])) - set(setup.state["gh"]) == {"API_ORIGIN", "CHECK_SESSION"}
    assert setup.state["gh"]["OBJECT_ORIGIN"] == f"https://demo-store-1.{NUMBER}.r2.cloudflarestorage.com"


@pytest.mark.parametrize("policies", ["main:tag", "main:branch other:branch", "main:branch main:tag", "main", "main:other", "release/main:branch"])
def test_github_gets_no_secret_when_anything_but_the_branch_main_may_use_them(setup, policies):
    assert setup.run("github", POLICIES=policies) == 1
    assert not setup.state["gh"]


@pytest.mark.parametrize("answer", ["{}", "[]", '{"branch_policies": null}', '{"total_count": 2, "branch_policies": [{"name": "main", "type": "branch"}]}'])
def test_github_gets_no_secret_when_its_list_cannot_be_read(setup, answer):
    assert setup.run("github", ASKED="deployment-branch-policies", ANSWER=answer) == 1
    assert not setup.state["gh"]


def test_no_value_is_shown_or_stands_in_a_command(setup):
    said = ""
    for command in (("google",), ("keys",), ("github",), ("relay", setup.relay_folder()), ("show",)):
        assert setup.run(*command) == 0, setup.words
        said += setup.words
    ticket = setup.value(API)["CYTELLECT_TICKET_KEY"]
    said += " ".join(call["said"] for call in setup.state["calls"]) + (setup.home / ".cytellect-staging.json").read_text() + " ".join(setup.asked)
    for secret in ("p@ss", "p%40ss", "R2-SECRET", "MODAL-SECRET", "CLOUDFLARE-SECRET", "PRIVATE-HALF", ticket):
        assert secret not in said


# The first version, placed by hand

COMMIT, ADDRESS = "c" * 40, "https://cytellect-api-x-an.a.run.app"
APP = "cytellect-app-staging"
# Instead of scripts/cloud_place.sh, which has tests of its own: notes the part and its values, and does what is seen from outside.
PLACE = r'''
import json, os, sys
from pathlib import Path
part, commit = sys.argv[1:]
state, home = Path(os.environ["IMITATED"]), Path(os.environ["HOME"])
now, folder = json.loads(state.read_text()), home / ".cache/cytellect-cloud" / commit
given = {n: v for n, v in os.environ.items() if n.startswith("CLOUD_") or n in ("GITHUB_REPOSITORY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "WRANGLER_WRITE_LOGS")}
now.setdefault("parts", []).append([part, commit, given])
if os.environ.get("STOPS") == part: state.write_text(json.dumps(now)); sys.exit(1)
if part == "fetch":
    for name in ("app-worker", "proposal-worker"):
        (folder / "tree/services" / name / "node_modules/wrangler/bin").mkdir(parents=True, exist_ok=True)
        (folder / "tree/services" / name / "node_modules/wrangler/bin/wrangler.js").touch()
    (folder / "api").mkdir(exist_ok=True)
    (folder / "api/api.txt").write_text("ghcr.io/genellect/cytellect-cloud-api@sha256:" + "d" * 64)
elif part == "front-settings":
    (folder / "tree/services/app-worker/wrangler.toml").write_text(f'name = "{os.environ.get("NAMED", "cytellect-app-staging")}"\n')
elif part == "relay":
    (folder / "tree/services/proposal-worker/wrangler.generated.json").write_text(given["CLOUD_RELAY_OWNER_EMAIL"])
    now.setdefault("workers", {}).setdefault("cytellect-proposal-staging", {})
elif part == "api":
    now["service"] = SERVICE
state.write_text(json.dumps(now))
if os.environ.get("LOST") == part: sys.exit(1)
'''


def service(**changed: str) -> dict:
    said = {"CYTELLECT_ENVIRONMENT": "staging", "CYTELLECT_APP_ORIGIN": ORIGIN, "commit": COMMIT, "url": ADDRESS, **changed}
    env = [{"name": name, "value": said[name]} for name in ("CYTELLECT_ENVIRONMENT", "CYTELLECT_APP_ORIGIN")]
    return {"metadata": {"name": API}, "spec": {"template": {"metadata": {"labels": {"commit": said["commit"]}}, "spec": {"containers": [{"env": env}]}}},
            "status": {"url": said["url"], "latestReadyRevisionName": "one", "traffic": [{"revisionName": "one", "percent": 100}]}}


@pytest.fixture
def first(setup, tmp_path):
    """After `keys`, in a clone of the repository."""
    root = tmp_path / "clone"
    (root / "scripts").mkdir(parents=True)
    for name in ("scripts/cloud_release.py", "scripts/ci_changes.py", "scripts/cloud_check.py", "scripts/linux_setup.sh", "package.json",
                 *(f"services/proposal-worker/scripts/{sql}.sql" for sql in ("join-lab", "leave-lab", "end-sessions", "add-session"))):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes((ROOT / name).read_bytes())
    (root / "scripts/cloud_place.sh").write_text(f'exec {sys.executable} -IS "$(dirname "$0")/place.py" "$@"\n')
    (root / "scripts/place.py").write_text(PLACE.replace("SERVICE", repr(service())))
    setup.patch.setattr(setup.tool, "ROOT", root)
    setup.changes = {"added": [], "removed": [], "updated": [], "conflicting": []}
    setup.asks, setup.public, setup.owner, setup.ready = [], True, {"result": {"service": APP}}, 503

    def fetched(address, headers=None, given=None):
        setup.asks.append((address, headers, given))
        if address.endswith("/v1/ready"):
            return setup.ready, b""
        if "/v2/" in address:
            return 200 if setup.public else 401, b""
        return 200, json.dumps({"result": setup.changes} if "changeset" in address else setup.owner if "domains/records/" in address else {"token": "t"}).encode()

    setup.patch.setattr(setup.tool, "fetched", fetched)
    setup.taken = None

    def resolved(host, port):
        if not setup.taken:
            raise setup.tool.socket.gaierror(setup.tool.socket.EAI_NONAME, "no such name")
        return [host, port]

    setup.patch.setattr(setup.tool.socket, "getaddrinfo", resolved)
    setup.typed |= {"ログインに使う": " Researcher@Example.AC.jp ", "もう一度": "researcher@example.ac.jp", "Resend": "RESEND-VALUE", "クライアント ID": "1-a.apps.googleusercontent.com", "クライアント シークレット": "LOGIN-VALUE"}
    assert setup.run("keys") == 0, setup.words
    return setup


def parts(setup) -> list[str]:
    return [part for part, _, _ in setup.state.get("parts", [])]


def done(setup, *command: str, since: int = 0) -> list[str]:
    return [call["said"] for call in setup.state["calls"][since:] if any(words in call["said"] for words in command)]


CHANGES = ("add-iam-policy-binding", " create ", " update ", "secret put", " deploy ", "secret set", " destroy ")


def test_the_first_version_is_placed_in_three_commands(first):
    assert first.run("place-api") == 0, first.words
    assert parts(first) == ["fetch", "database", "api"] and {commit for _, commit, _ in first.state["parts"]} == {COMMIT}
    assert first.state["callers"] == [f"serviceAccount:cytellect-{name}@{PROJECT}.iam.gserviceaccount.com" for name in ("front", "tick")]
    assert first.state["gh"]["API_ORIGIN"] == ADDRESS
    assert first.run("place-entry") == 0, first.words
    assert parts(first)[3:] == ["fetch", "front-settings", "relay"]
    relay, entry = first.state["workers"][RELAY], first.state["workers"][APP]
    assert json.loads(relay["IDENTITY_SIGNING_KEY"]) == first.value(IDENTITY) and len(relay["ADMIN_SIGNING_KEY"]) >= 48
    assert (relay["RESEND_API_KEY"], relay["GOOGLE_LOGIN_CLIENT_SECRET"]) == ("RESEND-VALUE", "LOGIN-VALUE")
    assert json.loads(entry["GOOGLE_SERVICE_ACCOUNT_KEY"]) == {"private_key": "FRONT-KEY", "private_key_id": "key0"}
    assert first.state["file"].startswith("/dev/shm/") and not Path(first.state["file"]).exists()
    assert first.state["domain"] == ORIGIN.removeprefix("https://") and first.state["gh"]["RELAY_DATABASE_ID"] == "1" * 36
    assert first.run("tick") == 0, first.words
    clock = first.state["clock"]
    assert clock["uri"] == f"{ADDRESS}/v1/internal/maintenance/tick" and clock["oidc-token-audience"] == ADDRESS
    assert clock["oidc-service-account-email"] in first.value(API)["CYTELLECT_MAINTENANCE_CALLERS"]
    assert {call["account"] for call in first.state["calls"] if "wrangler.js" in call["said"]} == {NUMBER}
    assert first.run("forget", "--sign-in-works") == 0 and first.run("place-entry") == 0, first.words


def test_cloud_place_gets_every_value_that_it_asks_for(first):
    assert first.run("place-api") == 0 and first.run("place-entry") == 0
    text = (ROOT / "scripts/cloud_place.sh").read_text()
    functions = {"database": ("job",), "front-settings": ("front_settings",)}
    for part, _, given in first.state["parts"]:
        body = "".join(re.search(rf"^{name}\(\) \{{.*?\n\}}", text, re.S | re.M)[0] for name in functions.get(part, (part,)))
        asked = {name for line in re.findall(r"need ((?:[A-Z_]+ ?(?:\\\n\s*)?)+)", body) for name in re.findall(r"[A-Z_]{4,}", line)}
        assert asked and asked <= {name for name, value in given.items() if value}, part
        assert not {"CLOUD_FOLDER", "CLOUD_LIVE"} & set(given)


@pytest.mark.parametrize("command", ["place-api", "place-entry", "tick"])
def test_a_second_run_on_another_day_changes_nothing_that_is_complete(first, command):
    """A release may have replaced what was placed by hand."""
    for one in ("place-api", "place-entry", "tick"):
        assert first.run(one) == 0, first.words
    (first.home / ".cytellect-staging.json").write_text(json.dumps({"names": [PROJECT, "demo-store-1", ORIGIN]}))
    before, since, placed = first.state, len(first.state["calls"]), len(first.state["parts"])
    assert first.run(command) == 0, first.words
    assert {name: set(had) for name, had in first.state["workers"].items()} == {name: set(had) for name, had in before["workers"].items()}
    assert first.state["workers"] == before["workers"] and first.state["service"] == before["service"] and first.state["keys"] == before["keys"]
    assert not {"api", "database", "relay"} & set(parts(first)[placed:])
    # The signing key goes there once more, the same one, as the note that the relay has it is gone.
    assert not [call for call in done(first, " deploy ", "secret put", "keys create", "jobs create", since=since) if "put IDENTITY" not in call]


@pytest.mark.parametrize("fails", ["gh auth", "git -C", "artifacts?name", "/runs/", "run services list", "run services add-iam", "get-iam-policy", "gh secret set", "versions access"])
def test_place_api_goes_on_after_a_failure_anywhere(first, fails):
    assert first.run("place-api", FAIL=fails) == 1 and "止まりました" in first.words
    assert first.run("place-api") == 0, first.words
    assert parts(first).count("api") == 1 and first.state["gh"]["API_ORIGIN"] == ADDRESS


@pytest.mark.parametrize("part", ["fetch", "database", "api"])
def test_place_api_goes_on_after_a_part_that_stopped(first, part):
    assert first.run("place-api", STOPS=part) == 1 and parts(first)[-1] == part
    assert "gh" not in first.state or "API_ORIGIN" not in first.state["gh"]
    assert first.run("place-api") == 0, first.words
    if part == "database":
        assert first.run("place-api", STOPS="database") == 0, "it is placed: the database is not touched again"


def test_an_api_whose_answer_was_lost_is_not_placed_twice(first):
    assert first.run("place-api", LOST="api") == 1
    assert first.run("place-api") == 0 and parts(first).count("api") == 1


def test_workers_that_cannot_be_asked_are_not_taken_for_missing(first):
    first.run("place-api")
    assert first.run("place-entry") == 0, first.words
    placed, since = len(parts(first)), len(first.state["calls"])
    assert first.run("place-entry", FAIL="deployments status") == 1
    assert "relay" not in parts(first)[placed:] and not done(first, " deploy ", "secret put", "keys create", since=since)


def test_the_reason_of_the_database_is_shown_without_anything_else(first):
    assert first.run("place-api", STOPS="database") == 1
    assert "cloud_check_failed: database: schema_outdated" in first.words and "people.example" not in first.words
    [asked] = done(first, "logging read")
    since = time.mktime(time.strptime(re.search(r'timestamp>="(.*?)"', asked)[1], "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
    assert 0 <= time.time() - since < 60, "not what an earlier try has written"


@pytest.mark.parametrize("fails", ["gh auth", "d1 list", "gh secret set RELAY", "deployments status", "secret list", "put IDENTITY_SIGNING_KEY", "put ADMIN_SIGNING_KEY", "put RESEND_API_KEY",
                                   "put GOOGLE_LOGIN_CLIENT_SECRET", "keys list", " deploy ", "keys create", "run services list"])
def test_place_entry_goes_on_after_a_failure_anywhere(first, fails):
    first.run("place-api")
    assert first.run("place-entry", FAIL=fails) == 1, fails
    kept = first.state.get("workers", {}).get(RELAY, {}).get("ADMIN_SIGNING_KEY")
    assert first.run("place-entry") == 0, first.words
    assert len(first.state["keys"]) == 1 and len(first.state["workers"][RELAY]) == 5
    assert kept in (None, first.state["workers"][RELAY]["ADMIN_SIGNING_KEY"])


@pytest.mark.parametrize("lost", ["put IDENTITY_SIGNING_KEY", "put ADMIN_SIGNING_KEY", "put GOOGLE_LOGIN_CLIENT_ID", " deploy ", "--domain"])
def test_place_entry_goes_on_after_a_lost_answer(first, lost):
    first.run("place-api")
    assert first.run("place-entry", LOST=lost) == 1
    kept = first.state["workers"][RELAY].get("ADMIN_SIGNING_KEY")
    if lost == "--domain":
        first.taken = True
        first.patch.setattr(first.tool, "unclaimed", lambda origin: None)  # It shows the first screen there, which has a test of its own.
    assert first.run("place-entry") == 0, first.words
    assert len(first.state["keys"]) == 1 and kept in (None, first.state["workers"][RELAY]["ADMIN_SIGNING_KEY"])


# The key with which the entry calls the API


def in_use(first) -> str:
    return json.loads(first.state["workers"][APP]["GOOGLE_SERVICE_ACCOUNT_KEY"])["private_key_id"]


def to_delete(first) -> list[str]:
    return re.findall(r"keys delete (\w+) ", first.words)


def arrives(first) -> None:
    """What was sent and had no answer is there after all."""
    state = first.state
    worker, name, text = state.pop("late")
    state["workers"][worker][name] = text
    (first.home / "state.json").write_text(json.dumps(state))


SENT = "put GOOGLE_SERVICE_ACCOUNT_KEY"


@pytest.mark.parametrize("late", [{}, {"LATE": "yes"}])
@pytest.mark.parametrize("unseen", [{}, {"UNSEEN": "GOOGLE_SERVICE_ACCOUNT_KEY"}])
def test_a_key_whose_arrival_is_not_known_is_replaced_and_never_called_unused_before(first, late, unseen):
    """The list of the entry's secrets can be old, and shows no difference between two keys."""
    first.run("place-api")
    assert first.run("place-entry", LOST=SENT, **late) == 1 and not to_delete(first)
    if late:
        arrives(first)
    for _ in range(2):
        assert first.run("place-entry", **unseen) == 1 and "10 分" in first.words and not to_delete(first)
    assert first.state["keys"].keys() == {"key0"} and in_use(first) == "key0"
    first.later = 700
    assert first.run("place-entry", **unseen) == 0, first.words
    assert in_use(first) == "key1" and to_delete(first) == ["key0"] and "届いたか、分かりません" in first.words
    assert first.run("place-entry", **unseen) == 0 and in_use(first) == "key1" and to_delete(first) == ["key0"]


def test_a_key_that_google_made_twice_is_named(first):
    first.run("place-api")
    assert first.run("place-entry", TIMES="3") == 0, first.words
    assert in_use(first) == "key2" and to_delete(first) == ["key0", "key1"]


def test_a_second_key_that_a_list_did_not_show_is_named_the_next_time(first):
    first.run("place-api")
    assert first.run("place-entry", TIMES="2", UNSEEN="key0") == 0 and not to_delete(first)
    assert first.run("place-entry") == 0 and to_delete(first) == ["key0"]


def test_while_google_does_not_list_the_key_in_use_no_other_one_is_named(first):
    first.run("place-api")
    assert first.run("place-entry", TIMES="2", UNSEEN="key1") == 0 and "まだ出ていません" in first.words and not to_delete(first)
    assert first.run("place-entry", UNSEEN="key1") == 0 and not to_delete(first) and in_use(first) == "key1"


def test_a_key_whose_making_had_no_answer_is_named_only_after_a_later_one_is_in_use(first):
    first.run("place-api")
    assert first.run("place-entry", LOST="keys create") == 1
    assert first.run("place-entry") == 1 and "10 分" in first.words and not to_delete(first)
    first.later = 700
    assert first.run("place-entry") == 0 and in_use(first) == "key1" and to_delete(first) == ["key0"]


def test_a_window_that_was_closed_while_the_key_was_sent(first):
    first.run("place-api")
    real = first.tool.call

    def cut(*command, **given):
        answer = real(*command, **given)
        if "GOOGLE_SERVICE_ACCOUNT_KEY" in command:
            raise KeyboardInterrupt
        return answer

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(first.tool, "call", cut)
        assert first.run("place-entry") == 1 and "中止しました" in first.words
    assert first.run("place-entry") == 1 and "10 分" in first.words
    first.later = 700
    assert first.run("place-entry") == 0 and to_delete(first) == ["key0"] and in_use(first) == "key1"


def test_without_the_note_nobody_is_called_unused_and_the_key_can_be_replaced_on_request(first):
    first.run("place-api")
    first.run("place-entry", TIMES="2")
    (first.home / ".cytellect-staging.json").write_text(json.dumps({"names": [PROJECT, "demo-store-1", ORIGIN]}))
    assert first.run("place-entry") == 0 and not to_delete(first) and "--new-entry-key" in first.words and in_use(first) == "key1"
    assert first.run("place-entry", "--new-entry-key") == 1 and "10 分" in first.words, "what was made a moment ago may still arrive"
    first.later = 700
    assert first.run("place-entry", "--new-entry-key", ENABLED="yes") == 1 and in_use(first) == "key1"
    assert first.run("place-entry", "--new-entry-key") == 0, first.words
    assert in_use(first) == "key2" and to_delete(first) == ["key0", "key1"]


def test_a_key_in_use_that_google_no_longer_has_is_replaced_and_that_is_said(first):
    first.run("place-api")
    first.run("place-entry")
    assert first.run("place-entry", UNSEEN="key0") == 0 and in_use(first) == "key0", "a list can be old"
    first.later = 700
    assert first.run("place-entry", UNSEEN="key0") == 0 and "Google にありません" in first.words and in_use(first) == "key1"


def test_a_key_that_somebody_else_made_later_is_not_called_unused(first):
    first.run("place-api")
    first.run("place-entry")
    state = first.state
    state["keys"]["hand"] = "2099-01-01T00:00:00Z"
    (first.home / "state.json").write_text(json.dumps(state))
    assert first.run("place-entry") == 0 and not to_delete(first) and "知らない鍵" in first.words and "hand" in first.words


@pytest.mark.parametrize("answer", ["{}", "[{}]", '[{"name": "a/keys/k"}]', '[{"name": "a/keys/k", "validAfterTime": "soon"}]'])
def test_keys_that_cannot_be_read_stop_the_command(first, answer):
    first.run("place-api")
    assert first.run("place-entry", ASKED="keys list", ANSWER=answer) == 1 and not first.state.get("keys")


def test_an_old_list_does_not_bring_the_first_screen_or_the_first_relay_back(first):
    first.run("place-api")
    first.run("place-entry")
    since, placed = len(first.state["calls"]), len(parts(first))
    kept = first.state["workers"]
    assert first.run("place-entry", UNSEEN="GOOGLE_SERVICE_ACCOUNT_KEY IDENTITY_SIGNING_KEY ADMIN_SIGNING_KEY RESEND_API_KEY") == 0, first.words
    assert not done(first, " deploy ", "secret put", since=since) and "relay" not in parts(first)[placed:] and first.state["workers"] == kept


@pytest.mark.parametrize("name", ["cytellect-proposal-staging", "cytellect-app-staging"])
def test_only_the_word_of_cloudflare_means_that_a_worker_is_not_there(first, name):
    first.run("place-api")
    state = first.state
    state["workers"] = {name: {}}
    (first.home / "state.json").write_text(json.dumps(state))
    for answer in ("null", "{}", '[{"title": "x"}]', "no JSON"):
        since = len(first.state["calls"])
        assert first.run("place-entry", ASKED="secret list" if name == RELAY else "secret list --cwd", ANSWER=answer) == 1
        assert "ADMIN_SIGNING_KEY" not in first.state["workers"].get(RELAY, {}) or name != RELAY
        assert not done(first, "keys create", since=since)


@pytest.mark.parametrize("body", [b"<html>somebody else</html>", b""])
def test_an_address_that_somebody_else_has_is_not_taken_over(first, body):
    first.run("place-api")
    first.taken, asked = True, first.tool.fetched
    first.patch.setattr(first.tool, "fetched", lambda address, headers=None, given=None: (200, body))
    assert first.run("place-entry") == 1 and "もう何かが使っています" in first.words
    assert "domain" not in first.state and not first.state.get("keys")
    first.patch.setattr(first.tool, "fetched", lambda address, headers=None, given=None: asked(address, headers, given) if "changeset" in address else (200, b"cytellect-app-staging: preparing\n"))
    assert first.run("place-entry") == 0, first.words


@pytest.mark.parametrize("changes", [{"conflicting": [{"hostname": "x"}]}, {"updated": [{"id": "r1", "hostname": "x", "modified": True}]}, {"conflicting": None}, {"updated": None}, {"updated": [{}]}, None])
def test_an_address_that_cloudflare_has_for_something_else_is_not_taken_over(first, changes):
    """Also a record that leads nowhere, which nobody can look up."""
    first.run("place-api")
    good, first.owner = first.changes, {"result": {"service": "cytellect-app"}}
    first.changes = changes and {**good, **changes}
    assert first.run("place-entry") == 1 and "domain" not in first.state and not first.state.get("keys")
    first.changes = {**good, "updated": [{"hostname": "x", "modified": False}]}
    assert first.run("place-entry") == 0, first.words
    [address, headers, given] = next(asked for asked in first.asks if "changeset" in asked[0])
    assert address == f"https://api.cloudflare.com/client/v4/accounts/{NUMBER}/workers/scripts/{APP}/domains/changeset?replace_state=true"
    assert headers["Authorization"] == "Bearer CLOUDFLARE-SECRET" and json.loads(given) == [{"hostname": ORIGIN.removeprefix("https://")}]


@pytest.mark.parametrize("origin", ["https://cytellect.app", "https://www.cytellect.app", "https://app.cytellect.app", "https://api.cytellect.app"])
def test_an_address_of_production_is_refused_whether_typed_or_noted(setup, origin):
    setup.typed["画面の住所"] = origin
    for command in ("google", "keys", "github", "show", "place-api", "place-entry", "tick", "release"):
        assert setup.run(command) == 1 and "本番のもの" in setup.words
    assert not (setup.home / "state.json").exists(), "no tool was asked"


def test_settings_of_another_entry_are_not_placed(first):
    first.run("place-api")
    since = len(first.state["calls"])
    assert first.run("place-entry", NAMED="cytellect-app") == 1 and not done(first, "wrangler.js", since=since)


def test_the_token_of_cloudflare_is_seen_only_by_what_needs_it(first):
    first.run("place-api")
    assert first.run("place-entry", CLOUDFLARE_API_TOKEN="CLOUDFLARE-SECRET", CLOUDFLARE_API_KEY="key", CF_API_BASE_URL="https://example.com") == 0
    wrangler = [call for call in first.state["calls"] if "wrangler.js" in call["said"]]
    assert {(call["token"], call["logs"], tuple(call["more"])) for call in wrangler} == {("CLOUDFLARE-SECRET", "false", ())}
    assert {call["token"] for call in first.state["calls"] if "wrangler.js" not in call["said"]} == {None}
    assert {part for part, _, given in first.state["parts"] if given.get("CLOUDFLARE_API_TOKEN")} == {"relay"}
    assert [given["WRANGLER_WRITE_LOGS"] for part, _, given in first.state["parts"] if part == "relay"] == ["false"]


@pytest.mark.parametrize("status", [{}, {"conditions": [{"type": "Ready", "status": "False"}]}])
def test_an_api_that_never_started_does_not_lock_the_values(first, status):
    first.typed["R2 の Secret"] = "ANOTHER"
    assert first.run("keys", PLACED=json.dumps(status)) == 0 and first.value(API)["CYTELLECT_OBJECT_SECRET_ACCESS_KEY"] == "ANOTHER"
    assert first.run("place-api", PLACED=json.dumps(status)) == 0 and "api" in parts(first)


@pytest.mark.parametrize("status", [None, [], {"traffic": "all"}, {"latestReadyRevisionName": "one"}, {"traffic": [{"revisionName": "a", "percent": 50}, {"revisionName": "b", "percent": 50}]}])
def test_an_api_whose_state_is_not_clear_stops_both_commands(first, status):
    before = first.state["secrets"]
    for command in ("keys", "place-api"):
        assert first.run(command, PLACED=json.dumps(status)) == 1 and not parts(first)
    assert first.state["secrets"] == before


def test_an_api_with_two_versions_in_use_is_for_a_person_to_look_at(first):
    state = first.state
    state["service"] = service()
    state["service"]["status"]["traffic"] = [{"revisionName": "a", "percent": 50}, {"revisionName": "b", "percent": 50}]
    (first.home / "state.json").write_text(json.dumps(state))
    since = len(state["calls"])
    for command in ("keys", "place-api", "place-entry", "tick"):
        assert first.run(command) == 1 and "どの版" in first.words and not done(first, *CHANGES, since=since)


@pytest.mark.parametrize(("owner", "code"), [({"result": {"service": APP}}, 0), ({"result": {"service": "cytellect-app"}}, 1), ({"result": {}}, 1), ({"result": {"service": None}}, 1), ({"result": None}, 1), ([], 1)])
def test_an_address_that_our_own_entry_has_already_is_no_obstacle(first, owner, code):
    """As after a lost answer: Cloudflare then names a row that is to change, and Wrangler asks whose it is."""
    first.run("place-api")
    first.changes, first.owner = {**first.changes, "updated": [{"id": "r1", "modified": True}]}, owner
    assert first.run("place-entry") == code, first.words
    assert ("domain" in first.state) == (code == 0)
    assert first.asks[-1][0] == f"https://api.cloudflare.com/client/v4/accounts/{NUMBER}/workers/domains/records/r1"
    first.changes["conflicting"], first.owner = [{"hostname": "x"}], {"result": {"service": APP}}
    if code:
        assert first.run("place-entry") == 1 and "domain" not in first.state, "a record of the DNS stays an obstacle"


def without(first, worker: str, *names: str) -> None:
    """Somebody takes secrets away at Cloudflare."""
    state = first.state
    for name in names:
        del state["workers"][worker][name]
    (first.home / "state.json").write_text(json.dumps(state))


def test_a_secret_that_somebody_took_away_is_asked_for_again_after_ten_minutes(first):
    first.run("place-api")
    first.run("place-entry")
    without(first, RELAY, "GOOGLE_LOGIN_CLIENT_SECRET")
    first.later, first.typed["クライアント シークレット"] = 4000, "ANOTHER-LOGIN"
    assert first.run("place-entry") == 0 and first.state["workers"][RELAY]["GOOGLE_LOGIN_CLIENT_SECRET"] == "ANOTHER-LOGIN"
    without(first, RELAY, "RESEND_API_KEY", "IDENTITY_SIGNING_KEY")
    first.later, first.typed["Resend"] = 9000, "ANOTHER-RESEND"
    assert first.run("place-entry") == 0, first.words
    relay = first.state["workers"][RELAY]
    assert relay["RESEND_API_KEY"] == "ANOTHER-RESEND" and json.loads(relay["IDENTITY_SIGNING_KEY"]) == first.value(IDENTITY)
    without(first, RELAY, *relay)
    first.later = 18000
    assert first.run("place-entry") == 0 and len(first.state["workers"][RELAY]) == 5 and parts(first).count("relay") == 3
    first.later = 27000
    assert first.run("forget", "--sign-in-works") == 0
    without(first, RELAY, "IDENTITY_SIGNING_KEY")
    since = len(first.state["calls"])
    assert first.run("place-entry") == 1 and "鍵の一覧と交換" in first.words and not done(first, "secret put", since=since)


@pytest.mark.parametrize("name", ["RESEND_API_KEY", "GOOGLE_LOGIN_CLIENT_ID", "GOOGLE_LOGIN_CLIENT_SECRET"])
def test_a_mistyped_secret_of_the_relay_can_be_replaced(first, name):
    first.run("place-api")
    first.run("place-entry")
    before = first.state["workers"][RELAY]
    first.typed |= {"Resend": "RIGHT", "クライアント ID": "right.apps.googleusercontent.com", "クライアント シークレット": "RIGHT"}
    assert first.run("place-entry", "--replace", name, FAIL=f"put {name}") == 1 and first.state["workers"][RELAY] == before
    assert first.run("place-entry") == 0, "without the flag as well: whether it arrived was not known"
    after = first.state["workers"][RELAY]
    assert "right" in after[name].lower() and {one for one in after if after[one] != before[one]} == {name}
    since = len(first.state["calls"])
    assert first.run("place-entry") == 0 and not done(first, "secret put", since=since)


def test_a_relay_that_is_placed_anew_gets_everything_also_when_the_window_was_closed(first):
    first.run("place-api")
    first.run("place-entry")
    state = first.state
    del state["workers"][RELAY]
    (first.home / "state.json").write_text(json.dumps(state))
    assert first.run("place-entry", LOST="relay") == 1
    assert first.run("place-entry") == 0 and len(first.state["workers"][RELAY]) == 5


def test_an_entry_that_is_placed_anew_is_not_called_placed_before_it_has_a_key(first):
    first.run("place-api")
    first.run("place-entry")
    state = first.state
    del state["workers"][APP]
    (first.home / "state.json").write_text(json.dumps(state))
    for _ in range(2):
        assert first.run("place-entry") == 1 and "10 分" in first.words and "置きました" not in first.words
        assert first.state["workers"][APP] == {}
    first.later = 700
    assert first.run("place-entry") == 0 and in_use(first) == "key1", first.words


def test_a_young_key_that_nobody_noted_may_still_arrive(first):
    first.run("place-api")
    first.run("place-entry")
    first.later = 5000
    state = first.state
    state["keys"]["hand"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 4900))
    (first.home / "state.json").write_text(json.dumps(state))
    assert first.run("place-entry", "--new-entry-key") == 1 and "10 分" in first.words and in_use(first) == "key0"
    first.later = 5600
    assert first.run("place-entry", "--new-entry-key") == 0 and to_delete(first) == ["key0", "hand"]


@pytest.mark.parametrize(("fails", "code"), [(2, 0), (3, 1)])
def test_a_secret_is_sent_three_times(first, fails, code):
    first.run("place-api")
    assert first.run("place-entry", FAIL="put RESEND_API_KEY", FAILS=str(fails)) == code
    assert len(done(first, "put RESEND_API_KEY")) == 3


@pytest.mark.parametrize("origin", ["https://app-staging.example.com.", "https://App-Staging.example.com", "https://cytellect.app.", "https://localhost", "https://a..b"])
def test_an_address_that_a_browser_would_write_in_another_way_is_refused(setup, origin):
    setup.typed["画面の住所"] = origin
    assert setup.run("google") == 1 and "形が違います" in setup.words
    (setup.home / ".cytellect-staging.json").write_text(json.dumps({"names": [PROJECT, "demo-store-1", origin]}))
    assert setup.run("google") == 1 and "形が違います" in setup.words and not (setup.home / "state.json").exists()


def test_release_waits_for_the_first_ones_that_are_placed_by_hand(first):
    first.public = False
    assert first.run("release") == 0 and first.state["runs"] == 1 and "入口で赤く止まります" in first.words, "the first build"
    assert first.run("release", "--stop") == 0
    first.public = True
    assert first.run("release") == 1 and "先に place-api" in first.words
    first.run("place-api")
    assert first.run("release") == 1 and "先に place-entry" in first.words and first.state["runs"] == 1 and not first.state["enabled"]
    first.run("place-entry")
    assert first.run("release") == 0 and first.state["runs"] == 2
    (first.home / ".cytellect-staging.json").write_text(json.dumps({"names": [PROJECT, "demo-store-1", ORIGIN]}))
    assert first.run("release") == 1
    first.ready = 200
    assert first.run("release") == 0, "without the notes the entry itself answers"


def test_release_builds_again_when_no_version_is_left(first):
    assert first.run("release", MISSING=" ".join(f"cloud-{one * 40}-api" for one in "cbd")) == 0 and "残っていない" in first.words and first.state["runs"] == 1
    assert first.run("release", FAIL="artifacts?name") == 1 and first.state["runs"] == 1


@pytest.mark.parametrize("fails", ["gh run list", "gh variable set", "gh workflow run"])
def test_a_release_that_did_not_start_says_what_stays_on(first, fails):
    first.public = False
    assert first.run("release", FAIL=fails) == 1
    assert bool(first.state.get("enabled")) == (fails == "gh workflow run")
    assert ("かもしれません" in first.words) == (fails != "gh run list")


def test_release_starts_one_run_and_stops_what_follows(first):
    first.public = False
    assert first.run("release") == 0, first.words
    assert first.state["enabled"] and first.state["runs"] == 1
    assert first.run("release", RUNS="queued") == 0 and first.state["runs"] == 1 and "もう動いています" in first.words
    first.public = True
    assert first.run("place-api") == 1 and "release --stop" in first.words
    first.public = False
    for _ in range(2):
        assert first.run("release", "--stop") == 0 and not first.state["enabled"] and "動いている実行" not in first.words
    assert first.run("release", "--stop", RUNS="in_progress") == 0 and "動いている実行は、終わりまで続きます" in first.words
    assert first.run("release", FAIL="gh workflow run") == 1 and first.run("release") == 0 and first.state["runs"] == 2


def test_an_address_that_cannot_be_looked_up_is_not_taken_for_free(first):
    first.run("place-api")

    def unknown(*_):
        raise first.tool.socket.gaierror(first.tool.socket.EAI_AGAIN, "try again")

    first.patch.setattr(first.tool.socket, "getaddrinfo", unknown)
    assert first.run("place-entry") == 1 and "domain" not in first.state


@pytest.mark.parametrize("wrong", [{"CYTELLECT_ENVIRONMENT": "production"}, {"CYTELLECT_APP_ORIGIN": "https://app.example.com"}, {"url": "https://api.example.com"}, {"commit": "main"}])
@pytest.mark.parametrize("command", ["place-api", "place-entry", "tick"])
def test_another_api_is_not_touched(first, command, wrong):
    state = first.state
    state["service"] = service(**wrong)
    (first.home / "state.json").write_text(json.dumps(state))
    since = len(state["calls"])
    assert first.run(command) == 1 and not done(first, *CHANGES, since=since) and not parts(first)


@pytest.mark.parametrize("command", ["place-api", "place-entry", "tick"])
@pytest.mark.parametrize("wrong", [{"REMOTE": "https://github.com/somebody/cytellect.git"}, {"CHANGED": "scripts/cloud_place.sh"}, {"ASKED": "run services list", "ANSWER": "{}"},
                                   {"ASKED": "run services list", "ANSWER": '[{"metadata": {}}]'}])
def test_nothing_changes_from_another_clone_or_without_a_readable_answer(first, command, wrong):
    since = len(first.state["calls"])
    assert first.run(command, **wrong) == 1 and not done(first, *CHANGES, since=since) and not parts(first)


def test_another_bucket_or_account_or_missing_keys_stop_at_once(first):
    notes = first.home / ".cytellect-staging.json"
    first.run("place-api")
    since = len(first.state["calls"])
    assert first.run("place-entry", CLOUDFLARE_ACCOUNT_ID="b" * 32) == 1 and not done(first, "wrangler.js", since=since)
    notes.write_text(json.dumps({"names": [PROJECT, "another-store", ORIGIN]}))
    for command in ("place-api", "place-entry", "tick"):
        assert first.run(command) == 1 and "保管先の名前" in first.words
    notes.write_text(json.dumps({"names": [PROJECT, "demo-store-1", ORIGIN]}))
    first.put(JOBS, v1=None)
    assert first.run("place-api") == 1 and "先に keys" in first.words


def test_the_order_is_kept(first):
    for command in ("place-entry", "tick"):
        assert first.run(command) == 1 and "先に place-api" in first.words
    first.patch.setattr(first.tool, "ROOT", first.home)
    assert first.run("place-api") == 1 and "git clone" in first.words


def test_the_version_is_the_newest_whose_parts_are_all_there(first):
    assert first.run("place-api", MISSING=f"cloud-{'c' * 40}-screen") == 0, first.words
    assert {commit for _, commit, _ in first.state["parts"]} == {"b" * 40}


def test_without_a_version_nothing_is_placed(first):
    assert first.run("place-api", MISSING=" ".join(f"cloud-{one * 40}-api" for one in "cbd")) == 1 and "build" in first.words and not parts(first)


@pytest.mark.parametrize("answers", [[(401, b"")], [(200, b"{}")], [(200, b'{"token": "t"}'), (404, b"")], [(200, b'{"token": "t"}'), (500, b"")]])
def test_an_image_that_cloud_run_cannot_read_stops_before_the_database(first, answers):
    left = iter(answers)
    first.patch.setattr(first.tool, "fetched", lambda address, headers=None, given=None: next(left))
    assert first.run("place-api") == 1 and parts(first) == ["fetch"]


def test_one_more_caller_of_the_api_is_noticed(first):
    assert first.run("place-api", CALLER="allUsers") == 1 and "API_ORIGIN" not in first.state["gh"]


@pytest.mark.parametrize("busy", [{"ENABLED": "yes"}, {"RUNS": "in_progress"}, {"FAIL": "gh variable list"}, {"FAIL": "gh run list"},
                                  {"ASKED": "gh run list", "ANSWER": "[{}]"}, {"ASKED": "gh variable list", "ANSWER": '{"message": "no"}'}])
def test_nothing_is_placed_beside_a_release(first, busy):
    assert first.run("place-api", **busy) == 1 and not parts(first)
    first.run("place-api")
    assert first.run("place-entry", **busy) == 1 and "relay" not in parts(first) and not first.state.get("workers")
    assert first.run("place-entry") == 0 and first.run("place-entry", ENABLED="yes") == 0, "what is complete is no longer placed"


def test_a_clock_whose_answer_was_lost_is_not_made_twice_and_one_that_was_stopped_stays_so(first):
    first.run("place-api")
    assert first.run("tick", LOST="jobs create") == 1
    assert first.run("tick", CLOCK="PAUSED") == 0 and "止まっています" in first.words and "resume" in first.words and "gh auth logout" in first.words


def test_no_value_of_the_first_version_is_shown_or_stands_in_a_command_or_on_the_disk(first):
    said = ""
    for command in ("place-api", "place-entry", "place-entry", "tick"):
        assert first.run(command) == 0, first.words
        said += first.words
    relay = first.state["workers"][RELAY]
    said += " ".join(call["said"] for call in first.state["calls"]) + " ".join(first.asked)
    said += "".join(path.read_text() for path in (first.home / ".cache").rglob("*") if path.is_file()) + (first.home / ".cytellect-staging.json").read_text()
    for value in ("RESEND-VALUE", "LOGIN-VALUE", "FRONT-KEY", "PRIVATE-HALF", "CLOUDFLARE-SECRET", "owner@example.com", NUMBER, relay["ADMIN_SIGNING_KEY"]):
        assert value not in said


def test_a_closed_window_leaves_no_file_in_memory(first):
    first.run("place-api")
    real = first.tool.call

    def cut(*command, **given):
        answer = real(*command, **given)
        if "create" in command and "keys" in command:
            raise KeyboardInterrupt
        return answer

    first.patch.setattr(first.tool, "call", cut)
    assert first.run("place-entry") == 1 and "中止しました" in first.words and not Path(first.state["file"]).exists()


def test_the_tools_are_those_that_the_repository_pins(first):
    taken: list[str] = []
    data = tarred("gh_2.107.0_linux_amd64/bin/gh")
    first.patch.setattr(first.tool, "fetched", lambda address, headers=None, given=None: taken.append(address) or (200, data))
    (first.home / "bin/gh").unlink()
    first.patch.setenv("PATH", str(first.home / "bin"))
    with pytest.raises(first.tool.Stop, match="決めたものと違います"):
        first.tool.tools()
    first.patch.setattr(first.tool, "GH", (first.tool.GH[0], first.tool.hashlib.sha256(data).hexdigest()))
    first.tool.tools()
    kept = first.home / ".cache/cytellect-cloud/tools"
    assert (kept / "gh_2.107.0_linux_amd64/bin/gh").exists() and os.environ["PATH"].startswith(str(kept)) and len(taken) == 2
    assert f"node_version={first.tool.NODE[0]}\n" in (ROOT / "scripts/linux_setup.sh").read_text()
    (first.home / "bin/npm").write_text((first.home / "bin/git").read_text())
    (first.home / "bin/npm").chmod(0o755)
    first.patch.setenv("PNPM", "10.0.0")
    first.tool.tools()
    assert done(first, "npm install")[0].endswith("pnpm@" + json.loads((ROOT / "package.json").read_text())["packageManager"].split("@")[1])


def tarred(name: str) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as packed:
        inside = tarfile.TarInfo(name)
        inside.mode = 0o755
        packed.addfile(inside)
    return data.getvalue()


# The first person


PERSON = "researcher@example.ac.jp"


def rows(first, statement: str = "SELECT u.email, u.state, l.name, m.role, m.removed_at IS NULL AS now FROM users u JOIN lab_members m ON m.user_id = u.id "
         "JOIN labs l ON l.id = m.lab_id ORDER BY m.joined_at, u.email") -> list[tuple]:
    base = sqlite3.connect(first.home / "relay.db")
    try:
        return base.execute(statement).fetchall()
    finally:
        base.close()


def change(first, statement: str) -> None:
    base = sqlite3.connect(first.home / "relay.db")
    base.executescript(statement)
    base.close()


@pytest.fixture
def placed(first):
    assert first.run("place-api") == 0 and first.run("place-entry") == 0 and "次は person" in first.words, first.words
    return first


def as_somebody(setup, email: str, lab: str = "") -> None:
    setup.typed |= {"ログインに使う": email, "もう一度": email, "研究室の名前": lab}


def test_a_person_is_registered_once_and_the_next_one_joins_the_same_laboratory(placed):
    assert placed.run("person") == 0 and "「検証」に登録しました（代表）" in placed.words, placed.words
    assert rows(placed) == [(PERSON, "pending", "検証", "owner", 1)]
    assert placed.run("person") == 0 and "もう研究室「検証」に入っています（代表、r***@example.ac.jp）" in placed.words and placed.state["rows"] == 1
    as_somebody(placed, "second@example.ac.jp", "検 証")
    assert placed.run("person") == 0 and "（メンバー）" in placed.words
    assert [row[2:4] for row in rows(placed)] == [("検証", "owner"), ("検証", "member")] and len(rows(placed, "SELECT * FROM labs")) == 1
    as_somebody(placed, "second@example.ac.jp", "ほかの研究室")
    assert placed.run("person") == 1 and "移していません" in placed.words and len(rows(placed, "SELECT * FROM labs")) == 1


def test_a_name_with_signs_of_sql_stays_a_name(placed):
    name = "O'Brien; DROP TABLE users; --:email"
    as_somebody(placed, "first@example.ac.jp", name)
    assert placed.run("person") == 0, placed.words
    assert rows(placed) == [("first@example.ac.jp", "pending", name, "owner", 1)]


def test_what_the_relay_would_refuse_is_refused(placed):
    for name in ("x" * 81, "---", "a\nb", "見て https://example.com", "www.example.com", "a\u202eb", "\u3164\ufe0f"):
        as_somebody(placed, PERSON, name)
        assert placed.run("person") == 1 and "名前の形" in placed.words, name
    for email in ("", "no address", "a@b", "a'b@example.com", "x@example.com;", "a@example.com b@example.com", "\u017fato@example.com", "a" * 64 + "@" + "b" * 60 + ("." + "b" * 60) * 3 + ".jp"):
        as_somebody(placed, email)
        assert placed.run("person") == 1, email
    assert "rows" not in placed.state


def test_a_mistyped_address_is_noticed(placed):
    placed.typed["もう一度"] = "researcher@example.ac.jo"
    assert placed.run("person") == 1 and "2 回の" in placed.words and "rows" not in placed.state


def test_a_person_whose_access_was_ended_is_not_let_in(placed):
    placed.run("person")
    change(placed, "UPDATE users SET state = 'revoked'")
    assert placed.run("person") == 1 and "止められて" in placed.words and placed.state["rows"] == 1
    as_somebody(placed, "second@example.ac.jp")
    change(placed, "UPDATE labs SET state = 'closed'")
    assert placed.run("person") == 1 and "閉じられて" in placed.words and placed.state["rows"] == 1


def test_somebody_who_left_comes_back(placed):
    placed.run("person")
    change(placed, "UPDATE lab_members SET removed_at = 5")
    assert placed.run("person") == 0 and rows(placed) == [(PERSON, "pending", "検証", "owner", 1)]


def test_a_lost_answer_is_found_by_reading(placed):
    assert placed.run("person", LOST="--file") == 0 and "登録しました" in placed.words and len(rows(placed)) == 1


@pytest.mark.parametrize("fails", ["d1 list", "deployments status", "--command", "--file"])
def test_person_goes_on_after_a_failure(placed, fails):
    assert placed.run("person", FAIL=fails) == 1
    assert placed.run("person") == 0 and len(rows(placed)) == 1


def test_all_or_nothing_where_somebody_was_quicker(placed):
    placed.run("person")
    as_somebody(placed, "second@example.ac.jp", "新しい研究室")
    quicker = ("INSERT INTO users (email, state, created_at) VALUES ('second@example.ac.jp', 'pending', 1); INSERT INTO lab_members (lab_id, user_id, role, joined_at) "
               "SELECT l.id, u.id, 'member', 1 FROM labs l, users u WHERE u.email = 'second@example.ac.jp';")
    assert placed.run("person", MEANWHILE=quicker) == 1 and "頼まれた登録ではありません" in placed.words
    assert rows(placed, "SELECT name FROM labs") == [("検証",)]


@pytest.mark.parametrize("answer", ["{}", "[]", '[{"success": false, "results": []}, {"success": true, "results": []}]', '[{"success": true, "results": [{}]}, {"success": true, "results": []}]',
                                    '[{"success": true, "results": [{"email": "a", "state": "pending", "lab_id": "x", "role": "owner"}]}, {"success": true, "results": []}]'])
def test_people_that_cannot_be_read_stop_the_command(placed, answer):
    assert placed.run("person", ASKED="--command", ANSWER=answer) == 1 and "rows" not in placed.state


def test_person_comes_after_the_relay_and_only_in_staging(first):
    assert first.run("person") == 1 and "先に place-api" in first.words
    first.run("place-api")
    assert first.run("person") == 1 and "先に place-entry" in first.words
    assert not done(first, "d1 execute")
    first.run("place-entry")
    assert first.run("person", CLOUDFLARE_ACCOUNT_ID="b" * 32) == 1 and not done(first, "d1 execute")
    assert first.run("person", ASKED="d1 list", ANSWER='[{"name": "cytellect-proposal", "uuid": "9"}]') == 1 and not done(first, "d1 execute")
    assert first.run("person") == 0 and all(f"d1 execute {RELAY} --remote" in one for one in done(first, "d1 execute"))


def test_the_address_of_the_person_is_shown_nowhere(placed):
    assert placed.run("person") == 0
    said = placed.words
    change(placed, "UPDATE users SET state = 'revoked'")
    placed.run("person")
    said += placed.words + " ".join(call["said"] for call in placed.state["calls"]) + "".join(
        path.read_text() for path in [*(placed.home / ".cache").rglob("*"), placed.home / ".cytellect-staging.json"] if path.is_file())
    assert "esearcher" not in said and placed.state["file"].startswith("/dev/shm/") and not Path(placed.state["file"]).exists()


def take_out(setup, number: str = "1", **environment: str) -> int:
    setup.typed["外す人の番号"] = number
    return setup.run("person", "--remove", **environment)


def test_a_wrong_person_is_taken_out_and_the_right_one_represents_the_same_laboratory(placed):
    """As the owner meets it: nobody knows that the address was wrong, and the right one is no help to find it."""
    as_somebody(placed, "wrong@exampel.ac.jp")
    assert placed.run("person") == 0 and "w***@exampel.ac.jp" in placed.words and "person --remove" in placed.words and "wrong@" not in placed.words
    change(placed, "INSERT INTO web_sessions SELECT 'h', id, 1, 1, 9e15, NULL FROM users; INSERT INTO user_identities SELECT 'google', 's', id, 1 FROM users;"
                   "UPDATE lab_members SET joined_at = 1798556645000;")
    since = placed.state["rows"]
    for number, code in (("", 0), ("0", 1), ("2", 1), ("-1", 1), ("w", 1)):
        assert take_out(placed, number) == code and "何も変えていません" in placed.words and placed.state["rows"] == since
    assert "  1. 研究室「検証」 代表 2026-12-30 00:04:05 w***@exampel.ac.jp\n" in placed.words and "wrong@" not in placed.words + str(placed.asked)
    assert take_out(placed, "１") == 0 and "w***@exampel.ac.jp を、" in placed.words and "代表になります" in placed.words
    assert rows(placed, "SELECT hash FROM web_sessions UNION SELECT subject FROM user_identities") == []
    since = placed.state["rows"]
    assert take_out(placed) == 0 and "だれも入っていません" in placed.words and placed.state["rows"] == since
    as_somebody(placed, "right@example.ac.jp")
    assert placed.run("person") == 0 and "（代表）" in placed.words
    assert [(email, role) for email, _, _, role, now in rows(placed) if now] == [("right@example.ac.jp", "owner")] and len(rows(placed, "SELECT * FROM labs")) == 1


def test_who_stays_without_a_representative_is_said(placed):
    placed.run("person")
    placed.later = 60
    as_somebody(placed, "second@example.ac.jp")
    placed.run("person")
    assert take_out(placed) == 0 and "代表でない人が 1 人" in placed.words
    assert take_out(placed) == 0 and placed.run("person") == 0 and "（代表）" in placed.words, "as it says"


@pytest.mark.parametrize("closed", ["UPDATE labs SET state = 'closed'", "INSERT INTO labs (id, name, created_at) SELECT '22222222-2222-4222-8222-222222222222', name, 1 FROM labs"])
def test_a_laboratory_that_takes_nobody_in_is_not_promised(placed, closed):
    placed.run("person")
    change(placed, closed)
    assert take_out(placed) == 0 and "別の名前の研究室" in placed.words and "同じ名前の研究室に登録した人" not in placed.words
    assert placed.run("person") == 1
    as_somebody(placed, PERSON, "ほか")
    assert placed.run("person") == 0 and "（代表）" in placed.words, "as it says"


def test_a_lost_answer_to_the_removal_is_found_by_reading_and_a_failure_shows_no_address(placed):
    placed.run("person")
    assert take_out(placed, FAIL="--file") == 1 and "外しました" not in placed.words
    assert take_out(placed, LOST="--file") == 0 and "外しました" in placed.words


def test_the_number_means_the_membership_that_was_shown(placed):
    placed.run("person")
    earlier = ("INSERT INTO users (id, email, state, created_at) VALUES ('new', 'new@example.org', 'pending', 1);"
               "INSERT INTO lab_members (lab_id, user_id, role, joined_at) SELECT id, 'new', 'member', 1 FROM labs;")
    assert take_out(placed, MEANWHILE=earlier) == 0 and "r***@example.ac.jp を、" in placed.words
    assert [email for email, *_, now in rows(placed) if now] == ["new@example.org"]
    change(placed, "DELETE FROM lab_members WHERE user_id = 'new'")
    placed.run("person")
    again = "UPDATE lab_members SET joined_at = joined_at + 1"
    assert take_out(placed, MEANWHILE=again) == 1 and "登録し直されて" in placed.words and "外しました" not in placed.words
    assert [now for *_, now in rows(placed)] == [1]


def test_what_is_typed_hidden_has_a_reader_of_its_own():
    """No function through which both kinds of values pass: what comes out of it is printed."""
    source = (ROOT / "scripts/cloud_setup.py").read_text(encoding="utf-8")
    hidden = source[source.index("def ask_hidden("):source.index("def names(")]
    assert source.count("getpass.") == hidden.count("getpass.") == 1 and "input(" not in hidden and "line(" not in hidden


def test_lines_that_look_the_same_are_told_apart_and_nothing_moves_the_cursor(setup):
    tool = setup.tool
    assert tool.told_apart(["sato@example.jp", "suzuki@example.jp", "satou@example.jp", "sato@example.org"]) == {
        "sato@example.jp": "s***@example.jp（@ の前の 2 文字目は a、5 文字目は なし）", "satou@example.jp": "s***@example.jp（@ の前の 2 文字目は a、5 文字目は u）",
        "suzuki@example.jp": "s***@example.jp（@ の前の 2 文字目は u、5 文字目は k）", "sato@example.org": "s***@example.org"}
    assert tool.shortened("a@x\x1b[2J\u202e.jp") == "a***@x?[2J?.jp" and tool.shown("検\n証\u2028\x9b") == "検?証??"


def test_sessions_from_before_do_not_come_back_with_the_person(placed):
    placed.run("person")
    change(placed, "UPDATE lab_members SET removed_at = 5; INSERT INTO web_sessions SELECT 'h', id, 1, 1, 9e15, NULL FROM users;")
    assert placed.run("person") == 0 and rows(placed, "SELECT hash FROM web_sessions") == []


@pytest.mark.parametrize("command", [("person",), ("person", "--remove")])
def test_an_error_that_names_the_address_does_not_show_it(placed, command):
    if "--remove" in command:
        placed.run("person")
    real = placed.tool.call

    def failing(*words, **given):
        if "--file" in words:
            raise placed.tool.Stop(f"wrangler d1 execute が失敗しました：near '{PERSON}' and {PERSON.upper()}")
        return real(*words, **given)

    placed.patch.setattr(placed.tool, "call", failing)
    placed.typed["外す人の番号"] = "1"
    assert placed.run(*command) == 1 and "失敗しました：near '…' and …" in placed.words


def test_bytes_that_are_no_text_are_refused_without_a_traceback(placed):
    placed.typed["研究室の名前"] = "検証\udce3"
    assert placed.run("person") == 1 and "読めない文字" in placed.words and "rows" not in placed.state

    def unreadable(_):
        raise UnicodeDecodeError("utf-8", b"\xe3", 0, 1, "unexpected end of data")

    placed.patch.setattr(placed.tool.getpass, "getpass", unreadable)
    assert placed.run("person") == 1 and "読めない文字" in placed.words
    placed.patch.setattr(placed.tool.getpass, "getpass", placed.answer)
    placed.patch.setattr("builtins.input", unreadable)
    assert placed.run("person") == 1 and "読めない文字" in placed.words


# The person with whom the development assistant enters staging


CHECK, LAB = "check-a@cytellect.invalid", "確認用 A"
SOURCES = ROOT / "services/proposal-worker/src"


def value_of(setup) -> str:
    """The session that was shown, in the form of a cookie that the entry and the relay take."""
    [value] = re.findall(r"^  値: __Host-cytellect-session=(.*)$", setup.words, re.M)
    form = re.search(r"^const SESSION = /\^(.*)\$/;$", (SOURCES / "web-sessions.ts").read_text(), re.M)
    assert form and re.fullmatch(form[1], value) and f"__Host-cytellect-session=({form[1]})" in (ROOT / "services/app-worker/src/index.ts").read_text()
    return value


def let_in(setup, value: str) -> tuple | None:
    """Whom the relay finds behind this value, with the words of its own question (`webSession`)."""
    source = (SOURCES / "auth-store.ts").read_text()
    columns = re.search(r'^const MEMBER_COLUMNS = "(.*)";$', source, re.M)
    may = re.search(r'^const MAY_USE_WEB = "(.*)"\n  \+ "(.*)";$', source, re.M)
    asks = re.search(r"  webSession\(.*?prepare\(\s*`(.*?)`\s*\+ \"(.*?)\",\s*\)\.bind\(hash, now\)", source, re.S)
    assert columns and may and asks
    statement = (asks[1] + asks[2]).replace("${MEMBER_COLUMNS}", columns[1]).replace("${MAY_USE_WEB}", may[1] + may[2])
    base = sqlite3.connect(setup.home / "relay.db")
    try:
        return base.execute(statement, (setup.tool.hashlib.sha256(value.encode()).hexdigest(), time.time() * 1000)).fetchone()
    finally:
        base.close()


def everything(setup) -> dict[str, list[tuple]]:
    return {name: rows(setup, f"SELECT * FROM {name} ORDER BY 1, 2") for name in ("users", "labs", "lab_members", "web_sessions", "user_identities")}


def test_the_relay_lets_the_check_person_in_and_a_second_session_ends_the_first(placed):
    assert placed.run("check-person") == 0, placed.words
    first = value_of(placed)
    assert let_in(placed, first)[2:] in [(CHECK, "owner", *lab) for lab in rows(placed, "SELECT id, name FROM labs")]
    assert ORIGIN.removeprefix("https://") + "\n" in placed.words and "ヘッダー: Cookie\n" in placed.words
    placed.later = 60
    assert placed.run("check-person") == 0
    second = value_of(placed)
    assert first != second and let_in(placed, first) is None and let_in(placed, second)
    assert rows(placed) == [(CHECK, "pending", LAB, "owner", 1)] and len(rows(placed, "SELECT * FROM labs")) == len(rows(placed, "SELECT * FROM users")) == 1
    assert rows(placed, "SELECT count(*) FROM web_sessions WHERE revoked_at IS NULL") == [(1,)]
    [(began, ends)] = rows(placed, "SELECT created_at, expires_at FROM web_sessions WHERE revoked_at IS NULL")
    assert "deviceTtl: 90 * DAY," in (SOURCES / "cloud.ts").read_text() and ends - began == 90 * 24 * 3600 * 1000


def test_the_session_stands_in_one_place_of_the_terminal_and_nowhere_else(placed):
    files, real = [], Path.write_text
    placed.patch.setattr(Path, "write_text", lambda path, text, *more, **given: (files.append(text), real(path, text, *more, **given))[1])
    assert placed.run("check-person") == 0
    value = value_of(placed)
    assert placed.words.count(value) == 1 and any(placed.tool.hashlib.sha256(value.encode()).hexdigest() in text for text in files)
    elsewhere = "".join([*files, *(call["said"] for call in placed.state["calls"]), *placed.asked, json.dumps(placed.state), str(everything(placed)),
                         *(path.read_bytes().decode("latin-1") for path in placed.home.rglob("*") if path.is_file())])
    assert value not in elsewhere and not Path(placed.state["file"]).exists()
    assert placed.run("check-person", "--revoke") == 0 and value not in placed.words


@pytest.mark.parametrize(("before", "words"), [
    ("UPDATE users SET state = 'revoked'", "止められて"), ("UPDATE labs SET state = 'closed'", "閉じられて"),
    ("INSERT INTO labs (id, name, created_at) VALUES ('22222222-2222-4222-8222-222222222222', '確認用Ａ', 1)", "2 つ以上"),
    ("UPDATE labs SET name = 'ほか'", "ほかの研究室「ほか」"),
    ("INSERT INTO users (id, email, state, created_at) VALUES ('new', 'new@example.org', 'pending', 1);"
     "INSERT INTO lab_members (lab_id, user_id, role, joined_at) SELECT id, 'new', 'member', 1 FROM labs", "ほかの人が使ったことがある"),
    ("INSERT INTO users (id, email, state, created_at) VALUES ('new', 'new@example.org', 'pending', 1);"
     "INSERT INTO lab_members (lab_id, user_id, role, joined_at, removed_at) SELECT id, 'new', 'owner', 1, 2 FROM labs", "ほかの人が使ったことがある")])
def test_a_check_person_or_a_laboratory_that_is_not_as_expected_changes_nothing(placed, before, words):
    placed.run("check-person")
    change(placed, before)
    there, since = everything(placed), placed.state["rows"]
    assert placed.run("check-person") == 1 and words in placed.words and "何も変えていません" in placed.words and "__Host" not in placed.words
    assert everything(placed) == there and placed.state["rows"] == since
    assert placed.run("check-person", "--revoke") == 0 and rows(placed, "SELECT * FROM web_sessions WHERE revoked_at IS NULL") == []


@pytest.mark.parametrize("name", [LAB, "確認用Ａ"])
@pytest.mark.parametrize("left", [False, True])
def test_a_laboratory_in_which_somebody_else_has_ever_been_is_not_used(placed, name, left):
    """Their analyses stay with the number of the laboratory, also when they have left it."""
    placed.run("person")
    change(placed, f"UPDATE labs SET name = '{name}'" + ("; UPDATE lab_members SET removed_at = 2" if left else ""))  # `person` itself takes nobody in there.
    there = everything(placed)
    assert placed.run("check-person") == 1 and "ほかの人が使ったことがある" in placed.words and "何も変えていません" in placed.words
    assert "--remove" not in placed.words and "__Host" not in placed.words and everything(placed) == there
    [(theirs,)] = rows(placed, "SELECT id FROM labs")
    text = (ROOT / "docs/drafts/cloud-migration/runbooks.md").read_text(encoding="utf-8")
    [rename] = re.findall(r"`(UPDATE labs SET name = '[^']+' WHERE id = '<番号>';)`", text)
    change(placed, rename.replace("<番号>", theirs))
    assert placed.run("check-person") == 0, "as the runbook says"
    assert let_in(placed, value_of(placed))[4] != theirs and mixed(placed) == []


def mixed(setup) -> list[tuple]:
    """The laboratories in which the check person and somebody else have ever been, at whatever time."""
    return rows(setup, f"SELECT DISTINCT a.lab_id FROM lab_members a JOIN users u ON u.id = a.user_id JOIN lab_members b ON b.lab_id = a.lab_id AND b.user_id <> a.user_id WHERE u.email = '{CHECK}'")


@pytest.mark.parametrize(("email", "name"), [(PERSON, LAB), (PERSON, "確認用Ａ"), (PERSON, "確認用a"), (CHECK, "検証"), (CHECK, LAB)])
@pytest.mark.parametrize("before", [False, True])
def test_person_leaves_the_check_person_and_its_laboratory_alone(placed, email, name, before):
    if before:
        assert placed.run("check-person") == 0
    there = everything(placed) if before else None
    as_somebody(placed, email, name)
    assert placed.run("person") == 1 and "check-person" in placed.words and "何も変えていません" in placed.words
    assert everything(placed) == there if before else rows(placed, "SELECT * FROM users") == []


def test_person_knows_the_laboratory_of_the_check_person_by_who_is_in_it(placed):
    assert placed.run("check-person") == 0
    change(placed, "UPDATE labs SET name = '前の研究室'")  # by hand, in the console of D1
    there = everything(placed)
    as_somebody(placed, PERSON, "前の研究室")
    assert placed.run("person") == 1 and "確認用の利用者が入っています" in placed.words and "何も変えていません" in placed.words
    assert everything(placed) == there and mixed(placed) == []


ENTERS, ANOTHER, LEAVES = ("person", LAB), ("person", "検証"), ("person", "--remove")


@pytest.mark.parametrize("order", [
    [ENTERS, LEAVES, ("check-person",)],
    [ANOTHER, ("check-person",), ENTERS, LEAVES, ("check-person",)],
    [("check-person",), ENTERS, ("check-person",)],
    [("check-person",), LEAVES, ENTERS, ("check-person",)],
    [("check-person",), LEAVES, ANOTHER, ("check-person",), LEAVES, LEAVES, ("check-person",)],
    [("check-person",), ("check-person", "--revoke"), ENTERS, ("check-person",), ("release",), ENTERS],
    [ANOTHER, LEAVES, ("check-person", "--revoke"), ("check-person",), ("release", "--stop"), ANOTHER, LEAVES],
])
def test_in_no_order_of_the_commands_does_the_check_person_share_a_laboratory(placed, order):
    placed.typed["外す人の番号"] = "1"
    for step, (command, *more) in enumerate(order):
        placed.later = 60 * step
        if command == "person" and more != ["--remove"]:
            as_somebody(placed, PERSON, *more)
            more = []
        placed.run(command, *more)
        if (placed.home / "relay.db").exists():
            assert mixed(placed) == [], (step, placed.words)
            live = rows(placed, f"SELECT count(*) FROM web_sessions s JOIN users u ON u.id = s.user_id WHERE u.email = '{CHECK}' AND s.revoked_at IS NULL")
            assert live <= [(1,)]
    assert placed.run("check-person") == 0 and let_in(placed, value_of(placed))[5] == LAB and mixed(placed) == []


def test_the_session_is_made_only_where_a_person_reads_it(placed):
    placed.terminal = False
    since = len(placed.state["calls"])
    assert placed.run("check-person") == 1 and "端末" in placed.words and "何も変えていません" in placed.words and "__Host" not in placed.words
    assert len(placed.state["calls"]) == since
    placed.terminal = True
    placed.run("check-person")
    placed.terminal = False
    assert placed.run("check-person", "--revoke") == 0 and "終わらせました" in placed.words


@pytest.mark.parametrize("meanwhile", ["UPDATE labs SET state = 'closed'", "UPDATE users SET state = 'revoked' WHERE email LIKE 'check%'",
                                       "INSERT INTO lab_members (lab_id, user_id, role, joined_at) SELECT l.id, u.id, 'member', 1 FROM labs l, users u WHERE l.name = '確認用 A' AND u.email LIKE 'free%'",
                                       "INSERT INTO lab_members (lab_id, user_id, role, joined_at, removed_at) SELECT l.id, u.id, 'member', 1, 2 FROM labs l, users u WHERE l.name = '確認用 A' AND u.email LIKE 'free%'"])
def test_what_changes_after_the_look_undoes_all_of_it(placed, meanwhile):
    placed.run("check-person")
    value = value_of(placed)
    change(placed, "INSERT INTO users (email, state, created_at) VALUES ('free@example.org', 'pending', 1)")
    sessions = everything(placed)["web_sessions"]
    assert placed.run("check-person", MEANWHILE=meanwhile) == 1 and "失敗しました" in placed.words and value not in placed.words and "__Host" not in placed.words
    assert everything(placed)["web_sessions"] == sessions


def test_the_rows_of_other_people_stay_as_they_are(placed):
    placed.run("person")
    change(placed, "INSERT INTO web_sessions SELECT 'h', id, 1, 1, 9e15, NULL FROM users; INSERT INTO user_identities SELECT 'google', 's', id, 1 FROM users;")
    theirs = everything(placed)
    for command in (("check-person",), ("check-person",), ("check-person", "--revoke")):
        assert placed.run(*command) == 0, placed.words
        now = everything(placed)
        assert all(set(there) <= set(now[name]) for name, there in theirs.items()) and now["user_identities"] == theirs["user_identities"]
        assert {name: len(there) - len(theirs[name]) for name, there in now.items() if name not in ("web_sessions", "user_identities")} == {"users": 1, "labs": 1, "lab_members": 1}


@pytest.mark.parametrize("fails", ["d1 list", "deployments status", "--command", "--file"])
def test_a_failure_leaves_the_session_from_before_and_shows_none(placed, fails):
    placed.run("check-person")
    value, there = value_of(placed), everything(placed)
    assert placed.run("check-person", FAIL=fails) == 1 and "__Host" not in placed.words and everything(placed) == there
    assert ("前の値は、もう使えないことがあります。もう一度動かしてください" in placed.words) == (fails == "--file")
    assert placed.run("check-person", "--revoke", FAIL=fails) == 1 and "終わらせました" not in placed.words and let_in(placed, value)


def test_after_the_change_was_sent_every_failure_says_what_may_have_changed(placed):
    real = placed.tool.import_rows

    def cut(error):
        def sent(*given):
            real(*given)
            raise error
        return sent

    for error in (KeyboardInterrupt(), placed.tool.Stop("D1 の答えを読めません")):
        assert placed.run("check-person") == 0
        value = value_of(placed)
        with placed.patch.context() as patch:
            patch.setattr(placed.tool, "import_rows", cut(error))
            assert placed.run("check-person") == 1 and "前の値は、もう使えないことがあります。もう一度動かしてください" in placed.words and let_in(placed, value) is None
            assert placed.run("check-person", "--revoke") == 1 and "確かめられていません。もう一度動かしてください" in placed.words


def test_a_session_whose_answer_was_lost_is_found_by_reading_and_one_that_cannot_be_read_is_not_shown(placed):
    assert placed.run("check-person", LOST="--file") == 0 and let_in(placed, value_of(placed))
    for answer in ("{}", "[]", '[{"success": false, "results": []}]', '[{"success": true, "results": [{}]}]', '[{"success": true, "results": []}]'):
        assert placed.run("check-person", ASKED="web_sessions", ANSWER=answer) == 1 and "__Host" not in placed.words
    assert placed.run("check-person", "--revoke", LOST="--file") == 0 and "終わらせました" in placed.words


def test_revoke_ends_the_session_at_once_and_the_person_can_come_back(placed):
    assert placed.run("check-person", "--revoke") == 0 and "何も変えていません" in placed.words and "rows" not in placed.state
    placed.run("check-person")
    value, there = value_of(placed), everything(placed)
    placed.patch.setattr(placed.tool.time, "time", lambda: 1798556645.0)
    assert placed.run("check-person", "--revoke") == 0 and "日本時間 00:09:05 まで（5 分以内）" in placed.words and let_in(placed, value) is None
    assert "STATEMENT_SECONDS = 300;" in (SOURCES / "identity.ts").read_text() and rows(placed, "SELECT revoked_at FROM web_sessions") == [(1798556645000,)]
    assert {**everything(placed), "web_sessions": there["web_sessions"]} == there
    since = placed.state["rows"]
    assert placed.run("check-person", "--revoke") == 0 and "何も変えていません" in placed.words and placed.state["rows"] == since
    assert placed.run("check-person") == 0 and let_in(placed, value_of(placed)) and let_in(placed, value) is None
    assert take_out(placed) == 0 and "代表 " in placed.words and "c***@cytellect.invalid を、研究室「確認用 A」から外しました" in placed.words
    assert "確認用の利用者だけのものです" in placed.words and "登録した人が、代表" not in placed.words
    assert placed.run("check-person") == 0 and rows(placed) == [(CHECK, "pending", LAB, "owner", 1)]


def test_the_costs_of_the_person_and_of_analyses_are_told_apart(placed):
    assert placed.run("check-person") == 0
    assert "この登録だけの料金は出ません" in placed.words and "別に、Modal の計算の時間に応じた料金" in placed.words and "その都度オーナーの許可" in placed.words


@pytest.mark.parametrize("more", [(), ("--revoke",)])
def test_the_check_person_is_only_for_staging(first, more):
    assert first.run("check-person", *more) == 1 and "先に place-api" in first.words
    first.run("place-api")
    assert first.run("check-person", *more) == 1 and "先に place-entry" in first.words
    first.run("place-entry")
    assert first.run("check-person", *more, CLOUDFLARE_ACCOUNT_ID="b" * 32) == 1
    assert first.run("check-person", *more, ASKED="d1 list", ANSWER='[{"name": "cytellect-proposal", "uuid": "9"}]') == 1 and not done(first, "d1 execute")
    first.run("check-person")
    assert first.run("check-person", *more) == 0 and all(f"d1 execute {RELAY} --remote" in one for one in done(first, "d1 execute"))


def test_names_are_compared_as_the_relay_compares_them(setup):
    """With the expression of the relay itself, on each character that Python knows and on all that Unicode calls ignorable."""
    node = shutil.which("node", path=os.pathsep.join(os.environ["PATH"].split(os.pathsep)[1:]))
    if not node:
        pytest.skip("node is not installed")
    line = re.search(r"^const plainName = \(name: string\) => (.*);$", (ROOT / "services/proposal-worker/src/cloud.ts").read_text(), re.M)
    assert line
    script = f"const plain = (name) => {line[1]}; const all = []; for (let n = 0; n < 0x110000; n++) if (n < 0xd800 || n > 0xdfff) all.push(plain('a' + String.fromCodePoint(n) + 'b')); console.log(JSON.stringify(all));"
    theirs = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    signs = [chr(number) for number in range(0x110000) if not 0xd800 <= number <= 0xdfff]
    # Python and Node can know different versions of Unicode: a sign that Python does not know counts only where the relay drops it.
    other = [f"U+{ord(sign):04X}" for sign, said in zip(signs, theirs, strict=True)
             if setup.tool.plain_name(f"a{sign}b") != said and (unicodedata.category(sign) != "Cn" or said == "ab")]
    assert other == []
