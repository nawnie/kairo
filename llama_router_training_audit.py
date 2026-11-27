"""One-shot CPU receipt for the symbolic Kairo router curriculum."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry
from kairo_assistant.route_training import evaluate_curriculum, load_examples

ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "datasets" / "llama_router" / "REGISTERED_TARGETS.json"
EXAMPLES = ROOT / "datasets" / "llama_router" / "ROUTE_TRAINING_EXAMPLES.json"
OUTPUT = ROOT / "verification" / "LLAMA_CPP_ROUTER_TRAINING.json"

if __name__ == "__main__":
    registry = LlamaRegistry.load(REGISTRY)
    receipt = evaluate_curriculum(KairoLlamaRouter(registry), load_examples(EXAMPLES)) | {
        "registry_sha256": registry.source_sha256(),
        "examples_sha256": sha256(EXAMPLES.read_bytes()).hexdigest(),
        "generation_sent": False, "route_invoked": False, "gpu_used": False,
    }
    OUTPUT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({key: receipt[key] for key in ("all_labels_matched",
        "all_proposals_remain_non_executable", "learned_weights", "promotion_authorized")}, sort_keys=True))
