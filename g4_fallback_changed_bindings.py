"""G4 fallback candidate under changed bindings and an unfamiliar context."""
from __future__ import annotations

import json
import tempfile
from collections import OrderedDict
from pathlib import Path

from kairo_r68.backend import GraphWorkflow
from kairo_r68.experiment import cases


ROOT = Path(__file__).resolve().parent


class SafeLearner:
    def __init__(self, capacity=2):
        self.capacity = capacity
        self.context_to_signature = {}
        self.signature_to_path = OrderedDict()
        self.ambiguous = set()
        self.acquisitions = 0

    def acquire(self, context, signature, path):
        signature, path = tuple(signature), tuple(path)
        self.context_to_signature[context] = signature
        prior = self.signature_to_path.get(signature)
        if prior is not None and prior != path:
            self.ambiguous.add(signature)
        else:
            self.signature_to_path[signature] = path
        self.signature_to_path.move_to_end(signature)
        while len(self.signature_to_path) > self.capacity:
            self.signature_to_path.popitem(last=False)
        self.acquisitions += 1

    def replay(self, context):
        signature = self.context_to_signature.get(context)
        if signature in self.ambiguous:
            return None
        return self.signature_to_path.get(signature)


def replay(case, path, root):
    inverse = {v: k for k, v in case["bindings"].items()}
    side = inverse["left" if path == ("L",) else "right"]
    actions = [inverse["begin"], side, side, inverse["merge"], inverse["inspect"], inverse["commit"], inverse["close"]]
    workflow = GraphWorkflow(root, {**case, "expected_path": list(path)})
    outputs = [workflow.step(action) for action in actions]
    return {"outputs": outputs, "completed": outputs[-2:] == ["committed", "graph_closed"], "artifact": workflow.persisted(), "actions": len(actions)}


def main():
    learner = SafeLearner(2)
    original, changed = cases()[0], cases()[1]
    permutation = {f"op_{i}": f"op_{(i * 3 + 1) % 8}" for i in range(8)}
    changed_bindings = {permutation[k]: value for k, value in original["bindings"].items()}
    changed_case = {**original, "id": "G4_CHANGED_BINDINGS", "bindings": changed_bindings}
    with tempfile.TemporaryDirectory(prefix="kairo_g4_changed_") as directory:
        root = Path(directory)
        learner.acquire("A", ("path_verified",), ["L"])
        learner.acquire("B", ("path_verified", "right_capable"), ["R"])
        changed_replay = replay(changed_case, learner.replay("A"), root / "changed_A")
        unfamiliar_replay = replay(changed, learner.replay("B"), root / "unfamiliar_B")
    out = {
        "schema": "kairo.g4.fallback.changed.bindings.v1", "capacity": learner.capacity,
        "changed_binding_reuse": changed_replay, "unfamiliar_context_reuse": unfamiliar_replay,
        "acquisitions": learner.acquisitions,
        "changed_binding_passed": changed_replay["completed"],
        "unfamiliar_context_passed": unfamiliar_replay["completed"],
        "conflict_fallback_receipt": "verification/AUDIT_G4_CONFLICT_AWARE_FALLBACK.json",
        "promotion_authorized": False,
        "interpretation": "The candidate handles a changed action-label mapping and a supplied unfamiliar case only when the stored semantic signature is sufficient; the separate conflict control requires abstention for ambiguous signatures."
    }
    (ROOT / "verification" / "AUDIT_G4_FALLBACK_CHANGED_BINDINGS.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("changed_binding_passed", "unfamiliar_context_passed", "acquisitions", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
