import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kairo_n0.n1_experiment import HELDOUT
RESULT = ROOT / "results" / "r94" / "ADAPTER_RESULT.json"
OUT = ROOT / "verification" / "AUDIT_R94_QWEN35_08B.json"


def main():
    result = json.loads(RESULT.read_text())
    labels = result.get("labels")
    expected = [label for _, label in HELDOUT]
    matches = sum(a == b for a, b in zip(labels or [], expected)) if labels else 0
    scored = isinstance(labels, list) and len(labels) == len(expected)
    result.update({"scored": scored, "expected_labels": expected if scored else None,
                   "matches": matches if scored else None,
                   "accuracy": matches / len(expected) if scored else None,
                   "oracle_loaded_by_adapter": False,
                   "independent_audit": True,
                   "canonical_lane_changed": False,
                   "disposition": "RESEARCH_ONLY_EXTERNAL_BASELINE"})
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"scored": scored, "matches": matches if scored else None, "accuracy": result["accuracy"]}, sort_keys=True))


if __name__ == "__main__":
    main()
