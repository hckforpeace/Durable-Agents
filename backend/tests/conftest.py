import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.db import get_session
from app.db.models import Base, Run
from app.main import app

# A dedicated database, never the dev one: these tests truncate between cases. The schema is built
# from the models rather than by running the migrations, so a failure here is about the code under
# test; the migrations are verified separately in CI by upgrading an empty database.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    settings.database_url.replace("durable_agents_dev", "durable_agents_test"),
)


@pytest.fixture
async def sessions():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE harnesses, runs RESTART IDENTITY CASCADE"))
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest.fixture
async def client(sessions):
    async def override():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    app.dependency_overrides.clear()


@pytest.fixture
async def run_id(sessions) -> uuid.UUID:
    # run_events has a foreign key to runs, so a row has to exist before anything can be projected
    # against it. Until the API lands, tests stand in for whatever launches the run.
    run = Run(
        owner_id=settings.dev_owner_id,
        harness_snapshot={"name": "test", "steps": []},
        workflow_id=f"wf-{uuid.uuid4()}",
    )
    async with sessions() as session, session.begin():
        session.add(run)
    return run.id
