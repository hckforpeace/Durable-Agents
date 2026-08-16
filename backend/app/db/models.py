import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    ARRAY,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ConnectionStatus(StrEnum):
    CONNECTED = "connected"
    BROKEN = "broken"


TERMINAL_RUN_STATUSES = {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def _owner_id() -> Mapped[uuid.UUID]:
    # The `sub` of a Supabase access token. No foreign key: users live in Supabase's database, not
    # ours, so nothing here can reference them and a deleted user leaves rows behind by design.
    return mapped_column(UUID(as_uuid=True), index=True)


class Harness(Base):
    __tablename__ = "harnesses"
    # Names are unique per owner, not globally, or the second user to author "Research report"
    # collides with the first — and learns that the first exists.
    __table_args__ = (UniqueConstraint("owner_id", "name"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_id: Mapped[uuid.UUID] = _owner_id()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    model: Mapped[str | None] = mapped_column(String(100), default=None)
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    steps: Mapped[list["HarnessStep"]] = relationship(
        back_populates="harness",
        cascade="all, delete-orphan",
        order_by="HarnessStep.position",
        lazy="selectin",
    )


class HarnessStep(Base):
    __tablename__ = "harness_steps"
    __table_args__ = (UniqueConstraint("harness_id", "position"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    harness_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("harnesses.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    instructions: Mapped[str] = mapped_column(Text)
    tool_servers: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    max_turns: Mapped[int] = mapped_column(Integer, default=10)

    harness: Mapped[Harness] = relationship(back_populates="steps")


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    # Copied from the harness at launch rather than joined through harness_id: that foreign key is
    # SET NULL on delete, so a run outlives its harness and would otherwise lose its owner.
    owner_id: Mapped[uuid.UUID] = _owner_id()
    harness_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("harnesses.id", ondelete="SET NULL"), index=True
    )
    # Frozen copy of the harness and its tool schemas at launch, so editing a harness never
    # mutates a run in flight and a resumed run replays against what it actually started with.
    harness_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    workflow_id: Mapped[str] = mapped_column(String(255), unique=True)
    temporal_run_id: Mapped[str | None] = mapped_column(String(255), default=None)
    status: Mapped[RunStatus] = mapped_column(String(20), default=RunStatus.PENDING, index=True)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = _created_at()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    steps: Mapped[list["RunStep"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="RunStep.position",
        lazy="selectin",
    )


class RunStep(Base):
    __tablename__ = "run_steps"
    __table_args__ = (UniqueConstraint("run_id", "position"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    status: Mapped[StepStatus] = mapped_column(String(20), default=StepStatus.PENDING)
    summary: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    run: Mapped[Run] = relationship(back_populates="steps")


class RunEvent(Base):
    __tablename__ = "run_events"
    # seq is assigned by the workflow, not the database, so it survives replay unchanged. The
    # unique constraint is what makes record_event idempotent: a retry upserts the same row
    # instead of duplicating it. Its index also serves the UI's `seq > cursor` polling query.
    __table_args__ = (UniqueConstraint("run_id", "seq"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(Integer)
    step_position: Mapped[int | None] = mapped_column(Integer, default=None)
    kind: Mapped[str] = mapped_column(String(50))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = _created_at()


class OAuthConnection(Base):
    __tablename__ = "oauth_connections"
    # One mailbox per user per provider, which is what makes reconnecting an upsert rather than a
    # deduplication problem. There is no `disconnected` status either: disconnected is no row.
    __table_args__ = (UniqueConstraint("owner_id", "provider"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    owner_id: Mapped[uuid.UUID] = _owner_id()
    provider: Mapped[str] = mapped_column(String(30))
    # From Gmail's own getProfile, not from the access token's identity: it is the address of the
    # mailbox we were actually granted, which is what the UI claims it is showing.
    email: Mapped[str] = mapped_column(String(320))
    refresh_token_enc: Mapped[str] = mapped_column(Text)
    # Which key in TOKEN_ENCRYPTION_KEYS encrypted the row. One column, free now and expensive to
    # add once there are rows to backfill.
    key_version: Mapped[int] = mapped_column(Integer, default=1)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    status: Mapped[ConnectionStatus] = mapped_column(
        String(20), default=ConnectionStatus.CONNECTED
    )
    error: Mapped[str | None] = mapped_column(Text, default=None)
    broken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    created_at: Mapped[datetime] = _created_at()
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )


class OAuthState(Base):
    __tablename__ = "oauth_states"

    # The callback arrives as a top-level GET from Google with no Authorization header, so this row
    # is the only thing tying it back to the user who started the flow. Only the hash is stored: a
    # leaked database dump must not yield usable states. Consumed by a single DELETE ... RETURNING,
    # which is what makes it genuinely single-use under a race.
    id: Mapped[uuid.UUID] = _uuid_pk()
    state_hash: Mapped[str] = mapped_column(String(64), unique=True)
    owner_id: Mapped[uuid.UUID] = _owner_id()
    provider: Mapped[str] = mapped_column(String(30))
    code_verifier: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = _created_at()


class ToolInvocation(Base):
    __tablename__ = "tool_invocations"

    # The key is derived by the workflow from the run, step, turn and tool call id, so a replayed
    # or retried activity computes the same one. Finding a row means this exact call already ran:
    # the stored result is returned instead of hitting the tool a second time.
    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(200), unique=True)
    tool_call_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    is_error: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _created_at()
