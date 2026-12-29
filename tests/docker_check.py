"""Run inside the test-only probe. State lives in its private tmpfs across restarts."""
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

import asyncpg

from infrastructure.runtime import database_url
from shared.contracts import Telemetry
from tests import live_events, live_flow

PHASE = Path("/tmp/events.json")
EXPECTED = Path("/tmp/readings.json")
SNAPSHOT = Path("/tmp/snapshot.json")


async def snapshot():
    expected = json.loads(EXPECTED.read_text())
    target = {row["message_id"]: Telemetry.model_validate(row) for row in expected}
    assert len(target) == len(expected) == 130
    conn = await asyncpg.connect(database_url("reader").replace("+asyncpg", ""), timeout=8)
    try:
        samples = await conn.fetch("SELECT message_id, payload FROM telemetry")
        assert len(samples) == 130
        assert {str(r["message_id"]): Telemetry.model_validate_json(r["payload"])
                for r in samples} == target
        sql = await conn.fetch("""
            SELECT event_id, condition_status, workflow_status, started_at, opened_at,
                   last_at, recovered_at, trigger_message_id, last_message_id
            FROM events ORDER BY opened_at DESC, event_id DESC
        """)
    finally:
        await conn.close()

    rows = live_events.get("")
    assert len(rows) == len(sql) == 3
    for row, record in zip(rows, sql, strict=True):
        for key, value in record.items():
            if isinstance(value, datetime):
                assert datetime.fromisoformat(row[key]) == value
            else:
                assert row[key] == (None if value is None else str(value))
    data, first, leak = json.loads(PHASE.read_text())
    assert [row["condition_status"] for row in rows] == ["active", "recovered", "recovered"]
    assert rows[0]["recovered_at"] is None
    for row, event_id, offset in [(rows[1], leak, 22), (rows[2], first, 18)]:
        assert row["event_id"] == event_id
        assert datetime.fromisoformat(row["recovered_at"]) == datetime.fromisoformat(data[offset]["timestamp"])
    return {"events": rows, "history": [live_events.get("/" + r["event_id"] + "/history") for r in rows]}


def main(stage):
    if not __debug__:
        raise RuntimeError("Assertions required for integration checks")
    if stage == "start":
        assert live_events.get("") == []
        EXPECTED.write_text(json.dumps(asyncio.run(live_flow.main())))
        live_events.start(PHASE)
    elif stage == "finish":
        batch = live_events.finish(PHASE)
        EXPECTED.write_text(json.dumps(json.loads(EXPECTED.read_text()) + batch))
        SNAPSHOT.write_text(json.dumps(asyncio.run(snapshot())))
    elif stage == "compare":
        assert asyncio.run(snapshot()) == json.loads(SNAPSHOT.read_text())
        print("PASS: 130 exact payloads, 3 matching SQL/HTTP events and unchanged histories after DB restart")
    else:
        raise ValueError("Expected start, finish or compare")


if __name__ == "__main__":
    main(sys.argv[1])
