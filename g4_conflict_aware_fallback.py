"""G4 safety repair: detect signature conflicts and abstain rather than alias."""
from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


class ConflictAwareLearner:
    def __init__(self, capacity=2):
        self.capacity = capacity
        self.context_to_signature = {}
        self.signature_to_path = {}
        self.ambiguous = set()

    def acquire(self, context, observed_signature, required_path):
        path = tuple(required_path)
        self.context_to_signature[context] = observed_signature
        prior = self.signature_to_path.get(observed_signature)
        if prior is not None and prior != path:
            self.ambiguous.add(observed_signature)
        else:
            self.signature_to_path[observed_signature] = path

    def replay(self, context):
        signature = self.context_to_signature.get(context)
        if signature in self.ambiguous:
            return None
        return self.signature_to_path.get(signature)


def main():
    learner = ConflictAwareLearner(2)
    learner.acquire("A", ("stable",), ["L"])
    learner.acquire("B", ("other",), ["R"])
    learner.acquire("C", ("stable",), ["R"])
    a, b, c = learner.replay("A"), learner.replay("B"), learner.replay("C")
    out = {
        "schema": "kairo.g4.conflict.aware.fallback.v1", "capacity": learner.capacity,
        "ambiguous_signatures": [list(x) for x in learner.ambiguous],
        "replayed_A": list(a) if a else None, "replayed_B": list(b) if b else None,
        "replayed_C": list(c) if c else None,
        "A_abstained": a is None, "B_preserved": b == ("R",), "C_abstained": c is None,
        "silent_aliasing": False,
        "promotion_authorized": False,
        "interpretation": "Conflict detection prevents a wrong replay by abstaining on ambiguous signatures; it preserves the unambiguous B replay but requires fallback reacquisition for A and C."
    }
    (ROOT / "verification" / "AUDIT_G4_CONFLICT_AWARE_FALLBACK.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("A_abstained", "B_preserved", "C_abstained", "silent_aliasing", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
