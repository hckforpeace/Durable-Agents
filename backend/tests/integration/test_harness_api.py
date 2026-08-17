import pytest

pytestmark = pytest.mark.integration

PAYLOAD = {
    "name": "research and report",
    "description": "fetch a page then write it up",
    "steps": [
        {"instructions": "Fetch the page.", "tool_servers": ["fetch"]},
        {"instructions": "Write the report.", "tool_servers": ["filesystem"], "max_turns": 4},
    ],
}


async def test_a_created_harness_comes_back_with_positions_assigned(client):
    created = await client.post("/harnesses", json=PAYLOAD)
    assert created.status_code == 201

    body = created.json()
    assert body["name"] == "research and report"
    assert [s["position"] for s in body["steps"]] == [0, 1]
    assert body["steps"][0]["tool_servers"] == ["fetch"]
    assert body["steps"][1]["max_turns"] == 4
    # Not supplied, so the default has to survive the round trip.
    assert body["steps"][0]["max_turns"] == 10

    fetched = await client.get(f"/harnesses/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == body


async def test_steps_are_replaced_wholesale_on_update(client):
    created = (await client.post("/harnesses", json=PAYLOAD)).json()

    updated = await client.put(
        f"/harnesses/{created['id']}",
        json={**PAYLOAD, "name": "renamed", "steps": [{"instructions": "Only step."}]},
    )
    assert updated.status_code == 200

    body = updated.json()
    assert body["name"] == "renamed"
    assert [s["instructions"] for s in body["steps"]] == ["Only step."]
    assert [s["position"] for s in body["steps"]] == [0]


async def test_a_duplicate_name_is_rejected_as_a_conflict(client):
    assert (await client.post("/harnesses", json=PAYLOAD)).status_code == 201
    clash = await client.post("/harnesses", json=PAYLOAD)
    assert clash.status_code == 409


async def test_a_harness_without_steps_is_rejected(client):
    empty = await client.post("/harnesses", json={**PAYLOAD, "steps": []})
    assert empty.status_code == 422


async def test_deleting_a_harness_removes_it(client):
    created = (await client.post("/harnesses", json=PAYLOAD)).json()

    assert (await client.delete(f"/harnesses/{created['id']}")).status_code == 204
    assert (await client.get(f"/harnesses/{created['id']}")).status_code == 404
    assert (await client.get("/harnesses")).json() == []


async def test_unknown_ids_are_not_found(client):
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/harnesses/{missing}")).status_code == 404
    assert (await client.put(f"/harnesses/{missing}", json=PAYLOAD)).status_code == 404
    assert (await client.delete(f"/harnesses/{missing}")).status_code == 404


async def test_the_configured_tool_servers_are_listed(client):
    servers = (await client.get("/tool-servers")).json()
    # gmail has no local command to configure — it is served by the gateway — but a harness has to
    # be able to select it, so the list is the union of both.
    assert servers == ["fetch", "filesystem", "gmail"]
