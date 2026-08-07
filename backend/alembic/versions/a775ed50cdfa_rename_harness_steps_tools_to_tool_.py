"""rename harness_steps.tools to tool_servers

Revision ID: a775ed50cdfa
Revises: 2b97da44018a
Create Date: 2026-08-07 22:38:17.892705

"""

from collections.abc import Sequence

from alembic import op

revision: str = "a775ed50cdfa"
down_revision: str | Sequence[str] | None = "2b97da44018a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Autogenerate proposed drop-column plus add-column, which silently discards every row's tool
# selection. A rename preserves the data and is what the change actually is.


def upgrade() -> None:
    op.alter_column("harness_steps", "tools", new_column_name="tool_servers")


def downgrade() -> None:
    op.alter_column("harness_steps", "tool_servers", new_column_name="tools")
