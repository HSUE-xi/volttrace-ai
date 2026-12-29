from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Id = Annotated[str, Field(pattern="^[A-Za-z0-9_-]{1,64}$")]
Text = Annotated[str, Field(min_length=1, max_length=2000, pattern=r"\S")]
Probability = Annotated[float, Field(ge=0, le=1)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Measurements(Contract):
    voltage_v: float = Field(ge=0)
    current_a: float = Field(ge=0)
    active_power_w: float
    leakage_ma: float = Field(ge=0)
    humidity_pct: float = Field(ge=0, le=100)


class Located(Contract):
    site_id: Id
    asset_id: Id


class Telemetry(Located):
    schema_version: Literal["1.0"]
    message_id: UUID
    timestamp: AwareDatetime
    sequence: int = Field(ge=0)
    measurements: Measurements
    source: Literal["simulator"]

    @property
    def topic(self) -> str:
        return f"telemetry/{self.site_id}/{self.asset_id}"


class Waveform(Located):
    waveform_id: Id
    message_id: UUID
    sample_rate_hz: int = Field(gt=0)
    duration_ms: int = Field(gt=0)
    storage_key: str = Field(pattern=r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*\.npz$")


class Prediction(Contract):
    waveform_id: Id
    model_name: Id
    model_version: Text
    predictions: dict[Id, Probability] = Field(min_length=1)
    data_quality: Literal["valid", "degraded"]
    inference_time_ms: float = Field(ge=0)


class Event(Located):
    event_id: Id
    fault_type: Id
    condition_status: Literal["active", "recovered"]
    workflow_status: Literal[
        "detected", "analyzing", "investigating", "review_required",
        "pending_approval", "approved", "rejected", "notifying", "notified",
        "failed", "closed",
    ]
    evidence_ids: list[Id] = Field(default_factory=list)
    draft_version: int | None = Field(default=None, ge=1)
    summary: Text | None = None


class Investigation(Contract):
    investigation_id: Id
    event_id: Id
    status: Literal["running", "completed", "failed", "review_required"]
    tools_used: list[Id]


class Evidence(Contract):
    investigation_id: Id
    evidence_id: Id
    source_type: Id
    source_id: Id
    observed_at: AwareDatetime
    observation: Text


class Draft(Contract):
    investigation_id: Id
    draft_version: int = Field(ge=1)
    summary: Text
    evidence_ids: list[Id] = Field(min_length=1)
    conflicting_ids: list[Id] = Field(default_factory=list)
    missing: list[Text] = Field(default_factory=list)
    sufficiency: Literal["high", "medium", "low", "unknown"]

    @model_validator(mode="after")
    def check_evidence(self):
        if set(self.evidence_ids).intersection(self.conflicting_ids):
            raise ValueError("Conflicting and supporting evidence must be distinct")
        if self.sufficiency == "high" and (self.conflicting_ids or self.missing):
            raise ValueError("Resolve contradictions and missing data first")
        return self


class Approval(Contract):
    approval_id: Id
    event_id: Id
    draft_version: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    reason: Text | None = None

    @model_validator(mode="after")
    def require_reason(self):
        if self.decision == "reject" and not self.reason:
            raise ValueError("Rejection requires a reason")
        return self


class WorkOrder(Contract):
    work_order_id: Id
    approval_id: Id
    status: Literal["created", "accepted", "in_progress", "completed", "closed"]
