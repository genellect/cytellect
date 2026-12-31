#!/usr/bin/env python3
"""Helps the owner to prepare the staging environment of the Web service (docs/drafts/cloud-migration/runbooks.md §1).

It runs in Google's Cloud Shell. The first group needs this one file, Python and the makers' own tools:

    python3 cloud_setup.py google                       service accounts, the way in from GitHub, the logs
    python3 cloud_setup.py modal                        the environment at Modal
    python3 cloud_setup.py keys                         makes the keys; puts the values of the API and of the jobs into Secret Manager
    python3 cloud_setup.py github                       the environment cloud-staging at GitHub with its secrets and variables
    python3 cloud_setup.py show                         the names of what is there, no value
    python3 cloud_setup.py relay                        hands the signing key to the relay (in services/proposal-worker)
    python3 cloud_setup.py forget --sign-in-works       destroys, after that, the signing key that the relay has, at Secret Manager

The second one places the first version by hand, and runs in a clone of the repository, which it asks for (`checkout`):

    python3 scripts/cloud_setup.py release              lets merges be placed, and starts the first one; `--stop` ends that
    python3 scripts/cloud_setup.py place-api            the database and the API, and who may call the API
    python3 scripts/cloud_setup.py place-entry          the relay with its keys, and the entry with its own
    python3 scripts/cloud_setup.py person               lets a person sign in: puts them in a laboratory; `--remove` ends that
    python3 scripts/cloud_setup.py check-person         a session of the test-only person for the development assistant; `--revoke` ends it
    python3 scripts/cloud_setup.py tick                 the clock that calls the maintenance every ten minutes

What places is scripts/cloud_place.sh, as in a release. What is complete already is left as it is: a release may have replaced it.

Every command may be repeated. Four rules hold everywhere:
- What cannot be read is not taken for empty: a tool that fails, or answers in another form, ends the command.
- No list of Secret Manager decides anything: lists and `latest` can be hours old. Only a version that is read by its number is
  up to date at once (https://docs.cloud.google.com/secret-manager/docs/consistency), and the numbers go up from 1. So what is
  there is found by reading 1, 2, 3 … until there is none, also when the answer to an earlier command was lost.
- Nothing is destroyed but single versions by their numbers: an older one when all that `keys` puts there has been read back, and
  the signing key that the relay has when somebody has signed in with it. No whole secret is ever deleted.
- What the relay or the entry has is not replaced silently. A list of names does not say which value is there, and can be old: that
  the entry has a certain key of its service account is known by Cloudflare's answer to the command that sent this very key. Only then
  the keys that were made before it are called unused, and a person deletes them. Where the answer was lost, another key is made and
  sent, once the first can no longer arrive.
No value is printed, stands in a command line or is written to the disk. There is one exception: `check-person` prints the session that it
has just made, once. Only `person` shows something of an address that D1 holds: its first letter and its domain.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import getpass
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

ENVIRONMENT, REGION, REPOSITORY = "staging", "asia-northeast1", "genellect/cytellect"
RELAY, ENTRY, PLACE = f"cytellect-proposal-{ENVIRONMENT}", f"cytellect-app-{ENVIRONMENT}", f"cloud-{ENVIRONMENT}"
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
ROOT = Path(__file__).resolve().parents[1]  # the clone of the repository, where there is one
CLONE = f"""git clone --filter=blob:none --sparse https://github.com/{REPOSITORY}.git ~/cytellect
  git -C ~/cytellect sparse-checkout set infra scripts services packages engines"""
NODE = ("24.18.0", "55aa7153f9d88f28d765fcdad5ae6945b5c0f98a36881703817e4c450fa76742")  # that of scripts/linux_setup.sh, for x64
GH = ("2.107.0", "3ff57ee1d323cf8ccb836f8fa4e59b9490aec0ebf596478e90f2ddd796bbb270")  # its version, and the SHA-256 that its makers name
WRANGLER = "node_modules/wrangler/bin/wrangler.js"  # in the folder of a Worker, in the version of the lockfile
ENTRY_KEY = "GOOGLE_SERVICE_ACCOUNT_KEY"
FIRST_SCREEN = f"{ENTRY}: preparing"  # what the entry shows until the first release
SCHEDULE = "*/10 * * * *"
# What production has, or will have, of its domain: names that a setup of staging must never take.
PRODUCTION = {"cytellect.app", *(f"{name}.cytellect.app" for name in ("www", "app", "api", "send"))}
ORIGIN = r"https://[a-z0-9-]+(\.[a-z0-9-]+)+"  # as a browser sends it: small letters, and no dot at the end
# An address as `normalizeEmail` of the relay (services/proposal-worker/src/cloud.ts) takes it. With another one it is closed.
EMAIL = r"(?ai:[a-z0-9._%+-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+)"
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"


class Stop(Exception):
    """Ends the command. The text is for the person who runs it and never holds a value. `full`: all that the tool said."""

    def __init__(self, words: str, full: str = "") -> None:
        super().__init__(words)
        self.full = full


def told(command: tuple[str, ...]) -> str:
    """The beginning of a command, as a message names it."""
    return f"wrangler {' '.join(command[2:4])}" if command[1:] and command[1].endswith(WRANGLER) else " ".join(command[:4])


def call(*command: str, given: str | None = None, environment: Mapping[str, str] | None = None) -> str:
    """What a tool prints. If it fails, everything ends here, with its own words. `environment`: added to that of this program."""
    try:
        done = subprocess.run(command, input=given, text=True, capture_output=True, env={**os.environ, **(environment or {})}, check=False)
    except OSError:
        raise Stop(f"{command[0]} がないか、動かせません") from None
    if done.returncode:
        lines = done.stderr.strip().splitlines() or ["理由は表示されませんでした"]
        words = " ".join([next((line for line in lines if "ERROR" in line), lines[-1]), *(line.strip() for line in lines if "[code: " in line)])
        words = re.sub(r"\x1b\[[0-9;]*m", "", re.sub(r"[0-9a-f]{32}", "…", words))  # Wrangler's colours, and the number of an account
        raise Stop(f"{told(command)} が失敗しました：{words}", done.stderr)
    return done.stdout


def said(kind: type, *command: str, environment: Mapping[str, str] | None = None) -> Any:
    """What a tool answers as JSON: a list or a dict, as `kind` says."""
    try:
        answer = json.loads(call(*command, environment=environment))
    except json.JSONDecodeError:
        answer = None
    if not isinstance(answer, kind):
        raise Stop(f"{told(command)} の答えを読めません")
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


UNREADABLE = "入力に、読めない文字があります。何も変えていません。もう一度動かしてください"  # A terminal can hand over bytes that are no text.


def line(words: str) -> str:
    """What the person types, seen by all. Nothing that is typed hidden passes here."""
    try:
        value = input(words).strip()
        value.encode()
    except UnicodeError:
        raise Stop(UNREADABLE) from None
    return value


def ask(words: str, form: str, before: str = "") -> str:
    """A name or a number that the person gives, and that may be shown. `before`: what is there already stays when nothing is typed."""
    value = line(f"{words}{'（いまの値のままなら Enter だけ）' if before else ''}: ") or before
    if not re.fullmatch(form, value):
        raise Stop(f"{words}の形が違います")
    return value


def ask_hidden(words: str, form: str, before: str = "") -> str:
    """A value that is seen neither now nor later. It stays apart from `ask`: nothing that is printed can come from here."""
    try:
        value = getpass.getpass(f"{words}（貼り付けても表示されません{'。いまの値のままなら Enter だけ' if before else ''}）: ").strip() or before
        value.encode()
    except UnicodeError:
        raise Stop(UNREADABLE) from None
    if not re.fullmatch(form, value):
        raise Stop(f"{words}の形が違います")
    return value


def names(notes: Notes) -> tuple[str, str, str]:
    """The project, the bucket and the address of the screen."""
    if not notes["names"]:
        notes["names"] = [ask("プロジェクトの ID", r"[a-z][a-z0-9-]{4,28}[a-z0-9]"), ask("保管先の名前", r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]"),
                          ask("画面の住所（https:// から。最後の / は付けない）", ORIGIN)]
    project, bucket, origin = notes["names"]
    if not re.fullmatch(ORIGIN, origin):
        raise Stop(f"画面の住所の形が違います。何も変えていません。{notes.path} を消してやり直してください")
    if origin.removeprefix("https://") in PRODUCTION:
        raise Stop(f"画面の住所 {origin} は、本番のものです。何も変えていません。{notes.path} を消して、テスト環境の住所でやり直してください")
    print(f"プロジェクト {project}、保管先 {bucket}、画面の住所 {origin}（違う時は {notes.path} を消してやり直してください）")
    os.environ["CLOUDSDK_CORE_PROJECT"] = project
    return project, bucket, origin


def serving() -> dict[str, Any] | None:
    """The API at Cloud Run where one gets the requests, or None where none ever did: it is not there, or never started. As
    `serving` of scripts/cloud_release.py, which this file cannot ask before there is a clone."""
    there = listed("Cloud Run のサービス", ("metadata", "name"), "gcloud", "run", "services", "list", f"--region={REGION}", "--format=json").get("cytellect-api")
    if there is None:
        return None
    status = there.get("status")
    traffic = status.get("traffic") or [] if isinstance(status, dict) else None
    if not isinstance(status, dict) or not isinstance(traffic, list) or not all(isinstance(part, dict) for part in traffic):
        raise Stop("置かれている API の状態を読めません")
    if not traffic and not status.get("latestReadyRevisionName"):
        return None
    if not any(part.get("percent") == 100 and part.get("revisionName") for part in traffic):
        raise Stop("API の、どの版が使われているかを読めません。Google Cloud の画面の Cloud Run の「変更内容」で確かめてください")
    return there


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
    placed = serving() is not None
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
        "RELAY_OWNER_EMAIL": ask_hidden("管理者のメール", EMAIL),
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
    token = cloudflare_environment()
    _, _, origin = names(notes)
    path = folder / "wrangler.generated.json"
    try:
        settings = json.loads(path.read_text())
        found = (settings["name"], settings["vars"]["WEB_ENVIRONMENT"], settings["vars"]["WEB_APP_ORIGIN"])
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop("このフォルダーの wrangler.generated.json を読めません。services/proposal-worker で、設定を作ってから動かしてください") from None
    if found != (RELAY, ENVIRONMENT, origin) or "env" in settings:
        raise Stop(f"wrangler.generated.json の送り先が、テスト環境の中継サービス（{RELAY}）ではありません。何も送っていません")
    store = Store(notes)
    api = settings_of(store, "cytellect-api")
    private = signing_key(store, api)
    if not private:
        raise Stop("Secret Manager に、API の知っている鍵と組になる署名の鍵がありません。何も送っていません。"
                   "もう forget を動かした後なら、鍵は中継サービスにあり、することはありません")
    worker = Worker(folder, target_account(api, settings.get("account_id")), token, "--config", path.name)
    call(*worker.command("deployments", "status", "--json"), environment=worker.place)  # It is there: `secret put` would make a new, empty Worker.
    hand_over(notes, worker, private)
    print(f"署名の鍵を {RELAY} に渡しました。Web アプリにログインできることを確かめてから、forget --sign-in-works を動かしてください。")


def cloudflare_environment() -> str:
    """Takes out what would change the name of the Worker, the service that is asked, who asks, or what stands in the logs of
    Wrangler. The token, which is returned, then stands only in the environment of what needs it."""
    token = os.environ.pop("CLOUDFLARE_API_TOKEN", "")
    others = ("CLOUDFLARE_ENV", "CLOUDFLARE_API_BASE_URL", "CLOUDFLARE_API_KEY", "CLOUDFLARE_EMAIL")
    for name in [name for name in os.environ if name.startswith(("WRANGLER_", "CF_")) or name in others]:
        del os.environ[name]
    os.environ["WRANGLER_WRITE_LOGS"] = "false"  # Otherwise they stay on the disk, with the settings of the relay.
    return token


def target_account(api: Mapping[str, str], *others: str | None) -> str:
    """The account at Cloudflare that holds the bucket of staging. What else names one has to name the same."""
    target = cloudflare_account(api)
    if not target or {one or target for one in (*others, os.environ.get("CLOUDFLARE_ACCOUNT_ID"))} != {target}:
        raise Stop("Cloudflare のアカウントが、テスト環境の保管先のものと違います。何も送っていません")
    return target


class Worker:
    """A Worker at Cloudflare, by Wrangler in the folder of its source. `which`: how Wrangler is told its name."""

    def __init__(self, folder: Path, target: str, token: str, *which: str) -> None:
        self.folder, self.which = folder.resolve(), which
        self.place = {"CLOUDFLARE_ACCOUNT_ID": target, **({"CLOUDFLARE_API_TOKEN": token} if token else {})}
        if not (self.folder / WRANGLER).exists():
            raise Stop(f"{self.folder} に Wrangler がありません。リポジトリの写しで pnpm install --frozen-lockfile を動かしてください")

    def command(self, *words: str) -> tuple[str, ...]:
        """Not by `pnpm cf`: pnpm may install packages first, and in these folders not all of the repository is there."""
        return "node", str(self.folder / WRANGLER), *words, *self.which, "--cwd", str(self.folder)

    def secrets(self) -> set[str] | None:
        """The names of its secrets, or None where there is no such Worker: only Cloudflare's own word for that counts."""
        try:
            call(*self.command("deployments", "status", "--json"), environment=self.place)
        except Stop as reason:
            if re.search(r"\[code: (10007|10090)\]", reason.full):  # as Wrangler itself reads them
                return None
            raise
        return set(listed("Worker のシークレット", ("name",), *self.command("secret", "list"), environment=self.place))

    def put(self, name: str, value: str) -> None:
        """Only for a Worker that is there. It ends well only when Cloudflare has said that it has this value: so it is sent again
        when that answer was lost."""
        for wait in (5, 20, None):
            try:
                call(*self.command("secret", "put", name), given=value, environment=self.place)
                return
            except Stop:
                if wait is None:
                    raise
                time.sleep(wait)


def fresh_note(at: object) -> bool:
    """Whether what was noted then is so new that a list of names may not show it yet. Later the list decides: somebody may have
    taken away what the note tells of."""
    return isinstance(at, int | float) and abs(time.time() - at) < ON_THE_WAY


def hand_over(notes: Notes, worker: Worker, private: Mapping[str, str]) -> None:
    call(*worker.command("secret", "put", "IDENTITY_SIGNING_KEY"), given=json.dumps(private), environment=worker.place)
    if "IDENTITY_SIGNING_KEY" not in listed("中継サービスのシークレット", ("name",), *worker.command("secret", "list"), environment=worker.place):
        raise Stop("渡した署名の鍵が、中継サービスの一覧に見えません。少し待って、もう一度動かしてください")
    notes["relay"], notes["relay-at"] = private["x"], time.time()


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


# The first version, placed by hand: from here on a clone of the repository is needed


def checkout() -> None:
    """The scripts beside this file are those of main, and the history of main is up to date."""
    if not (ROOT / "scripts/cloud_place.sh").exists():
        raise Stop(f"この命令は、リポジトリの写しの中で動かします。次の 2 行で写しを作ってください：\n  {CLONE}\n"
                   "続けて、cd ~/cytellect && python3 scripts/cloud_setup.py …")
    git = ("git", "-C", str(ROOT))
    if not re.fullmatch(rf"(https://github\.com/|git@github\.com:){REPOSITORY}(\.git)?", call(*git, "remote", "get-url", "origin").strip()):
        raise Stop(f"{ROOT} は、{REPOSITORY} の写しではありません")
    call(*git, "fetch", "--quiet", "origin", "main")
    if call(*git, "diff", "--name-only", "origin/main", "--", "scripts", "services/proposal-worker/scripts").strip():
        raise Stop(f"{ROOT} の道具が、いまの main のものと違います。git -C {ROOT} checkout main && git -C {ROOT} pull --ff-only の後に、もう一度動かしてください")


def fetched(address: str, headers: Mapping[str, str] | None = None, given: bytes | None = None) -> tuple[int, bytes]:
    """What an address answers: the status and the body."""
    try:
        with urllib.request.urlopen(urllib.request.Request(address, given, headers={"User-Agent": "Cytellect-setup/1", **(headers or {})}), timeout=60) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as reason:
        return reason.code, b""
    except OSError:
        raise Stop(f"{address.split('/')[2]} から答えがありません。少し待って、もう一度動かしてください") from None


def unpack(address: str, digest: str, folder: Path) -> None:
    status, data = fetched(address)
    if status != 200 or hashlib.sha256(data).hexdigest() != digest:
        raise Stop(f"{address} から取ったものが、決めたものと違います。使っていません")
    beside = folder.with_name(f"{folder.name}.partial")
    shutil.rmtree(beside, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as packed:
        packed.extractall(beside, filter="data")
    (inner,) = beside.iterdir()
    inner.replace(folder)
    beside.rmdir()


def tools() -> None:
    """Node.js, pnpm and gh, where Cloud Shell has none or another version: in the home folder, so once for all days."""
    kept = Path.home() / ".cache/cytellect-cloud/tools"
    kept.mkdir(parents=True, exist_ok=True)

    def version(tool: str) -> str:
        try:
            return call(tool, "--version").strip().removeprefix("v")
        except Stop:
            return ""

    def use(folder: Path) -> None:
        os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"

    if version("node").split(".")[0] != NODE[0].split(".")[0]:
        name = f"node-v{NODE[0]}-linux-x64"
        if not (kept / name).exists():
            print(f"Node.js {NODE[0]} を取っています")
            unpack(f"https://nodejs.org/dist/v{NODE[0]}/{name}.tar.xz", NODE[1], kept / name)
        use(kept / name / "bin")
    pnpm = json.loads((ROOT / "package.json").read_text())["packageManager"].removeprefix("pnpm@")
    if version("pnpm") != pnpm:
        if not (kept / f"pnpm-{pnpm}/node_modules/.bin/pnpm").exists():
            print(f"pnpm {pnpm} を取っています")
            call("npm", "install", "--loglevel=error", "--no-fund", "--no-audit", "--prefix", str(kept / f"pnpm-{pnpm}"), f"pnpm@{pnpm}")
        use(kept / f"pnpm-{pnpm}/node_modules/.bin")
    if not version("gh"):
        name = f"gh_{GH[0]}_linux_amd64"
        if not (kept / name).exists():
            print(f"gh {GH[0]} を取っています")
            unpack(f"https://github.com/cli/cli/releases/download/v{GH[0]}/{name}.tar.gz", GH[1], kept / name)
        use(kept / name / "bin")


def signed_in() -> None:
    try:
        call("gh", "auth", "status")
    except Stop:
        gh = shutil.which("gh") or "gh"  # with its folder: what `tools` has fetched is not on the PATH of the terminal
        raise Stop(f"GitHub に入っていません。{gh} auth login --hostname github.com --git-protocol https --web を動かし、表示された 8 文字を、"
                   "手元のブラウザーで https://github.com/login/device に入れてから、もう一度動かしてください") from None


def alone() -> None:
    """No release runs or begins by itself meanwhile: it would place the same things at the same time, and containers at Modal."""
    where = ("--repo", REPOSITORY)
    if listed("GitHub の変数", ("name",), "gh", "variable", "list", *where, "--json", "name,value").get("CLOUD_STAGING_ENABLED", {}).get("value") == "true":
        raise Stop("自動の反映が動くようになっています。手で置く間は止めます。release --stop の後に、もう一度動かしてください（終わったら、release で、また動くようにします）")
    if running():
        raise Stop("cloud-staging.yml が、まだ動いています。終わってから、もう一度動かしてください")


def running() -> bool:
    """Whether a release is under way or waits."""
    where = ("--repo", REPOSITORY)
    runs = said(list, "gh", "run", "list", *where, "--workflow", "cloud-staging.yml", "--limit", "20", "--json", "status")
    if not all(isinstance(run, dict) and isinstance(run.get("status"), str) for run in runs):
        raise Stop("cloud-staging.yml の実行の一覧を読めません")
    return any(run["status"] != "completed" for run in runs)


class NoBuild(Stop):
    """No version of the last hundred commits of main has its images and screens."""


def ready_for_releases(notes: Notes, origin: str) -> None:
    """A run places all that it can: the first ones, by hand, come before it. Only the first build is started without them. A
    package that a workflow of this repository makes is public at once, so it goes on until the entry, which has no address of the API."""
    if service(origin) is None:
        first = not anybody(f"{REPOSITORY.split('/')[0]}/cytellect-cloud-api", "tags/list")
        try:
            built()
        except NoBuild:
            print("組み立てた版が残っていないので、始めます。")
            first = True
        if first:
            print("イメージは組み立てるとすぐに公開になるので、DB、API、解析の台、中継サービスまで進み、入口で赤く止まります。\n"
                  "組み立てが動き始めたら release --stop を、実行が終わったら place-api を動かしてください")
            return
        raise Stop("API が、まだ置かれていません。いま始めると、DB と API に続けて、解析の台も Modal に置きます。先に place-api と place-entry を動かしてください。何も変えていません")
    if notes["entry"] == origin and (notes["front"] or {}).get("known"):
        return
    try:
        answers = fetched(f"{origin}/v1/ready")[0] == 200
    except Stop:
        answers = False
    if not answers:
        raise Stop("入口が、まだ置かれていないか、API につながっていません。先に place-entry を動かしてください。何も変えていません")


def release(notes: Notes, stop: bool) -> None:
    print("自動の反映を止めます。費用は出ません" if stop else
          "main のいまの版の、組み立てと反映を始めます。この後は、マージのたびにテスト環境へ置かれます。\n"
          "費用：組み立て（GitHub Actions）には出ません。置く所まで進むと、Cloud Run、Cloudflare の Workers と D1、解析を頼んだ時の Modal。\n"
          "Cloud Run の上限（手順 2）は遅れて効き、止まるまでに使った分も請求されます")
    _, _, origin = names(notes)
    checkout()
    tools()
    signed_in()
    where = ("--repo", REPOSITORY)
    if stop:
        if "CLOUD_STAGING_ENABLED" in listed("GitHub の変数", ("name",), "gh", "variable", "list", *where, "--json", "name,value"):
            call("gh", "variable", "delete", "CLOUD_STAGING_ENABLED", *where)
        print("自動の反映を止めました。動いている実行は、終わりまで続きます。" if running() else "自動の反映を止めました。")
        return
    ready_for_releases(notes, origin)
    going = running()
    try:
        call("gh", "variable", "set", "CLOUD_STAGING_ENABLED", "--body", "true", *where)
        if going:
            print("cloud-staging.yml は、もう動いています。新しくは始めていません")
        else:
            call("gh", "workflow", "run", "cloud-staging.yml", "--ref", "main", *where)
    except (Stop, KeyboardInterrupt):
        print("自動の反映は、動くようになっているかもしれません（次のマージから置かれます）。続けるなら release をもう一度、止めるなら release --stop を動かしてください", file=sys.stderr)
        raise
    print(f"進み具合は https://github.com/{REPOSITORY}/actions/workflows/cloud-staging.yml で見られます。")


def place(part: str, commit: str, project: str, origin: str, **more: str) -> None:
    """A part of scripts/cloud_place.sh, with the values that it asks for. It shows only its own words."""
    values = {"GITHUB_REPOSITORY": REPOSITORY, "CLOUD_ENVIRONMENT": ENVIRONMENT, "CLOUD_APP_ORIGIN": origin,
              "CLOUD_API_ACCOUNT": account(project, "api"), "CLOUD_JOBS_ACCOUNT": account(project, "jobs"),
              **{f"CLOUD_{name}": value for name, value in VARIABLES.items()}, **more}
    for name in ("CLOUD_FOLDER", "CLOUD_LIVE", "GITHUB_STEP_SUMMARY"):  # of an earlier try by hand
        os.environ.pop(name, None)
    sys.stdout.flush()
    if subprocess.run(["bash", str(ROOT / "scripts/cloud_place.sh"), part, commit], stdout=subprocess.DEVNULL, env={**os.environ, **values},
                      umask=0o022, check=False).returncode:  # An image that is made of these files has another user.
        raise Stop(f"cloud_place.sh の {part} が終わりませんでした（理由は、上の行）。直した後に、同じ命令をもう一度動かせます")


def tree(commit: str) -> Path:
    return Path.home() / ".cache/cytellect-cloud" / commit / "tree"


def built() -> str:
    """The newest commit of main whose images and screens are there."""
    for commit in call("git", "-C", str(ROOT), "rev-list", "--first-parent", "--max-count=100", "refs/remotes/origin/main").split():
        try:
            for part in ("api", "screen", "worker"):
                call(sys.executable, str(ROOT / "scripts/cloud_release.py"), "artifact", f"cloud-{commit}-{part}", environment={"GITHUB_REPOSITORY": REPOSITORY})
            return commit
        except Stop as reason:
            if "cloud_release_artifact_missing" not in reason.full:
                raise
    raise NoBuild("組み立てたイメージと画面が見つかりません。18 の cloud-staging.yml が、組み立て（build）まで終わっているかを確かめてください")


def anybody(name: str, what: str) -> bool:
    """Whether anybody can read this of a package, as Cloud Run does: the package has to be public."""
    status, answer = fetched(f"https://ghcr.io/token?service=ghcr.io&scope=repository:{name}:pull")
    try:
        token = json.loads(answer)["token"] if status == 200 else ""
    except (ValueError, KeyError, TypeError):
        raise Stop("ghcr.io の答えを読めません") from None
    if token:
        status, _ = fetched(f"https://ghcr.io/v2/{name}/{what}", {
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"})
    if status not in (200, 401, 403, 404):
        raise Stop(f"ghcr.io が {status} を返しました。少し待って、もう一度動かしてください")
    return status == 200


def readable(image: str) -> None:
    name, digest = image.removeprefix("ghcr.io/").split("@")
    if not anybody(name, f"manifests/{digest}"):
        raise Stop(f"パッケージ {last(name)} が、まだ公開になっていません（18）。DB も API も、まだ変えていません")


class Service(NamedTuple):
    address: str
    commit: str


def service(origin: str) -> Service | None:
    """The API of staging where one gets the requests, or None where none ever did."""
    there = serving()
    if there is None:
        return None
    try:
        template = there["spec"]["template"]
        found = Service(there["status"]["url"], template["metadata"]["labels"]["commit"])
        settings = {one["name"]: one.get("value") for one in template["spec"]["containers"][0]["env"]}
    except (KeyError, IndexError, TypeError):
        raise Stop("置かれている API の設定を読めません") from None
    if not re.fullmatch(r"https://[a-z0-9.-]+\.run\.app", str(found.address)) or not re.fullmatch(r"[0-9a-f]{40}", str(found.commit)):
        raise Stop("置かれている API の設定を読めません")
    if (settings.get("CYTELLECT_ENVIRONMENT"), settings.get("CYTELLECT_APP_ORIGIN")) != (ENVIRONMENT, origin):
        raise Stop("置かれている API は、このテスト環境のもの（環境の名前と、画面の住所）ではありません。何も変えていません")
    return found


def staging(notes: Notes) -> tuple[str, str, Store, dict[str, str]]:
    """The names, and the values of the API, which have to belong to them."""
    project, bucket, origin = names(notes)
    store = Store(notes)
    api = settings_of(store, "cytellect-api")
    if not api or not settings_of(store, "cytellect-jobs"):
        raise Stop("API かジョブの値が、Secret Manager にありません。先に keys を動かしてください")
    if api.get("CYTELLECT_OBJECT_BUCKET") != bucket:
        raise Stop("Secret Manager の保管先の名前が、このテスト環境のものと違います。何も変えていません")
    return project, origin, store, api


def why_the_database_stopped(began: str) -> None:
    """The line that the job itself has written since then, which holds a code and no value. Without it the reason above stays
    alone: that of an earlier try would lead astray."""
    time.sleep(10)
    try:
        lines = call("gcloud", "logging", "read", 'resource.type="cloud_run_job" AND resource.labels.job_name="cytellect-migrate" AND textPayload:"_failed: "'
                     f' AND timestamp>="{began}"', "--limit=1", "--format=value(textPayload)").splitlines()
    except Stop:
        return
    for line in lines:
        if re.fullmatch(r"cloud_(migrate|check)_failed: [A-Za-z0-9_ ,.:]{1,160}", line):
            print(f"ジョブの記録：{line}", file=sys.stderr)


CALLERS = ("front", "tick")


def place_api(notes: Notes) -> None:
    print("DB の表を用意し、API を Cloud Run に置きます。\n"
          "費用：Cloud Run（Google Cloud）の、ジョブを 2、3 回動かす分と、API が動いた時間の分。無料の枠を超えた分だけかかります。\n"
          "手順 2 の上限は遅れて効き、止まるまでに使った分も請求されます")
    project, origin, _, _ = staging(notes)
    checkout()
    tools()
    signed_in()
    there = service(origin)
    if there:
        print("API は、もう置かれています。置き直さずに、続きだけを行います")
    else:
        alone()
        commit = built()
        print(f"1/4 置く版（{commit[:9]}）を取っています。数分かかります")
        place("fetch", commit, project, origin)
        readable((tree(commit).parent / "api/api.txt").read_text().strip())
        print("2/4 DB の表を用意して、確かめています")
        began = datetime.fromtimestamp(time.time(), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            place("database", commit, project, origin)
        except Stop:
            why_the_database_stopped(began)
            raise
        print("3/4 API を置いています")
        place("api", commit, project, origin)
        there = service(origin)
        if not there:
            raise Stop("置いた API が、まだ見えません。少し待って、もう一度動かしてください")
    print("4/4 API を呼べる相手を 2 つだけにし、API の住所を GitHub に入れます")
    members = {f"serviceAccount:{account(project, name)}" for name in CALLERS}
    where = ("cytellect-api", f"--region={REGION}")
    for member in sorted(members):
        patiently("gcloud", "run", "services", "add-iam-policy-binding", *where, f"--member={member}", "--role=roles/run.invoker")
    rows = said(dict, "gcloud", "run", "services", "get-iam-policy", *where, "--format=json").get("bindings")
    if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("members"), list) for row in rows):
        raise Stop("API を呼べる相手の一覧を読めません")
    if (now := {member for row in rows for member in row["members"]}) != members:
        raise Stop(f"API に、決めた 2 つのほかの相手が {len(now - members)} つあるか、足りません。Google Cloud の画面の Cloud Run の「セキュリティ」で確かめてください")
    call("gh", "secret", "set", "API_ORIGIN", "--repo", REPOSITORY, "--env", PLACE, given=there.address)
    print("API を置きました。次は place-entry です（別の日でもよい）。")


def unclaimed(origin: str) -> None:
    """Nobody else has the address of the screens. Wrangler, when nobody can answer it, takes one over from whoever has it."""
    host = origin.removeprefix("https://")
    try:
        socket.getaddrinfo(host, 443)
    except socket.gaierror as reason:
        if reason.errno in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", socket.EAI_NONAME)):
            return
        raise Stop("画面の住所が空いているかを確かめられません。少し待って、もう一度動かしてください") from None
    try:
        ours = FIRST_SCREEN.encode() in fetched(origin)[1]
    except Stop:
        ours = False
    if not ours:
        raise Stop(f"画面の住所 {origin} は、もう何かが使っています。入口は置いていません。この道具が少し前に置いたばかりなら、10 分待って、もう一度動かしてください。"
                   "そうでなければ、Cloudflare の画面の DNS で、この名前を何が使っているかを確かめてください")


TYPED_SECRETS = {
    "RESEND_API_KEY": ("Resend の API キー", ANY),
    "GOOGLE_LOGIN_CLIENT_ID": ("Google のログインのクライアント ID", r"[!-~]+\.apps\.googleusercontent\.com"),
    "GOOGLE_LOGIN_CLIENT_SECRET": ("Google のログインのクライアント シークレット", ANY)}


def database_of_staging(worker: Worker) -> str:
    """The number of the relay's database, by its name."""
    number = listed("D1 のデータベース", ("name",), *worker.command("d1", "list", "--json"), environment=worker.place).get(RELAY, {}).get("uuid")
    if not isinstance(number, str) or not re.fullmatch(r"[0-9a-f-]{36}", number):
        raise Stop(f"D1 に、{RELAY} という名前のデータベースがありません（手順 11）")
    return number


def place_relay(notes: Notes, store: Store, api: Mapping[str, str], target: str, token: str, there: Service, project: str, origin: str,
                replace: str | None) -> None:
    folder = tree(there.commit) / "services/proposal-worker"
    worker = Worker(folder, target, token, "--name", RELAY)
    has = worker.secrets()
    known = [key["x"] for key in json.loads(api["CYTELLECT_IDENTITY_KEYS"])["keys"]]
    private = signing_key(store, api)
    # Without the signing key nobody can sign in: the relay is not complete, or somebody has emptied it. The version is that of the API.
    if has is None or not ("IDENTITY_SIGNING_KEY" in has or (notes["relay"] in known and fresh_note(notes["relay-at"]))):
        if not private:
            raise Stop("中継サービスに署名の鍵がなく、Secret Manager にも、API の知っている鍵と組になるものがありません（forget の後など）。何も送っていません。"
                       "手順書の「鍵の一覧と交換」の B で、新しい組に替えてください")
        alone()
        # By its name: the number of the database of production would change the tables there.
        number = database_of_staging(Worker(folder, target, token))
        call("gh", "secret", "set", "RELAY_DATABASE_ID", "--repo", REPOSITORY, "--env", PLACE, given=number)  # for the releases, the same one
        values = {"CLOUD_RELAY_DATABASE_ID": number,
                  "CLOUD_RELAY_OWNER_EMAIL": ask_hidden("管理者のメール", EMAIL),
                  "CLOUD_RELAY_MAIL_FROM": ask_hidden("メールの差出人（いまの中継サービスと同じもの）", r".*@.*")}
        notes["relay"], notes["relay-sent"] = None, {}  # Whatever an earlier one had, the one that is placed now may have none.
        try:
            place("relay", there.commit, project, origin, **values, **worker.place)
        finally:
            (folder / "wrangler.generated.json").unlink(missing_ok=True)  # It holds the three values.
        has = worker.secrets()
        if has is None:
            raise Stop(f"置いた中継サービス {RELAY} が見えません。少し待って、もう一度動かしてください")
    sent: dict[str, Any] = notes["relay-sent"] or {}
    has |= {name for name, at in sent.items() if fresh_note(at)}
    # One that is to be replaced is asked for again until Cloudflare has said that it has the new value.
    has -= {name for name in (*(name for name, at in sent.items() if at is None), replace) if name}
    if notes["relay"] in known or not private:
        print("署名の鍵は、中継サービスにあるものをそのまま使います")
    else:
        hand_over(notes, worker, private)
    for name, (words, form) in {"ADMIN_SIGNING_KEY": ("", ""), **TYPED_SECRETS}.items():
        if name in has:
            print(f"{name} は、中継サービスにあるものをそのまま使います")
        else:
            value = ask_hidden(words, form) if words else secrets.token_urlsafe(48)
            if name == replace:  # From now on the list tells nothing: it shows the one from before as well.
                notes["relay-sent"] = {**(notes["relay-sent"] or {}), name: None}
            worker.put(name, value)
            notes["relay-sent"] = {**(notes["relay-sent"] or {}), name: time.time()}


def takes_nothing(worker: Worker, host: str) -> None:
    """Asks Cloudflare, as Wrangler does before it gives a Worker an address, what would have to give way. Nothing changes by that.
    Wrangler itself, where nobody can answer it, or where this question fails, goes on and takes the address."""
    account_of, token = f"{CLOUDFLARE_API}/accounts/{worker.place['CLOUDFLARE_ACCOUNT_ID']}/workers", worker.place["CLOUDFLARE_API_TOKEN"]
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    status, answer = fetched(f"{account_of}/scripts/{ENTRY}/domains/changeset?replace_state=true", headers, json.dumps([{"hostname": host}]).encode())
    taken: bool | None = None
    try:
        if status == 200:
            found = json.loads(answer)["result"]
            taken = len(found["conflicting"]) > 0 if isinstance(found["conflicting"], list) else None
            for row in found["updated"] if isinstance(found["updated"], list) else [{}]:
                if row["modified"] and taken is False:  # It can be that of this very Worker, from an earlier try.
                    status, answer = fetched(f"{account_of}/domains/records/{quote(row['id'], safe='')}", headers)
                    service_there = json.loads(answer)["result"]["service"] if status == 200 else None
                    taken = service_there != ENTRY if isinstance(service_there, str) and service_there else None
                    if taken is not False:
                        break
    except (ValueError, KeyError, TypeError):
        taken = None
    if taken is None:
        raise Stop(f"画面の住所をほかが使っていないかを、Cloudflare に確かめられません（{status}）。住所は付けていません。"
                   "トークンに、このドメインの Workers の編集があるかを確かめて、もう一度動かしてください")
    if taken:
        raise Stop(f"Cloudflare に、{host} の DNS の記録か、この住所を使う別の Worker があります。住所は付けていません。"
                   "Cloudflare の画面の DNS で、何に使っているかを確かめ、要らないものだと分かったら消してから、もう一度動かしてください")


def front_keys(front: str) -> dict[str, float]:
    """The keys of the service account of the entry that people made, by their numbers, with the time at which each was made."""
    rows = listed("サービスアカウントの鍵", ("name",), "gcloud", "iam", "service-accounts", "keys", "list", f"--iam-account={front}", "--managed-by=user", "--format=json")
    try:
        return {number: datetime.fromisoformat(row["validAfterTime"]).timestamp() for number, row in rows.items()}
    except (KeyError, TypeError, ValueError):
        raise Stop("サービスアカウントの鍵の一覧を読めません") from None


def entry_key(notes: Notes, entry: Worker, shown: bool, project: str, fresh: bool) -> None:
    """The entry gets a key of its service account. In the notes stands the one that was sent last: its number, when, and whether
    Cloudflare has said that it arrived (`known`). `shown`: whether the entry names such a secret, which may be old, and tells no key
    from another."""
    front, noted = account(project, "front"), notes["front"]
    there = front_keys(front)
    settled = not noted or abs(time.time() - noted["at"]) >= ON_THE_WAY  # What was sent has arrived by now, or never will.
    why = ""
    if fresh:
        why = "入口の鍵を、新しいものに替えます"
    elif not noted:
        why = "" if shown else "入口の鍵を作って渡します"
    elif not noted["known"]:
        why = "前に送った鍵が入口に届いたか、分かりません。新しい鍵を作って渡し、入れ替えます"
    elif settled and not shown:
        why = "入口に、前に渡した鍵が見えません。新しい鍵を作って渡します"
    elif settled and noted["key"] not in there:
        why = "入口が使っている鍵が、Google にありません（消されています）。入口は API を呼べないので、新しい鍵に替えます"
    if why:
        young = [number for number, made in there.items() if time.time() - made < ON_THE_WAY and number != (noted or {}).get("key")]
        if not settled or young:  # One that arrived later would take the place of the new one.
            raise Stop(f"少し前に作ったか送った入口の鍵が、まだ届くかもしれません。何も変えていません。{ON_THE_WAY // 60} 分たってから、もう一度動かしてください")
        alone()
        print(why)
        with tempfile.TemporaryDirectory(dir=MEMORY) as memory:
            call("gcloud", "iam", "service-accounts", "keys", "create", f"{memory}/front.json", f"--iam-account={front}")
            text = Path(f"{memory}/front.json").read_text()
        try:
            number = json.loads(text)["private_key_id"]
        except (ValueError, KeyError, TypeError):
            number = None
        if not isinstance(number, str) or not number:
            raise Stop("作った鍵の番号を読めません。入口には送っていません")
        notes["front"] = {"key": number, "at": time.time(), "known": False}  # Before it is sent.
        entry.put(ENTRY_KEY, text)
        notes["front"] = noted = {"key": number, "at": time.time(), "known": True}
        there = front_keys(front)
    elif not noted:
        print("入口には、もう鍵があります。どの鍵かの控えは、この端末にありません。どれが使われていないかは言えないので、Google の鍵は消さないでください。\n"
              "控えを作り直すなら、place-entry --new-entry-key で新しい鍵に替えます。前の鍵は、その後で消せます")
        return
    others = {number: made for number, made in there.items() if number != noted["key"]}
    if noted["key"] not in there:
        print("Google の鍵の一覧に、いまの鍵がまだ出ていません。10 分ほど後に place-entry をもう一度動かすと、使っていない鍵があれば表示します")
        return
    unused = [number for number, made in others.items() if made < there[noted["key"]]]
    if unused:
        print(f"入口が使っていない鍵が {len(unused)} つ、Google に残っています（入口の鍵は、これより後に作ったもの）。次で消せます：",
              *(f"  gcloud iam service-accounts keys delete {number} --iam-account={front} --project={project}" for number in unused), sep="\n")
    if left := sorted(others.keys() - set(unused)):
        print("入口の鍵と同じ時か後に作られた、この道具の知らない鍵があります。使われているかは分かりません。消す前に、だれが作ったかを確かめてください：",
              *(f"  {number}" for number in left), sep="\n")


def place_entry(notes: Notes, fresh: bool, replace: str | None) -> None:
    token = cloudflare_environment()
    print("中継サービス（ログイン）と入口（画面の住所）を、Cloudflare に置きます。\n"
          "費用：Cloudflare の Workers と D1。契約の中の回数と量に数えられます。AI と GPU の上限は 0 のままなので、AI と Modal の費用は出ません")
    project, origin, store, api = staging(notes)
    checkout()
    tools()
    signed_in()
    there = service(origin)
    if not there:
        raise Stop("API が、まだ置かれていません。先に place-api を動かしてください")
    target = target_account(api)
    print("1/3 置く版を取っています")
    place("fetch", there.commit, project, origin)
    place("front-settings", there.commit, project, origin)
    folder = tree(there.commit) / "services/app-worker"
    if f'name = "{ENTRY}"' not in (folder / "wrangler.toml").read_text().splitlines():
        raise Stop("入口の設定が、テスト環境のものではありません。何も送っていません")
    token = token or ask_hidden("Cloudflare の反映用の API トークン（手順 12）", ANY)
    print("2/3 中継サービス")
    place_relay(notes, store, api, target, token, there, project, origin, replace)
    print("3/3 入口")
    entry = Worker(folder, target, token)
    has, host = entry.secrets(), origin.removeprefix("https://")
    if has is None or not (ENTRY_KEY in has or notes["entry"] == origin):  # Before its first key nobody reached the API through it.
        alone()
        unclaimed(origin)
        if notes["front"]:
            notes["front"] = {**notes["front"], "known": False}  # Whatever an earlier entry had, the one that is placed now has none.
        (folder / "dist").mkdir(exist_ok=True)
        (folder / "dist/index.html").write_text(f"{FIRST_SCREEN}\n")
        deploy = entry.command("deploy", "--var", f"API_ORIGIN:{there.address}")
        call(*deploy, environment=entry.place)  # Nobody can reach it yet, and Cloudflare can be asked about its address.
        takes_nothing(entry, host)
        call(*deploy, "--domain", host, environment=entry.place)
        notes["entry"] = origin
    else:
        print("入口は、もう置かれています。置き直していません")
    entry_key(notes, entry, ENTRY_KEY in (has or ()), project, fresh)
    print("中継サービスと入口を置きました。次は person で、使う人を登録します（21 の前に。別の日でもよい）。画面は、release（21）まで準備中と表示します。")


# Everybody and every laboratory of staging. No value stands in the command; of an address only `shortened` is shown.
PEOPLE = "SELECT u.email, u.state, m.lab_id, m.role, m.joined_at FROM users u LEFT JOIN lab_members m ON m.user_id = u.id AND m.removed_at IS NULL"
LABORATORIES = "SELECT id, name, state FROM labs"


ROLES = {"owner": "代表", "admin": "管理者", "member": "メンバー"}
JAPAN = timezone(timedelta(hours=9))


class Registered(NamedTuple):
    people: dict[str, dict[str, Any]]
    labs: dict[str, dict[str, Any]]

    def who(self, email: str) -> dict[str, Any] | None:
        """The row of D1. What is shown of a person comes from there, never from what has been typed hidden."""
        return next((one for one in self.people.values() if one["email"] == email), None)


def registered(worker: Worker) -> Registered:
    answers = said(list, *worker.command("d1", "execute", RELAY, "--remote", "--json", "--command", f"{PEOPLE}; {LABORATORIES}"), environment=worker.place)
    try:
        people, labs = (answer["results"] for answer in answers if answer["success"] is True)
        found = Registered({row["email"]: {name: row[name] for name in ("email", "state", "lab_id", "role", "joined_at")} for row in people},
                           {row["id"]: {name: row[name] for name in ("name", "state")} for row in labs})
        inside = [one for one in found.people.values() if one["lab_id"]]
        if len(found.people) != len(people) or any(one["lab_id"] not in found.labs or one["role"] not in ROLES or not 0 <= one["joined_at"] < 2.5e14 for one in inside):
            raise ValueError
        return found
    except (KeyError, TypeError, ValueError):
        raise Stop("ログインの記録（D1）の答えを読めません") from None


# What `plainName` of the relay takes out, first and last: spaces as JavaScript knows them, then what Unicode calls Default_Ignorable_Code_Point.
UNSEEN = dict.fromkeys(number for first, last in (
    (0x9, 0xD), (0x20, 0x20), (0xA0, 0xA0), (0x1680, 0x1680), (0x2000, 0x200A), (0x2028, 0x2029), (0x202F, 0x202F), (0x205F, 0x205F), (0x3000, 0x3000),
    (0xAD, 0xAD), (0x34F, 0x34F), (0x61C, 0x61C), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
    (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
) for number in range(first, last + 1))


def plain_name(name: str) -> str:
    """How names of laboratories are compared: `plainName` of the relay."""
    return unicodedata.normalize("NFKC", name).translate(UNSEEN).lower()


def lab_name(given: str) -> str:
    """One that the relay takes too (`labName`): a line of at most 80 characters with a letter or a digit, and no address."""
    if (len(given) > 80 or not any(unicodedata.category(char)[0] in "LN" for char in plain_name(given)) or re.search(r"://|www\.", given, re.I)
            or any(unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") for char in given)):
        raise Stop("研究室の名前の形が違います（80 文字まで。1 行）")
    return given


def joinable(labs: Mapping[str, Mapping[str, Any]], name: str) -> bool:
    """Whether `person` takes somebody into the laboratory of that name that is there: the only one, and not closed."""
    return [lab["state"] for lab in labs.values() if plain_name(lab["name"]) == plain_name(name)] == ["active"]


def shown(text: str) -> str:
    """What D1 holds, for the terminal: no sign that could move the cursor or turn the line around."""
    return "".join("?" if unicodedata.category(char)[0] == "C" or char in "\u2028\u2029" else char for char in text)


def shortened(email: str) -> str:
    return shown(f"{email[:1]}***@{email.rpartition('@')[2]}")


def filled(statement: str, values: Mapping[str, str | int]) -> str:
    """The SQL with its values: text between quotes, in which a quote stands twice."""
    def literal(name: re.Match[str]) -> str:
        value = values[name[1]]
        return str(value) if isinstance(value, int) else "'" + value.replace("'", "''") + "'"

    lines = (line for line in statement.splitlines() if not line.startswith("--"))
    return re.sub(r":([a-z]+)\b", literal, "\n".join(lines)) + "\n"


def import_rows(worker: Worker, values: Mapping[str, str | int], *names: str) -> Stop | None:
    """Sends files of services/proposal-worker/scripts with their values, as one: all of it or nothing. What is read afterwards decides,
    not the answer; that the command failed is returned, without any address."""
    statement = "".join(filled((ROOT / "services/proposal-worker/scripts" / name).read_text(encoding="utf-8"), values) for name in names)
    with tempfile.TemporaryDirectory(dir=MEMORY) as memory:
        path = Path(memory) / "person.sql"
        path.write_text(statement, encoding="utf-8")
        try:
            call(*worker.command("d1", "execute", RELAY, "--remote", "--yes", "--file", str(path)), environment=worker.place)
        except Stop as reason:
            return Stop(re.sub(r"[^\s\"'`]+@[^\s\"'`]+", "…", str(reason)))
    return None


def sign_ins(notes: Notes) -> tuple[Worker, str]:
    """The relay of staging, in whose database stands who may sign in, and the address of the screens. Everything has to be that of
    staging before the database is asked at all."""
    token = cloudflare_environment()
    project, origin, _, api = staging(notes)
    checkout()
    tools()
    signed_in()
    there = service(origin)
    if not there:
        raise Stop("API が、まだ置かれていません。先に place-api と place-entry を動かしてください")
    target = target_account(api)
    place("fetch", there.commit, project, origin)
    folder, token = tree(there.commit) / "services/proposal-worker", token or ask_hidden("Cloudflare の反映用の API トークン（手順 12）", ANY)
    worker = Worker(folder, target, token)
    database_of_staging(worker)  # Wrangler finds it by the same name.
    if Worker(folder, target, token, "--name", RELAY).secrets() is None:
        raise Stop("中継サービスが、まだ置かれていません。先に place-entry を動かしてください")
    return worker, origin


COSTS_OF_D1 = ("費用：Cloudflare の D1 の、数行の読み書きだけ。契約の中の回数に数えられます。\n"
               "D1 がファイルを取り込む数秒の間は、テスト環境のログインの記録が答えられず、使っている人の依頼が失敗することがあります")


def person(notes: Notes, remove: bool) -> None:
    print("テスト環境の研究室から、登録した人を外します。その人が開いている画面は、5 分までに使えなくなります。" if remove else
          "Google のアカウントのメールアドレスを、テスト環境の研究室に登録します。登録した人だけが、Web アプリにログインできます。", COSTS_OF_D1, sep="\n")
    worker, _ = sign_ins(notes)
    before = registered(worker)
    if remove:
        take_out(worker, before)
        return
    email = ask_hidden("ログインに使う Google のアカウントのメールアドレス（Google の画面に出るとおり。点 . も）", EMAIL).lower()
    if ask_hidden("確かめのため、同じメールアドレスをもう一度", EMAIL).lower() != email:
        raise Stop("2 回のメールアドレスが違います。何も登録していません")
    if len(email) > 254:
        raise Stop("メールアドレスが長すぎます。何も登録していません")
    name = lab_name(line("研究室の名前（Enter だけなら「検証」）: ") or "検証")
    if email == CHECK_EMAIL or plain_name(name) == plain_name(CHECK_LAB):
        raise Stop(f"確認用の利用者と、研究室「{CHECK_LAB}」は、check-person だけが使います。何も変えていません。別の名前にしてください")
    known = before.who(email)
    if known and known["state"] == "revoked":
        raise Stop("この人の利用は、前に止められています。この道具では戻しません。何も変えていません")
    if known and known["lab_id"]:
        lab = before.labs[known["lab_id"]]
        if lab["state"] != "active":
            raise Stop(f"この人は、閉じられた研究室「{shown(lab['name'])}」に入っています。何も変えていません")
        if plain_name(lab["name"]) != plain_name(name):
            raise Stop(f"この人は、もう研究室「{shown(lab['name'])}」に入っています。研究室は移していません")
        print(f"この人は、もう研究室「{shown(lab['name'])}」に入っています（{ROLES[known['role']]}、{shortened(known['email'])}）。何も変えていません。")
        return
    same = [number for number, lab in before.labs.items() if plain_name(lab["name"]) == plain_name(name)]
    if same and not joinable(before.labs, name):
        raise Stop(f"研究室「{name}」が 2 つ以上あるか、閉じられています。どれか決められないので、何も登録していません。別の名前にしてください")
    checked = before.who(CHECK_EMAIL)
    if checked and checked["lab_id"] in same:  # Its laboratory under another name: whoever gets in there is seen by the check person.
        raise Stop(f"研究室「{shown(before.labs[same[0]]['name'])}」には、確認用の利用者が入っています。何も変えていません。別の名前にしてください")
    number = same[0] if same else str(uuid.uuid4())
    failed = import_rows(worker, {"email": email, "name": name, "lab": number, "now": int(time.time() * 1000)}, "join-lab.sql")
    after = registered(worker)
    now = after.who(email)
    if not now or not now["lab_id"]:
        raise failed or Stop("登録したものが見えません。少し待って、もう一度動かしてください")
    lab = after.labs[now["lab_id"]]
    if now["state"] == "revoked" or lab["state"] != "active" or plain_name(lab["name"]) != plain_name(name):
        raise Stop(f"この人は、いま研究室「{shown(lab['name'])}」にいますが、頼まれた登録ではありません。もう一度動かして確かめてください")
    print(f"{shortened(now['email'])} を、研究室「{shown(lab['name'])}」に登録しました（{ROLES[now['role']]}）。release（21）が終わると、このアカウントでログインできます。\n"
          "違う人を登録した時は、person --remove で外してから、登録し直してください。")


def told_apart(emails: list[str]) -> dict[str, str]:
    """Each address, shortened. Where two look the same then, the letters at the first places in which they differ stand beside them."""
    marks: dict[str, str] = {}
    for short in {shortened(email) for email in emails}:
        alike = [email for email in emails if shortened(email) == short]
        places: list[int] = []

        def letters(email: str, places: list[int] = places) -> list[str]:
            before = email.rpartition("@")[0]
            return [before[place:place + 1] for place in places]

        for number, one in enumerate(alike):
            for other in alike[:number]:
                if letters(one) == letters(other):
                    places.append(next(place for place in range(len(one)) if one[place:place + 1] != other[place:place + 1]))
        for email in alike:
            said = "、".join(f"{place + 1} 文字目は {shown(letter) or 'なし'}" for place, letter in zip(places, letters(email), strict=True))
            marks[email] = short + (f"（@ の前の {said}）" if said else "")
    return marks


def take_out(worker: Worker, before: Registered) -> None:
    inside = sorted(((email, one) for email, one in before.people.items() if one["lab_id"]), key=lambda pair: (pair[1]["joined_at"], pair[0]))
    if not inside:
        print("テスト環境の研究室には、だれも入っていません。何も変えていません。")
        return
    marks = told_apart([email for email, _ in inside])
    print("研究室に入っている人（登録した順。時刻は日本時間。アドレスは縮めています）：")
    for number, (email, one) in enumerate(inside, 1):
        print(f"  {number}. 研究室「{shown(before.labs[one['lab_id']]['name'])}」 {ROLES[one['role']]} "
              f"{datetime.fromtimestamp(one['joined_at'] / 1000, JAPAN):%Y-%m-%d %H:%M:%S} {marks[email]}")
    given = unicodedata.normalize("NFKC", line("外す人の番号（Enter だけなら、何も変えません）: "))
    if not given:
        print("何も変えていません。")
        return
    chosen = dict(zip(map(str, range(1, len(inside) + 1)), inside, strict=True)).get(given)
    if not chosen:
        raise Stop("その番号の人はいません。何も変えていません")
    # The person and the membership of the list that was shown, whatever has changed since.
    email, known = chosen
    lab = known["lab_id"]
    failed = import_rows(worker, {"email": email, "lab": lab, "joined": known["joined_at"], "now": int(time.time() * 1000)}, "leave-lab.sql")
    after = registered(worker)
    now = after.who(email)
    if now and (now["lab_id"], now["joined_at"]) == (lab, known["joined_at"]):
        raise failed or Stop("その人が、まだ研究室に入っています。もう一度動かしてください")
    if now and now["lab_id"]:
        raise Stop(f"選んだ登録はもうありませんが、{marks[email]} は、その間に登録し直されていて、いまも研究室に入っています。もう一度動かして確かめてください")
    name = after.labs[lab]["name"] if lab in after.labs else before.labs[lab]["name"]
    print(f"{marks[email]} を、研究室「{shown(name)}」から外しました。もうログインできません。")
    left = [one["role"] for one in after.people.values() if one["lab_id"] == lab]
    if "owner" in left:
        return
    if plain_name(name) == plain_name(CHECK_LAB):
        print("この名前の研究室は、確認用の利用者だけのものです。person では、だれも登録できません。")
    elif not joinable(after.labs, name):
        print("この研究室は閉じられているか、同じ名前の研究室がほかにもあるので、person ではもう登録できません。\n"
              "次の人は、person で別の名前の研究室に登録してください。その研究室の最初の人が、代表になります。")
    elif left:
        print(f"研究室には、代表でない人が {len(left)} 人残っています。代表にするには、その人も外してから、最初に登録し直してください。")
    else:
        print("研究室は残っています。次に、person で同じ名前の研究室に登録した人が、代表になります。")


# The person of W23 with whom the development assistant enters staging, instead of anybody's own session. No address under `.invalid` can
# ever exist (RFC 2606): nobody can have a Google account with it, and no mail arrives.
CHECK_EMAIL, CHECK_LAB = "check-a@cytellect.invalid", "確認用 A"
CHECK_SESSIONS = f"SELECT s.hash FROM web_sessions s JOIN users u ON u.id = s.user_id WHERE u.email = '{CHECK_EMAIL}' AND s.revoked_at IS NULL"
# A laboratory in which anybody else has ever been holds their analyses, also when they have left: these stay with its number.
CHECK_OTHERS = f"SELECT DISTINCT m.lab_id FROM lab_members m JOIN users u ON u.id = m.user_id WHERE u.email <> '{CHECK_EMAIL}'"
SESSION_MS = 90 * 24 * 60 * 60 * 1000  # `deviceTtl` of the relay, which counts it anew from each use


def column(worker: Worker, statement: str, name: str) -> list[str]:
    """What stands under this name in the rows that D1 answers."""
    answers = said(list, *worker.command("d1", "execute", RELAY, "--remote", "--json", "--command", statement), environment=worker.place)
    try:
        [answer] = answers
        if answer["success"] is not True:
            raise ValueError
        return [str(row[name]) for row in answer["results"]]
    except (KeyError, TypeError, ValueError):
        raise Stop("ログインの記録（D1）の答えを読めません") from None


def imported(worker: Worker, values: Mapping[str, str | int], names: tuple[str, ...], live: list[str], unsure: str) -> None:
    """Sends the files, after which the check person has these sessions and no other. Whatever fails from here on may have changed
    something, and says so with `unsure`."""
    try:
        failed = import_rows(worker, values, *names)
        if column(worker, CHECK_SESSIONS, "hash") != live:
            raise failed or Stop("ログインの記録（D1）が、頼んだとおりになっていません")
    except (Stop, KeyboardInterrupt) as reason:
        raise Stop(f"{str(reason) or '中止しました'}。{unsure}もう一度動かしてください") from None


def check_person(notes: Notes, revoke: bool) -> None:
    if not revoke and not sys.stdout.isatty():
        raise Stop("値を表示するので、check-person は端末で動かしてください。出力をファイルやほかの命令に渡すと、値がそこに残ります。何も変えていません")
    if revoke:
        print("確認用の利用者のセッションを、すべて終わらせます。", COSTS_OF_D1, sep="\n")
    else:
        print(f"Claude がテスト環境に入るための、確認用の利用者のセッションを作ります。入れるのは、研究室「{CHECK_LAB}」だけです。\n"
              "前に作ったセッションがあれば、5 分までに使えなくなります。", COSTS_OF_D1,
              "この登録だけの料金は出ません。この利用者で画像を取り込み、解析すると、別に、Modal の計算の時間に応じた料金がかかります。\n"
              "取り込みと解析は、見積もりを示して、その都度オーナーの許可を得てから行います", sep="\n")
    worker, origin = sign_ins(notes)
    now = int(time.time() * 1000)
    if revoke:
        if not column(worker, CHECK_SESSIONS, "hash"):
            print("生きているセッションはありません。何も変えていません。")
            return
        imported(worker, {"email": CHECK_EMAIL, "now": now}, ("end-sessions.sql",), [], "セッションが終わったことは、確かめられていません。")
        until = datetime.fromtimestamp(time.time() + 300, JAPAN)  # A statement of the relay lasts that long (STATEMENT_SECONDS).
        print(f"確認用の利用者のセッションを、すべて終わらせました。開いている画面も、日本時間 {until:%H:%M:%S} まで（5 分以内）に使えなくなります。\n"
              "それまでに渡した画像の住所は、渡してから 15 分で切れます。\n"
              f"利用者と研究室「{CHECK_LAB}」、その解析は残っています。check-person を動かすと、同じ研究室にまた入れます。\n"
              "Claude の環境の Network secrets に登録した値は、もう何も開きません。消してください。")
        return
    before = registered(worker)
    known = before.who(CHECK_EMAIL)
    same = [number for number, lab in before.labs.items() if plain_name(lab["name"]) == plain_name(CHECK_LAB)]
    if known and known["state"] == "revoked":
        raise Stop("確認用の利用者の利用は、前に止められています。この道具では戻しません。何も変えていません")
    if same and not joinable(before.labs, CHECK_LAB):
        raise Stop(f"研究室「{CHECK_LAB}」が 2 つ以上あるか、閉じられています。何も変えていません")
    if known and known["lab_id"] and known["lab_id"] not in same:
        raise Stop(f"確認用の利用者が、ほかの研究室「{shown(before.labs[known['lab_id']]['name'])}」に入っています。"
                   "person --remove で外してから、もう一度動かしてください。何も変えていません")
    if set(same) & set(column(worker, CHECK_OTHERS, "lab_id")):
        raise Stop(f"研究室「{CHECK_LAB}」は、ほかの人が使ったことがあるので、使いません。その人の解析が残っているためです。何も変えていません。"
                   "その研究室の名前を変えると、新しい研究室を作れます（手順書の 21 の後）")
    value = secrets.token_urlsafe(32)  # as `token` of the relay makes it. It goes nowhere but to the terminal; D1 gets the hash.
    digest = hashlib.sha256(value.encode()).hexdigest()
    imported(worker, {"email": CHECK_EMAIL, "name": CHECK_LAB, "lab": same[0] if same else str(uuid.uuid4()), "hash": digest, "now": now,
                      "expires": now + SESSION_MS}, ("join-lab.sql", "end-sessions.sql", "add-session.sql"), [digest], "前の値は、もう使えないことがあります。")
    print("確認用の利用者のセッションを作りました。値を表示するのは、この 1 回だけです。\n"
          "Claude の環境の設定を開き、Network secrets に、次のとおり登録してください。チャット、ファイル、GitHub には書かないでください。\n"
          f"  接続先（ホスト）: {origin.removeprefix('https://')}\n"
          "  ヘッダー: Cookie\n"
          "  接頭辞: なし（空のまま）\n"
          f"  値: __Host-cytellect-session={value}\n"
          "登録したら、clear で、この画面から値を消してください。値をなくした時は、もう一度 check-person を動かします。\n"
          "登録している間、その Claude の環境のすべてのセッションが、テスト環境ではこの利用者として動きます。見るだけでなく、解析を作ることも消すこともできます。\n"
          "終わらせる時は、check-person --revoke を動かしてください。")


def tick(notes: Notes) -> None:
    print("10 分ごとに API を呼ぶ定期処理を作ります。\n"
          "費用：Cloud Scheduler（Google Cloud）の 1 件。無料なのは、請求先ごとに月 3 件まで（止めただけのものも数えます）。\n"
          "呼ばれた API が動く分は、Cloud Run の費用に入ります。手順 2 の上限は遅れて効き、止まるまでに使った分も請求されます")
    project, origin, _, _ = staging(notes)
    checkout()
    there = service(origin)
    if not there:
        raise Stop("API が、まだ置かれていません。先に place-api を動かしてください")
    caller = account(project, "tick")
    jobs = listed("定期処理", ("name",), "gcloud", "scheduler", "jobs", "list", f"--location={REGION}", "--format=json")
    call("gcloud", "scheduler", "jobs", "update" if "cytellect-tick" in jobs else "create", "http", "cytellect-tick", f"--location={REGION}",
         f"--schedule={SCHEDULE}", "--time-zone=Asia/Tokyo", f"--uri={there.address}/v1/internal/maintenance/tick", "--http-method=POST",
         "--attempt-deadline=120s", "--max-retry-attempts=1", f"--oidc-service-account-email={caller}", f"--oidc-token-audience={there.address}")
    now = said(dict, "gcloud", "scheduler", "jobs", "describe", "cytellect-tick", f"--location={REGION}", "--format=json")
    print("定期処理 cytellect-tick は動いています。" if now.get("state") == "ENABLED" else
          f"定期処理 cytellect-tick はありますが、止まっています。動かすなら、gcloud scheduler jobs resume cytellect-tick --location={REGION} --project={project}")
    tools()
    print(f"テスト環境の用意は、これで最後です。この端末から GitHub を使わないなら、{shutil.which('gh') or 'gh'} auth logout --hostname github.com で出てください。")


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepares the staging environment of the Web service.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("google", "modal", "github", "show", "place-api", "tick"):
        commands.add_parser(name)
    entry = commands.add_parser("place-entry")
    entry.add_argument("--new-entry-key", action="store_true", help="Replaces the key with which the entry calls the API")
    entry.add_argument("--replace", choices=TYPED_SECRETS, help="Asks again for this secret of the relay, one that was mistyped for instance")
    commands.add_parser("person").add_argument("--remove", action="store_true", help="Takes a person out of the laboratory")
    commands.add_parser("check-person").add_argument("--revoke", action="store_true", help="Ends the sessions of the test-only person")
    commands.add_parser("release").add_argument("--stop", action="store_true", help="Merges are no longer placed")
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
        elif given.command == "place-entry":
            place_entry(notes, given.new_entry_key, given.replace)
        elif given.command == "person":
            person(notes, given.remove)
        elif given.command == "check-person":
            check_person(notes, given.revoke)
        elif given.command == "release":
            release(notes, given.stop)
        elif given.command == "relay":
            relay(notes, given.folder)
        elif given.command == "forget":
            forget(notes, given.sign_in_works)
        else:
            {"google": google, "modal": modal, "github": github, "show": show, "place-api": place_api, "tick": tick}[given.command](notes)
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
