"""Public-only collision-aware learner for the fresh G3 ambiguity family."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


PUBLIC_ROOT = Path(sys.argv[1]).resolve()


def changed_runs(baseline: list[str], perturbed: list[str]) -> tuple[tuple[int, ...], ...]:
    changed = [index for index, (left, right) in enumerate(zip(baseline, perturbed)) if left != right]
    runs: list[list[int]] = []
    for index in changed:
        if not runs or index != runs[-1][-1] + 1:
            runs.append([index])
        else:
            runs[-1].append(index)
    return tuple(tuple(run) for run in runs)


def feature(row: dict[str, object]) -> tuple[object, ...]:
    baseline = row["baseline"]
    perturbed = row["perturbed"]
    runs = changed_runs(baseline["outputs"], perturbed["outputs"])
    length = len(baseline["outputs"])
    denominator = max(1, length - 1)
    normalized = tuple((run[0] / denominator, run[-1] / denominator, len(run) / max(1, length)) for run in runs)
    return normalized, baseline["artifact"] != perturbed["artifact"]


def main() -> None:
    public = json.loads((PUBLIC_ROOT / "PUBLIC_METRICS.json").read_text(encoding="utf-8"))
    labels = json.loads((PUBLIC_ROOT / "CALIBRATION_LABELS.json").read_text(encoding="utf-8"))
    label_sets: dict[str, set[str]] = {}
    for row in public["rows"]:
        if row["split"] == "calibration":
            label_sets.setdefault(repr(feature(row)), set()).add(labels[row["case"]])
    predictions = []
    for row in public["rows"]:
        if row["split"] != "heldout":
            continue
        key = repr(feature(row))
        candidates = sorted(label_sets.get(key, set()))
        diagnosis = candidates[0] if len(candidates) == 1 else "unknown"
        predictions.append({"case": row["case"], "diagnosis": diagnosis, "feature_key": key, "abstained": diagnosis == "unknown", "candidate_labels": candidates})
    learner = {
        "schema": "kairo.g3.fresh.collision.learner.v1", "private_key_loaded": False,
        "public_calibration_labels_only": True, "hardcoded_output_literals": [],
        "representation": "normalized_changed_position_runs_plus_artifact_delta",
        "collision_policy": "abstain_when_calibration_feature_has_multiple_labels",
        "predictions": predictions,
        "public_metrics_sha256": hashlib.sha256((PUBLIC_ROOT / "PUBLIC_METRICS.json").read_bytes()).hexdigest(),
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    (PUBLIC_ROOT / "LEARNER.json").write_text(json.dumps(learner, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"predictions": len(predictions), "abstentions": sum(item["abstained"] for item in predictions), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
