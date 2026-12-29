import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from shared.export import MODELS

examples = Path(__file__).resolve().parents[1] / "shared/examples"
data = json.loads((examples / "workflow.json").read_bytes())
data["Telemetry"] = json.loads((examples / "telemetry.json").read_bytes())


def test_sample_links():
    rows = {m.__name__: m.model_validate(data[m.__name__]) for m in MODELS}
    assert len(rows) == 9
    assert rows["Telemetry"].message_id == rows["Waveform"].message_id
    assert rows["Prediction"].waveform_id == rows["Waveform"].waveform_id
    assert rows["Event"].event_id == rows["Investigation"].event_id == rows["Approval"].event_id
    assert rows["Draft"].investigation_id == rows["Evidence"].investigation_id
    assert rows["Evidence"].source_id == str(rows["Telemetry"].message_id)
    assert rows["Evidence"].evidence_id in rows["Draft"].evidence_ids
    assert rows["Draft"].draft_version == rows["Approval"].draft_version
    assert rows["WorkOrder"].approval_id == rows["Approval"].approval_id


@pytest.mark.parametrize("name,invalid", [
    ("Waveform", {"storage_key": "../sample.npz"}),
    ("Prediction", {"predictions": {"normal": 1.5}}),
    ("Draft", {"sufficiency": "high"}),
    ("Draft", {"conflicting_ids": data["Draft"]["evidence_ids"]}),
    ("Approval", {"decision": "reject", "reason": " "}),
    ("Approval", {"decision": "reject"}),
    ("Approval", {"draft_version": 0}),
    ("Approval", {"role": "resident"}),
])
def test_invalid(name, invalid):
    model = next(m for m in MODELS if m.__name__ == name)
    with pytest.raises(ValidationError):
        model.model_validate(data[name] | invalid)
