import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import CreateTable

from backend.main import sample
from backend.modules.telemetry.store import (
    Base, MessageConflict, Reading, history, insert_once, postgres_engine, save,
)


def test_postgres_sql():
    engine = postgres_engine("postgresql+asyncpg://localhost/volttrace")
    assert engine.dialect.driver == "asyncpg"
    dialect = postgresql.dialect()
    assert "WITH TIME ZONE" in str(CreateTable(Reading.__table__).compile(dialect=dialect))
    statement = str(insert_once(sample, "postgresql").compile(dialect=dialect))
    assert "ON CONFLICT (message_id) DO NOTHING" in statement
    assert "RETURNING" in statement


def test_replay_and_scope():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite://")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            for seq in range(100):
                item = sample.model_copy(update=dict(
                    message_id=uuid4(), sequence=seq,
                    timestamp=sample.timestamp + timedelta(seconds=seq),
                ))
                assert await save(engine, item)
            for _ in range(10):
                assert not await save(engine, item)
            with pytest.raises(MessageConflict):
                await save(engine, item.model_copy(update={"sequence": 999}))
            assert await save(engine, sample.model_copy(update={"site_id": "HOME-002"}))
            rows = await history(engine, sample.site_id, sample.asset_id)
            assert [r.sequence for r in rows] == list(reversed(range(100)))
            assert await history(engine, sample.site_id, "other") == []
            with pytest.raises(ValueError):
                await history(engine, sample.site_id, sample.asset_id, 0)
        finally:
            await engine.dispose()
    asyncio.run(run())
