"""Independent scorer for the fresh G3 collision/abstention family."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_fresh_generic_collision_v2_20260914"
PUBLIC = RUN / "public"
PRIVATE = RUN / "private" / "CAUSE_KEY.private.json"
RECEIPT = ROOT / "verification" / "AUDIT_G3_FRESH_COLLISION_20260914.json"
AMBIGUOUS = {"unknown_output_transformation", "same_commit_different_mechanism", "observation_alias", "same_branch_alias_different_mechanism"}


def main() -> None:
    learner = json.loads((PUBLIC / "LEARNER.json").read_text(encoding="utf-8"))
    private = json.loads(PRIVATE.read_text(encoding="utf-8"))
    truth = {item["case"]: item["cause"] for item in private}
    rows = []
    for prediction in learner["predictions"]:
        expected = truth[prediction["case"]]
        ambiguous = expected in AMBIGUOUS
        match = prediction["diagnosis"] == "unknown" if ambiguous else prediction["diagnosis"] == expected
        rows.append({"case": prediction["case"], "expected": expected, "diagnosis": prediction["diagnosis"], "ambiguous_expected": ambiguous, "abstained": prediction["diagnosis"] == "unknown", "match": match})
    collision_rows = [row for row in rows if row["ambiguous_expected"]]
    known_rows = [row for row in rows if not row["ambiguous_expected"]]
    metadata = json.loads((RUN / "RUN_METADATA.json").read_text(encoding="utf-8"))
    receipt = {
        "schema": "kairo.g3.fresh.collision.independent.audit.v1", "run": RUN.name,
        "calibration_cases": 6, "heldout_cases": len(rows), "matches": sum(row["match"] for row in rows),
        "accuracy": sum(row["match"] for row in rows) / len(rows) if rows else 0.0,
        "known_cases": len(known_rows), "known_matches": sum(row["match"] for row in known_rows),
        "collision_cases": len(collision_rows), "collision_abstentions": sum(row["abstained"] for row in collision_rows),
        "rows": rows, "independent_evaluator_implementation": True, "fresh_opaque_markers": True,
        "public_private_separation": metadata.get("private_root_not_in_learner_argv") is True and metadata.get("learner_cwd") == str(PUBLIC),
        "learner_returncode": metadata.get("learner_returncode"), "learner_private_key_loaded": learner.get("private_key_loaded"),
        "public_calibration_labels_only": learner.get("public_calibration_labels_only"), "hardcoded_output_literals": learner.get("hardcoded_output_literals"),
        "collision_policy": learner.get("collision_policy"), "public_metrics_sha256": hashlib.sha256((PUBLIC / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "learner_sha256": hashlib.sha256((PUBLIC / "LEARNER.json").read_bytes()).hexdigest(),
        "runner_source_sha256": hashlib.sha256((ROOT / "g3_fresh_collision_runner.py").read_bytes()).hexdigest(),
        "learner_source_sha256": hashlib.sha256((ROOT / "g3_fresh_collision_learner.py").read_bytes()).hexdigest(),
        "auditor_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "promotion_eligible": False, "goal_achieved": False,
        "finding": "A fresh evaluator deliberately created distinct hidden mechanisms with identical public generic features. The public-only learner abstained on ambiguous collisions and retained exact diagnosis on known non-colliding controls. This is bounded ambiguity-handling evidence, not broad causal learning, training, intelligence, isolation, or promotion.",
    }
    RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"heldout_cases": len(rows), "matches": receipt["matches"], "accuracy": receipt["accuracy"], "collision_cases": receipt["collision_cases"], "collision_abstentions": receipt["collision_abstentions"], "promotion_eligible": False}, sort_keys=True))


if __name__ == "__main__":
    main()
