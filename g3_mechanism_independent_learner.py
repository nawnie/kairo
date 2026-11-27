"""Public-only learner using event-relative deltas, never cause labels."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_mechanism_independent"


def signature(item):
    base = item["baseline"]["outputs"]
    replay = item["rows"]["competent_replay_reacquisition"]["outputs"]
    changed = {(a, b) for a, b in zip(base, replay) if a != b}
    buckets = set()
    if any(a == "path_verified" for a, _ in changed):
        buckets.add("verification_event_delta")
    if any(a in ("left_taken", "right_taken") for a, _ in changed):
        buckets.add("branch_event_delta")
    if item["baseline"]["artifact"] != item["rows"]["competent_replay_reacquisition"]["artifact"]:
        buckets.add("artifact_delta")
    return tuple(sorted(buckets))


def main():
    d = json.loads((RUN / "PUBLIC_METRICS.json").read_text())
    labels = json.loads((RUN / "CALIBRATION_LABELS.json").read_text())
    prototypes = {signature(x): labels[x["case"]] for x in d["rows"] if x["split"] == "calibration"}
    bucket_to_cause = {}
    for sig, label in prototypes.items():
        if len(sig) == 1 and label != "none":
            bucket_to_cause[sig[0]] = label
    predictions = []
    for x in d["rows"]:
        if x["split"] == "heldout":
            sig = signature(x)
            if not sig:
                diagnosis = prototypes.get((), "unknown")
            elif all(bucket in bucket_to_cause for bucket in sig):
                diagnosis = sorted({bucket_to_cause[bucket] for bucket in sig})
            else:
                diagnosis = "unknown"
            predictions.append({"case": x["case"], "diagnosis": diagnosis, "signature": list(sig)})
    (RUN / "LEARNER_PUBLIC.json").write_text(json.dumps({"schema": "kairo.g3.mechanism.independent.learner.v1", "private_key_loaded": False, "representation": "event-relative-delta-buckets-plus-artifact-delta", "predictions": predictions}, indent=2) + "\n")
    print(json.dumps({"predictions": len(predictions), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
