"""Synthetic identities confined to a fresh test database and a private tmpfs."""
import json
import os
import secrets
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.modules.events.auth import derive

ROOT = "http://127.0.0.1:58491/api/v1"
TEMP = Path(tempfile.gettempdir())
HOME, OTHER = "HOME-001", "HOME-002"
ACCOUNTS = {"alice": "resident", "bob": "resident", "tech": "electrician",
            "agent": "service", "admin": "admin", "other": "resident"}


def seed():
    # Pipe only salts and derived verifiers to psql. Never send a plaintext credential.
    if sys.stdout.isatty():
        raise RuntimeError("Requires a private psql pipe")
    os.umask(0o077)
    print("BEGIN; INSERT INTO sites VALUES ('HOME-002','Second test home');")
    print("INSERT INTO assets VALUES ('HOME-002','CIR-003','Other circuit',20);")
    for user, role in ACCOUNTS.items():
        password = secrets.token_urlsafe(32)
        salt = secrets.token_bytes(16)
        verifier = derive(password, salt)
        with (TEMP / (user + ".password")).open("x") as f:
            f.write(password)
        print(f"INSERT INTO users(user_id,display_name) VALUES ('{user}','fixture');")
        site = OTHER if user == "other" else HOME
        service = "'HOME-001'" if role == "service" else "NULL"
        if role != "service":
            print(f"INSERT INTO site_members VALUES ('{site}','{user}','{role}');")
        print(f"INSERT INTO auth_accounts(user_id,service_site,salt,password_digest) "
              f"VALUES ('{user}',{service},decode('{salt.hex()}','hex'),decode('{verifier.hex()}','hex'));")
    print("COMMIT;")


def call(path, token=None, body=None, expected=200):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(ROOT + path, data=json.dumps(body).encode() if body is not None else None,
                      headers=headers)
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as exc:
        response = exc
    with response:
        assert response.status == expected, (path, response.status, expected)
        assert response.headers.get("Cache-Control") == "no-store"
        return json.load(response) if response.status != 204 else None


def login(user, site=HOME, expected=200):
    password = (TEMP / (user + ".password")).read_text()
    data = call("/auth/login", body={"site_id": site, "user_id": user, "password": password},
                expected=expected)
    if expected == 200:
        assert data["member_role"] == ACCOUNTS[user] and data["site_id"] == site
        return data["access_token"]


def target(token):
    rows = call("/events?condition_status=active", token)
    assert len(rows) == 1
    return "/events/" + rows[0]["event_id"]


def reject():
    call("/events", expected=401)
    call("/events", secrets.token_urlsafe(32), expected=401)
    login("alice", OTHER, 401)
    a = login("alice")
    assert call("/auth/me", a)["user_id"] == "alice"
    path = target(a)
    assert call(path, a)["draft_version"] == 1
    assert call(path + "/drafts", a)[0]["evidence_ids"] == ["proof1"]
    version = {"draft_version": 1}
    other = login("other", OTHER)
    assert [r["event_id"] for r in call("/events?asset_id=CIR-003", other)] == ["foreign-event"]
    assert call("/events/foreign-event/drafts", other, expected=409)["detail"] == "INCOMPLETE_DRAFT"
    assert call("/events/foreign-event/approvals", other, version, 409)["detail"] == "INCOMPLETE_EVIDENCE"
    for suffix in ["", "/history", "/drafts", "/investigations", "/evidence"]:
        call(path + suffix, other, expected=404)
        call("/events/foreign-event" + suffix, a, expected=404)
    for user in ["tech", "admin", "agent"]:
        token = login(user)
        assert call(path, token)["site_id"] == HOME
        call(path + "/approvals", token, version, 403)
        call(path + "/rejections", token, version | {"reason": "review"}, 403)
    call(path + "/approvals", other, version, 404)
    call(path + "/rejections", other, version | {"reason": "x"}, 404)
    call(path + "/approvals", a, version | {"user_id": "bob"}, 422)
    call(path + "/rejections", a, version | {"reason": "  "}, 422)
    call(path + "/rejections", a, version | {"reason": "bad\x00input"}, 422)
    call(path + "/approvals", a, {"draft_version": True}, 422)
    call(path + "/approvals", a, {"draft_version": 2}, 409)
    assert call("/work-orders", a) == []
    payload = version | {"reason": "補充量測"}
    decision = call(path + "/rejections", a, payload)
    assert decision["decision"] == "reject" and decision["reason"] == payload["reason"]
    assert call(path + "/rejections", a, payload) == decision
    call(path + "/rejections", a, version | {"reason": "different"}, 409)
    call(path + "/approvals", a, version, 409)
    assert call(path, a)["workflow_status"] == "rejected"
    assert call("/work-orders", a) == []
    call("/auth/logout", a, {}, 204)
    call(path, a, expected=401)
    print("PASS: login/logout, roles, two homes, missing evidence blocked, rejected v1 and zero orders")


def approve():
    a = login("alice")
    path = target(a)
    assert [r["draft_version"] for r in call(path + "/drafts", a)] == [2, 1]
    assert call(path, a)["draft_version"] == 2
    assert call(path + "/approvals", a, {"draft_version": 1}, 409)["detail"] == "DRAFT_VERSION_CONFLICT"
    version = {"draft_version": 2}
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: call(path + "/approvals", a, version), range(6)))
    assert all(row == results[0] for row in results)
    assert results[0]["decision"] == "approve"
    call(path + "/rejections", a, version | {"reason": "too late"}, 409)
    call(path + "/approvals", login("bob"), version, 409)
    assert call(path, a)["workflow_status"] == "approved"
    orders = call("/work-orders", a)
    assert len(orders) == 1 and orders[0]["approval_id"] == results[0]["approval_id"]
    assert call("/work-orders", login("other", OTHER)) == []
    assert [r["action"] for r in call(path + "/history", a)][-4:] == [
        "workflow:rejected", "workflow:investigating", "workflow:pending_approval", "workflow:approved"]
    os.umask(0o077)
    with (TEMP / "session-check").open("x") as f:
        json.dump([a, login("tech"), login("bob"), orders, path, results[0]], f)
    print("PASS: stale decision blocked, six concurrent v2 approvals, one persisted order")


def persisted():
    a, tech, bob, orders, path, result = json.loads((TEMP / "session-check").read_text())
    assert call("/work-orders", a) == orders
    assert call(path + "/approvals", a, {"draft_version": 2}) == result
    assert call("/auth/me", tech)["member_role"] == "electrician"
    assert call("/auth/me", bob)["member_role"] == "resident"
    print("PASS: sessions and idempotent replay survived PostgreSQL restart")


def revoked():
    a, tech, bob, *_ = json.loads((TEMP / "session-check").read_text())
    for token in [a, tech, bob]:
        call("/events", token, expected=401)
    for _ in range(5):
        call("/auth/login", body={"site_id": HOME, "user_id": "admin",
                                  "password": secrets.token_urlsafe(32)}, expected=401)
    login("admin", expected=401)
    print("PASS: expired session, disabled account, changed role and login cooldown")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    {"seed": seed, "reject": reject, "approve": approve,
     "persisted": persisted, "revoked": revoked}[sys.argv[1]]()
