#!/usr/bin/env python3
"""Helps the owner to prepare the staging environment of the Web service (docs/drafts/cloud-migration/runbooks.md §1).

It runs in Google's Cloud Shell and needs this one file, Python and the makers' own tools:

    python3 cloud_setup.py google                       service accounts, the way in from GitHub, the logs
    python3 cloud_setup.py modal                        the environment at Modal
    python3 cloud_setup.py keys                         makes the keys; puts the values of the API and of the jobs into Secret Manager
    python3 cloud_setup.py github                       the environment cloud-staging at GitHub with its secrets and variables
    python3 cloud_setup.py show                         the names of what is there, no value
    python3 cloud_setup.py relay                        hands the signing key to the relay (in services/proposal-worker)
    python3 cloud_setup.py forget --sign-in-works       destroys, after that, the signing key that the relay has, at Secret Manager

Every command may be repeated. Three rules hold everywhere:
- What cannot be read is not taken for empty: a tool that fails, or answers in another form, ends the command.
- No list of Secret Manager decides anything: lists and `latest` can be hours old. Only a version that is read by its number is
  up to date at once (https://docs.cloud.google.com/secret-manager/docs/consistency), and the numbers go up from 1. So what is
  there is found by reading 1, 2, 3 … until there is none, also when the answer to an earlier command was lost.
- Nothing is destroyed but single versions by their numbers: an older one when all that `keys` puts there has been read back, and
  the signing key that the relay has when somebody has signed in with it. No whole secret is ever deleted.
No value is printed, stands in a command line or is written to the disk.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import getpass
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

ENVIRONMENT, REGION, REPOSITORY = "staging", "asia-northeast1", "genellect/cytellect"
RELAY, PLACE = f"cytellect-proposal-{ENVIRONMENT}", f"cloud-{ENVIRONMENT}"
ACCOUNTS = ("api", "jobs", "front", "tick", "deploy")
MODAL = "modal==1.6.2"  # as in infra/modal-requirements.txt
SERVICES = ("run", "secretmanager", "cloudscheduler", "monitoring", "logging", "iam", "iamcredentials", "sts")
VARIABLES = {"DISPATCH_MODE": "push", "CPU_CONTAINERS": "9", "GPU_CONTAINERS": "4", "CHECK_LEVEL": "page"}
PUBLIC = ("kty", "crv", "kid", "x")
ANY, ACCOUNT, POSTGRES = r"[!-~]+", r"[0-9a-f]{32}", r"postgres(ql)?(\+psycopg)?://\S+"
# Makes a pair of keys as services/proposal-worker/scripts/identity-key.mjs does, and prints the private half into a pipe.
NEW_PAIR = """const pair = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const { x, d } = await crypto.subtle.exportKey("jwk", pair.privateKey);
process.stdout.write(JSON.stringify({ kty: "OKP", crv: "Ed25519", kid: process.argv[1], x, d }));"""


# How long a request whose answer was lost may still arrive. Google ends it after a minute; a tool that goes on alone repeats it.
ON_THE_WAY = 600
MEMORY = "/dev/shm"  # a folder of Linux that is never on a disk


class Stop(Exception):
    """Ends the command. The text is for the person who runs it and never holds a value. `full`: all that the tool said."""

    def __init__(self, words: str, full: str = "") -> None:
        super().__init__(words)
        self.full = full


def call(*command: str, given: str | None = None, environment: Mapping[str, str] | None = None) -> str:
    """What a tool prints. If it fails, everything ends here, with its own words. `environment`: added to that of this program."""
    try:
        done = subprocess.run(command, input=given, text=True, capture_output=True, env={**os.environ, **(environment or {})}, check=False)
    except FileNotFoundError:
        raise Stop(f"{command[0]} がありません") from None
    if done.returncode:
        lines = done.stderr.strip().splitlines() or ["理由は表示されませんでした"]
        words = next((line for line in lines if "ERROR" in line), lines[-1])
        raise Stop(f"{' '.join(command[:4])} が失敗しました：{words}", done.stderr)
    return done.stdout


def said(kind: type, *command: str, environment: Mapping[str, str] | None = None) -> Any:
    """What a tool answers as JSON: a list or a dict, as `kind` says."""
    try:
        answer = json.loads(call(*command, environment=environment))
    except json.JSONDecodeError:
        answer = None
    if not isinstance(answer, kind):
        raise Stop(f"{' '.join(command[:4])} の答えを読めません")
    return answer


def named(rows: list[Any], what: str, *path: str) -> dict[str, dict[str, Any]]:
    """The rows of a list by their names, which stand at `path`. A list of another form, or a row without its name, ends the
    command: what is looked for could be in it."""
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = row
        for step in path:
            name = name.get(step) if isinstance(name, dict) else None
        if not isinstance(name, str) or not name:
            raise Stop(f"{what}の一覧が、知っている形ではありません")
        found[last(name)] = row
    return found


def listed(what: str, path: tuple[str, ...], *command: str, environment: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    return named(said(list, *command, environment=environment), what, *path)


def patiently(*command: str) -> str:
    """A new account of Google is not known everywhere at once."""
    for seconds in (5, 10, 20, 40):
        try:
            return call(*command)
        except Stop as reason:
            if "does not exist" not in reason.full:
                raise
            time.sleep(seconds)
    return call(*command)


def last(name: str) -> str:
    return name.rsplit("/", 1)[-1]


class Notes:
    """What this command has to remember until the next one, in the home folder of Cloud Shell: names, what is on its way to Secret
    Manager and which signing key the relay has. No secret is in it. One command at a time has it: two would both make keys."""

    def __init__(self) -> None:
        self.path = Path.home() / ".cytellect-staging.json"
        self.lock = self.path.with_suffix(".lock").open("w")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Stop("この道具が、別の画面でも動いています。そちらが終わってから、もう一度動かしてください") from None
        try:
            self.said: dict[str, Any] = json.loads(self.path.read_text()) if self.path.exists() else {}
        except ValueError:
            self.said = {"": None}
        if not isinstance(self.said, dict) or "" in self.said:
            raise Stop(f"{self.path} を読めません")

    def __getitem__(self, name: str) -> Any:
        return self.said.get(name)

    def __setitem__(self, name: str, value: Any) -> None:
        self.said[name] = value
        beside = self.path.with_suffix(".new")
        with beside.open("w") as file:
            file.write(json.dumps(self.said))
            file.flush()
            os.fsync(file.fileno())
        beside.replace(self.path)


def ask(words: str, form: str, before: str = "") -> str:
    """A name or a number that the person gives, and that may be shown. `before`: what is there already stays when nothing is typed."""
    value = input(f"{words}{'（いまの値のままなら Enter だけ）' if before else ''}: ").strip() or before
    if not re.fullmatch(form, value):
        raise Stop(f"{words}の形が違います")
    return value


def ask_hidden(words: str, form: str, before: str = "") -> str:
    """A value that is seen neither now nor later. It stays apart from `ask`: nothing that is printed can come from here."""
    value = getpass.getpass(f"{words}（貼り付けても表示されません{'。いまの値のままなら Enter だけ' if before else ''}）: ").strip() or before
    if not re.fullmatch(form, value):
        raise Stop(f"{words}の形が違います")
    return value


def names(notes: Notes) -> tuple[str, str, str]:
    """The project, the bucket and the address of the screen."""
    if not notes["names"]:
        notes["names"] = [ask("プロジェクトの ID", r"[a-z][a-z0-9-]{4,28}[a-z0-9]"), ask("保管先の名前", r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]"),
                          ask("画面の住所（https:// から。最後の / は付けない）", r"https://[a-z0-9.-]+")]
    project, bucket, origin = notes["names"]
    print(f"プロジェクト {project}、保管先 {bucket}、画面の住所 {origin}（違う時は {notes.path} を消してやり直してください）")
    os.environ["CLOUDSDK_CORE_PROJECT"] = project
    return project, bucket, origin


def account(project: str, name: str) -> str:
    return f"cytellect-{name}@{project}.iam.gserviceaccount.com"


class Version(NamedTuple):
    number: int
    text: str


class Store:
    """The values at Secret Manager: for every name one version, the newest."""

    def __init__(self, notes: Notes) -> None:
        self.notes, self.kept = notes, dict[str, tuple[list[Version], int]]()

    def _read(self, name: str, number: int) -> Version | str:
        """The version by its number, or why it cannot be read: "none", or the state that Secret Manager names."""
        try:
            return Version(number, call("gcloud", "secrets", "versions", "access", str(number), f"--secret={name}"))
        except Stop as reason:
            if "NOT_FOUND" in reason.full and re.search(rf"secrets/{name}\b.* not found", reason.full):
                return "none"
            state = re.search(rf"secrets/{name}/versions/{number}\b.* is in (DESTROYED|DISABLED) state", reason.full)
            if state:
                return state[1]
            raise

    def versions(self, name: str) -> tuple[list[Version], int]:
        """All that can be read, from the oldest to the newest, and the highest number that was ever given."""
        if name not in self.kept:
            there: list[Version] = []
            highest, number, disabled = 0, 0, 0
            while number < highest + 3:  # Two more than needed, should a number ever have been left out.
                number += 1
                found = self._read(name, number)
                if found == "none":
                    continue
                highest = number
                if isinstance(found, Version):
                    there.append(found)
                elif found == "DISABLED":
                    disabled = number
            if disabled and disabled == highest:
                raise Stop(f"{name} の版 {disabled} が無効になっていて読めません。Secret Manager の画面で有効にしてください。何も変えていません")
            self._arrived(name, highest)
            self.kept[name] = there, highest
        return self.kept[name]

    def _arrived(self, name: str, highest: int) -> None:
        """An earlier command may have sent a version and never heard of it."""
        after, at = (self.notes["sent"] or {}).get(name, (0, 0))
        if at and highest <= after and abs(time.time() - at) < ON_THE_WAY:
            raise Stop(f"{name} の前回の保存が届いたか、まだ決まりません。何も変えていません。{ON_THE_WAY // 60} 分たってから、もう一度動かしてください")

    def newest(self, name: str) -> Version | None:
        there, highest = self.versions(name)
        return there[-1] if there and there[-1].number == highest else None

    def write(self, name: str, text: str) -> None:
        """Puts it there and reads by the numbers what is there now. What the command that sends it answers decides nothing: gcloud
        sends again when it gets no answer, and then the same text is there twice. Older versions stay until `tidy`."""
        now = self.newest(name)
        if not now or now.text != text:
            highest = self.versions(name)[1]
            if not highest:
                try:
                    call("gcloud", "secrets", "create", name, "--replication-policy=user-managed", f"--locations={REGION}")
                except Stop as reason:
                    if "already exists" not in reason.full and "ALREADY_EXISTS" not in reason.full:
                        raise
            del self.kept[name]  # From here on only what is read again counts.
            self.notes["sent"] = {**(self.notes["sent"] or {}), name: [highest, time.time()]}  # Before it is sent.
            failed = None
            try:
                call("gcloud", "secrets", "versions", "add", name, "--data-file=-", "--format=value(name)", given=text)
            except Stop as reason:
                failed = reason
            try:
                now = self.newest(name)
            except Stop as reason:
                raise failed or reason from None
            if not now or now.text != text:
                raise failed or Stop(f"{name} に保存したものを確かめられません。前の版は消していません。もう一度動かしてください")
        self.notes["sent"] = {other: value for other, value in (self.notes["sent"] or {}).items() if other != name}

    def tidy(self, name: str) -> None:
        """Destroys what the newest version has replaced. It has been read by its number a moment ago."""
        there, highest = self.versions(name)
        if there and there[-1].number == highest:
            for older in there[:-1]:
                self.destroy(name, older.number)

    def destroy(self, name: str, number: int) -> None:
        try:
            call("gcloud", "secrets", "versions", "destroy", str(number), f"--secret={name}", "--quiet")
        except Stop:
            if self._read(name, number) != "DESTROYED":
                raise


def google(notes: Notes) -> None:
    project, _, _ = names(notes)
    number = project_number(project)
    if said(dict, "gcloud", "billing", "projects", "describe", project, "--format=json").get("billingEnabled") is not True:
        raise Stop("請求先がつながっていません（手順 1）")
    print("1/5 使う機能を有効にします")
    call("gcloud", "services", "enable", *(f"{name}.googleapis.com" for name in SERVICES))
    print("2/5 サービスアカウントを作ります")
    there = listed("サービスアカウント", ("email",), "gcloud", "iam", "service-accounts", "list", "--format=json")
    for name in ACCOUNTS:
        if account(project, name) not in there:
            call("gcloud", "iam", "service-accounts", "create", f"cytellect-{name}")
    print("3/5 役割を付けます")
    deploy = f"--member=serviceAccount:{account(project, 'deploy')}"
    for role in ("roles/run.developer", "roles/logging.viewer"):
        patiently("gcloud", "projects", "add-iam-policy-binding", project, deploy, f"--role={role}", "--condition=None")
    for name in ("api", "jobs"):
        patiently("gcloud", "iam", "service-accounts", "add-iam-policy-binding", account(project, name), deploy, "--role=roles/iam.serviceAccountUser")
    print("4/5 GitHub の main からだけ、鍵なしで入れるようにします")
    pool = ("--location=global", "--workload-identity-pool=github")
    if "github" not in listed("Workload Identity のプール", ("name",), "gcloud", "iam", "workload-identity-pools", "list", pool[0], "--format=json"):
        call("gcloud", "iam", "workload-identity-pools", "create", "github", pool[0])
    condition = (f"assertion.repository_id == '{repository_number()}' && assertion.ref == 'refs/heads/main' "
                 f"&& assertion.environment == '{PLACE}'")
    providers = listed("Workload Identity のプロバイダー", ("name",), "gcloud", "iam", "workload-identity-pools", "providers", "list", *pool, "--format=json")
    if "cytellect" not in providers:
        call("gcloud", "iam", "workload-identity-pools", "providers", "create-oidc", "cytellect", *pool,
             "--issuer-uri=https://token.actions.githubusercontent.com/",
             "--attribute-mapping=google.subject=assertion.sub,attribute.environment=assertion.environment", f"--attribute-condition={condition}")
    elif providers["cytellect"].get("attributeCondition") != condition:
        raise Stop("GitHub からの入り方が、決めた条件と違います。Google Cloud の画面の Workload Identity 連携で確かめてください")
    patiently("gcloud", "iam", "service-accounts", "add-iam-policy-binding", account(project, "deploy"), "--role=roles/iam.workloadIdentityUser",
              f"--member=principalSet://iam.googleapis.com/projects/{number}/locations/global/workloadIdentityPools/github/attribute.environment/{PLACE}")
    print("5/5 依頼の住所を、記録に残さないようにします")
    sink = said(dict, "gcloud", "logging", "sinks", "describe", "_Default", "--format=json")
    if "run-requests" not in named(sink.get("exclusions") or [], "記録の除外", "name"):
        call("gcloud", "logging", "sinks", "update", "_Default", '--add-exclusion=name=run-requests,filter=log_id("run.googleapis.com/requests")')
    print("Google Cloud の準備は終わりです。")


def project_number(project: str) -> str:
    number = str(said(dict, "gcloud", "projects", "describe", project, "--format=json").get("projectNumber"))
    if not number.isdigit():
        raise Stop("プロジェクトの番号を読めません")
    return number


def repository_number() -> int:
    """A name can be taken over by somebody else, its number cannot."""
    try:
        with urllib.request.urlopen(f"https://api.github.com/repos/{REPOSITORY}", timeout=30) as answer:
            return int(json.load(answer)["id"])
    except (OSError, ValueError, KeyError):
        raise Stop("GitHub からリポジトリの番号を読めません。少し待って、もう一度動かしてください") from None


def modal(notes: Notes) -> None:
    """With settings of its own: those of the person (~/.modal.toml) are neither read nor changed. The token that Modal gives stands in
    memory only, so nothing of it is left even if the computer goes away."""
    with tempfile.TemporaryDirectory(dir=Path.home()) as folder, tempfile.TemporaryDirectory(dir=MEMORY) as memory:
        settings = {"MODAL_CONFIG_PATH": f"{memory}/modal.toml"}
        for name in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_PROFILE", "MODAL_ENVIRONMENT"):
            os.environ.pop(name, None)
        call(sys.executable, "-m", "venv", f"{folder}/tools")
        call(f"{folder}/tools/bin/pip", "install", "--quiet", MODAL)
        tool = f"{folder}/tools/bin/modal"
        print("ブラウザーで、Modal への許可を求められます")
        if subprocess.run([tool, "token", "new"], env={**os.environ, **settings}, check=False).returncode:
            raise Stop("Modal に入れませんでした")
        if ENVIRONMENT in listed("Modal の環境", ("name",), tool, "environment", "list", "--json", environment=settings):
            print(f"環境 {ENVIRONMENT} は、もうあります")
        else:
            call(tool, "environment", "create", ENVIRONMENT, environment=settings)
            print(f"環境 {ENVIRONMENT} を作りました")
    print("いま許可したトークンの写しは、この端末から消しました。Modal の画面の API Tokens からも消せます。")


def database(given: str, port: str, password: Callable[[], str]) -> str:
    """The address as the screen of Supabase shows it, in the form that the API reads. One that has that form already stays."""
    if given.startswith("postgresql+psycopg://"):
        return given
    found = re.fullmatch(r"postgres(?:ql)?://([A-Za-z0-9._-]+):.*@([a-z0-9.-]+\.pooler\.supabase\.com):([0-9]+)/([a-z_]+)(?:\?.*)?", given)
    if not found or found[3] != port:
        raise Stop(f"Supabase の画面の、ポート {port} の住所ではありません")
    return f"postgresql+psycopg://{found[1]}:{quote(password(), safe='')}@{found[2]}:{port}/{found[4]}?sslmode=require"


def settings_of(store: Store, name: str) -> dict[str, str]:
    now = store.newest(name)
    try:
        found = json.loads(now.text) if now else {}
    except ValueError:
        found = None
    if not isinstance(found, dict) or (now and not found):
        raise Stop(f"{name} の中身を読めません")
    return found


def private_halves(store: Store) -> list[tuple[dict[str, str], int]]:
    """The signing keys that can be read, from the newest to the oldest, with the numbers of their versions. A version that holds
    anything else is passed over: it cannot be handed over, and `forget` names it."""
    found = []
    for version in reversed(store.versions("cytellect-identity")[0]):
        try:
            half = json.loads(version.text)
        except ValueError:
            continue
        if isinstance(half, dict) and all(isinstance(half.get(name), str) and half[name] for name in (*PUBLIC, "d")):
            found.append((half, version.number))
    return found


def known_to_api(api: Mapping[str, str], private: Mapping[str, str]) -> bool:
    return public_half(private) in json.loads(api.get("CYTELLECT_IDENTITY_KEYS") or '{"keys": []}')["keys"]


def public_half(private: Mapping[str, str]) -> dict[str, str]:
    return {name: private[name] for name in PUBLIC}


def keys(notes: Notes, fresh: bool) -> None:
    project, bucket, _ = names(notes)
    placed = "cytellect-api" in listed("Cloud Run のサービス", ("metadata", "name"), "gcloud", "run", "services", "list", f"--region={REGION}", "--format=json")
    print("Secret Manager にあるものを、版の番号で確かめています")
    store = Store(notes)
    if placed:
        there = bool(store.newest("cytellect-api") and store.newest("cytellect-jobs"))
        if there:
            readers(project)
        raise Stop(f"API がもう置かれているので、鍵も値も変えていません。{'読む権限だけを、もう一度付けました。' if there else ''}"
                   "鍵や値を替える時は、手順書の「鍵の一覧と交換」を使ってください")
    api, jobs, halves = settings_of(store, "cytellect-api"), settings_of(store, "cytellect-jobs"), private_halves(store)
    # The newest, also if the API does not know it yet. If the newest version of all is gone or no key, the one that fits the API.
    highest = store.versions("cytellect-identity")[1]
    fitting = [half for half, number in halves if number == highest or known_to_api(api, half)]
    private = fitting[0] if fitting else {}
    if not fresh and not private and (api.get("CYTELLECT_IDENTITY_KEYS") or notes["relay"] or highest):
        raise Stop("署名の鍵の秘密の側が見つかりません。作り直してよければ、keys --new-signing-keys を動かしてください")
    typed: list[str] = []

    def password() -> str:
        if not typed:
            typed.append(ask_hidden("その DB のパスワード（住所の中の [ ] は、そのままでよい）", r".+"))
        return typed[0]

    def hidden(words: str, form: str, before: str | None) -> str:
        return ask_hidden(words, form, before or "")

    pooled = database(hidden("Supabase の Transaction pooler の住所（ポート 6543）", POSTGRES, api.get("CYTELLECT_DATABASE_URL")), "6543", password)
    direct = database(hidden("Supabase の Session pooler の住所（ポート 5432）", POSTGRES, jobs.get("CYTELLECT_DATABASE_DIRECT_URL")), "5432", password)
    cloudflare = hidden("Cloudflare のアカウント ID", ACCOUNT, cloudflare_account(api))
    key = hidden("R2 の Access Key ID", ANY, api.get("CYTELLECT_OBJECT_ACCESS_KEY_ID"))
    secret = hidden("R2 の Secret Access Key", ANY, api.get("CYTELLECT_OBJECT_SECRET_ACCESS_KEY"))
    token = hidden("Modal の cytellect-api-staging の MODAL_TOKEN_ID", ANY, api.get("MODAL_TOKEN_ID"))
    token_secret = hidden("Modal の cytellect-api-staging の MODAL_TOKEN_SECRET", ANY, api.get("MODAL_TOKEN_SECRET"))
    before = json.loads(api["CYTELLECT_BUDGET_USD"]).get(ENVIRONMENT) if api.get("CYTELLECT_BUDGET_USD") else ""
    budget = ask("解析の月の枠（ドル。値は別紙）", r"[0-9]+(\.[0-9]+)?", str(before))
    if fresh or not private:
        private = json.loads(call("node", "--input-type=module", "-e", NEW_PAIR, f"{ENVIRONMENT}-{time.strftime('%Y%m%d%H%M%S', time.gmtime())}"))
        print("署名の鍵：新しく作りました")
    else:
        print("署名の鍵：いまのものを使い続けます")
    ticket = "" if fresh else api.get("CYTELLECT_TICKET_KEY", "")
    print("送受信の券の鍵：", "いまのものを使い続けます" if ticket else "新しく作りました", sep="")
    # The signing key first: wherever the rest stops, the next run goes on with the same key.
    store.write("cytellect-identity", json.dumps(private))
    store.write("cytellect-api", json.dumps({
        "CYTELLECT_DATABASE_URL": pooled,
        "CYTELLECT_OBJECT_ENDPOINT": f"https://{cloudflare}.r2.cloudflarestorage.com", "CYTELLECT_OBJECT_BUCKET": bucket,
        "CYTELLECT_OBJECT_ACCESS_KEY_ID": key, "CYTELLECT_OBJECT_SECRET_ACCESS_KEY": secret,
        "CYTELLECT_IDENTITY_KEYS": json.dumps({"keys": [public_half(private)]}),
        "CYTELLECT_TICKET_KEY": ticket or base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode(),
        "CYTELLECT_MAINTENANCE_CALLERS": account(project, "tick"),
        "CYTELLECT_BUDGET_USD": json.dumps({ENVIRONMENT: float(budget) if "." in budget else int(budget)}),
        "MODAL_TOKEN_ID": token, "MODAL_TOKEN_SECRET": token_secret}))
    store.write("cytellect-jobs", json.dumps({"CYTELLECT_DATABASE_DIRECT_URL": direct}))
    for name in ("api", "jobs", "identity"):  # Only now: until all three are there, the earlier ones still fit together.
        store.tidy(f"cytellect-{name}")
    readers(project)
    print("鍵と接続先は、Secret Manager だけにあります（3 つの名前に、1 版ずつ）。")
    if notes["relay"] and notes["relay"] != private["x"]:
        print("中継サービスにあるのは、前の署名の鍵です。relay をもう一度動かしてください。")


def readers(project: str) -> None:
    """Who may read what. The signing key has no reader but the person who runs this."""
    for name, reader in (("api", "jobs"), ("jobs", "jobs"), ("api", "api")):
        patiently("gcloud", "secrets", "add-iam-policy-binding", f"cytellect-{name}", f"--member=serviceAccount:{account(project, reader)}",
                  "--role=roles/secretmanager.secretAccessor")


def cloudflare_account(api: Mapping[str, str]) -> str:
    found = re.fullmatch(rf"https://({ACCOUNT})\.r2\.cloudflarestorage\.com", api.get("CYTELLECT_OBJECT_ENDPOINT", ""))
    return found[1] if found else ""


def github(notes: Notes) -> None:
    project, bucket, origin = names(notes)
    call("gh", "auth", "status")
    number = project_number(project)
    cloudflare = ask_hidden("Cloudflare のアカウント ID", ACCOUNT)
    values = {
        "GOOGLE_PROJECT": project, "GOOGLE_PROVIDER": f"projects/{number}/locations/global/workloadIdentityPools/github/providers/cytellect",
        "DEPLOY_ACCOUNT": account(project, "deploy"), "API_ACCOUNT": account(project, "api"), "JOBS_ACCOUNT": account(project, "jobs"),
        "OBJECT_ORIGIN": f"https://{bucket}.{cloudflare}.r2.cloudflarestorage.com", "APP_ORIGIN": origin, "CLOUDFLARE_ACCOUNT_ID": cloudflare,
        "CLOUDFLARE_API_TOKEN": ask_hidden("Cloudflare の反映用の API トークン", ANY),
        "RELAY_DATABASE_ID": ask_hidden("D1 のデータベース ID", r"[0-9a-f-]{36}"),
        "MODAL_TOKEN_ID": ask_hidden("Modal の cytellect-deploy-staging の MODAL_TOKEN_ID", ANY),
        "MODAL_TOKEN_SECRET": ask_hidden("Modal の cytellect-deploy-staging の MODAL_TOKEN_SECRET", ANY),
        "RELAY_OWNER_EMAIL": ask_hidden("管理者のメール", r"[^@\s]+@[^@\s]+"),
        "RELAY_MAIL_FROM": ask_hidden("メールの差出人（いまの中継サービスと同じもの）", r".*@.*")}
    # cloud-synthetic, the other environment of the runbook, belongs to the automatic use of step 2-9 (K20-3) and is made then.
    where, policies = f"repos/{REPOSITORY}/environments/{PLACE}", "deployment-branch-policies"
    call("gh", "api", "-X", "PUT", where, "--input", "-",
         given=json.dumps({"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}))
    if not allowed(f"{where}/{policies}"):
        call("gh", "api", "-X", "POST", f"{where}/{policies}", "-f", "name=main", "-f", "type=branch")
        if not allowed(f"{where}/{policies}"):
            raise Stop(f"GitHub の環境 {PLACE} に、main のブランチだけを許す設定が見えません。もう一度動かしてください")
    for name, value in values.items():
        call("gh", "secret", "set", name, "--repo", REPOSITORY, "--env", PLACE, given=value)
    for name, value in VARIABLES.items():
        call("gh", "variable", "set", name, "--repo", REPOSITORY, "--env", PLACE, "--body", value)
    print(f"シークレット {len(values)} 個と変数 {len(VARIABLES)} 個を入れました。自動の反映は、CLOUD_STAGING_ENABLED を入れるまで動きません。")


def allowed(policies: str) -> bool:
    """Whether the branch main may use the environment. Anything else that may, a tag of that name too, ends the command."""
    answer = said(dict, "gh", "api", f"{policies}?per_page=100")
    rows = answer.get("branch_policies")
    if not isinstance(rows, list) or answer.get("total_count") != len(rows) or not named(rows, "GitHub の環境のブランチ", "type").keys() <= {"branch", "tag"}:
        raise Stop("GitHub の環境のブランチの一覧が、知っている形ではありません")
    if any((row.get("name"), row["type"]) != ("main", "branch") for row in rows):
        raise Stop(f"GitHub の環境 {PLACE} に、ブランチ main のほかのもの（別のブランチかタグ）が許されています。"
                   "GitHub の画面で外してください。シークレットは入れていません")
    return bool(rows)


def show(notes: Notes) -> None:
    names(notes)
    print("サービスアカウント：", *sorted(name for name in listed("サービスアカウント", ("email",), "gcloud", "iam", "service-accounts", "list", "--format=json")
                                          if name.startswith("cytellect-")), sep="\n  ")
    store = Store(notes)
    print("Secret Manager（名前と、読める版の番号）：")
    for name in ("cytellect-api", "cytellect-identity", "cytellect-jobs"):
        print(f"  {name}", *(version.number for version in store.versions(name)[0]) or ["なし"])
    print("署名の鍵：", "中継サービスに渡した" if notes["relay"] else "中継サービスに、まだ渡していない", sep="")


def signing_key(store: Store, api: Mapping[str, str]) -> dict[str, str] | None:
    """The private half of the key that the API knows. A renewal that stopped half way has left a newer key that the API does not
    know: that one is not it."""
    return next((half for half, _ in private_halves(store) if known_to_api(api, half)), None)


def relay(notes: Notes, folder: Path) -> None:
    """Hands the signing key over, to the relay of staging in the account that holds the bucket of staging, and to no other."""
    _, _, origin = names(notes)
    path = folder / "wrangler.generated.json"
    try:
        settings = json.loads(path.read_text())
        found = (settings["name"], settings["vars"]["WEB_ENVIRONMENT"], settings["vars"]["WEB_APP_ORIGIN"])
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop("このフォルダーの wrangler.generated.json を読めません。services/proposal-worker で、設定を作ってから動かしてください") from None
    if found != (RELAY, ENVIRONMENT, origin) or "env" in settings:
        raise Stop(f"wrangler.generated.json の送り先が、検証環境の中継サービス（{RELAY}）ではありません。何も送っていません")
    store = Store(notes)
    api = settings_of(store, "cytellect-api")
    private = signing_key(store, api)
    if not private:
        raise Stop("Secret Manager に、API の知っている鍵と組になる署名の鍵がありません。何も送っていません。"
                   "もう forget を動かした後なら、鍵は中継サービスにあり、することはありません")
    target = cloudflare_account(api)
    if not target or {settings.get("account_id", target), os.environ.get("CLOUDFLARE_ACCOUNT_ID") or target} != {target}:
        raise Stop("Cloudflare のアカウントが、検証環境の保管先のものと違います。何も送っていません")
    for name in [name for name in os.environ if name.startswith("WRANGLER_") or name in ("CLOUDFLARE_ENV", "CLOUDFLARE_API_BASE_URL")]:
        del os.environ[name]  # They would change the name of the relay, the service that is asked, or what stands in its logs.
    place = {"CLOUDFLARE_ACCOUNT_ID": target}
    tool, where = ("pnpm", "--silent", "--dir", str(folder), "cf"), ("--config", path.name)
    call(*tool, "deployments", "status", *where, environment=place)  # It is there: `secret put` would make a new, empty Worker.
    call(*tool, "secret", "put", "IDENTITY_SIGNING_KEY", *where, given=json.dumps(private), environment=place)
    if "IDENTITY_SIGNING_KEY" not in listed("中継サービスのシークレット", ("name",), *tool, "secret", "list", *where, environment=place):
        raise Stop("渡した署名の鍵が、中継サービスの一覧に見えません。少し待って、もう一度 relay を動かしてください")
    notes["relay"] = private["x"]
    print(f"署名の鍵を {RELAY} に渡しました。Web アプリにログインできることを確かめてから、forget --sign-in-works を動かしてください。")


def forget(notes: Notes, works: bool) -> None:
    """After this the relay alone has the signing key, and nobody can read it there. Exactly the key goes that was handed over and that
    the API knows, in every version that holds it. Any other key stays, whoever made it and however it came there."""
    names(notes)
    store = Store(notes)
    api = settings_of(store, "cytellect-api")
    private = signing_key(store, api)
    known = {key["x"] for key in json.loads(api.get("CYTELLECT_IDENTITY_KEYS") or '{"keys": []}')["keys"]}
    if private and notes["relay"] != private["x"]:
        raise Stop("いまの署名の鍵を中継サービスに渡した記録がありません。先に relay を動かしてください。何も消していません")
    if private and not works:
        raise Stop("Web アプリにログインできることを確かめてから、forget --sign-in-works を動かしてください。何も消していません")
    gone = [number for half, number in private_halves(store) if private and half["x"] == private["x"]]
    left = [str(version.number) for version in store.versions("cytellect-identity")[0] if version.number not in gone]
    if not gone and notes["relay"] not in known and left:
        raise Stop("API の知っている署名の鍵が、Secret Manager にも、渡した記録にもありません。先に keys を動かしてください。何も消していません")
    for number in gone:
        store.destroy("cytellect-identity", number)
    print("中継サービスに渡した署名の鍵を、Secret Manager から消しました。" if gone else "中継サービスに渡した署名の鍵は、もう Secret Manager にありません。")
    if left:
        print(f"渡していない版 {'、'.join(left)} は残しています。Web アプリは使っていません。要らないと分かったら、Secret Manager の画面で破棄できます。")


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepares the staging environment of the Web service.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("google", "modal", "github", "show"):
        commands.add_parser(name)
    commands.add_parser("keys").add_argument("--new-signing-keys", action="store_true", help="Replaces the signing key and the key of the tickets")
    commands.add_parser("relay").add_argument("folder", nargs="?", type=Path, default=Path())
    commands.add_parser("forget").add_argument("--sign-in-works", action="store_true", help="Somebody has signed in since the relay got the key")
    given = parser.parse_args(arguments)
    os.umask(0o077)
    for name in ("SIGTERM", "SIGHUP"):  # A closed window ends the command as Ctrl-C does, with its temporary folders.
        signal.signal(getattr(signal, name), signal.default_int_handler)
    notes = None
    try:
        notes = Notes()
        if given.command == "keys":
            keys(notes, given.new_signing_keys)
        elif given.command == "relay":
            relay(notes, given.folder)
        elif given.command == "forget":
            forget(notes, given.sign_in_works)
        else:
            {"google": google, "modal": modal, "github": github, "show": show}[given.command](notes)
    except Stop as reason:
        print(f"止まりました：{reason}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n中止しました。もう一度動かせます。", file=sys.stderr)
        return 1
    finally:
        if notes:
            notes.lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
