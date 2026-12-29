#!/usr/bin/env python3
"""Helps the owner to prepare the staging environment of the Web service (docs/drafts/cloud-migration/runbooks.md §1).

It runs in Google's Cloud Shell and needs this one file, Python and the makers' own tools:

    python3 cloud_setup.py google                       service accounts, the way in from GitHub, the logs
    python3 cloud_setup.py modal                        the environment at Modal
    python3 cloud_setup.py keys                         makes the keys; puts the values of the API and of the jobs into Secret Manager
    python3 cloud_setup.py github                       the environment cloud-staging at GitHub with its secrets and variables
    python3 cloud_setup.py show                         the names of what is there, no value
    python3 cloud_setup.py relay                        hands the signing key to the relay (in services/proposal-worker)
    python3 cloud_setup.py forget --sign-in-works       removes the signing key from Secret Manager, after that

Every command may be repeated. Two rules hold everywhere:
- What cannot be read is not taken for empty: a tool that fails, or answers in another form, ends the command.
- Nothing is destroyed before its successor has been read back by its own version number. Only that read is up to date at once at
  Secret Manager; lists and `latest` can be hours old (https://docs.cloud.google.com/secret-manager/docs/consistency).
No value is printed, stands in a command line or is written to the disk.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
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


class Stop(Exception):
    """Ends the command. The text is for the person who runs it and never holds a value."""


def call(*command: str, given: str | None = None, environment: Mapping[str, str] | None = None) -> str:
    """What a tool prints. If it fails, everything ends here, with its own last words."""
    try:
        done = subprocess.run(command, input=given, text=True, capture_output=True, env={**os.environ, **(environment or {})}, check=False)
    except FileNotFoundError:
        raise Stop(f"{command[0]} がありません") from None
    if done.returncode:
        words = (done.stderr.strip() or "理由は表示されませんでした").splitlines()[-1]
        raise Stop(f"{' '.join(command[:4])} が失敗しました：{words}")
    return done.stdout


def listed(*command: str) -> list[dict[str, Any]]:
    """A list that a tool gives as JSON. An empty answer is no empty list."""
    try:
        rows = json.loads(call(*command))
    except json.JSONDecodeError:
        rows = None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise Stop(f"{' '.join(command[:4])} の答えを読めません")
    return rows


def patiently(*command: str) -> str:
    """A new account of Google is not known everywhere at once."""
    for seconds in (5, 10, 20, 40):
        try:
            return call(*command)
        except Stop as reason:
            if "does not exist" not in str(reason):
                raise
            time.sleep(seconds)
    return call(*command)


def last(name: str) -> str:
    return name.rsplit("/", 1)[-1]


class Notes:
    """What this command has to remember until the next one, in the home folder of Cloud Shell: names, version numbers and which
    signing key the relay has. No secret is in it."""

    def __init__(self) -> None:
        self.path = Path.home() / ".cytellect-staging.json"
        try:
            self.said: dict[str, Any] = json.loads(self.path.read_text()) if self.path.exists() else {}
        except ValueError:
            raise Stop(f"{self.path} を読めません") from None

    def __getitem__(self, name: str) -> Any:
        return self.said.get(name)

    def __setitem__(self, name: str, value: Any) -> None:
        self.said[name] = value
        beside = self.path.with_suffix(".new")
        beside.write_text(json.dumps(self.said))
        beside.replace(self.path)


def ask(words: str, form: str, before: str = "", hide: bool = False) -> str:
    """A value that the person gives. `before`: what is there already stays when nothing is typed."""
    hints = (["貼り付けても表示されません"] if hide else []) + (["いまの値のままなら Enter だけ"] if before else [])
    line = f"{words}{'（' + '。'.join(hints) + '）' if hints else ''}: "
    value = (getpass.getpass(line) if hide else input(line)).strip() or before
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


class Store:
    """The values at Secret Manager: for every name one version, the newest."""

    def __init__(self, notes: Notes) -> None:
        self.notes = notes
        self.there = {last(row["name"]) for row in listed("gcloud", "secrets", "list", "--format=json")}

    def _numbers(self, name: str) -> list[int]:
        """The versions that a list shows and that are not destroyed. It can be old: it never decides that something is gone."""
        rows = listed("gcloud", "secrets", "versions", "list", name, "--format=json")
        if not all(last(str(row.get("name"))).isdigit() and row.get("state") for row in rows):
            raise Stop(f"{name} の版の一覧を読めません")
        return sorted(int(last(row["name"])) for row in rows if row["state"] != "DESTROYED")

    def _known(self, name: str) -> int:
        return int((self.notes["versions"] or {}).get(name, 0))

    def newest(self, name: str) -> int:
        """Its number, or 0 if it certainly has none: a list was read, is empty, and this computer has put none there."""
        known = self._known(name)
        if name not in self.there:
            if known:
                raise Stop(f"{name} は前に置いた記録がありますが、一覧に見えません。反映に時間がかかることがあります。後でもう一度動かしてください")
            return 0
        return max([known, *self._numbers(name)])

    def read(self, name: str) -> str | None:
        number = self.newest(name)
        return self._version(name, number) if number else None

    def _version(self, name: str, number: int) -> str:
        return call("gcloud", "secrets", "versions", "access", str(number), f"--secret={name}")

    def write(self, name: str, text: str) -> None:
        """Puts it there, reads it back by its number, and only then destroys what is older."""
        number = self.newest(name)
        if not number or self._version(name, number) != text:
            if name not in self.there:
                call("gcloud", "secrets", "create", name, "--replication-policy=user-managed", f"--locations={REGION}")
                self.there.add(name)
            said = last(call("gcloud", "secrets", "versions", "add", name, "--data-file=-", "--format=value(name)", given=text).strip())
            if not said.isdigit() or int(said) <= number:
                raise Stop(f"{name} の新しい版の番号を確かめられません。前の版は消していません")
            number = int(said)
        self.notes["versions"] = {**(self.notes["versions"] or {}), name: number}  # first of all: no list may show it for hours
        if self._version(name, number) != text:
            raise Stop(f"{name} の版 {number} を読み戻した中身が違います。前の版は消していません")
        for older in self._numbers(name):
            if older < number:
                call("gcloud", "secrets", "versions", "destroy", str(older), f"--secret={name}", "--quiet")

    def delete(self, name: str) -> None:
        call("gcloud", "secrets", "delete", name, "--quiet")
        self.notes["versions"] = {other: number for other, number in (self.notes["versions"] or {}).items() if other != name}
        self.there.discard(name)


def google(notes: Notes) -> None:
    project, _, _ = names(notes)
    about = json.loads(call("gcloud", "projects", "describe", project, "--format=json"))
    if json.loads(call("gcloud", "billing", "projects", "describe", project, "--format=json")).get("billingEnabled") is not True:
        raise Stop("請求先がつながっていません（手順 1）")
    print("1/5 使う機能を有効にします")
    call("gcloud", "services", "enable", *(f"{name}.googleapis.com" for name in SERVICES))
    print("2/5 サービスアカウントを作ります")
    there = {row.get("email") for row in listed("gcloud", "iam", "service-accounts", "list", "--format=json")}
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
    pool, number = ("--location=global", "--workload-identity-pool=github"), about["projectNumber"]
    if "github" not in {last(row["name"]) for row in listed("gcloud", "iam", "workload-identity-pools", "list", pool[0], "--format=json")}:
        call("gcloud", "iam", "workload-identity-pools", "create", "github", pool[0])
    condition = (f"assertion.repository_id == '{repository_number()}' && assertion.ref == 'refs/heads/main' "
                 f"&& assertion.environment == '{PLACE}'")
    providers = {last(row["name"]): row for row in listed("gcloud", "iam", "workload-identity-pools", "providers", "list", *pool, "--format=json")}
    if "cytellect" not in providers:
        call("gcloud", "iam", "workload-identity-pools", "providers", "create-oidc", "cytellect", *pool,
             "--issuer-uri=https://token.actions.githubusercontent.com/",
             "--attribute-mapping=google.subject=assertion.sub,attribute.environment=assertion.environment", f"--attribute-condition={condition}")
    elif providers["cytellect"].get("attributeCondition") != condition:
        raise Stop("GitHub からの入り方が、決めた条件と違います。Google Cloud の画面の Workload Identity 連携で確かめてください")
    patiently("gcloud", "iam", "service-accounts", "add-iam-policy-binding", account(project, "deploy"), "--role=roles/iam.workloadIdentityUser",
              f"--member=principalSet://iam.googleapis.com/projects/{number}/locations/global/workloadIdentityPools/github/attribute.environment/{PLACE}")
    print("5/5 依頼の住所を、記録に残さないようにします")
    sink = json.loads(call("gcloud", "logging", "sinks", "describe", "_Default", "--format=json"))
    if "run-requests" not in {row.get("name") for row in sink.get("exclusions", [])}:
        call("gcloud", "logging", "sinks", "update", "_Default", '--add-exclusion=name=run-requests,filter=log_id("run.googleapis.com/requests")')
    print("Google Cloud の準備は終わりです。")


def repository_number() -> int:
    """A name can be taken over by somebody else, its number cannot."""
    try:
        with urllib.request.urlopen(f"https://api.github.com/repos/{REPOSITORY}", timeout=30) as answer:
            return int(json.load(answer)["id"])
    except (OSError, ValueError, KeyError):
        raise Stop("GitHub からリポジトリの番号を読めません。少し待って、もう一度動かしてください") from None


def modal(notes: Notes) -> None:
    """In a folder of its own, with settings of its own: those of the person (~/.modal.toml) are neither read nor changed."""
    with tempfile.TemporaryDirectory(dir=Path.home()) as folder:
        settings = {"MODAL_CONFIG_PATH": f"{folder}/modal.toml"}
        for name in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_PROFILE", "MODAL_ENVIRONMENT"):
            os.environ.pop(name, None)
        call(sys.executable, "-m", "venv", f"{folder}/tools")
        call(f"{folder}/tools/bin/pip", "install", "--quiet", MODAL)
        tool = f"{folder}/tools/bin/modal"
        print("ブラウザーで、Modal への許可を求められます")
        if subprocess.run([tool, "token", "new"], env={**os.environ, **settings}, check=False).returncode:
            raise Stop("Modal に入れませんでした")
        try:
            rows = json.loads(call(tool, "environment", "list", "--json", environment=settings))
        except json.JSONDecodeError:
            raise Stop("Modal の環境の一覧を読めません") from None
        if ENVIRONMENT in {row.get("name") for row in rows}:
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
    text = store.read(name)
    try:
        said = {} if text is None else json.loads(text)
    except ValueError:
        said = None
    if not isinstance(said, dict):
        raise Stop(f"{name} の中身を読めません")
    return said


def public_half(private: Mapping[str, str]) -> dict[str, str]:
    return {name: private[name] for name in PUBLIC}


def keys(notes: Notes, fresh: bool) -> None:
    project, bucket, _ = names(notes)
    if "cytellect-api" in {row.get("metadata", {}).get("name") for row in listed("gcloud", "run", "services", "list", f"--region={REGION}", "--format=json")}:
        raise Stop("API がもう置かれています。鍵を替える時は、手順書の「鍵の一覧と交換」を使ってください")
    store = Store(notes)
    api, jobs, private = settings_of(store, "cytellect-api"), settings_of(store, "cytellect-jobs"), settings_of(store, "cytellect-identity")
    if not fresh and api.get("CYTELLECT_IDENTITY_KEYS") and not private:
        raise Stop("署名の鍵の秘密の側が見つかりません。作り直してよければ、keys --new-signing-keys を動かしてください")
    typed: list[str] = []

    def password() -> str:
        if not typed:
            typed.append(ask("その DB のパスワード（住所の中の [ ] は、そのままでよい）", r".+", hide=True))
        return typed[0]

    def hidden(words: str, form: str, before: str | None) -> str:
        return ask(words, form, before or "", hide=True)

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
    # The signing key first: wherever the rest stops, the next run makes it from the same key.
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
    for name, reader in (("api", "jobs"), ("jobs", "jobs"), ("api", "api")):
        patiently("gcloud", "secrets", "add-iam-policy-binding", f"cytellect-{name}", f"--member=serviceAccount:{account(project, reader)}",
                  "--role=roles/secretmanager.secretAccessor")
    print("鍵と接続先は、Secret Manager だけにあります（3 つの名前に、1 版ずつ）。")


def cloudflare_account(api: Mapping[str, str]) -> str:
    found = re.fullmatch(rf"https://({ACCOUNT})\.r2\.cloudflarestorage\.com", api.get("CYTELLECT_OBJECT_ENDPOINT", ""))
    return found[1] if found else ""


def github(notes: Notes) -> None:
    project, bucket, origin = names(notes)
    call("gh", "auth", "status")
    number = json.loads(call("gcloud", "projects", "describe", project, "--format=json"))["projectNumber"]
    cloudflare = ask("Cloudflare のアカウント ID", ACCOUNT, hide=True)
    values = {
        "GOOGLE_PROJECT": project, "GOOGLE_PROVIDER": f"projects/{number}/locations/global/workloadIdentityPools/github/providers/cytellect",
        "DEPLOY_ACCOUNT": account(project, "deploy"), "API_ACCOUNT": account(project, "api"), "JOBS_ACCOUNT": account(project, "jobs"),
        "OBJECT_ORIGIN": f"https://{bucket}.{cloudflare}.r2.cloudflarestorage.com", "APP_ORIGIN": origin, "CLOUDFLARE_ACCOUNT_ID": cloudflare,
        "CLOUDFLARE_API_TOKEN": ask("Cloudflare の反映用の API トークン", ANY, hide=True),
        "RELAY_DATABASE_ID": ask("D1 のデータベース ID", r"[0-9a-f-]{36}", hide=True),
        "MODAL_TOKEN_ID": ask("Modal の cytellect-deploy-staging の MODAL_TOKEN_ID", ANY, hide=True),
        "MODAL_TOKEN_SECRET": ask("Modal の cytellect-deploy-staging の MODAL_TOKEN_SECRET", ANY, hide=True),
        "RELAY_OWNER_EMAIL": ask("管理者のメール", r"[^@\s]+@[^@\s]+", hide=True),
        "RELAY_MAIL_FROM": ask("メールの差出人（いまの中継サービスと同じもの）", r".*@.*", hide=True)}
    # cloud-synthetic, the other environment of the runbook, belongs to the automatic use of step 2-9 (K20-3) and is made then.
    where, policies = f"repos/{REPOSITORY}/environments/{PLACE}", "deployment-branch-policies"
    call("gh", "api", "-X", "PUT", where, "--input", "-",
         given=json.dumps({"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}))
    branches = {row["name"] for row in json.loads(call("gh", "api", f"{where}/{policies}"))["branch_policies"]}
    if branches - {"main"}:
        raise Stop(f"GitHub の環境 {PLACE} に、main のほかのブランチが許されています。GitHub の画面で外してください")
    if not branches:
        call("gh", "api", "-X", "POST", f"{where}/{policies}", "-f", "name=main", "-f", "type=branch")
    for name, value in values.items():
        call("gh", "secret", "set", name, "--repo", REPOSITORY, "--env", PLACE, given=value)
    for name, value in VARIABLES.items():
        call("gh", "variable", "set", name, "--repo", REPOSITORY, "--env", PLACE, "--body", value)
    print(f"シークレット {len(values)} 個と変数 {len(VARIABLES)} 個を入れました。自動の反映は、CLOUD_STAGING_ENABLED を入れるまで動きません。")


def show(notes: Notes) -> None:
    names(notes)
    print("サービスアカウント：", *sorted(row["email"] for row in listed("gcloud", "iam", "service-accounts", "list", "--format=json")
                                          if row["email"].startswith("cytellect-")), sep="\n  ")
    store = Store(notes)
    print("Secret Manager（名前と、消していない版の数）：")
    for name in sorted(store.there):
        if name.startswith("cytellect-"):
            print(f"  {name} {len(store._numbers(name))}")
    print("署名の鍵：", "中継サービスに渡した" if notes["relay"] else "中継サービスに、まだ渡していない", sep="")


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
    api, private = settings_of(store, "cytellect-api"), settings_of(store, "cytellect-identity")
    if not private:
        raise Stop("Secret Manager に署名の鍵がありません")
    if public_half(private) not in json.loads(api.get("CYTELLECT_IDENTITY_KEYS") or '{"keys": []}')["keys"]:
        raise Stop("署名の鍵が、API の知っている鍵と組になっていません。keys をやり直してください")
    target = cloudflare_account(api)
    if not target or {settings.get("account_id", target), os.environ.get("CLOUDFLARE_ACCOUNT_ID") or target} != {target}:
        raise Stop("Cloudflare のアカウントが、検証環境の保管先のものと違います。何も送っていません")
    place = {"CLOUDFLARE_ACCOUNT_ID": target}
    tool, where = ("pnpm", "--dir", str(folder), "cf"), ("--config", path.name)
    call(*tool, "deployments", "status", *where, environment=place)  # It is there: `secret put` would make a new, empty Worker.
    call(*tool, "secret", "put", "IDENTITY_SIGNING_KEY", *where, given=json.dumps(private), environment=place)
    if "IDENTITY_SIGNING_KEY" not in call(*tool, "secret", "list", *where, environment=place):
        raise Stop("渡した署名の鍵が、中継サービスの一覧に見えません。少し待って、もう一度 relay を動かしてください")
    notes["relay"] = private["x"]
    print(f"署名の鍵を {RELAY} に渡しました。Web アプリにログインできることを確かめてから、forget --sign-in-works を動かしてください。")


def forget(notes: Notes, works: bool) -> None:
    """After this the relay alone has the signing key, and nobody can read it there."""
    names(notes)
    store = Store(notes)
    private = settings_of(store, "cytellect-identity")
    if not private:
        print("Secret Manager に、署名の鍵はありません。")
        return
    if notes["relay"] != private["x"]:
        raise Stop("この署名の鍵を中継サービスに渡した記録がありません。先に relay を動かしてください。何も消していません")
    if not works:
        raise Stop("Web アプリにログインできることを確かめてから、forget --sign-in-works を動かしてください。何も消していません")
    store.delete("cytellect-identity")
    print("Secret Manager の署名の鍵を消しました。")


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
    return 0


if __name__ == "__main__":
    sys.exit(main())
