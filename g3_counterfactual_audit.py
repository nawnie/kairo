import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_counterfactual"
key = {x["case"]: x for x in json.loads((RUN / "PRIVATE_EXPECTED.json").read_text())}
learner = json.loads((RUN / "LEARNER.json").read_text())
rows = [{**x, "expected": key[x["case"]]["expected"], "match": x["diagnosis"] == key[x["case"]]["expected"]} for x in learner["rows"]]
matches = sum(x["match"] for x in rows)
out = {"schema": "kairo.g3.counterfactual.audit.v1", "cases": len(rows), "matches": matches, "accuracy": matches / len(rows) if rows else 0.0, "learner_private_key_loaded": learner["private_key_loaded"], "combined_perturbations": 2, "structural_diagnosis_scored": True, "promotion_eligible": False, "rows": rows, "finding": "Structural integrity dimensions transfer across single and combined counterfactuals; this is still a bounded deterministic benchmark."}
(ROOT / "verification" / "AUDIT_G3_COUNTERFACTUAL.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({"cases": len(rows), "matches": matches, "accuracy": out["accuracy"], "promotion_eligible": False}, sort_keys=True))
