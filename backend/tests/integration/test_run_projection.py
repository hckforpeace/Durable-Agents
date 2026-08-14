import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models import RunEvent
from app.db.projection import RunProjection

pytestmark = pytest.mark.integration


async def events_for(sessions, run_id) -> list[RunEvent]:
    async with sessions() as session:
        rows = await session.execute(
            select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
        )
        return list(rows.scalars())


async def test_events_are_stored_in_sequence_order(sessions, run_id):
    projection = RunProjection(sessions)
    await projection.record(run_id, 1, "run.started")
    await projection.record(run_id, 2, "step.started", step_position=0)
    await projection.record(run_id, 3, "model.called", step_position=0, payload={"turn": 1})

    stored = await events_for(sessions, run_id)
    assert [(e.seq, e.kind) for e in stored] == [
        (1, "run.started"),
        (2, "step.started"),
        (3, "model.called"),
    ]
    assert stored[2].payload == {"turn": 1}


async def test_recording_the_same_seq_twice_leaves_one_row(sessions, run_id):
    # The at-least-once case: an activity whose write landed but whose acknowledgement died with
    # the worker is retried with the same workflow-assigned seq.
    projection = RunProjection(sessions)
    await projection.record(run_id, 1, "model.called", payload={"turn": 1})
    await projection.record(run_id, 1, "model.called", payload={"turn": 1})

    stored = await events_for(sessions, run_id)
    assert len(stored) == 1
    assert stored[0].payload == {"turn": 1}


async def test_a_duplicate_write_does_not_disturb_the_original_row(sessions, run_id):
    projection = RunProjection(sessions)
    await projection.record(run_id, 1, "model.called", payload={"turn": 1})
    first = (await events_for(sessions, run_id))[0]
    original_id, original_created = first.id, first.created_at

    await projection.record(run_id, 1, "model.called", payload={"turn": 1})

    after = (await events_for(sessions, run_id))[0]
    assert (after.id, after.created_at) == (original_id, original_created)


async def test_the_same_seq_in_a_different_run_is_a_separate_event(sessions, run_id):
    from app.db.models import Run

    other = Run(
        owner_id=settings.dev_owner_id,
        harness_snapshot={"name": "other", "steps": []},
        workflow_id="wf-other",
    )
    async with sessions() as session, session.begin():
        session.add(other)

    projection = RunProjection(sessions)
    await projection.record(run_id, 1, "run.started")
    await projection.record(other.id, 1, "run.started")

    assert len(await events_for(sessions, run_id)) == 1
    assert len(await events_for(sessions, other.id)) == 1
