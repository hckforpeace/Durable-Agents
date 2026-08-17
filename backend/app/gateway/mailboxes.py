import json
import re
import shutil
import tempfile
from pathlib import Path

import structlog

from app.core.config import settings

log = structlog.get_logger()

# The read-only slice of email-agent-mcp's 26 tools. The server advertises send_email,
# reply_to_email, delete_email, delete_folder and create_inbox_rule among others; none of them are
# something a harness step should reach, and gmail.readonly would refuse them at Google anyway.
# Names taken from the server's own tools/list, not guessed — a wrong name is a silently missing
# tool rather than an error.
#
# download_attachment is deliberately out: it is read-only, but it returns base64 inline and a 5 MB
# attachment in a transcript helps nobody.
READ_ONLY_TOOLS = frozenset(
    {
        "list_emails",
        "read_email",
        "search_emails",
        "get_thread",
        "list_attachments",
        "get_mailbox_status",
        "list_mailboxes",
        "list_folders",
    }
)


def safe_key(email: str) -> str:
    # A compatibility contract with someone else's npm package, which is why this tiny function is
    # extracted and tested rather than inlined. Copied from @usejunior/provider-gmail's
    # toFilesystemSafeKey: lowercase, @ becomes -at-, dots become hyphens, and anything left that
    # is not [a-z0-9-] is *dropped* — a plus-addressed mailbox loses the plus rather than gaining a
    # hyphen. Get this wrong and the server reports "mailbox not found" with nothing to go on.
    lowered = email.lower().replace("@", "-at-").replace(".", "-")
    return re.sub(r"[^a-z0-9-]", "", lowered)


def write_mailbox_home(email: str, refresh_token: str) -> Path:
    """Lay out an EMAIL_AGENT_MCP_HOME holding exactly one mailbox, readable only by this user."""
    settings.gateway_mcp_home_root.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="eam-", dir=settings.gateway_mcp_home_root))
    home.chmod(0o700)

    tokens = home / "tokens"
    tokens.mkdir()
    token_file = tokens / f"{safe_key(email)}.json"
    token_file.write_text(
        json.dumps(
            {
                "provider": "gmail",
                "source": "byok",
                "mailboxName": "primary",
                "emailAddress": email,
                "refreshToken": refresh_token,
                "clientId": settings.google_client_id,
                "clientSecret": settings.google_client_secret,
            }
        )
    )
    token_file.chmod(0o600)

    # No send-allowlist.json in this directory, so the server refuses to send even if a write tool
    # ever slipped past the filter above.
    return home


def discard_mailbox_home(home: Path) -> None:
    # Checked against the package before relying on this: saveGmailMailboxMetadata is only ever
    # called from its interactive CLI, never from `serve`, so a refresh token rotated by Google
    # during a session stays in the server's memory and is never written back. Nothing here is
    # worth reading before deleting.
    shutil.rmtree(home, ignore_errors=True)


def sweep_stale_homes() -> None:
    # A SIGKILLed gateway leaves plaintext tokens behind. Nothing else writes here, so anything
    # present at startup is dead by definition.
    root = settings.gateway_mcp_home_root
    if not root.exists():
        return
    for stale in root.glob("eam-*"):
        shutil.rmtree(stale, ignore_errors=True)
        log.info("gateway.stale_home_removed", path=str(stale))
