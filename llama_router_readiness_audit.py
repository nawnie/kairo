"""Read-only readiness receipt for the pinned loopback llama.cpp registry."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import socket
import sys
from urllib.request import urlopen

from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry, RouteRequest


ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "datasets" / "llama_router" / "REGISTERED_TARGETS.json"
OUTPUT = ROOT / "verification" / "LLAMA_CPP_ROUTER_READINESS.json"
SERVER_BINARY = Path(r"F:\Ai_Models\llama.cpp\staged\prism-b10709-cuda133-x64\llama-server.exe")
MODEL = Path(r"F:\Ai_Models\Language Models\AIWF LLM\GGUF\Devstral-Small-2-abliterated\Huihui-Devstral-Small-2-24B-Instruct-2512-abliterated.i1-Q3_K_M.gguf")


def fetch_json(url: str) -> dict:
    with urlopen(url, timeout=3) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> None:
    registry = LlamaRegistry.load(REGISTRY_PATH)
    target = registry.targets[0]
    handoff = KairoLlamaRouter(registry).prepare_handoff(
        RouteRequest("readiness-dry-route", ("chat_completion",), "audit:readiness"),
        {target.target_id}, "kairo-query:readiness-dry-run", 0)
    host, port = "127.0.0.1", 8200
    with socket.create_connection((host, port), timeout=3):
        pass
    health = fetch_json(target.endpoint + "/health")
    props = fetch_json(target.endpoint + "/props")
    server_sha256 = sha256(SERVER_BINARY.read_bytes()).hexdigest()
    model_sha256 = sha256(MODEL.read_bytes()).hexdigest()
    receipt = {
        "schema": "kairo.llama-router.readiness.v1",
        "registry_sha256": registry.source_sha256(),
        "target_id": target.target_id,
        "tcp_listener_reachable": True,
        "health_status": health.get("status"),
        "props_model_path_matches_registry_provenance": props.get("model_path") == str(MODEL),
        "props_build_info": props.get("build_info"),
        "props_tool_calls": bool(props.get("chat_template_caps", {}).get("supports_tool_calls")),
        "server_binary_hash_matches_registry": server_sha256 == target.server_binary_sha256,
        "model_hash_matches_registry": model_sha256 == target.model_sha256,
        "model_size_bytes": MODEL.stat().st_size,
        "model_mtime_ns": MODEL.stat().st_mtime_ns,
        "model_hash_recomputed_this_probe": True,
        "model_hash_pinned_in_registry": target.model_sha256,
        "read_only_probe": True,
        "generation_sent": False,
        "gpu_used_by_this_audit": False,
        "route_invoked": False,
        "dry_route_selected_target_id": handoff.get("target_id"),
        "dry_route_status": handoff.get("status"),
        "dry_handoff_zero_copy": handoff.get("query_payload_copied_by_router") is False,
        "live_comparative_model_selection_tested": False,
        "live_comparative_model_selection_reason": "one registered live target; multi-target selection is unit-tested only",
        "promotion_authorized": False,
        "python": sys.version.split()[0],
    }
    OUTPUT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({key: receipt[key] for key in ("tcp_listener_reachable", "health_status",
        "props_model_path_matches_registry_provenance", "server_binary_hash_matches_registry",
        "generation_sent", "route_invoked", "promotion_authorized")}, sort_keys=True))


if __name__ == "__main__":
    main()
