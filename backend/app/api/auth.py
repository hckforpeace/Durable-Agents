import uuid
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient, PyJWTError

from app.core.config import settings

# Supabase signs access tokens with a private key that never leaves it and publishes the public half
# as a JWKS. Verification is therefore local: no call to Supabase in the request path, and nothing
# in our environment can mint a token. The legacy HS256 mode is rejected for exactly that reason —
# one shared secret both signs and verifies, so holding it is the ability to forge any user.
#
# The three checks past the signature all block a validly signed token from being accepted wrongly:
#   alg  — pinned, or a forged header picks the algorithm; RS/HS confusion replays the public key
#          as an HMAC secret.
#   aud  — a user access token carries "authenticated". Other tokens this project signs do not, and
#          must not be taken for a login: the legacy anon and service_role keys were themselves
#          JWTs, and a service_role token accepted as a user would be the whole database. (Current
#          publishable and secret keys are opaque `sb_*` strings, not JWTs, so they fail earlier —
#          but the check is what makes that a defence rather than an accident of key format.)
#   iss  — any other Supabase project's tokens are validly signed too, just not by us.

ALGORITHMS = ["ES256"]
AUDIENCE = "authenticated"
LEEWAY = 10


@lru_cache
def jwks_client() -> PyJWKClient:
    # Refetches only on an unknown kid, which is what makes rotation a non-event: Supabase publishes
    # the new key alongside the old one, so tokens already in flight keep validating.
    return PyJWKClient(f"{settings.supabase_url}/auth/v1/.well-known/jwks.json", cache_keys=True)


def verify(token: str, key: Any) -> dict[str, Any]:
    return jwt.decode(
        token,
        key,
        algorithms=ALGORITHMS,
        audience=AUDIENCE,
        issuer=f"{settings.supabase_url}/auth/v1",
        leeway=LEEWAY,
        options={"require": ["exp", "sub", "aud", "iss"]},
    )


bearer = HTTPBearer(auto_error=False)


async def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> uuid.UUID:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    try:
        key = jwks_client().get_signing_key_from_jwt(credentials.credentials).key
        return uuid.UUID(verify(credentials.credentials, key)["sub"])
    except (PyJWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from None
