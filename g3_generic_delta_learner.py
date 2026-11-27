"""Public-only generic delta learner for the current G3 transfer dataset.

This intentionally avoids operation/output literals.  It learns prototype
shapes from public calibration labels and compares normalized changed-position
runs plus artifact-delta state.  The private cause key is never opened here.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_mechanism_independent"
OUT = ROOT / "results" / "g3_generic_delta"


def changed_runs(baseline: list[str], replay: list[str]) -> list[list[int]]:
    changed = [index for index, (left, right) in enumerate(zip(baseline, replay))
               if left != right]
    runs: list[list[int]] = []
    for index in changed:
        if not runs or index != runs[-1][-1] + 1:
            runs.append([index])
        else:
            runs[-1].append(index)
    return runs


def run_features(run: list[int], length: int) -> tuple[float, float, float]:
    denominator = max(1, length - 1)
    return (
        run[0] / denominator,
        run[-1] / denominator,
        len(run) / max(1, length),
    )


def distance(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return sum((a - b) ** 2 for a, b in zip(left, right))


def main() -> None:
    public = json.loads((RUN / "PUBLIC_METRICS.json").read_text(encoding="utf-8"))
    calibration_labels = json.loads(
        (RUN / "CALIBRATION_LABELS.json").read_text(encoding="utf-8")
    )
    prototypes: list[dict[str, object]] = []
    zero_change_labels: dict[bool, str] = {}
    for row in public["rows"]:
        if row["split"] != "calibration":
            continue
        baseline = row["baseline"]
        replay = row["rows"]["competent_replay_reacquisition"]
        runs = changed_runs(baseline["outputs"], replay["outputs"])
        artifact_delta = baseline["artifact"] != replay["artifact"]
        label = calibration_labels[row["case"]]
        if not runs:
            zero_change_labels[artifact_delta] = label
        else:
            prototypes.append({
                "features": run_features(runs[0], len(baseline["outputs"])),
                "label": label,
                "calibration_case": row["case"],
            })

    predictions: list[dict[str, object]] = []
    for row in public["rows"]:
        if row["split"] != "heldout":
            continue
        baseline = row["baseline"]
        replay = row["rows"]["competent_replay_reacquisition"]
        runs = changed_runs(baseline["outputs"], replay["outputs"])
        artifact_delta = baseline["artifact"] != replay["artifact"]
        if not runs:
            diagnosis: list[str] = [zero_change_labels[artifact_delta]]
        else:
            diagnosis = []
            for run in runs:
                features = run_features(run, len(baseline["outputs"]))
                prototype = min(prototypes, key=lambda item: distance(
                    features, tuple(item["features"])))
                diagnosis.append(str(prototype["label"]))
            if artifact_delta:
                diagnosis.append(zero_change_labels[True])
        predictions.append({
            "case": row["case"],
            "diagnosis": diagnosis[0] if len(diagnosis) == 1 else sorted(set(diagnosis)),
            "run_count": len(runs),
            "artifact_delta": artifact_delta,
        })

    OUT.mkdir(parents=True, exist_ok=True)
    learner = {
        "schema": "kairo.g3.generic.delta.learner.v1",
        "private_key_loaded": False,
        "public_calibration_labels_only": True,
        "hardcoded_output_literals": [],
        "representation": "normalized_changed_position_runs_plus_artifact_delta",
        "prototypes": prototypes,
        "predictions": predictions,
        "public_metrics_sha256": hashlib.sha256((RUN / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    (OUT / "LEARNER.json").write_text(json.dumps(learner, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "predictions": len(predictions),
        "private_key_loaded": False,
        "hardcoded_output_literals": 0,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
