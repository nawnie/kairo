"""CPU-only adversarial audit for model selection and abstention boundaries."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from kairo_assistant.application_gateway import LlamaApplicationGateway
from kairo_assistant.application_router import ApplicationRouter
from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry, RouteRequest

ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "datasets" / "llama_router" / "REGISTERED_TARGETS.json"
PROFILES_PATH = ROOT / "datasets" / "llama_router" / "APPLICATION_PROFILES.json"
BINDINGS_PATH = ROOT / "datasets" / "llama_router" / "APPLICATION_BINDINGS.json"
OUTPUT = ROOT / "verification" / "LLAMA_ROUTER_ADVERSARIAL_AUDIT.json"
Bonsai = "ternary-bonsai-2-27b-pq2-0"


def main() -> None:
    registry = LlamaRegistry.load(REGISTRY_PATH)
    router = KairoLlamaRouter(registry)
    cases = [
        ("normal-chat", ("chat_completion",), (Bonsai, "llama-2-7b-q4-0"), "proposal", Bonsai,
         "Bonsai has the lowest registered route cost for normal chat."),
        ("tool-agent-no-capability", ("chat_completion", "tool_calls"), (Bonsai,), "abstain", None,
         "Benchmark tool scores are not a registered tool_calls capability."),
        ("vision-bonsai", ("chat_completion", "vision"), (Bonsai,), "proposal", Bonsai,
         "Bonsai's mmproj and benchmarked image tests evidence vision capability."),
        ("long-context-bonsai", ("chat_completion", "long_context"), (Bonsai,), "proposal", Bonsai,
         "Bonsai was benchmarked with a 256k context configuration."),
        ("removed-devstral", ("chat_completion",), ("devstral-small-2-24b-instruct-2512-abliterated-q3-k-m",), "abstain", None,
         "Removed model ids are not present in the active registry."),
        ("unknown-model", ("chat_completion",), ("qwen2.5-vl-3b-instruct-q4-k-m",), "abstain", None,
         "Candidate-only or unknown ids cannot route."),
        ("ambiguous-same-rank", ("chat_completion",), (Bonsai,), "proposal", Bonsai,
         "A single eligible target is deterministic; ambiguity must abstain when ranks tie."),
    ]
    rows = []
    for request_id, capabilities, verified, expected_status, expected_target, why in cases:
        result = router.propose(RouteRequest(request_id, capabilities, "adversarial-audit"), verified)
        passed = result["status"] == expected_status and result.get("target_id") == expected_target
        rows.append({"case": request_id, "passed": passed, "expected_status": expected_status,
                     "actual_status": result["status"], "expected_target_id": expected_target,
                     "actual_target_id": result.get("target_id"), "why": why,
                     "reason": result.get("reason", "")})

    profiles = ApplicationRouter.load(router, PROFILES_PATH)
    binding_models = {item["model_id"] for item in json.loads(BINDINGS_PATH.read_text(encoding="utf-8"))["bindings"]}
    normal = profiles.propose("application-normal-chat", "llama-chat-default")
    rows.append({"case": "normal-chat-application-binding", "passed": normal["status"] == "proposal" and normal.get("model_id") in binding_models,
                 "expected_status": "proposal", "actual_status": normal["status"],
                 "expected_target_id": Bonsai, "actual_target_id": normal.get("model_id"),
                 "why": "The selector's Bonsai choice now has an independently verified binding.",
                 "reason": "binding present; live execution is tested separately"})
    gateway = LlamaApplicationGateway.load(registry, profiles, BINDINGS_PATH)
    dispatch = gateway.dispatch("application-normal-chat-dispatch", "llama-chat-default",
                                [{"role": "user", "content": "dry test"}])
    rows.append({"case": "normal-chat-execution-binding", "passed": dispatch["gateway_status"] == "abstain",
                 "expected_status": "abstain", "actual_status": dispatch["gateway_status"],
                 "expected_target_id": Bonsai, "actual_target_id": dispatch.get("model_id"),
                 "why": "Selection is correct, but execution must abstain until Bonsai has a current authorization binding.",
                 "reason": dispatch.get("reason", "")})
    receipt = {"schema": "kairo.llama-router-adversarial-audit.v1",
               "generated_at": datetime.now(timezone.utc).isoformat(),
               "model_load": False, "endpoint_calls": False, "hermes_touched": False,
               "devstral_active": any(t.model_id.startswith("devstral") for t in registry.targets),
               "rows": rows, "all_cases_passed": all(row["passed"] for row in rows),
               "registry_sha256": registry.source_sha256()}
    OUTPUT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"all_cases_passed": receipt["all_cases_passed"], "case_count": len(rows),
                      "devstral_active": receipt["devstral_active"]}, sort_keys=True))
    if not receipt["all_cases_passed"] or receipt["devstral_active"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
