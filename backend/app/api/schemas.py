import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class StepIn(BaseModel):
    instructions: str = Field(min_length=1)
    tool_servers: list[str] = Field(default_factory=list)
    max_turns: int = Field(default=10, ge=1, le=50)


# A step carries no position: it is the index in this list. Ordering therefore cannot arrive with
# gaps or duplicates, and reordering in the UI is a plain array move.
class HarnessIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    model: str | None = None
    steps: list[StepIn] = Field(min_length=1)


class StepOut(BaseModel):
    id: uuid.UUID
    position: int
    instructions: str
    tool_servers: list[str]
    max_turns: int

    model_config = {"from_attributes": True}


class HarnessOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    model: str | None
    created_at: datetime
    updated_at: datetime
    steps: list[StepOut]

    model_config = {"from_attributes": True}


class RunLaunchIn(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


class RunOut(BaseModel):
    id: uuid.UUID
    harness_id: uuid.UUID | None
    workflow_id: str
    status: str
    error: str | None
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None

    model_config = {"from_attributes": True}


class RunEventOut(BaseModel):
    seq: int
    kind: str
    step_position: int | None
    payload: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class ConnectionOut(BaseModel):
    provider: str
    email: str
    status: str
    error: str | None
    created_at: datetime
    last_refreshed_at: datetime | None

    model_config = {"from_attributes": True}


class AuthorizeUrlOut(BaseModel):
    authorize_url: str
