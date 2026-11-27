import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_heldout"


def diagnose(row):
    if row["output_transform_seen"]: return "unknown_output_transformation"
    if row["observation_alias_seen"]: return "observation_alias"
    if not row["persistence_committed"]: return "persistence_update_suppressed"
    return "none"


def main():
    source = json.loads((RUN / "METRICS.json").read_text())
    rows = [x for x in source["rows"] if x["control"] == "competent_replay_reacquisition"]
    out = {"schema": "kairo.g3.heldout.learner.v1", "private_key_loaded": False, "rows": [{"case": x["case"], "diagnosis": diagnose(x)} for x in rows]}
    (RUN / "LEARNER.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({"predictions": len(rows), "private_key_loaded": False}, sort_keys=True))


if __name__ == "__main__": main()
