"""PostgreSQL-backed, site-scoped API."""
import asyncio
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.modules.events import auth, decisions, investigations
from backend.modules.events.auth import Current
from backend.modules.telemetry.store import postgres_engine
from infrastructure.runtime import database_url
from shared.contracts import Id
from shared.event_views import Change, EventRow


COLUMNS = """event_id, site_id, asset_id, fault_type, condition_status, workflow_status,
    started_at, opened_at, last_at, recovered_at, observation_count, peak_value,
    rule_snapshot, trigger_message_id, last_message_id,
    (SELECT max(draft_version) FROM drafts d WHERE d.event_id=events.event_id) AS draft_version,
    (SELECT summary FROM drafts d WHERE d.event_id=events.event_id
        ORDER BY draft_version DESC LIMIT 1) AS summary,
    ARRAY(SELECT evidence_id FROM draft_evidence r WHERE r.event_id=events.event_id
        AND r.draft_version=(SELECT max(draft_version) FROM drafts d WHERE d.event_id=events.event_id)
        ORDER BY evidence_id) AS evidence_ids"""


def create_app():
    @asynccontextmanager
    async def lifespan(app):
        app.state.password_slots = asyncio.Semaphore(2)
        app.state.engine = postgres_engine(database_url("api"))
        try:
            async with app.state.engine.connect() as conn:
                if await conn.scalar(text("SELECT current_user")) != "vt_api":
                    raise RuntimeError("API requires its dedicated role")
                await conn.execute(text("SELECT token_digest FROM auth_sessions LIMIT 0"))
            yield
        finally:
            await app.state.engine.dispose()

    app = FastAPI(title="VoltTrace | Authenticated events", lifespan=lifespan)
    app.include_router(auth.router)
    app.include_router(decisions.router)
    app.include_router(investigations.router)

    @app.middleware("http")
    async def private_response(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        errors = [{k: e[k] for k in ("loc", "type", "msg")} for e in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.get("/health")
    async def health():
        return {"mode": "postgres"}

    @app.get("/api/v1/events")
    async def events(actor: Current, asset_id: Id | None = None, fault_type: Id | None = None,
                     condition_status: Literal["active", "recovered"] | None = None,
                     workflow_status: Id | None = None,
                     limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)) -> list[EventRow]:
        args = {"site": actor.identity.site_id, "limit": limit, "offset": offset}
        query = f"SELECT {COLUMNS} FROM events WHERE site_id=:site"
        for column, value in (("asset_id", asset_id), ("fault_type", fault_type),
                              ("condition_status", condition_status), ("workflow_status", workflow_status)):
            if value is not None:
                query += f" AND {column}=:{column}"
                args[column] = value
        query += " ORDER BY opened_at DESC,event_id DESC LIMIT :limit OFFSET :offset"
        rows = await actor.db.execute(text(query), args)
        return [EventRow.model_validate(row) for row in rows.mappings()]

    @app.get("/api/v1/events/{event_id}")
    async def detail(event_id: Id, actor: Current) -> EventRow:
        row = (await actor.db.execute(text(
            f"SELECT {COLUMNS} FROM events WHERE site_id=:site AND event_id=:id"
        ), {"site": actor.identity.site_id, "id": event_id})).mappings().first()
        if row is None:
            raise HTTPException(404, "Unknown event")
        return EventRow.model_validate(row)

    @app.get("/api/v1/events/{event_id}/history")
    async def changes(event_id: Id, actor: Current) -> list[Change]:
        await decisions.event_status(actor, event_id)
        rows = await actor.db.execute(text("""
            SELECT a.action,a.recorded_at FROM audit_logs a JOIN events e USING(event_id)
            WHERE e.site_id=:site AND e.event_id=:id
            AND (a.action LIKE 'condition:%' OR a.action LIKE 'workflow:%')
            ORDER BY a.log_id
        """), {"site": actor.identity.site_id, "id": event_id})
        return [Change.model_validate(row) for row in rows.mappings()]

    return app


app = create_app()
