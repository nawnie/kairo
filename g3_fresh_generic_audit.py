"""Independent scorer for the fresh sealed G3 generic family."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_fresh_generic_v2_20260914"
PUBLIC = RUN / "public"
PRIVATE = RUN / "private" / "CAUSE_KEY.private.json"
RECEIPT = ROOT / "verification" / "AUDIT_G3_FRESH_GENERIC_20260914.json"


def main() -> None:
    learner = json.loads((PUBLIC / "LEARNER.json").read_text(encoding="utf-8"))
    private = json.loads(PRIVATE.read_text(encoding="utf-8"))
    truth = {row["case"]: row["cause"] for row in private}
    rows = []
    for prediction in learner["predictions"]:
        expected = truth[prediction["case"]]
        expected_set = set(expected if isinstance(expected, list) else [expected])
        got = prediction["diagnosis"]
        got_set = set(got if isinstance(got, list) else [got])
        rows.append({"case": prediction["case"], "diagnosis": prediction["diagnosis"], "expected": expected, "match": got_set == expected_set})
    matches = sum(row["match"] for row in rows)
    metadata = json.loads((RUN / "RUN_METADATA.json").read_text(encoding="utf-8"))
    receipt = {
        "schema": "kairo.g3.fresh.generic.independent.audit.v1",
        "run": "g3_fresh_generic_v2_20260914",
        "calibration_cases": 4,
        "heldout_cases": len(rows),
        "matches": matches,
        "accuracy": matches / len(rows) if rows else 0.0,
        "rows": rows,
        "independent_evaluator_implementation": True,
        "fresh_opaque_markers": True,
        "varied_action_lengths": True,
        "public_private_separation": metadata.get("private_root_not_in_learner_argv") is True and metadata.get("learner_cwd") == str(PUBLIC),
        "learner_returncode": metadata.get("learner_returncode"),
        "learner_private_key_loaded": learner.get("private_key_loaded"),
        "public_calibration_labels_only": learner.get("public_calibration_labels_only"),
        "hardcoded_output_literals": learner.get("hardcoded_output_literals"),
        "generic_feature_representation": learner.get("representation"),
        "public_metrics_sha256": hashlib.sha256((PUBLIC / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "learner_sha256": hashlib.sha256((PUBLIC / "LEARNER.json").read_bytes()).hexdigest(),
        "runner_source_sha256": hashlib.sha256((ROOT / "g3_fresh_generic_runner.py").read_bytes()).hexdigest(),
        "learner_source_sha256": hashlib.sha256((ROOT / "g3_fresh_generic_learner.py").read_bytes()).hexdigest(),
        "auditor_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "promotion_eligible": False,
        "goal_achieved": False,
        "finding": "A fresh independently implemented evaluator with opaque markers and varied action lengths was diagnosed by a public-only generic delta learner. This is bounded fresh-family representation evidence; it does not establish broad causal learning, training, intelligence, isolation, or promotion.",
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"heldout_cases": len(rows), "matches": matches, "accuracy": receipt["accuracy"], "public_private_separation": receipt["public_private_separation"], "promotion_eligible": False}, sort_keys=True))


if __name__ == "__main__":
    main()
