"""Who asks in the Web service. The relay signs a statement of the person, the laboratory and the role
(services/proposal-worker/src/identity.ts), and the entry puts it on each request. What makes one right is in
docs/drafts/cloud-migration/contracts.md §7.3; fixtures/identity-statement.json holds one as the relay writes it."""

import base64
import json
import re
import time
import uuid
from collections.abc import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from ..principal import LABORATORY, PRINCIPAL, Principal

HEADER = "X-Cytellect-Identity"
STATEMENT_SECONDS = 300  # As in the relay, which is not asked again: so long a person who has left a laboratory still gets in.
CLOCK_SECONDS = 30  # By as much the relay's clock and this one may differ.
STATEMENT_LENGTH = 2048  # Characters, at the most. The relay's statements have about 400.
KEY_NAME = re.compile(r"[A-Za-z0-9._-]{1,64}")  # As the relay takes it.


def _decoded(text: str) -> bytes:
    """base64url as the relay writes it. Python passes over characters that do not belong there, and over the last bits, so
    that several texts would stand for the same bytes."""
    value = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if base64.urlsafe_b64encode(value).rstrip(b"=") != text.encode():
        raise ValueError("not_base64url")
    return value


def _object(text: str) -> dict:
    value = json.loads(_decoded(text))
    if not isinstance(value, dict):
        raise ValueError("not_an_object")
    return value


def _number(value: object) -> str:
    """The number of a person or a laboratory. Another spelling of it would be another owner."""
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("not_a_number")
    return value


def load_keys(jwks: str) -> dict[str, Ed25519PublicKey]:
    """The public keys by their names, from CYTELLECT_IDENTITY_KEYS: the file that the relay's scripts/identity-key.mjs writes,
    or two of them in one list while a key is replaced. A private key, another kind of key, or two of one name, of which only
    one could be used, stop the start."""
    keys: dict[str, Ed25519PublicKey] = {}
    try:
        for key in json.loads(jwks)["keys"]:
            name = key["kid"]
            if (key["kty"], key["crv"]) != ("OKP", "Ed25519") or "d" in key or not KEY_NAME.fullmatch(name) or name in keys:
                raise ValueError("not_a_public_key")
            keys[name] = Ed25519PublicKey.from_public_bytes(_decoded(key["x"]))
    except (ValueError, KeyError, TypeError):
        keys = {}
    if not keys:
        raise ValueError("cloud_setting_invalid: CYTELLECT_IDENTITY_KEYS")
    return keys


def read_identity(statement: str, keys: Mapping[str, Ed25519PublicKey], environment: str, now: float) -> Principal | None:
    """Who the statement says is asking, or None where anything about it is not right. What that is, nobody is told."""
    if len(statement) > STATEMENT_LENGTH:
        return None
    try:
        header, payload, signature = statement.split(".")
        named = _object(header)
        name = named.get("kid")
        key = keys.get(name) if isinstance(name, str) else None
        # The key says how the signature is checked, never the statement.
        if key is None or named.get("alg") != "EdDSA":
            return None
        key.verify(_decoded(signature), f"{header}.{payload}".encode())
        claims = _object(payload)
        user, lab = _number(claims.get("sub")), _number(claims.get("lab"))
    except (ValueError, InvalidSignature):
        return None
    role, begins, ends = claims.get("role"), claims.get("iat"), claims.get("exp")
    # `access` limits what a laboratory that is leaving may do (W07-3 of the plan). Until this code knows how, it opens nothing.
    if (claims.get("iss") != "cytellect-relay" or claims.get("aud") != f"cytellect-api:{environment}" or "access" in claims
            or role not in ("owner", "admin", "member") or not isinstance(begins, int) or not isinstance(ends, int)
            or not 0 < ends - begins <= STATEMENT_SECONDS or not begins - CLOCK_SECONDS <= now <= ends + CLOCK_SECONDS):
        return None
    return Principal(LABORATORY + lab, user, lab, role)


class IdentityLayer:
    """Leaves who asks in the scope of the request, read once for all that ask for it (principal.py). It refuses nobody: a
    request without a right statement goes on without one, and only the routes that anyone may ask answer it."""

    def __init__(self, app: ASGIApp, keys: Mapping[str, Ed25519PublicKey], environment: str):
        self.app, self.keys, self.environment = app, keys, environment

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            # Of two statements, neither counts.
            statements = Headers(scope=scope).getlist(HEADER)
            who = read_identity(statements[0], self.keys, self.environment, time.time()) if len(statements) == 1 else None
            if who is not None:
                scope[PRINCIPAL] = who
        await self.app(scope, receive, send)
