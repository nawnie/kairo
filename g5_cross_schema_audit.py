"""Independent audit for the bounded cross-schema transfer probe."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULT = ROOT / "results" / "g5_cross_schema" / "RESULT.json"


def main():
    result = json.loads(RESULT.read_text())
    rows = result["rows"]
    expected_kinds = {"table", "queue", "document"}
    clean = [r["artifact"].get("complete") is True for r in rows]
    kinds = {r["family"] for r in rows}
    sequences = [r["outputs"] == ["selected", "prepared", "combined", "finalized", "closed"] for r in rows]
    source = (ROOT / "g5_cross_schema_transfer.py").read_text()
    no_private_file = "PRIVATE_EXPECTED" not in source and "private_key" not in source
    out = {
        "schema": "kairo.g5.cross_schema_transfer.audit.v1",
        "source": "results/g5_cross_schema/RESULT.json",
        "targets": len(rows),
        "distinct_target_schemas": len(kinds) == 3 and kinds == expected_kinds,
        "public_sequence_replayed": all(sequences),
        "independent_artifact_completion": all(clean),
        "learner_private_truth_file_reference": not no_private_file,
        "learner_transfer_reproduced": len(rows) == 3 and all(clean) and all(sequences),
        "promotion_eligible": False,
        "finding": "Three target schemas replayed a donor-derived public effect sequence; this remains a bounded transfer probe because calibration effect tokens and workflow semantics are authored by the harness."
    }
    (ROOT / "verification" / "AUDIT_G5_CROSS_SCHEMA.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("targets", "distinct_target_schemas", "public_sequence_replayed", "independent_artifact_completion", "learner_transfer_reproduced", "promotion_eligible")}, sort_keys=True))


if __name__ == "__main__":
    main()
