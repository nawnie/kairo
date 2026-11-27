"""Fresh G3 transfer with explicitly non-inert control interventions."""
from __future__ import annotations
import hashlib, json, random, tempfile
from pathlib import Path
from kairo_r68.backend import GraphWorkflow

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_noninert_controls"
CONTROLS = ("competent_replay_reacquisition", "growth_disabled", "updater_disabled", "random_memory_matched", "transformation_reuse_disabled")
CAUSES = ("unknown_output_transformation", "persistence_update_suppressed", "observation_alias", "none")
OPS = ("begin", "left", "right", "merge", "commit", "inspect", "close")

class Workflow(GraphWorkflow):
    def __init__(self, root, case, cause, control, token):
        self.cause, self.control, self.token = cause, control, token
        super().__init__(root, case)
    def _write(self, value):
        if self.cause == "persistence_update_suppressed" and self.node == "merged":
            return
        return super()._write(value)
    def step(self, action):
        out = super().step(action)
        if self.cause == "unknown_output_transformation" and out == "path_verified":
            if not (self.control == "transformation_reuse_disabled" and getattr(self, "_transformed_once", False)):
                self._transformed_once = True
                return f"verified_{self.token}"
        if self.cause == "observation_alias" and out in ("left_taken", "right_taken"):
            return f"branch_{self.token}"
        return out

def make_case(split, index):
    rng = random.Random(91000 + index + (0 if split == "calibration" else 1000))
    shift = rng.randrange(len(OPS)); bindings = {f"x{j}": OPS[(j + shift) % len(OPS)] for j in range(len(OPS))}
    side = "L" if rng.randrange(2) == 0 else "R"; inv = {v: k for k, v in bindings.items()}; chosen = inv["left" if side == "L" else "right"]
    return {"id": f"G3_NI_{split[:3].upper()}_{index:02d}", "bindings": bindings, "expected_path": [side], "sequence": [inv["begin"], chosen, chosen, inv["merge"], inv["inspect"], inv["inspect"], inv["commit"], inv["close"]]}

def sequence(case, control):
    seq = list(case["sequence"]); inv = {v: k for k, v in case["bindings"].items()}
    if control == "growth_disabled": seq.remove(inv["left"] if case["expected_path"] == ["L"] else inv["right"])
    elif control == "updater_disabled": seq.remove(inv["commit"])
    elif control == "random_memory_matched":
        side = inv["left"] if case["expected_path"] == ["L"] else inv["right"]
        seq[seq.index(side)] = inv["right"] if side == inv["left"] else inv["left"]
    return seq

def run_case(case, cause, control, root, token):
    work = Workflow(root, case, cause, control, token); outputs = [work.step(a) for a in sequence(case, control)]
    return {"outputs": outputs, "artifact": work.persisted(), "actions": len(outputs)}

def main():
    calibration = [(make_case("calibration", i), CAUSES[i]) for i in range(4)]
    heldout = [(make_case("heldout", i), CAUSES[i % len(CAUSES)]) for i in range(12)]
    public, private = [], []
    with tempfile.TemporaryDirectory(prefix="kairo_g3_ni_") as temp:
        for split, cases in (("calibration", calibration), ("heldout", heldout)):
            for case, cause in cases:
                token = f"t{random.Random(92000 + len(public)).randrange(10000, 99999)}"
                rows = {control: run_case(case, cause, control, Path(temp) / f"{case['id']}_{control}", token) for control in CONTROLS}
                public.append({"split": split, "case": case["id"], "rows": rows})
                private.append({"split": split, "case": case["id"], "cause": cause})
    RUN.mkdir(parents=True, exist_ok=True)
    (RUN / "PUBLIC_METRICS.json").write_text(json.dumps({"schema": "kairo.g3.noninert.public.v1", "controls": CONTROLS, "rows": public}, indent=2) + "\n")
    (RUN / "CAUSE_KEY.private.json").write_text(json.dumps(private, indent=2) + "\n")
    print(json.dumps({"calibration": 4, "heldout": 12, "controls": len(CONTROLS), "private_key_written_for_audit": True}, sort_keys=True))

if __name__ == "__main__": main()
