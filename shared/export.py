"""Print the draft contract catalog as JSON Schema."""
import json

from shared import contracts as c

MODELS = (c.Telemetry, c.Waveform, c.Prediction, c.Event, c.Investigation,
          c.Evidence, c.Draft, c.Approval, c.WorkOrder)

if __name__ == "__main__":
    print(json.dumps({m.__name__: m.model_json_schema() for m in MODELS}, indent=2))
