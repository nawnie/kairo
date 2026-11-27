"""Run the G3 learner in a temp tree that contains no private cause key."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
learner_source = ROOT / "kairo_g3" / "learner.py"
metrics_source = ROOT / "results" / "g3b" / "METRICS.json"
with tempfile.TemporaryDirectory(prefix="kairo_g3_isolated_") as d:
    isolated = Path(d)
    (isolated / "kairo_g3").mkdir()
    (isolated / "results" / "g3b").mkdir(parents=True)
    shutil.copyfile(learner_source, isolated / "kairo_g3" / "learner.py")
    shutil.copyfile(metrics_source, isolated / "results" / "g3b" / "METRICS.json")
    private_files = list(isolated.rglob("CAUSE_KEY.private.json"))
    run = subprocess.run(["py", "-3.12", "-I", str(isolated / "kairo_g3" / "learner.py")], cwd=isolated, capture_output=True, text=True, timeout=30)
    result_path = isolated / "results" / "g3b" / "LEARNER_DIAGNOSIS.json"
    result = json.loads(result_path.read_text()) if result_path.exists() else {}
    audit = {"schema": "kairo.g3.isolation_audit.v1", "returncode": run.returncode,
             "private_key_present_in_sandbox": bool(private_files),
             "learner_reported_private_key_loaded": result.get("private_key_loaded"),
             "predictions": len(result.get("rows", [])),
             "isolation_gate_passed": run.returncode == 0 and not private_files and result.get("private_key_loaded") is False,
             "method": "temporary tree contains learner.py and public METRICS.json only"}
(ROOT / "verification" / "AUDIT_G3_ISOLATION.json").write_text(json.dumps(audit, indent=2) + "\n")
print(json.dumps({"returncode": audit["returncode"], "private_key_present": audit["private_key_present_in_sandbox"], "isolation_gate_passed": audit["isolation_gate_passed"]}, sort_keys=True))
