"""Dry audit of query-derived routing decisions; never loads a model."""

from __future__ import annotations

import json
from pathlib import Path

from kairo_assistant.llama_router import KairoLlamaRouter, LlamaRegistry
from kairo_assistant.query_router import propose_query_route

ROOT = Path(__file__).resolve().parent
Bonsai = "ternary-bonsai-2-27b-pq2-0"


def main() -> None:
    registry = LlamaRegistry.load(ROOT / "datasets/llama_router/REGISTERED_TARGETS.json")
    router = KairoLlamaRouter(registry)
    cases = [
        ("chat-1", "Explain why the sky is blue in two paragraphs.", "chat", "proposal", Bonsai),
        ("chat-2", "Help me plan a weekend garden project.", "chat", "proposal", Bonsai),
        ("tool-1", "Call the weather tool for Boston.", "tool_agent", "abstain", None),
        ("tool-2", "Use the calculator function to compute 7*8.", "tool_agent", "abstain", None),
        ("vision-1", "Look at this screenshot and tell me what failed.", "vision", "proposal", Bonsai),
        ("vision-2", "Count the circles in the attached image.", "vision", "proposal", Bonsai),
        ("long-1", "Read the entire document and summarize it.", "long_context", "proposal", Bonsai),
        ("long-2", "Analyze this 256k-token transcript.", "long_context", "proposal", Bonsai),
        ("false-positive-1", "How do tool calls work in general?", "chat", "proposal", Bonsai),
        ("false-positive-2", "Explain what a calculator function is.", "chat", "proposal", Bonsai),
    ]
    rows = []
    for request_id, query, family, status, target in cases:
        result = propose_query_route(router, request_id, query, "query-routing-audit", (Bonsai,))
        passed = result["query_family"] == family and result["status"] == status and result.get("target_id") == target
        rows.append({"request_id": request_id, "query": query, "passed": passed,
                     "expected_family": family, "actual_family": result["query_family"],
                     "expected_status": status, "actual_status": result["status"],
                     "expected_target_id": target, "actual_target_id": result.get("target_id"),
                     "reason": result.get("reason", result.get("classification_reason", ""))})
    receipt = {"schema": "kairo.llama-query-routing-audit.v1", "model_load": False,
               "endpoint_calls": False, "rows": rows, "all_cases_passed": all(row["passed"] for row in rows)}
    output = ROOT / "verification/LLAMA_QUERY_ROUTING_AUDIT.json"
    output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"all_cases_passed": receipt["all_cases_passed"], "case_count": len(rows)}, sort_keys=True))
    if not receipt["all_cases_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
