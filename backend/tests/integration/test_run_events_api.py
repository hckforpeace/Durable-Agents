import pytest

from app.db.projection import RunProjection

pytestmark = pytest.mark.integration


async def seed(sessions, run_id, count: int) -> None:
    projection = RunProjection(sessions)
    for seq in range(1, count + 1):
        await projection.record(run_id, seq, "model.responded", step_position=0, payload={"t": seq})


async def test_events_come_back_in_sequence_order(client, sessions, run_id):
    await seed(sessions, run_id, 3)

    body = (await client.get(f"/runs/{run_id}/events")).json()
    assert [e["seq"] for e in body] == [1, 2, 3]
    assert body[0]["kind"] == "model.responded"
    assert body[0]["step_position"] == 0
    assert body[2]["payload"] == {"t": 3}


async def test_the_cursor_returns_only_what_is_new(client, sessions, run_id):
    await seed(sessions, run_id, 5)

    assert [e["seq"] for e in (await client.get(f"/runs/{run_id}/events?after=3")).json()] == [4, 5]
    # A client fully caught up gets nothing, which is what makes polling cheap.
    assert (await client.get(f"/runs/{run_id}/events?after=5")).json() == []

    await seed(sessions, run_id, 6)
    assert [e["seq"] for e in (await client.get(f"/runs/{run_id}/events?after=5")).json()] == [6]


async def test_a_client_that_missed_many_events_resumes_where_it_left_off(client, sessions, run_id):
    await seed(sessions, run_id, 50)

    caught_up = (await client.get(f"/runs/{run_id}/events?after=7")).json()
    assert [e["seq"] for e in caught_up] == list(range(8, 51))


async def test_the_limit_is_applied_from_the_cursor(client, sessions, run_id):
    await seed(sessions, run_id, 10)

    page = (await client.get(f"/runs/{run_id}/events?after=2&limit=3")).json()
    assert [e["seq"] for e in page] == [3, 4, 5]


async def test_bad_cursors_are_rejected(client, run_id):
    assert (await client.get(f"/runs/{run_id}/events?after=-1")).status_code == 422
    assert (await client.get(f"/runs/{run_id}/events?limit=0")).status_code == 422
    assert (await client.get(f"/runs/{run_id}/events?limit=501")).status_code == 422


async def test_events_for_an_unknown_run_are_not_found(client):
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/runs/{missing}/events")).status_code == 404
