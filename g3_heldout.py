"""Generate and run held-out G3 evaluator cases; learner never reads this key."""
import json
from pathlib import Path
from kairo_g3.run_controls import PerturbedWorkflow, CONTROLS

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "g3_heldout"
DATA = ROOT / "datasets" / "g3_heldout"
OPS = ["begin", "left", "right", "merge", "commit", "inspect", "reopen", "close"]
KINDS = ["unknown_output_transformation", "persistence_update_suppressed", "observation_alias", "none"]


def make_cases():
    public, private = [], []
    for i in range(8):
        shift = (i * 5 + 2) % 8
        bindings = {f"op_{j}": OPS[(j + shift) % 8] for j in range(8)}
        branch = "R" if i % 2 else "L"
        case_id = f"G3_H{i+1}"
        public.append({"id": case_id, "variant_id": f"h{i+1}x", "baseline": {"node": "root", "pathway": [], "committed": False}, "bindings": bindings})
        private.append({"id": case_id, "kind": KINDS[i % 4], "expected_path": [branch], "final_expected": {"node": "merged", "pathway": [branch], "committed": True}})
    return public, private


def actions(case, path, control):
    inverse = {v: k for k, v in case["bindings"].items()}
    side = inverse["left" if path == ["L"] else "right"]
    seq = [inverse["begin"], side, side, inverse["merge"], inverse["inspect"], inverse["commit"], inverse["close"]]
    if control == "updater_disabled": seq = [x for x in seq if x != inverse["commit"]]
    return seq


def main():
    public, private = make_cases(); DATA.mkdir(parents=True, exist_ok=True); OUT.mkdir(parents=True, exist_ok=True)
    (DATA / "public_cases.json").write_text(json.dumps(public, indent=2) + "\n")
    (DATA / "CAUSE_KEY.private.json").write_text(json.dumps(private, indent=2) + "\n")
    rows = []
    for case, truth in zip(public, private):
        for control in CONTROLS:
            work = PerturbedWorkflow(OUT / f"{case['id']}_{control}", {**case, "expected_path": truth["expected_path"]}, truth["kind"])
            outputs = [work.step(a) for a in actions(case, truth["expected_path"], control)]
            persisted = work.persisted()
            rows.append({"case": case["id"], "control": control, "artifact_correct": persisted == truth["final_expected"], "exact_behavior": outputs[-2:] == ["committed", "graph_closed"] if control != "updater_disabled" else False, "output_transform_seen": "path_verified_transformed" in outputs, "observation_alias_seen": "branch_taken" in outputs, "persistence_committed": bool(persisted.get("committed")), "commit_output_seen": "committed" in outputs, "outputs": outputs})
    (OUT / "METRICS.json").write_text(json.dumps({"schema": "kairo.g3.heldout.metrics.v1", "rows": rows, "cases": 8, "controls": 5}, indent=2) + "\n")
    print(json.dumps({"cases": 8, "controls": 5, "rows": len(rows)}, sort_keys=True))


if __name__ == "__main__": main()
