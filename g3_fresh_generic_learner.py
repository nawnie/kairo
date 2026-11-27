"""Public-only generic learner for the fresh G3 family."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


PUBLIC_ROOT = Path(sys.argv[1]).resolve()


def changed_runs(baseline: list[str], perturbed: list[str]) -> list[list[int]]:
    changed = [index for index, (left, right) in enumerate(zip(baseline, perturbed)) if left != right]
    runs: list[list[int]] = []
    for index in changed:
        if not runs or index != runs[-1][-1] + 1:
            runs.append([index])
        else:
            runs[-1].append(index)
    return runs


def features(run: list[int], length: int) -> tuple[float, float, float]:
    denominator = max(1, length - 1)
    return (run[0] / denominator, run[-1] / denominator, len(run) / max(1, length))


def distance(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return sum((a - b) ** 2 for a, b in zip(left, right))


def main() -> None:
    public = json.loads((PUBLIC_ROOT / "PUBLIC_METRICS.json").read_text(encoding="utf-8"))
    labels = json.loads((PUBLIC_ROOT / "CALIBRATION_LABELS.json").read_text(encoding="utf-8"))
    prototypes: list[dict[str, object]] = []
    zero: dict[bool, str] = {}
    for row in public["rows"]:
        if row["split"] != "calibration":
            continue
        baseline = row["baseline"]
        perturbed = row["perturbed"]
        runs = changed_runs(baseline["outputs"], perturbed["outputs"])
        artifact_delta = baseline["artifact"] != perturbed["artifact"]
        label = labels[row["case"]]
        if not runs:
            zero[artifact_delta] = label
        else:
            prototypes.append({"features": features(runs[0], len(baseline["outputs"])), "label": label})

    predictions: list[dict[str, object]] = []
    for row in public["rows"]:
        if row["split"] != "heldout":
            continue
        baseline = row["baseline"]
        perturbed = row["perturbed"]
        runs = changed_runs(baseline["outputs"], perturbed["outputs"])
        artifact_delta = baseline["artifact"] != perturbed["artifact"]
        if not runs:
            diagnosis: list[str] = [zero[artifact_delta]]
        else:
            diagnosis = []
            for run in runs:
                candidate = features(run, len(baseline["outputs"]))
                prototype = min(prototypes, key=lambda item: distance(candidate, tuple(item["features"])))
                diagnosis.append(str(prototype["label"]))
            if artifact_delta:
                diagnosis.append(zero[True])
        predictions.append({"case": row["case"], "diagnosis": diagnosis[0] if len(diagnosis) == 1 else sorted(set(diagnosis)), "run_count": len(runs), "artifact_delta": artifact_delta})

    learner = {
        "schema": "kairo.g3.fresh.generic.learner.v1",
        "private_key_loaded": False,
        "public_calibration_labels_only": True,
        "hardcoded_output_literals": [],
        "representation": "normalized_changed_position_runs_plus_artifact_delta",
        "predictions": predictions,
        "public_metrics_sha256": hashlib.sha256((PUBLIC_ROOT / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    (PUBLIC_ROOT / "LEARNER.json").write_text(json.dumps(learner, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"predictions": len(predictions), "private_key_loaded": False, "hardcoded_output_literals": 0}, sort_keys=True))


if __name__ == "__main__":
    main()
