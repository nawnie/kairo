"""Adversarial G4 control for lossy behavioral-signature compression."""
from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


class SignatureLearner:
    def __init__(self, capacity=2):
        self.capacity = capacity
        self.context_to_signature = {}
        self.signature_to_path = {}

    def acquire(self, context, observed_signature, required_path):
        self.context_to_signature[context] = observed_signature
        self.signature_to_path[observed_signature] = tuple(required_path)

    def replay(self, context):
        signature = self.context_to_signature.get(context)
        return self.signature_to_path.get(signature)


def main():
    learner = SignatureLearner()
    learner.acquire("A", ("stable_observation",), ["L"])
    learner.acquire("C", ("stable_observation",), ["R"])
    a = learner.replay("A")
    c = learner.replay("C")
    out = {
        "schema": "kairo.g4.compression.conflict.v1",
        "capacity": learner.capacity,
        "shared_signature": True,
        "required_A": ["L"], "required_C": ["R"],
        "replayed_A": list(a) if a else None, "replayed_C": list(c) if c else None,
        "A_preserved": a == ("L",), "C_preserved": c == ("R",),
        "aliasing_detected": a != ("L",) or c != ("R",),
        "promotion_authorized": False,
        "interpretation": "Behavioral-signature compression aliases contexts when the observed signature is insufficient to distinguish their required outcomes; a safe repair needs conflict detection and fallback retention."
    }
    (ROOT / "verification" / "AUDIT_G4_COMPRESSION_CONFLICT.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("shared_signature", "A_preserved", "C_preserved", "aliasing_detected", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
