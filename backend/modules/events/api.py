"""Read-only event API for a single locally configured demo site."""
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text

from backend.modules.telemetry.store import postgres_engine
from infrastructure.runtime import database_url
from shared.contracts import Event, Id


class EventRow(Event):
    started_at: datetime | None
    opened_at: datetime
    last_at: datetime | None
    recovered_at: datetime | None
    observation_count: int
    peak_value: float | None
    rule_snapshot: dict | None
    trigger_message_id: UUID | None
    last_message_id: UUID | None


class Change(BaseModel):
    action: str
    recorded_at: datetime


COLUMNS = """event_id, site_id, asset_id, fault_type, condition_status, workflow_status,
    started_at, opened_at, last_at, recovered_at, observation_count, peak_value,
    rule_snapshot, trigger_message_id, last_message_id"""


def create_app():
    @asynccontextmanager
    async def lifespan(app):
        app.state.site = os.environ["VT_SITE_ID"]
        app.state.engine = postgres_engine(database_url("reader"))
        try:
            async with app.state.engine.connect() as conn:
                await conn.execute(text("SELECT event_id FROM events LIMIT 0"))
            yield
        finally:
            await app.state.engine.dispose()

    app = FastAPI(title="VoltTrace | Local event queries", lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {"mode": "postgres", "site_id": app.state.site}

    @app.get("/api/v1/events")
    async def events(asset_id: Id | None = None, fault_type: Id | None = None,
                     condition_status: Literal["active", "recovered"] | None = None,
                     workflow_status: Id | None = None,
                     limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)) -> list[EventRow]:
        args = {"site": app.state.site, "limit": limit, "offset": offset}
        query = f"SELECT {COLUMNS} FROM events WHERE site_id=:site"
        for column, value in (("asset_id", asset_id), ("fault_type", fault_type),
                              ("condition_status", condition_status), ("workflow_status", workflow_status)):
            if value is not None:
                query += f" AND {column}=:{column}"
                args[column] = value
        query += " ORDER BY opened_at DESC,event_id DESC LIMIT :limit OFFSET :offset"
        async with app.state.engine.connect() as conn:
            rows = await conn.execute(text(query), args)
            return [EventRow.model_validate(row) for row in rows.mappings()]

    @app.get("/api/v1/events/{event_id}")
    async def detail(event_id: Id) -> EventRow:
        async with app.state.engine.connect() as conn:
            row = (await conn.execute(text(
                f"SELECT {COLUMNS} FROM events WHERE site_id=:site AND event_id=:id"
            ), {"site": app.state.site, "id": event_id})).mappings().first()
            if row is None:
                raise HTTPException(404, "Unknown event")
            return EventRow.model_validate(row)

    @app.get("/api/v1/events/{event_id}/history")
    async def changes(event_id: Id) -> list[Change]:
        await detail(event_id)
        async with app.state.engine.connect() as conn:
            rows = await conn.execute(text("""
                SELECT a.action,a.recorded_at FROM audit_logs a JOIN events e USING(event_id)
                WHERE e.site_id=:site AND e.event_id=:id
                AND (a.action LIKE 'condition:%' OR a.action LIKE 'workflow:%')
                ORDER BY a.log_id
            """), {"site": app.state.site, "id": event_id})
            return [Change.model_validate(row) for row in rows.mappings()]

    return app


app = create_app()
