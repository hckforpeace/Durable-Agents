from fastapi import APIRouter

from app.api.routes.deps import Owner
from app.core.config import settings
from app.mcp.servers import GATEWAY_SERVERS, default_servers

router = APIRouter(prefix="/tool-servers", tags=["tool-servers"])


# Names only. Which servers exist is worker configuration, and their commands, arguments and
# sandbox root have no business reaching a browser. The list is the same for everyone; the token is
# required anyway, because an endpoint that skips auth is a thing to have to explain later.
@router.get("", response_model=list[str])
async def list_tool_servers(owner: Owner) -> list[str]:
    local = default_servers(settings.mcp_sandbox_root, settings.mcp_bin_dir)
    return sorted({*local, *GATEWAY_SERVERS})
