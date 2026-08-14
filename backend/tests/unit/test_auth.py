import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.api import auth
from app.core.config import settings

# The signature is the easy half. These pin the checks past it, each of which stops a token that is
# validly signed but must not be accepted: an expired one, one that is not a user login, and one
# from somebody else's Supabase project.

ISSUER = f"{settings.supabase_url}/auth/v1"
SUB = str(uuid.uuid4())


@pytest.fixture
def key():
    return ec.generate_private_key(ec.SECP256R1())


def token_for(key, **overrides) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": SUB,
        "aud": "authenticated",
        "iss": ISSUER,
        "exp": now + timedelta(minutes=15),
        "iat": now,
    } | overrides
    return jwt.encode(claims, key, algorithm="ES256")


def test_a_valid_token_yields_the_subject(key):
    assert auth.verify(token_for(key), key.public_key())["sub"] == SUB


def test_an_expired_token_is_rejected(key):
    expired = token_for(key, exp=datetime.now(UTC) - timedelta(seconds=30))
    with pytest.raises(jwt.ExpiredSignatureError):
        auth.verify(expired, key.public_key())


def test_a_token_that_is_not_a_user_login_is_rejected(key):
    with pytest.raises(jwt.InvalidAudienceError):
        auth.verify(token_for(key, aud="service_role"), key.public_key())


def test_another_projects_issuer_is_rejected(key):
    with pytest.raises(jwt.InvalidIssuerError):
        auth.verify(
            token_for(key, iss="https://someone-else.supabase.co/auth/v1"), key.public_key()
        )


def test_a_token_signed_by_another_key_is_rejected(key):
    other = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(jwt.InvalidSignatureError):
        auth.verify(token_for(other), key.public_key())


# The public key replayed as an HMAC secret: the classic confusion attack, and the reason algorithms
# is a pinned list rather than whatever the token's own header asks for.
def test_an_hmac_signed_token_is_rejected(key):
    pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    # Signed by hand: PyJWT refuses to *encode* HS256 with a PEM key, but an attacker crafting the
    # bytes directly has no such scruples, and verification is what has to reject it.
    def segment(raw: bytes) -> bytes:
        return base64.urlsafe_b64encode(raw).rstrip(b"=")

    signing_input = b".".join(
        (
            segment(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()),
            segment(json.dumps({"sub": SUB, "aud": "authenticated", "iss": ISSUER}).encode()),
        )
    )
    signature = hmac.new(pem, signing_input, hashlib.sha256).digest()
    forged = b".".join((signing_input, segment(signature))).decode()

    with pytest.raises(jwt.InvalidAlgorithmError):
        auth.verify(forged, key.public_key())
