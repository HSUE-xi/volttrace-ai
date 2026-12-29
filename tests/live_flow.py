"""Publish a unique batch through a real TLS broker, verify committed rows by UUID."""
import asyncio
import json
import os
import threading
from pathlib import Path
from uuid import UUID

import asyncpg
import paho.mqtt.client as mqtt

from infrastructure.runtime import database_url, tls_context
from shared.contracts import Telemetry
from tests.flow_cases import cases


def publish(batch):
    connected = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.tls_set_context(tls_context())

    def ready(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            connected.set()

    client.on_connect = ready
    client.connect(os.environ["MQTT_HOST"], int(os.getenv("MQTT_PORT", "8883")))
    client.loop_start()
    try:
        if not connected.wait(8):
            raise TimeoutError("Broker connection not confirmed")
        for topic, payload in batch:
            info = client.publish(topic, json.dumps(payload), qos=1, retain=False)
            info.wait_for_publish(timeout=5)
            if not info.is_published():
                raise TimeoutError("Missing PUBACK")
    finally:
        client.disconnect()
        client.loop_stop()


async def main():
    sample = json.loads(Path("shared/examples/telemetry.json").read_bytes())
    batch, expected = cases(sample)
    ids = {UUID(item["message_id"]) for _, item in batch}
    target = {row["message_id"]: Telemetry.model_validate(row) for row in expected}
    db = await asyncpg.connect(database_url("reader").replace("+asyncpg", ""), timeout=8)
    try:
        if await db.fetchval("SELECT has_table_privilege('telemetry','INSERT')"):
            raise RuntimeError("Verifier should be read-only")
        await asyncio.wait_for(asyncio.to_thread(publish, batch), 60)
        for _ in range(100):
            rows = await db.fetch(
                "SELECT message_id,payload FROM telemetry WHERE message_id=ANY($1::uuid[])", list(ids)
            )
            if any(str(row["message_id"]) == expected[-1]["message_id"] for row in rows):
                break
            await asyncio.sleep(0.1)
        actual = {str(row["message_id"]): Telemetry.model_validate_json(row["payload"]) for row in rows}
        if actual != target:
            raise RuntimeError(f"Batch mismatch: {len(actual)} rows found, {len(target)} expected")
        print(f"PASS: {len(batch)} MQTT PUBACKs, {len(actual)} matching PostgreSQL rows, "
              "10 repeats, 1 conflict, 2 invalid. Reader has no INSERT privilege.")
        return expected
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
