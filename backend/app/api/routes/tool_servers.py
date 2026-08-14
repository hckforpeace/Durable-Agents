from fastapi import APIRouter

from app.core.config import settings
from app.mcp.servers import default_servers

router = APIRouter(prefix="/tool-servers", tags=["tool-servers"])


# Names only. Which servers exist is worker configuration, and their commands, arguments and
# sandbox root have no business reaching a browser.
@router.get("", response_model=list[str])
async def list_tool_servers() -> list[str]:
    return sorted(default_servers(settings.mcp_sandbox_root, settings.mcp_bin_dir))
