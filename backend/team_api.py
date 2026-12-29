"""Local API contract fixture: no external calls, authentication or persistent writes."""
import json
from datetime import timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import Field

from shared import contracts as c
from shared.event_views import Change, EventRow

EXAMPLES = Path(__file__).resolve().parents[1] / "shared/examples"
SAMPLE = c.Telemetry.model_validate_json((EXAMPLES / "telemetry.json").read_bytes())
FLOW = json.loads((EXAMPLES / "workflow.json").read_bytes())
T = SAMPLE.timestamp
SNAPSHOT = dict(id="overload", metric="current_ratio", above=1.1, hold_seconds=3,
                recover_below=0.95, recovery_seconds=2, max_gap_seconds=2, rated_current_a=10)
EVENT = EventRow(**FLOW["Event"], started_at=T - timedelta(seconds=3), opened_at=T,
                 last_at=T, recovered_at=None, observation_count=1, peak_value=1.25,
                 rule_snapshot=SNAPSHOT, trigger_message_id=SAMPLE.message_id,
                 last_message_id=SAMPLE.message_id)
HISTORY = [Change(action=action, recorded_at=T + timedelta(seconds=i)) for i, action in
           enumerate(["condition:active", "workflow:detected", "workflow:analyzing",
                      "workflow:investigating", "workflow:pending_approval"])]
BASE = "/api/v1"
EVENT_PATH = BASE + "/events/{event_id}"
ASSET_PATH = BASE + "/assets/{asset_id}"
NOT_FOUND = {404: {"description": "Unknown fixture ID"}}
CONFLICT = {**NOT_FOUND, 409: {"description": "Stale draft or invalid reference"}}


class Site(c.Contract):
    site_id: c.Id
    name: str


class Asset(c.Located):
    area: str
    rated_current_a: float | None


class Appliance(c.Contract):
    appliance_id: c.Id
    name: str
    running: bool | None


class Validation(c.Contract):
    message_id: UUID
    topic: str


class InvestigationRequest(c.Contract):
    event_id: c.Id
    investigation_id: c.Id


class ApproveRequest(c.Contract):
    draft_version: int = Field(ge=1, strict=True)


class RejectRequest(ApproveRequest):
    reason: c.Text


AREAS = ["客廳", "廚房", "浴室", "臥室", "陽台", "書房"]
ASSETS = {f"CIR-{i:03}": Asset(site_id=SAMPLE.site_id, asset_id=f"CIR-{i:03}", area=name,
                             rated_current_a=10 if i == 2 else 20)
          for i, name in enumerate(AREAS, 1)}


def require_event(event_id: str):
    if event_id != EVENT.event_id:
        raise HTTPException(404, "Unknown event")


def require_asset(asset_id: str):
    if asset_id not in ASSETS:
        raise HTTPException(404, "Unknown asset")
    return ASSETS[asset_id]


def check_version(event_id: str, version: int):
    require_event(event_id)
    if version != EVENT.draft_version:
        raise HTTPException(409, "DRAFT_VERSION_CONFLICT")


app = FastAPI(
    title="VoltTrace AI · API v0.1 · Mock", version="0.1.0",
    description="Local synthetic examples only. All POSTs are independent previews. "
                "Only 'Event queries' also exist on the PostgreSQL reader.",
    servers=[{"url": "http://127.0.0.1:8010", "description": "Local mock only"}],
)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type"])


@app.get("/health", tags=["Mock"])
def health() -> dict[str, str]:
    return {"mode": "mock", "site_id": SAMPLE.site_id}


@app.post("/demo/validate", tags=["Mock"])
def validate(payload: c.Telemetry) -> Validation:
    return Validation(message_id=payload.message_id, topic=payload.topic)


@app.get(BASE + "/sites", tags=["Asset fixtures"])
def sites() -> list[Site]:
    return [Site(site_id=SAMPLE.site_id, name="示範住宅")]


@app.get(BASE + "/assets", tags=["Asset fixtures"])
def assets() -> list[Asset]:
    return list(ASSETS.values())


@app.get(ASSET_PATH, tags=["Asset fixtures"], responses=NOT_FOUND)
def asset(asset_id: c.Id) -> Asset:
    return require_asset(asset_id)


@app.get(ASSET_PATH + "/history", tags=["Asset fixtures"], responses=NOT_FOUND)
def history(asset_id: c.Id, limit: int = Query(100, ge=1, le=1000)) -> list[c.Telemetry]:
    require_asset(asset_id)
    return [SAMPLE][:limit] if asset_id == SAMPLE.asset_id else []


@app.get(ASSET_PATH + "/latest", tags=["Asset fixtures"], responses=NOT_FOUND)
def latest(asset_id: c.Id) -> c.Telemetry:
    require_asset(asset_id)
    if asset_id != SAMPLE.asset_id:
        raise HTTPException(404, "No measurements")
    return SAMPLE


@app.get(ASSET_PATH + "/appliances", tags=["Asset fixtures"], responses=NOT_FOUND)
def appliances(asset_id: c.Id) -> list[Appliance]:
    require_asset(asset_id)
    if asset_id != SAMPLE.asset_id:
        return []
    return [Appliance(appliance_id="APP-001", name="微波爐", running=None)]


@app.get(BASE + "/events", tags=["Event queries"])
def events(asset_id: c.Id | None = None, fault_type: c.Id | None = None,
           condition_status: Literal["active", "recovered"] | None = None,
           workflow_status: c.Id | None = None, limit: int = Query(50, ge=1, le=100),
           offset: int = Query(0, ge=0)) -> list[EventRow]:
    if any(v is not None and v != actual for v, actual in (
        (asset_id, EVENT.asset_id), (fault_type, EVENT.fault_type),
        (condition_status, EVENT.condition_status), (workflow_status, EVENT.workflow_status)
    )):
        return []
    return [EVENT][offset:offset + limit]


@app.get(EVENT_PATH, tags=["Event queries"], responses=NOT_FOUND)
def detail(event_id: c.Id) -> EventRow:
    require_event(event_id)
    return EVENT


@app.get(EVENT_PATH + "/history", tags=["Event queries"], responses=NOT_FOUND)
def changes(event_id: c.Id) -> list[Change]:
    require_event(event_id)
    return HISTORY


@app.get(EVENT_PATH + "/investigations", tags=["Investigation fixtures"], responses=NOT_FOUND)
def investigations(event_id: c.Id) -> list[c.Investigation]:
    require_event(event_id)
    return [c.Investigation.model_validate(FLOW["Investigation"])]


@app.get(EVENT_PATH + "/evidence", tags=["Investigation fixtures"], responses=NOT_FOUND)
def evidence(event_id: c.Id) -> list[c.Evidence]:
    require_event(event_id)
    return [c.Evidence.model_validate(FLOW["Evidence"])]


@app.get(EVENT_PATH + "/drafts", tags=["Investigation fixtures"], responses=NOT_FOUND)
def drafts(event_id: c.Id) -> list[c.Draft]:
    require_event(event_id)
    return [c.Draft.model_validate(FLOW["Draft"])]


@app.post(BASE + "/drafts", tags=["Investigation fixtures"], responses=CONFLICT, status_code=201)
def submit_draft(payload: c.Draft) -> c.Draft:
    if payload.investigation_id != FLOW["Investigation"]["investigation_id"]:
        raise HTTPException(404, "Unknown investigation")
    if set(payload.evidence_ids + payload.conflicting_ids) - set(EVENT.evidence_ids):
        raise HTTPException(409, "UNKNOWN_EVIDENCE")
    return payload


@app.post(EVENT_PATH + "/approvals", tags=["Decision previews"], responses=CONFLICT)
def approve(event_id: c.Id, payload: ApproveRequest) -> c.Approval:
    check_version(event_id, payload.draft_version)
    return c.Approval.model_validate(FLOW["Approval"])


@app.post(EVENT_PATH + "/rejections", tags=["Decision previews"], responses=CONFLICT)
def reject(event_id: c.Id, payload: RejectRequest) -> c.Approval:
    check_version(event_id, payload.draft_version)
    return c.Approval(approval_id="APR-002", event_id=event_id, decision="reject",
                      draft_version=payload.draft_version, reason=payload.reason)


@app.get(BASE + "/work-orders", tags=["Decision previews"])
def orders() -> list[c.WorkOrder]:
    return [c.WorkOrder.model_validate(FLOW["WorkOrder"])]


@app.post("/predict", tags=["Service contract previews"], responses=NOT_FOUND)
def predict(payload: c.Waveform) -> c.Prediction:
    if payload.waveform_id != FLOW["Waveform"]["waveform_id"]:
        raise HTTPException(404, "Unknown waveform")
    return c.Prediction.model_validate(FLOW["Prediction"])


@app.post("/investigate", tags=["Service contract previews"], status_code=202, responses=NOT_FOUND)
def investigate(payload: InvestigationRequest) -> c.Investigation:
    require_event(payload.event_id)
    return c.Investigation(**payload.model_dump(), status="running", tools_used=[])
