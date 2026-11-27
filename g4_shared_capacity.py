"""G4 shared-capacity negative control for the keyed retention learner."""
from __future__ import annotations

import json
import tempfile
from collections import OrderedDict
from pathlib import Path

from kairo_r68.backend import GraphWorkflow
from kairo_r68.experiment import cases


ROOT = Path(__file__).resolve().parent


class CapacityLearner:
    def __init__(self, capacity: int = 2):
        self.capacity = capacity
        self.memory: OrderedDict[str, tuple[str, ...]] = OrderedDict()
        self.acquisitions = 0

    def acquire(self, context: str, path: list[str]) -> None:
        self.memory.pop(context, None)
        self.memory[context] = tuple(path)
        while len(self.memory) > self.capacity:
            self.memory.popitem(last=False)
        self.acquisitions += 1

    def replay(self, context: str) -> tuple[str, ...] | None:
        value = self.memory.get(context)
        if value is not None:
            self.memory.move_to_end(context)
        return value


def execute(case, learner, context, path, root, acquire=True):
    if acquire:
        learner.acquire(context, path)
    remembered = learner.replay(context)
    if remembered is None:
        return {"context": context, "acquired": acquire, "remembered": None,
                "memory": list(learner.memory), "completed": False,
                "reason": "capacity_miss"}
    inverse = {v: k for k, v in case["bindings"].items()}
    side = inverse["left" if remembered == ("L",) else "right"]
    actions = [inverse["begin"], side, side, inverse["merge"], inverse["inspect"], inverse["commit"], inverse["close"]]
    workflow = GraphWorkflow(root, {**case, "expected_path": list(remembered)})
    outputs = [workflow.step(action) for action in actions]
    return {"context": context, "acquired": acquire, "remembered": remembered,
            "memory": list(learner.memory), "outputs": outputs,
            "artifact": workflow.persisted(),
            "completed": outputs[-2:] == ["committed", "graph_closed"]}


def main() -> None:
    case = cases()[0]
    learner = CapacityLearner(2)
    with tempfile.TemporaryDirectory(prefix="kairo_g4_capacity_") as directory:
        root = Path(directory)
        rows = [
            execute(case, learner, "A", ["L"], root / "A"),
            execute(case, learner, "B", ["R"], root / "B"),
            execute(case, learner, "C", ["L"], root / "C"),
            execute(case, learner, "A", ["L"], root / "return_A", acquire=False),
            execute(case, learner, "B", ["R"], root / "return_B", acquire=False),
        ]
    out = {"schema": "kairo.g4.shared.capacity.v1", "capacity": 2,
           "sequence": ["A", "B", "C", "return_A", "return_B"], "rows": rows,
           "acquisitions": learner.acquisitions,
           "return_A_retained": rows[3]["completed"],
           "return_B_retained": rows[4]["completed"],
           "capacity_miss_observed": any(r.get("reason") == "capacity_miss" for r in rows),
           "promotion_authorized": False,
           "interpretation": "Unlimited keyed retention is not evidence of shared-capacity continual learning; this control measures eviction under three contexts. LRU preserves the most recent B context while A is evicted."}
    (ROOT / "verification" / "AUDIT_G4_SHARED_CAPACITY.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: out[k] for k in ("capacity", "acquisitions", "return_A_retained", "return_B_retained", "capacity_miss_observed", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__": main()
