"""Create a package-safe public view of the Fresh7 G5 result.

The canonical result is retained locally for its source/audit lineage, but its
private transition table must not enter a distributable evidence bundle.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "results" / "g5_generated_generic_fresh7" / "RESULT.json"
OUT = ROOT / "results" / "g5_generated_generic_fresh7" / "PUBLIC_RESULT.json"
AUDIT = ROOT / "verification" / "AUDIT_G5_GENERATED_GENERIC_FRESH7_PUBLIC_SCOPE.json"


def main() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    targets = []
    for row in source["targets"]:
        targets.append({
            "name": row["name"],
            "states": row["states"],
            "alphabet": row["alphabet"],
            "result": row["result"],
            "queries_recorded": row["queries_recorded"],
            "learner_command": row["learner_command"],
            "learner_returncode": row["learner_returncode"],
            "worker_returncode": row["worker_returncode"],
            "learner_stderr": row["learner_stderr"],
            "private_target_not_loaded_by_learner": row["private_target_not_loaded_by_learner"],
            "learner_isolated_mode": row["learner_isolated_mode"],
        })
    public = {"schema": "kairo.g5.generated.generic.public_result.v1", "targets": targets, "promotion_authorized": False}
    OUT.write_text(json.dumps(public, indent=2) + "\n", encoding="utf-8")
    audit = {
        "schema": "kairo.g5.generated.generic.public_scope.audit.v1",
        "source_private_result_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "public_result_sha256": hashlib.sha256(OUT.read_bytes()).hexdigest(),
        "targets": len(targets),
        "private_transition_fields_removed": all("private_transitions" not in row for row in targets),
        "private_truth_fields_removed": all("outputs" not in row and "private_transitions" not in row for row in targets),
        "promotion_authorized": False,
        "finding": "Package-safe public view removes generated private transition truth; the canonical private result remains outside the distributable bundle for audit lineage.",
    }
    assert audit["private_transition_fields_removed"] and audit["private_truth_fields_removed"]
    AUDIT.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(audit, sort_keys=True))


if __name__ == "__main__":
    main()
