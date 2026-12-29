"""Simulation-only telemetry event case generator (僅供模擬使用，不帶事件標籤)."""

from copy import deepcopy
from datetime import datetime, timedelta
from uuid import uuid4

# 僅供模擬測試使用：(current_a, leakage_ma, duration_seconds)，共 29 筆
_SIMULATION_SEGMENTS: tuple[tuple[float, float, int], ...] = (
    (5.0, 1.0, 1),
    (25.0, 1.0, 2),  # 短尖峰（僅模擬）
    (5.0, 1.0, 2),
    (25.0, 1.0, 6),
    (25.0, 45.0, 5),
    (5.0, 45.0, 4),
    (5.0, 1.0, 4),
    (25.0, 1.0, 5),
)


def event_cases(sample: dict, start: datetime) -> list[dict]:
    """Return 29 simulated 1-Hz telemetry records using measurement fields only (僅模擬)."""
    if not isinstance(start, datetime):
        raise TypeError("start must be a datetime instance")
    if start.tzinfo is None or start.utcoffset() is None:
        raise ValueError("start must be timezone-aware; naive datetime is not allowed")

    cases: list[dict] = []
    offset_s = 0

    for current_a, leakage_ma, seconds in _SIMULATION_SEGMENTS:
        for _ in range(seconds):
            record = deepcopy(sample)
            record["message_id"] = str(uuid4())
            record["site_id"] = "HOME-001"
            record["asset_id"] = "CIR-003"
            record["timestamp"] = (start + timedelta(seconds=offset_s)).isoformat()
            record["sequence"] = offset_s + 1

            measurements = record.setdefault("measurements", {})
            measurements["current_a"] = current_a
            measurements["leakage_ma"] = leakage_ma

            cases.append(record)
            offset_s += 1

    return cases
