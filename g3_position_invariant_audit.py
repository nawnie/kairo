"""Independent scorer for the position-invariant G3 learner."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_position_variation"
public_path = RUN / "PUBLIC_METRICS.json"
private_path = RUN / "CAUSE_KEY.private.json"
learner_path = RUN / "LEARNER_PUBLIC_POSITION_INVARIANT.json"
public = json.loads(public_path.read_text())
private = {row["case"]: row["cause"] for row in json.loads(private_path.read_text())}
learner = json.loads(learner_path.read_text())
rows = [{"case": row["case"], "diagnosis": row["diagnosis"], "expected": private[row["case"]], "match": row["diagnosis"] == private[row["case"]]} for row in learner["predictions"]]
matches = sum(row["match"] for row in rows)
out = {
    "schema": "kairo.g3.position_invariant.audit.v1",
    "heldout_cases": len(rows),
    "matches": matches,
    "accuracy": matches / len(rows),
    "rows": rows,
    "representation": learner["representation"],
    "learner_private_key_loaded": learner.get("private_key_loaded"),
    "private_key_used_only_for_scoring": True,
    "public_metrics_sha256": hashlib.sha256(public_path.read_bytes()).hexdigest(),
    "learner_sha256": hashlib.sha256(learner_path.read_bytes()).hexdigest(),
    "source_hashes": {
        "g3_position_variation_py": hashlib.sha256((ROOT / "g3_position_variation.py").read_bytes()).hexdigest(),
        "g3_position_invariant_learner_py": hashlib.sha256((ROOT / "g3_position_invariant_learner.py").read_bytes()).hexdigest(),
        "g3_position_invariant_audit_py": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    },
    "promotion_eligible": False,
}
(ROOT / "verification" / "AUDIT_G3_POSITION_INVARIANT.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({key: out[key] for key in ("heldout_cases", "matches", "accuracy", "promotion_eligible")}, sort_keys=True))
