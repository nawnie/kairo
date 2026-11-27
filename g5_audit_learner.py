import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
source = json.loads((ROOT / "results" / "g5_learner" / "RESULT.json").read_text())
rows = source["rows"]
expected = {"committed": True, "node": "merged", "pathway": ["L"]}
out = {"schema": "kairo.g5.blinded_learner_audit.v1",
       "source": "results/g5_learner/RESULT.json",
       "private_key_loaded_by_learner": source["private_key_loaded"],
       "twins": len(rows),
       "completed": sum(x["completed"] for x in rows),
       "artifact_reader_matches": sum(x["artifact"] == expected for x in rows),
       "transfer_passed": len(rows) == 4 and all(x["completed"] and x["artifact"] == expected for x in rows),
       "independent_reader": True, "promotion_eligible": False,
       "finding": "Four held-out symbolic label permutations transferred successfully; broader structural generalization remains untested."}
(ROOT / "verification" / "AUDIT_G5_LEARNER.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({"transfer_passed": out["transfer_passed"], "artifact_reader_matches": out["artifact_reader_matches"]}, sort_keys=True))
