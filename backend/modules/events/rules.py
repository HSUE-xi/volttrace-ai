"""Pure, event-time rule evaluation for simulated measurements."""
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from shared.contracts import Id, Measurements


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep=deep)
        if len(result) != len(node.value):
            raise ValueError("Duplicate YAML key")
        return result


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True, frozen=True)
    id: Id
    metric: Literal["current_ratio", "current_a", "leakage_ma"]
    above: float = Field(gt=0)
    hold_seconds: int = Field(ge=0)
    recover_below: float = Field(gt=0)
    recovery_seconds: int = Field(ge=0)

    @model_validator(mode="after")
    def thresholds(self):
        if self.recover_below >= self.above:
            raise ValueError("Recovery must be lower than activation")
        return self

    def value(self, reading: Measurements, rated: float | None) -> float | None:
        if self.metric == "current_ratio":
            if not rated or rated <= 0 or not isfinite(rated):
                return None
            value = reading.current_a / rated
            return value if isfinite(value) else None
        return getattr(reading, self.metric)


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_gap_seconds: int = Field(gt=0)
    rules: list[Rule] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def distinct(self):
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("Duplicate rule id")
        return self


def load_policy(path: Path = Path(__file__).with_name("rules.yaml")) -> Policy:
    raw = path.read_bytes()
    if len(raw) > 65536:
        raise ValueError("Rule file too large")
    return Policy.model_validate(yaml.load(raw, Loader=UniqueLoader))


@dataclass(frozen=True)
class Step:
    action: Literal["ignore", "wait", "open", "merge", "recover"]
    since: datetime | None = None


def advance(rule: Rule, gap: int, now: datetime, value: float | None, *,
            active: bool, last: datetime | None, since: datetime | None) -> Step:
    if last is not None and now <= last:
        return Step("ignore", since)
    if last is None or (now - last).total_seconds() > gap:
        since = None
    if value is None:
        return Step("wait")
    qualifies = value < rule.recover_below if active else value > rule.above
    if qualifies:
        since = since or now
        duration = rule.recovery_seconds if active else rule.hold_seconds
        if (now - since).total_seconds() >= duration:
            return Step("recover" if active else "open")
    else:
        since = None
    return Step("merge" if active else "wait", since)
