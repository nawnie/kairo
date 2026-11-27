"""Create a read-only GGUF identity catalog without loading any model."""

from __future__ import annotations

import json
from pathlib import Path

from kairo_assistant.model_catalog import export_catalog

ROOT = Path(__file__).resolve().parent
MODEL_ROOT = Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF")
OUTPUT = ROOT / "verification" / "LLAMA_MODEL_CATALOG.json"

if __name__ == "__main__":
    receipt = export_catalog(MODEL_ROOT) | {"models_loaded": False, "generation_sent": False,
                                           "gpu_used_by_audit": False, "promotion_authorized": False}
    OUTPUT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"artifact_count": len(receipt["artifacts"]),
                      "route_eligible_count": receipt["route_eligible_count"],
                      "models_loaded": receipt["models_loaded"]}, sort_keys=True))
