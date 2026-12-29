"""Dedicated, serial QoS 1 subscriber. Run separately from FastAPI."""
import asyncio
import logging
import os
import signal
import ssl
from pathlib import Path
from threading import Event

import paho.mqtt.client as mqtt
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.exc import IntegrityError

from backend.modules.telemetry.store import MessageConflict, postgres_engine, save
from shared.contracts import Telemetry
from infrastructure.runtime import database_url, tls_context
from backend.modules.events.rules import Policy, load_policy

log = logging.getLogger(__name__)
TOPIC = "telemetry/+/+"


async def receive(engine: AsyncEngine, client: mqtt.Client, msg: mqtt.MQTTMessage,
                  policy: Policy | None = None) -> str:
    if msg.qos != 1:
        log.warning("Ignored unsupported delivery level")
        return "unsupported"
    try:
        if len(msg.payload) > 16384 or msg.retain:
            outcome = "rejected"
        else:
            reading = Telemetry.model_validate_json(msg.payload)
            if msg.topic != reading.topic:
                outcome = "rejected"
            else:
                written = await save(engine, reading, policy)
                outcome = "stored" if written else "duplicate"
    except ValidationError:
        outcome = "rejected"
    except MessageConflict:
        outcome = "conflict"
    except IntegrityError as exc:
        # An unregistered circuit must not block the persistent subscription.
        if getattr(exc.orig, "sqlstate", None) != "23503":
            raise
        outcome = "rejected"

    # Permanent invalid input is discarded. Storage errors propagate before ACK.
    if outcome in {"rejected", "conflict"}:
        log.warning("Discarded telemetry: %s", outcome)
    if client.ack(msg.mid, msg.qos) != mqtt.MQTT_ERR_SUCCESS:
        raise ConnectionError("MQTT acknowledgement failed")
    return outcome


def subscribe(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        raise ConnectionError("Broker refused connection")
    result, _ = client.subscribe(TOPIC, qos=1)
    if result != mqtt.MQTT_ERR_SUCCESS:
        raise ConnectionError("Subscription request failed")


def subscribed(client, userdata, mid, reason_codes, properties):
    if len(reason_codes) != 1 or reason_codes[0].value != 1:
        raise ConnectionError("Broker did not grant QoS 1")
    if os.getenv("VT_HEALTHCHECK"):
        Path("/tmp/volttrace-subscribed").touch()
    print("Subscribed to telemetry at QoS 1", flush=True)


def disconnected(client, userdata, flags, reason_code, properties):
    if os.getenv("VT_HEALTHCHECK"):
        Path("/tmp/volttrace-subscribed").unlink(missing_ok=True)


def consume(client: mqtt.Client, stopping: Event):
    # Stop between deliveries, never in the middle of a transaction or ACK.
    while not stopping.is_set():
        if client.loop(timeout=1.0) == mqtt.MQTT_ERR_SUCCESS:
            continue
        delay = 1
        while not stopping.wait(delay):
            try:
                if client.reconnect() == mqtt.MQTT_ERR_SUCCESS:
                    break
            except OSError:
                pass
            delay = min(delay * 2, 120)


def main():
    policy = load_policy()
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id="volttrace-telemetry-v1",
        clean_session=False, manual_ack=True,
    )
    if os.getenv("VT_CREDENTIALS"):
        client.tls_set_context(tls_context())
        url = database_url("writer")
    else:
        client.tls_set_context(ssl.create_default_context(cafile=os.getenv("MQTT_CA_FILE")))
        client.username_pw_set(os.environ["MQTT_USERNAME"], os.environ["MQTT_PASSWORD"])
        url = os.environ["DATABASE_URL"]
    client.on_connect = subscribe
    client.on_subscribe = subscribed
    client.on_disconnect = disconnected
    stopping = Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    engine = postgres_engine(url)
    with asyncio.Runner() as runner:
        def handle(connection, userdata, message):
            runner.run(asyncio.wait_for(receive(engine, connection, message, policy), timeout=10))

        client.on_message = handle
        try:
            client.connect(os.environ["MQTT_HOST"], port=int(os.getenv("MQTT_PORT", "8883")), keepalive=60)
            consume(client, stopping)
        finally:
            client.disconnect()
            runner.run(engine.dispose())


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        log.error("Subscriber stopped (%s)", type(error).__name__)
        raise SystemExit(1) from None
