"""Who asks. One function decides it for every request (make_principal): by the statement of the relay in the Web service
(cloud/identity.py), by the cookie of a session everywhere else."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, Request

from .config import Settings
from .db import Store, digest, sessions

# Where the Web service leaves who asks, in the scope of the request.
PRINCIPAL = "cytellect.principal"
LABORATORY = "lab:"


@dataclass(frozen=True)
class Principal:
    # As in workspaces.owner. In the Web service it is the laboratory, so its people open each other's workspaces.
    owner: str
    # Of the Web service alone: the numbers of the person and of the laboratory, and `owner`, `admin` or `member`.
    user: str | None = None
    lab: str | None = None
    role: str | None = None


def lab_of(owner: str) -> str | None:
    """The number of the laboratory, where the owner is one."""
    return owner.removeprefix(LABORATORY) if owner.startswith(LABORATORY) else None


def session_owner(store: Store, settings: Settings, request: Request) -> str | None:
    """Whose session the cookie names, until it ends."""
    token = request.cookies.get(settings.cookie_name)
    session = store.one(sessions, digest=digest(token)) if token else None
    if not session or session["revoked"] or session["expires"] <= time.time():
        return None
    return session["owner"]


def make_principal(store: Store, settings: Settings) -> Callable[[Request], Principal]:
    """The function that says who asks, or refuses with 401. The Web service reads no cookie: where the statement is missing or
    not right, nothing stands in for it."""
    def principal(request: Request) -> Principal:
        if settings.runtime == "cloud":
            found = request.scope.get(PRINCIPAL)
        else:
            owner = session_owner(store, settings, request)
            found = None if owner is None else Principal(owner)
        if found is None:
            raise HTTPException(401, "session_required")
        return found

    return principal
