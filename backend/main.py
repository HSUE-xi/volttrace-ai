"""Local fixtures only. No external action or production approval route."""
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from shared.contracts import Event, Telemetry

ROOT = Path(__file__).resolve().parents[1]
sample = Telemetry.model_validate_json((ROOT / "shared/examples/telemetry.json").read_bytes())
areas = ["客廳", "廚房", "浴室", "臥室", "陽台", "書房"]
assets = {
    f"CIR-{i:03}": dict(site_id=sample.site_id, asset_id=f"CIR-{i:03}", area=area)
    for i, area in enumerate(areas, 1)
}
fixtures = json.loads((ROOT / "shared/examples/workflow.json").read_bytes())
event = Event.model_validate(fixtures["Event"])
app = FastAPI(title="VoltTrace AI · Mock API", version="0.1.0")
api = "/api/v1"


@app.get("/", include_in_schema=False)
def demo():
    return FileResponse(ROOT / "frontend/demo.html")


@app.get("/health")
def health():
    return {"status": "ok", "mode": "mock"}


@app.get(api + "/sites")
def sites():
    return [{"site_id": sample.site_id, "name": "示範住宅"}]


@app.get(api + "/assets")
def list_assets():
    return list(assets.values())


@app.get(api + "/assets/{asset_id}")
def asset(asset_id: str):
    if asset_id not in assets:
        raise HTTPException(404, "Unknown asset")
    return assets[asset_id]


@app.get(api + "/assets/{asset_id}/history")
def history(asset_id: str) -> list[Telemetry]:
    asset(asset_id)
    return [sample] if asset_id == sample.asset_id else []


@app.get(api + "/events")
def events() -> list[Event]:
    return [event]


@app.get(api + "/events/{event_id}")
def detail(event_id: str) -> Event:
    if event_id != event.event_id:
        raise HTTPException(404, "Unknown event")
    return event


@app.post("/demo/validate")
def validate_measurement(payload: Telemetry):
    return {"topic": payload.topic, "message_id": payload.message_id}
