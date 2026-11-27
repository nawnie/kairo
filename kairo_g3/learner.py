"""Blinded G3 diagnosis learner; it never loads the private cause key."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "results" / "g3b"


def diagnose(row):
    if row["output_transform_seen"]:
        return "unknown_transformation"
    if row["observation_alias_seen"]:
        return "missing_representation_distinction"
    if not row["persistence_committed"]:
        return "inadequate_updater"
    return "unstructured_negative_control"


def main():
    source = json.loads((RUN / "METRICS.json").read_text())
    rows = [x for x in source["rows"] if x["control"] == "competent_replay_reacquisition"]
    result = {
        "schema": "kairo.g3c.blinded_learner.v1",
        "source": "results/g3b/METRICS.json",
        "private_key_loaded": False,
        "rows": [{"case": x["case"], "diagnosis": diagnose(x)} for x in rows],
        "diagnosis_scored": False,
    }
    (RUN / "LEARNER_DIAGNOSIS.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"predictions": len(rows), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__":
    main()
