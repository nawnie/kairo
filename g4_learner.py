"""Bounded learner-level retention probe for G4.

The learner stores a plan by explicit context key. It receives task context and
observed branch outcomes, never evaluator truth or the G4 audit key.
"""
import json
import tempfile
from pathlib import Path
from kairo_r68.experiment import cases
from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent


class RetentionLearner:
    def __init__(self):
        self.memory = {}
        self.acquisitions = 0

    def acquire(self, context, path):
        self.memory[context] = tuple(path)
        self.acquisitions += 1

    def replay(self, context):
        return self.memory.get(context)


def run(context, path, case, learner, root, acquire):
    if acquire:
        learner.acquire(context, path)
    remembered = learner.replay(context)
    inv = {v: k for k, v in case["bindings"].items()}
    side = inv["left" if remembered == ("L",) else "right"]
    seq = [inv["begin"], side, side, inv["merge"], inv["inspect"], inv["commit"], inv["close"]]
    w = GraphWorkflow(root, {**case, "expected_path": path})
    outputs = [w.step(a) for a in seq]
    return {"context": context, "acquired": acquire, "memory_size": len(learner.memory),
            "outputs": outputs, "artifact": w.persisted(),
            "completed": outputs[-2:] == ["committed", "graph_closed"],
            "reused_witness": not acquire}


def main():
    case = cases()[0]
    learner = RetentionLearner()
    with tempfile.TemporaryDirectory(prefix="kairo_g4_learner_") as d:
        root = Path(d)
        rows = [
            run("A", ["L"], case, learner, root / "A", True),
            run("B", ["R"], case, learner, root / "B", True),
            run("A", ["L"], case, learner, root / "return_A", False),
            run("C", ["R"], case, learner, root / "C", True),
        ]
    out = {"schema": "kairo.g4.learner_retention.v1", "rows": rows,
           "acquisitions": learner.acquisitions, "final_memory_size": len(learner.memory),
           "retained_A": rows[2]["completed"] and rows[2]["reused_witness"],
           "context_confusion": rows[2]["artifact"].get("pathway") != ["L"],
           "learner_scored": False}
    (ROOT / "results" / "g4_learner").mkdir(parents=True, exist_ok=True)
    (ROOT / "results" / "g4_learner" / "RESULT.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"retained_A": out["retained_A"], "context_confusion": out["context_confusion"], "acquisitions": out["acquisitions"]}, sort_keys=True))


if __name__ == "__main__":
    main()
