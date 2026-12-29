"""Two phases separated by a real consumer restart, with a local HTTP reader."""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from functools import cache
from uuid import uuid4

from tests.event_cases import event_cases
from tests.live_flow import publish
from tests.auth_http import login

BASE = "http://127.0.0.1:58491/api/v1/events"
TOPIC = "telemetry/HOME-001/CIR-003"


resident = cache(login)


def get(path):
    req = Request(BASE + path, headers={"Authorization": "Bearer " + resident("alice")})
    with urlopen(req, timeout=3) as result:
        return json.load(result)


def wait_for(target):
    for _ in range(100):
        rows = get("?asset_id=CIR-003")
        if rows and rows[0]["last_message_id"] == target:
            return rows
        time.sleep(.1)
    raise TimeoutError("Event projection did not reach expected last sample")


def start(path):
    sample = json.loads(Path("shared/examples/telemetry.json").read_bytes())
    data = event_cases(sample, datetime.now(timezone.utc).replace(microsecond=0))
    # A spike and exactly three high samples cannot prove a three-second duration.
    publish([(TOPIC, row) for row in data[:17]])
    leakage, first = wait_for(data[16]["message_id"])
    assert first["fault_type"] == "overload" and leakage["fault_type"] == "leakage"
    assert first["trigger_message_id"] == data[8]["message_id"]
    assert leakage["trigger_message_id"] == data[13]["message_id"]
    assert first["condition_status"] == leakage["condition_status"] == "active"
    path.write_text(json.dumps([data, first["event_id"], leakage["event_id"]]))
    print("PASS: spike suppressed, two independent active faults, recovery pending")


def finish(path):
    data, first_id, leak_id = json.loads(path.read_text())
    # First packet replays the recovery candidate; second has an older timestamp.
    late = dict(data[15], message_id=str(uuid4()))
    publish([(TOPIC, row) for row in [data[16], late, *data[17:]]])
    second, leak, first = wait_for(data[-1]["message_id"])
    assert first["event_id"] == first_id and leak["event_id"] == leak_id
    assert first["last_message_id"] == data[18]["message_id"]
    assert leak["last_message_id"] == data[22]["message_id"]
    assert first["condition_status"] == leak["condition_status"] == "recovered"
    assert second["condition_status"] == "active" and second["event_id"] != first_id
    assert second["trigger_message_id"] == data[27]["message_id"]
    assert [first["observation_count"], leak["observation_count"], second["observation_count"]] == [11,10,2]
    assert first["peak_value"] == 1.25 and leak["peak_value"] == 45
    assert get("?condition_status=active&fault_type=overload") == [second]
    assert get("?condition_status=recovered&limit=1&offset=1") == [first]
    assert get("/" + first_id) == first and first["workflow_status"] == "detected"
    assert [r["action"] for r in get("/" + first_id + "/history")] == [
        "condition:active", "workflow:detected", "condition:recovered"]
    for path, status in [("/missing",404), ("?limit=0",422), ("?condition_status=invalid",422)]:
        try:
            get(path)
        except HTTPError as exc:
            assert exc.code == status
        else:
            raise AssertionError("Invalid query accepted")
    print("PASS: 31 MQTT deliveries -> 30 unique readings -> 3 events; "
          "2 recovered, 1 active, replay/late data ignored, real HTTP queries validated")
    return [*data, late]


if __name__ == "__main__":
    {"start": start, "finish": finish}[sys.argv[1]](Path(sys.argv[2]))
