import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
source = json.loads((ROOT / "results" / "r95" / "RESULT.json").read_text())
raw = ROOT / "results" / "r95" / "QWEN_RAW.txt"
raw_hash = __import__("hashlib").sha256(raw.read_bytes()).hexdigest() if raw.exists() else None
out = {"schema": "kairo.r95.separation_audit.v1", "source": "results/r95/RESULT.json",
       "cases": source["cases"], "qwen_exact_cases": source["qwen_exact_cases"],
       "kairo_exact_cases": source["kairo_exact_cases"],
       "qwen_failed_at_least_one": source["qwen_exact_cases"] < source["cases"],
       "kairo_passed_all": source["kairo_exact_cases"] == source["cases"],
       "qwen_substitution_rejected": source["qwen_substitution_rejected"],
       "qwen_output_used_by_kairo": source["qwen_output_used_by_kairo"],
       "canonical_lane_changed": source["canonical_lane_changed"],
       "full_qwen_transcript_retained": raw.exists() and raw.stat().st_size > 0,
       "transcript_receipt_bound": raw.exists() and source["qwen_receipt"].get("raw_file_sha256") == raw_hash and source["qwen_receipt"].get("raw_file_bytes") == raw.stat().st_size,
       "model_identity_present": bool(source["qwen_receipt"].get("ollama_model_id")),
       "source_hashes_stable": source["source_hashes_before"] == source["source_hashes_after"],
       "comparison_scope": source["comparison_scope"],
       "separation_gate_passed": source["qwen_exact_cases"] < source["cases"] and source["kairo_exact_cases"] == source["cases"] and source["qwen_substitution_rejected"] and not source["qwen_output_used_by_kairo"] and raw.exists() and raw.stat().st_size > 0 and source["qwen_receipt"].get("raw_file_sha256") == raw_hash and source["qwen_receipt"].get("raw_file_bytes") == raw.stat().st_size and bool(source["qwen_receipt"].get("ollama_model_id")) and source["source_hashes_before"] == source["source_hashes_after"],
       "promotion_eligible": False,
       "finding": "This is a bounded non-substitution test, not a general intelligence comparison."}
(ROOT / "verification" / "AUDIT_R95_SEPARATION.json").write_text(json.dumps(out, indent=2) + "\n")
print(json.dumps({"qwen_failed_at_least_one": out["qwen_failed_at_least_one"], "kairo_passed_all": out["kairo_passed_all"], "separation_gate_passed": out["separation_gate_passed"]}, sort_keys=True))
