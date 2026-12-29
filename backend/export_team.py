"""Generate the team contract from validated examples. Run from the repository root."""
import json
from copy import deepcopy
from pathlib import Path

from fastapi.testclient import TestClient

from backend.team_api import FLOW, SAMPLE, app
from shared.export import MODELS


def as_json(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


BODIES = {
    "/demo/validate": SAMPLE.model_dump(mode="json"),
    "/predict": FLOW["Waveform"],
    "/investigate": {"event_id": "EVT-001", "investigation_id": "INV-001"},
    "/api/v1/drafts": FLOW["Draft"],
    "/api/v1/events/{event_id}/approvals": {"draft_version": 1},
    "/api/v1/events/{event_id}/rejections": {"draft_version": 1, "reason": "請補充歷史量測"},
}


def generate():
    doc = deepcopy(app.openapi())
    examples = []
    with TestClient(app, base_url="http://127.0.0.1:8010") as client:
        for path, methods in doc["paths"].items():
            for method, operation in methods.items():
                route = path.format(asset_id=SAMPLE.asset_id, event_id=FLOW["Event"]["event_id"])
                body = BODIES[path] if method == "post" else None
                response = client.request(method, route, json=body)
                response.raise_for_status()
                status = str(response.status_code)
                operation["x-volttrace-mode"] = (
                    "mock-and-reader" if "Event queries" in operation["tags"] else "mock-only"
                )
                if body is not None:
                    operation["requestBody"]["content"]["application/json"]["example"] = body
                operation["responses"][status]["content"]["application/json"]["example"] = response.json()
                examples.append(dict(method=method.upper(), path=route, body=body,
                                     status=response.status_code, response=response.json()))
    return {
        "openapi.json": doc,
        "http-examples.json": examples,
        "schemas.json": {model.__name__: model.model_json_schema() for model in MODELS},
    }


if __name__ == "__main__":
    dest = Path("docs/api-v0.1")
    dest.mkdir(exist_ok=True)
    for name, data in generate().items():
        (dest / name).write_text(as_json(data), encoding="utf-8", newline="\n")
