import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
import structlog
from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ConnectionOut
from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.db.models import ConnectionStatus, OAuthConnection, OAuthState

log = structlog.get_logger()

GMAIL = "gmail"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"

STATE_TTL = timedelta(minutes=10)


async def list_connections(session: AsyncSession, owner_id: uuid.UUID) -> list[ConnectionOut]:
    rows = await session.execute(
        select(OAuthConnection).where(OAuthConnection.owner_id == owner_id)
    )
    return [ConnectionOut.model_validate(c) for c in rows.scalars()]


async def start_gmail_connect(session: AsyncSession, owner_id: uuid.UUID) -> str:
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "google oauth is not configured")

    # There is no scheduler in this project, so expired states are swept opportunistically here.
    # Without it the table only ever grows.
    await session.execute(delete(OAuthState).where(OAuthState.expires_at < datetime.now(UTC)))

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    session.add(
        OAuthState(
            state_hash=hashlib.sha256(state.encode()).hexdigest(),
            owner_id=owner_id,
            provider=GMAIL,
            code_verifier=verifier,
            expires_at=datetime.now(UTC) + STATE_TTL,
        )
    )
    await session.commit()

    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": GMAIL_SCOPE,
        # A refresh token is only issued with both of these, and only on the first consent unless
        # prompt=consent forces the screen again. Reconnecting after a 7-day expiry is exactly that
        # case, so without prompt=consent the second connect silently returns no refresh token.
        "access_type": "offline",
        "prompt": "consent",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


async def consume_state(session: AsyncSession, state: str) -> OAuthState | None:
    # One statement, so it is genuinely single-use: two callbacks racing on the same state produce
    # exactly one winner. Returning the whole row and letting the caller read the owner from it is
    # what keeps the browser from ever naming the user it is connecting.
    row = await session.execute(
        delete(OAuthState)
        .where(
            OAuthState.state_hash == hashlib.sha256(state.encode()).hexdigest(),
            OAuthState.expires_at > datetime.now(UTC),
        )
        .returning(OAuthState)
    )
    consumed = row.scalar_one_or_none()
    await session.commit()
    return consumed


async def complete_gmail_connect(
    session: AsyncSession, state: str | None, code: str | None, error: str | None
) -> str:
    # The state is consumed first and unconditionally, before error or code are looked at: a denied
    # or malformed callback must still burn it, or it stays live for the rest of its TTL.
    consumed = await consume_state(session, state) if state else None
    if consumed is None:
        log.warning("oauth.callback.bad_state", provider=GMAIL)
        return "error"
    if error or not code:
        log.info("oauth.callback.denied", provider=GMAIL, error=error)
        return "denied"

    async with httpx.AsyncClient(timeout=15) as http:
        token_response = await http.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": consumed.code_verifier,
            },
        )
        if token_response.status_code != 200:
            log.error("oauth.exchange.failed", provider=GMAIL, status=token_response.status_code)
            return "error"
        tokens = token_response.json()

        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            log.error("oauth.exchange.no_refresh_token", provider=GMAIL)
            return "error"

        # The address comes from the mailbox we were granted, not from the identity that consented.
        # They are usually the same account and occasionally are not, and it is the mailbox the UI
        # claims to be showing. Costs one GET and adds no scope to the consent screen.
        profile = await http.get(
            PROFILE_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"}
        )
        if profile.status_code != 200:
            log.error("oauth.profile.failed", provider=GMAIL, status=profile.status_code)
            return "error"
        email = profile.json()["emailAddress"]

    # Reconnecting is the same flow as connecting, upserting in place, so the two cannot drift.
    connection = await load_connection(session, consumed.owner_id) or OAuthConnection(
        owner_id=consumed.owner_id, provider=GMAIL
    )
    connection.email = email
    connection.refresh_token_enc = encrypt(refresh_token)
    connection.scopes = tokens.get("scope", GMAIL_SCOPE).split()
    connection.status = ConnectionStatus.CONNECTED
    connection.error = None
    connection.broken_at = None
    connection.last_refreshed_at = datetime.now(UTC)
    session.add(connection)
    await session.commit()

    log.info("oauth.connected", provider=GMAIL, owner_id=str(consumed.owner_id))
    return "connected"


class ConnectionBroken(Exception):
    """The stored grant is dead and only the user can fix it, by consenting again."""


RECONNECT_REQUIRED = "Gmail authorisation expired — reconnect required"


async def refresh_access_token(session: AsyncSession, connection: OAuthConnection) -> str:
    async with httpx.AsyncClient(timeout=15) as http:
        response = await http.post(
            TOKEN_URL,
            data={
                "refresh_token": decrypt(connection.refresh_token_enc),
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "grant_type": "refresh_token",
            },
        )

    # invalid_grant is the only answer that means the grant itself is gone — revoked, expired, or
    # consent withdrawn. Everything else is Google having a bad minute, and marking those broken
    # would turn one upstream blip into a reconnect prompt for every user at once.
    if response.status_code == 400 and response.json().get("error") == "invalid_grant":
        connection.status = ConnectionStatus.BROKEN
        connection.error = RECONNECT_REQUIRED
        connection.broken_at = datetime.now(UTC)
        await session.commit()
        log.warning(
            "oauth.refresh.invalid_grant", provider=GMAIL, owner_id=str(connection.owner_id)
        )
        raise ConnectionBroken(RECONNECT_REQUIRED)

    response.raise_for_status()

    connection.last_refreshed_at = datetime.now(UTC)
    await session.commit()
    return str(response.json()["access_token"])


async def load_connection(
    session: AsyncSession, owner_id: uuid.UUID, provider: str = GMAIL
) -> OAuthConnection | None:
    rows = await session.execute(
        select(OAuthConnection).where(
            OAuthConnection.owner_id == owner_id, OAuthConnection.provider == provider
        )
    )
    return rows.scalar_one_or_none()


async def disconnect_gmail(session: AsyncSession, owner_id: uuid.UUID) -> None:
    connection = await load_connection(session, owner_id)
    if connection is None:
        return

    # Revocation is best effort and the row goes regardless. A disconnect that leaves a live grant
    # in the user's Google account is a lie, but an outage at Google must not block the part the
    # user actually asked for.
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            await http.post(REVOKE_URL, data={"token": decrypt(connection.refresh_token_enc)})
    except Exception as exc:
        log.warning("oauth.revoke.failed", provider=GMAIL, error=str(exc))

    await session.delete(connection)
    await session.commit()
