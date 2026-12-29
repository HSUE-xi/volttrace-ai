"""Transaction-scoped PostgreSQL test, only for native-flow's disposable cluster."""
import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from backend.modules.events.projector import project
from backend.modules.events.rules import load_policy
from backend.modules.telemetry.store import insert_once
from shared.contracts import Telemetry


async def check():
    # The native harness supplies a private Unix socket and a fresh test database.
    engine = create_async_engine("postgresql+asyncpg://", connect_args={
        "host": os.environ["PGHOST"], "port": int(os.environ["PGPORT"]),
        "database": os.environ["PGDATABASE"], "user": os.environ["PGUSER"],
    })
    sample = json.loads(Path("shared/examples/telemetry.json").read_bytes())
    policy = load_policy()
    start = datetime.now(timezone.utc)
    try:
        async with engine.connect() as conn:
            async with conn.begin() as tx:
                for site in ("TEST-A", "TEST-B"):
                    await conn.execute(text("INSERT INTO sites VALUES (:site,'test')"), {"site":site})
                    await conn.execute(text("INSERT INTO assets VALUES (:site,'shared','test',20)"), {"site":site})
                for second, site in [(0,"TEST-A"),(1,"TEST-B"),(2,"TEST-A"),(3,"TEST-B"),
                                     (3,"TEST-A"),(4,"TEST-B")]:
                    item = Telemetry.model_validate(sample | dict(
                        site_id=site, asset_id="shared", message_id=uuid4(),
                        timestamp=start + timedelta(seconds=second),
                        measurements=sample["measurements"] | {"current_a": 25},
                    ))
                    await conn.execute(insert_once(item, "postgresql"))
                    await project(conn, item, policy)
                    result = await conn.execute(text(
                        "SELECT site_id, event_id FROM events WHERE asset_id='shared'"
                    ))
                    ids = dict(result.all())
                    assert len(ids) == (2 if second == 4 else int(second == 3 and site == "TEST-A"))
                assert ids["TEST-A"] != ids["TEST-B"]
                await tx.rollback()
    finally:
        await engine.dispose()
    print("PASS: same circuit in two independent sites, staggered activation and distinct IDs")


if __name__ == "__main__":
    asyncio.run(check())
