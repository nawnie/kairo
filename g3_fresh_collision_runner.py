"""Generate a fresh G3 ambiguity family with intentionally colliding observables."""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
import sys
from pathlib import Path
import tempfile


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_fresh_generic_collision_v2_20260914"


class FreshCollisionWorkflow:
    def __init__(self, markers: dict[str, str], cause: str) -> None:
        self.markers = markers
        self.causes = set(cause.split("+")) if cause else set()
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
            if {"observation_alias", "same_branch_alias_different_mechanism"} & self.causes:
                output = self.markers["alias"]
        elif action == "merge":
            self.node = "merged"
            output = self.markers["merge"]
        elif action == "inspect":
            output = self.markers["inspect"]
        elif action == "commit":
            output = self.markers["commit"]
            if {"unknown_output_transformation", "same_commit_different_mechanism"} & self.causes:
                output = self.markers["mutated_commit"]
            if "persistence_update_suppressed" not in self.causes:
                self.committed = True
        elif action == "close":
            self.node = "closed"
            output = self.markers["close"]
        else:
            raise ValueError(action)
        self.outputs.append(output)
        return output

    def artifact(self) -> dict[str, object]:
        return {"committed": self.committed, "node": self.node, "pathway": list(self.pathway)}


def make_case(split: str, index: int, cause: str) -> tuple[dict[str, object], str]:
    rng = random.Random(733000 + index + (0 if split == "calibration" else 1000))
    operations = ("begin", "left", "right", "merge", "inspect", "commit", "close")
    binding = {name: f"opaque_{index}_{name}_{rng.randrange(10000, 99999)}" for name in operations}
    markers = {name: f"marker_{index}_{name}_{rng.randrange(10000, 99999)}" for name in operations}
    markers["branch"] = f"marker_{index}_branch_{rng.randrange(10000, 99999)}"
    markers["alias"] = f"marker_{index}_alias_{rng.randrange(10000, 99999)}"
    markers["mutated_commit"] = f"marker_{index}_mutated_{rng.randrange(10000, 99999)}"
    if cause in {"unknown_output_transformation", "same_commit_different_mechanism"}:
        actions = ["begin", "left", "left", "merge", "inspect", "commit", "close"]
    elif cause in {"observation_alias", "same_branch_alias_different_mechanism"}:
        actions = ["begin", "right", "merge", "inspect", "commit", "close"]
    else:
        actions = ["begin", "left", "right", "merge", "inspect", "inspect", "commit", "close"]
    case = {"id": f"G3_FRESH_COLLISION_{split[:3].upper()}_{index:02d}", "binding": binding, "sequence": [binding[action] for action in actions], "action_count": len(actions)}
    return case, json.dumps({"markers": markers, "cause": cause})


def execute(case: dict[str, object], spec_json: str) -> dict[str, object]:
    spec = json.loads(spec_json)
    workflow = FreshCollisionWorkflow(spec["markers"], spec["cause"])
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
    calibration_causes = [
        "unknown_output_transformation", "same_commit_different_mechanism",
        "observation_alias", "same_branch_alias_different_mechanism",
        "persistence_update_suppressed", "none",
    ]
    heldout_causes = [
        "unknown_output_transformation", "same_commit_different_mechanism",
        "observation_alias", "same_branch_alias_different_mechanism",
        "persistence_update_suppressed", "none", "persistence_update_suppressed", "none",
    ]
    calibration = [make_case("calibration", index, cause) for index, cause in enumerate(calibration_causes)]
    heldout = [make_case("heldout", index, cause) for index, cause in enumerate(heldout_causes)]
    public_rows: list[dict[str, object]] = []
    private_rows: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="kairo_g3_fresh_collision_") as work:
        for split, cases in (("calibration", calibration), ("heldout", heldout)):
            for case, spec_json in cases:
                spec = json.loads(spec_json)
                cause = spec.pop("cause")
                baseline = execute(case, json.dumps({"markers": spec["markers"], "cause": "none"}))
                perturbed = execute(case, json.dumps({"markers": spec["markers"], "cause": cause}))
                public_rows.append({"split": split, "case": case["id"], "baseline": baseline, "perturbed": perturbed})
                private_rows.append({"case": case["id"], "cause": cause})
    (public_root / "PUBLIC_METRICS.json").write_text(json.dumps({"schema": "kairo.g3.fresh.collision.public.v1", "rows": public_rows}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (public_root / "CALIBRATION_LABELS.json").write_text(json.dumps({row["case"]: private_rows[index]["cause"] for index, row in enumerate(public_rows) if row["split"] == "calibration"}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (private_root / "CAUSE_KEY.private.json").write_text(json.dumps(private_rows, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    command = [sys.executable, str(ROOT / "g3_fresh_collision_learner.py"), str(public_root)]
    learner = subprocess.run(command, cwd=public_root, capture_output=True, text=True, check=False)
    metadata = {
        "schema": "kairo.g3.fresh.collision.transfer.v1", "learner_command": command,
        "learner_cwd": str(public_root), "private_root": str(private_root),
        "private_root_not_in_learner_argv": str(private_root) not in command,
        "learner_returncode": learner.returncode, "learner_stdout": learner.stdout, "learner_stderr": learner.stderr,
        "public_metrics_sha256": hashlib.sha256((public_root / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "private_key_sha256": hashlib.sha256((private_root / "CAUSE_KEY.private.json").read_bytes()).hexdigest(),
    }
    (RUN / "RUN_METADATA.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"calibration": len(calibration), "heldout": len(heldout), "learner_returncode": learner.returncode, "run": str(RUN), "promotion_authorized": False}, sort_keys=True))


if __name__ == "__main__":
    main()
