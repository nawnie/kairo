"""Independent scorer and source-bound receipt for G3 insertion variation."""
import hashlib
import json
import difflib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g3_insertion_variation"
public_path = RUN / "PUBLIC_METRICS.json"
learner_path = RUN / "LEARNER_PUBLIC.json"
public = json.loads(public_path.read_text())
private = {row["case"]: row["cause"] for row in json.loads((RUN / "CAUSE_KEY.private.json").read_text())}
learner = json.loads(learner_path.read_text())
rows = [{"case": row["case"], "diagnosis": row["diagnosis"], "expected": private[row["case"]], "match": row["diagnosis"] == private[row["case"]]} for row in learner["predictions"]]
public_by_case = {row["case"]: row for row in public["rows"]}
pure_insertion = {}
for case, cause in private.items():
    item = public_by_case[case]
    base = item["baseline"]["outputs"]
    observed = item["rows"]["competent_replay_reacquisition"]["outputs"]
    opcodes = list(difflib.SequenceMatcher(a=base, b=observed, autojunk=False).get_opcodes())
    pure_insertion[case] = cause in ("unknown_output_transformation", "observation_alias") and sum(tag == "insert" for tag, *_ in opcodes) == 1 and all(tag in ("equal", "insert") for tag, *_ in opcodes)
out = {
    "schema": "kairo.g3.insertion_variation.audit.v1",
    "heldout_cases": len(rows),
    "matches": sum(row["match"] for row in rows),
    "accuracy": sum(row["match"] for row in rows) / len(rows),
    "rows": rows,
    "pure_insertion_by_case": pure_insertion,
    "all_nonpersistence_pure_insertions": all(pure_insertion[case] for case, cause in private.items() if cause != "persistence_update_suppressed"),
    "learner_private_key_loaded": learner.get("private_key_loaded"),
    "private_key_used_only_for_scoring": True,
    "public_metrics_sha256": hashlib.sha256(public_path.read_bytes()).hexdigest(),
    "learner_sha256": hashlib.sha256(learner_path.read_bytes()).hexdigest(),
    "source_hashes": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("g3_insertion_variation.py", "g3_insertion_learner.py", "g3_insertion_audit.py")},
    "promotion_eligible": False,
}
(ROOT / "verification" / "AUDIT_G3_INSERTION_VARIATION.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({key: out[key] for key in ("heldout_cases", "matches", "accuracy", "promotion_eligible")}, sort_keys=True))
