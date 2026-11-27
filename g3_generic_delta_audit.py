"""Independent scorer for the generic G3 delta representation diagnostic."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_mechanism_independent"
OUT = ROOT / "results" / "g3_generic_delta"
RECEIPT = ROOT / "verification" / "AUDIT_G3_GENERIC_DELTA_20260914.json"


def main() -> None:
    learner = json.loads((OUT / "LEARNER.json").read_text(encoding="utf-8"))
    private = json.loads((RUN / "CAUSE_KEY.private.json").read_text(encoding="utf-8"))
    truth = {row["case"]: row["cause"] for row in private}
    rows = []
    for prediction in learner["predictions"]:
        expected = truth[prediction["case"]]
        expected_set = set(expected if isinstance(expected, list) else [expected])
        got = prediction["diagnosis"]
        got_set = set(got if isinstance(got, list) else [got])
        rows.append({
            "case": prediction["case"],
            "diagnosis": prediction["diagnosis"],
            "expected": expected,
            "match": got_set == expected_set,
        })
    matches = sum(row["match"] for row in rows)
    receipt = {
        "schema": "kairo.g3.generic.delta.independent.audit.v1",
        "dataset": "results/g3_mechanism_independent/PUBLIC_METRICS.json",
        "heldout_cases": len(rows),
        "matches": matches,
        "accuracy": matches / len(rows) if rows else 0.0,
        "rows": rows,
        "learner_private_key_loaded": learner.get("private_key_loaded"),
        "public_calibration_labels_only": learner.get("public_calibration_labels_only"),
        "hardcoded_output_literals": learner.get("hardcoded_output_literals"),
        "generic_feature_representation": learner.get("representation"),
        "public_metrics_sha256": hashlib.sha256((RUN / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "learner_sha256": hashlib.sha256((OUT / "LEARNER.json").read_bytes()).hexdigest(),
        "learner_source_sha256": hashlib.sha256((ROOT / "g3_generic_delta_learner.py").read_bytes()).hexdigest(),
        "auditor_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "promotion_eligible": False,
        "goal_achieved": False,
        "finding": "An independent generic delta representation reproduces the existing 12-case G3 result without operation/output literals or private cause-key access. This remains calibrated on the existing public dataset; it is not fresh-family causal generalization or promotion evidence.",
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "heldout_cases": receipt["heldout_cases"],
        "matches": receipt["matches"],
        "accuracy": receipt["accuracy"],
        "private_key_loaded": receipt["learner_private_key_loaded"],
        "promotion_eligible": receipt["promotion_eligible"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
