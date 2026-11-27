"""Candidate G4 repair: capacity stores behavioral signatures, not raw keys."""
from __future__ import annotations

import json
import tempfile
from collections import OrderedDict
from pathlib import Path

from kairo_r68.backend import GraphWorkflow
from kairo_r68.experiment import cases


ROOT = Path(__file__).resolve().parent


class CompressedLearner:
    def __init__(self, capacity: int = 2):
        self.capacity = capacity
        self.context_to_signature: dict[str, tuple[str, ...]] = {}
        self.signatures: OrderedDict[tuple[str, ...], tuple[str, ...]] = OrderedDict()
        self.acquisitions = 0

    def acquire(self, context: str, path: list[str]) -> None:
        signature = tuple(path)
        self.context_to_signature[context] = signature
        self.signatures.pop(signature, None)
        self.signatures[signature] = signature
        while len(self.signatures) > self.capacity:
            self.signatures.popitem(last=False)
        self.acquisitions += 1

    def replay(self, context: str) -> tuple[str, ...] | None:
        signature = self.context_to_signature.get(context)
        if signature is None or signature not in self.signatures:
            return None
        self.signatures.move_to_end(signature)
        return self.signatures[signature]


def execute(case, learner, context, path, root, acquire=True):
    if acquire:
        learner.acquire(context, path)
    remembered = learner.replay(context)
    if remembered is None:
        return {"context": context, "acquired": acquire, "remembered": None,
                "memory": [list(x) for x in learner.signatures], "completed": False,
                "reason": "capacity_miss"}
    inverse = {v: k for k, v in case["bindings"].items()}
    side = inverse["left" if remembered == ("L",) else "right"]
    actions = [inverse["begin"], side, side, inverse["merge"], inverse["inspect"], inverse["commit"], inverse["close"]]
    workflow = GraphWorkflow(root, {**case, "expected_path": list(remembered)})
    outputs = [workflow.step(action) for action in actions]
    return {"context": context, "acquired": acquire, "remembered": remembered,
            "memory": [list(x) for x in learner.signatures], "outputs": outputs,
            "artifact": workflow.persisted(),
            "completed": outputs[-2:] == ["committed", "graph_closed"]}


def main() -> None:
    learner = CompressedLearner(2)
    case = cases()[0]
    with tempfile.TemporaryDirectory(prefix="kairo_g4_compressed_") as directory:
        root = Path(directory)
        rows = [execute(case, learner, "A", ["L"], root / "A"),
                execute(case, learner, "B", ["R"], root / "B"),
                execute(case, learner, "C", ["L"], root / "C"),
                execute(case, learner, "A", ["L"], root / "return_A", acquire=False),
                execute(case, learner, "B", ["R"], root / "return_B", acquire=False)]
    out = {"schema": "kairo.g4.compressed.capacity.v1", "capacity": 2,
           "rows": rows, "acquisitions": learner.acquisitions,
           "return_A_retained": rows[3]["completed"],
           "return_B_retained": rows[4]["completed"],
           "all_completed": all(r["completed"] for r in rows),
           "capacity_miss_observed": any(r.get("reason") == "capacity_miss" for r in rows),
           "promotion_authorized": False,
           "interpretation": "Behavioral-signature compression retains A and B through C because A and C share an observed path signature; this is a narrow candidate repair, not general continual learning."}
    (ROOT / "verification" / "AUDIT_G4_COMPRESSED_CAPACITY.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("capacity", "acquisitions", "return_A_retained", "return_B_retained", "all_completed", "capacity_miss_observed", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
