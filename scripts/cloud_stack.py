"""The Web service on this computer, for work on its screens and for their browser tests (apps/web/cloud-tests).

    pnpm --filter @cytellect/web build:cloud
    uv run python scripts/cloud_stack.py [--port 8970]

Opens http://localhost:8970: the screens and the entry (services/app-worker), the relay (services/proposal-worker) on a local
D1, and the API with the runtime `cloud` on SQLite. It needs no account and nothing beyond this computer. Every start begins
with new keys and empty data in a temporary folder, which it removes at the end: two laboratories with the three people below.

http://127.0.0.1:8972 stands in for Google, on another site as the real one is: a page on which one chooses who to be, the exchange of the code, and the keys. All the
rest of the sign-in is the real thing. The API is on 8971. With another --port, the two follow it.

Not here yet: the object store (W14-2 of docs/drafts/cloud-migration/plan.md) and what runs the analyses (K12).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.parse
import urllib.request
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import uvicorn
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cytellect_api.app import create_app
from cytellect_api.cloud import app as cloud_app
from cytellect_api.cloud.cli import prepare_database
from cytellect_api.config import Settings

ROOT = Path(__file__).resolve().parents[1]
ENTRY, RELAY, SCREENS = ROOT / "services/app-worker", ROOT / "services/proposal-worker", ROOT / "apps/web/out"
LABS = {
    "11111111-1111-4111-8111-111111111111": ("山田研究室", {"yamada@example.ac.jp": "owner", "sato@example.ac.jp": "member"}),
    "22222222-2222-4222-8222-222222222222": ("鈴木研究室", {"suzuki@example.ac.jp": "owner"}),
}
# Wrangler asks nobody on the network and signs in nowhere: no metrics, no look for updates, no data about this computer's place.
QUIET = {"WRANGLER_SEND_METRICS": "false", "WRANGLER_HIDE_BANNER": "true", "CLOUDFLARE_CF_FETCH_ENABLED": "false"}
PEOPLE = [email for _, people in LABS.values() for email in people]
UNKNOWN = "tanaka@example.ac.jp"  # Has a Google account, and no place in a laboratory.
CLIENT = {"client_id": "local.apps.googleusercontent.com", "client_secret": secrets.token_hex(16)}


def google(address: str) -> type[BaseHTTPRequestHandler]:
    """Stands in for Google at `address` (services/proposal-worker/src/google-login.ts, GOOGLE_LOGIN_STAND_IN)."""
    key, grants = rsa.generate_private_key(public_exponent=65537, key_size=2048), dict[str, dict[str, str]]()

    def segment(value: bytes | dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode() if isinstance(value, dict) else value).rstrip(b"=").decode()

    def number(value: int) -> str:
        return segment(value.to_bytes((value.bit_length() + 7) // 8, "big"))

    class Google(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urllib.parse.urlsplit(self.path)
            asked = dict(urllib.parse.parse_qsl(url.query))
            if url.path == "/keys":
                public = key.public_key().public_numbers()
                self.send(200, {"keys": [{"kid": "local", "kty": "RSA", "alg": "RS256", "use": "sig", "n": number(public.n), "e": number(public.e)}]})
            elif url.path == "/authorize" and "as" in asked:  # Someone has chosen who to be.
                code = secrets.token_urlsafe()
                grants[code] = asked
                self.send(302, "", {"Location": f"{asked['redirect_uri']}?{urllib.parse.urlencode({'state': asked['state'], 'code': code})}"})
            elif url.path == "/authorize":
                links = "".join(f'<p><a href="/authorize?{escape(urllib.parse.urlencode({**asked, "as": one}))}">{one}</a></p>' for one in [*PEOPLE, UNKNOWN])
                self.send(200, f"<!doctype html><title>Google</title><h1>Who is it?</h1>{links}")
            else:
                self.send(404, "")

        def do_POST(self) -> None:
            given = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
            grant = grants.pop(given.get("code", ""), None)
            challenge = segment(hashlib.sha256(given.get("code_verifier", "").encode()).digest())
            if not grant or challenge != grant["code_challenge"] or CLIENT.items() - given.items():
                return self.send(400, {"error": "invalid_grant"})
            email, now = grant["as"], int(time.time())
            signed = f"{segment({'alg': 'RS256', 'kid': 'local'})}." + segment({
                "iss": address, "aud": CLIENT["client_id"], "sub": hashlib.sha256(email.encode()).hexdigest(), "email": email, "email_verified": True,
                "hd": email.split("@")[1], "nonce": grant["nonce"], "iat": now, "exp": now + 3600})
            return self.send(200, {"id_token": f"{signed}.{segment(key.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256()))}"})

        def send(self, status: int, body: str | dict, headers: dict[str, str] | None = None) -> None:
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(status)
            kind = "text/html; charset=utf-8" if isinstance(body, str) else "application/json"
            for name, value in {"Content-Type": kind, "Content-Length": str(len(data)), "Cache-Control": "no-store", **(headers or {})}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: object) -> None:
            pass

    return Google


def configure(folder: Path, port: int) -> None:
    """The two Workers' settings: their examples in the repository, with the addresses of this computer."""
    keys = folder / "keys"
    keys.mkdir()
    subprocess.run(["node", RELAY / "scripts/identity-key.mjs", "--kid", "local", "--out", keys], check=True, stdout=subprocess.DEVNULL)
    # The screens get the headers of a release too, such as the content security policy.
    subprocess.run(["node", ENTRY / "scripts/assets.mjs", "--out", SCREENS, "--dist", folder / "dist",
                    "--object-origin", "https://objects.example.com", "--live", "none"], check=True, stdout=subprocess.DEVNULL)
    entry = tomllib.loads((ENTRY / "wrangler.toml.example").read_text(encoding="utf-8"))
    entry.update(main=str(ENTRY / "src/index.ts"), vars={"API_ORIGIN": f"http://127.0.0.1:{port + 1}"})
    entry["assets"]["directory"] = str(folder / "dist")
    relay = tomllib.loads((RELAY / "wrangler.toml.example").read_text(encoding="utf-8"))
    relay.update(name=entry["services"][0]["service"], main=str(RELAY / "src/worker.ts"))
    relay["d1_databases"][0]["database_id"] = "33333333-3333-4333-8333-333333333333"
    relay["vars"] |= {
        "WEB_ENVIRONMENT": "staging", "IDENTITY_SIGNING_KEY": (keys / "identity-private.json").read_text(),
        "OWNER_EMAIL": "owner@example.ac.jp", "ADMIN_SIGNING_KEY": secrets.token_hex(32), "WEB_APP_ORIGIN": f"http://localhost:{port}",
        "GOOGLE_LOGIN_CLIENT_ID": CLIENT["client_id"], "GOOGLE_LOGIN_CLIENT_SECRET": CLIENT["client_secret"],
        "GOOGLE_LOGIN_STAND_IN": f"http://127.0.0.1:{port + 2}",
    }
    (folder / "entry.json").write_text(json.dumps(entry))
    (folder / "relay.json").write_text(json.dumps(relay))


def seed() -> str:
    """The relay's tables, and the people in their laboratories."""
    rows = []
    for number, (name, people) in LABS.items():
        rows.append(f"INSERT INTO labs (id, name, created_at) VALUES ('{number}', '{name}', 1);")
        for email, role in people.items():
            rows.append(f"INSERT INTO users (email, state, created_at) VALUES ('{email}', 'pending', 1);")
            rows.append("INSERT INTO lab_members (lab_id, user_id, role, joined_at) "
                        f"SELECT '{number}', id, '{role}', 1 FROM users WHERE email = '{email}';")
    return "\n".join([*(path.read_text(encoding="utf-8") for path in sorted((RELAY / "migrations").glob("*.sql"))), *rows])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8970)
    port = parser.parse_args().port
    if not (SCREENS / "login/index.html").is_file():
        sys.exit("The screens are not built: run `pnpm --filter @cytellect/web build:cloud` first")
    if shutil.which("node") is None:
        sys.exit("node is not installed; see CONTRIBUTING.md for the required tools")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # Ends as Ctrl+C does: the folder and Wrangler go too.
    address = f"http://localhost:{port}"
    with tempfile.TemporaryDirectory(prefix="cytellect-cloud-") as name:
        folder = Path(name)
        configure(folder, port)
        (folder / "seed.sql").write_text(seed(), encoding="utf-8")
        environment = {key: value for key, value in os.environ.items() if not key.startswith(("CLOUDFLARE_", "CF_"))}
        environment |= {**QUIET, "WRANGLER_LOG_PATH": str(folder / "logs"), "WRANGLER_REGISTRY_PATH": str(folder / "registry")}
        wrangler = ["node", str(ENTRY / "node_modules/wrangler/bin/wrangler.js")]
        state = ["--persist-to", str(folder / "state")]
        subprocess.run([*wrangler, "d1", "execute", "DB", "--local", "--yes", "-c", "relay.json", *state, "--file", "seed.sql"],
                       cwd=folder, env=environment, check=True, stdout=subprocess.DEVNULL)
        # The browser tests register their images one by one (apps/web/cloud-tests/imports.ts), until the object store is here.
        cloud_app.REMOVED_ROUTES = tuple(route for route in cloud_app.REMOVED_ROUTES if route not in cloud_app.REGISTRATION)
        api = create_app(Settings(
            folder / "data", app_origin=address, retention_seconds=30 * 86400, runtime="cloud", environment="staging",
            code_revision=json.loads((SCREENS / "version.json").read_text())["commit"], identity_keys=(folder / "keys/identity-public.json").read_text()))
        with api.state.store.engine.begin() as conn:
            prepare_database(conn, "ttl")  # As a release does with `cytellect cloud migrate`; /v1/ready asks for it.
        server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port + 1, log_level="warning"))
        stand_in = ThreadingHTTPServer(("127.0.0.1", port + 2), google(f"http://127.0.0.1:{port + 2}"))
        threading.Thread(target=stand_in.serve_forever, daemon=True).start()
        with (folder / "wrangler.log").open("w") as log:
            workers = subprocess.Popen([*wrangler, "dev", "--local", "-c", "entry.json", "-c", "relay.json", *state, "--ip", "localhost", "--port", str(port)],
                                       cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)

        def watch() -> None:
            """Says when everything answers, and ends the rest when Wrangler ends."""
            ready = False
            while workers.poll() is None:
                if not ready:
                    try:
                        with urllib.request.urlopen(f"{address}/v1/ready", timeout=5):
                            ready = True
                            print(f"Ready: {address}", flush=True)
                    except OSError:
                        pass
                time.sleep(0.5)
            if not server.should_exit:
                print((folder / "wrangler.log").read_text()[-4000:], file=sys.stderr)
                server.should_exit = True

        threading.Thread(target=watch, daemon=True).start()
        try:
            server.run()
        finally:
            server.should_exit = True
            if workers.poll() is None:
                os.killpg(workers.pid, signal.SIGTERM)
                workers.wait(timeout=20)


if __name__ == "__main__":
    main()
