"""The owner's setup of staging (scripts/cloud_setup.py), against tools that are imitated as programs of their own: they fail, answer
late and answer nonsense, as the real ones can. No service is asked. What gcloud says when a version is not there, or destroyed, and
that it sends again when an answer is lost, was seen with the real gcloud against a stand-in of Secret Manager."""
import importlib.util
import json
import os
import re
import signal
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from cytellect_api import config
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the setup runs in Google's Cloud Shell, which is Linux")

ROOT = Path(__file__).resolve().parents[1]
ORIGIN, RELAY, NUMBER = "https://app-staging.example.com", "cytellect-proposal-staging", "a" * 32
PROJECT, IDENTITY, API, JOBS = "demo-staging-1", "cytellect-identity", "cytellect-api", "cytellect-jobs"
POOLER = "postgresql://postgres.abc:{}@aws-0-ap-northeast-1.pooler.supabase.com".format("[YOUR-PASSWORD]")  # as the screen of Supabase shows it
TYPED = {"Transaction pooler": f"{POOLER}:6543/postgres", "Session pooler": f"{POOLER}:5432/postgres", "DB のパスワード": "p@ss/w:rd#1",
         "Cloudflare のアカウント ID": NUMBER, "R2 の Access": "KEYID", "R2 の Secret": "R2-SECRET", "MODAL_TOKEN_ID": "modal-id",
         "MODAL_TOKEN_SECRET": "MODAL-SECRET", "月の枠": "3", "プロジェクトの ID": PROJECT, "保管先の名前": "demo-store-1", "画面の住所": ORIGIN,
         "反映用": "CLOUDFLARE-SECRET", "D1": "11111111-2222-3333-4444-555555555555", "管理者": "owner@example.com", "差出人": "Cytellect <no-reply@example.com>"}
# One program for all tools. Its state is a file. FAIL: the call that contains this fails. LOST: it is done, as often as TIMES says, but
# its answer is lost. ANSWER: what the call that contains ASKED answers instead.
TOOL = r'''
import json, os, sys
from pathlib import Path
name, args, state = Path(sys.argv[0]).name, sys.argv[1:], Path(os.environ["IMITATED"])
said = " ".join([name, *args])
now = json.loads(state.read_text()) if state.exists() else {"secrets": {}, "calls": [], "relay": None, "gh": {}}
now["calls"].append({"said": said, "account": os.environ.get("CLOUDFLARE_ACCOUNT_ID"),
                     "more": [n for n in os.environ if n.startswith("WRANGLER_") or n in ("CLOUDFLARE_ENV", "CLOUDFLARE_API_BASE_URL")]})
option = {a[2:].split("=", 1)[0]: a.split("=", 1)[1] for a in args if a.startswith("--") and "=" in a}
secrets, out, resource = now["secrets"], None, "projects/123456789012/secrets/"
def leave(code=0):
    state.write_text(json.dumps(now)); sys.exit(code)
def no(words):
    print(f"ERROR: ({' '.join(args[:4])}) {words}", file=sys.stderr); leave(1)
if os.environ.get("FAIL") and os.environ["FAIL"] in said: no("the service did not answer")
if os.environ.get("ASKED") and os.environ["ASKED"] in said: sys.stdout.write(os.environ["ANSWER"]); leave()
if name == "node":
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
    rows = now.setdefault("policies", [dict(zip(("name", "type"), one.split(":"))) for one in os.environ.get("POLICIES", "").split()])
    out = json.dumps({"total_count": len(rows), "branch_policies": rows})
elif said.startswith("gh api -X POST"):
    now["policies"].append({"name": "main", "type": "branch"})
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
        for name in ("FAIL", "LOST", "TIMES", "ASKED", "ANSWER", "PLACED", "UNBILLED", "POLICIES", "CLOUDFLARE_ACCOUNT_ID"):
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


def test_settings_of_wrangler_do_not_change_the_target(setup):
    setup.run("keys")
    assert setup.run("relay", setup.relay_folder(), CLOUDFLARE_ENV="production", CLOUDFLARE_API_BASE_URL="https://example.com", WRANGLER_LOG_SANITIZE="false") == 0
    assert not [call for call in setup.state["calls"] if call["said"].startswith("pnpm") and call["more"]]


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
    assert setup.run("keys", PLACED="yes") == 1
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
    assert setup.run("keys", PLACED="yes") == 1 and "権限だけ" in setup.words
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
