"""HTTP-only investigation inputs for a real MQTT event in a clean test project."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from tests.auth_http import TEMP, call, login, target


def parallel(path, token, body, status):
    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(lambda _: call(path, token, body, status), range(4)))
    assert responses.count(responses[0]) == 4
    return responses[0]


def prepare(version):
    agent, resident = login("agent"), login("alice")
    path = target(agent)
    event = call(path, agent)
    key = f"check{version}"
    investigation = path + "/investigations"
    result = f"/investigations/{key}/result"
    initial = {"investigation_id": key}
    if version == 1:
        assert call(investigation, agent) == call(path + "/evidence", agent) == []
        call(investigation, resident, initial, 403)
        call("/events/foreign-event/investigations", agent, initial, 404)
        # An ID collision must roll back both intermediate workflow transitions.
        call(investigation, agent, {"investigation_id": "incomplete"}, 409)
        assert call(path, agent)["workflow_status"] == "detected"
        assert call(path + "/history", agent)[-1]["action"] == "workflow:detected"
    else:
        assert event["workflow_status"] == "rejected"

    started = parallel(investigation, agent, initial, 201)
    assert started == dict(initial, event_id=event["event_id"], status="running", tools_used=[])
    call(investigation, agent, {"investigation_id": "extra"}, 409)
    assert call(path, resident)["workflow_status"] == "investigating"
    complete = {"status": "completed", "tool_calls": [
        {"tool_name": "get_history", "success": True, "duration_ms": 12}]}
    call(result, resident, complete, 403)
    call(result, agent, complete, 409)

    proof = dict(initial, evidence_id=f"proof{version}", source_type="telemetry",
                 source_id=event["trigger_message_id"] if version == 1 else event["last_message_id"],
                 observed_at=event["opened_at"] if version == 1 else event["last_at"],
                 observation=f"Synthetic observation {version}")
    call("/evidence", resident, proof, 403)
    call("/evidence", agent, proof | {"source_type": "unknown"}, 422)
    call("/evidence", agent, proof | {"source_id": str(uuid4())}, 409)
    call("/evidence", agent, proof | {"observed_at": "2000-01-01T00:00:00Z"}, 409)
    other = json.loads((TEMP / "readings.json").read_text())[0]
    assert other["asset_id"] != event["asset_id"]
    call("/evidence", agent, proof | {"source_id": other["message_id"], "observed_at": other["timestamp"]}, 409)
    call("/evidence", agent, proof | {"investigation_id": "incomplete"}, 404)
    saved = parallel("/evidence", agent, proof, 201)
    assert saved == proof
    call("/evidence", agent, proof | {"observation": "overwrite"}, 409)

    draft = dict(initial, draft_version=version, summary=f"Simulated draft v{version}",
                 evidence_ids=[proof["evidence_id"]], conflicting_ids=[], missing=[], sufficiency="medium")
    if version == 2:
        counter = proof | {"evidence_id": "counter", "source_id": event["trigger_message_id"],
                           "observed_at": event["opened_at"], "observation": "Counter observation"}
        call("/evidence", agent, counter, 201)
        draft.update(conflicting_ids=["counter"], missing=["appliance state"])
    call("/drafts", agent, draft, 409)
    final = parallel(result, agent, complete, 200)
    assert final == dict(started, status="completed", tools_used=["get_history"])
    call(result, agent, {"status": "failed"}, 409)
    call("/evidence", agent, proof | {"evidence_id": "late"}, 409)
    call("/drafts", resident, draft, 403)
    call("/drafts", agent, draft | {"investigation_id": "incomplete"}, 404)
    call("/drafts", agent, draft | {"draft_version": version + 1}, 409)
    call("/drafts", agent, draft | {"draft_version": True}, 422)
    call("/drafts", agent, draft | {"evidence_ids": ["unknown"]}, 409)
    call("/drafts", agent, draft | {"evidence_ids": [proof["evidence_id"]] * 2}, 422)
    if version == 2:
        call("/drafts", agent, draft | {"evidence_ids": ["proof1"]}, 409)
        call("/drafts", agent, draft | {"sufficiency": "high"}, 422)
    assert call(path, agent)["workflow_status"] == "investigating"
    assert parallel("/drafts", agent, draft, 201) == draft
    call("/drafts", agent, draft | {"summary": "changed"}, 409)
    assert call(path + "/drafts", resident)[0] == draft
    assert call(investigation, resident)[0] == final
    assert saved in call(path + "/evidence", resident)
    assert call(path, resident)["workflow_status"] == "pending_approval"
    assert call("/work-orders", resident) == []
    print(f"PASS: v{version} via HTTP, provenance, role, isolation, replay and atomic draft checks")


def failures():
    # Exercise failure paths on a different, recovered MQTT event.
    agent = login("agent")
    row = call("/events?condition_status=recovered", agent)[0]
    path = "/events/" + row["event_id"]
    for status in ["failed", "review_required"]:
        key = "case-" + status
        call(path + "/investigations", agent, {"investigation_id": key}, 201)
        call("/investigations/" + key + "/result", agent, {"status": status})
        assert call(path, agent)["workflow_status"] == status
    assert call(path + "/drafts", agent) == []
    print("PASS: failure, retry and human review without a draft or order")


def persisted():
    token = login("alice")
    path = target(token)
    rows = call(path + "/investigations", token)
    assert [r["investigation_id"] for r in rows] == ["check2", "check1"]
    assert all(r["tools_used"] == ["get_history"] and r["status"] == "completed" for r in rows)
    assert {r["evidence_id"] for r in call(path + "/evidence", token)} == {"proof1", "proof2", "counter"}
    latest, first = call(path + "/drafts", token)
    assert first["evidence_ids"] == ["proof1"]
    assert latest["conflicting_ids"] == ["counter"] and latest["evidence_ids"] == ["proof2"]
    assert latest["missing"] == ["appliance state"]
    assert call(path, token)["evidence_ids"] == ["counter", "proof2"]
    print("PASS: persisted investigations, tools, supporting and conflicting evidence, two versions")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    if sys.argv[1] == "first":
        failures()
        prepare(1)
    elif sys.argv[1] == "second":
        prepare(2)
    elif sys.argv[1] == "persisted":
        persisted()
    else:
        raise ValueError("Unknown phase")
