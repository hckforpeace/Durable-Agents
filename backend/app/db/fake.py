import uuid
from dataclasses import dataclass, field
from typing import Any

from app.domain.types import ToolResult

# The database-side counterpart to FakeToolRegistry. Durability tests keep one instance across
# worker restarts and read `records` to prove a resumed run wrote each event once — the same claim
# the real projection makes with its unique constraint, asserted without a database.


@dataclass
class Recorded:
    run_id: uuid.UUID
    seq: int
    kind: str
    step_position: int | None
    payload: dict[str, Any]


@dataclass
class FakeEventSink:
    records: list[Recorded] = field(default_factory=list)

    def kinds(self) -> list[str]:
        return [r.kind for r in self.records]

    def seqs(self) -> list[int]:
        return [r.seq for r in self.records]

    async def record(
        self,
        run_id: uuid.UUID,
        seq: int,
        kind: str,
        step_position: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self.records.append(
            Recorded(
                run_id=run_id,
                seq=seq,
                kind=kind,
                step_position=step_position,
                payload=dict(payload or {}),
            )
        )


@dataclass
class FakeInvocationStore:
    results: dict[str, ToolResult] = field(default_factory=dict)
    lookups: list[str] = field(default_factory=list)

    async def lookup(self, key: str) -> ToolResult | None:
        self.lookups.append(key)
        return self.results.get(key)

    async def record(self, key: str, run_id: uuid.UUID, name: str, result: ToolResult) -> None:
        self.results.setdefault(key, result)
