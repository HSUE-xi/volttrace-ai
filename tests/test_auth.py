"""Local route and validation tests. Live decisions run in docker-flow.sh."""
import json
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.modules.events.api import app
from backend.modules.events.auth import Login, token_digest

client = TestClient(app)


def test_live_contract_is_current():
    assert json.loads(Path("docs/auth-openapi.json").read_bytes()) == app.openapi()


@pytest.mark.parametrize("path,body", [
    ("/auth/me", None), ("/auth/logout", {}), ("/events", None),
    ("/events/E", None), ("/events/E/history", None), ("/events/E/drafts", None),
    ("/events/E/approvals", {"draft_version": 1}),
    ("/events/E/investigations", None), ("/events/E/evidence", None),
    ("/events/E/investigations", {"investigation_id": "I"}),
    ("/evidence", {}), ("/investigations/I/result", {"status": "failed"}), ("/drafts", {}),
    ("/events/E/rejections", {"draft_version": 1, "reason": "review"}),
    ("/work-orders", None),
])
def test_no_business_route_accepts_unverified_identity(path, body):
    response = client.request("POST" if body is not None else "GET", "/api/v1" + path, json=body,
                              headers={"X-User-Id": "resident", "X-Site-Id": "HOME-001"})
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.headers["Cache-Control"] == "no-store"


def test_invalid_login_does_not_echo_secrets():
    value = secrets.token_urlsafe()
    body = {"user_id": "u", "site_id": "HOME-001", "password": value}
    assert value not in repr(Login(**body))
    for change in [{"role": "resident"}, {"password": value * 8}, {"password": {"text": value}}]:
        response = client.post("/api/v1/auth/login", json=body | change)
        assert response.status_code == 422
        assert value not in response.text
        assert all("input" not in e for e in response.json()["detail"])


def test_token_lookup_is_fixed_size_and_case_sensitive():
    value = secrets.token_urlsafe(32)
    assert len(token_digest(value)) == 32
    assert token_digest("A" + value) != token_digest("a" + value)
    assert client.get("/api/v1/events", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.get("/health").json() == {"mode": "postgres"}
