#!/usr/bin/env python3
"""Asks an environment of the Web service from outside, where nobody has a session (docs/drafts/cloud-migration/tests.md,
TN-12). `page` says whether its screens and its API answer, `closed` whether Cloud Run refuses whoever has no identity of
Google's before the API is asked. Which identities it lets in stands in the list of the service (runbooks.md §1). Each prints
one line of JSON, {"ok", "code", "seconds"}, whose code names what failed and never the address, and ends with 1 where
something did. Standard library only.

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


class Open(Failed):
    """A door that should be closed was not. A later try does not take that back."""


class Answer(NamedTuple):
    status: int
    text: str
    version: str | None  # Of the API, where it answered itself: it names its version on every answer (api/cloud/app.py).
    location: str | None = None  # Where it leads instead of answering.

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
            answer = urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            answer = error
        with answer:
            return Answer(answer.status, answer.read().decode("utf-8", "replace"), answer.headers.get("X-Cytellect-Version"),
                          answer.headers.get("Location"))
    except (OSError, http.client.HTTPException):
        return None


def code_of(part: str, answer: Answer | None) -> str:
    """`screen_404`, `ready_503_schema_outdated`: the part, its status and the code that the API gives as its reason."""
    if answer is None:
        return f"{part}_unreachable"
    reason = answer.field("detail")
    return f"{part}_{answer.status}" + (f"_{reason}" if re.fullmatch(r"[a-z_]{1,40}", reason) else "")


# Where the entry sends someone without a session, and the mark of a session that is nobody's: with it the entry gives the screen, and it
# opens nothing (services/app-worker/src/index.ts, HERE).
SIGN_IN = "/login/?next=%2F"
NOBODYS = f"__Host-cytellect-here={'0' * 64}"


def check_page(origin: str, commit: str | None, version: str | None, closed: bool, screens_only: bool = False) -> None:
    """The first screen, for someone with a session and for someone without, one of its scripts, the version of the screens, and
    whether the API is ready. The version of the API is not compared: during a release the two differ."""
    headers = {"Cloudflare-Workers-Version-Overrides": ", ".join(f'{name}="{version}"' for name in ENTRIES)} if version else {}

    def found(part: str, path: str, **more: str) -> Answer:
        answer = ask(origin, path, headers={**headers, **more})
        if answer is None or answer.status != 200:
            raise Failed(code_of(part, answer))
        return answer

    script = re.search(r'src="(/_next/static/[^"]+\.js)"', found("screen", "/", Cookie=NOBODYS).text)
    if script is None:
        raise Failed("screen_without_script")
    found("script", script[1])
    # Without a session the entry leads to the sign-in. One of before 2026-12-31, which a release can put back, gives the screen itself.
    out = ask(origin, "/", headers=headers)
    if out is None or (out.status, out.location) != (302, SIGN_IN) and out.status != 200:
        raise Failed(code_of("signed_out", out))
    if "/_next/static/" not in found("login", "/login/").text:
        raise Failed("login_without_script")
    screens = found("version", "/version.json").field("commit")
    if commit not in (None, screens):
        raise Failed("version_differs")
    if screens_only:
        return
    if closed:
        # A closed entry has one answer for all of /v1 but the sign-in. /v1/ready gets the same from an open one whose API does
        # not answer; /v1/internal, which nobody may ask for, is then refused in another way (services/app-worker/src/route.ts).
        for part in ("ready", "internal"):
            answer = ask(origin, f"/v1/{part}", headers=headers)
            if answer is None or (answer.status, answer.field("detail")) != (503, "busy_try_again"):
                raise (Open if answer else Failed)(code_of(part, answer))
        return
    ready = ask(origin, "/v1/ready", headers=headers)
    if ready is None or (ready.status, ready.field("status")) != (200, "ready"):
        raise Failed(code_of("ready", ready))


# What nobody may reach without the entry, by the name of the way. Cloud Run refuses each, 403 where no token of Google's comes
# and 401 where a false one does (https://docs.cloud.google.com/run/docs/troubleshooting). It says 404 at a wrong address. The
# API has the same states for its own refusals, so its version on an answer tells that the request got through.
REFUSED = (401, 403)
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
        if answer is None or answer.status not in REFUSED or answer.version is not None:
            raise (Open if answer else Failed)(code_of(name, answer))


def tried(check: Callable[[], None], tries: int, *, all_of_them: bool = False) -> dict[str, object]:
    """The result of the first try that passed, or of the last. Of a door that is to be closed all tries are made: one that
    finds it open decides, and one without an answer says nothing."""
    result: dict[str, object] = {"ok": False}
    for number in range(tries):
        if number:
            time.sleep(PAUSE_SECONDS)
        began, failure = time.monotonic(), None
        try:
            check()
        except Failed as raised:
            failure = raised
        if failure is None or isinstance(failure, Open) or not result["ok"]:
            result = {"ok": failure is None, "code": failure and str(failure), "seconds": round(time.monotonic() - began, 1)}
        if isinstance(failure, Open) or failure is None and not all_of_them:
            break
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    screens = commands.add_parser("page", help="Whether the screens and the API answer")
    screens.add_argument("--origin", required=True, help="The address of the screens")
    screens.add_argument("--commit", help="The version that the screens are to have")
    screens.add_argument("--worker-version", help="The version of the entry to ask, by its number at Cloudflare, before people get it")
    asked = screens.add_mutually_exclusive_group()
    asked.add_argument("--closed", action="store_true", help="The entry is closed: it is to refuse all of /v1")
    asked.add_argument("--screens", action="store_true", help="Ask the screens alone: the API is not in order, and is put back after them")
    direct = commands.add_parser("closed", help="Whether Cloud Run refuses whoever asks the API directly")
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
        result = tried(lambda: check_closed(address), arguments.tries, all_of_them=True)
    else:
        commit, version = arguments.commit, arguments.worker_version
        if commit is not None and not re.fullmatch(r"[0-9a-f]{40}", commit):
            parser.error("--commit takes the 40 characters of a commit")
        # Cloudflare ignores a version that is not in the deployment, and answers with another one.
        if version is not None and not (commit and re.fullmatch(r"[0-9a-f-]{36}", version)):
            parser.error("--worker-version takes the number of a version, and --commit to see that this one answered")
        result = tried(lambda: check_page(address, commit, version, arguments.closed, arguments.screens), arguments.tries, all_of_them=arguments.closed)
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
