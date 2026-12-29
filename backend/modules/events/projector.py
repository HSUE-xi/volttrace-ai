"""Project an inserted telemetry row into durable per-rule states in the same transaction."""
import json
from uuid import uuid4

from sqlalchemy import text

from backend.modules.events.rules import Policy, advance
from shared.contracts import Telemetry


async def project(conn, item: Telemetry, policy: Policy):
    now = item.timestamp
    asset = {"site": item.site_id, "asset": item.asset_id}
    rated = await conn.scalar(text("""
        SELECT rated_current_a FROM assets WHERE site_id=:site AND asset_id=:asset
    """), asset)
    for rule in sorted(policy.rules, key=lambda r: r.id):
        key = dict(asset, fault=rule.id)
        await conn.execute(text("""
            INSERT INTO rule_progress(site_id,asset_id,fault_type) VALUES (:site,:asset,:fault)
            ON CONFLICT DO NOTHING
        """), key)
        state = (await conn.execute(text("""
            SELECT last_at,candidate_at,parameters FROM rule_progress
            WHERE site_id=:site AND asset_id=:asset AND fault_type=:fault FOR UPDATE
        """), key)).one()
        if state.last_at is not None and now <= state.last_at:
            continue
        current = await conn.scalar(text("""
            SELECT event_id FROM events WHERE site_id=:site AND asset_id=:asset
            AND fault_type=:fault AND condition_status='active'
        """), key)
        rating = float(rated) if rated is not None and rule.metric == "current_ratio" else None
        params = json.dumps(dict(rule.model_dump(), rated_current_a=rating,
                                 max_gap_seconds=policy.max_gap_seconds))
        since = state.candidate_at if state.parameters == params else None
        value = rule.value(item.measurements, rating)
        step = advance(rule, policy.max_gap_seconds, now, value,
                       active=current is not None, last=state.last_at, since=since)
        await conn.execute(text("""
            UPDATE rule_progress SET last_at=:now, candidate_at=:since, parameters=:params
            WHERE site_id=:site AND asset_id=:asset AND fault_type=:fault
        """), dict(key, now=now, since=step.since, params=params))
        fields = dict(key, now=now, value=value, msg=item.message_id)
        if step.action == "open":
            start = since if rule.hold_seconds else now
            await conn.execute(text("""
                INSERT INTO events(event_id,site_id,asset_id,fault_type,condition_status,
                   opened_at,started_at,last_at,peak_value,observation_count,
                   rule_snapshot,trigger_message_id,last_message_id)
                VALUES (:id,:site,:asset,:fault,'active',:now,:start,:now,
                        :value,1,CAST(:params AS jsonb),:msg,:msg)
            """), dict(fields, id=str(uuid4()), start=start, params=params))
        elif step.action in ("merge", "recover"):
            recovered = step.action == "recover"
            await conn.execute(text("""
                UPDATE events SET condition_status=:condition,last_at=:now,
                    recovered_at=:recovery,peak_value=greatest(peak_value,:value),
                    observation_count=observation_count+1,last_message_id=:msg
                WHERE event_id=:id AND condition_status='active'
            """), dict(fields, id=current, condition="recovered" if recovered else "active",
                       recovery=now if recovered else None))
