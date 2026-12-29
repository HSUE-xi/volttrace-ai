"""Authenticated service writes. Each mutation serializes on the parent event."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BeforeValidator, Field
from sqlalchemy import text

from backend.modules.events.auth import Current, Principal
from backend.modules.events.decisions import drafts, event_status
from shared.contracts import Contract, Draft, Evidence, Id, Investigation

router = APIRouter(prefix="/api/v1", tags=["Investigations"])
EVENT = "/events/{event_id}"
EVIDENCE = "investigation_id,evidence_id,source_type,source_id,observed_at,observation"


class Start(Contract):
    investigation_id: Id


class ToolCall(Contract):
    tool_name: Id
    success: bool = Field(strict=True)
    duration_ms: int = Field(strict=True, ge=0, le=2147483647)


class Result(Contract):
    status: Literal["completed", "failed", "review_required"]
    tool_calls: list[ToolCall] = Field(default_factory=list, max_length=100)


def require_service(actor: Principal):
    if actor.identity.member_role != "service":
        raise HTTPException(403, "SERVICE_REQUIRED")


async def transition(actor, event, status):
    await actor.db.execute(text("""
        UPDATE events SET workflow_status=:status WHERE event_id=:event AND site_id=:site
    """), {"event": event, "site": actor.identity.site_id, "status": status})


async def audit(actor, event, action):
    await actor.db.execute(text("""
        INSERT INTO audit_logs(event_id,actor,action) VALUES (:event,:actor,:action)
    """), {"event": event, "actor": actor.identity.user_id, "action": action})


async def lock_investigation(actor, investigation):
    require_service(actor)
    args = {"id": investigation, "site": actor.identity.site_id}
    event = await actor.db.scalar(text("""
        SELECT i.event_id FROM investigations i JOIN events e USING(event_id)
        WHERE i.investigation_id=:id AND e.site_id=:site
    """), args)
    if event is None:
        raise HTTPException(404, "Unknown investigation")
    workflow = await event_status(actor, event, lock=True)
    # Read mutable fields after acquiring the event lock, including on concurrent retries.
    status = await actor.db.scalar(text("""
        SELECT status FROM investigations WHERE investigation_id=:id
    """), args)
    return event, workflow, status


@router.get(EVENT + "/investigations")
async def investigations(event_id: Id, actor: Current) -> list[Investigation]:
    await event_status(actor, event_id)
    rows = await actor.db.execute(text("""
        SELECT i.investigation_id,i.event_id,i.status,
            ARRAY(SELECT tool_name FROM tool_calls t
                  WHERE t.investigation_id=i.investigation_id ORDER BY t.call_id) tools_used
        FROM investigations i JOIN events e USING(event_id)
        WHERE i.event_id=:event AND e.site_id=:site
        ORDER BY i.started_at DESC,i.investigation_id DESC
    """), {"event": event_id, "site": actor.identity.site_id})
    return [Investigation.model_validate(row) for row in rows.mappings()]


@router.get(EVENT + "/evidence")
async def evidence(event_id: Id, actor: Current) -> list[Evidence]:
    await event_status(actor, event_id)
    rows = await actor.db.execute(text(f"""
        SELECT {EVIDENCE} FROM evidence WHERE event_id=:event AND site_id=:site
        ORDER BY observed_at,evidence_id
    """), {"event": event_id, "site": actor.identity.site_id})
    return [Evidence.model_validate(row) for row in rows.mappings()]


@router.post(EVENT + "/investigations", status_code=201)
async def start(event_id: Id, payload: Start, actor: Current) -> Investigation:
    require_service(actor)
    state = await event_status(actor, event_id, lock=True)
    for previous in await investigations(event_id, actor):
        if previous.investigation_id == payload.investigation_id:
            return previous
    if state not in {"detected", "failed", "rejected", "review_required"}:
        raise HTTPException(409, "INVESTIGATION_NOT_ALLOWED")
    if state in {"detected", "failed"}:
        await transition(actor, event_id, "analyzing")
    await transition(actor, event_id, "investigating")
    inserted = await actor.db.scalar(text("""
        INSERT INTO investigations(investigation_id,event_id,status)
        VALUES (:id,:event,'running') ON CONFLICT DO NOTHING RETURNING investigation_id
    """), {"id": payload.investigation_id, "event": event_id})
    if not inserted:
        raise HTTPException(409, "INVESTIGATION_CONFLICT")
    await audit(actor, event_id, "investigation:start:" + inserted)
    return Investigation(investigation_id=inserted, event_id=event_id, status="running", tools_used=[])


@router.post("/evidence", status_code=201)
async def record(payload: Evidence, actor: Current) -> Evidence:
    event, workflow, status = await lock_investigation(actor, payload.investigation_id)
    if payload.source_type != "telemetry" or "\x00" in payload.observation:
        raise HTTPException(422, "INVALID_EVIDENCE")
    try:
        message = UUID(payload.source_id)
    except ValueError:
        raise HTTPException(422, "INVALID_SOURCE_ID") from None
    if str(message) != payload.source_id:
        raise HTTPException(422, "INVALID_SOURCE_ID")
    args = dict(payload.model_dump(), event=event, site=actor.identity.site_id, message=message)
    existing = (await actor.db.execute(text(f"""
        SELECT {EVIDENCE} FROM evidence WHERE evidence_id=:evidence_id
        AND event_id=:event AND site_id=:site
    """), args)).mappings().first()
    if existing:
        if Evidence.model_validate(existing) == payload:
            return payload
        raise HTTPException(409, "EVIDENCE_CONFLICT")
    if status != "running" or workflow != "investigating":
        raise HTTPException(409, "INVESTIGATION_CLOSED")
    inserted = await actor.db.scalar(text("""
        INSERT INTO evidence(investigation_id,evidence_id,event_id,site_id,asset_id,
                             source_type,source_id,message_id,observed_at,observation)
        SELECT :investigation_id,:evidence_id,e.event_id,e.site_id,e.asset_id,
               'telemetry',:source_id,t.message_id,t.observed_at,:observation
        FROM events e JOIN telemetry t USING(site_id,asset_id)
        WHERE e.event_id=:event AND e.site_id=:site AND t.message_id=:message
          AND t.observed_at=:observed_at
        ON CONFLICT DO NOTHING RETURNING evidence_id
    """), args)
    if not inserted:
        raise HTTPException(409, "SOURCE_OR_EVIDENCE_CONFLICT")
    await audit(actor, event, "evidence:" + inserted)
    return payload


@router.post("/investigations/{investigation_id}/result")
async def finish(investigation_id: Id, payload: Result, actor: Current) -> Investigation:
    event, workflow, status = await lock_investigation(actor, investigation_id)
    args = {"id": investigation_id, "status": payload.status}
    if status != "running":
        rows = await actor.db.execute(text("""
            SELECT tool_name,success,duration_ms FROM tool_calls
            WHERE investigation_id=:id ORDER BY call_id
        """), args)
        if status != payload.status or [ToolCall.model_validate(r) for r in rows.mappings()] != payload.tool_calls:
            raise HTTPException(409, "RESULT_CONFLICT")
    else:
        if workflow != "investigating":
            raise HTTPException(409, "INVESTIGATION_CLOSED")
        if payload.status == "completed" and not await actor.db.scalar(text("""
            SELECT EXISTS(SELECT FROM evidence WHERE investigation_id=:id)
        """), args):
            raise HTTPException(409, "MISSING_EVIDENCE")
        if payload.tool_calls:
            await actor.db.execute(text("""
                INSERT INTO tool_calls(investigation_id,tool_name,success,duration_ms)
                VALUES (:id,:tool_name,:success,:duration_ms)
            """), [dict(call.model_dump(), id=investigation_id) for call in payload.tool_calls])
        await actor.db.execute(text("""
            UPDATE investigations SET status=:status WHERE investigation_id=:id
        """), args)
        if payload.status != "completed":
            await transition(actor, event, payload.status)
        await audit(actor, event, f"investigation:{payload.status}:{investigation_id}")
    return Investigation(investigation_id=investigation_id, event_id=event, status=payload.status,
                         tools_used=[call.tool_name for call in payload.tool_calls])


def strict_version(value):
    if isinstance(value, dict) and type(value.get("draft_version")) is not int:
        raise ValueError("Expected integer draft_version")
    return value


@router.post("/drafts", status_code=201)
async def submit_draft(payload: Annotated[Draft, BeforeValidator(strict_version)], actor: Current) -> Draft:
    event, workflow, status = await lock_investigation(actor, payload.investigation_id)
    support, conflicts = sorted(payload.evidence_ids), sorted(payload.conflicting_ids)
    ids = support + conflicts
    if len(set(ids)) != len(ids) or any("\x00" in v for v in [payload.summary, *payload.missing]):
        raise HTTPException(422, "INVALID_DRAFT")
    canonical = payload.model_copy(update={"evidence_ids": support, "conflicting_ids": conflicts})
    previous = await drafts(event, actor)
    latest = previous[0].draft_version if previous else 0
    if previous and previous[0] == canonical:
        return previous[0]
    if payload.draft_version != latest + 1:
        raise HTTPException(409, "DRAFT_VERSION_CONFLICT")
    if (workflow != "investigating" or status != "completed"
            or any(d.investigation_id == payload.investigation_id for d in previous)):
        raise HTTPException(409, "DRAFT_NOT_ALLOWED")
    args = dict(payload.model_dump(), event=event, ids=ids)
    count = await actor.db.scalar(text("""
        SELECT count(*) FROM evidence WHERE event_id=:event AND investigation_id=:investigation_id
            AND evidence_id=ANY(CAST(:ids AS text[]))
    """), args)
    if count != len(ids):
        raise HTTPException(409, "UNKNOWN_EVIDENCE")
    await actor.db.execute(text("""
        INSERT INTO drafts(event_id,draft_version,investigation_id,summary,missing,sufficiency)
        VALUES (:event,:draft_version,:investigation_id,:summary,:missing,:sufficiency)
    """), args)
    await actor.db.execute(text("""
        INSERT INTO draft_evidence(event_id,draft_version,investigation_id,evidence_id,relation)
        VALUES (:event,:version,:investigation,:id,:relation)
    """), [dict(event=event, version=payload.draft_version, investigation=payload.investigation_id,
                id=key, relation=relation) for relation, keys in (("supports", support), ("conflicts", conflicts))
           for key in keys])
    await transition(actor, event, "pending_approval")
    await audit(actor, event, f"draft:v{payload.draft_version}")
    return canonical
