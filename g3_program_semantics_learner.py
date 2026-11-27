"""Public-only adapter that applies the frozen G3 signature decoder."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from g3_mechanism_independent_learner import signature  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.public.read_text(encoding="utf-8"))
    labels = json.loads(args.calibration.read_text(encoding="utf-8"))
    prototypes = {
        signature(row): labels[row["case"]]
        for row in data["rows"]
        if row["split"] == "calibration"
    }
    bucket_to_cause = {}
    for observed_signature, label in prototypes.items():
        if len(observed_signature) == 1 and label != "none":
            bucket_to_cause[observed_signature[0]] = label
    predictions = []
    for row in data["rows"]:
        if row["split"] != "heldout":
            continue
        observed_signature = signature(row)
        if not observed_signature:
            diagnosis = prototypes.get((), "unknown")
        elif all(bucket in bucket_to_cause for bucket in observed_signature):
            diagnosis = sorted({bucket_to_cause[bucket] for bucket in observed_signature})
        else:
            diagnosis = "unknown"
        predictions.append({"case": row["case"], "diagnosis": diagnosis,
                            "signature": list(observed_signature)})
    result = {
        "schema": "kairo.g3.program_semantics.learner.v1",
        "private_key_loaded": False,
        "private_key_path_requested": False,
        "representation": "frozen event-relative delta buckets plus artifact delta",
        "baseline_learner_sha256": __import__("hashlib").sha256(
            (ROOT / "g3_mechanism_independent_learner.py").read_bytes()
        ).hexdigest(),
        "predictions": predictions,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"predictions": len(predictions), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
