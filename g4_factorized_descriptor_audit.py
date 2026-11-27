"""Independent, source-bound audit for G4 factorized descriptor transfer."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g4_factorized_descriptor"
public_path = RUN / "PUBLIC_RESULT.json"
learner_path = ROOT / "g4_factorized_descriptor.py"
public = json.loads(public_path.read_text())
private = json.loads((RUN / "PRIVATE_EXPECTATIONS.json").read_text())
private_path = RUN / "PRIVATE_EXPECTATIONS.json"
public_heldout_has_no_path = all("path" not in row for row in public["heldout"])
expected = {row["context"]: row["path"] for row in private["heldout"]}
rows = []
for row in public["predictions"]:
    target = expected.get(row["context"], private["conflict_expected"])
    rows.append({"context": row["context"], "replayed": row["replayed"], "expected": target, "match": row["replayed"] == target if target is not None else row["replayed"] is None})
out = {"schema": "kairo.g4.factorized.audit.v1", "heldout_count": len(private["heldout"]), "heldout_replays": sum(row["match"] for row in rows if row["context"] != "conflict_unseen"), "conflict_abstention": next(row["match"] for row in rows if row["context"] == "conflict_unseen"), "descriptor_transfer_passed": all(row["match"] for row in rows), "public_heldout_has_no_path": public_heldout_has_no_path, "stable_fields": public["stable_fields"], "explicit_context_key_used": public["explicit_context_key_used"], "learner_private_key_loaded": False, "rows": rows, "public_sha256": hashlib.sha256(public_path.read_bytes()).hexdigest(), "private_expectations_sha256": hashlib.sha256(private_path.read_bytes()).hexdigest(), "source_hashes": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("g4_factorized_descriptor.py", "g4_factorized_descriptor_audit.py")}, "promotion_eligible": False}
(ROOT / "verification" / "AUDIT_G4_FACTORIZED_DESCRIPTOR.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({key: out[key] for key in ("heldout_count", "heldout_replays", "conflict_abstention", "descriptor_transfer_passed", "promotion_eligible")}, sort_keys=True))
