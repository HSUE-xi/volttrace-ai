from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Measurements(Contract):
    voltage_v: float = Field(ge=0)
    current_a: float = Field(ge=0)
    active_power_w: float
    leakage_ma: float = Field(ge=0)
    humidity_pct: float = Field(ge=0, le=100)


class Telemetry(Contract):
    schema_version: Literal["1.0"]
    message_id: UUID
    site_id: str = Field(pattern="^[A-Za-z0-9_-]{1,64}$")
    asset_id: str = Field(pattern="^[A-Za-z0-9_-]{1,64}$")
    timestamp: AwareDatetime
    sequence: int = Field(ge=0)
    measurements: Measurements
    source: Literal["simulator"]
