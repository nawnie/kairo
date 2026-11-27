"""Independent scorer for the separated G4 learner subprocess."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "results" / "g4_factorized_descriptor"
public_path = RUN / "PUBLIC_RESULT.json"
private_path = RUN / "PRIVATE_EXPECTATIONS.json"
learner_source = ROOT / "g4_factorized_runtime_learner.py"
public = json.loads(public_path.read_text())
private = json.loads(private_path.read_text())
with tempfile.TemporaryDirectory(prefix="kairo_g4_runtime_") as temp:
    public_copy = Path(temp) / "PUBLIC_RESULT.json"; output = Path(temp) / "LEARNER_OUTPUT.json"
    public_copy.write_text(public_path.read_text())
    process = subprocess.Popen([sys.executable, str(learner_source), str(public_copy), str(output)], cwd=temp, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = process.communicate()
    learner_pid = process.pid
    completed_returncode = process.returncode
    learner = json.loads(output.read_text()) if output.exists() else {}
expected = {row["context"]: row["path"] for row in private["heldout"]}
rows = [{"context": row["context"], "replayed": row.get("replayed"), "expected": expected[row["context"]], "match": row.get("replayed") == expected[row["context"]]} for row in learner.get("predictions", []) if row["context"] != "conflict_unseen"]
conflict = next((row for row in learner.get("predictions", []) if row["context"] == "conflict_unseen"), {})
out = {"schema": "kairo.g4.factorized.runtime.audit.v1", "heldout_count": len(rows), "heldout_replays": sum(row["match"] for row in rows), "conflict_abstention": conflict.get("replayed") is None, "public_heldout_has_no_path": all("path" not in row for row in public["heldout"]), "stable_fields": learner.get("stable_fields"), "learner_private_key_loaded": learner.get("private_key_loaded"), "learner_returncode": completed_returncode, "learner_stderr": stderr, "learner_pid": learner_pid, "learner_pid_observed": learner_pid > 0, "rows": rows, "public_sha256": hashlib.sha256(public_path.read_bytes()).hexdigest(), "private_expectations_sha256": hashlib.sha256(private_path.read_bytes()).hexdigest(), "source_hashes": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ("g4_factorized_descriptor.py", "g4_factorized_runtime_learner.py", "g4_factorized_runtime_audit.py")}, "promotion_eligible": False}
(ROOT / "verification" / "AUDIT_G4_FACTORIZED_RUNTIME.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({key: out[key] for key in ("heldout_count", "heldout_replays", "conflict_abstention", "learner_returncode", "promotion_eligible")}, sort_keys=True))
