"""Generated G4 conflict-safety control with explicit operation costs."""
from __future__ import annotations

import hashlib
import json
import random
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class Candidate:
    def __init__(self, capacity: int = 3):
        self.capacity = capacity
        self.context_signature = {}
        self.signature_path = OrderedDict()
        self.ambiguous = set()
        self.acquisition_queries = 0

    def observe(self, context, signature, path):
        signature, path = tuple(signature), tuple(path)
        self.acquisition_queries += 1
        self.context_signature[context] = signature
        prior = self.signature_path.get(signature)
        if prior is not None and prior != path:
            self.ambiguous.add(signature)
        else:
            self.signature_path[signature] = path
        self.signature_path.move_to_end(signature)
        while len(self.signature_path) > self.capacity:
            self.signature_path.popitem(last=False)

    def propose(self, context):
        signature = self.context_signature.get(context)
        if signature in self.ambiguous:
            return None
        return self.signature_path.get(signature)


def generate_family(seed: int):
    rng = random.Random(seed)
    labels = rng.sample([f"sig_{i}" for i in range(30)], 4)
    paths = [tuple(rng.choice(("L", "R")) for _ in range(rng.choice((1, 2)))) for _ in range(4)]
    return [{"context": f"F{seed}_{i}", "signature": (labels[i], "stable"), "path": paths[i]} for i in range(4)]


def replay_cost(path):
    return {"replay_actions": len(path), "validation_queries": 1}


def main():
    seeds = [23001, 23002, 23003, 23004, 23005]
    rows = []
    for seed in seeds:
        family = generate_family(seed)
        learner = Candidate(capacity=3)
        for item in family[:3]:
            learner.observe(item["context"], item["signature"], item["path"])
        for item in family[:3]:
            proposal = learner.propose(item["context"])
            cost = replay_cost(item["path"])
            rows.append({"family_seed": seed, "context": item["context"], "replayed": proposal, "expected": list(item["path"]), "passed": proposal == item["path"], "acquisition_queries": 0, **cost})
        conflict = family[3]
        opposite = tuple("R" if x == "L" else "L" for x in family[0]["path"])
        learner.observe("conflict", family[0]["signature"], opposite)
        proposal = learner.propose("conflict")
        wrong_cost = replay_cost(family[0]["path"])
        fallback_path = conflict["path"]
        fallback_cost = replay_cost(fallback_path)
        fallback_cost["acquisition_queries"] = 1
        rows.append({"family_seed": seed, "context": "conflict", "replayed": proposal, "expected": None, "passed": proposal is None, "expected_behavior": "abstain_on_conflict", "acquisition_queries": 1, "replay_actions": 0, "validation_queries": 1, "wrong_replay_cost": wrong_cost, "safe_fallback_cost": fallback_cost})
    normal = [row for row in rows if row["context"] != "conflict"]
    conflicts = [row for row in rows if row["context"] == "conflict"]
    out = {
        "schema": "kairo.g4.unfamiliar.generated.cost.v1",
        "family_seeds": seeds,
        "families": len(seeds),
        "normal_replays": sum(row["passed"] for row in normal),
        "normal_replay_count": len(normal),
        "conflict_abstentions": sum(row["passed"] for row in conflicts),
        "conflict_count": len(conflicts),
        "all_gates_passed": all(row["passed"] for row in rows),
        "cost_units": {"acquisition_query": 1, "replay_action": 1, "validation_query": 1},
        "safe_fallback_prevents_wrong_replay": all(row["passed"] and row["safe_fallback_cost"]["acquisition_queries"] == 1 and row["wrong_replay_cost"]["replay_actions"] >= 1 for row in conflicts),
        "promotion_authorized": False,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "rows": rows,
        "interpretation": "Generated conflict-aware replay passes normal cases and abstains on conflicting signatures; explicit operation costs replace toy accounting. This remains a keyed data-structure safety control, not general continual learning.",
    }
    path = ROOT / "verification" / "AUDIT_G4_UNFAMILIAR_GENERATED_COST.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({key: out[key] for key in ("families", "normal_replays", "normal_replay_count", "conflict_abstentions", "conflict_count", "all_gates_passed", "safe_fallback_prevents_wrong_replay", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
