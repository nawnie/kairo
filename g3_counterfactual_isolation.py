import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory(prefix="kairo_g3_cf_isolated_") as d:
    isolated = Path(d); (isolated / "results" / "g3_counterfactual").mkdir(parents=True)
    shutil.copyfile(ROOT / "g3_counterfactual_learner.py", isolated / "learner.py")
    shutil.copyfile(ROOT / "results" / "g3_counterfactual" / "PUBLIC_OBSERVATIONS.json", isolated / "results" / "g3_counterfactual" / "PUBLIC_OBSERVATIONS.json")
    run = subprocess.run(["py", "-3.12", "-I", str(isolated / "learner.py")], cwd=isolated, capture_output=True, text=True, timeout=30)
    result = json.loads((isolated / "results" / "g3_counterfactual" / "LEARNER.json").read_text()) if (isolated / "results" / "g3_counterfactual" / "LEARNER.json").exists() else {}
    private = list(isolated.rglob("PRIVATE_EXPECTED.json"))
    audit = {"schema": "kairo.g3.counterfactual.isolation.v1", "returncode": run.returncode, "private_expected_present": bool(private), "learner_private_key_loaded": result.get("private_key_loaded"), "isolation_passed": run.returncode == 0 and not private and result.get("private_key_loaded") is False}
(ROOT / "verification" / "AUDIT_G3_COUNTERFACTUAL_ISOLATION.json").write_text(json.dumps(audit, indent=2) + "\n")
print(json.dumps(audit, sort_keys=True))
