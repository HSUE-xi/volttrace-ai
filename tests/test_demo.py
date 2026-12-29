import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)
api = "/api/v1"


def test_demo():
    assert "VoltTrace" in client.get("/").text
    assert client.get("/health").json()["mode"] == "mock"
    assert client.get("/openapi.json").status_code == 200
    assert len(client.get(api + "/assets").json()) == 6
    site, = client.get(api + "/sites").json()
    event, = client.get(api + "/events").json()
    assert client.get(api + "/events/" + event["event_id"]).json() == event
    path = api + "/assets/" + event["asset_id"]
    assert site["site_id"] == client.get(path).json()["site_id"] == event["site_id"]
    sample, = client.get(path + "/history").json()
    assert sample["message_id"] in event["evidence_ids"]
    assert client.post("/demo/validate", json=sample).json()["topic"] == "telemetry/HOME-001/CIR-002"


def test_unknown_ids_and_no_writes():
    for path in ["/events/unknown", "/assets/unknown", "/assets/unknown/history"]:
        assert client.get(api + path).status_code == 404
    assert client.get(api + "/assets/CIR-001/history").json() == []
    assert client.post(api + "/events/EVT-001/approvals").status_code == 404


def test_no_label_leak_or_invalid_sample():
    path = Path(__file__).resolve().parents[1] / "shared/examples/telemetry.json"
    sample = json.loads(path.read_bytes())
    for invalid in [{"fault_type": "arc"}, {"timestamp": "2027-01-01T12:00:00"},
                    {"measurements": dict(sample["measurements"], humidity_pct=110)},
                    {"site_id": "home/+"}, {"asset_id": "#"}]:
        assert client.post("/demo/validate", json=sample | invalid).status_code == 422
