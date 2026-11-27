"""G4 capacity repair candidate: behavioral signatures with explicit costs."""
from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class SignatureLearner:
    def __init__(self, capacity: int = 2):
        self.capacity = capacity
        self.context_signature = {}
        self.signature_path: OrderedDict[tuple[str, ...], tuple[str, ...]] = OrderedDict()
        self.ambiguous = set()
        self.acquisition_queries = 0

    def acquire(self, context, signature, path):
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

    def replay(self, context):
        signature = self.context_signature.get(context)
        if signature in self.ambiguous:
            return None
        return self.signature_path.get(signature)


def cost(path):
    return {"replay_actions": len(path), "validation_queries": 1}


def main():
    learner = SignatureLearner(capacity=2)
    training = [("A", ("mode_left",), ("L",)), ("B", ("mode_right",), ("R",)), ("C", ("mode_left",), ("L",))]
    for row in training:
        learner.acquire(*row)
    rows = []
    for context, expected in (("A", ("L",)), ("B", ("R",)), ("C", ("L",))):
        replayed = learner.replay(context)
        rows.append({"context": context, "replayed": replayed, "expected": expected, "passed": replayed == expected, "acquisition_queries": 0, **cost(expected)})
    learner.acquire("conflict", ("mode_left",), ("R",))
    conflict = learner.replay("conflict")
    rows.append({"context": "conflict", "replayed": conflict, "expected": None, "passed": conflict is None, "acquisition_queries": 1, "replay_actions": 0, "validation_queries": 1, "expected_behavior": "abstain_on_conflict"})
    out = {
        "schema": "kairo.g4.shared.capacity.signature.cost.v1",
        "capacity": 2,
        "training_contexts": ["A", "B", "C"],
        "return_contexts": ["A", "B", "C"],
        "rows": rows,
        "acquisition_queries": learner.acquisition_queries,
        "return_replays_passed": all(row["passed"] for row in rows[:3]),
        "conflict_abstained": rows[3]["passed"],
        "safe_fallback_required_for_conflict": True,
        "cost_units": {"acquisition_query": 1, "replay_action": 1, "validation_query": 1},
        "promotion_authorized": False,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "interpretation": "Behavioral-signature compression retains A/B/C under capacity two and abstains on a conflicting signature. This is a narrow capacity repair candidate; it does not establish context-independent continual learning.",
    }
    (ROOT / "verification" / "AUDIT_G4_SHARED_CAPACITY_SIGNATURE_COST.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({key: out[key] for key in ("capacity", "acquisition_queries", "return_replays_passed", "conflict_abstained", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
