"""Resident decisions and simulated work orders commit together."""
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field, ValidationError, field_validator
from sqlalchemy import text

from backend.modules.events.auth import Current, Principal
from shared.contracts import Approval, Contract, Draft, Id, Text, WorkOrder

router = APIRouter(prefix="/api/v1")
EVENT = "/events/{event_id}"


class ApproveRequest(Contract):
    draft_version: int = Field(ge=1, strict=True)


class RejectRequest(ApproveRequest):
    reason: Text

    @field_validator("reason")
    @classmethod
    def valid_text(cls, value):
        if "\x00" in value:
            raise ValueError("Invalid reason")
        return value


async def event_status(actor: Principal, event_id: str, *, lock=False):
    sql = "SELECT workflow_status FROM events WHERE event_id=:event AND site_id=:site"
    if lock:
        sql += " FOR UPDATE"
    status = await actor.db.scalar(text(sql), {"event": event_id, "site": actor.identity.site_id})
    if status is None:
        raise HTTPException(404, "Unknown event")
    return status


@router.get(EVENT + "/drafts")
async def drafts(event_id: Id, actor: Current) -> list[Draft]:
    await event_status(actor, event_id)
    rows = await actor.db.execute(text("""
        SELECT d.investigation_id,d.draft_version,d.summary,d.missing,d.sufficiency,
          ARRAY(SELECT evidence_id FROM draft_evidence r WHERE r.event_id=d.event_id
                AND r.draft_version=d.draft_version AND relation='supports' ORDER BY evidence_id) evidence_ids,
          ARRAY(SELECT evidence_id FROM draft_evidence r WHERE r.event_id=d.event_id
                AND r.draft_version=d.draft_version AND relation='conflicts' ORDER BY evidence_id) conflicting_ids
        FROM drafts d JOIN events e USING(event_id)
        WHERE d.event_id=:event AND e.site_id=:site ORDER BY d.draft_version DESC
    """), {"event": event_id, "site": actor.identity.site_id})
    try:
        return [Draft.model_validate(row) for row in rows.mappings()]
    except ValidationError:
        raise HTTPException(409, "INCOMPLETE_DRAFT") from None


async def decide(actor: Principal, event_id: str, version: int, reason: str | None) -> Approval:
    identity = actor.identity
    if identity.member_role != "resident":
        raise HTTPException(403, "RESIDENT_REQUIRED")
    status = await event_status(actor, event_id, lock=True)
    args = {"event": event_id, "site": identity.site_id, "user": identity.user_id,
            "version": version, "decision": "reject" if reason else "approve", "reason": reason}
    latest = await actor.db.scalar(text("""
        SELECT max(draft_version) FROM drafts WHERE event_id=:event
    """), args)
    if latest != version:
        raise HTTPException(409, "DRAFT_VERSION_CONFLICT")
    previous = (await actor.db.execute(text("""
        SELECT approval_id,user_id,decision,reason FROM approvals
        WHERE event_id=:event AND site_id=:site AND draft_version=:version
    """), args)).mappings().first()
    if previous:
        if (previous["user_id"], previous["decision"], previous["reason"]) != (
                identity.user_id, args["decision"], reason):
            raise HTTPException(409, "ALREADY_DECIDED")
        approval_id = previous["approval_id"]
    else:
        if status != "pending_approval":
            raise HTTPException(409, "NOT_PENDING_APPROVAL")
        # Foreign keys tie every citation to the same investigation and event.
        ready = await actor.db.scalar(text("""
            SELECT EXISTS (
                SELECT 1 FROM drafts d JOIN investigations i USING(event_id,investigation_id)
                JOIN draft_evidence r USING(event_id,draft_version,investigation_id)
                JOIN evidence ev USING(event_id,investigation_id,evidence_id)
                WHERE d.event_id=:event AND d.draft_version=:version AND ev.site_id=:site
                  AND i.status='completed' AND r.relation='supports')
        """), args)
        if not ready and not reason:
            raise HTTPException(409, "INCOMPLETE_EVIDENCE")
        approval_id = str(uuid4())
        args.update(approval=approval_id, status="rejected" if reason else "approved")
        await actor.db.execute(text("""
            INSERT INTO approvals(approval_id,event_id,site_id,draft_version,user_id,decision,reason)
            VALUES (:approval,:event,:site,:version,:user,:decision,:reason)
        """), args)
        await actor.db.execute(text("""
            UPDATE events SET workflow_status=:status WHERE event_id=:event AND site_id=:site
        """), args)
        await actor.db.execute(text("""
            INSERT INTO audit_logs(event_id,actor,action) VALUES (:event,:user,:action)
        """), dict(args, action=f"decision:{args['decision']}:v{version}"))
        if not reason:
            await actor.db.execute(text("""
                INSERT INTO work_orders(work_order_id,approval_id,status)
                VALUES (:order_id,:approval,'created')
            """), dict(args, order_id=str(uuid4())))
    return Approval(approval_id=approval_id, event_id=event_id, draft_version=version,
                    decision=args["decision"], reason=reason)


@router.post(EVENT + "/approvals")
async def approve(event_id: Id, payload: ApproveRequest, actor: Current) -> Approval:
    return await decide(actor, event_id, payload.draft_version, None)


@router.post(EVENT + "/rejections")
async def reject(event_id: Id, payload: RejectRequest, actor: Current) -> Approval:
    return await decide(actor, event_id, payload.draft_version, payload.reason)


@router.get("/work-orders")
async def orders(actor: Current) -> list[WorkOrder]:
    rows = await actor.db.execute(text("""
        SELECT w.work_order_id,w.approval_id,w.status FROM work_orders w
        JOIN approvals a USING(approval_id) WHERE a.site_id=:site ORDER BY w.created_at DESC
    """), {"site": actor.identity.site_id})
    return [WorkOrder.model_validate(row) for row in rows.mappings()]
