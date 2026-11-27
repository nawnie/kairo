from __future__ import annotations

import hashlib
import json
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PATH = ROOT / "results" / "g5_generated_generic_scaling" / "RESULT.json"


def main() -> None:
    source = json.loads(PATH.read_text())
    rows = []
    for item in source["targets"]:
        target = item["private_transitions"]
        model = item["result"].get("model") or {}
        learned = model.get("transitions", [])
        queue = deque([(0, 0)])
        seen = {(0, 0)}
        exact = True
        checked = 0
        while queue and exact:
            target_state, model_state = queue.popleft()
            for i in range(len(item["alphabet"])):
                next_target, target_value = target[target_state][i]
                if model_state >= len(learned) or i >= len(learned[model_state]):
                    exact = False
                    break
                next_model, model_value = learned[model_state][i]
                checked += 1
                if target_value != model_value:
                    exact = False
                    break
                pair = (next_target, next_model)
                if pair not in seen:
                    seen.add(pair)
                    queue.append(pair)
        rows.append({
            "name": item["name"], "states": item["states"],
            "model_states": len(learned), "reachable_product_pairs": len(seen),
            "transitions_checked": checked, "exact_reachable_product_equivalence": exact,
            "queries": item["result"].get("queries"),
            "learner_returncode": item["learner_returncode"],
            "worker_returncode": item["worker_returncode"],
            "private_target_not_loaded_by_learner": item["private_target_not_loaded_by_learner"],
            "learner_isolated_mode": item["learner_isolated_mode"],
        })
    out = {
        "schema": "kairo.g5.generated.generic.scaling.audit.v1",
        "source_result_sha256": hashlib.sha256(PATH.read_bytes()).hexdigest(),
        "targets": len(rows), "rows": rows,
        "all_exact": all(r["exact_reachable_product_equivalence"] for r in rows),
        "all_processes_clean": all(r["learner_returncode"] == 0 and r["worker_returncode"] == 0 for r in rows),
        "public_private_separation": all(r["private_target_not_loaded_by_learner"] and r["learner_isolated_mode"] for r in rows),
        "independent_implementation": True, "promotion_authorized": False,
        "finding": "Independent reachable-product audit of fresh larger generated stateful targets; source-staged bounded evidence, not broad transfer.",
    }
    (ROOT / "verification" / "AUDIT_G5_GENERATED_GENERIC_SCALING.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("targets", "all_exact", "all_processes_clean", "public_private_separation", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
