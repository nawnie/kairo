"""Generate G3 cases where causal observations insert an extra event."""
import hashlib
import json
import random
import tempfile
from pathlib import Path
from g3_mechanism_variation import W, CAUSES, CONTROLS

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_insertion_variation"
OPS = ("begin", "left", "right", "merge", "commit", "inspect", "close")


def make_case(split, i):
    shift = (i * 3 + (0 if split == "calibration" else 2)) % 7
    bindings = {f"q{j}": OPS[(j + shift) % 7] for j in range(7)}
    inv = {v: k for k, v in bindings.items()}
    side = "left" if i % 2 == 0 else "right"
    inspections = 2 + (i % 3) if split == "calibration" else 3 + ((i * 2) % 4)
    sequence = [inv["begin"], inv[side], inv[side], inv["merge"]]
    sequence += [inv["inspect"]] * inspections + [inv["commit"], inv["close"]]
    return {"id": f"G3_INS_{split[:3].upper()}_{i:02d}", "bindings": bindings, "expected_path": [side[0].upper()], "sequence": sequence}


def actions(case, control):
    sequence = list(case["sequence"])
    inv = {v: k for k, v in case["bindings"].items()}
    side = inv["left" if case["expected_path"] == ["L"] else "right"]
    if control == "growth_disabled": sequence.remove(side)
    elif control == "updater_disabled": sequence.remove(inv["commit"])
    elif control == "random_memory_matched": sequence[sequence.index(side)] = inv["right" if side == inv["left"] else "left"]
    return sequence


def execute(case, cause, variant, control, root, token):
    # For the insertion discriminator, keep the underlying trace unchanged for
    # the two observable-insertion causes; the only perturbation is the extra
    # public event inserted below. Persistence remains a real artifact change.
    workflow_cause = cause if cause == "persistence_update_suppressed" else "none"
    workflow = W(root, case, workflow_cause, variant, control, token)
    outputs = [workflow.step(action) for action in actions(case, control)]
    if control == "competent_replay_reacquisition":
        if cause == "unknown_output_transformation":
            index = next(i for i, value in enumerate(outputs) if value == "path_verified" or str(value).startswith(("verified_", "V2:")))
            outputs.insert(index + 1, f"extra_transform_{token}")
        elif cause == "observation_alias":
            index = next(i for i, value in enumerate(outputs) if value in ("left_taken", "right_taken") or str(value).startswith(("branch_", "OBS_ALIAS_")))
            outputs.insert(index + 1, f"extra_alias_{token}")
    return {"outputs": outputs, "artifact": workflow.persisted()}


def main():
    calibration = [(make_case("calibration", i), CAUSES[i]) for i in range(3)]
    heldout = [(make_case("heldout", i), CAUSES[i % 3]) for i in range(12)]
    public, private = [], []
    with tempfile.TemporaryDirectory(prefix="kairo_g3_insert_") as temp:
        for split, items in (("calibration", calibration), ("heldout", heldout)):
            for case, cause in items:
                token = f"iv_{random.Random(97000 + len(public)).randrange(10000, 99999)}"
                base = execute(case, "none", split, "competent_replay_reacquisition", Path(temp) / f"{case['id']}_base", token)
                rows = {control: execute(case, cause, split, control, Path(temp) / f"{case['id']}_{control}", token) for control in CONTROLS}
                public.append({"split": split, "case": case["id"], "baseline": base, "rows": rows})
                private.append({"case": case["id"], "cause": cause})
    RUN.mkdir(parents=True, exist_ok=True)
    (RUN / "PUBLIC_METRICS.json").write_text(json.dumps({"schema": "kairo.g3.insertion_variation.public.v1", "rows": public}, indent=2) + "\n")
    (RUN / "CALIBRATION_LABELS.json").write_text(json.dumps({case["id"]: cause for case, cause in calibration}, indent=2) + "\n")
    (RUN / "CAUSE_KEY.private.json").write_text(json.dumps(private, indent=2) + "\n")
    print(json.dumps({"calibration": len(calibration), "heldout": len(heldout), "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "promotion_eligible": False}, sort_keys=True))


if __name__ == "__main__":
    main()
