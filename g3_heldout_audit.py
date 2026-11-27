import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_heldout"
key = {x["id"]: x for x in json.loads((ROOT / "datasets" / "g3_heldout" / "CAUSE_KEY.private.json").read_text())}
learner = json.loads((RUN / "LEARNER.json").read_text())
rows = [{**x, "expected": key[x["case"]]["kind"], "match": x["diagnosis"] == key[x["case"]]["kind"]} for x in learner["rows"]]
matches = sum(x["match"] for x in rows)
out = {"schema": "kairo.g3.heldout.audit.v1", "cases": len(rows), "matches": matches, "accuracy": matches / len(rows) if rows else 0.0, "learner_private_key_loaded": learner["private_key_loaded"], "rows": rows, "heldout_transfer_scored": True, "promotion_eligible": False}
(ROOT / "verification" / "AUDIT_G3_HELDOUT.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({"cases": len(rows), "matches": matches, "accuracy": out["accuracy"], "promotion_eligible": False}, sort_keys=True))
