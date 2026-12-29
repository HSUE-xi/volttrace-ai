from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from backend.modules.events.rules import Rule, advance, load_policy
from shared.contracts import Telemetry
from tests.event_cases import event_cases
import json

START = datetime(2027, 1, 1, tzinfo=timezone.utc)
RULE = Rule(id="example", metric="current_a", above=11, hold_seconds=3,
            recover_below=9, recovery_seconds=2)


def trace(values, active=False):
    last = since = None
    out = []
    for second, value in values:
        now = START + timedelta(seconds=second)
        step = advance(RULE, 2, now, value, active=active, last=last, since=since)
        out.append(step.action)
        if step.action != "ignore":
            last, since = now, step.since
            if step.action in ("open", "recover"):
                active = step.action == "open"
    return out


def test_equal_and_late_messages_do_not_clear_candidate():
    assert trace([(0,12), (2,12), (1,8), (2,8), (3,12), (4,12)]) == [
        "wait", "wait", "ignore", "ignore", "open", "merge"]


def test_gap_resets_but_exact_gap_counts():
    assert trace([(0,12), (3,12), (5,12), (6,12)]) == ["wait"] * 3 + ["open"]


def test_hysteresis_and_missing_data():
    assert trace(enumerate([12,12,11,12,12,12,12])) == ["wait"] * 6 + ["open"]
    assert trace(enumerate([8,9,8,None,8,8,8]), True) == [
        "merge","merge","merge","wait","merge","merge","recover"]


def test_demo_data_and_units():
    sample = json.loads(Path("shared/examples/telemetry.json").read_bytes())
    series = event_cases(sample, START)
    assert len(series) == len({r["message_id"] for r in series}) == 29
    assert sample["asset_id"] == "CIR-002"
    m = Telemetry.model_validate(series[12]).measurements
    rules = {rule.id:rule for rule in load_policy().rules}
    assert rules["overload"].value(m, 20) == 1.25
    assert rules["overload"].value(m, None) is None
    assert rules["leakage"].value(m, None) == 45


@pytest.mark.parametrize("invalid", [
    "max_gap_seconds: 2\nmax_gap_seconds: 3\nrules: []",
    "!!python/object:builtins.object {}",
    "rules: []",
    "max_gap_seconds: 2\nrules: [{id: x, metric: unknown}]",
])
def test_invalid_yaml(tmp_path, invalid):
    file = tmp_path / "test.yaml"
    file.write_text(invalid)
    with pytest.raises((ValueError, yaml.YAMLError)):
        load_policy(file)


def test_policy_validation(tmp_path):
    file = tmp_path / "test.yaml"
    rule = RULE.model_dump()
    for bad in [[rule, rule], [rule | {"recover_below": 11}],
                [rule | {"hold_seconds": -1}], [rule | {"above": float("nan")}]]:
        file.write_text(yaml.safe_dump({"max_gap_seconds": 2, "rules": bad}))
        with pytest.raises(ValueError):
            load_policy(file)
    file.write_text(yaml.safe_dump({"max_gap_seconds": 2, "rules": [rule]}))
    assert load_policy(file).rules == [RULE]
