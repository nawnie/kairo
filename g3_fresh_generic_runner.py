"""Generate a fresh, opaque G3 counterfactual family with sealed learner input."""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
import sys
from pathlib import Path
import tempfile


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_fresh_generic_v2_20260914"
CAUSES = ("unknown_output_transformation", "observation_alias", "persistence_update_suppressed", "none")


class FreshWorkflow:
    def __init__(self, markers: dict[str, str], perturbation: str) -> None:
        self.markers = markers
        self.perturbations = set(perturbation.split("+")) if perturbation else set()
        self.node = "root"
        self.pathway: list[str] = []
        self.committed = False
        self.outputs: list[str] = []

    def step(self, action: str) -> str:
        if action == "begin":
            self.node = "open"
            output = self.markers["begin"]
        elif action in {"left", "right"}:
            self.node = "branch"
            self.pathway.append(action[0].upper())
            output = self.markers["branch"]
            if "observation_alias" in self.perturbations:
                output = self.markers["alias"]
        elif action == "merge":
            self.node = "merged"
            output = self.markers["merge"]
        elif action == "inspect":
            output = self.markers["inspect"]
        elif action == "commit":
            output = self.markers["commit"]
            if "unknown_output_transformation" in self.perturbations:
                output = self.markers["mutated_commit"]
            if "persistence_update_suppressed" not in self.perturbations:
                self.committed = True
        elif action == "close":
            self.node = "closed"
            output = self.markers["close"]
        else:
            raise ValueError(f"unknown action: {action}")
        self.outputs.append(output)
        return output

    def artifact(self) -> dict[str, object]:
        return {"committed": self.committed, "node": self.node, "pathway": list(self.pathway)}


def make_case(split: str, index: int, cause: str) -> tuple[dict[str, object], str]:
    rng = random.Random(611000 + index + (0 if split == "calibration" else 1000))
    alphabet = [f"a{index}_{letter}_{rng.randrange(1000, 9999)}" for letter in "ABCDEFG"]
    operations = ("begin", "left", "right", "merge", "inspect", "commit", "close")
    binding = dict(zip(operations, alphabet))
    side = "left" if (index + (0 if split == "calibration" else 1)) % 2 == 0 else "right"
    repeats = (2 + index % 2) if split == "calibration" else (2 + (index * 3) % 4)
    inspections = (1 + index % 2) if split == "calibration" else (1 + (index * 2) % 4)
    sequence = ["begin"] + [side] * repeats + ["merge"] + ["inspect"] * inspections + ["commit", "close"]
    markers = {name: f"m_{index}_{name}_{rng.randrange(10000, 99999)}" for name in operations}
    markers["branch"] = f"m_{index}_branch_{rng.randrange(10000, 99999)}"
    markers["alias"] = f"m_{index}_alias_{rng.randrange(10000, 99999)}"
    markers["mutated_commit"] = f"m_{index}_mutated_{rng.randrange(10000, 99999)}"
    case = {
        "id": f"G3_FRESH_GENERIC_{split[:3].upper()}_{index:02d}",
        "binding": binding,
        "sequence": [binding[action] for action in sequence],
        "action_count": len(sequence),
    }
    return case, json.dumps({"markers": markers, "sequence": sequence, "cause": cause})


def execute(case: dict[str, object], private_spec: str, root: Path) -> dict[str, object]:
    spec = json.loads(private_spec)
    workflow = FreshWorkflow(spec["markers"], spec["cause"])
    inverse = {value: key for key, value in case["binding"].items()}
    for token in case["sequence"]:
        workflow.step(inverse[token])
    return {"outputs": workflow.outputs, "artifact": workflow.artifact()}


def main() -> None:
    if RUN.exists():
        raise FileExistsError(f"refusing to overwrite immutable run directory: {RUN}")
    public_root = RUN / "public"
    private_root = RUN / "private"
    public_root.mkdir(parents=True)
    private_root.mkdir()
    calibration = [(make_case("calibration", index, CAUSES[index])) for index in range(4)]
    heldout_causes = [CAUSES[0], CAUSES[1], CAUSES[2], CAUSES[0], CAUSES[1], CAUSES[2],
                      "unknown_output_transformation+observation_alias",
                      "observation_alias+persistence_update_suppressed",
                      "unknown_output_transformation+persistence_update_suppressed",
                      CAUSES[3],
                      "unknown_output_transformation+observation_alias+persistence_update_suppressed",
                      CAUSES[3]]
    heldout = [(make_case("heldout", index, cause)) for index, cause in enumerate(heldout_causes)]

    public_rows: list[dict[str, object]] = []
    private_rows: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="kairo_g3_fresh_generic_") as work:
        work_root = Path(work)
        for split, cases in (("calibration", calibration), ("heldout", heldout)):
            for case, spec_json in cases:
                spec = json.loads(spec_json)
                cause = spec.pop("cause")
                markers = spec["markers"]
                baseline_spec = json.dumps({"markers": markers, "sequence": spec["sequence"], "cause": "none"})
                baseline = execute(case, baseline_spec, work_root / f"{case['id']}_baseline")
                perturbed = execute(case, json.dumps({"markers": markers, "sequence": spec["sequence"], "cause": cause}), work_root / f"{case['id']}_perturbed")
                public_rows.append({"split": split, "case": case["id"], "baseline": baseline, "perturbed": perturbed})
                private_rows.append({
                    "case": case["id"],
                    "cause": cause.split("+") if "+" in cause else cause,
                    "binding_sha256": hashlib.sha256(json.dumps(case["binding"], sort_keys=True).encode()).hexdigest(),
                })

    (public_root / "PUBLIC_METRICS.json").write_text(json.dumps({"schema": "kairo.g3.fresh.generic.public.v1", "rows": public_rows}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (public_root / "CALIBRATION_LABELS.json").write_text(json.dumps({row["case"]: private_rows[index]["cause"] for index, row in enumerate(public_rows) if row["split"] == "calibration"}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (private_root / "CAUSE_KEY.private.json").write_text(json.dumps(private_rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    learner_command = [sys.executable, str(ROOT / "g3_fresh_generic_learner.py"), str(public_root)]
    learner = subprocess.run(learner_command, cwd=public_root, capture_output=True, text=True, check=False)
    metadata = {
        "schema": "kairo.g3.fresh.generic.transfer.v1",
        "learner_command": learner_command,
        "learner_cwd": str(public_root),
        "private_root": str(private_root),
        "private_root_not_in_learner_argv": str(private_root) not in learner_command,
        "learner_returncode": learner.returncode,
        "learner_stdout": learner.stdout,
        "learner_stderr": learner.stderr,
        "public_metrics_sha256": hashlib.sha256((public_root / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "private_key_sha256": hashlib.sha256((private_root / "CAUSE_KEY.private.json").read_bytes()).hexdigest(),
        "runner_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "promotion_authorized": False,
    }
    (RUN / "RUN_METADATA.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"run": str(RUN), "calibration": 4, "heldout": 12, "learner_returncode": learner.returncode, "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
