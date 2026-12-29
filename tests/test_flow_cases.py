from copy import deepcopy

import pytest

from backend.main import sample
from tests.flow_cases import cases


def test_batch_order_and_isolation():
    item = sample.model_dump(mode="json")
    batch, expected = cases(item)
    assert len(expected) == 100 and len(batch) == 113
    assert [row["sequence"] for row in expected] == list(range(1, 101))
    assert len({row["message_id"] for row in expected}) == 100
    assert all(row == (sample.topic, expected[0]) for row in batch[99:109])
    assert batch[109][1]["message_id"] == expected[0]["message_id"]
    assert batch[109][1]["measurements"] != expected[0]["measurements"]
    assert batch[110][0] != sample.topic
    assert "fault_type" in batch[111][1]
    assert batch[-1] == (sample.topic, expected[-1])
    snapshot = deepcopy(expected)
    batch[0][1]["measurements"].clear()
    assert expected == snapshot
    assert item == sample.model_dump(mode="json")


@pytest.mark.parametrize("count", [True, 1, 1001])
def test_batch_bounds(count):
    with pytest.raises(ValueError):
        cases(sample.model_dump(mode="json"), count)
