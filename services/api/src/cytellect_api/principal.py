"""Who asks. One function decides it for every request (make_principal), by the cookie of a session."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, Request

from .config import Settings
from .db import Store, digest, sessions


@dataclass(frozen=True)
class Principal:
    owner: str  # As in workspaces.owner.


def session_owner(store: Store, settings: Settings, request: Request) -> str | None:
    """Whose session the cookie names, until it ends."""
    token = request.cookies.get(settings.cookie_name)
    session = store.one(sessions, digest=digest(token)) if token else None
    if not session or session["revoked"] or session["expires"] <= time.time():
        return None
    return session["owner"]


def make_principal(store: Store, settings: Settings) -> Callable[[Request], Principal]:
    """The function that says who asks, or refuses with 401."""
    def principal(request: Request) -> Principal:
        owner = session_owner(store, settings, request)
        if owner is None:
            raise HTTPException(401, "session_required")
        return Principal(owner)

    return principal
