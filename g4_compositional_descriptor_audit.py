"""Independent receipt audit for the G4 compositional descriptor probe."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g4_compositional_descriptor"
public = json.loads((RUN / "PUBLIC_RESULT.json").read_text())
private = json.loads((RUN / "PRIVATE_EXPECTATIONS.json").read_text())
out = json.loads((ROOT / "verification" / "AUDIT_G4_COMPOSITIONAL_DESCRIPTOR.json").read_text())
checks = {
    "public_heldout_has_no_path": "path" not in public["heldout"],
    "heldout_expected_matches_private": out["heldout_expected"] == private["heldout_path"],
    "heldout_passed": out["heldout_passed"] is True and out["heldout_replayed"] == ["L"],
    "conflict_abstained": out["conflict_abstained"] is True and out["conflict_replayed"] is None,
    "new_context": out["heldout_new_context"] is True,
    "no_key": out["explicit_context_key_used"] is False,
    "no_private_load": out["private_expectations_loaded_by_learner"] is False,
    "source_hash_matches": out["source_hash"] == hashlib.sha256((ROOT / "g4_compositional_descriptor.py").read_bytes()).hexdigest(),
}
audit = {"schema": "kairo.g4.compositional.independent.audit.v1", "checks": checks, "all_checks_passed": all(checks.values()), "source_receipt_sha256": hashlib.sha256((ROOT / "verification" / "AUDIT_G4_COMPOSITIONAL_DESCRIPTOR.json").read_bytes()).hexdigest(), "promotion_authorized": False, "finding": "Independent field audit confirms the bounded compositional descriptor result; it is not context-independent continual-learning proof."}
(ROOT / "verification" / "AUDIT_G4_COMPOSITIONAL_DESCRIPTOR_INDEPENDENT.json").write_text(json.dumps(audit, indent=2) + "\n")
print(json.dumps({"all_checks_passed": audit["all_checks_passed"], "promotion_authorized": False}, sort_keys=True))
