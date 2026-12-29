"""Generate repeatable MQTT telemetry flow test batches from a sample payload."""

from copy import deepcopy
from datetime import datetime, timedelta
from uuid import uuid4

__all__ = ["cases"]

_MIN_COUNT = 2
_MAX_COUNT = 1000
_DUPLICATE_RESENDS = 10
_FAULT_TYPE_VALUE = "overcurrent"


def _other_asset_id(asset_id: str) -> str:
    return "CIR-999" if asset_id != "CIR-999" else "CIR-998"


def _conflict_current(current_a: int | float) -> float:
    return round(float(current_a) + 1.0, 6)


def cases(
    sample: dict,
    count: int = 100,
) -> tuple[list[tuple[str, dict]], list[dict]]:
    """Build ordered (topic, payload) publish cases and expected valid payloads.

    Args:
        sample: Telemetry payload template. Not mutated.
        count: Number of valid telemetry records to generate (2..1000).

    Returns:
        A tuple of (publish_messages, expected_payloads):
        - publish_messages: Ordered list of (topic, payload) pairs containing:
          1. First count - 1 valid messages
          2. First valid message re-sent verbatim 10 times
          3. Same message_id as the first valid message with modified current_a (1 time)
          4. Fresh message_id published to a mismatched asset topic (1 time)
          5. Fresh message_id with an extra fault_type field (1 time)
          6. Final (count-th) valid message as an end marker
        - expected_payloads: The count valid payloads expected to be persisted.
    """
    if not isinstance(sample, dict):
        raise TypeError("sample must be a dict")
    if isinstance(count, bool) or not isinstance(count, int) or not (_MIN_COUNT <= count <= _MAX_COUNT):
        raise ValueError(f"count must be an integer between {_MIN_COUNT} and {_MAX_COUNT}")

    site_id = sample.get("site_id")
    asset_id = sample.get("asset_id")
    raw_timestamp = sample.get("timestamp")
    measurements = sample.get("measurements")

    if not isinstance(site_id, str) or not site_id:
        raise ValueError("sample['site_id'] must be a non-empty string")
    if not isinstance(asset_id, str) or not asset_id:
        raise ValueError("sample['asset_id'] must be a non-empty string")
    if not isinstance(raw_timestamp, str):
        raise ValueError("sample['timestamp'] must be an ISO-8601 string")
    if not isinstance(measurements, dict) or "current_a" not in measurements:
        raise ValueError("sample['measurements']['current_a'] is required")

    current_a = measurements["current_a"]
    if isinstance(current_a, bool) or not isinstance(current_a, (int, float)):
        raise ValueError("sample['measurements']['current_a'] must be numeric")

    base_ts = datetime.fromisoformat(raw_timestamp)
    valid_topic = f"telemetry/{site_id}/{asset_id}"

    expected: list[dict] = []
    for seq in range(1, count + 1):
        payload = deepcopy(sample)
        payload["message_id"] = str(uuid4())
        payload["sequence"] = seq
        payload["timestamp"] = (base_ts + timedelta(seconds=seq - 1)).isoformat()
        expected.append(payload)

    messages: list[tuple[str, dict]] = []

    # 1. First count - 1 valid messages
    for payload in expected[:-1]:
        messages.append((valid_topic, deepcopy(payload)))

    # 2. First valid message re-sent verbatim 10 times
    first_payload = expected[0]
    for _ in range(_DUPLICATE_RESENDS):
        messages.append((valid_topic, deepcopy(first_payload)))

    # 3. Same message_id with modified current_a conflict (1 time)
    conflict_payload = deepcopy(first_payload)
    conflict_payload["measurements"]["current_a"] = _conflict_current(current_a)
    messages.append((valid_topic, conflict_payload))

    # 4. Fresh message_id with mismatched asset in topic (1 time)
    mismatch_topic = f"telemetry/{site_id}/{_other_asset_id(asset_id)}"
    mismatch_payload = deepcopy(sample)
    mismatch_payload["message_id"] = str(uuid4())
    mismatch_payload["sequence"] = count + 1
    mismatch_payload["timestamp"] = (base_ts + timedelta(seconds=count)).isoformat()
    messages.append((mismatch_topic, mismatch_payload))

    # 5. Fresh message_id with extra fault_type field (1 time)
    fault_payload = deepcopy(sample)
    fault_payload["message_id"] = str(uuid4())
    fault_payload["sequence"] = count + 2
    fault_payload["timestamp"] = (base_ts + timedelta(seconds=count + 1)).isoformat()
    fault_payload["fault_type"] = _FAULT_TYPE_VALUE
    messages.append((valid_topic, fault_payload))

    # 6. Final (count-th) valid message as end marker
    messages.append((valid_topic, deepcopy(expected[-1])))

    return messages, expected
