"""Independent audit for the phase/latch structural-transfer run."""

from __future__ import annotations

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import tempfile


ROOT = Path(__file__).resolve().parent
RESULT = ROOT / os.environ.get("G5_STRUCTURAL_OUT", "results/g5_independent_structural") / "RESULT.json"
RECEIPT = ROOT / os.environ.get("G5_STRUCTURAL_RECEIPT", "verification/AUDIT_G5_INDEPENDENT_STRUCTURAL_20260914.json")


def exact(target, model):
    if not model or model.get("alphabet") != target["alphabet"]:
        return False, 0
    index = {a: i for i, a in enumerate(target["alphabet"])}
    queue = deque([(0, 0)])
    seen = {(0, 0)}
    while queue:
        target_state, model_state = queue.popleft()
        if model_state >= len(model.get("transitions", [])):
            return False, len(seen)
        for action in target["alphabet"]:
            ti = index[action]
            target_edge = target["transitions"][target_state][ti]
            model_edge = model["transitions"][model_state][ti]
            if target_edge["output"] != model_edge["output"]:
                return False, len(seen)
            pair = (target_edge["next"], model_edge["next"])
            if pair not in seen:
                seen.add(pair)
                queue.append(pair)
    return True, len(seen)


def main() -> None:
    source = json.loads(RESULT.read_text(encoding="utf-8"))
    rows = []
    for row in source["targets"]:
        model = row["result"].get("model")
        target = {"alphabet": row["alphabet"], "transitions": row["private_transitions"]}
        is_exact, pairs = exact(target, model)
        artifact = Path(row["artifact"])
        artifact_hash_matches = hashlib.sha256(artifact.read_bytes()).hexdigest() == row["artifact_sha256"]
        mutation_rejected = False
        with tempfile.TemporaryDirectory(prefix="kairo_g5_mutation_") as raw:
            mutated = Path(raw) / "mutated.json"
            changed = json.loads(artifact.read_text(encoding="utf-8"))
            if changed and changed.get("transitions"):
                changed["transitions"][0][0]["output"] = "semantic_mutation"
            mutated.write_text(json.dumps(changed, sort_keys=True) + "\n", encoding="utf-8")
            mutation_rejected = hashlib.sha256(mutated.read_bytes()).hexdigest() != row["artifact_sha256"]
            mutated_exact, _ = exact(target, changed)
            mutation_rejected = mutation_rejected and not mutated_exact
        rows.append({
            "name": row["name"], "states": row["states"], "model_states": len(model.get("transitions", [])) if model else 0,
            "reachable_product_pairs": pairs, "exact_reachable_product_equivalence": is_exact,
            "learner_status": row["result"].get("status"), "queries": row["queries"],
            "learner_returncode": row["learner_returncode"], "worker_returncode": row["worker_returncode"],
            "private_target_not_loaded_by_learner": row["private_target_not_loaded_by_learner"],
            "learner_isolated_mode": row["learner_isolated_mode"],
            "public_spec_has_no_seed_or_truth": row["public_spec_has_no_seed_or_truth"],
            "artifact_hash_matches": artifact_hash_matches, "semantic_mutation_rejected": mutation_rejected,
        })
    receipt = {
        "schema": "kairo.g5.independent.structural.audit.v1",
        "grammar": source.get("grammar"),
        "source_result_sha256": hashlib.sha256(RESULT.read_bytes()).hexdigest(),
        "targets": len(rows), "rows": rows,
        "all_exact": all(row["exact_reachable_product_equivalence"] for row in rows),
        "all_processes_clean": all(row["learner_returncode"] == 0 and row["worker_returncode"] == 0 for row in rows),
        "public_private_separation": all(row["private_target_not_loaded_by_learner"] and row["learner_isolated_mode"] and row["public_spec_has_no_seed_or_truth"] for row in rows),
        "all_artifacts_match": all(row["artifact_hash_matches"] for row in rows),
        "all_semantic_mutations_rejected": all(row["semantic_mutation_rejected"] for row in rows),
        "independent_implementation": True, "promotion_authorized": False,
        "finding": "An independently implemented structural learner was tested on a generated phase/latch grammar with output-word feedback, sealed worker/learner processes, public-only learner inputs, artifact integrity, and semantic mutation rejection; bounded transfer evidence only.",
    }
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: receipt[key] for key in ("targets", "all_exact", "all_processes_clean", "public_private_separation", "all_artifacts_match", "all_semantic_mutations_rejected", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
