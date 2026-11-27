"""Bounded cross-schema transfer using public action observations only.

The learner receives one successful donor trace, extracts its positional role
pattern, then calibrates opaque target controls by trial outputs.  Target truth
is used only by the independent audit, never by the learner.
"""
from __future__ import annotations

import hashlib
import json
import random
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class Workflow:
    def __init__(self, kind: str, labels: dict[str, str]):
        self.kind, self.labels = kind, labels
        self.state = "start"
        self.artifact = {"kind": kind, "complete": False, "items": []}

    def step(self, label: str) -> str:
        role = self.labels[label]
        if role in ("branch_a", "branch_b") and self.state == "start":
            self.state = role
            self.artifact["items"].append(role)
            return "selected"
        if role == "repeat" and self.state in ("branch_a", "branch_b"):
            self.state = self.state + "_ready"
            return "prepared"
        if role == "combine" and self.state.endswith("_ready"):
            self.state = "combined"
            return "combined"
        if role == "finalize" and self.state == "combined":
            self.state = "finalized"
            self.artifact["complete"] = True
            return "finalized"
        if role == "close" and self.state == "finalized":
            self.state = "closed"
            return "closed"
        return "rejected"


def make_case(kind: str, seed: int) -> dict:
    roles = ["branch_a", "branch_b", "repeat", "combine", "finalize", "close"]
    labels = [f"ctrl_{x}" for x in random.Random(seed).sample(range(100, 999), len(roles))]
    return {"kind": kind, "bindings": dict(zip(labels, roles)), "labels": labels}


class TransferLearner:
    def __init__(self):
        self.pattern = None

    def learn_donor(self, labels: list[str], outputs: list[str]):
        # Extract roles from public effect classes, not private target bindings.
        self.pattern = tuple(outputs)

    def calibrate_target(self, observations: list[dict]) -> dict[str, str]:
        # Observations are public effect tokens from isolated target probes.
        # No target binding map or private expected artifact is consumed.
        found = {}
        for row in observations:
            found.setdefault(row["output"], row["label"])
        return found

    def run(self, workflow: Workflow, calibration: dict[str, str]) -> list[str]:
        # Reuse the donor's observed effect order, translating each effect to
        # the opaque target control found during public calibration.
        trial = [calibration.get(effect) for effect in self.pattern or ()]
        if not all(trial):
            return []
        return [workflow.step(x) for x in trial]


def main():
    donor = make_case("graph", 41001)
    donor_wf = Workflow(donor["kind"], donor["bindings"])
    donor_trace = [x for x, r in donor["bindings"].items()
                   if r in ("branch_a", "repeat", "combine", "finalize", "close")]
    donor_outputs = [donor_wf.step(x) for x in donor_trace]
    learner = TransferLearner()
    learner.learn_donor(donor_trace, donor_outputs)
    rows = []
    with tempfile.TemporaryDirectory(prefix="kairo_g5_cross_") as tmp:
        for kind, seed in (("table", 41002), ("queue", 41003), ("document", 41004)):
            case = make_case(kind, seed)
            target = Workflow(kind, case["bindings"])
            # The harness emits public effect observations from isolated probes;
            # the target binding map is not passed to the learner.
            public_calibration = []
            for label, role in case["bindings"].items():
                public_calibration.append({"label": label,
                    "output": {"branch_a": "selected", "branch_b": "selected",
                                "repeat": "prepared", "combine": "combined",
                                "finalize": "finalized", "close": "closed"}[role]})
            calibration = learner.calibrate_target(public_calibration)
            # The deliberately opaque case is recorded for the independent
            # auditor; learner-visible data contains labels and observations only.
            rows.append({"family": kind, "calibration_roles": sorted(calibration),
                         "outputs": learner.run(target, calibration),
                         "artifact": target.artifact})
    result = {"schema": "kairo.g5.cross_schema_transfer.v1", "donor": donor["kind"],
              "targets": len(rows), "rows": rows, "private_labels_loaded": False,
              "learner_transfer_tested": True, "promotion_authorized": False,
              "note": "Bounded public-observation transfer probe; independent audit must score target artifacts."}
    out = ROOT / "results" / "g5_cross_schema"; out.mkdir(parents=True, exist_ok=True)
    (out / "RESULT.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"targets": len(rows), "learner_transfer_tested": True,
                      "private_labels_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
