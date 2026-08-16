from fastapi import APIRouter, status
from fastapi.responses import RedirectResponse

from app.api.routes.deps import Owner, Session
from app.api.schemas import AuthorizeUrlOut, ConnectionOut
from app.api.usecases import connections
from app.core.config import settings

router = APIRouter(prefix="/connections", tags=["connections"])


@router.get("", response_model=list[ConnectionOut])
async def list_connections(session: Session, owner: Owner) -> list[ConnectionOut]:
    return await connections.list_connections(session, owner)


# A POST returning JSON rather than a redirect: the SPA has to send its Authorization header, and a
# header cannot be attached to a top-level navigation. The browser then assigns the URL itself.
@router.post("/gmail/start", response_model=AuthorizeUrlOut)
async def start_gmail(session: Session, owner: Owner) -> AuthorizeUrlOut:
    return AuthorizeUrlOut(authorize_url=await connections.start_gmail_connect(session, owner))


# Unauthenticated by necessity: this is a top-level GET issued by Google, carrying no token. The
# state row is what names the user, and it is the only thing that may.
@router.get("/gmail/callback", include_in_schema=False)
async def gmail_callback(
    session: Session,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    outcome = await connections.complete_gmail_connect(session, state, code, error)
    # Always a redirect back into the app, never a JSON body: the user is looking at a browser tab.
    # The parameter only picks a toast; the page then re-reads the truth over the authenticated API.
    return RedirectResponse(
        f"{settings.frontend_url}/settings/connections?gmail={outcome}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.delete("/gmail", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_gmail(session: Session, owner: Owner) -> None:
    await connections.disconnect_gmail(session, owner)
