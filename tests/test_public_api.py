from __future__ import annotations

from collections.abc import Callable, Iterator
from copy import deepcopy
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.main import app

REPO_ROOT = Path(__file__).resolve().parents[1]
TELEMETRY_EXAMPLE_PATH = REPO_ROOT / "shared" / "examples" / "telemetry.json"


def _load_valid_telemetry() -> dict[str, Any]:
    return json.loads(TELEMETRY_EXAMPLE_PATH.read_text(encoding="utf-8"))


def _missing_required_field(payload: dict[str, Any]) -> dict[str, Any]:
    invalid = deepcopy(payload)
    invalid.pop("site_id")
    return invalid


def _negative_current(payload: dict[str, Any]) -> dict[str, Any]:
    invalid = deepcopy(payload)
    invalid["measurements"]["current_a"] = -1.5
    return invalid


def _non_uuid_message_id(payload: dict[str, Any]) -> dict[str, Any]:
    invalid = deepcopy(payload)
    invalid["message_id"] = "not-a-valid-uuid"
    return invalid


def _nested_fault_type(payload: dict[str, Any]) -> dict[str, Any]:
    invalid = deepcopy(payload)
    invalid["measurements"]["fault_type"] = "arc_fault"
    return invalid


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def valid_telemetry() -> dict[str, Any]:
    return _load_valid_telemetry()


def test_demo_validate_accepts_valid_telemetry(
    client: TestClient,
    valid_telemetry: dict[str, Any],
) -> None:
    response = client.post("/demo/validate", json=valid_telemetry)

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, dict)

    expected_topic = f"telemetry/{valid_telemetry['site_id']}/{valid_telemetry['asset_id']}"
    expected_message_id = valid_telemetry["message_id"]

    assert body["topic"] == expected_topic
    assert body["message_id"] == expected_message_id


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(_missing_required_field, id="missing_field"),
        pytest.param(_negative_current, id="negative_current"),
        pytest.param(_non_uuid_message_id, id="non_uuid"),
        pytest.param(_nested_fault_type, id="nested_fault_type"),
    ],
)
def test_demo_validate_rejects_invalid_telemetry(
    client: TestClient,
    valid_telemetry: dict[str, Any],
    mutate: Callable[[dict[str, Any]], dict[str, Any]],
) -> None:
    invalid_payload = mutate(valid_telemetry)

    response = client.post("/demo/validate", json=invalid_payload)

    assert response.status_code == 422


def test_demo_validate_repeated_calls_do_not_change_events(
    client: TestClient,
    valid_telemetry: dict[str, Any],
) -> None:
    before_response = client.get("/api/v1/events")
    assert before_response.status_code == 200
    before_events = before_response.json()

    second_payload = deepcopy(valid_telemetry)
    second_payload["message_id"] = str(uuid4())

    for payload in (valid_telemetry, valid_telemetry, second_payload):
        validate_response = client.post("/demo/validate", json=payload)
        assert validate_response.status_code == 200

    after_response = client.get("/api/v1/events")
    assert after_response.status_code == 200
    assert after_response.json() == before_events
