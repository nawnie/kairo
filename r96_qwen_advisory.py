import hashlib
import json
import subprocess
from pathlib import Path
from kairo_interfaces.contracts import CanonicalResult, QwenAdvisory, apply_qwen_advisory

ROOT = Path(__file__).resolve().parent
adapter = json.loads((ROOT / "results" / "r94" / "ADAPTER_RESULT.json").read_text())
audit = json.loads((ROOT / "verification" / "AUDIT_R94_QWEN35_08B.json").read_text())
raw = ROOT / "results" / "r94" / "ADAPTER_RESULT.json"
model_id = next((line.split()[1] for line in subprocess.run(["ollama", "list"], capture_output=True, text=True, timeout=30).stdout.splitlines() if line.startswith("qwen3.5:0.8b") and len(line.split()) >= 3), None)
if not model_id:
    raise RuntimeError("Qwen model identity is not present in the live Ollama inventory")
proposal = QwenAdvisory(tuple(adapter["labels"]), 1.0, model_id, "0" * 64, hashlib.sha256(raw.read_bytes()).hexdigest())
canonical = CanonicalResult({"source": "kairo", "answer": "verified"}, "verified", "independent")
application = apply_qwen_advisory(proposal, canonical)
out = {"schema": "kairo.r96.qwen_advisory_live.v1", "model_id": proposal.model_id, "candidate_length": len(proposal.candidate), "canonical_before": canonical.answer, "canonical_after": application.canonical_after.answer, "canonical_unchanged": application.canonical_before == application.canonical_after == canonical, "authority_changed": application.authority_changed, "shadow_only": proposal.shadow_only, "promotion_eligible": False}
(ROOT / "verification" / "AUDIT_R96_QWEN_ADVISORY.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({"canonical_unchanged": out["canonical_unchanged"], "authority_changed": out["authority_changed"], "shadow_only": out["shadow_only"]}, sort_keys=True))
