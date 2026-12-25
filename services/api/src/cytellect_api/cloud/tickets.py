"""Tickets: what a container shows to get one job and nothing else (docs/drafts/cloud-migration/contracts.md, section 6.3).

A ticket goes through the hands of the provider, who may keep it. It holds numbers alone: no image, name, condition or result.
"""

import base64
import hashlib
import hmac
import json
import re
from typing import Any


def key_of(text: str) -> bytes:
    """The 32 bytes of CYTELLECT_TICKET_KEY, which is written as base64url."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}=?", text):
        raise ValueError("ticket_key_invalid")
    return base64.urlsafe_b64decode(text[:43] + "=")


def _encoded(content: bytes) -> str:
    return base64.urlsafe_b64encode(content).rstrip(b"=").decode()


def make(key: str, claims: dict[str, Any]) -> str:
    content = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode()
    return f"v1.{_encoded(content)}.{_encoded(hmac.digest(key_of(key), b'cytellect-ticket.v1.' + content, hashlib.sha256))}"
