import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.api.usecases import connections as uc
from app.core import crypto
from app.db.models import ConnectionStatus, OAuthConnection, OAuthState
from tests.conftest import OWNER

pytestmark = pytest.mark.integration

REFRESH_TOKEN = "1//real-refresh-token"


@pytest.fixture(autouse=True)
def google(monkeypatch):
    """Google's token, profile and revoke endpoints. Nothing here touches the network."""
    monkeypatch.setattr(uc.settings, "google_client_id", "test-client-id")
    monkeypatch.setattr(uc.settings, "google_client_secret", "test-client-secret")
    monkeypatch.setattr(uc.settings, "frontend_url", "http://localhost:5173")
    monkeypatch.setattr(crypto.settings, "token_encryption_keys", Fernet.generate_key().decode())
    crypto._fernet.cache_clear()

    calls: dict[str, list[dict]] = {"token": [], "profile": [], "revoke": []}
    behaviour = {"token_status": 200, "refresh_token": REFRESH_TOKEN, "profile_status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/token"):
            calls["token"].append(dict(parse_qs(request.content.decode())))
            if behaviour["token_status"] != 200:
                return httpx.Response(behaviour["token_status"], json={"error": "invalid_grant"})
            body = {"access_token": "ya29.access", "scope": uc.GMAIL_SCOPE, "expires_in": 3599}
            if behaviour["refresh_token"]:
                body["refresh_token"] = behaviour["refresh_token"]
            return httpx.Response(200, json=body)
        if request.url.path.endswith("/revoke"):
            calls["revoke"].append(dict(parse_qs(request.content.decode())))
            return httpx.Response(200)
        calls["profile"].append({"auth": request.headers.get("authorization")})
        if behaviour["profile_status"] != 200:
            return httpx.Response(behaviour["profile_status"], json={"error": "nope"})
        return httpx.Response(200, json={"emailAddress": "pierre@example.com"})

    real = httpx.AsyncClient

    def fake(*args, **kwargs):
        return real(*args, **{**kwargs, "transport": httpx.MockTransport(handler)})

    monkeypatch.setattr(uc.httpx, "AsyncClient", fake)
    yield calls, behaviour
    crypto._fernet.cache_clear()


async def start(client) -> str:
    response = await client.post("/connections/gmail/start")
    assert response.status_code == 200
    query = parse_qs(urlparse(response.json()["authorize_url"]).query)
    return query["state"][0]


async def connections_of(sessions) -> list[OAuthConnection]:
    async with sessions() as session:
        rows = await session.execute(select(OAuthConnection))
        return list(rows.scalars())


async def test_start_returns_an_authorize_url_with_pkce_and_offline_access(client, sessions):
    response = await client.post("/connections/gmail/start")
    url = urlparse(response.json()["authorize_url"])
    query = parse_qs(url.query)

    assert url.netloc == "accounts.google.com"
    assert query["scope"] == [uc.GMAIL_SCOPE]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"][0]

    # The raw state goes to the browser; only its hash is ever stored.
    async with sessions() as session:
        rows = await session.execute(select(OAuthState))
        stored = rows.scalar_one()
    assert stored.owner_id == OWNER
    assert stored.state_hash != query["state"][0]


async def test_the_callback_stores_an_encrypted_token_and_the_mailbox_address(
    client, sessions, google
):
    calls, _ = google
    state = await start(client)

    response = await client.get(
        "/connections/gmail/callback", params={"state": state, "code": "auth-code"}
    )
    assert response.status_code == 303
    assert response.headers["location"] == (
        "http://localhost:5173/settings/connections?gmail=connected"
    )

    connection = (await connections_of(sessions))[0]
    assert connection.owner_id == OWNER
    assert connection.email == "pierre@example.com"
    assert connection.status == ConnectionStatus.CONNECTED
    assert REFRESH_TOKEN not in connection.refresh_token_enc
    assert crypto.decrypt(connection.refresh_token_enc) == REFRESH_TOKEN

    # PKCE: the verifier the state row held has to reach Google, not the challenge.
    assert calls["token"][0]["code_verifier"][0]
    assert calls["profile"][0]["auth"] == "Bearer ya29.access"


async def test_a_state_cannot_be_used_twice(client, sessions):
    state = await start(client)
    first = await client.get(
        "/connections/gmail/callback", params={"state": state, "code": "auth-code"}
    )
    second = await client.get(
        "/connections/gmail/callback", params={"state": state, "code": "auth-code"}
    )

    assert first.headers["location"].endswith("gmail=connected")
    assert second.headers["location"].endswith("gmail=error")
    assert len(await connections_of(sessions)) == 1


async def test_an_expired_state_is_refused(client, sessions):
    state = await start(client)
    async with sessions() as session, session.begin():
        stored = (await session.execute(select(OAuthState))).scalar_one()
        stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    response = await client.get(
        "/connections/gmail/callback", params={"state": state, "code": "auth-code"}
    )
    assert response.headers["location"].endswith("gmail=error")
    assert await connections_of(sessions) == []


async def test_an_unknown_state_connects_nobody(client, sessions):
    response = await client.get(
        "/connections/gmail/callback", params={"state": "forged", "code": "stolen-code"}
    )
    assert response.headers["location"].endswith("gmail=error")
    assert await connections_of(sessions) == []


async def test_a_denied_consent_still_burns_the_state(client, sessions):
    state = await start(client)
    denied = await client.get(
        "/connections/gmail/callback", params={"state": state, "error": "access_denied"}
    )
    assert denied.headers["location"].endswith("gmail=denied")

    async with sessions() as session:
        assert (await session.execute(select(OAuthState))).scalars().all() == []

    # And the state is dead, so a code arriving afterwards cannot ride it.
    late = await client.get(
        "/connections/gmail/callback", params={"state": state, "code": "auth-code"}
    )
    assert late.headers["location"].endswith("gmail=error")


async def test_reconnecting_upserts_the_same_row(client, sessions):
    await client.get(
        "/connections/gmail/callback", params={"state": await start(client), "code": "c1"}
    )
    first = (await connections_of(sessions))[0]

    await client.get(
        "/connections/gmail/callback", params={"state": await start(client), "code": "c2"}
    )
    rows = await connections_of(sessions)
    assert len(rows) == 1
    assert rows[0].id == first.id
    assert rows[0].last_refreshed_at > first.last_refreshed_at


async def test_an_exchange_without_a_refresh_token_stores_nothing(client, sessions, google):
    _, behaviour = google
    behaviour["refresh_token"] = None

    response = await client.get(
        "/connections/gmail/callback", params={"state": await start(client), "code": "auth-code"}
    )
    assert response.headers["location"].endswith("gmail=error")
    assert await connections_of(sessions) == []


async def test_a_failed_profile_lookup_stores_nothing(client, sessions, google):
    _, behaviour = google
    behaviour["profile_status"] = 403

    response = await client.get(
        "/connections/gmail/callback", params={"state": await start(client), "code": "auth-code"}
    )
    assert response.headers["location"].endswith("gmail=error")
    assert await connections_of(sessions) == []


async def test_listing_and_disconnecting(client, sessions, google):
    calls, _ = google
    await client.get(
        "/connections/gmail/callback", params={"state": await start(client), "code": "auth-code"}
    )

    listed = await client.get("/connections")
    assert listed.status_code == 200
    assert [c["email"] for c in listed.json()] == ["pierre@example.com"]
    assert "refresh_token_enc" not in listed.text

    deleted = await client.delete("/connections/gmail")
    assert deleted.status_code == 204
    assert calls["revoke"][0]["token"] == [REFRESH_TOKEN]
    assert await connections_of(sessions) == []
    assert (await client.get("/connections")).json() == []


async def test_a_failed_revoke_still_disconnects(client, sessions, monkeypatch):
    await client.get(
        "/connections/gmail/callback", params={"state": await start(client), "code": "auth-code"}
    )

    def exploding(*args, **kwargs):
        raise httpx.ConnectError("google is down")

    monkeypatch.setattr(uc.httpx, "AsyncClient", exploding)
    assert (await client.delete("/connections/gmail")).status_code == 204
    assert await connections_of(sessions) == []


async def test_another_owners_connection_is_invisible(client, sessions):
    async with sessions() as session, session.begin():
        session.add(
            OAuthConnection(
                owner_id=uuid.uuid4(),
                provider="gmail",
                email="someone.else@example.com",
                refresh_token_enc="opaque",
            )
        )

    assert (await client.get("/connections")).json() == []
    # And disconnecting must not reach across owners either.
    assert (await client.delete("/connections/gmail")).status_code == 204
    assert len(await connections_of(sessions)) == 1


async def connect(client, sessions) -> OAuthConnection:
    await client.get(
        "/connections/gmail/callback", params={"state": await start(client), "code": "auth-code"}
    )
    return (await connections_of(sessions))[0]


async def test_a_refresh_returns_an_access_token_and_stamps_the_row(client, sessions):
    connection = await connect(client, sessions)
    before = connection.last_refreshed_at

    async with sessions() as session:
        stored = await session.get(OAuthConnection, connection.id)
        assert await uc.refresh_access_token(session, stored) == "ya29.access"

    refreshed = (await connections_of(sessions))[0]
    assert refreshed.status == ConnectionStatus.CONNECTED
    assert refreshed.last_refreshed_at >= before


async def test_invalid_grant_marks_the_connection_broken(client, sessions, google):
    _, behaviour = google
    connection = await connect(client, sessions)
    behaviour["token_status"] = 400

    async with sessions() as session:
        stored = await session.get(OAuthConnection, connection.id)
        with pytest.raises(uc.ConnectionBroken):
            await uc.refresh_access_token(session, stored)

    broken = (await connections_of(sessions))[0]
    assert broken.status == ConnectionStatus.BROKEN
    assert broken.error == uc.RECONNECT_REQUIRED
    assert broken.broken_at is not None
    # The token is kept: reconnecting replaces it, and throwing it away would lose the only record
    # of what was revoked.
    assert broken.refresh_token_enc


async def test_a_google_outage_does_not_mark_anything_broken(client, sessions, google):
    _, behaviour = google
    connection = await connect(client, sessions)
    behaviour["token_status"] = 500

    async with sessions() as session:
        stored = await session.get(OAuthConnection, connection.id)
        with pytest.raises(httpx.HTTPStatusError):
            await uc.refresh_access_token(session, stored)

    assert (await connections_of(sessions))[0].status == ConnectionStatus.CONNECTED


async def test_a_broken_connection_is_visible_to_the_ui(client, sessions, google):
    _, behaviour = google
    connection = await connect(client, sessions)
    behaviour["token_status"] = 400
    async with sessions() as session:
        stored = await session.get(OAuthConnection, connection.id)
        with pytest.raises(uc.ConnectionBroken):
            await uc.refresh_access_token(session, stored)

    listed = (await client.get("/connections")).json()
    assert listed[0]["status"] == "broken"
    assert listed[0]["error"] == uc.RECONNECT_REQUIRED


async def test_reconnecting_clears_the_broken_state(client, sessions, google):
    _, behaviour = google
    connection = await connect(client, sessions)
    behaviour["token_status"] = 400
    async with sessions() as session:
        stored = await session.get(OAuthConnection, connection.id)
        with pytest.raises(uc.ConnectionBroken):
            await uc.refresh_access_token(session, stored)

    behaviour["token_status"] = 200
    reconnected = await connect(client, sessions)
    assert reconnected.id == connection.id
    assert reconnected.status == ConnectionStatus.CONNECTED
    assert reconnected.error is None
    assert reconnected.broken_at is None
