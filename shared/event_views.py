"""HTTP response types shared by the database reader and integration fixtures."""
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from shared.contracts import Event


class EventRow(Event):
    started_at: datetime | None
    opened_at: datetime
    last_at: datetime | None
    recovered_at: datetime | None
    observation_count: int
    peak_value: float | None
    rule_snapshot: dict | None
    trigger_message_id: UUID | None
    last_message_id: UUID | None


class Change(BaseModel):
    action: str
    recorded_at: datetime
