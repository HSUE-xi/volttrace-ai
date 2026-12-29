import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine

from backend.integrations.mqtt.consumer import consume, receive
from backend.main import sample
from backend.modules.telemetry.store import Base, history


def message(**updates):
    fields = dict(mid=21, qos=1, retain=False, topic=sample.topic,
                  payload=sample.model_dump_json().encode())
    return SimpleNamespace(**(fields | updates))


def test_delivery_and_replay():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite://")
        client = Mock()
        client.ack.return_value = 0
        try:
            with pytest.raises(OperationalError):
                await receive(engine, client, message())
            client.ack.assert_not_called()
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            assert await receive(engine, client, message()) == "stored"
            client.ack.assert_called_once_with(21, 1)
            assert await receive(engine, client, message(mid=22)) == "duplicate"
            altered = sample.model_copy(update={"sequence": 999})
            bad = message(payload=altered.model_dump_json().encode())
            assert await receive(engine, client, bad) == "conflict"
            assert await history(engine, sample.site_id, sample.asset_id) == [sample]
        finally:
            await engine.dispose()
    asyncio.run(run())


@pytest.mark.parametrize("bad", [
    message(payload=b"{}"), message(retain=True), message(payload=b"x" * 16385),
    message(topic="telemetry/HOME-002/CIR-002"),
])
def test_permanent_errors(bad):
    client = Mock()
    client.ack.return_value = 0
    assert asyncio.run(receive(None, client, bad)) == "rejected"
    client.ack.assert_called_once_with(21, 1)


def test_stop_interrupts_reconnect_backoff():
    client, stopping = Mock(), Mock()
    stopping.is_set.side_effect = [False, True]
    client.loop.return_value = 7
    client.reconnect.side_effect = OSError("broker unavailable")
    stopping.wait.side_effect = [False, True]
    consume(client, stopping)
    assert [call.args[0] for call in stopping.wait.call_args_list] == [1, 2]
    client.reconnect.assert_called_once()


def test_reconnect_resumes_consumption():
    client, stopping = Mock(), Mock()
    stopping.is_set.side_effect = [False, False, True]
    client.loop.side_effect = [7, 0]
    stopping.wait.return_value = False
    client.reconnect.return_value = 0
    consume(client, stopping)
    assert client.loop.call_count == 2
    client.reconnect.assert_called_once()
