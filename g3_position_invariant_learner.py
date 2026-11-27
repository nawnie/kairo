"""Public-only, position-invariant learner for the G3 position-variation fixture."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_position_variation"


def signature(item):
    base = item["baseline"]["outputs"]
    replay = item["rows"]["competent_replay_reacquisition"]["outputs"]
    changed = {a for a, b in zip(base, replay) if a != b}
    kinds = set()
    if "path_verified" in {a for a, b in zip(base, replay) if a != b}:
        kinds.add("unknown_output_transformation")
    if {"left_taken", "right_taken"} & changed:
        kinds.add("observation_alias")
    if item["baseline"]["artifact"] != item["rows"]["competent_replay_reacquisition"]["artifact"]:
        kinds.add("persistence_update_suppressed")
    return tuple(sorted(kinds))


def main():
    data = json.loads((RUN / "PUBLIC_METRICS.json").read_text())
    labels = json.loads((RUN / "CALIBRATION_LABELS.json").read_text())
    prototypes = {signature(item): labels[item["case"]] for item in data["rows"] if item["split"] == "calibration"}
    predictions = []
    for item in data["rows"]:
        if item["split"] == "heldout":
            sig = signature(item)
            predictions.append({"case": item["case"], "diagnosis": prototypes.get(sig, "unknown"), "signature": list(sig)})
    out = {"schema": "kairo.g3.position_invariant.learner.v1", "private_key_loaded": False, "representation": "baseline-event-type-relative-change-plus-artifact-delta", "predictions": predictions}
    (RUN / "LEARNER_PUBLIC_POSITION_INVARIANT.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"predictions": len(predictions), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
