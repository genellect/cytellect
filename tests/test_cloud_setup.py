"""The owner's setup of staging (scripts/cloud_setup.py), against tools that are imitated as programs of their own: they fail, answer
late and answer nonsense, as the real ones can. No service is asked."""
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest
from cytellect_api import config
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the setup runs in Google's Cloud Shell, which is Linux")

ROOT = Path(__file__).resolve().parents[1]
ORIGIN, RELAY, NUMBER = "https://app-staging.example.com", "cytellect-proposal-staging", "a" * 32
PROJECT, IDENTITY, API, JOBS = "demo-staging-1", "cytellect-identity", "cytellect-api", "cytellect-jobs"
POOLER = "postgresql://postgres.abc:[YOUR-PASSWORD]@aws-0-ap-northeast-1.pooler.supabase.com"
TYPED = {"Transaction pooler": f"{POOLER}:6543/postgres", "Session pooler": f"{POOLER}:5432/postgres", "DB のパスワード": "p@ss/w:rd#1",
         "Cloudflare のアカウント ID": NUMBER, "R2 の Access": "KEYID", "R2 の Secret": "R2-SECRET", "MODAL_TOKEN_ID": "modal-id",
         "MODAL_TOKEN_SECRET": "MODAL-SECRET", "月の枠": "3", "プロジェクトの ID": PROJECT, "保管先の名前": "demo-store-1", "画面の住所": ORIGIN,
         "反映用": "CLOUDFLARE-SECRET", "D1": "11111111-2222-3333-4444-555555555555", "管理者": "owner@example.com", "差出人": "Cytellect <no-reply@example.com>"}
# One program for all tools. Its state is a file. FAIL: the call that contains this fails. LATE: what lists do not show yet.
TOOL = r'''
import json, os, sys
from pathlib import Path
name, args, state = Path(sys.argv[0]).name, sys.argv[1:], Path(os.environ["IMITATED"])
said = " ".join([name, *args])
now = json.loads(state.read_text()) if state.exists() else {"secrets": {}, "calls": [], "relay": None, "gh": {}}
now["calls"].append({"said": said, "account": os.environ.get("CLOUDFLARE_ACCOUNT_ID")})
option = {a[2:].split("=", 1)[0]: a.split("=", 1)[1] for a in args if a.startswith("--") and "=" in a}
late, secrets, out = os.environ.get("LATE", "").split(), now["secrets"], None
def leave(code=0):
    state.write_text(json.dumps(now)); sys.exit(code)
if os.environ.get("FAIL") and os.environ["FAIL"] in said:
    print("ERROR: the service did not answer", file=sys.stderr); leave(1)
if name == "node":
    out = json.dumps({"kty": "OKP", "crv": "Ed25519", "kid": args[-1], "x": f"x{len(now['calls'])}".ljust(43, "A"), "d": "PRIVATE-HALF"})
elif said.startswith("gcloud secrets list"):
    out = json.dumps([{"name": f"projects/1/secrets/{s}"} for s in secrets if f"secret:{s}" not in late])
elif said.startswith("gcloud secrets create"):
    if args[2] in secrets: print("ERROR: already exists", file=sys.stderr); leave(1)
    secrets[args[2]] = {}
elif said.startswith("gcloud secrets delete"):
    del secrets[args[2]]
elif said.startswith("gcloud secrets versions list"):
    rows = [{"name": f"projects/1/secrets/{args[3]}/versions/{n}", "state": "DESTROYED" if v is None else "ENABLED"} for n, v in secrets[args[3]].items()]
    newest = max(map(int, secrets[args[3]]), default=0)
    out = os.environ.get("ANSWER") or json.dumps([] if "all" in late else [r for r in rows if "newest" not in late or not r["name"].endswith(f"/{newest}")])
elif said.startswith("gcloud secrets versions add"):
    n = max(map(int, secrets[args[3]]), default=0) + 1
    secrets[args[3]][str(n)] = sys.stdin.read()
    out = os.environ.get("ADDED") or f"projects/1/secrets/{args[3]}/versions/{n}"
elif said.startswith("gcloud secrets versions access"):
    out = secrets[option["secret"]].get(args[3])
    if out is None: print("ERROR: not found", file=sys.stderr); leave(1)
elif said.startswith("gcloud secrets versions destroy"):
    secrets[option["secret"]][args[3]] = None
elif said.startswith("gcloud run services list"):
    out = json.dumps([{"metadata": {"name": "cytellect-api"}}] if os.environ.get("PLACED") else [])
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
elif name == "pnpm" and "secret put" in said:
    now["relay"] = sys.stdin.read()
elif name == "pnpm" and "secret list" in said:
    out = json.dumps([{"name": "IDENTITY_SIGNING_KEY"}] if now["relay"] else [])
elif said.startswith("gh api -X PUT"):
    sys.stdin.read()
elif said.startswith("gh api repos"):
    out = json.dumps({"branch_policies": [{"name": b} for b in os.environ.get("BRANCHES", "").split()]})
elif said.startswith("gh secret set"):
    now["gh"][args[2]] = sys.stdin.read()
if out is not None: sys.stdout.write(out)
leave()
'''


class Setup:
    def __init__(self, home: Path, patch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
        self.home, self.patch, self.capsys, self.typed, self.asked = home, patch, capsys, dict(TYPED), []
        tools = home / "bin"
        tools.mkdir()
        for name in ("gcloud", "gh", "pnpm", "node"):
            (tools / name).write_text(f"#!{sys.executable} -IS\n{TOOL}")
            (tools / name).chmod(0o755)
        patch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
        patch.setenv("IMITATED", str(home / "state.json"))
        patch.setenv("HOME", str(home))
        patch.setenv("CLOUDSDK_CORE_PROJECT", "")
        for name in ("FAIL", "LATE", "ANSWER", "ADDED", "PLACED", "UNBILLED", "BRANCHES", "CLOUDFLARE_ACCOUNT_ID"):
            patch.delenv(name, raising=False)
        spec = importlib.util.spec_from_file_location("cloud_setup", ROOT / "scripts/cloud_setup.py")
        assert spec and spec.loader
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)
        patch.setattr(self.tool.time, "sleep", lambda _: None)
        patch.setattr(self.tool, "repository_number", lambda: 4242)
        patch.setattr("builtins.input", self.answer)
        patch.setattr(self.tool.getpass, "getpass", self.answer)
        self.words = ""

    def answer(self, line: str) -> str:
        self.asked.append(line)
        return next((value for words, value in self.typed.items() if words in line), "")

    def run(self, *command: str, **environment: str) -> int:
        with pytest.MonkeyPatch.context() as patch:
            for name, value in environment.items():
                patch.setenv(name, value)
            code = self.tool.main(list(command))
        said = self.capsys.readouterr()
        self.words = said.out + said.err
        return code

    @property
    def state(self) -> dict:
        return json.loads((self.home / "state.json").read_text())

    def alive(self, name: str) -> dict[str, str]:
        return {number: text for number, text in self.state["secrets"].get(name, {}).items() if text is not None}

    def value(self, name: str) -> dict:
        """Of the newest version: a list that is old may have left an earlier one there."""
        there = self.alive(name)
        return json.loads(there[max(there, key=int)])

    def signing(self) -> tuple[str, str]:
        """The signing key and the key of the tickets, by what the API knows of them."""
        api = self.value(API)
        return json.loads(api["CYTELLECT_IDENTITY_KEYS"])["keys"][0]["x"], api["CYTELLECT_TICKET_KEY"]

    def relay_folder(self, **changed: object) -> str:
        folder = self.home / "proposal-worker"
        folder.mkdir(exist_ok=True)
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


@pytest.mark.parametrize("broken", [{"FAIL": "gcloud secrets versions list"}, {"FAIL": "gcloud secrets list"}, {"FAIL": "gcloud secrets versions access"},
                                    {"FAIL": "gcloud run services list"}, {"ANSWER": " "}, {"ANSWER": "null"}, {"ANSWER": '[{"name": "x"}]'}])
def test_what_cannot_be_read_is_not_taken_for_empty(setup, broken):
    setup.run("keys")
    before = setup.state["secrets"]
    assert setup.run("keys", **broken) == 1
    assert setup.state["secrets"] == before and "止まりました" in setup.words


@pytest.mark.parametrize("late", ["all", "newest", f"secret:{IDENTITY}", f"secret:{API}"])
def test_a_list_that_is_hours_old_costs_no_key(setup, late):
    setup.run("keys")
    setup.typed = {"R2 の Secret": "ANOTHER"}
    setup.run("keys")
    keys = setup.signing()
    setup.typed = {"R2 の Secret": "A-THIRD"}
    code = setup.run("keys", LATE=late)
    assert setup.signing() == keys, "the newest version is still there"
    assert code == (1 if late.startswith("secret:") else 0)
    assert setup.run("keys") == 0 and setup.signing() == keys and len(setup.alive(API)) == 1


@pytest.mark.parametrize("answer", [" ", "created", "projects/1/secrets/x/versions/1"])
def test_without_the_number_of_the_new_version_nothing_is_destroyed(setup, answer):
    setup.run("keys")
    setup.typed = {"R2 の Secret": "ANOTHER"}
    assert setup.run("keys", ADDED=answer) == 1
    assert set(setup.alive(API)) == {"1", "2"} and "消していません" in setup.words


def test_nothing_is_destroyed_when_the_new_version_cannot_be_read_back(setup):
    setup.run("keys")
    setup.typed = {"R2 の Secret": "ANOTHER"}
    assert setup.run("keys", FAIL=f"access 2 --secret={API}") == 1
    assert set(setup.alive(API)) == {"1", "2"}
    assert setup.run("keys") == 0 and set(setup.alive(API)) == {"2"}


def test_new_keys_only_when_somebody_says_so(setup):
    setup.run("keys")
    keys = setup.signing()
    assert setup.run("keys", "--new-signing-keys") == 0
    assert not set(keys) & set(setup.signing())
    state = setup.state["secrets"]
    assert setup.run("keys", "--new-signing-keys", PLACED="yes") == 1 and setup.state["secrets"] == state


def test_the_relay_of_staging_gets_the_key_in_the_account_of_the_bucket(setup):
    setup.run("keys")
    assert setup.run("relay", setup.relay_folder()) == 0, setup.words
    assert json.loads(setup.state["relay"]) == setup.value(IDENTITY)
    assert {call["account"] for call in setup.state["calls"] if call["said"].startswith("pnpm")} == {NUMBER}


@pytest.mark.parametrize("changed", [{"name": "cytellect-proposal"}, {"name": None}, {"env": {"production": {}}}, {"account_id": "b" * 32}, {"vars": {}},
                                     {"vars": {"WEB_ENVIRONMENT": "production", "WEB_APP_ORIGIN": ORIGIN}},
                                     {"vars": {"WEB_ENVIRONMENT": "staging", "WEB_APP_ORIGIN": "https://app.example.com"}}])
def test_no_other_relay_gets_the_key(setup, changed):
    setup.run("keys")
    assert setup.run("relay", setup.relay_folder(**changed)) == 1
    assert setup.state["relay"] is None and not any(call["said"].startswith("pnpm") for call in setup.state["calls"])


def test_another_account_or_a_relay_that_is_not_there_gets_no_key(setup):
    setup.run("keys")
    folder = setup.relay_folder()
    assert setup.run("relay", folder, CLOUDFLARE_ACCOUNT_ID="b" * 32) == 1
    assert setup.run("relay", folder, FAIL="deployments status") == 1
    assert setup.state["relay"] is None


def test_the_key_leaves_secret_manager_only_after_the_relay_has_it_and_somebody_has_signed_in(setup):
    setup.run("keys")
    assert setup.run("forget", "--sign-in-works") == 1 and setup.alive(IDENTITY)
    assert setup.run("relay", setup.relay_folder(), FAIL="secret put") == 1
    assert setup.run("forget", "--sign-in-works") == 1 and setup.alive(IDENTITY)
    setup.run("relay", setup.relay_folder())
    assert setup.run("forget") == 1 and setup.alive(IDENTITY)
    assert setup.run("forget", "--sign-in-works") == 0, setup.words
    assert set(setup.state["secrets"]) == {API, JOBS}
    assert setup.run("forget", "--sign-in-works") == 0


def test_a_key_made_after_the_hand_over_is_not_forgotten(setup):
    setup.run("keys")
    setup.run("relay", setup.relay_folder())
    setup.run("keys", "--new-signing-keys")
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
    assert setup.run("github", BRANCHES="main other") == 1


def test_no_value_is_shown_or_stands_in_a_command(setup):
    said = ""
    for command in (("google",), ("keys",), ("github",), ("relay", setup.relay_folder()), ("show",)):
        assert setup.run(*command) == 0, setup.words
        said += setup.words
    ticket = setup.value(API)["CYTELLECT_TICKET_KEY"]
    said += " ".join(call["said"] for call in setup.state["calls"]) + (setup.home / ".cytellect-staging.json").read_text() + " ".join(setup.asked)
    for secret in ("p@ss", "p%40ss", "R2-SECRET", "MODAL-SECRET", "CLOUDFLARE-SECRET", "PRIVATE-HALF", ticket):
        assert secret not in said
