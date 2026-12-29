import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.export_team import BODIES, generate
from backend.modules.events.api import app as reader
from backend.team_api import app

client = TestClient(app)
EVENT = "/api/v1/events/EVT-001"


def test_kit_has_current_examples():
    generated = generate()
    for name, content in generated.items():
        assert json.loads((Path("docs/api-v0.1") / name).read_bytes()) == content
    assert len(generated["http-examples.json"]) == 20
    assert len(generated["schemas.json"]) == 9


def test_live_and_mock_contract_match():
    live, mock = reader.openapi(), app.openapi()
    paths = [key for key in live["paths"] if key.startswith("/api/") and key in mock["paths"]]
    assert len(paths) == 10
    for path in paths:
        method = next(iter(mock["paths"][path]))
        real = live["paths"][path][method]
        example = mock["paths"][path][method]
        assert real["security"] == [{"HTTPBearer": []}]
        assert real.get("requestBody") == example.get("requestBody")
        assert example.get("parameters") == real.get("parameters")
        success = "201" if path == "/api/v1/drafts" else "200"
        assert example["responses"][success] == real["responses"][success]
    for model in ["EventRow", "Change", "Investigation", "Evidence", "Draft"]:
        assert live["components"]["schemas"][model] == mock["components"]["schemas"][model]


def test_filters_and_links():
    row = client.get(EVENT).json()
    assert client.get("/api/v1/events?asset_id=CIR-002&condition_status=active").json() == [row]
    for option in ["asset_id=CIR-001", "offset=1", "fault_type=leakage",
                   "condition_status=recovered", "workflow_status=detected"]:
        assert client.get("/api/v1/events?" + option).json() == []
    reading = client.get("/api/v1/assets/CIR-002/latest").json()
    assert row["trigger_message_id"] == reading["message_id"]
    assert client.get(EVENT + "/evidence").json()[0]["source_id"] == reading["message_id"]
    assert client.get(EVENT + "/history").json()[-1]["action"] == "workflow:pending_approval"
    assert client.get("/api/v1/assets/CIR-006/history").json() == []
    assert client.get("/api/v1/assets/CIR-006/latest").status_code == 404


@pytest.mark.parametrize("path,body,status", [
    (EVENT + "/approvals", {"draft_version": 2}, 409),
    (EVENT + "/approvals", {"draft_version": 1, "role": "resident"}, 422),
    (EVENT + "/rejections", {"draft_version": 1, "reason": "  "}, 422),
    ("/api/v1/drafts", BODIES["/api/v1/drafts"] | {"evidence_ids": ["absent"]}, 409),
    ("/demo/validate", BODIES["/demo/validate"] | {"fault_type": "overload"}, 422),
])
def test_errors(path, body, status):
    assert client.post(path, json=body).status_code == status


def test_preview_cannot_change_state():
    before = client.get(EVENT).json()
    assert client.post(EVENT + "/approvals", json={"draft_version": 1}).status_code == 200
    assert client.post(EVENT + "/rejections", json={"draft_version": 1, "reason": "review"}).status_code == 200
    assert client.get(EVENT).json() == before
    assert client.post("/api/v1/work-orders", json={}).status_code == 405
    assert client.get("/health").json()["mode"] == "mock"
    assert client.get("/api/v1/events?limit=101").status_code == 422
    assert client.get("/api/v1/events/bad").status_code == 404
