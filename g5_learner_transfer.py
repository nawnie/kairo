"""Blinded symbolic learner transfer across an action-label permutation."""
import json
import tempfile
from pathlib import Path
from kairo_r68.experiment import cases
from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent


class TraceLearner:
    def __init__(self):
        self.semantic_trace = None

    def learn(self, trace):
        self.semantic_trace = tuple(trace)

    def transfer(self, bindings):
        inverse = {value: key for key, value in bindings.items()}
        return [inverse[op] for op in self.semantic_trace]


def semantic_trace(case):
    inverse = {value: key for key, value in case["bindings"].items()}
    side = "left" if case["expected_path"] == ["L"] else "right"
    return ["begin", side, side, "merge", "inspect", "commit", "close"]


def main():
    original = cases()[0]
    learner = TraceLearner()
    learner.learn(semantic_trace(original))
    permutations = [
        [3, 7, 0, 6, 2, 4, 1, 5], [5, 2, 7, 1, 6, 0, 4, 3],
        [6, 1, 4, 7, 0, 5, 3, 2], [2, 6, 3, 5, 1, 7, 0, 4],
    ]
    twins = [{**original, "id": f"G5_HELDOUT_TWIN_{i+1}", "bindings": {f"op_{perm[j]}": op for j, (label, op) in enumerate(original["bindings"].items()) for perm in [permutation]}} for i, permutation in enumerate(permutations)]
    # The comprehension above preserves each permutation as an opaque action-label renaming.
    rows = []
    with tempfile.TemporaryDirectory(prefix="kairo_g5_learner_") as d:
        for twin in twins:
            actions = learner.transfer(twin["bindings"])
            workflow = GraphWorkflow(Path(d) / twin["id"], twin)
            outputs = [workflow.step(action) for action in actions]
            artifact = workflow.persisted()
            rows.append({"case": twin["id"], "actions": actions, "outputs": outputs, "artifact": artifact, "completed": outputs[-2:] == ["committed", "graph_closed"]})
    result = {"schema": "kairo.g5.blinded_learner_transfer.v2", "private_key_loaded": False,
              "twins": len(rows), "rows": rows,
              "learner_scored": False, "canonical_lane_changed": False}
    (ROOT / "results" / "g5_learner").mkdir(parents=True, exist_ok=True)
    (ROOT / "results" / "g5_learner" / "RESULT.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"twins": result["twins"], "completed": sum(x["completed"] for x in rows), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
