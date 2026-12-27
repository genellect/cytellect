"""The Web service on this computer, for work on its screens and for their browser tests (apps/web/cloud-tests).

    pnpm --filter @cytellect/web build:cloud
    uv run python scripts/cloud_stack.py [--port 8970]

Opens http://localhost:8970: the screens and the entry (services/app-worker), the relay (services/proposal-worker) on a local
D1, and the API with the runtime `cloud` on SQLite. It needs no account and nothing beyond this computer. Every start begins
with new keys and empty data in a temporary folder, which it removes at the end: two laboratories with the three people below.

The relay does not know the sign-in with Google yet (W29). http://localhost:8972 stands in for it: a page on which one chooses who
to be. It gives the browser a real session of the relay, so everything behind the sign-in is the real thing. The API is on 8971.
With another --port, the two follow it.

Not here yet: the object store (W14-2 of docs/drafts/cloud-migration/plan.md) and what runs the analyses (K12).
"""
from __future__ import annotations

import argparse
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
from cytellect_api.app import create_app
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
# What a browser holds as its session. Each sign-in takes the next one of its person: a sign-out ends it for good.
SESSIONS = {email: [secrets.token_urlsafe(32) for _ in range(100)] for email in PEOPLE}


def google(address: str) -> type[BaseHTTPRequestHandler]:
    """Stands in for Google and the way back from it. The entry's own cookie is good here too: a browser asks for the host only."""

    class Google(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            email, next_path = asked.get("as", [""])[0], asked.get("next", ["/"])[0]
            if email == UNKNOWN:
                self.send(302, {"Location": f"{address}/login/?{urllib.parse.urlencode({'next': next_path})}#{urllib.parse.urlencode({'unknown': email})}"})
            elif SESSIONS.get(email):
                self.send(302, {"Location": address + next_path, "Set-Cookie": f"__Host-cytellect-session={SESSIONS[email].pop()}; "
                                "Max-Age=34560000; Path=/; Secure; HttpOnly; SameSite=Strict"})
            else:
                links = "".join(f'<p><a href="/?{escape(urllib.parse.urlencode({"as": one, "next": next_path}))}">{one}</a></p>' for one in [*PEOPLE, UNKNOWN])
                self.send(200, {"Content-Type": "text/html; charset=utf-8"}, f"<!doctype html><title>Google</title><h1>Who is it?</h1>{links}")

        def send(self, status: int, headers: dict[str, str], body: str = "") -> None:
            self.send_response(status)
            for name, value in {**headers, "Cache-Control": "no-store", "Content-Length": str(len(body.encode()))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body.encode())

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
    relay["vars"] |= {"WEB_ENVIRONMENT": "staging", "IDENTITY_SIGNING_KEY": (keys / "identity-private.json").read_text()}
    (folder / "entry.json").write_text(json.dumps(entry))
    (folder / "relay.json").write_text(json.dumps(relay))


def seed() -> str:
    """The relay's tables, the people in their laboratories, and their sessions, of which the relay keeps the hashes."""
    rows = []
    for number, (name, people) in LABS.items():
        rows.append(f"INSERT INTO labs (id, name, created_at) VALUES ('{number}', '{name}', 1);")
        for email, role in people.items():
            rows.append(f"INSERT INTO users (email, state, created_at) VALUES ('{email}', 'pending', 1);")
            rows.append("INSERT INTO lab_members (lab_id, user_id, role, joined_at) "
                        f"SELECT '{number}', id, '{role}', 1 FROM users WHERE email = '{email}';")
            now = int(time.time() * 1000)
            for session in SESSIONS[email]:
                rows.append("INSERT INTO web_sessions (hash, user_id, created_at, last_used_at, expires_at) "
                            f"SELECT '{hashlib.sha256(session.encode()).hexdigest()}', id, {now}, {now}, {now + 90 * 86_400_000} FROM users WHERE email = '{email}';")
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
        api = create_app(Settings(
            folder / "data", app_origin=address, retention_seconds=30 * 86400, runtime="cloud", environment="staging",
            code_revision=json.loads((SCREENS / "version.json").read_text())["commit"], identity_keys=(folder / "keys/identity-public.json").read_text()))
        with api.state.store.engine.begin() as conn:
            prepare_database(conn, "ttl")  # As a release does with `cytellect cloud migrate`; /v1/ready asks for it.
        server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port + 1, log_level="warning"))
        stand_in = ThreadingHTTPServer(("localhost", port + 2), google(address))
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
                            print(f"Ready: {address}\nSign in at http://localhost:{port + 2}", flush=True)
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
