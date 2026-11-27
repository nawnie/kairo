import json
import tempfile
from pathlib import Path
from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_counterfactual"
OPS = ["begin", "left", "right", "merge", "commit", "inspect", "reopen", "close"]
KINDS = ["unknown_output_transformation", "persistence_update_suppressed", "observation_alias", "none", "unknown_output_transformation+persistence_update_suppressed", "persistence_update_suppressed+observation_alias"]


class CounterfactualWorkflow(GraphWorkflow):
    def __init__(self, root, case, kinds):
        self.kinds = set(kinds); super().__init__(root, case)

    def _write(self, value):
        if "persistence_update_suppressed" in self.kinds and self.node == "merged":
            self.meters["writes"] += 0
            return
        return super()._write(value)

    def step(self, action):
        output = super().step(action)
        if "unknown_output_transformation" in self.kinds and output == "path_verified": output = "path_verified_transformed"
        if "observation_alias" in self.kinds and output in ("left_taken", "right_taken"): output = "branch_taken"
        return output


def make_case(i):
    shift = (i * 3 + 2) % 8
    return {"id": f"G3_CF_{i+1}", "bindings": {f"op_{j}": OPS[(j + shift) % 8] for j in range(8)}, "expected_path": ["R" if i % 2 else "L"], "baseline": {"node": "root", "pathway": [], "committed": False}}


def sequence(case):
    inverse = {v: k for k, v in case["bindings"].items()}
    side = inverse["left" if case["expected_path"] == ["L"] else "right"]
    return [inverse["begin"], side, side, inverse["merge"], inverse["inspect"], inverse["commit"], inverse["close"]]


def run_one(root, case, kinds):
    w = CounterfactualWorkflow(root, case, kinds)
    outputs = [w.step(a) for a in sequence(case)]
    return {"outputs": outputs, "artifact": w.persisted()}


def main():
    public, private = [], []
    with tempfile.TemporaryDirectory(prefix="kairo_g3_cf_") as d:
        for i, kind in enumerate(KINDS):
            case = make_case(i); base = run_one(Path(d) / f"base_{i}", case, [])
            perturbed = run_one(Path(d) / f"perturbed_{i}", case, kind.split("+"))
            public.append({"case": case["id"], "baseline": base, "perturbed": perturbed})
            private.append({"case": case["id"], "kind": kind, "expected": {"output_integrity": "unknown_output_transformation" not in kind, "observation_integrity": "observation_alias" not in kind, "persistence_integrity": "persistence_update_suppressed" not in kind}})
    RUN.mkdir(parents=True, exist_ok=True); (RUN / "PUBLIC_OBSERVATIONS.json").write_text(json.dumps(public, indent=2) + "\n"); (RUN / "PRIVATE_EXPECTED.json").write_text(json.dumps(private, indent=2) + "\n")
    print(json.dumps({"cases": len(public), "private_key_written_for_audit_only": True}, sort_keys=True))


if __name__ == "__main__": main()
