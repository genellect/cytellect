#!/usr/bin/env python3
"""Asks an environment of the Web service from outside, where nobody has a session (docs/drafts/cloud-migration/tests.md,
TN-12). `page` says whether its screens and its API answer, `closed` whether the API refuses whoever does not come through the
entry. Each prints one line of JSON, {"ok", "code", "seconds"}, whose code names what failed and never the address, and ends
with 1 where something did. Standard library only.

    python3 scripts/cloud_check.py page --origin https://app.example --commit <40 characters>
    python3 scripts/cloud_check.py closed --api https://api.example
"""
from __future__ import annotations

import argparse
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import NamedTuple

AGENT = "Cytellect-check/1"  # Cloudflare answers the name that Python gives itself with 403.
PAUSE_SECONDS = 20  # Between two tries. A container that has to start first answers later.
TIMEOUT_SECONDS = 30
ADDRESS = re.compile(r"https://[A-Za-z0-9.-]+(:\d+)?|http://(127\.0\.0\.1|localhost):\d+")
# The entry in either environment, by its name at Cloudflare. A header can name both: each looks for its own.
ENTRIES = ("cytellect-app-staging", "cytellect-app")


class Failed(Exception):
    """The text is the code."""


class Answer(NamedTuple):
    status: int
    text: str

    def field(self, name: str) -> str:
        """A field of the JSON object that was answered, or nothing."""
        try:
            return str(json.loads(self.text).get(name) or "")
        except (ValueError, AttributeError):
            return ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_arguments):
        return None


def ask(address: str, path: str, *, method: str = "GET", headers: dict[str, str] | None = None) -> Answer | None:
    """What the address answers itself, or None where nothing does."""
    request = urllib.request.Request(address + path, method=method, headers={"User-Agent": AGENT, **(headers or {})})
    try:
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT_SECONDS) as answer:
                return Answer(answer.status, answer.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as error:
            with error:
                return Answer(error.code, error.read().decode("utf-8", "replace"))
    except (OSError, http.client.HTTPException):
        return None


def refused(part: str, answer: Answer | None) -> Failed:
    """`screen_404`, `ready_503_schema_outdated`: the part, its status and the code that the API gives as its reason."""
    if answer is None:
        return Failed(f"{part}_unreachable")
    reason = answer.field("detail")
    return Failed(f"{part}_{answer.status}" + (f"_{reason}" if re.fullmatch(r"[a-z_]{1,40}", reason) else ""))


def check_page(origin: str, commit: str | None, version: str | None, closed: bool) -> None:
    """The first screen, one of its scripts, the version of the screens, and whether the API is ready. The version of the API is
    not compared: during a release the two differ. While the entry is closed, the API is not to answer."""
    headers = {"Cloudflare-Workers-Version-Overrides": ", ".join(f'{name}="{version}"' for name in ENTRIES)} if version else {}

    def found(part: str, path: str) -> Answer:
        answer = ask(origin, path, headers=headers)
        if answer is None or answer.status != 200:
            raise refused(part, answer)
        return answer

    script = re.search(r'src="(/_next/static/[^"]+\.js)"', found("screen", "/").text)
    if script is None:
        raise Failed("screen_without_script")
    found("script", script[1])
    screens = found("version", "/version.json").field("commit")
    if commit not in (None, screens):
        raise Failed("version_differs")
    ready = ask(origin, "/v1/ready", headers=headers)
    status, field, text = (503, "detail", "busy_try_again") if closed else (200, "status", "ready")
    if ready is None or (ready.status, ready.field(field)) != (status, text):
        raise refused("ready", ready)


# What nobody may reach without the entry, by the name of the way. Cloud Run refuses each: none has a token of Google. The first
# two ask for the route that answers everyone whom Cloud Run lets through.
WAYS: dict[str, tuple[str, str, dict[str, str]]] = {
    "no_token": ("GET", "/v1/health", {}),
    "made_up_token": ("GET", "/v1/health", {"X-Serverless-Authorization": "Bearer e30.e30.AAAA"}),
    "made_up_identity": ("GET", "/v1/workspaces", {"X-Cytellect-Identity": "e30.e30.AAAA"}),
    "maintenance": ("POST", "/v1/internal/maintenance/tick", {}),
    "made_up_ticket": ("POST", "/v1/internal/worker/start", {"Authorization": "Bearer v1.e30.AAAA"}),
}


def check_closed(api: str) -> None:
    for name, (method, path, headers) in WAYS.items():
        answer = ask(api, path, method=method, headers=headers)
        if answer is None or answer.status not in (401, 403, 404):
            raise refused(name, answer)


def tried(check: Callable[[], None], tries: int) -> dict[str, object]:
    """The result of the first try that passed, or of the last."""
    result: dict[str, object] = {}
    for number in range(tries):
        if number:
            time.sleep(PAUSE_SECONDS)
        began, code = time.monotonic(), None
        try:
            check()
        except Failed as failure:
            code = str(failure)
        result = {"ok": code is None, "code": code, "seconds": round(time.monotonic() - began, 1)}
        if code is None:
            break
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    screens = commands.add_parser("page", help="Whether the screens and the API answer")
    screens.add_argument("--origin", required=True, help="The address of the screens")
    screens.add_argument("--commit", help="The version that the screens are to have")
    screens.add_argument("--worker-version", help="The version of the entry to ask, by its number at Cloudflare, before people get it")
    screens.add_argument("--closed", action="store_true", help="The entry is closed: the API is not to answer")
    direct = commands.add_parser("closed", help="Whether the API refuses whoever asks it directly")
    direct.add_argument("--api", required=True, help="The address of the API at Cloud Run")
    for command in (screens, direct):
        command.add_argument("--tries", type=int, default=3)
    arguments = parser.parse_args()
    address = (arguments.origin if arguments.command == "page" else arguments.api).rstrip("/")
    # The messages do not show what was given: the output of a workflow is public.
    if not ADDRESS.fullmatch(address):
        parser.error("an address is needed, such as https://app.example")
    if arguments.tries < 1:
        parser.error("--tries begins at 1")
    if arguments.command == "closed":
        result = tried(lambda: check_closed(address), arguments.tries)
    else:
        commit, version = arguments.commit, arguments.worker_version
        if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit):
            parser.error("--commit takes the 40 characters of a commit")
        # Cloudflare ignores a version that is not in the deployment, and answers with another one.
        if version is not None and not (commit and re.fullmatch(r"[0-9a-f-]{36}", version)):
            parser.error("--worker-version takes the number of a version, and --commit to see that this one answered")
        result = tried(lambda: check_page(address, commit, version, arguments.closed), arguments.tries)
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
