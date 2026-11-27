"""Fresh G3 mechanism/order transfer fixture.

The public learner receives only paired baseline/replay traces and artifacts.
Cause assignments are written to a separate scorer-only key.  Calibration and
held-out cases use different bindings, sequence lengths, event positions, and
marker implementations.
"""
import hashlib
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_mechanism_independent"
OPS = ("begin", "left", "right", "merge", "commit", "inspect", "close")
CAUSES = ("unknown_output_transformation", "observation_alias", "persistence_update_suppressed")
CONTROLS = ("competent_replay_reacquisition", "growth_disabled", "updater_disabled", "random_memory_matched", "transformation_reuse_disabled")


class IndependentMechanismWorkflow(GraphWorkflow):
    def __init__(self, root, case, cause, split, control, token):
        self.cause = cause if isinstance(cause, set) else ({cause} if cause != "none" else set())
        self.split = split
        self.control = control
        self.token = token
        super().__init__(root, case)

    def _write(self, value):
        if "persistence_update_suppressed" in self.cause and self.node == "merged":
            if self.split == "heldout":
                value = {**value, "committed": False}
            else:
                return
        return super()._write(value)

    def step(self, action):
        out = super().step(action)
        if "unknown_output_transformation" in self.cause and self.control != "transformation_reuse_disabled" and out == "path_verified":
            # Different marker families across calibration and held-out runs.
            return f"signal::{self.token}" if self.split == "calibration" else f"diagnostic::{self.token[::-1]}"
        if "observation_alias" in self.cause and out in ("left_taken", "right_taken"):
            return f"route?{self.token}" if self.split == "calibration" else f"observation={self.token.upper()}"
        return out


def make_case(split, i):
    rng = random.Random(481000 + i + (0 if split == "calibration" else 100))
    perm = list(OPS)
    rng.shuffle(perm)
    bindings = {f"x{j}": perm[j] for j in range(len(perm))}
    inverse = {v: k for k, v in bindings.items()}
    side = "left" if (i + (0 if split == "calibration" else 1)) % 2 == 0 else "right"
    repeats = (2 + (i % 3)) if split == "calibration" else (3 + ((i * 2) % 4))
    inspections = (1 + (i % 3)) if split == "calibration" else (2 + ((i * 3) % 4))
    sequence = [inverse["begin"]] + [inverse[side]] * repeats + [inverse["merge"]]
    sequence += [inverse["inspect"]] * inspections + [inverse["commit"], inverse["close"]]
    return {"id": f"G3_IND_{split[:3].upper()}_{i:02d}", "bindings": bindings,
            "expected_path": ["L" if side == "left" else "R"], "sequence": sequence}


def actions(case, control):
    seq = list(case["sequence"])
    inv = {v: k for k, v in case["bindings"].items()}
    side = inv["left" if case["expected_path"] == ["L"] else "right"]
    if control == "growth_disabled":
        seq.remove(side)
    elif control == "updater_disabled":
        seq.remove(inv["commit"])
    elif control == "random_memory_matched":
        opposite = inv["right" if side == inv["left"] else "left"]
        seq[seq.index(side)] = opposite
    return seq


def execute(case, cause, split, control, root, token):
    w = IndependentMechanismWorkflow(root, case, cause, split, control, token)
    return {"outputs": [w.step(a) for a in actions(case, control)], "artifact": w.persisted(),
            "meters": dict(w.meters)}


def main():
    calibration = [(make_case("calibration", i), CAUSES[i]) for i in range(3)]
    calibration.append((make_case("calibration", 3), "none"))
    heldout_causes = [CAUSES[0], CAUSES[1], CAUSES[2], CAUSES[0], CAUSES[1], CAUSES[2],
                      {CAUSES[0], CAUSES[1]}, {CAUSES[1], CAUSES[2]}, {CAUSES[0], CAUSES[2]},
                      "none", {CAUSES[0], CAUSES[1], CAUSES[2]}, "none"]
    heldout = [(make_case("heldout", i), heldout_causes[i]) for i in range(len(heldout_causes))]
    public, private = [], []
    with tempfile.TemporaryDirectory(prefix="kairo_g3_independent_") as temp:
        for split, items in (("calibration", calibration), ("heldout", heldout)):
            for case, cause in items:
                token = f"ind_{len(public):02d}_{random.Random(77000 + len(public)).randrange(10000, 99999)}"
                base = execute(case, "none", split, CONTROLS[0], Path(temp) / f"{case['id']}_base", token)
                rows = {c: execute(case, cause, split, c, Path(temp) / f"{case['id']}_{c}", token) for c in CONTROLS}
                public.append({"split": split, "case": case["id"], "baseline": base, "rows": rows})
                private.append({"case": case["id"], "cause": sorted(cause) if isinstance(cause, set) else cause})
    RUN.mkdir(parents=True, exist_ok=True)
    (RUN / "PUBLIC_METRICS.json").write_text(json.dumps({"schema": "kairo.g3.mechanism.independent.public.v1", "rows": public}, indent=2) + "\n")
    (RUN / "CALIBRATION_LABELS.json").write_text(json.dumps({c["id"]: cause for c, cause in calibration}, indent=2) + "\n")
    (RUN / "CAUSE_KEY.private.json").write_text(json.dumps(private, indent=2) + "\n")
    subprocess.run([sys.executable, str(ROOT / "g3_mechanism_independent_learner.py")], check=True)
    subprocess.run([sys.executable, str(ROOT / "g3_mechanism_independent_audit.py")], check=True)
    print(json.dumps({"calibration": len(calibration), "heldout": len(heldout),
                      "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                      "promotion_eligible": False}, sort_keys=True))


if __name__ == "__main__":
    main()
