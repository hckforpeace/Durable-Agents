"""add owner to harnesses and runs

Revision ID: c1e7a4b9d206
Revises: 4ef6c8442aa6
Create Date: 2026-08-14 15:20:41.118902

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.config import settings

revision: str = "c1e7a4b9d206"
down_revision: str | Sequence[str] | None = "4ef6c8442aa6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Added nullable, backfilled, then made NOT NULL: rows already exist, and there is no user to
# attribute them to yet. Everything authored before login lands on the dev owner.


def upgrade() -> None:
    for table in ("harnesses", "runs"):
        op.add_column(table, sa.Column("owner_id", sa.UUID(), nullable=True))
        op.execute(
            sa.text(f"UPDATE {table} SET owner_id = :owner").bindparams(owner=settings.dev_owner_id)
        )
        op.alter_column(table, "owner_id", nullable=False)
        op.create_index(op.f(f"ix_{table}_owner_id"), table, ["owner_id"])

    op.drop_constraint("harnesses_name_key", "harnesses", type_="unique")
    op.create_unique_constraint("uq_harnesses_owner_id_name", "harnesses", ["owner_id", "name"])


def downgrade() -> None:
    op.drop_constraint("uq_harnesses_owner_id_name", "harnesses", type_="unique")
    op.create_unique_constraint("harnesses_name_key", "harnesses", ["name"])

    for table in ("harnesses", "runs"):
        op.drop_index(op.f(f"ix_{table}_owner_id"), table_name=table)
        op.drop_column(table, "owner_id")
