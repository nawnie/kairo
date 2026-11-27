import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets" / "g3"
RUN = ROOT / "results" / "g3b"
OUT = ROOT / "verification" / "AUDIT_G3_LEARNER.json"


def main():
    key = {x["id"]: x for x in json.loads((DATA / "CAUSE_KEY.private.json").read_text())}
    learner = json.loads((RUN / "LEARNER_DIAGNOSIS.json").read_text())
    rows = [{**x, "expected": key[x["case"]]["expected_diagnosis"], "match": x["diagnosis"] == key[x["case"]]["expected_diagnosis"]} for x in learner["rows"]]
    matches = sum(x["match"] for x in rows)
    result = {
        "schema": "kairo.g3c.learner_audit.v1",
        "learner_private_key_loaded": learner["private_key_loaded"],
        "cases": len(rows), "matches": matches,
        "accuracy": matches / len(rows) if rows else 0.0,
        "rows": rows, "diagnosis_scored": True,
        "small_sample_single_case_per_cause": True,
        "promotion_eligible": False,
        "finding": "Four competent replay signatures matched; this is calibration, not held-out transfer evidence."
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"cases": len(rows), "matches": matches, "accuracy": result["accuracy"], "promotion_eligible": False}, sort_keys=True))


if __name__ == "__main__":
    main()
