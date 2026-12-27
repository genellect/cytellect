"""Test helper: statements of who asks, as the relay signs them for the API of the Web service (cloud/identity.py), by a key that
is made for this run. fixtures/identity-statement.json holds one that the relay's own code signed."""

import base64
import json
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HEADER = "x-cytellect-identity"
LAB, OTHER_LAB = "a0000000-0000-4000-8000-00000000000a", "b0000000-0000-4000-8000-00000000000b"
PERSON, COLLEAGUE, STRANGER = (f"{number}0000000-0000-4000-9000-00000000000{number}" for number in (1, 2, 3))
KEY = Ed25519PrivateKey.generate()


def encoded(value) -> str:
    """base64url of bytes, or of the JSON of anything else."""
    return base64.urlsafe_b64encode(value if isinstance(value, bytes) else json.dumps(value).encode()).rstrip(b"=").decode()


def key_set(**keys: Ed25519PrivateKey) -> str:
    """The value of CYTELLECT_IDENTITY_KEYS for these keys: their public halves, by name."""
    return json.dumps({"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": name, "x": encoded(key.public_key().public_bytes_raw())}
                                for name, key in keys.items()]})


KEYS = key_set(test=KEY)


def signed(header, claims, signer=KEY) -> str:
    text = f"{encoded(header)}.{encoded(claims)}"
    return f"{text}.{encoded(signer.sign(text.encode()))}"


def claims(*, user=PERSON, lab=LAB, role="member", environment="production", begins=None) -> dict:
    begins = int(time.time()) if begins is None else begins
    return {"iss": "cytellect-relay", "aud": f"cytellect-api:{environment}", "sub": user, "lab": lab, "role": role,
            "iat": begins, "exp": begins + 300}


def statement(**about) -> str:
    return signed({"alg": "EdDSA", "kid": "test"}, claims(**about))
