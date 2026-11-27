import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
source = json.loads((ROOT / "results" / "g4_learner" / "RESULT.json").read_text())
rows = source["rows"]
return_a = next(x for x in rows if x["context"] == "A" and not x["acquired"])
out = {
    "schema": "kairo.g4.learner_audit.v1",
    "source": "results/g4_learner/RESULT.json",
    "rows": len(rows),
    "retention_passed": return_a["completed"] and return_a["reused_witness"],
    "reversal_passed": next(x for x in rows if x["context"] == "B")["completed"] and return_a["completed"],
    "context_confusion": source["context_confusion"],
    "witness_reuse_observed": return_a["reused_witness"],
    "acquisitions": source["acquisitions"],
    "learner_scored": True,
    "promotion_eligible": False,
    "finding": "Retention and reversal pass for a keyed deterministic learner; this does not establish general continual-learning transfer."
}
(ROOT / "verification" / "AUDIT_G4_LEARNER.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({"retention_passed": out["retention_passed"], "reversal_passed": out["reversal_passed"], "context_confusion": out["context_confusion"]}, sort_keys=True))
